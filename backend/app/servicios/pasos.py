"""Apoyo de los pasos del viaje: describir vistas, cargar el archivo de una unión (ADR 0005) y
crear un paso SQL (ADR 0007).

El archivo que se une nunca se adjunta ni se lee con la conexión de trabajo (E-012): se carga en
una conexión desechable propia y sus filas pasan por un lector de Arrow a la tabla `aux_N`.
"""

import dataclasses
import json
import shutil
from pathlib import Path
from typing import Any

import duckdb
import pyarrow

from app.conectores import cargar
from app.config import Config
from app.dominio import sql_libre
from app.dominio.pasos import columnas_de_union
from app.dominio.sql import ident
from app.errores import ArchivoInvalido, ParametroInvalido
from app.esquemas import Columna, PasoSQL, PasoUnir
from app.motor.conexion import abrir_conexion, tipo_contrato
from app.motor.corte import Corte
from app.servicios.formato import miles

MSG_UNION_MULTIPLICA = "La unión multiplica las filas: revise las columnas de unión."
MAX_COLUMNAS_SQL = 1000  # columnas del resultado de una consulta SQL
# Errores de DuckDB que se deben a la consulta; el resto (memoria, disco) conserva su mensaje.
_ERRORES_DE_CONSULTA = (
    duckdb.BinderException,
    duckdb.CatalogException,
    duckdb.ConversionException,
    duckdb.InvalidInputException,
    duckdb.NotImplementedException,
    duckdb.OutOfRangeException,
    duckdb.ParserException,
    duckdb.TypeMismatchException,
)


def describir(cursor: duckdb.DuckDBPyConnection, relacion: str) -> list[Columna]:
    """Columnas y tipos de una tabla o vista."""
    return [
        Columna(nombre=str(f[0]), tipo=tipo_contrato(str(f[1])))
        for f in cursor.execute(f"DESCRIBE {ident(relacion)}").fetchall()
    ]


def contar(cursor: duckdb.DuckDBPyConnection, relacion: str) -> int:
    resultado = cursor.execute(f"SELECT count(*) FROM {ident(relacion)}").fetchall()  # noqa: S608
    return int(resultado[0][0])


def comprobar_union(cursor: duckdb.DuckDBPyConnection, sql: str, maximo: int) -> None:
    """Rechaza una unión cuyo resultado pasa de `maximo` filas, sin calcularla entera: cuenta con
    un tope (LIMIT) y se detiene al pasarlo. `sql` es el SELECT de la unión ya armado."""
    contadas = cursor.execute(
        f"SELECT count(*) FROM (SELECT 1 FROM ({sql}) LIMIT {int(maximo) + 1})"  # noqa: S608
    ).fetchall()
    if int(contadas[0][0]) > maximo:
        raise ParametroInvalido(MSG_UNION_MULTIPLICA)


def _carpeta_union(config: Config) -> Path:
    return config.carpeta_temporal.with_name(config.carpeta_temporal.name + "_union")


def limpiar_union(config: Config) -> None:
    """Borra la carpeta temporal de las uniones (no toca una carpeta de datos permitida)."""
    carpeta = _carpeta_union(config)
    if carpeta not in config.carpetas:
        shutil.rmtree(carpeta, ignore_errors=True)


def copiar_archivo(
    config: Config,
    con: duckdb.DuckDBPyConnection,
    ruta: Path,
    paso: PasoUnir,
    columnas_izquierda: list[Columna],
    destino: str,
    construccion: Corte | None = None,
) -> list[Columna]:
    """Crea la tabla `destino` en `con` con las filas del archivo y devuelve sus columnas.

    Valida las columnas de unión antes de copiar. `con` es la conexión de trabajo, ya bloqueada:
    registrar un lector de Arrow y crear una tabla desde él funciona sin acceso a archivos.
    La conexión que lee el archivo usa la mitad de la memoria configurada, y también la conexión
    desechable que adjunta un SQLite o DuckDB (N-6). El archivo no puede pasar de
    `config.max_filas_archivo_union` filas. `construccion` registra todas esas conexiones y
    permite interrumpir la copia (N-7).
    """
    construccion = construccion or Corte()
    config_union = dataclasses.replace(config, carpeta_temporal=_carpeta_union(config))
    fuente = abrir_conexion(config_union, fraccion_memoria=0.5)
    try:
        with construccion.registrar(fuente), construccion.registrar(con):
            cargar.cargar(
                fuente, ruta, paso.tabla, config, corte=construccion, fraccion_memoria=0.5
            )
            columnas = describir(fuente, "datos")
            if not columnas:
                raise ArchivoInvalido(
                    f"No se pudo leer el archivo «{ruta.name}»: no tiene columnas."
                )
            columnas_de_union(paso, columnas_izquierda, columnas)  # valida antes de copiar
            filas = contar(fuente, "datos")
            if filas > config.max_filas_archivo_union:
                raise ParametroInvalido(
                    f"El archivo «{ruta.name}» tiene demasiadas filas para unirlo "
                    f"({miles(filas)}; el máximo es {miles(config.max_filas_archivo_union)}). "
                    "Una con un archivo más chico."
                )
            lector = fuente.sql("SELECT * FROM datos").to_arrow_reader()
            con.register("origen_union", lector)
            try:
                con.execute(
                    f"CREATE TABLE {ident(destino)} AS SELECT * FROM origen_union"  # noqa: S608
                )
            finally:
                con.unregister("origen_union")
    except pyarrow.ArrowException:
        # Si el lector de Arrow falló porque se cortó el paso, se informa como corte.
        construccion.comprobar()
        raise ArchivoInvalido(
            f"No se pudo leer el archivo «{ruta.name}» para unirlo: el contenido no es válido."
        ) from None
    finally:
        fuente.close()
        limpiar_union(config)
    return columnas


def _traducido(error: duckdb.Error, consulta: str) -> ParametroInvalido:
    return ParametroInvalido(sql_libre.traducir_error(type(error).__name__, str(error), consulta))


def _arbol(cursor: duckdb.DuckDBPyConnection, sql: str, consulta: str) -> dict[str, Any]:
    """El árbol de la única sentencia de `sql`, sin ejecutarla."""
    texto = cursor.execute("SELECT json_serialize_sql(?::VARCHAR)", [sql]).fetchall()[0][0]
    try:
        arbol = json.loads(str(texto))
    except RecursionError:
        raise ParametroInvalido(sql_libre.MSG_ANIDADA) from None
    if arbol.get("error"):
        raise ParametroInvalido(
            sql_libre.traducir_error(
                "ParserException", str(arbol.get("error_message", "")), consulta
            )
        )
    if len(arbol["statements"]) != 1:
        raise ParametroInvalido(sql_libre.MSG_UNA_SENTENCIA)
    nodo: dict[str, Any] = arbol["statements"][0]["node"]
    return nodo


def _validar_sql(
    cursor: duckdb.DuckDBPyConnection,
    consulta: str,
    n: int,
    relacion_anterior: str,
    columnas: frozenset[str],
) -> str:
    """Valida la consulta del paso `n` y devuelve el texto que se puede ejecutar."""
    try:
        sentencias = cursor.extract_statements(consulta)
    except duckdb.Error as error:
        raise _traducido(error, consulta) from None
    sql_libre.comprobar_sentencias([s.type.name for s in sentencias], consulta)
    nodo = _arbol(cursor, consulta, consulta)
    sql_libre.validar(nodo, sql_libre.nombres_permitidos(n), columnas)
    envuelta = sql_libre.envolver(consulta, relacion_anterior)
    sql_libre.misma_consulta(nodo, _arbol(cursor, envuelta, consulta))
    return envuelta


def crear_sql(
    cursor: duckdb.DuckDBPyConnection,
    paso: PasoSQL,
    n: int,
    relacion_anterior: str,
    columnas: frozenset[str],
    aux: str,
    vista: str,
    max_filas: int,
) -> str:
    """Valida la consulta, guarda su resultado en la tabla `aux` y crea `vista` sobre ella.

    Devuelve el SELECT que se ejecutó (lo usa el script). Con una tabla se conserva el ORDER BY,
    `random()` no cambia al pasar de página y la consulta corre una sola vez.
    """
    consulta = sql_libre.limpiar(paso.consulta)
    envuelta = _validar_sql(cursor, consulta, n, relacion_anterior, columnas)
    try:
        envuelto = f"DESCRIBE SELECT * FROM (\n{envuelta}\n)"  # noqa: S608
        descripcion = cursor.execute(envuelto).fetchall()
        if not descripcion:
            raise ParametroInvalido("La consulta no devuelve columnas.")
        if len(descripcion) > MAX_COLUMNAS_SQL:
            raise ParametroInvalido(
                f"La consulta devuelve {miles(len(descripcion))} columnas; el máximo es "
                f"{miles(MAX_COLUMNAS_SQL)}."
            )
        sql = sql_libre.sql_del_resultado(envuelta, [(str(f[0]), str(f[1])) for f in descripcion])
        cursor.execute(f"CREATE TABLE {ident(aux)} AS {sql} LIMIT {int(max_filas) + 1}")
    except _ERRORES_DE_CONSULTA as error:
        raise _traducido(error, consulta) from None
    if contar(cursor, aux) > max_filas:
        raise ParametroInvalido(
            f"La consulta devuelve más de {miles(max_filas)} filas. Filtre o agrupe los datos."
        )
    cursor.execute(f"CREATE VIEW {ident(vista)} AS SELECT * FROM {ident(aux)}")  # noqa: S608
    return sql

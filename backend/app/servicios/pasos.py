"""Apoyo de los pasos del viaje: describir vistas, cargar el archivo de una unión (ADR 0005) y
crear un paso SQL (ADR 0007).

Una consulta SQL se analiza, planifica y ejecuta en un proceso aparte (`motor/aislado.py`); este
proceso solo valida el árbol que recibe. Las filas van y vuelven en archivos Arrow de una carpeta
temporal propia.

El archivo que se une nunca se adjunta ni se lee con la conexión de trabajo (E-012): se carga en
una conexión desechable propia y sus filas pasan por un lector de Arrow a la tabla `aux_N`.
"""

import dataclasses
import json
import re
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import pyarrow
import pyarrow.ipc

from app.conectores import cargar
from app.config import Config
from app.dominio import sql_libre
from app.dominio.pasos import columnas_de_union
from app.dominio.sql import ident
from app.errores import ArchivoInvalido, ParametroInvalido
from app.esquemas import Columna, PasoSQL, PasoUnir
from app.motor import aislado
from app.motor.conexion import abrir_conexion, tipo_contrato
from app.motor.corte import Corte
from app.servicios.formato import miles

MSG_UNION_MULTIPLICA = "La unión multiplica las filas: revise las columnas de unión."
MAX_COLUMNAS_SQL = 1000  # columnas del resultado de una consulta SQL
MAX_CARACTERES_CELDA = 1_000_000  # una celda enorme se mandaría entera al navegador
MSG_PROCESO = (
    "La consulta necesitó demasiada memoria o no se pudo completar. Pruebe con menos filas o con "
    "un cálculo más simple."
)
MSG_SIN_AISLAMIENTO = (
    "No se pudo preparar la ejecución aislada de la consulta. Cierre y vuelva a abrir la "
    "herramienta."
)
_MENSAJES_DEL_PROCESO = {
    "ArbolEnorme": "La consulta es demasiado compleja. Repártala en varios pasos.",
    "CeldaEnorme": "La consulta arma un texto de más de 1.000.000 de caracteres en una celda. "
    "Acórtelo con substr() o junte menos filas en cada texto.",
    "SalidaEnorme": "El resultado de la consulta ocupa demasiado espacio en disco. Filtre o "
    "agrupe los datos.",
}
# Errores de DuckDB que se deben a la consulta: se traducen nombrando lo que escribió la persona.
_ERRORES_DE_CONSULTA = frozenset(
    {
        "BinderException",
        "CatalogException",
        "ConversionException",
        "InvalidInputException",
        "NotImplementedException",
        "OutOfRangeException",
        "ParserException",
        "TypeMismatchException",
    }
)
# Tipos que Arrow no conserva: viajan como texto y se vuelven a convertir al llegar.
_VIAJAN_COMO_TEXTO = frozenset(
    {"HUGEINT", "UHUGEINT", "BIGNUM", "BIT", "TIME WITH TIME ZONE", "VARIANT", "GEOMETRY"}
)
# Tipos de las columnas de un resultado (los de `sql_libre.sql_del_resultado`).
_TIPO_DE_RESULTADO = re.compile(
    r"BOOLEAN|U?(TINY|SMALL)INT|U?INTEGER|U?BIGINT|FLOAT|DOUBLE|DATE|TIMESTAMP(_S|_MS|_NS)?|TIME"
    r"|UUID|VARCHAR|DECIMAL\([0-9]{1,2},[0-9]{1,2}\)"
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


def _carpeta_sql(config: Config) -> Path:
    return config.carpeta_temporal.with_name(config.carpeta_temporal.name + "_sql")


def limpiar_sql(config: Config) -> None:
    """Borra la carpeta temporal de las consultas SQL (no toca una carpeta de datos permitida)."""
    carpeta = _carpeta_sql(config)
    if carpeta not in config.carpetas:
        shutil.rmtree(carpeta, ignore_errors=True)


def _simbolos(consulta: str) -> list[tuple[int, bool]]:
    sql_libre.comprobar_caracteres(consulta)
    return [(int(p), t == duckdb.token_type.comment) for p, t in duckdb.tokenize(consulta)]


def _arbol(texto: str, consulta: str) -> dict[str, Any]:
    """El nodo de la única sentencia de un árbol de `json_serialize_sql`."""
    try:
        arbol = json.loads(texto)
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
    analisis: dict[str, Any],
    consulta: str,
    n: int,
    relacion_anterior: str,
    columnas: frozenset[str],
) -> tuple[frozenset[str], frozenset[str] | None]:
    """Valida la consulta del paso `n` con lo que devolvió `proceso_sql.analizar`. Devuelve las
    relaciones (`datos`, `paso_k`) que lee y las columnas que nombra (`None`: todas)."""
    sql_libre.comprobar_sentencias([str(s) for s in analisis["sentencias"]], consulta)
    suelta, envuelta = analisis["arboles"]
    nodo = _arbol(suelta, consulta)
    usados = sql_libre.validar(nodo, sql_libre.nombres_permitidos(n), columnas)
    sql_libre.misma_consulta(nodo, _arbol(envuelta, consulta))
    nombres = {"anterior": relacion_anterior, "origen": "datos"}
    return frozenset(nombres.get(u, u) for u in usados), sql_libre.columnas_nombradas(nodo)


def _exportar_entrada(
    cursor: duckdb.DuckDBPyConnection,
    relacion: str,
    final: str,
    ruta: Path,
    corte: Corte,
    nombradas: frozenset[str] | None = None,
) -> str:
    """Escribe `relacion` (con `final`: su ORDER BY, o `LIMIT 0` si la consulta no la lee) en un
    archivo Arrow, solo con las columnas `nombradas` (`None`: todas). Devuelve la lista de columnas
    con la que el hijo recupera los tipos."""
    salen, llegan = [], []
    todas = cursor.execute(f"DESCRIBE {ident(relacion)}").fetchall()
    if nombradas is not None:
        # Al menos una, para que `count(*)` cuente las filas.
        todas = [f for f in todas if str(f[0]).casefold() in nombradas] or todas[:1]
    for fila in todas:
        columna, tipo = ident(str(fila[0])), str(fila[1])
        como_texto = tipo in _VIAJAN_COMO_TEXTO
        salen.append(f"CAST({columna} AS VARCHAR) AS {columna}" if como_texto else columna)
        llegan.append(f"CAST({columna} AS {tipo}) AS {columna}")
    # El orden va adentro: afuera, un ORDER BY tomaría las columnas ya convertidas a texto.
    consulta = f"SELECT {', '.join(salen)} FROM (SELECT * FROM {ident(relacion)} {final})"  # noqa: S608
    lector = cursor.sql(consulta).to_arrow_reader(100_000)
    with (
        pyarrow.OSFile(str(ruta), "wb") as archivo,
        pyarrow.ipc.new_file(archivo, lector.schema) as w,
    ):
        for lote in lector:
            corte.comprobar()
            w.write_batch(lote)
    return ", ".join(llegan)


def _fallo_del_proceso(respuesta: dict[str, Any], consulta: str) -> Exception:
    clase, mensaje = str(respuesta.get("error")), str(respuesta.get("mensaje", ""))
    if clase == "OutOfMemoryException":
        return duckdb.OutOfMemoryException("sin memoria en el proceso de la consulta")
    if clase == "IOException":
        return duckdb.IOException("sin disco en el proceso de la consulta")
    if clase in _MENSAJES_DEL_PROCESO:
        return ParametroInvalido(_MENSAJES_DEL_PROCESO[clase])
    if clase in _ERRORES_DE_CONSULTA:
        return ParametroInvalido(sql_libre.traducir_error(clase, mensaje, consulta))
    return ParametroInvalido(MSG_PROCESO)


def _cargar_resultado(
    cursor: duckdb.DuckDBPyConnection, ruta: Path, tipos: list[str], aux: str
) -> None:
    """Crea `aux` desde el archivo que escribió el hijo, en el mismo orden y con sus tipos."""
    with pyarrow.OSFile(str(ruta), "rb") as archivo:
        lector = pyarrow.ipc.open_stream(archivo)
        columnas = []
        for nombre, tipo in zip(lector.schema.names, tipos, strict=True):
            if not _TIPO_DE_RESULTADO.fullmatch(tipo):
                raise ParametroInvalido(MSG_PROCESO)
            columnas.append(f"CAST({ident(nombre)} AS {tipo}) AS {ident(nombre)}")
        cursor.register("resultado_sql", lector)
        try:
            cursor.execute(
                f"CREATE TABLE {ident(aux)} AS SELECT {', '.join(columnas)} FROM resultado_sql"  # noqa: S608
            )
        finally:
            cursor.unregister("resultado_sql")


def crear_sql(
    config: Config,
    cursor: duckdb.DuckDBPyConnection,
    paso: PasoSQL,
    n: int,
    relacion_anterior: str,
    columnas: frozenset[str],
    aux: str,
    vista: str,
    orden: Callable[[str], str],
    corte: Corte,
) -> str:
    """Valida y ejecuta la consulta con un proceso aparte, guarda su resultado en la tabla `aux` y
    crea `vista` sobre ella. `orden(relacion)` es el ORDER BY con el que la persona ve esa relación.

    Devuelve el SELECT que se ejecutó (lo usa el script). Con una tabla se conserva el ORDER BY,
    `random()` no cambia al pasar de página y la consulta corre una sola vez.
    """
    consulta = sql_libre.limpiar(paso.consulta, _simbolos(paso.consulta))
    envuelta = sql_libre.envolver(consulta, relacion_anterior)
    raiz = _carpeta_sql(config)
    raiz.mkdir(parents=True, exist_ok=True)
    carpeta = Path(tempfile.mkdtemp(prefix="paso_", dir=raiz))
    try:
        zona = cursor.execute("SELECT current_setting('TimeZone')").fetchall()[0][0]
        memoria = aislado.memoria_del_hijo(config.memoria_duckdb)
        inicio = {
            "consulta": consulta,
            "envuelta": envuelta,
            "memoria": memoria,
            "tope_proceso": memoria + aislado.MARGEN_PROCESO,
            "temporal": str(carpeta / "tmp"),
            "max_temporal": config.max_temp_duckdb,
            "max_salida": aislado.bytes_de(config.max_temp_duckdb),
            "zona": str(zona),
            "max_columnas": MAX_COLUMNAS_SQL,
            "max_celda": MAX_CARACTERES_CELDA,
            "max_filas": config.max_filas_union,
        }
        salida = carpeta / "resultado.arrow"
        with aislado.ProcesoSql(carpeta, memoria + aislado.MARGEN_PROCESO) as proceso:

            def pedir(pedido: dict[str, Any]) -> dict[str, Any]:
                respuesta = proceso.pedir(pedido, corte)
                if "error" in respuesta:
                    raise _fallo_del_proceso(respuesta, consulta)
                return respuesta

            usadas, nombradas = _validar_sql(
                pedir(inicio), consulta, n, relacion_anterior, columnas
            )
            relaciones = []
            # La envoltura nombra la relación anterior y `datos` aunque la consulta no las lea.
            for nombre in sorted(usadas | {relacion_anterior, "datos"}):
                archivo = carpeta / f"{nombre}.arrow"
                final = orden(nombre) if nombre in usadas else "LIMIT 0"
                seleccion = _exportar_entrada(cursor, nombre, final, archivo, corte, nombradas)
                relaciones.append(
                    {"nombre": nombre, "archivo": str(archivo), "seleccion": seleccion}
                )
            respuesta = pedir({"relaciones": relaciones})
            cantidad = int(respuesta["cantidad"])
            if cantidad == 0:
                raise ParametroInvalido("La consulta no devuelve columnas.")
            if cantidad > MAX_COLUMNAS_SQL:
                raise ParametroInvalido(
                    f"La consulta devuelve {miles(cantidad)} columnas; el máximo es "
                    f"{miles(MAX_COLUMNAS_SQL)}."
                )
            sql = sql_libre.sql_del_resultado(
                envuelta, [(str(c), str(t)) for c, t in respuesta["columnas"]]
            )
            respuesta = pedir({"sql": sql, "salida": str(salida)})
        if int(respuesta["filas"]) > config.max_filas_union:
            raise ParametroInvalido(
                f"La consulta devuelve más de {miles(config.max_filas_union)} filas. Filtre o "
                "agrupe los datos."
            )
        _cargar_resultado(cursor, salida, [str(t) for t in respuesta["tipos"]], aux)
    except aislado.SinAislamiento:
        raise ParametroInvalido(MSG_SIN_AISLAMIENTO) from None
    except aislado.ProcesoMuerto:
        raise ParametroInvalido(MSG_PROCESO) from None
    except pyarrow.ArrowException:
        corte.comprobar()  # si se cortó, se informa como corte
        raise ParametroInvalido(MSG_PROCESO) from None
    except OSError:
        raise duckdb.IOException("sin disco al preparar la consulta") from None
    finally:
        limpiar_sql(config)
    cursor.execute(f"CREATE VIEW {ident(vista)} AS SELECT * FROM {ident(aux)}")  # noqa: S608
    return sql

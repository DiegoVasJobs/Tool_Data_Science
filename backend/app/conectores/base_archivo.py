"""Bases de datos en un archivo: SQLite y DuckDB, abiertas en solo lectura.

Orden de seguridad (el mismo en `tablas` y en `cargar`):
1. `ATTACH` del archivo en solo lectura.
2. `SET enable_external_access = false` antes de leer cualquier dato: un `.duckdb` puede traer
   vistas o macros que leen otros archivos del disco, y así no pueden hacerlo.
3. Se listan solo las tablas base con `duckdb_tables()` (nunca vistas ni macros).
4. Las filas de la tabla pedida pasan por lotes de Arrow a `datos`. El nombre pedido se busca
   en la lista generada: nunca se interpreta ni se pega texto libre en el SQL.
5. La conexión desechable se cierra; el archivo nunca se adjunta a la conexión de trabajo.
"""

# ruff: noqa: S608
# Justificación: el SQL usa solo identificadores que salen de `duckdb_tables()` y se citan con
# dominio.sql.ident. El texto que escribe la persona usuaria nunca se pega en una sentencia.

import contextlib
import dataclasses
import shutil
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import duckdb

from app.config import Config
from app.dominio.sql import ident
from app.errores import ArchivoInvalido, Ocupado, ParametroInvalido
from app.esquemas import Formato
from app.motor.conexion import abrir_conexion
from app.motor.corte import Corte

_MOTIVO_BASE_INVALIDA = (
    "no es una base de datos válida, está dañada o es de una versión no compatible."
)
_CABECERA_SQLITE = b"SQLite format 3\x00"
_MSG_SIN_EXTENSION = (
    "Falta la extensión de SQLite de DuckDB. Ejecute una vez `uv run python -m app.preparar`."
)


# Una sola conexión desechable a la vez: cada una tiene su propio tope de memoria, así que sin
# esto un pedido de tablas y una apertura en paralelo podrían sumar el doble de memoria.
_DESECHABLES = threading.Semaphore(1)
# Segundos que se espera la conexión desechable antes de responder «hay otra lectura en curso»: sin
# límite, una lectura larga (por ejemplo, copiar una tabla grande) dejaría esperando a las demás.
ESPERA_DESECHABLE = 10.0
MSG_DESECHABLE_OCUPADA = "Hay otra lectura en curso; intente de nuevo en un momento."


def _carpeta_desechable(config: Config) -> Path:
    return config.carpeta_temporal.with_name(config.carpeta_temporal.name + "_desechable")


def limpiar_desechable(config: Config) -> None:
    """Borra la carpeta temporal de las conexiones desechables (al arrancar: pudo quedar de un
    proceso que se cortó). No toca una carpeta que sea a la vez una carpeta de datos permitida."""
    carpeta = _carpeta_desechable(config)
    if carpeta not in config.carpetas:
        shutil.rmtree(carpeta, ignore_errors=True)


@contextmanager
def desechable(
    config: Config, corte: Corte | None = None, fraccion_memoria: float = 1.0
) -> Iterator[duckdb.DuckDBPyConnection]:
    """Conexión aparte para leer el archivo, con su propia carpeta temporal.

    La carpeta es hermana de la del archivo abierto: cerrar o abrir un archivo vacía aquella y no
    toca esta, que se vacía al terminar (solo hay una conexión desechable a la vez). Si otra
    lectura la tiene más de `ESPERA_DESECHABLE` segundos, lanza `Ocupado`. Con `corte`, la
    conexión queda registrada para poder interrumpirla desde otro hilo. `fraccion_memoria` es la
    parte del límite de memoria configurado que usa (una unión usa la mitad).
    """
    carpeta = _carpeta_desechable(config)
    if not _DESECHABLES.acquire(timeout=ESPERA_DESECHABLE):
        raise Ocupado(MSG_DESECHABLE_OCUPADA)
    try:
        con = abrir_conexion(
            dataclasses.replace(config, carpeta_temporal=carpeta), fraccion_memoria=fraccion_memoria
        )
        try:
            with corte.registrar(con) if corte is not None else contextlib.nullcontext():
                yield con
        finally:
            con.close()
            limpiar_desechable(config)
    finally:
        _DESECHABLES.release()


def _no_se_pudo(ruta: Path, motivo: str) -> ArchivoInvalido:
    # Mismo formato que `cargar.no_se_pudo`; solo el nombre del archivo, nunca la ruta completa.
    return ArchivoInvalido(f"No se pudo leer el archivo «{ruta.name}»: {motivo}")


def tipo_de_base(ruta: Path, formato: Formato) -> Formato:
    """Formato real: para `.db` se decide por la cabecera; el resto, por la extensión."""
    if ruta.suffix.lower() != ".db":
        return formato
    try:
        with ruta.open("rb") as archivo:
            cabecera = archivo.read(16)
    except OSError as error:
        raise _no_se_pudo(ruta, "no se pudo abrir el archivo.") from error
    if cabecera.startswith(_CABECERA_SQLITE):
        return "sqlite"
    if cabecera[8:12] == b"DUCK":
        return "duckdb"
    raise _no_se_pudo(ruta, "no es una base de datos SQLite ni DuckDB.")


def _adjuntar(con: duckdb.DuckDBPyConnection, ruta: Path, formato: Formato) -> None:
    """Adjunta el archivo como `fuente` en solo lectura y corta el acceso a archivos y red."""
    if formato == "sqlite":
        try:
            con.execute("LOAD sqlite")
        except duckdb.Error as error:
            raise ArchivoInvalido(_MSG_SIN_EXTENSION) from error
    try:
        if formato == "sqlite":
            con.execute("ATTACH ? AS fuente (TYPE sqlite, READ_ONLY)", [str(ruta)])
        else:
            con.execute("ATTACH ? AS fuente (READ_ONLY)", [str(ruta)])
    except duckdb.Error as error:
        raise _no_se_pudo(ruta, _MOTIVO_BASE_INVALIDA) from error
    # Antes de leer cualquier dato (ver el encabezado del módulo).
    con.execute("SET enable_external_access = false")


def _listar(
    con: duckdb.DuckDBPyConnection, ruta: Path, formato: Formato
) -> dict[str, tuple[str, str]]:
    """Tablas base de `fuente`: nombre mostrado → (esquema, tabla). `main` primero."""
    try:
        filas = con.execute(
            "SELECT schema_name, table_name FROM duckdb_tables() "
            "WHERE database_name = 'fuente' AND NOT internal AND NOT temporary "
            "ORDER BY schema_name <> 'main', schema_name, table_name"
        ).fetchall()
    except duckdb.Error as error:
        raise _no_se_pudo(ruta, _MOTIVO_BASE_INVALIDA) from error
    resultado: dict[str, tuple[str, str]] = {}
    for esquema, tabla in filas:
        if formato == "sqlite" and str(tabla).startswith("sqlite_"):
            continue  # tablas internas de SQLite (por ejemplo sqlite_sequence)
        # Una tabla de `main` con un punto en el nombre lleva el esquema, para que no se confunda
        # con la tabla de otro esquema (por ejemplo `a.b` en main frente a `b` en el esquema `a`).
        nombre = str(tabla) if esquema == "main" and "." not in str(tabla) else f"{esquema}.{tabla}"
        resultado[nombre] = (str(esquema), str(tabla))
    return resultado


def tablas(ruta: Path, formato: Formato, config: Config) -> list[str]:
    """Nombres de las tablas de la base, en orden. Usa su propia conexión."""
    with desechable(config) as con:
        _adjuntar(con, ruta, formato)
        encontradas = list(_listar(con, ruta, formato))
    if not encontradas:
        raise _no_se_pudo(ruta, "la base no tiene tablas.")
    return encontradas


def cargar(
    con: duckdb.DuckDBPyConnection,
    ruta: Path,
    formato: Formato,
    tabla: str | None,
    config: Config,
    corte: Corte | None = None,
    fraccion_memoria: float = 1.0,
) -> str:
    """Crea `datos` con la tabla pedida (la primera por defecto) y devuelve su nombre.

    El archivo del usuario nunca se adjunta a `con`: se adjunta a una conexión desechable, y a
    `con` solo llegan las filas, por lotes de Arrow. Así `con`, ya bloqueada, no tiene el archivo
    en su lista de rutas permitidas y no se puede volver a adjuntar (con escritura, por ejemplo).
    `corte` y `fraccion_memoria` son los de `desechable`.
    """
    with desechable(config, corte, fraccion_memoria) as fuente:
        try:
            _adjuntar(fuente, ruta, formato)
            encontradas = _listar(fuente, ruta, formato)
            if not encontradas:
                raise _no_se_pudo(ruta, "la base no tiene tablas.")
            if tabla is None:
                tabla = next(iter(encontradas))
            elif tabla not in encontradas:
                raise ParametroInvalido(f"El archivo «{ruta.name}» no tiene la tabla «{tabla}».")
            esquema, nombre = encontradas[tabla]
            lector = fuente.sql(
                f"SELECT * FROM fuente.{ident(esquema)}.{ident(nombre)}"
            ).to_arrow_reader()
            con.register("origen_base", lector)
            try:
                crear_datos(con, "origen_base", [])
            finally:
                con.unregister("origen_base")
        except duckdb.InterruptException:
            raise
        except duckdb.Error as error:
            raise _no_se_pudo(ruta, f"no se pudo leer la tabla «{tabla}».") from error
    return tabla


def columnas(
    ruta: Path, formato: Formato, tabla: str | None, config: Config, corte: Corte | None = None
) -> list[tuple[str, str]]:
    """(nombre, tipo de DuckDB) de las columnas de la tabla pedida (la primera por defecto), sin
    copiar sus filas. Mismas reglas de seguridad y de nombres que `cargar`."""
    with desechable(config, corte) as fuente:
        try:
            _adjuntar(fuente, ruta, formato)
            encontradas = _listar(fuente, ruta, formato)
            if not encontradas:
                raise _no_se_pudo(ruta, "la base no tiene tablas.")
            if tabla is None:
                tabla = next(iter(encontradas))
            elif tabla not in encontradas:
                raise ParametroInvalido(f"El archivo «{ruta.name}» no tiene la tabla «{tabla}».")
            esquema, nombre = encontradas[tabla]
            descripcion = fuente.execute(
                f"DESCRIBE SELECT * FROM fuente.{ident(esquema)}.{ident(nombre)}"
            ).fetchall()
        except duckdb.InterruptException:
            raise
        except duckdb.Error as error:
            raise _no_se_pudo(ruta, f"no se pudo leer la tabla «{tabla}».") from error
    return [(str(f[0]), str(f[1])) for f in descripcion]


def _es_anidado(tipo: str) -> bool:
    return tipo.startswith(("STRUCT(", "MAP(", "UNION(")) or tipo.endswith("]")


def crear_datos(con: duckdb.DuckDBPyConnection, origen: str, parametros: list[str]) -> None:
    """Crea `datos` desde `origen` (nombre de tabla o función de tabla ya armada con constantes).

    Las columnas anidadas (STRUCT, LIST, MAP) pasan a texto JSON; una columna de solo nulos pasa
    a texto. `parametros` son los valores de los `?` de `origen`.
    """
    descripcion = con.execute(f"DESCRIBE SELECT * FROM {origen}", parametros).fetchall()
    columnas: list[str] = []
    for nombre, tipo in ((str(f[0]), str(f[1])) for f in descripcion):
        col = ident(nombre)
        if _es_anidado(tipo):
            columnas.append(f"to_json({col})::VARCHAR AS {col}")
        elif tipo == '"NULL"':
            columnas.append(f"CAST({col} AS VARCHAR) AS {col}")
        else:
            columnas.append(col)
    seleccion = ", ".join(columnas) if columnas else "*"
    con.execute(f"CREATE TABLE datos AS SELECT {seleccion} FROM {origen}", parametros)

"""Bases de datos en servidores (PostgreSQL, MySQL/MariaDB y SQL Server), en solo lectura.

Ver ADR 0004. La herramienta no ejecuta SQL libre: solo el `SELECT` que arma aquí, con nombres que
salen de la lista del inspector de SQLAlchemy y citados por SQLAlchemy. Las filas pasan por lotes
de Arrow a la tabla `datos` de DuckDB, sin cargar la tabla completa en memoria.

Los errores del driver nunca salen tal cual: su texto puede incluir el servidor, el usuario o
parte de la contraseña. Se responde siempre con una frase fija.
"""

import contextlib
import datetime
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

import duckdb
import pyarrow as pa
from sqlalchemy import URL, Engine, create_engine, inspect, select
from sqlalchemy import column as sa_column
from sqlalchemy import table as sa_table
from sqlalchemy.engine import Inspector
from sqlalchemy.pool import NullPool
from sqlalchemy.sql import sqltypes

from app.config import Config
from app.errores import ArchivoInvalido, ConexionFallida, ErrorUsuario
from app.esquemas import Conexion, MotorBD, TablaBD

SEGUNDOS_CONEXION = 10
FILAS_POR_LOTE = 50_000
_DRIVERS: dict[MotorBD, str] = {
    "postgresql": "postgresql+psycopg",
    "mysql": "mysql+pymysql",
    "sqlserver": "mssql+pymssql",
}
# Esquemas del sistema que no se listan (en minúsculas).
_ESQUEMAS_SISTEMA = {
    "information_schema",
    "pg_catalog",
    "pg_toast",
    "mysql",
    "performance_schema",
    "sys",
    "guest",
}
MSG_NO_CONECTO = "No se pudo conectar: revise servidor, puerto, usuario y contraseña."
MSG_NO_LEYO = (
    "No se pudo leer la tabla de la base. Revise que la conexión siga activa y que el usuario "
    "tenga permiso de lectura."
)


@contextlib.contextmanager
def _sin_filtrar(mensaje: str) -> Iterator[None]:
    """Convierte cualquier fallo del driver o de SQLAlchemy en una frase fija.

    Se captura `Exception` a propósito: algunos drivers lanzan errores propios sin envolver y su
    texto puede traer datos de acceso. `from None` también quita el error original del traceback.
    """
    try:
        yield
    except ErrorUsuario:
        raise
    except Exception:
        raise ConexionFallida(mensaje) from None


def parametros_motor(
    conexion: Conexion, contrasena: str | None, config: Config
) -> tuple[URL, dict[str, Any]]:
    """URL y `connect_args` de cada motor: solo lectura y tiempos máximos (ver ADR 0004)."""
    url = URL.create(
        _DRIVERS[conexion.motor],
        username=conexion.usuario,
        password=contrasena or None,
        host=conexion.servidor,
        port=conexion.puerto,
        database=conexion.base,
    )
    segundos = config.segundos_consulta_bd
    args: dict[str, Any]
    if conexion.motor == "postgresql":
        args = {
            "connect_timeout": SEGUNDOS_CONEXION,
            "options": (
                f"-c default_transaction_read_only=on -c statement_timeout={segundos * 1000}"
            ),
        }
    elif conexion.motor == "mysql":
        args = {
            "connect_timeout": SEGUNDOS_CONEXION,
            "read_timeout": segundos,
            "init_command": "SET SESSION TRANSACTION READ ONLY",
        }
    else:
        # SQL Server no tiene solo lectura de sesión: la herramienta solo ejecuta los SELECT que
        # arma y termina cada conexión con ROLLBACK.
        args = {"login_timeout": SEGUNDOS_CONEXION, "timeout": segundos}
    return url, args


def crear_motor(conexion: Conexion, contrasena: str | None, config: Config) -> Engine:
    """Motor de SQLAlchemy en solo lectura y con tiempos máximos, sin pool de conexiones.

    Cada operación abre su conexión y se desecha el motor al terminar (`motor.dispose()`).
    """
    url, args = parametros_motor(conexion, contrasena, config)
    with _sin_filtrar(MSG_NO_CONECTO):
        return create_engine(url, poolclass=NullPool, connect_args=args)


def probar(motor: Engine) -> None:
    """Abre una conexión y ejecuta una consulta trivial. Lanza ConexionFallida si no responde."""
    with _sin_filtrar(MSG_NO_CONECTO), motor.connect() as conexion:
        conexion.execute(select(1))
        conexion.rollback()


def _esquemas(inspector: Inspector) -> list[str]:
    if inspector.dialect.name == "mysql":
        # En MySQL el «esquema» es la base: solo la de la conexión.
        actual = inspector.default_schema_name
        return [actual] if actual else []
    sql_server = inspector.dialect.name == "mssql"
    return [
        e
        for e in inspector.get_schema_names()
        if e.lower() not in _ESQUEMAS_SISTEMA
        and not e.lower().startswith(("pg_temp", "pg_toast"))
        and not (sql_server and e.lower().startswith("db_"))
    ]


def listar_tablas(motor: Engine) -> list[TablaBD]:
    """Tablas y vistas de la base, sin esquemas del sistema, ordenadas por esquema y nombre."""
    with _sin_filtrar(MSG_NO_CONECTO), motor.connect() as conexion:
        inspector = inspect(conexion)
        encontradas: set[tuple[str, str]] = set()
        for esquema in _esquemas(inspector):
            nombres = [
                *inspector.get_table_names(schema=esquema),
                *inspector.get_view_names(schema=esquema),
            ]
            encontradas.update((esquema, n) for n in nombres)
        conexion.rollback()
    return [TablaBD(esquema=e, nombre=n) for e, n in sorted(encontradas)]


# --- Copia a DuckDB --------------------------------------------------------------------------


@dataclass(frozen=True)
class ResultadoCopia:
    filas: int
    hay_mas: bool  # la tabla tiene más filas que el límite pedido
    binarias: list[str]  # columnas que no se copiaron por ser binarias


_BINARIOS = (sqltypes.LargeBinary, sqltypes._Binary)  # noqa: SLF001


def _clase(tipo: Any) -> str:
    """Clase de copia de una columna según su tipo de SQLAlchemy."""
    if isinstance(tipo, _BINARIOS):
        return "binario"
    if isinstance(tipo, sqltypes.Boolean):
        return "bool"
    if isinstance(tipo, sqltypes.Integer):
        return "int"
    if isinstance(tipo, sqltypes.Numeric | sqltypes.Float):  # Float y Double no son Numeric
        return "float"
    if isinstance(tipo, sqltypes.DateTime):
        return "ts"
    if isinstance(tipo, sqltypes.Date):
        return "date"
    return "str"


_TIPO_ARROW: dict[str, pa.DataType] = {
    "int": pa.int64(),
    "float": pa.float64(),
    "bool": pa.bool_(),
    "date": pa.date32(),
    "ts": pa.timestamp("us"),
    "str": pa.string(),
}


def _a_texto(v: Any) -> str:
    if isinstance(v, dict | list):
        return json.dumps(v, ensure_ascii=False, default=str)
    return str(v)


def _a_fecha(v: Any) -> datetime.date:
    if isinstance(v, str):
        return datetime.date.fromisoformat(v)
    return v.date() if isinstance(v, datetime.datetime) else v  # type: ignore[no-any-return]


def _a_ts(v: Any) -> datetime.datetime:
    if isinstance(v, str):
        v = datetime.datetime.fromisoformat(v)
    elif not isinstance(v, datetime.datetime):
        v = datetime.datetime(v.year, v.month, v.day)
    if v.tzinfo is not None:  # con zona horaria: se guarda en UTC
        v = v.astimezone(datetime.UTC).replace(tzinfo=None)
    return v  # type: ignore[no-any-return]


_CONVERSORES: dict[str, Callable[[Any], Any]] = {
    "int": int,
    "float": float,
    "bool": bool,
    "date": _a_fecha,
    "ts": _a_ts,
    "str": _a_texto,
}


def _a_arrow(filas: list[Any], clases: list[str], nombres: list[str]) -> pa.Table:
    """Lote de filas de la base → tabla de Arrow con el esquema fijo de las columnas."""
    esquema = pa.schema([(n, _TIPO_ARROW[c]) for n, c in zip(nombres, clases, strict=True)])
    columnas = list(zip(*filas, strict=True))
    arreglos = []
    for valores, clase in zip(columnas, clases, strict=True):
        conv = _CONVERSORES[clase]
        valores_convertidos = [None if v is None else conv(v) for v in valores]
        arreglos.append(pa.array(valores_convertidos, _TIPO_ARROW[clase]))
    return pa.Table.from_arrays(arreglos, schema=esquema)


def copiar_tabla(
    motor: Engine, esquema: str, tabla: str, limite: int | None, con: duckdb.DuckDBPyConnection
) -> ResultadoCopia:
    """Crea `datos` en `con` con la tabla `esquema.tabla` (ya validada contra `listar_tablas`).

    `limite` = cuántas filas copiar (las primeras que entrega la base); None = todas. Se piden
    `limite + 1` para saber si hay más, sin `count(*)`. Se lee por partes de 50.000 filas.
    """
    with _sin_filtrar(MSG_NO_LEYO), motor.connect() as conexion:
        columnas = inspect(conexion).get_columns(tabla, schema=esquema)
        binarias = [str(c["name"]) for c in columnas if _clase(c["type"]) == "binario"]
        copiadas = [c for c in columnas if _clase(c["type"]) != "binario"]
        if not copiadas:
            raise ArchivoInvalido(
                f"No se pudo leer la tabla «{esquema}.{tabla}»: no tiene columnas."
            )
        nombres = [str(c["name"]) for c in copiadas]
        clases = [_clase(c["type"]) for c in copiadas]
        consulta = select(
            sa_table(tabla, *[sa_column(c["name"], c["type"]) for c in copiadas], schema=esquema)
        )
        if limite is not None:
            consulta = consulta.limit(limite + 1)
        consulta = consulta.execution_options(stream_results=True, yield_per=FILAS_POR_LOTE)

        # `datos` se crea vacía con el esquema fijo; así existe aunque la tabla no tenga filas.
        vacia = pa.Table.from_arrays(
            [pa.array([], _TIPO_ARROW[c]) for c in clases],
            schema=pa.schema([(n, _TIPO_ARROW[c]) for n, c in zip(nombres, clases, strict=True)]),
        )
        _ejecutar(con, "CREATE TABLE datos AS SELECT * FROM lote_bd", vacia)

        total = 0
        hay_mas = False
        for parte in conexion.execute(consulta).partitions():
            filas = list(parte)
            if limite is not None and total + len(filas) > limite:
                filas = filas[: limite - total]
                hay_mas = True
            if filas:
                try:
                    lote = _a_arrow(filas, clases, nombres)
                except (ValueError, TypeError, ArithmeticError, pa.ArrowException):
                    raise ArchivoInvalido(
                        f"No se pudo copiar la tabla «{esquema}.{tabla}»: un valor no coincide "
                        "con el tipo de su columna."
                    ) from None
                _ejecutar(con, "INSERT INTO datos SELECT * FROM lote_bd", lote)
                total += len(filas)
            if hay_mas:
                break
        conexion.rollback()
    return ResultadoCopia(filas=total, hay_mas=hay_mas, binarias=binarias)


def _ejecutar(con: duckdb.DuckDBPyConnection, sql: str, lote: pa.Table) -> None:
    con.register("lote_bd", lote)
    try:
        con.execute(sql)
    finally:
        con.unregister("lote_bd")

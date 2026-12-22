"""Conexión de DuckDB por archivo abierto: límites, bloqueo, nombres seguros y valores de salida.

Ver ADR 0002, punto 5: la conexión se bloquea después de cargar y no se arma SQL libre.
"""

import datetime
import math
import shutil
from decimal import Decimal
from typing import Any

import duckdb

from app.api.esquemas import TipoColumna, Valor
from app.config import Config


def vaciar_temporal(config: Config) -> None:
    """Borra el contenido de la carpeta temporal de DuckDB (queda la carpeta, vacía).

    No toca una carpeta que sea a la vez una carpeta de datos permitida.
    """
    carpeta = config.carpeta_temporal
    if carpeta in config.carpetas or not carpeta.is_dir():
        return
    for entrada in carpeta.iterdir():
        if entrada.is_dir() and not entrada.is_symlink():
            shutil.rmtree(entrada, ignore_errors=True)
        else:
            entrada.unlink(missing_ok=True)


def abrir_conexion(config: Config) -> duckdb.DuckDBPyConnection:
    """Conexión en memoria sin descargas ni extensiones solas, con memoria y disco limitados."""
    config.carpeta_temporal.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(
        ":memory:",
        config={
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
            "memory_limit": config.memoria_duckdb,
        },
    )
    # max_temp_directory_size se ignora dentro de connect(); hay que usar SET (doc. de DuckDB 2.0).
    con.execute("SET temp_directory = ?", [str(config.carpeta_temporal)])
    con.execute("SET max_temp_directory_size = ?", [config.max_temp_duckdb])
    return con


def bloquear(con: duckdb.DuckDBPyConnection) -> None:
    """Después de cargar: sin acceso a archivos ni red y sin poder cambiar la configuración."""
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")


def ident(nombre: str) -> str:
    """Cita un nombre de columna como identificador (comillas dobles, duplicando las internas).

    Solo se usa con nombres que ya se validaron contra las columnas de la tabla.
    """
    return '"' + nombre.replace('"', '""') + '"'


def tipo_contrato(tipo_sql: str) -> TipoColumna:
    """Traduce el tipo de DuckDB al tipo del contrato de la API."""
    tipo = tipo_sql.upper()
    if tipo.startswith("TIMESTAMP") or tipo == "DATE":
        return "fecha"
    if tipo == "BOOLEAN":
        return "booleano"
    if tipo in ("DOUBLE", "FLOAT", "REAL") or tipo.startswith("DECIMAL"):
        return "decimal"
    if tipo in (
        "TINYINT",
        "SMALLINT",
        "INTEGER",
        "BIGINT",
        "HUGEINT",
        "UTINYINT",
        "USMALLINT",
        "UINTEGER",
        "UBIGINT",
        "UHUGEINT",
    ):
        return "entero"
    return "texto"


def normalizar(valor: Any) -> Valor:
    """Valor de una celda listo para JSON: fechas como texto ISO, NaN e infinito como None."""
    if valor is None or isinstance(valor, bool | int | str):
        return valor
    if isinstance(valor, datetime.datetime):
        return valor.isoformat()
    if isinstance(valor, datetime.date):
        return valor.isoformat()
    if isinstance(valor, float | Decimal):
        numero = float(valor)
        return numero if math.isfinite(numero) else None
    return str(valor)

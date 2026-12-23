"""Conexión de DuckDB por archivo abierto: límites, bloqueo, nombres seguros y valores de salida.

Ver ADR 0002, punto 5: la conexión se bloquea después de cargar y no se arma SQL libre.
"""

import datetime
import math
import re
import shutil
from decimal import Decimal
from typing import Any

import duckdb

from app.config import Config
from app.esquemas import TipoColumna, Valor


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


_UNIDADES_BYTES = {"B": 1, "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3, "TiB": 1024**4}
MAX_CARACTERES_VISTA = 10_000  # por celda; una página con muchas columnas de texto muestra menos
AVISO_RECORTE = "… (texto recortado)"


def _fraccion_de_memoria(con: duckdb.DuckDBPyConnection, fraccion: float) -> None:
    """Deja el `memory_limit` de la conexión en esa fracción de lo configurado."""
    actual = str(con.execute("SELECT current_setting('memory_limit')").fetchall()[0][0])
    partes = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*([KMGT]?i?B)\s*", actual)
    if partes is None or partes.group(2) not in _UNIDADES_BYTES:
        return  # formato desconocido: se deja el límite completo
    limite = int(float(partes.group(1)) * _UNIDADES_BYTES[partes.group(2)] * fraccion)
    con.execute("SET memory_limit = ?", [f"{max(limite, 1)}B"])


def abrir_conexion(config: Config, fraccion_memoria: float = 1.0) -> duckdb.DuckDBPyConnection:
    """Conexión en memoria sin descargas ni extensiones solas, con memoria y disco limitados.

    `fraccion_memoria` < 1 deja la conexión con solo esa parte del límite de memoria configurado
    (las conexiones auxiliares suman su memoria a la de la principal).
    """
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
    if fraccion_memoria < 1.0:
        _fraccion_de_memoria(con, fraccion_memoria)
    return con


def bloquear(con: duckdb.DuckDBPyConnection) -> None:
    """Después de cargar: sin acceso a archivos ni red y sin poder cambiar la configuración."""
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")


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


def para_mostrar(valor: Any) -> Valor:
    """Como `normalizar`, con los textos muy largos recortados, sea cual sea su tipo original (una
    lista o un binario también llegan como texto). Uno que ya viene recortado queda igual."""
    normal = normalizar(valor)
    if isinstance(normal, str) and len(normal) > MAX_CARACTERES_VISTA + len(AVISO_RECORTE):
        return normal[:MAX_CARACTERES_VISTA] + AVISO_RECORTE
    return normal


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

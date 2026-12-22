# ruff: noqa: S608
# Justificación: el SQL se arma solo con nombres de columna constantes, enteros convertidos con
# int() y la ruta con comillas escapadas; ningún valor externo llega sin validar.
"""DuckDB sobre una vista del archivo: relee el archivo en cada operación."""

import os
from pathlib import Path
from typing import Any

import duckdb

from motores import comun
from motores.comun import Perfil, PerfilColumna

NOMBRE = "duckdb_archivo"

_TIPOS_SQL = {
    "id": "BIGINT",
    "monto": "DOUBLE",
    "categoria": "VARCHAR",
    "texto": "VARCHAR",
    "fecha": "DATE",
    "activo": "BOOLEAN",
}


def conectar() -> duckdb.DuckDBPyConnection:
    """Conexión en memoria sin descargar ni cargar extensiones solas y con paso a disco."""
    comun.TEMP_DUCKDB.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(
        ":memory:",
        config={
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
            # Por debajo del límite del vigilante de medir.py, para que DuckDB pase a disco
            # antes de que lo corten. Se ajusta con MEDIR_DUCKDB_MEMORIA (por ejemplo "1500MB").
            "memory_limit": os.environ.get("MEDIR_DUCKDB_MEMORIA", "4GB"),
            "temp_directory": comun.TEMP_DUCKDB.as_posix(),
        },
    )


def seleccion(con: duckdb.DuckDBPyConnection, ruta: Path) -> str:
    """Devuelve un SELECT sobre el archivo con los tipos canónicos."""
    formato = comun.formato(ruta)
    origen = ruta.as_posix().replace("'", "''")
    if formato == "csv":
        tipos = ", ".join(f"'{c}': '{t}'" for c, t in _TIPOS_SQL.items())
        return f"SELECT * FROM read_csv('{origen}', header = true, types = {{{tipos}}})"
    if formato == "parquet":
        return f"SELECT * FROM read_parquet('{origen}')"
    con.execute("LOAD excel")
    columnas = ", ".join(f"CAST({c} AS {t}) AS {c}" for c, t in _TIPOS_SQL.items())
    return f"SELECT {columnas} FROM read_xlsx('{origen}', empty_as_varchar = true)"


def abrir(ruta: Path) -> duckdb.DuckDBPyConnection:
    con = conectar()
    con.execute(f"CREATE VIEW datos AS {seleccion(con, ruta)}")
    return con


def _consultar(con: duckdb.DuckDBPyConnection, sql: str, *parametros: Any) -> list[tuple[Any, ...]]:
    return con.execute(sql, list(parametros)).fetchall()


def filas(datos: duckdb.DuckDBPyConnection) -> int:
    return int(_consultar(datos, "SELECT count(*) FROM datos")[0][0])


def perfil(datos: duckdb.DuckDBPyConnection) -> Perfil:
    partes = ["count(*)"]
    for nombre, tipo in comun.ESQUEMA.items():
        partes += [f"count(*) - count({nombre})", f"count(DISTINCT {nombre})"]
        if tipo in ("entero", "decimal", "fecha"):
            partes += [f"min({nombre})", f"max({nombre})"]
        if tipo in ("entero", "decimal"):
            partes.append(f"avg({nombre})")
    base = iter(_consultar(datos, f"SELECT {', '.join(partes)} FROM datos")[0])
    total = next(base)
    columnas: dict[str, PerfilColumna] = {}
    for nombre, tipo in comun.ESQUEMA.items():
        nulos, unicos = next(base), next(base)
        minimo = maximo = media = None
        if tipo in ("entero", "decimal", "fecha"):
            minimo, maximo = next(base), next(base)
        if tipo in ("entero", "decimal"):
            media = next(base)
        mayor_igual = None
        if nombre in comun.COLUMNAS_HISTOGRAMA:
            limites = comun.bordes(minimo, maximo)[: comun.TRAMOS]
            conteos = ", ".join(f"count(*) FILTER (WHERE {nombre} >= ?)" for _ in limites)
            mayor_igual = list(_consultar(datos, f"SELECT {conteos} FROM datos", *limites)[0])
        frecuentes = None
        if nombre in comun.COLUMNAS_FRECUENTES:
            frecuentes = _consultar(
                datos,
                f"SELECT {nombre}, count(*) AS c FROM datos WHERE {nombre} IS NOT NULL "
                f"GROUP BY {nombre} ORDER BY c DESC, {nombre} ASC LIMIT {comun.TOP_FRECUENTES}",
            )
        columnas[nombre] = comun.perfil_columna(
            nombre, nulos, unicos, minimo, maximo, media, mayor_igual, frecuentes
        )
    return {"filas": int(total), "columnas": columnas}


def pagina(datos: duckdb.DuckDBPyConnection, desde: int, cantidad: int) -> list[dict[str, Any]]:
    cursor = datos.execute(
        "SELECT * FROM datos ORDER BY monto DESC NULLS LAST, id ASC LIMIT ? OFFSET ?",
        [cantidad, desde],
    )
    nombres = [d[0] for d in cursor.description]
    return [
        {k: comun.normalizar(v) for k, v in zip(nombres, fila, strict=True)}
        for fila in cursor.fetchall()
    ]


def agrupar(datos: duckdb.DuckDBPyConnection) -> dict[str | None, float]:
    sql = "SELECT categoria, coalesce(sum(monto), 0) FROM datos GROUP BY categoria"
    return {k: float(v) for k, v in _consultar(datos, sql)}


def muestra(datos: duckdb.DuckDBPyConnection, n: int, semilla: int) -> int:
    sql = f"SELECT * FROM datos USING SAMPLE reservoir({int(n)} ROWS) REPEATABLE ({int(semilla)})"
    return len(_consultar(datos, sql))

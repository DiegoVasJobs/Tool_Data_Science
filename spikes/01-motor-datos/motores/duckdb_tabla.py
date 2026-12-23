"""DuckDB sobre una tabla: carga el archivo a una tabla de DuckDB y opera sobre ella."""

from pathlib import Path

import duckdb

from motores.duckdb_archivo import (  # noqa: F401
    agrupar,
    conectar,
    filas,
    muestra,
    pagina,
    perfil,
    seleccion,
)

NOMBRE = "duckdb_tabla"


def abrir(ruta: Path) -> duckdb.DuckDBPyConnection:
    con = conectar()
    con.execute(f"CREATE TABLE datos AS {seleccion(con, ruta)}")
    return con

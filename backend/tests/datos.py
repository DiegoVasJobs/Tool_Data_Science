"""Archivos ficticios para las pruebas del motor de datos (todo se crea en `tmp_path`)."""

import csv
import datetime
import sqlite3
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pyarrow.feather
from openpyxl import Workbook

from app.config import Config

Tabla = dict[str, list[Any]]
CATEGORIAS = ["Norte", "Sur", "Este", "Oeste", "Centro", "Costa", "Andes", "Selva"]
PUERTO = 8765


def hacer_config(base: Path) -> Config:
    """Configuración con una carpeta de datos y una carpeta temporal propias."""
    datos = base / "datos"
    datos.mkdir(parents=True, exist_ok=True)
    return Config(
        carpetas=(datos.resolve(),),
        carpeta_temporal=base / "tmp_duckdb",
        dist=base / "dist",
        puerto=PUERTO,
        token="token-de-prueba-ficticio",  # noqa: S106
    )


def tabla_ficticia(filas: int = 2000, semilla: int = 42) -> Tabla:
    """Tabla con enteros, decimales, texto, fechas y booleanos; con nulos (excepto `id`).

    `lote` toma los valores 0..300: el rango es múltiplo de 30, así que varios valores caen
    justo en un borde del histograma.
    """
    rng = np.random.default_rng(semilla)
    inicio = datetime.date(2020, 1, 1)
    tabla: Tabla = {
        "id": list(range(1, filas + 1)),
        "lote": [i % 301 for i in range(filas)],
        "monto": [round(float(v), 2) for v in rng.lognormal(5.0, 1.0, filas)],
        "categoria": [str(v) for v in rng.choice(CATEGORIAS, filas)],
        "texto": [f"cliente_{n:09d}" for n in rng.integers(1, 1_000_000_000, filas)],
        "fecha": [inicio + datetime.timedelta(days=int(d)) for d in rng.integers(0, 2000, filas)],
        "activo": [bool(v) for v in rng.random(filas) < 0.6],
    }
    for nombre in ("monto", "categoria", "texto", "fecha", "activo", "lote"):
        for i in rng.choice(filas, size=filas // 20, replace=False):
            tabla[nombre][int(i)] = None
    return tabla


def _celda_csv(valor: Any) -> str:
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return "true" if valor else "false"
    return str(valor)


def escribir_csv(tabla: Tabla, ruta: Path) -> Path:
    nombres = list(tabla)
    with ruta.open("w", encoding="utf-8", newline="") as salida:
        escritor = csv.writer(salida, lineterminator="\n")
        escritor.writerow(nombres)
        for fila in zip(*tabla.values(), strict=True):
            escritor.writerow([_celda_csv(v) for v in fila])
    return ruta


_TIPOS = {
    "id": "BIGINT",
    "lote": "BIGINT",
    "monto": "DOUBLE",
    "categoria": "VARCHAR",
    "texto": "VARCHAR",
    "fecha": "DATE",
    "activo": "BOOLEAN",
}


def _conexion_con_tabla(tabla: Tabla, ruta: Path) -> duckdb.DuckDBPyConnection:
    """Conexión de DuckDB aparte con la tabla `t` ya creada, con tipos exactos."""
    csv_ruta = escribir_csv(tabla, ruta.with_suffix(".origen.csv"))
    con = duckdb.connect(":memory:")
    try:
        literal = ", ".join(f"'{k}': '{v}'" for k, v in _TIPOS.items() if k in tabla)
        con.execute(
            f"CREATE TABLE t AS SELECT * FROM read_csv(?, types = {{{literal}}})", [str(csv_ruta)]
        )
    finally:
        csv_ruta.unlink()
    return con


def _copiar(tabla: Tabla, ruta: Path, opciones: str) -> Path:
    con = _conexion_con_tabla(tabla, ruta)
    try:
        destino = str(ruta).replace("'", "''")
        con.execute(f"COPY t TO '{destino}' ({opciones})")
    finally:
        con.close()
    return ruta


def escribir_parquet(tabla: Tabla, ruta: Path) -> Path:
    """Escribe Parquet con tipos exactos, usando una conexión de DuckDB aparte."""
    return _copiar(tabla, ruta, "FORMAT parquet")


def escribir_tsv(tabla: Tabla, ruta: Path) -> Path:
    return _copiar(tabla, ruta, "FORMAT csv, DELIMITER '\t', HEADER")


def escribir_json(tabla: Tabla, ruta: Path) -> Path:
    """JSON como lista de objetos."""
    return _copiar(tabla, ruta, "FORMAT json, ARRAY true")


def escribir_jsonl(tabla: Tabla, ruta: Path) -> Path:
    """JSON por líneas (un objeto por línea)."""
    return _copiar(tabla, ruta, "FORMAT json")


def escribir_feather(tabla: Tabla, ruta: Path) -> Path:
    con = _conexion_con_tabla(tabla, ruta)
    try:
        pyarrow.feather.write_feather(con.sql("SELECT * FROM t").to_arrow_table(), str(ruta))
    finally:
        con.close()
    return ruta


def escribir_duckdb(tabla: Tabla, ruta: Path, nombre: str = "datos") -> Path:
    """Base DuckDB con la tabla ficticia en `main.<nombre>`."""
    con = _conexion_con_tabla(tabla, ruta)
    try:
        destino = str(ruta).replace("'", "''")
        con.execute(f"ATTACH '{destino}' AS salida")
        con.execute(f'CREATE TABLE salida."{nombre}" AS SELECT * FROM t')
        con.execute("DETACH salida")
    finally:
        con.close()
    return ruta


def escribir_sqlite(tabla: Tabla, ruta: Path, nombre: str = "datos") -> Path:
    """Base SQLite con la tabla ficticia (fechas como texto ISO, booleanos como 0/1)."""
    ruta.unlink(missing_ok=True)
    base = sqlite3.connect(ruta)
    try:
        columnas = {"id": "INTEGER", "monto": "REAL", "activo": "INTEGER"}
        definicion = ", ".join(f'"{c}" {columnas.get(c, "TEXT")}' for c in tabla)
        base.execute(f'CREATE TABLE "{nombre}" ({definicion})')
        marcas = ", ".join("?" for _ in tabla)
        for fila in zip(*tabla.values(), strict=True):
            base.execute(
                f'INSERT INTO "{nombre}" VALUES ({marcas})',
                [v.isoformat() if isinstance(v, datetime.date) else v for v in fila],
            )
        base.commit()
    finally:
        base.close()
    return ruta


def escribir_xlsx(
    tabla: Tabla, ruta: Path, hoja: str = "datos", otras_hojas: tuple[str, ...] = ()
) -> Path:
    libro = Workbook()
    principal = libro.active
    assert principal is not None
    principal.title = hoja
    principal.append(list(tabla))
    for fila in zip(*tabla.values(), strict=True):
        principal.append(list(fila))
    for nombre in otras_hojas:
        libro.create_sheet(nombre).append(["otra", "columna"])
    libro.save(ruta)
    return ruta


def xlsx_con_filas(
    ruta: Path, encabezado: list[str], filas: list[list[Any]], hoja: str = "datos"
) -> Path:
    """Excel con las celdas tal cual se pasan (None = celda vacía)."""
    libro = Workbook()
    principal = libro.active
    assert principal is not None
    principal.title = hoja
    principal.append(encabezado)
    for fila in filas:
        principal.append(fila)
    libro.save(ruta)
    return ruta

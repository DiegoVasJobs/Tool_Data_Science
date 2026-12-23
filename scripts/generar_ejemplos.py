"""Genera los datos de ejemplo (100 % ficticios) para la demo y las pruebas E2E.

Uso, desde backend/:  uv run python ../scripts/generar_ejemplos.py
Semilla fija: cada corrida produce archivos idénticos (el script lo comprueba con un hash).
Salidas:
- datos_ejemplo/: ventas.csv, ventas.parquet, ventas.feather (mismas 5.000 filas), inventario.xlsx,
  tienda.sqlite (tablas relacionadas `clientes` y `pedidos`) y eventos.jsonl (2.000 filas con un
  campo anidado `dispositivo`).
- frontend/tests/fixtures/: ventas_mini.csv, libro_dos_hojas.xlsx, mal_formado.csv, mini.json
  (columna anidada), mini.sqlite (tablas `clientes` y `pedidos`), mini.feather y ancho_300.csv
  (300 columnas, 200 filas).
Los nombres de personas son inventados con sílabas al azar; no corresponden a nadie.
"""

# ruff: noqa: S608
# Justificación: el SQL solo incluye una constante del propio script; las rutas van como parámetros.

import csv
import datetime as dt
import hashlib
import json
import re
import sqlite3
import zipfile
from pathlib import Path

import duckdb
import numpy as np
import pyarrow.csv as pacsv
import pyarrow.feather as pafeather
from openpyxl import Workbook

RAIZ = Path(__file__).resolve().parents[1]
EJEMPLOS = RAIZ / "datos_ejemplo"
FIXTURES = RAIZ / "frontend" / "tests" / "fixtures"
SEMILLA = 20241222
FECHA_FIJA = dt.datetime(2025, 1, 1, tzinfo=dt.UTC)

REGIONES = [
    "Región Norte",
    "Región Sur",
    "Región Este",
    "Región Oeste",
    "Región Centro",
    "Región Isla",
]
CANALES = ["Tienda", "Web", "Mayorista"]
COLUMNAS = [
    "fecha",
    "region",
    "canal",
    "producto",
    "unidades",
    "precio_unitario",
    "total",
    "devuelto",
]


def generar_ventas(n: int, semilla: int) -> list[list[object]]:
    rng = np.random.default_rng(semilla)
    productos = [f"Producto {chr(65 + i // 10)}-{101 + i}" for i in range(40)]
    precios_base = np.round(rng.uniform(3, 250, size=len(productos)), 2)
    inicio = dt.date(2024, 1, 1)
    dias = (dt.date(2025, 12, 31) - inicio).days + 1
    filas: list[list[object]] = []
    for _ in range(n):
        p = int(rng.integers(len(productos)))
        fecha = inicio + dt.timedelta(days=int(rng.integers(dias)))
        unidades = int(rng.integers(1, 21))
        precio: float | None = round(float(precios_base[p] * rng.uniform(0.9, 1.1)), 2)
        canal: str | None = CANALES[int(rng.integers(len(CANALES)))]
        if rng.random() < 0.02:
            canal = None
        if rng.random() < 0.02:
            precio = None
        total = None if precio is None else round(unidades * precio, 2)
        filas.append(
            [
                fecha.isoformat(),
                REGIONES[int(rng.integers(len(REGIONES)))],
                canal,
                productos[p],
                unidades,
                precio,
                total,
                bool(rng.random() < 0.05),
            ]
        )
    return filas


def escribir_csv(ruta: Path, filas: list[list[object]]) -> None:
    with ruta.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(COLUMNAS)
        for fila in filas:
            w.writerow(
                ["" if v is None else str(v).lower() if isinstance(v, bool) else v for v in fila]
            )


def escribir_parquet(origen: Path, destino: Path) -> None:
    con = duckdb.connect(":memory:")
    try:
        columnas = (
            "{'fecha': 'DATE', 'region': 'VARCHAR', 'canal': 'VARCHAR', 'producto': 'VARCHAR', "
            "'unidades': 'BIGINT', 'precio_unitario': 'DOUBLE', 'total': 'DOUBLE', "
            "'devuelto': 'BOOLEAN'}"
        )
        con.execute(
            "COPY (SELECT * FROM read_csv(?, header = true, columns = " + columnas + ")) "
            "TO ? (FORMAT parquet, COMPRESSION zstd)",
            [str(origen), str(destino)],
        )
    finally:
        con.close()


def fijar_marcas_de_tiempo(ruta: Path) -> None:
    """openpyxl escribe la hora actual en `modified` al guardar: se reemplaza por la fecha fija."""
    fija = FECHA_FIJA.strftime("%Y-%m-%dT%H:%M:%SZ")
    with zipfile.ZipFile(ruta) as z:
        miembros = [(i.filename, z.read(i)) for i in z.infolist()]
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre, datos in miembros:
            if nombre == "docProps/core.xml":
                datos = re.sub(
                    rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*", rb"\g<1>" + fija.encode(), datos
                )
            z.writestr(zipfile.ZipInfo(nombre, (1980, 1, 1, 0, 0, 0)), datos, zipfile.ZIP_DEFLATED)


def libro(ruta: Path, hojas: dict[str, list[list[object]]]) -> None:
    wb = Workbook()
    wb.remove(wb.active)  # type: ignore[arg-type]
    for nombre, filas in hojas.items():
        ws = wb.create_sheet(nombre)
        for fila in filas:
            ws.append(fila)
        for fila in ws.iter_rows(min_row=2):
            for celda in fila:
                if isinstance(celda.value, dt.date):
                    celda.number_format = "yyyy-mm-dd"
    wb.properties.creator = "generar_ejemplos"
    wb.properties.created = FECHA_FIJA.replace(tzinfo=None)
    wb.properties.modified = FECHA_FIJA.replace(tzinfo=None)
    wb.save(ruta)
    fijar_marcas_de_tiempo(ruta)


def hojas_inventario(semilla: int) -> dict[str, list[list[object]]]:
    rng = np.random.default_rng(semilla)
    bodegas = ["Bodega 1", "Bodega 2", "Bodega 3"]
    stock: list[list[object]] = [["producto", "bodega", "cantidad", "ultima_revision", "activo"]]
    # Primera fila de datos con celdas vacías (caso del spike: read_xlsx infiere mal con ella).
    stock.append(["Producto A-101", "Bodega 1", None, None, None])
    for i in range(1, 60):
        stock.append(
            [
                f"Producto {chr(65 + i // 10)}-{101 + i % 40}",
                bodegas[int(rng.integers(3))],
                int(rng.integers(0, 500)),
                dt.date(2025, 1, 1) + dt.timedelta(days=int(rng.integers(0, 330))),
                bool(rng.random() < 0.85),
            ]
        )
    paises = ["Valdoria", "Norlandia", "Sur Imaginario", "Costa Ficticia", "Montes Falsos"]
    proveedores: list[list[object]] = [["proveedor", "pais", "plazo_dias"]]
    for i in range(12):
        proveedores.append(
            [f"Proveedor Ficticio {i + 1:02d}", paises[i % len(paises)], int(rng.integers(2, 45))]
        )
    return {"Stock": stock, "Proveedores": proveedores}


def hojas_libro_chico() -> dict[str, list[list[object]]]:
    return {
        "Ventas": [["producto", "unidades", "fecha"]]
        + [[f"Producto A-{101 + i}", i + 1, dt.date(2025, 3, 1 + i)] for i in range(8)],
        "Regiones": [["region", "habitantes_ficticios"]]
        + [[r, 1000 * (i + 1)] for i, r in enumerate(REGIONES[:4])],
    }


SILABAS = ["za", "mo", "ri", "tu", "ve", "lo", "ka", "ne", "su", "pi", "do", "fa"]
CIUDADES = ["Puerto Ficticio", "Villa Imaginaria", "Monte Falso", "Costa Inventada", "Valle Nulo"]
SISTEMAS = ["android", "ios", "windows", "linux"]
EVENTOS = ["abrir", "buscar", "comprar", "cerrar", "error"]


def nombre_ficticio(rng: np.random.Generator) -> str:
    def palabra() -> str:
        return "".join(SILABAS[int(i)] for i in rng.integers(len(SILABAS), size=3)).capitalize()

    return f"{palabra()} {palabra()}"


def escribir_sqlite(ruta: Path, n_clientes: int, n_pedidos: int, semilla: int) -> None:
    """Base SQLite con `clientes` y `pedidos` (clave foránea a clientes)."""
    rng = np.random.default_rng(semilla)
    ruta.unlink(missing_ok=True)
    con = sqlite3.connect(ruta)
    try:
        con.executescript(
            "CREATE TABLE clientes (id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, ciudad TEXT, "
            "alta TEXT, activo INTEGER);"
            "CREATE TABLE pedidos (id INTEGER PRIMARY KEY, cliente_id INTEGER NOT NULL "
            "REFERENCES clientes(id), fecha TEXT, monto REAL, estado TEXT);"
        )
        inicio = dt.date(2024, 1, 1)
        con.executemany(
            "INSERT INTO clientes VALUES (?, ?, ?, ?, ?)",
            [
                (
                    i,
                    nombre_ficticio(rng),
                    CIUDADES[int(rng.integers(len(CIUDADES)))],
                    (inicio + dt.timedelta(days=int(rng.integers(365)))).isoformat(),
                    int(rng.random() < 0.9),
                )
                for i in range(1, n_clientes + 1)
            ],
        )
        estados = ["pagado", "pendiente", "cancelado"]
        con.executemany(
            "INSERT INTO pedidos VALUES (?, ?, ?, ?, ?)",
            [
                (
                    i,
                    int(rng.integers(1, n_clientes + 1)),
                    (inicio + dt.timedelta(days=int(rng.integers(730)))).isoformat(),
                    round(float(rng.uniform(5, 900)), 2),
                    estados[int(rng.integers(3))],
                )
                for i in range(1, n_pedidos + 1)
            ],
        )
        con.commit()
    finally:
        con.close()
    # Deja el archivo sin diario ni espacio libre para que sea estable.
    con = sqlite3.connect(ruta)
    try:
        con.execute("VACUUM")
    finally:
        con.close()


def filas_eventos(n: int, semilla: int) -> list[dict[str, object]]:
    rng = np.random.default_rng(semilla)
    base = dt.datetime(2025, 1, 1)
    return [
        {
            "id": i,
            "momento": (base + dt.timedelta(seconds=int(rng.integers(0, 86400 * 90)))).isoformat(),
            "evento": EVENTOS[int(rng.integers(len(EVENTOS)))],
            "duracion_ms": int(rng.integers(5, 5000)),
            "dispositivo": {
                "sistema": SISTEMAS[int(rng.integers(len(SISTEMAS)))],
                "version": f"{int(rng.integers(1, 15))}.{int(rng.integers(0, 10))}",
            },
        }
        for i in range(1, n + 1)
    ]


def escribir_jsonl(ruta: Path, filas: list[dict[str, object]]) -> None:
    with ruta.open("w", encoding="utf-8", newline="") as f:
        for fila in filas:
            f.write(json.dumps(fila, ensure_ascii=False) + "\n")


def escribir_json(ruta: Path, filas: list[dict[str, object]]) -> None:
    ruta.write_text(
        json.dumps(filas, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline=""
    )


def escribir_feather(origen_csv: Path, destino: Path) -> None:
    tabla = pacsv.read_csv(origen_csv)
    pafeather.write_feather(tabla, destino, compression="uncompressed")


def escribir_ancho(ruta: Path, columnas: int, filas: int, semilla: int) -> None:
    rng = np.random.default_rng(semilla)
    with ruta.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow([f"columna_{i + 1:03d}" for i in range(columnas)])
        for _ in range(filas):
            w.writerow([int(v) for v in rng.integers(0, 100, size=columnas)])


def hash_archivo(ruta: Path) -> str:
    """SHA-256 del contenido. Para .xlsx se hashean los miembros del zip, sin su metadata."""
    h = hashlib.sha256()
    if ruta.suffix == ".xlsx":
        with zipfile.ZipFile(ruta) as z:
            for nombre in sorted(z.namelist()):
                h.update(nombre.encode())
                h.update(z.read(nombre))
    else:
        h.update(ruta.read_bytes())
    return h.hexdigest()


def generar() -> list[Path]:
    EJEMPLOS.mkdir(exist_ok=True)
    FIXTURES.mkdir(parents=True, exist_ok=True)
    escribir_csv(EJEMPLOS / "ventas.csv", generar_ventas(5000, SEMILLA))
    escribir_parquet(EJEMPLOS / "ventas.csv", EJEMPLOS / "ventas.parquet")
    escribir_feather(EJEMPLOS / "ventas.csv", EJEMPLOS / "ventas.feather")
    libro(EJEMPLOS / "inventario.xlsx", hojas_inventario(SEMILLA + 1))
    escribir_sqlite(EJEMPLOS / "tienda.sqlite", 400, 3000, SEMILLA + 3)
    escribir_jsonl(EJEMPLOS / "eventos.jsonl", filas_eventos(2000, SEMILLA + 4))
    escribir_csv(FIXTURES / "ventas_mini.csv", generar_ventas(200, SEMILLA + 2))
    libro(FIXTURES / "libro_dos_hojas.xlsx", hojas_libro_chico())
    escribir_json(FIXTURES / "mini.json", filas_eventos(20, SEMILLA + 5))
    escribir_sqlite(FIXTURES / "mini.sqlite", 15, 60, SEMILLA + 6)
    escribir_feather(FIXTURES / "ventas_mini.csv", FIXTURES / "mini.feather")
    escribir_ancho(FIXTURES / "ancho_300.csv", 300, 200, SEMILLA + 7)
    # Solo el encabezado, sin filas: la herramienta debe responder 422 «no tiene filas de datos».
    (FIXTURES / "mal_formado.csv").write_text("fecha,region,canal\n", encoding="utf-8", newline="")
    return sorted([*EJEMPLOS.iterdir(), *FIXTURES.iterdir()])


def main() -> None:
    primera = {p.name: hash_archivo(p) for p in generar()}
    segunda = {p.name: hash_archivo(p) for p in generar()}
    if primera != segunda:
        diferentes = [n for n in primera if primera[n] != segunda.get(n)]
        raise SystemExit(f"No es determinista: {diferentes}")
    for nombre, huella in primera.items():
        print(f"{huella[:16]}  {nombre}")
    print("Determinista: dos corridas seguidas dan el mismo contenido.")


if __name__ == "__main__":
    main()

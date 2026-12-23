"""Generador de datos FICTICIOS, determinista y por bloques, para las mediciones del spike.

Uso: uv run generar.py --filas N --formatos csv,parquet,xlsx --salida archivos/ [--semilla 42]
"""

import argparse
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from openpyxl import Workbook

COLUMNAS = ["id", "monto", "categoria", "texto", "fecha", "activo"]
LIMITE_FILAS_EXCEL = 1_048_575  # 1.048.576 filas por hoja menos el encabezado
FORMATOS = ("csv", "parquet", "xlsx")

_TAM_BLOQUE = 1_000_000
_PROPORCION_NULOS = 0.05
_CATEGORIAS = ["Norte", "Sur", "Este", "Oeste", "Centro", "Costa", "Andes", "Selva"]
_PESOS = np.array([30, 22, 16, 11, 8, 6, 4, 3], dtype=float) / 100
_INICIO = np.datetime64("2020-01-01", "D")
_DIAS = int((np.datetime64("2025-12-31", "D") - _INICIO).astype(int)) + 1
_ESQUEMA = pa.schema(
    [
        ("id", pa.int64()),
        ("monto", pa.float64()),
        ("categoria", pa.string()),
        ("texto", pa.string()),
        ("fecha", pa.date32()),
        ("activo", pa.bool_()),
    ]
)


def _generar_bloque(filas: int, semilla: int, bloque: int, primer_id: int) -> pd.DataFrame:
    """Genera `filas` filas. La semilla del bloque se deriva de (semilla, bloque).

    Los nulos son exactos POR BLOQUE: round(0.05 * filas) en cada columna salvo `id`.
    Con varios bloques, el total por columna es la suma de los nulos de cada bloque.
    """
    rng = np.random.default_rng([semilla, bloque])
    df = pd.DataFrame(
        {
            "id": np.arange(primer_id, primer_id + filas, dtype="int64"),
            "monto": np.round(rng.lognormal(mean=5.0, sigma=1.0, size=filas), 2),
            "categoria": pd.Series(rng.choice(_CATEGORIAS, size=filas, p=_PESOS), dtype="str"),
            "texto": pd.Series(
                [f"cliente_{n:09d}" for n in rng.integers(1, 1_000_000_000, size=filas)],
                dtype="str",
            ),
            "fecha": pd.Series(
                (_INICIO + rng.integers(0, _DIAS, size=filas).astype("timedelta64[D]")).astype(
                    "datetime64[s]"
                )
            ),
            "activo": pd.Series(rng.random(filas) < 0.6, dtype="boolean"),
        }
    )
    cantidad = round(_PROPORCION_NULOS * filas)
    for columna in COLUMNAS[1:]:
        mascara = np.zeros(filas, dtype=bool)
        mascara[rng.choice(filas, size=cantidad, replace=False)] = True
        df[columna] = df[columna].mask(mascara)
    return df


def generar_tabla(filas: int, semilla: int = 42) -> pd.DataFrame:
    """Devuelve la tabla completa en memoria (solo para N chicos y pruebas)."""
    return _generar_bloque(filas, semilla, 0, 1)


def _bloques(filas: int, semilla: int) -> Iterator[pd.DataFrame]:
    for numero, inicio in enumerate(range(0, filas, _TAM_BLOQUE)):
        yield _generar_bloque(min(_TAM_BLOQUE, filas - inicio), semilla, numero, inicio + 1)


def _escribir_csv(filas: int, semilla: int, ruta: Path) -> None:
    with ruta.open("w", encoding="utf-8", newline="") as salida:
        for numero, bloque in enumerate(_bloques(filas, semilla)):
            bloque["activo"] = bloque["activo"].astype("string").str.lower()
            bloque.to_csv(
                salida,
                index=False,
                header=numero == 0,
                date_format="%Y-%m-%d",
                lineterminator="\n",
            )


def _escribir_parquet(filas: int, semilla: int, ruta: Path) -> None:
    with pq.ParquetWriter(ruta, _ESQUEMA) as escritor:
        for bloque in _bloques(filas, semilla):
            escritor.write_table(
                pa.Table.from_pandas(bloque, schema=_ESQUEMA, preserve_index=False)
            )


def _escribir_xlsx(filas: int, semilla: int, ruta: Path) -> None:
    libro = Workbook(write_only=True)
    hoja = libro.create_sheet("datos")
    hoja.append(COLUMNAS)
    for bloque in _bloques(filas, semilla):
        objetos = bloque.astype(object).where(bloque.notna(), None)
        for fila in objetos.itertuples(index=False):
            hoja.append(
                [
                    fila.id,
                    fila.monto,
                    fila.categoria,
                    fila.texto,
                    None if fila.fecha is None else fila.fecha.date(),
                    None if fila.activo is None else bool(fila.activo),
                ]
            )
    libro.save(ruta)


_ESCRITORES: dict[str, Callable[[int, int, Path], None]] = {
    "csv": _escribir_csv,
    "parquet": _escribir_parquet,
    "xlsx": _escribir_xlsx,
}


def escribir(filas: int, formatos: list[str], salida: Path, semilla: int = 42) -> list[Path]:
    """Escribe `datos_{filas}.{formato}` en `salida` por bloques y devuelve las rutas.

    No crea la tabla completa en memoria. Los nulos exactos se calculan por bloque.
    Lanza ValueError, sin generar nada, si el formato no existe o si pide xlsx con más
    filas que LIMITE_FILAS_EXCEL.
    """
    desconocidos = [f for f in formatos if f not in _ESCRITORES]
    if desconocidos:
        raise ValueError(f"Formato no soportado: {', '.join(desconocidos)}. Use {FORMATOS}.")
    if "xlsx" in formatos and filas > LIMITE_FILAS_EXCEL:
        raise ValueError(
            f"Excel admite como máximo {LIMITE_FILAS_EXCEL} filas de datos por hoja; "
            f"se pidieron {filas}."
        )
    salida.mkdir(parents=True, exist_ok=True)
    rutas = []
    for formato in formatos:
        ruta = salida / f"datos_{filas}.{formato}"
        inicio = time.perf_counter()
        _ESCRITORES[formato](filas, semilla, ruta)
        segundos = time.perf_counter() - inicio
        print(f"{ruta}  {ruta.stat().st_size / 1e6:.1f} MB  {segundos:.1f} s")
        rutas.append(ruta)
    return rutas


def main() -> None:
    parser = argparse.ArgumentParser(description="Genera datos ficticios para el spike.")
    parser.add_argument("--filas", type=int, required=True)
    parser.add_argument("--formatos", default="csv,parquet,xlsx")
    parser.add_argument("--salida", type=Path, default=Path("archivos"))
    parser.add_argument("--semilla", type=int, default=42)
    args = parser.parse_args()
    if args.filas < 1:
        parser.error("--filas debe ser mayor que 0")
    escribir(args.filas, args.formatos.split(","), args.salida, args.semilla)


if __name__ == "__main__":
    main()

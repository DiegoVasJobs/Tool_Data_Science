"""Pruebas del generador de datos ficticios."""

import time
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import generar
from generar import COLUMNAS, LIMITE_FILAS_EXCEL, escribir, generar_tabla

FILAS = 1000
NULOS = 50


def _nulos(df: pd.DataFrame) -> dict[str, int]:
    return {c: int(df[c].isna().sum()) for c in COLUMNAS}


def test_semilla_determinista() -> None:
    pd.testing.assert_frame_equal(generar_tabla(FILAS, 1), generar_tabla(FILAS, 1))
    assert not generar_tabla(FILAS, 1).equals(generar_tabla(FILAS, 2))


def test_columnas_y_tipos() -> None:
    df = generar_tabla(FILAS)
    assert list(df.columns) == COLUMNAS
    assert len(df) == FILAS
    assert str(df["id"].dtype) == "int64"
    assert str(df["monto"].dtype) == "float64"
    assert df["categoria"].dtype == "str"
    assert df["texto"].dtype == "str"
    assert str(df["fecha"].dtype).startswith("datetime64")
    assert str(df["activo"].dtype) == "boolean"
    assert df["fecha"].min() >= pd.Timestamp("2020-01-01")
    assert df["fecha"].max() <= pd.Timestamp("2025-12-31")
    assert df["categoria"].nunique() == 8
    assert df["texto"].str.startswith("cliente_").all() or df["texto"].isna().any()
    assert (df["monto"].dropna().round(2) == df["monto"].dropna()).all()


def test_nulos_exactos() -> None:
    df = generar_tabla(FILAS)
    esperado = {c: NULOS for c in COLUMNAS}
    esperado["id"] = 0
    assert _nulos(df) == esperado
    assert df["id"].tolist() == list(range(1, FILAS + 1))


def _normalizar(df: pd.DataFrame) -> pd.DataFrame:
    """Deja fecha como datetime64 y activo como boolean para comparar entre formatos."""
    out = df.copy()
    out["fecha"] = pd.to_datetime(out["fecha"])
    out["activo"] = out["activo"].astype("boolean")
    return out


@pytest.mark.parametrize("formato", ["csv", "parquet", "xlsx"])
def test_escribir_y_releer(tmp_path: Path, formato: str) -> None:
    rutas = escribir(FILAS, [formato], tmp_path)
    assert rutas == [tmp_path / f"datos_{FILAS}.{formato}"]
    lectores = {
        "csv": pd.read_csv,
        "parquet": pd.read_parquet,
        "xlsx": lambda r: pd.read_excel(r, engine="openpyxl"),
    }
    leido = _normalizar(lectores[formato](rutas[0]))
    assert list(leido.columns) == COLUMNAS
    assert len(leido) == FILAS
    assert _nulos(leido) == _nulos(generar_tabla(FILAS))
    original = generar_tabla(FILAS)
    assert leido["id"].tolist() == original["id"].tolist()
    assert leido["texto"].dropna().tolist() == original["texto"].dropna().tolist()


def test_parquet_tipos_nativos(tmp_path: Path) -> None:
    ruta = escribir(FILAS, ["parquet"], tmp_path)[0]
    esquema = pq.read_schema(ruta)
    assert esquema.field("id").type == pa.int64()
    assert esquema.field("monto").type == pa.float64()
    assert esquema.field("categoria").type in (pa.string(), pa.large_string())
    assert esquema.field("fecha").type == pa.date32()
    assert esquema.field("activo").type == pa.bool_()


def test_csv_formato(tmp_path: Path) -> None:
    ruta = escribir(FILAS, ["csv"], tmp_path)[0]
    lineas = ruta.read_text(encoding="utf-8").splitlines()
    assert lineas[0] == ",".join(COLUMNAS)
    assert len(lineas) == FILAS + 1
    campos = {c for linea in lineas[1:] for c in linea.split(",")[-1:]}
    assert campos <= {"true", "false", ""}


def test_excel_sobre_el_limite_falla_sin_generar(tmp_path: Path) -> None:
    inicio = time.perf_counter()
    with pytest.raises(ValueError, match="Excel"):
        escribir(LIMITE_FILAS_EXCEL + 1, ["csv", "xlsx"], tmp_path)
    assert time.perf_counter() - inicio < 1
    assert list(tmp_path.iterdir()) == []


def test_escritura_por_bloques(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(generar, "_TAM_BLOQUE", 300)
    rutas = escribir(FILAS, ["csv", "parquet"], tmp_path)
    for ruta in rutas:
        df = pd.read_csv(ruta) if ruta.suffix == ".csv" else pd.read_parquet(ruta)
        assert len(df) == FILAS
        assert df["id"].tolist() == list(range(1, FILAS + 1))
        # Bloques de 300, 300, 300 y 100 filas: 15 + 15 + 15 + 5 nulos por columna.
        assert _nulos(df)["monto"] == 50
        assert _nulos(df)["activo"] == 50
    # El encabezado aparece una sola vez.
    assert rutas[0].read_text(encoding="utf-8").count("id,monto") == 1

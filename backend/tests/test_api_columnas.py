"""GET /api/archivos/columnas: columnas de un archivo sin abrirlo como dataset."""

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.main import crear_app
from tests.datos import (
    Tabla,
    escribir_csv,
    escribir_duckdb,
    escribir_feather,
    escribir_json,
    escribir_jsonl,
    escribir_parquet,
    escribir_sqlite,
    escribir_tsv,
    escribir_xlsx,
    hacer_config,
    tabla_ficticia,
)


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def cliente(config: Config) -> Iterator[TestClient]:
    base = f"http://127.0.0.1:{config.puerto}"
    cabeceras = {"X-TDS-Token": config.token, "Origin": config.origenes[0]}
    with TestClient(crear_app(config), base_url=base, headers=cabeceras) as c:
        yield c


ESCRITORES: list[tuple[str, Callable[[Tabla, Path], Path]]] = [
    ("a.csv", escribir_csv),
    ("a.tsv", escribir_tsv),
    ("a.parquet", escribir_parquet),
    ("a.json", escribir_json),
    ("a.jsonl", escribir_jsonl),
    ("a.feather", escribir_feather),
    ("a.xlsx", escribir_xlsx),
    ("a.duckdb", escribir_duckdb),
    ("a.sqlite", escribir_sqlite),
]


@pytest.mark.parametrize(("nombre", "escribir"), ESCRITORES)
def test_las_columnas_son_las_mismas_que_al_abrir_el_archivo(
    cliente: TestClient, config: Config, nombre: str, escribir: Callable[[Tabla, Path], Path]
) -> None:
    escribir(tabla_ficticia(50), config.carpetas[0] / nombre)
    r = cliente.get("/api/archivos/columnas", params={"id": f"0/{nombre}"})
    assert r.status_code == 200
    abierto = cliente.post("/api/dataset", json={"archivo_id": f"0/{nombre}"}).json()
    assert r.json() == abierto["columnas"]
    # Pedir las columnas no abre ningún archivo.
    assert cliente.get("/api/dataset").json()["nombre"] == nombre


def test_pedir_columnas_no_abre_el_archivo(cliente: TestClient, config: Config) -> None:
    escribir_csv(tabla_ficticia(10), config.carpetas[0] / "a.csv")
    assert cliente.get("/api/archivos/columnas", params={"id": "0/a.csv"}).status_code == 200
    assert cliente.get("/api/dataset").status_code == 409


def test_columnas_de_una_hoja_y_de_una_tabla_elegidas(cliente: TestClient, config: Config) -> None:
    escribir_xlsx(
        tabla_ficticia(5), config.carpetas[0] / "l.xlsx", hoja="uno", otras_hojas=("dos",)
    )
    r = cliente.get("/api/archivos/columnas", params={"id": "0/l.xlsx", "tabla": "dos"})
    assert r.status_code == 200
    assert [c["nombre"] for c in r.json()] == ["otra", "columna"]
    escribir_sqlite(tabla_ficticia(5), config.carpetas[0] / "b.sqlite", nombre="ventas")
    r = cliente.get("/api/archivos/columnas", params={"id": "0/b.sqlite", "tabla": "ventas"})
    assert r.status_code == 200 and r.json()[0]["nombre"] == "id"
    r = cliente.get("/api/archivos/columnas", params={"id": "0/b.sqlite", "tabla": "nada"})
    assert r.status_code == 400 and "no tiene la tabla" in r.json()["detalle"]


@pytest.mark.parametrize(
    ("id_archivo", "estado"),
    [
        ("0/../fuera.csv", 403),
        ("0/.oculto.csv", 403),
        ("0/~$temporal.csv", 403),
        ("0/no_existe.csv", 404),
        ("7/a.csv", 400),
        ("0/notas.txt", 400),
        ("../a.csv", 400),
    ],
)
def test_las_columnas_usan_los_mismos_controles_de_ruta_que_las_tablas(
    cliente: TestClient, config: Config, id_archivo: str, estado: int
) -> None:
    escribir_csv(tabla_ficticia(3), config.carpetas[0] / "a.csv")
    (config.carpetas[0] / "notas.txt").write_text("x", encoding="utf-8")
    for ruta in ("/api/archivos/tablas", "/api/archivos/columnas"):
        r = cliente.get(ruta, params={"id": id_archivo})
        assert r.status_code == estado, (ruta, r.text)


def test_un_archivo_danado_da_un_error_de_una_frase(cliente: TestClient, config: Config) -> None:
    (config.carpetas[0] / "roto.parquet").write_bytes(b"no es parquet")
    r = cliente.get("/api/archivos/columnas", params={"id": "0/roto.parquet"})
    assert r.status_code == 422
    detalle: Any = r.json()["detalle"]
    assert "roto.parquet" in detalle and "Traceback" not in r.text
    assert str(config.carpetas[0]) not in r.text


def test_las_columnas_exigen_el_token(config: Config) -> None:
    base = f"http://127.0.0.1:{config.puerto}"
    with TestClient(crear_app(config), base_url=base) as c:
        assert c.get("/api/archivos/columnas", params={"id": "0/a.csv"}).status_code == 401

"""Rutas /api/dataset con TestClient: contrato, errores y que no se filtren rutas del equipo."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.main import crear_app
from tests.datos import escribir_csv, escribir_xlsx, hacer_config, tabla_ficticia


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def cliente(config: Config) -> Iterator[TestClient]:
    base = f"http://127.0.0.1:{config.puerto}"
    cabeceras = {"X-TDS-Token": config.token}
    with TestClient(crear_app(config), base_url=base, headers=cabeceras) as c:
        yield c


def _abrir(cliente: TestClient, config: Config, archivo_id: str, tabla: str | None = None) -> Any:
    return cliente.post(
        "/api/dataset",
        json={"archivo_id": archivo_id, "tabla": tabla},
        headers={"Origin": config.origenes[0]},
    )


def test_sin_archivo_abierto_responde_409(cliente: TestClient) -> None:
    for ruta in ("", "/filas", "/perfil", "/grafico?tipo=barras&x=a"):
        respuesta = cliente.get(f"/api/dataset{ruta}")
        assert respuesta.status_code == 409, ruta
        assert "No hay ningún archivo abierto" in respuesta.json()["detalle"]


def test_abrir_y_consultar_un_csv(cliente: TestClient, config: Config) -> None:
    escribir_csv(tabla_ficticia(100), config.carpetas[0] / "d.csv")
    respuesta = _abrir(cliente, config, "0/d.csv")
    assert respuesta.status_code == 200
    info = respuesta.json()
    assert info["nombre"] == "d.csv" and info["filas"] == 100 and info["tabla"] is None
    assert {"nombre": "monto", "tipo": "decimal"} in info["columnas"]
    assert cliente.get("/api/dataset").json() == info

    pagina = cliente.get("/api/dataset/filas", params={"desde": 5, "cantidad": 3}).json()
    assert pagina["total"] == 100 and [f["id"] for f in pagina["filas"]] == [6, 7, 8]

    ordenada = cliente.get(
        "/api/dataset/filas", params={"cantidad": 2, "orden": "id", "direccion": "desc"}
    ).json()
    assert [f["id"] for f in ordenada["filas"]] == [100, 99]

    perfil = cliente.get("/api/dataset/perfil").json()
    assert perfil["filas"] == 100 and len(perfil["columnas"]) == 7

    grafico = cliente.get(
        "/api/dataset/grafico", params={"tipo": "barras", "x": "categoria", "agregacion": "conteo"}
    ).json()
    assert grafico["tipo"] == "barras" and grafico["y"] is None
    assert sum(p[1] for p in grafico["puntos"]) <= 100


def test_abrir_un_excel_con_hoja(cliente: TestClient, config: Config) -> None:
    escribir_xlsx(tabla_ficticia(20), config.carpetas[0] / "e.xlsx", "Datos", ("Otra",))
    respuesta = _abrir(cliente, config, "0/e.xlsx", "Datos")
    assert respuesta.status_code == 200 and respuesta.json()["tabla"] == "Datos"
    assert cliente.get("/api/archivos/tablas", params={"id": "0/e.xlsx"}).json() == [
        "Datos",
        "Otra",
    ]


def test_errores_de_usuario_con_codigo_y_sin_ruta(cliente: TestClient, config: Config) -> None:
    ruta = config.carpetas[0] / "malo.parquet"
    ruta.write_bytes(b"no es parquet")
    respuesta = _abrir(cliente, config, "0/malo.parquet")
    assert respuesta.status_code == 422
    assert "No se pudo leer el archivo" in respuesta.json()["detalle"]
    assert str(config.carpetas[0]) not in respuesta.text
    assert _abrir(cliente, config, "0/no_existe.csv").status_code == 404
    assert _abrir(cliente, config, "../../etc/passwd").status_code in (400, 403, 404)


def test_parametros_invalidos_responden_400(cliente: TestClient, config: Config) -> None:
    escribir_csv(tabla_ficticia(30), config.carpetas[0] / "d.csv")
    _abrir(cliente, config, "0/d.csv")
    orden = cliente.get("/api/dataset/filas", params={"orden": 'id"; DROP TABLE datos; --'})
    assert orden.status_code == 400 and "No existe la columna" in orden.json()["detalle"]
    combinacion = cliente.get(
        "/api/dataset/grafico", params={"tipo": "dispersion", "x": "categoria", "y": "monto"}
    )
    assert combinacion.status_code == 400
    assert "dos columnas numéricas" in combinacion.json()["detalle"]
    assert cliente.get("/api/dataset/filas", params={"cantidad": 501}).status_code == 422
    assert cliente.get("/api/dataset").status_code == 200  # el archivo sigue abierto


def test_exige_token_y_origen(cliente: TestClient, config: Config) -> None:
    escribir_csv(tabla_ficticia(10), config.carpetas[0] / "d.csv")
    sin_token = cliente.get("/api/dataset", headers={"X-TDS-Token": "otro"})
    assert sin_token.status_code == 401
    sin_origen = cliente.post("/api/dataset", json={"archivo_id": "0/d.csv"})
    assert sin_origen.status_code == 403


def test_tabla_o_id_demasiado_largos_responden_422(cliente: TestClient, config: Config) -> None:
    escribir_csv(tabla_ficticia(5), config.carpetas[0] / "d.csv")
    assert _abrir(cliente, config, "0/d.csv", "t" * 257).status_code == 422
    assert _abrir(cliente, config, "0/" + "x" * 1100).status_code == 422

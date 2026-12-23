"""Fixtures de las pruebas con bases de datos reales en contenedores (marcador `bd`).

Los contenedores se manejan con scripts/bd_pruebas.py. Sin ellos, estas pruebas se saltan.
"""

import os
import socket
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.main import crear_app
from tests.datos import hacer_config
from tests.integracion_bd.semillas import DESTINOS, Entorno, sembrar

VARIABLE = "TDS_PRUEBA_CONTRASENA"
AVISO = "Faltan los contenedores de bases de datos: corra scripts/bd_pruebas.py"
_AQUI = Path(__file__).resolve().parent


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Todas las pruebas de esta carpeta llevan el marcador `bd`."""
    for item in items:
        if _AQUI in item.path.resolve().parents:
            item.add_marker(pytest.mark.bd)


def _puerto_abierto(puerto: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", puerto), timeout=1):
            return True
    except OSError:
        return False


@pytest.fixture(scope="session", params=list(DESTINOS))
def entorno(request: pytest.FixtureRequest) -> Entorno:
    """Un motor con sus datos ficticios sembrados; se salta si no hay contenedores.

    Si la contraseña está definida pero el motor no responde, falla en vez de saltarse: así el
    job `bases-datos` del CI no queda en verde sin haber probado nada.
    """
    destino = DESTINOS[request.param]
    contrasena = os.environ.get(VARIABLE)
    if not contrasena:
        pytest.skip(f"{AVISO} (falta {VARIABLE})")
    if not _puerto_abierto(destino.puerto):
        pytest.fail(f"No responde {destino.motor} en el puerto {destino.puerto}: {AVISO}.")
    datos = Entorno(destino, contrasena)
    sembrar(datos)
    return datos


@pytest.fixture
def config_bd(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def api(config_bd: Config) -> Iterator[TestClient]:
    """Cliente con token y Origin propios; las conexiones se guardan en una carpeta temporal."""
    base = f"http://127.0.0.1:{config_bd.puerto}"
    cabeceras = {"X-TDS-Token": config_bd.token, "Origin": config_bd.origenes[0]}
    with TestClient(crear_app(config_bd), base_url=base, headers=cabeceras) as c:
        yield c


@pytest.fixture
def conexion_id(api: TestClient, entorno: Entorno) -> Iterator[str]:
    """Crea una conexión válida y la borra al terminar."""
    respuesta = api.post("/api/conexiones", json=entorno.cuerpo())
    assert respuesta.status_code == 201, respuesta.text
    identificador: str = respuesta.json()["id"]
    yield identificador
    api.delete(f"/api/conexiones/{identificador}")

"""Fixtures compartidas: configuración con carpetas temporales y aplicación de prueba."""

from collections.abc import Iterator
from pathlib import Path

import keyring
import pytest
from fastapi.testclient import TestClient
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

from app.config import Config
from app.main import crear_app

TOKEN_PRUEBA = "token-de-prueba-ficticio"  # noqa: S105
PUERTO_PRUEBA = 8765
BASE_URL = f"http://127.0.0.1:{PUERTO_PRUEBA}"
ORIGEN_PROPIO = BASE_URL


class KeyringMemoria(KeyringBackend):
    """Almacén de credenciales en un diccionario: las pruebas nunca tocan el de Windows."""

    priority = 1  # type: ignore[assignment]

    def __init__(self) -> None:
        super().__init__()
        self.guardado: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.guardado.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.guardado[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        if (service, username) not in self.guardado:
            raise PasswordDeleteError("no existe")
        del self.guardado[(service, username)]


@pytest.fixture(autouse=True)
def keyring_memoria() -> Iterator[KeyringMemoria]:
    previo = keyring.get_keyring()
    memoria = KeyringMemoria()
    keyring.set_keyring(memoria)
    try:
        yield memoria
    finally:
        keyring.set_keyring(previo)


@pytest.fixture
def carpeta_datos(tmp_path: Path) -> Path:
    carpeta = tmp_path / "datos"
    carpeta.mkdir()
    return carpeta


@pytest.fixture
def dist_falso(tmp_path: Path) -> Path:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "assets" / "app.js").write_text("// ficticio", encoding="utf-8")
    (dist / "index.html").write_text(
        '<html><head><meta name="tds-token" content="%TDS_TOKEN%"></head></html>',
        encoding="utf-8",
    )
    return dist


@pytest.fixture
def config_prueba(tmp_path: Path, carpeta_datos: Path, dist_falso: Path) -> Config:
    return Config(
        carpetas=(carpeta_datos.resolve(),),
        carpeta_temporal=carpeta_datos / ".tmp_duckdb",
        dist=dist_falso,
        puerto=PUERTO_PRUEBA,
        token=TOKEN_PRUEBA,
    )


@pytest.fixture
def cliente(config_prueba: Config) -> Iterator[TestClient]:
    """Cliente con Host válido y sin token (cada prueba agrega lo que necesite)."""
    with TestClient(crear_app(config_prueba), base_url=BASE_URL) as c:
        yield c

"""Almacén de credenciales en memoria para el servidor de las pruebas E2E.

Se activa solo en ese proceso con `PYTHON_KEYRING_BACKEND=tests.keyring_e2e.KeyringMemoria`
(lo fija frontend/playwright.config.ts). Así las pruebas E2E no dependen de que el sistema tenga
un almacén real (el runner de Linux del CI no lo tiene) ni escriben en el de Windows. Las
contraseñas viven solo en la memoria del proceso y se pierden al detenerlo.
"""

from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError


class KeyringMemoria(KeyringBackend):
    priority = 1  # type: ignore[assignment]

    def __init__(self) -> None:
        super().__init__()
        self._guardado: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self._guardado.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self._guardado[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        if (service, username) not in self._guardado:
            raise PasswordDeleteError("no existe")
        del self._guardado[(service, username)]

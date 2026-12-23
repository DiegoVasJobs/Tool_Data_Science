"""GestorConexiones: guardado sin contraseña, almacén de credenciales y archivo dañado.

El almacén de credenciales es el de memoria de `conftest.py`; nunca se toca el de Windows.
Las contraseñas y nombres son ficticios.
"""

import json
import logging
from pathlib import Path

import keyring
import pytest
from keyring.errors import NoKeyringError
from pydantic import SecretStr

from app.config import Config
from app.errores import ArchivoNoEncontrado, ErrorUsuario
from app.esquemas import NuevaConexion
from app.servicios.conexiones import SERVICIO_KEYRING, GestorConexiones
from tests.conftest import KeyringMemoria
from tests.datos import hacer_config

CLAVE = "clave-ficticia-Qw7#"


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def gestor(config: Config) -> GestorConexiones:
    return GestorConexiones(config)


def nueva(contrasena: str | None = CLAVE, nombre: str = "Ventas local") -> NuevaConexion:
    return NuevaConexion(
        nombre=nombre,
        motor="postgresql",
        servidor="127.0.0.1",
        puerto=5432,
        base="ventas",
        usuario="lector_ficticio",
        contrasena=SecretStr(contrasena) if contrasena is not None else None,
    )


def test_el_almacen_de_credenciales_de_las_pruebas_es_el_de_memoria(
    keyring_memoria: KeyringMemoria,
) -> None:
    assert keyring.get_keyring() is keyring_memoria
    keyring.set_password("servicio-x", "cuenta", "valor")
    assert keyring_memoria.guardado == {("servicio-x", "cuenta"): "valor"}


def test_crear_guarda_json_sin_contrasena_y_la_contrasena_en_el_almacen(
    gestor: GestorConexiones, config: Config, keyring_memoria: KeyringMemoria
) -> None:
    c = gestor.crear(nueva())
    assert c.tiene_contrasena and len(c.id) == 16
    texto = config.archivo_conexiones.read_text(encoding="utf-8")
    assert CLAVE not in texto
    assert json.loads(texto) == [
        {
            "id": c.id,
            "nombre": "Ventas local",
            "motor": "postgresql",
            "servidor": "127.0.0.1",
            "puerto": 5432,
            "base": "ventas",
            "usuario": "lector_ficticio",
        }
    ]
    assert keyring_memoria.guardado == {(SERVICIO_KEYRING, c.id): CLAVE}
    assert gestor.listar() == [c]


def test_sin_contrasena_tiene_contrasena_es_falso(gestor: GestorConexiones) -> None:
    for valor in (None, ""):
        c = gestor.crear(nueva(valor))
        assert c.tiene_contrasena is False
    assert [x.tiene_contrasena for x in gestor.listar()] == [False, False]


def test_listar_sin_archivo_da_lista_vacia_y_no_crea_nada(
    gestor: GestorConexiones, config: Config
) -> None:
    assert gestor.listar() == []
    assert not config.archivo_conexiones.exists()


def test_borrar_quita_la_conexion_y_su_contrasena(
    gestor: GestorConexiones, config: Config, keyring_memoria: KeyringMemoria
) -> None:
    a, b = gestor.crear(nueva(nombre="A")), gestor.crear(nueva(nombre="B"))
    gestor.borrar(a.id)
    assert [c.id for c in gestor.listar()] == [b.id]
    assert list(keyring_memoria.guardado) == [(SERVICIO_KEYRING, b.id)]
    assert a.id not in config.archivo_conexiones.read_text(encoding="utf-8")


def test_borrar_una_sin_contrasena_no_falla(gestor: GestorConexiones) -> None:
    c = gestor.crear(nueva(None))
    gestor.borrar(c.id)
    assert gestor.listar() == []


def test_borrar_una_que_no_existe_da_404(gestor: GestorConexiones) -> None:
    with pytest.raises(ArchivoNoEncontrado):
        gestor.borrar("no-existe")


def test_la_escritura_no_deja_archivos_temporales(gestor: GestorConexiones, config: Config) -> None:
    for i in range(3):
        gestor.crear(nueva(nombre=f"c{i}"))
    assert [p.name for p in config.archivo_conexiones.parent.iterdir()] == ["conexiones.json"]


@pytest.mark.parametrize("contenido", ["{ no es json", '{"a": 1}', '[{"id": "x"}]', '["texto"]'])
def test_json_danado_da_error_claro_y_no_rompe_el_arranque(config: Config, contenido: str) -> None:
    config.archivo_conexiones.parent.mkdir(parents=True)
    config.archivo_conexiones.write_text(contenido, encoding="utf-8")
    gestor = GestorConexiones(config)  # crear el gestor no lee el archivo
    with pytest.raises(ErrorUsuario, match="archivo de conexiones guardadas"):
        gestor.listar()
    # El archivo dañado no se pisa al fallar.
    assert config.archivo_conexiones.read_text(encoding="utf-8") == contenido


def test_sin_almacen_de_credenciales_el_error_es_una_frase_sin_la_contrasena(
    gestor: GestorConexiones, config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    def sin_backend(*_: object) -> None:
        raise NoKeyringError(f"detalle interno con {CLAVE}")

    monkeypatch.setattr(keyring, "set_password", sin_backend)
    with pytest.raises(ErrorUsuario) as error:
        gestor.crear(nueva())
    assert CLAVE not in str(error.value) and "almacén de credenciales" in error.value.detalle
    assert not config.archivo_conexiones.exists()  # no quedó una conexión a medias


def test_si_falla_la_escritura_se_quita_la_contrasena(
    gestor: GestorConexiones, keyring_memoria: KeyringMemoria, monkeypatch: pytest.MonkeyPatch
) -> None:
    def falla(*_: object) -> None:
        raise OSError("disco lleno")

    monkeypatch.setattr(gestor, "_escribir", falla)
    with pytest.raises(OSError, match="disco lleno"):
        gestor.crear(nueva())
    assert keyring_memoria.guardado == {}


def test_la_contrasena_no_sale_en_repr_ni_en_logs(
    gestor: GestorConexiones, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    datos = nueva()
    c = gestor.crear(datos)
    gestor.listar()
    for texto in (repr(datos), str(datos), repr(c), c.model_dump_json(), caplog.text):
        assert CLAVE not in texto

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from subida.servidor import crear_app


@pytest.fixture
def entorno(tmp_path: Path) -> tuple[TestClient, Path, Path, Path]:
    permitida = tmp_path / "permitida"
    temporal = tmp_path / "temporal"
    permitida.mkdir()
    temporal.mkdir()
    (permitida / "datos.bin").write_bytes(b"abcdef" * 1000)
    (permitida / "sub").mkdir()
    (tmp_path / "fuera.txt").write_text("secreto ficticio")
    return TestClient(crear_app(permitida, temporal)), permitida, temporal, tmp_path


def test_abrir_ruta_valida(entorno):
    cliente, *_ = entorno
    r = cliente.get("/abrir", params={"ruta": "datos.bin"})
    assert r.status_code == 200
    assert r.json()["bytes"] == 6000


@pytest.mark.parametrize(
    "ruta",
    ["../fuera.txt", "..\\fuera.txt", "sub/../../fuera.txt"],
)
def test_abrir_rechaza_salida_por_puntos(entorno, ruta):
    cliente, *_ = entorno
    assert cliente.get("/abrir", params={"ruta": ruta}).status_code == 403


def test_abrir_rechaza_variante_codificada(entorno):
    cliente, *_ = entorno
    # El %2e%2e viaja en la URL tal cual; el servidor lo decodifica a "..".
    assert cliente.get("/abrir?ruta=%2e%2e/fuera.txt").status_code == 403


def test_abrir_rechaza_ruta_absoluta_del_archivo_de_afuera(entorno):
    cliente, _, _, base = entorno
    assert cliente.get("/abrir", params={"ruta": str(base / "fuera.txt")}).status_code == 400


@pytest.mark.parametrize("ruta", ["C:\\Windows\\win.ini", "/etc/passwd", "\\\\servidor\\x\\y"])
def test_abrir_rechaza_absolutas(entorno, ruta):
    cliente, *_ = entorno
    assert cliente.get("/abrir", params={"ruta": ruta}).status_code == 400


def test_abrir_rechaza_enlace_simbolico_hacia_afuera(entorno):
    cliente, permitida, _, base = entorno
    try:
        (permitida / "enlace.txt").symlink_to(base / "fuera.txt")
    except OSError as error:
        pytest.skip(f"No se pueden crear enlaces simbólicos sin permisos: {error}")
    assert cliente.get("/abrir", params={"ruta": "enlace.txt"}).status_code == 403


def test_abrir_inexistente_y_directorio(entorno):
    cliente, *_ = entorno
    assert cliente.get("/abrir", params={"ruta": "no_existe.bin"}).status_code == 404
    assert cliente.get("/abrir", params={"ruta": "sub"}).status_code == 404


@pytest.mark.parametrize("ruta_api", ["/subir", "/subir-crudo"])
def test_subir_cuenta_bytes_y_limpia_temporal(entorno, ruta_api):
    cliente, _, temporal, _ = entorno
    contenido = b"x" * 3_000_000  # más de 1 MiB: obliga a Starlette a usar disco en /subir
    if ruta_api == "/subir":
        r = cliente.post(ruta_api, files={"archivo": ("a.bin", contenido)})
    else:
        r = cliente.post(ruta_api, content=contenido)
    assert r.status_code == 200
    assert r.json()["bytes"] == len(contenido)
    assert list(temporal.iterdir()) == []

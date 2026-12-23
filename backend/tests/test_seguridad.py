"""Protección local: Host, token, Origin, cabeceras de seguridad y ausencia de CORS."""

import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.main import crear_app
from tests.conftest import BASE_URL, ORIGEN_PROPIO, TOKEN_PRUEBA

CON_TOKEN = {"X-TDS-Token": TOKEN_PRUEBA}
CABECERAS = {
    "content-security-policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
        "form-action 'self'"
    ),
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "cross-origin-opener-policy": "same-origin",
    "x-frame-options": "DENY",
    "cross-origin-resource-policy": "same-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}


def _tiene_cabeceras(respuesta) -> None:  # type: ignore[no-untyped-def]
    for nombre, valor in CABECERAS.items():
        assert respuesta.headers.get(nombre) == valor, nombre


@pytest.mark.parametrize(
    "host",
    [
        "evil.com",
        "evil.com:8765",
        "127.0.0.1.evil.com",
        "localhost:1",
        "127.0.0.1:1",
        "127.0.0.1",
        "localhost",
        "localhost:8765.evil.com",
    ],
)
def test_host_ajeno_o_con_otro_puerto_es_400(cliente: TestClient, host: str) -> None:
    r = cliente.get("/", headers={"Host": host})
    assert r.status_code == 400
    assert "dirección" in r.json()["detalle"]


@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:8765", "LocalHost:8765"])
def test_host_propio_pasa(cliente: TestClient, host: str) -> None:
    assert cliente.get("/", headers={"Host": host}).status_code == 200


def test_api_sin_token_es_401(cliente: TestClient) -> None:
    r = cliente.get("/api/archivos")
    assert r.status_code == 401
    assert "Recargue" in r.json()["detalle"]


@pytest.mark.parametrize("token", ["", "otro", TOKEN_PRUEBA + "x", TOKEN_PRUEBA[:-1]])
def test_api_token_incorrecto_es_401(cliente: TestClient, token: str) -> None:
    r = cliente.get("/api/archivos", headers={"X-TDS-Token": token})
    assert r.status_code == 401


def test_api_token_correcto_es_200(cliente: TestClient) -> None:
    assert cliente.get("/api/archivos", headers=CON_TOKEN).status_code == 200


def test_post_sin_origin_es_403(cliente: TestClient) -> None:
    r = cliente.post("/api/dataset", headers=CON_TOKEN, json={"archivo_id": "0/a.csv"})
    assert r.status_code == 403


@pytest.mark.parametrize("origen", ["http://evil.com", "http://127.0.0.1:9999", "null"])
def test_post_con_origin_ajeno_es_403(cliente: TestClient, origen: str) -> None:
    r = cliente.post(
        "/api/dataset",
        headers={**CON_TOKEN, "Origin": origen},
        json={"archivo_id": "0/a.csv"},
    )
    assert r.status_code == 403


def test_post_con_origin_propio_pasa_el_middleware(cliente: TestClient) -> None:
    r = cliente.post(
        "/api/dataset",
        headers={**CON_TOKEN, "Origin": ORIGEN_PROPIO},
        json={"archivo_id": "0/a.csv"},
    )
    # Lo que responda el servicio (501 o 404 según avance la Tarea 2) no importa aquí.
    assert r.status_code not in (401, 403) or "ruta" in r.json()["detalle"].lower()
    # Hoy el servicio responde 501; lo importante es que no lo frenó el middleware.
    assert "Recargue" not in r.json()["detalle"]
    assert "no viene de esta herramienta" not in r.json()["detalle"]


def test_post_sin_token_y_sin_origin_es_401(cliente: TestClient) -> None:
    assert cliente.post("/api/dataset", json={"archivo_id": "0/a.csv"}).status_code == 401


def test_cabeceras_en_inicio(cliente: TestClient) -> None:
    _tiene_cabeceras(cliente.get("/"))


def test_cabeceras_en_api_200(cliente: TestClient) -> None:
    r = cliente.get("/api/archivos", headers=CON_TOKEN)
    assert r.status_code == 200
    _tiene_cabeceras(r)


def test_cabeceras_en_401(cliente: TestClient) -> None:
    r = cliente.get("/api/archivos")
    assert r.status_code == 401
    _tiene_cabeceras(r)


def test_cabeceras_en_403(cliente: TestClient) -> None:
    r = cliente.post("/api/dataset", headers=CON_TOKEN, json={})
    assert r.status_code == 403
    _tiene_cabeceras(r)


def test_cabeceras_en_404(cliente: TestClient) -> None:
    r = cliente.get("/no-existe")
    assert r.status_code == 404
    _tiene_cabeceras(r)


def test_cabeceras_en_assets(cliente: TestClient) -> None:
    r = cliente.get("/assets/app.js")
    assert r.status_code == 200
    _tiene_cabeceras(r)


def test_cabeceras_en_400_de_host(cliente: TestClient) -> None:
    r = cliente.get("/", headers={"Host": "evil.com"})
    assert r.status_code == 400
    _tiene_cabeceras(r)


def test_error_no_controlado_es_500_generico_con_cabeceras(config_prueba: Config) -> None:
    app = crear_app(config_prueba)

    @app.get("/api/prueba-falla")
    def falla() -> None:  # solo existe en la app de esta prueba
        raise RuntimeError("detalle interno C:\\secreto\\ruta.csv")

    with TestClient(app, base_url=BASE_URL) as c:
        r = c.get("/api/prueba-falla", headers=CON_TOKEN)
    assert r.status_code == 500
    assert r.json() == {
        "detalle": "Ocurrió un error inesperado. Intente de nuevo; si sigue, reinicie el programa."
    }
    assert "secreto" not in r.text
    _tiene_cabeceras(r)
    assert r.headers["cache-control"] == "no-store"


def test_api_no_se_guarda_en_cache(cliente: TestClient) -> None:
    for r in (
        cliente.get("/api/archivos", headers=CON_TOKEN),
        cliente.get("/api/archivos"),  # el 401 tampoco
        cliente.get("/api/dataset", headers=CON_TOKEN),  # ni un error de la API
    ):
        assert r.headers["cache-control"] == "no-store", r.status_code


def test_sin_cors(cliente: TestClient) -> None:
    peticiones = [
        cliente.get("/", headers={"Origin": ORIGEN_PROPIO}),
        cliente.get("/api/archivos", headers={**CON_TOKEN, "Origin": ORIGEN_PROPIO}),
        cliente.get("/api/archivos", headers={"Origin": "http://evil.com"}),
        cliente.options(
            "/api/archivos",
            headers={
                "Origin": "http://evil.com",
                "Access-Control-Request-Method": "GET",
            },
        ),
        cliente.options(
            "/api/archivos",
            headers={
                **CON_TOKEN,
                "Origin": ORIGEN_PROPIO,
                "Access-Control-Request-Method": "POST",
            },
        ),
    ]
    for r in peticiones:
        assert not any(n.lower().startswith("access-control-") for n in r.headers), r.headers


def test_inicio_inyecta_token_y_no_se_guarda_en_cache(cliente: TestClient) -> None:
    r = cliente.get("/")
    assert r.status_code == 200
    assert f'content="{TOKEN_PRUEBA}"' in r.text
    assert "%TDS_TOKEN%" not in r.text
    assert r.headers["cache-control"] == "no-store"


def test_assets_con_cache_larga_y_pagina_sin_cache(cliente: TestClient) -> None:
    # Los archivos de /assets/ llevan un hash en el nombre: pueden guardarse un año (P-5 de la
    # auditoría de rendimiento). La página y la API no: la página trae el token de la sesión.
    activo = cliente.get("/assets/app.js")
    assert activo.status_code == 200
    assert activo.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert "default-src 'self'" in activo.headers["content-security-policy"]
    assert cliente.get("/").headers["cache-control"] == "no-store"


def test_un_websocket_se_cierra_sin_llegar_a_la_aplicacion(config_prueba: Config) -> None:
    from starlette.websockets import WebSocketDisconnect

    app = crear_app(config_prueba)
    llego = []

    @app.websocket("/api/ws-prueba")
    async def ws(websocket) -> None:  # type: ignore[no-untyped-def]
        llego.append(True)
        await websocket.accept()

    with TestClient(app, base_url=BASE_URL) as c:
        for ruta in ("/api/ws-prueba", "/ws-prueba"):
            with pytest.raises(WebSocketDisconnect) as error, c.websocket_connect(ruta):
                pass
            assert error.value.code == 1008
    assert llego == []

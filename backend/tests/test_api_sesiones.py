"""Rutas de las sesiones guardadas (`/api/sesiones`). Datos ficticios en `tmp_path`."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.esquemas import MAX_BYTES_SESION, MAX_PASOS
from app.main import crear_app
from tests.datos import escribir_csv, hacer_config

VENTAS: dict[str, list[Any]] = {
    "id": [1, 2, 3, 4],
    "region": ["Norte", "Sur", "Norte", "Este"],
    "monto": [5.0, 20.0, 30.0, 40.0],
}
FILTRO = {"tipo": "filtrar", "columna": "monto", "operador": "mayor", "valor": 10}


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def cliente(config: Config) -> Iterator[TestClient]:
    base = f"http://127.0.0.1:{config.puerto}"
    cabeceras = {"X-TDS-Token": config.token, "Origin": config.origenes[0]}
    with TestClient(crear_app(config), base_url=base, headers=cabeceras) as c:
        yield c


@pytest.fixture
def abierto(cliente: TestClient, config: Config) -> TestClient:
    escribir_csv(VENTAS, config.carpetas[0] / "ventas.csv")
    assert cliente.post("/api/dataset", json={"archivo_id": "0/ventas.csv"}).status_code == 200
    assert cliente.post("/api/pasos", json=FILTRO).status_code == 200
    return cliente


def guardar(cliente: TestClient, nombre: str = "Mi sesión") -> dict[str, Any]:
    respuesta = cliente.post("/api/sesiones", json={"nombre": nombre})
    assert respuesta.status_code == 201, respuesta.text
    resultado: dict[str, Any] = respuesta.json()
    return resultado


def contenido(**cambios: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "formato": "tool-data-science/sesion",
        "version": 1,
        "nombre": "Importada",
        "creada": "2026-01-01T00:00:00Z",
        "actualizada": "2026-01-01T00:00:00Z",
        "origen": {"tipo": "archivo", "archivo_id": "0/ventas.csv", "tabla": None},
        "pasos": [FILTRO],
    }
    return base | cambios


# --- guardar, listar, renombrar y borrar ------------------------------------------------------


def test_guardar_listar_renombrar_y_borrar(abierto: TestClient) -> None:
    creada = guardar(abierto, "Ventas filtradas")
    assert creada["nombre"] == "Ventas filtradas"
    assert creada["origen"] == "ventas.csv" and creada["pasos"] == 1
    assert abierto.get("/api/sesiones").json() == [creada]

    renombrada = abierto.patch(f"/api/sesiones/{creada['id']}", json={"nombre": "Otro nombre"})
    assert renombrada.status_code == 200 and renombrada.json()["nombre"] == "Otro nombre"

    assert abierto.delete(f"/api/sesiones/{creada['id']}").status_code == 204
    assert abierto.get("/api/sesiones").json() == []
    assert abierto.delete(f"/api/sesiones/{creada['id']}").status_code == 404


def test_guardar_sin_nada_abierto_da_409_con_una_frase(cliente: TestClient) -> None:
    respuesta = cliente.post("/api/sesiones", json={"nombre": "Nada"})
    assert respuesta.status_code == 409
    assert respuesta.json()["detalle"] == "No hay ningún archivo abierto. Abra uno de la lista."


@pytest.mark.parametrize("nombre", ["", "x" * 81])
def test_un_nombre_vacio_o_de_mas_de_80_caracteres_da_422(abierto: TestClient, nombre: str) -> None:
    assert abierto.post("/api/sesiones", json={"nombre": nombre}).status_code == 422
    creada = guardar(abierto)
    assert (
        abierto.patch(f"/api/sesiones/{creada['id']}", json={"nombre": nombre}).status_code == 422
    )
    assert abierto.get("/api/sesiones").json()[0]["nombre"] == "Mi sesión"


@pytest.mark.parametrize("sesion_id", ["no-es-hex", "ABCDEF", "g" * 5, "a" * 65])
def test_un_id_que_no_es_hexadecimal_da_422(cliente: TestClient, sesion_id: str) -> None:
    assert cliente.delete(f"/api/sesiones/{sesion_id}").status_code == 422
    assert cliente.get(f"/api/sesiones/{sesion_id}/archivo").status_code == 422
    assert cliente.post(f"/api/sesiones/{sesion_id}/abrir").status_code == 422


def test_un_id_hexadecimal_que_no_existe_da_404(cliente: TestClient) -> None:
    for respuesta in (
        cliente.delete("/api/sesiones/abcdef"),
        cliente.get("/api/sesiones/abcdef/archivo"),
        cliente.post("/api/sesiones/abcdef/abrir"),
        cliente.patch("/api/sesiones/abcdef", json={"nombre": "x"}),
    ):
        assert respuesta.status_code == 404
        assert respuesta.json()["detalle"] == "No existe esa sesión. Actualice la lista."


def test_sin_token_o_con_otro_origen_se_rechaza(config: Config) -> None:
    base = f"http://127.0.0.1:{config.puerto}"
    with TestClient(crear_app(config), base_url=base) as c:
        assert c.get("/api/sesiones").status_code == 401
        malos = {"X-TDS-Token": config.token, "Origin": "http://otro.example"}
        assert c.post("/api/sesiones", json={"nombre": "x"}, headers=malos).status_code == 403


# --- abrir ------------------------------------------------------------------------------------


def test_abrir_reaplica_los_pasos_y_devuelve_lo_abierto(abierto: TestClient) -> None:
    antes = abierto.get("/api/dataset/filas").json()
    creada = guardar(abierto)
    assert abierto.delete("/api/pasos").status_code in (200, 204)

    respuesta = abierto.post(f"/api/sesiones/{creada['id']}/abrir")

    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert (cuerpo["aplicados"], cuerpo["total"], cuerpo["aviso"]) == (1, 1, None)
    assert cuerpo["info"]["nombre"] == "ventas.csv" and cuerpo["info"]["filas"] == 4
    assert abierto.get("/api/dataset/filas").json() == antes


def test_abrir_con_un_paso_que_falla_informa_cuantos_se_aplicaron(
    abierto: TestClient, config: Config
) -> None:
    creada = guardar(abierto)
    escribir_csv({"id": [1, 2], "region": ["a", "b"]}, config.carpetas[0] / "ventas.csv")

    respuesta = abierto.post(f"/api/sesiones/{creada['id']}/abrir")

    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert (cuerpo["aplicados"], cuerpo["total"]) == (0, 1)
    assert cuerpo["aviso"].startswith("No se pudo aplicar el único paso (Filtrar: monto")
    # El origen real viene en la respuesta: la interfaz no necesita pedir el archivo de la sesión.
    assert cuerpo["origen"] == {"tipo": "archivo", "archivo_id": "0/ventas.csv", "tabla": None}


def test_abrir_con_el_archivo_borrado_da_404_con_una_frase(
    abierto: TestClient, config: Config
) -> None:
    creada = guardar(abierto)
    (config.carpetas[0] / "ventas.csv").unlink()
    respuesta = abierto.post(f"/api/sesiones/{creada['id']}/abrir")
    assert respuesta.status_code == 404
    assert respuesta.json()["detalle"] == "No se encontró el archivo. Actualice la lista."


# --- exportar e importar ----------------------------------------------------------------------


def test_exportar_entrega_el_archivo_y_se_puede_importar_de_vuelta(abierto: TestClient) -> None:
    creada = guardar(abierto, "Para llevar / ahora")

    exportada = abierto.get(f"/api/sesiones/{creada['id']}/archivo")

    assert exportada.status_code == 200
    assert (
        exportada.headers["content-disposition"]
        == 'attachment; filename="Para_llevar_ahora.sesion.json"; '
        "filename*=UTF-8''Para_llevar_ahora.sesion.json"
    )
    cuerpo = exportada.json()
    assert cuerpo["formato"] == "tool-data-science/sesion" and cuerpo["version"] == 1
    assert cuerpo["pasos"] == [FILTRO | {"tipo": "filtrar"}]
    assert "id" not in cuerpo

    importada = abierto.post("/api/sesiones/importar", content=exportada.content)

    assert importada.status_code == 201
    assert importada.json()["id"] != creada["id"] and importada.json()["pasos"] == 1
    assert len(abierto.get("/api/sesiones").json()) == 2
    otra = abierto.get(f"/api/sesiones/{importada.json()['id']}/archivo").json()
    # Igual salvo la fecha y la marca de importada (se pide confirmación antes de abrirla).
    assert otra["importada"] is True and cuerpo["importada"] is False
    assert {k: v for k, v in otra.items() if k not in ("actualizada", "importada")} == {
        k: v for k, v in cuerpo.items() if k not in ("actualizada", "importada")
    }


def test_importar_un_archivo_de_mas_de_un_megabyte_da_413_sin_guardar_nada(
    cliente: TestClient, config: Config
) -> None:
    relleno = json.dumps(contenido(nombre="x" * (MAX_BYTES_SESION + 10)))
    respuesta = cliente.post("/api/sesiones/importar", content=relleno)
    assert respuesta.status_code == 413
    assert respuesta.json()["detalle"] == (
        "El archivo de sesión es demasiado grande (más de 1 MB). Elija otro archivo."
    )
    assert not config.carpeta_sesiones.exists()


@pytest.mark.parametrize(
    "cuerpo",
    [
        b"esto no es json",
        b"[]",
        b"",
        json.dumps(contenido(version=2)).encode(),
        json.dumps(contenido(extra=True)).encode(),
        json.dumps(contenido(nombre="")).encode(),
        json.dumps(contenido(nombre="x" * 81)).encode(),
        json.dumps(
            contenido(origen={"tipo": "archivo", "archivo_id": "0/a.csv", "ruta": "C:/x"})
        ).encode(),
        json.dumps(contenido(pasos=[FILTRO] * (MAX_PASOS + 1))).encode(),
    ],
)
def test_importar_algo_que_no_es_una_sesion_valida_da_400_sin_guardar_nada(
    cliente: TestClient, config: Config, cuerpo: bytes
) -> None:
    respuesta = cliente.post("/api/sesiones/importar", content=cuerpo)
    assert respuesta.status_code == 400
    assert respuesta.json()["detalle"].startswith("El archivo no es una sesión válida")
    assert not config.carpeta_sesiones.exists()


def test_una_sesion_importada_con_ruta_fuera_de_las_carpetas_no_se_abre(
    cliente: TestClient, config: Config
) -> None:
    escribir_csv(VENTAS, config.carpetas[0].parent / "fuera.csv")
    malo = contenido(origen={"tipo": "archivo", "archivo_id": "0/../fuera.csv"}, pasos=[])
    importada = cliente.post("/api/sesiones/importar", content=json.dumps(malo))
    assert importada.status_code == 201  # la ruta se comprueba al abrir

    respuesta = cliente.post(f"/api/sesiones/{importada.json()['id']}/abrir")

    assert respuesta.status_code == 403
    assert respuesta.json()["detalle"] == "La ruta del archivo no está permitida."
    assert cliente.get("/api/dataset").status_code == 409  # no se abrió nada


def test_una_sesion_importada_con_una_conexion_inexistente_da_404(cliente: TestClient) -> None:
    malo = contenido(
        origen={"tipo": "bd", "conexion_id": "abcdef", "esquema": "main", "tabla": "t"}, pasos=[]
    )
    importada = cliente.post("/api/sesiones/importar", content=json.dumps(malo))
    assert importada.status_code == 201
    assert importada.json()["origen"] == "una conexión que ya no existe (main.t)"

    respuesta = cliente.post(f"/api/sesiones/{importada.json()['id']}/abrir")

    assert respuesta.status_code == 404
    assert respuesta.json()["detalle"] == "No existe esa conexión."


@pytest.mark.parametrize(
    ("nombre", "ascii_esperado"), [("日本語", "sesion"), ("Año 2026", "Ano_2026")]
)
def test_exportar_con_un_nombre_no_latino_no_falla(
    abierto: TestClient, nombre: str, ascii_esperado: str
) -> None:
    creada = guardar(abierto, nombre)

    respuesta = abierto.get(f"/api/sesiones/{creada['id']}/archivo")

    assert respuesta.status_code == 200
    disposicion = respuesta.headers["content-disposition"]
    assert f'filename="{ascii_esperado}.sesion.json"' in disposicion
    assert "filename*=UTF-8''" in disposicion

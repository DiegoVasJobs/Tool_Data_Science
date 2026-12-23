"""Cifrado, avisos de escritura, tiempos y listados especiales contra bases reales.

Las conexiones a los contenedores son a 127.0.0.1: en ese caso no se exige TLS y se ignora el modo
de cifrado (los datos no pasan por la red).
"""

import dataclasses
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.conectores import bd
from app.config import Config
from app.esquemas import Conexion
from tests.integracion_bd.semillas import (
    ESQUEMA_CON_NOMBRE_AJENO,
    REPETIDAS,
    RESUMEN,
    TABLA_CATALOGO,
    USUARIO_LECTOR,
    Entorno,
)


def _abrir(api: TestClient, conexion_id: str, entorno: Entorno, tabla: str, **extra: Any) -> Any:
    cuerpo = {"conexion_id": conexion_id, "esquema": entorno.esquema, "tabla": tabla, **extra}
    return api.post("/api/dataset/bd", json=cuerpo)


@pytest.fixture
def conexion_con(api: TestClient) -> Iterator[Any]:
    """Crea conexiones con el cuerpo que se pida y las borra al terminar."""
    creadas: list[str] = []

    def crear(cuerpo: dict[str, Any]) -> str:
        respuesta = api.post("/api/conexiones", json=cuerpo)
        assert respuesta.status_code == 201, respuesta.text
        creadas.append(respuesta.json()["id"])
        return str(respuesta.json()["id"])

    yield crear
    for identificador in creadas:
        api.delete(f"/api/conexiones/{identificador}")


# --- cifrado: en este equipo se ignora ---------------------------------------------------------


@pytest.mark.parametrize("cifrado", ["verificado", "sin_verificar", "sin_cifrado"])
def test_en_127_0_0_1_cualquier_modo_de_cifrado_conecta(
    api: TestClient, entorno: Entorno, cifrado: str
) -> None:
    respuesta = api.post("/api/conexiones/probar", json=entorno.cuerpo(cifrado=cifrado))

    assert respuesta.status_code == 200, respuesta.text


# --- SQL Server: aviso si el usuario puede escribir (S-6) --------------------------------------


def test_sql_server_avisa_con_un_usuario_que_puede_escribir_y_no_con_uno_de_solo_lectura(
    api: TestClient, entorno: Entorno, conexion_con: Any
) -> None:
    if entorno.motor != "sqlserver":
        pytest.skip("El aviso de escritura solo existe en SQL Server")

    admin = api.post("/api/conexiones/probar", json=entorno.cuerpo()).json()
    lector = api.post("/api/conexiones/probar", json=entorno.cuerpo(usuario=USUARIO_LECTOR)).json()

    assert admin["aviso"] == bd.AVISO_PUEDE_ESCRIBIR
    assert lector["mensaje"] and lector["aviso"] is None
    # Al abrir una tabla, el mismo aviso va en la nota solo con el usuario que puede escribir.
    con_admin = conexion_con(entorno.cuerpo(nombre="admin"))
    con_lector = conexion_con(entorno.cuerpo(nombre="lector", usuario=USUARIO_LECTOR))
    nota_admin = _abrir(api, con_admin, entorno, "pedidos", modo="parte", filas=10).json()["nota"]
    nota_lector = _abrir(api, con_lector, entorno, "pedidos", modo="parte", filas=10).json()["nota"]
    assert bd.AVISO_PUEDE_ESCRIBIR in nota_admin
    assert bd.AVISO_PUEDE_ESCRIBIR not in (nota_lector or "")


def test_el_usuario_lector_de_sql_server_puede_leer_las_tablas(
    api: TestClient, entorno: Entorno, conexion_con: Any
) -> None:
    if entorno.motor != "sqlserver":
        pytest.skip("Solo SQL Server tiene el usuario de solo lectura")
    identificador = conexion_con(entorno.cuerpo(usuario=USUARIO_LECTOR))

    respuesta = _abrir(api, identificador, entorno, "pedidos", modo="parte", filas=5)

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["filas"] == 5


# --- listados especiales -----------------------------------------------------------------------


def test_postgresql_lista_y_abre_las_vistas_materializadas(
    api: TestClient, entorno: Entorno, conexion_id: str
) -> None:
    if entorno.motor != "postgresql":
        pytest.skip("Las vistas materializadas son de PostgreSQL")

    tablas = api.get(f"/api/conexiones/{conexion_id}/tablas").json()
    assert {"esquema": entorno.esquema, "nombre": RESUMEN} in tablas
    respuesta = _abrir(api, conexion_id, entorno, RESUMEN, modo="completa")

    assert respuesta.status_code == 200, respuesta.text
    assert {c["nombre"] for c in respuesta.json()["columnas"]} == {"id", "cliente"}


def test_un_esquema_de_usuario_con_nombre_de_sistema_de_otro_motor_se_lista(
    api: TestClient, entorno: Entorno, conexion_id: str
) -> None:
    esquema = ESQUEMA_CON_NOMBRE_AJENO.get(entorno.motor)
    if esquema is None:
        pytest.skip("MySQL solo lista la base de la conexión")

    tablas = api.get(f"/api/conexiones/{conexion_id}/tablas").json()

    assert {"esquema": esquema, "nombre": TABLA_CATALOGO} in tablas
    respuesta = api.post(
        "/api/dataset/bd",
        json={"conexion_id": conexion_id, "esquema": esquema, "tabla": TABLA_CATALOGO},
    )
    assert respuesta.status_code == 200, respuesta.text


def test_postgresql_renombra_columnas_que_solo_difieren_en_mayusculas_y_lo_dice(
    api: TestClient, entorno: Entorno, conexion_id: str
) -> None:
    if entorno.motor != "postgresql":
        pytest.skip("Solo PostgreSQL distingue mayúsculas en los nombres de columna")

    info = _abrir(api, conexion_id, entorno, REPETIDAS, modo="completa").json()

    assert [c["nombre"] for c in info["columnas"]] == ["ID", "id_1"]
    assert "«id» pasó a «id_1»" in info["nota"]


# --- tiempo agotado: cada driver se reconoce por su tipo de error (R S-1) ----------------------

_DORMIR = {
    "postgresql": "SELECT pg_sleep(4)",
    "mysql": "SELECT SLEEP(4)",
    "sqlserver": "WAITFOR DELAY '00:00:04'",
}


def test_un_tiempo_agotado_real_se_reconoce_en_cada_motor(
    entorno: Entorno, config_bd: Config
) -> None:
    config = dataclasses.replace(config_bd, segundos_consulta_bd=1)
    conexion = Conexion(
        id="tiempo",
        nombre="t",
        motor=entorno.motor,  # type: ignore[arg-type]
        servidor="127.0.0.1",
        puerto=entorno.destino.puerto,
        base=entorno.destino.base,
        usuario=entorno.destino.usuario,
        cifrado="verificado",
        tiene_contrasena=True,
    )
    motor = bd.crear_motor(conexion, entorno.contrasena, config)
    try:

        def dormir() -> None:
            with motor.connect() as con:
                con.execute(text(_DORMIR[entorno.motor]))

        with pytest.raises(Exception) as error:  # noqa: PT011
            dormir()
        assert bd._es_tiempo_agotado(error.value), repr(error.value.__class__)
        # Y por el camino real de la herramienta: frase propia, sin el texto del driver.
        with pytest.raises(bd.ConexionFallida) as filtrado:
            bd._sin_filtrar(bd.MSG_NO_LEYO, dormir, bd.mensaje_tiempo_agotado(1))
        assert filtrado.value.detalle == bd.mensaje_tiempo_agotado(1)
        assert filtrado.value.__context__ is None and filtrado.value.__cause__ is None
    finally:
        motor.dispose()

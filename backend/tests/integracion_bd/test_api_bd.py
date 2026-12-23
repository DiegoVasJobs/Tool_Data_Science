"""Conexiones y apertura de tablas contra bases reales, por la API (contrato de la Fase 3b)."""

import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.config import Config
from app.esquemas import Conexion
from tests.integracion_bd.semillas import (
    COLUMNA_BINARIA,
    FILAS_PEDIDOS,
    FILAS_RARA,
    NOMBRE_RARO,
    VACIA,
    VISTA,
    Entorno,
    esquemas_sistema,
    generar_pedidos,
)

CONTRASENA_MALA = "Mala-contrasena-ficticia-9"  # noqa: S105


def _abrir(api: TestClient, conexion_id: str, entorno: Entorno, tabla: str, **extra: Any) -> Any:
    cuerpo = {"conexion_id": conexion_id, "esquema": entorno.esquema, "tabla": tabla, **extra}
    return api.post("/api/dataset/bd", json=cuerpo)


def _tipos(info: dict[str, Any]) -> dict[str, str]:
    return {c["nombre"]: c["tipo"] for c in info["columnas"]}


def test_probar_una_conexion_correcta_responde_con_un_mensaje(
    api: TestClient, entorno: Entorno
) -> None:
    respuesta = api.post("/api/conexiones/probar", json=entorno.cuerpo())

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["mensaje"]
    assert entorno.contrasena not in respuesta.text
    if entorno.motor != "sqlserver":  # el aviso de escritura solo existe en SQL Server (S-6)
        assert respuesta.json()["aviso"] is None


def test_contrasena_incorrecta_da_502_con_una_frase_sin_la_contrasena(
    api: TestClient, entorno: Entorno
) -> None:
    respuesta = api.post("/api/conexiones/probar", json=entorno.cuerpo(contrasena=CONTRASENA_MALA))

    assert respuesta.status_code == 502, respuesta.text
    detalle = respuesta.json()["detalle"]
    assert detalle.strip() and "\n" not in detalle
    for secreto in (entorno.contrasena, CONTRASENA_MALA):
        assert secreto not in respuesta.text


def test_crear_una_conexion_no_devuelve_la_contrasena_y_se_puede_listar_y_borrar(
    api: TestClient, entorno: Entorno
) -> None:
    creada = api.post("/api/conexiones", json=entorno.cuerpo())
    assert creada.status_code == 201, creada.text
    identificador = creada.json()["id"]
    try:
        assert creada.json()["tiene_contrasena"] is True
        listado = api.get("/api/conexiones")
        assert [c["id"] for c in listado.json()] == [identificador]
        for texto in (creada.text, listado.text):
            assert entorno.contrasena not in texto
    finally:
        borrada = api.delete(f"/api/conexiones/{identificador}")

    assert borrada.status_code == 204
    assert api.get("/api/conexiones").json() == []
    assert api.get(f"/api/conexiones/{identificador}/tablas").status_code == 404


def test_las_tablas_incluyen_pedidos_la_vista_y_la_tabla_rara_sin_esquemas_del_sistema(
    api: TestClient, entorno: Entorno, conexion_id: str
) -> None:
    respuesta = api.get(f"/api/conexiones/{conexion_id}/tablas")

    assert respuesta.status_code == 200, respuesta.text
    tablas = respuesta.json()
    pares = {(t["esquema"], t["nombre"]) for t in tablas}
    for nombre in ("pedidos", VISTA, NOMBRE_RARO, VACIA):
        assert (entorno.esquema, nombre) in pares
    assert not {t["esquema"] for t in tablas} & esquemas_sistema(entorno.motor)


def test_abrir_una_parte_carga_las_filas_pedidas_y_avisa_que_hay_mas(
    api: TestClient, entorno: Entorno, conexion_id: str
) -> None:
    respuesta = _abrir(api, conexion_id, entorno, "pedidos", modo="parte", filas=1000)

    assert respuesta.status_code == 200, respuesta.text
    info = respuesta.json()
    assert info["filas"] == 1000
    assert info["nota"]
    assert "1000" in info["nota"] and "más" in info["nota"]


def test_abrir_toda_la_tabla_carga_todas_las_filas_sin_aviso_de_recorte(
    api: TestClient, entorno: Entorno, conexion_id: str
) -> None:
    respuesta = _abrir(api, conexion_id, entorno, "pedidos", modo="completa")

    assert respuesta.status_code == 200, respuesta.text
    info = respuesta.json()
    assert info["filas"] == FILAS_PEDIDOS
    assert "primeras" not in (info["nota"] or "")
    assert api.get("/api/dataset/filas", params={"desde": 0, "cantidad": 1}).json()["total"] == (
        FILAS_PEDIDOS
    )


def test_los_tipos_de_las_columnas_son_los_esperados(
    api: TestClient, entorno: Entorno, conexion_id: str
) -> None:
    info = _abrir(api, conexion_id, entorno, "pedidos", modo="completa").json()

    tipos = _tipos(info)
    assert tipos["id"] == "entero"
    assert tipos["monto"] == "decimal"
    assert tipos["cliente"] == "texto"
    assert tipos["fecha"] == "fecha"
    assert tipos["creado"] in ("fecha", "texto")
    # En MariaDB un booleano es un entero de 1 byte.
    assert tipos["activo"] in (
        ("booleano", "entero") if entorno.motor == "mysql" else ("booleano",)
    )
    assert tipos["nota"] == "texto"
    if entorno.motor == "postgresql":
        assert tipos["codigo"] == "texto" and tipos["datos"] in ("texto",)


def test_los_valores_de_la_primera_pagina_son_los_generados(
    api: TestClient, entorno: Entorno, conexion_id: str
) -> None:
    _abrir(api, conexion_id, entorno, "pedidos", modo="completa")
    esperadas = [f for _, f in zip(range(100), generar_pedidos(), strict=False)]

    pagina = api.get("/api/dataset/filas", params={"desde": 0, "cantidad": 100}).json()

    filas = sorted(pagina["filas"], key=lambda f: f["id"])
    assert len(filas) == 100
    for fila, esperada in zip(filas, esperadas, strict=True):
        assert fila["id"] == esperada["id"]
        assert fila["cliente"] == esperada["cliente"]
        assert float(fila["monto"]) == pytest.approx(float(esperada["monto"]))
        assert str(fila["fecha"])[:10] == esperada["fecha"].isoformat()
        assert fila["nota"] == esperada["nota"]
        assert bool(fila["activo"]) is esperada["activo"]


def test_una_tabla_con_nombre_dificil_se_abre(
    api: TestClient, entorno: Entorno, conexion_id: str
) -> None:
    respuesta = _abrir(api, conexion_id, entorno, NOMBRE_RARO, modo="completa")

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["filas"] == FILAS_RARA
    assert respuesta.json()["tabla"].endswith(NOMBRE_RARO)


def test_una_vista_se_abre_como_una_tabla(
    api: TestClient, entorno: Entorno, conexion_id: str
) -> None:
    respuesta = _abrir(api, conexion_id, entorno, VISTA, modo="completa")

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["filas"] == FILAS_PEDIDOS


def test_una_tabla_vacia_da_un_error_claro(
    api: TestClient, entorno: Entorno, conexion_id: str
) -> None:
    respuesta = _abrir(api, conexion_id, entorno, VACIA, modo="completa")

    assert respuesta.status_code in (400, 422), respuesta.text
    assert respuesta.json()["detalle"].strip()


@pytest.mark.parametrize("tabla", ["no_existe", "pedidos; DROP TABLE pedidos", "pedidos --"])
def test_una_tabla_que_no_esta_en_la_lista_se_rechaza(
    api: TestClient, entorno: Entorno, conexion_id: str, tabla: str
) -> None:
    respuesta = _abrir(api, conexion_id, entorno, tabla, modo="completa")

    assert respuesta.status_code in (400, 403, 404), respuesta.text
    assert respuesta.json()["detalle"].strip()


def test_un_esquema_que_no_esta_en_la_lista_se_rechaza(
    api: TestClient, entorno: Entorno, conexion_id: str
) -> None:
    cuerpo = {"conexion_id": conexion_id, "esquema": "information_schema", "tabla": "tables"}

    respuesta = api.post("/api/dataset/bd", json=cuerpo)

    assert respuesta.status_code in (400, 403, 404), respuesta.text


def test_la_columna_binaria_no_se_copia_y_la_nota_lo_dice(
    api: TestClient, entorno: Entorno, conexion_id: str
) -> None:
    info = _abrir(api, conexion_id, entorno, "pedidos", modo="completa").json()

    assert COLUMNA_BINARIA not in _tipos(info)
    assert info["nota"] and COLUMNA_BINARIA in info["nota"]


def test_la_conexion_de_solo_lectura_no_deja_escribir(entorno: Entorno, config_bd: Config) -> None:
    if entorno.motor == "sqlserver":
        pytest.skip(
            "SQL Server no tiene solo lectura de sesión: depende de los permisos del usuario"
        )
    from app.conectores.bd import crear_motor

    conexion = Conexion(
        id="solo-lectura-prueba",
        nombre="prueba",
        motor=entorno.motor,  # type: ignore[arg-type]
        servidor="127.0.0.1",
        puerto=entorno.destino.puerto,
        base=entorno.destino.base,
        usuario=entorno.destino.usuario,
        cifrado="verificado",
        tiene_contrasena=True,
    )
    motor_ro = crear_motor(conexion, entorno.contrasena, config_bd)
    try:
        with pytest.raises(DBAPIError), motor_ro.begin() as con:
            con.execute(text(f"INSERT INTO {entorno.esquema}.pedidos (id) VALUES (999999)"))
    finally:
        motor_ro.dispose()


def test_la_contrasena_no_aparece_en_ninguna_respuesta_ni_en_los_logs(
    api: TestClient, entorno: Entorno, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    respuestas = []
    creada = api.post("/api/conexiones", json=entorno.cuerpo())
    respuestas.append(creada)
    identificador = creada.json().get("id", "sin-id")
    try:
        respuestas.append(api.get("/api/conexiones"))
        respuestas.append(api.get(f"/api/conexiones/{identificador}/tablas"))
        respuestas.append(_abrir(api, identificador, entorno, "pedidos", modo="parte", filas=10))
        respuestas.append(api.get("/api/dataset"))
        respuestas.append(
            api.post("/api/conexiones/probar", json=entorno.cuerpo(contrasena=CONTRASENA_MALA))
        )
    finally:
        api.delete(f"/api/conexiones/{identificador}")

    for respuesta in respuestas:
        assert entorno.contrasena not in respuesta.text
        assert CONTRASENA_MALA not in respuesta.text
    assert entorno.contrasena not in caplog.text
    assert CONTRASENA_MALA not in caplog.text

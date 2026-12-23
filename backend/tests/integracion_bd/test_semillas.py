"""Comprueba, sin pasar por la API, que cada contenedor responde y tiene los datos ficticios."""

import secrets

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError

from tests.integracion_bd.semillas import (
    FILAS_PEDIDOS,
    FILAS_RARA,
    NOMBRE_RARO,
    VACIA,
    VISTA,
    Entorno,
    _calificada,
)


def _contar(entorno: Entorno, tabla: str) -> int:
    motor = entorno.motor_admin()
    try:
        with motor.connect() as con:
            nombre = _calificada(motor, entorno.esquema, tabla)
            return int(con.execute(text(f"SELECT COUNT(*) FROM {nombre}")).scalar_one())
    finally:
        motor.dispose()


def test_el_servidor_acepta_la_contrasena_de_la_prueba(entorno: Entorno) -> None:
    motor = entorno.motor_admin()
    try:
        with motor.connect() as con:
            assert con.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        motor.dispose()


def test_el_servidor_rechaza_una_contrasena_incorrecta(entorno: Entorno) -> None:
    url = URL.create(
        entorno.destino.driver,
        username=entorno.destino.usuario,
        password="Mala-" + secrets.token_hex(8),  # incorrecta a propósito, distinta en cada corrida
        host="127.0.0.1",
        port=entorno.destino.puerto,
        database=entorno.destino.base,
    )
    motor = create_engine(url)
    try:
        with pytest.raises(DBAPIError), motor.connect():
            pass
    finally:
        motor.dispose()


@pytest.mark.parametrize(
    ("tabla", "filas"),
    [
        ("pedidos", FILAS_PEDIDOS),
        (VISTA, FILAS_PEDIDOS),
        (NOMBRE_RARO, FILAS_RARA),
        (VACIA, 0),
    ],
)
def test_las_semillas_tienen_las_filas_esperadas(entorno: Entorno, tabla: str, filas: int) -> None:
    assert _contar(entorno, tabla) == filas

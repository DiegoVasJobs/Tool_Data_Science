"""Formato de números en los textos para la persona usuaria."""

import pytest

from app.servicios.formato import miles


@pytest.mark.parametrize(
    ("n", "texto"),
    [
        (0, "0"),
        (999, "999"),
        (2500, "2500"),
        (9999, "9999"),
        (10_000, "10.000"),
        (1_000_000, "1.000.000"),
        (-2500, "-2500"),
        (-12_345, "-12.345"),
    ],
)
def test_miles_sigue_la_norma_del_espanol_como_la_interfaz(n: int, texto: str) -> None:
    assert miles(n) == texto

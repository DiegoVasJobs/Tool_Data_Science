"""Arranque: el servidor real no obedece al almacén de credenciales de las pruebas (S-8)."""

import pytest

from app.__main__ import VARIABLE_KEYRING, VARIABLE_PERMITIR_KEYRING, aislar_keyring_de_pruebas

MEMORIA = "tests.keyring_e2e.KeyringMemoria"


def test_sin_el_permiso_se_ignora_el_almacen_pedido_por_el_entorno(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(VARIABLE_KEYRING, MEMORIA)
    monkeypatch.delenv(VARIABLE_PERMITIR_KEYRING, raising=False)
    aislar_keyring_de_pruebas()
    import os

    assert VARIABLE_KEYRING not in os.environ


@pytest.mark.parametrize("valor", ["0", "", "true", "si"])
def test_solo_el_valor_uno_da_el_permiso(monkeypatch: pytest.MonkeyPatch, valor: str) -> None:
    monkeypatch.setenv(VARIABLE_KEYRING, MEMORIA)
    monkeypatch.setenv(VARIABLE_PERMITIR_KEYRING, valor)
    aislar_keyring_de_pruebas()
    import os

    assert VARIABLE_KEYRING not in os.environ


def test_con_el_permiso_se_respeta_el_almacen_de_las_pruebas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(VARIABLE_KEYRING, MEMORIA)
    monkeypatch.setenv(VARIABLE_PERMITIR_KEYRING, "1")
    aislar_keyring_de_pruebas()
    import os

    assert os.environ[VARIABLE_KEYRING] == MEMORIA


def test_sin_la_variable_no_hace_nada(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(VARIABLE_KEYRING, raising=False)
    monkeypatch.delenv(VARIABLE_PERMITIR_KEYRING, raising=False)
    aislar_keyring_de_pruebas()  # no falla


def test_main_aisla_el_almacen_antes_de_crear_la_aplicacion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import os
    import sys

    from app import __main__ as arranque

    visto: dict[str, str | None] = {}

    def falsa(config: object) -> None:
        visto["variable"] = os.environ.get(VARIABLE_KEYRING)
        raise SystemExit(0)

    monkeypatch.setenv(VARIABLE_KEYRING, MEMORIA)
    monkeypatch.delenv(VARIABLE_PERMITIR_KEYRING, raising=False)
    monkeypatch.setattr(arranque, "crear_app", falsa)
    monkeypatch.setattr(sys, "argv", ["app"])
    with pytest.raises(SystemExit):
        arranque.main()
    assert visto["variable"] is None

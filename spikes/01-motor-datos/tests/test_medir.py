"""Lógica de límites de medir.py con operaciones internas falsas."""

import os
import time
from pathlib import Path

import psutil

import medir

ENTORNO = {**os.environ, medir.VARIABLE_PRUEBAS: "1"}
FALSA = Path("no_se_usa")


def caso(operacion: str, **limites: float) -> tuple[dict, set[int]]:
    pids: set[int] = set()
    fila = medir.correr_caso(
        "pandas_c", "csv", 1, operacion, 1, ruta=FALSA, entorno=ENTORNO, pids_vistos=pids, **limites
    )
    return fila, pids


def sin_huerfanos(pids: set[int]) -> None:
    time.sleep(0.5)
    assert not [p for p in pids if psutil.pid_exists(p) and p != os.getpid()]


def test_supera_el_limite_de_memoria() -> None:
    fila, pids = caso("_consumir_memoria:800", limite_mb=300)
    assert fila["completo"] is False
    assert fila["motivo"].startswith("memoria")
    assert len(pids) >= 1
    sin_huerfanos(pids)


def test_memoria_medida_es_la_del_interprete_real() -> None:
    # En Windows, sys.executable del venv es un lanzador de unos 5 MB: si se midiera ese
    # proceso, el pico no llegaría a los 400 MB reservados por el intérprete real.
    fila, _ = caso("_consumir_memoria:400", limite_mb=3000)
    assert fila["completo"] is True
    assert fila["memoria_pico_mb"] >= 400


def test_pico_breve_sobre_el_limite_no_cuenta_como_completo() -> None:
    # Reserva y libera de inmediato (sin espera): el vigilante puede no verlo entre muestras,
    # pero el pico informado por el hijo supera el límite y el caso no debe contar.
    fila, pids = caso("_consumir_memoria:800:0", limite_mb=300)
    assert fila["completo"] is False
    assert fila["motivo"].startswith("memoria")
    sin_huerfanos(pids)


def test_supera_el_limite_de_tiempo() -> None:
    fila, pids = caso("_dormir:30", limite_s=2)
    assert fila["completo"] is False
    assert fila["motivo"].startswith("tiempo")
    sin_huerfanos(pids)


def test_caso_normal_completa() -> None:
    fila, _ = caso("_dormir:0.2")
    assert fila["completo"] is True
    assert fila["motivo"] is None
    for campo in ("segundos_abrir", "segundos_operacion", "memoria_base_mb", "memoria_pico_mb"):
        assert isinstance(fila[campo], float)
    assert fila["segundos_operacion"] >= 0.2


CLAVES_RESULTADO = {
    "motor",
    "formato",
    "filas",
    "operacion",
    "repeticion",
    "segundos_abrir",
    "segundos_operacion",
    "memoria_base_mb",
    "memoria_pico_mb",
    "completo",
    "motivo",
    "limite_mb",
    "duckdb_memoria",
}


def test_la_fila_de_resultado_solo_tiene_claves_conocidas() -> None:
    # resultados.json se versiona en un repositorio público: una clave nueva (por ejemplo,
    # la ruta del archivo o un mensaje de error con rutas) tiene que agregarse a propósito.
    fila, _ = caso("_dormir:0.1")
    assert set(fila) == CLAVES_RESULTADO
    textos = [v for v in fila.values() if isinstance(v, str)]
    assert not [t for t in textos if "\\" in t or "/" in t or ":" in t[1:3]]


def test_operacion_interna_rechazada_sin_permiso() -> None:
    fila = medir.correr_caso(
        "pandas_c",
        "csv",
        1,
        "_dormir:0.1",
        1,
        ruta=FALSA,
        entorno={**os.environ, medir.VARIABLE_PRUEBAS: "0"},
    )
    assert fila["completo"] is False
    assert fila["motivo"].startswith("error")


def test_error_del_hijo_se_registra() -> None:
    fila = medir.correr_caso("pandas_c", "csv", 1, "filas", 1, ruta=Path("no_existe.csv"))
    assert fila["completo"] is False
    assert fila["motivo"].startswith("error")
    # El mensaje del error trae la ruta del archivo; en el resultado solo queda el tipo.
    assert "no_existe" not in fila["motivo"]
    assert fila["motivo"] == "error: FileNotFoundError"

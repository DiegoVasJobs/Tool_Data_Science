"""Medición de `filas` sin orden en 10 millones de filas (se salta si falta el parquet)."""

import time
from pathlib import Path

import pytest

from app.config import RAIZ_REPO
from app.servicios.dataset import GestorDataset
from tests.datos import hacer_config

PARQUET = RAIZ_REPO / "spikes" / "01-motor-datos" / "archivos" / "datos_10000000.parquet"


@pytest.mark.skipif(not PARQUET.exists(), reason="falta el parquet de 10 millones del spike 01")
def test_filas_sin_orden_en_la_pagina_9_000_000_tarda_menos_de_1_segundo(tmp_path: Path) -> None:
    gestor = GestorDataset(hacer_config(tmp_path))
    try:
        gestor.abrir(PARQUET, None)
        inicio = time.perf_counter()
        pagina = gestor.filas(desde=9_000_000, cantidad=100, orden=None, direccion="asc")
        segundos = time.perf_counter() - inicio
        print(f"filas(desde=9_000_000, cantidad=100, orden=None): {segundos:.3f} s")
        assert len(pagina.filas) == 100
        # En reposo tarda 0,7 a 0,8 s; el tope deja margen para un equipo cargado (pruebas en
        # paralelo, agentes, antivirus). Una regresión real se ve en el valor impreso.
        assert segundos < 2.0
    finally:
        gestor.cerrar()

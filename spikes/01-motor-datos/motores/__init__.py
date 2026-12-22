"""Variantes de motor de datos del spike 01, todas con la misma interfaz.

`MOTORES` se arma bajo demanda (`from motores import MOTORES`). Así, `medir.py` puede importar
un solo motor en cada subproceso sin cargar las librerías de los otros cinco, lo que alteraría
la memoria medida.
"""

import importlib
from types import ModuleType
from typing import Any

NOMBRES = (
    "pandas_c",
    "pandas_arrow",
    "polars_lazy",
    "polars_memoria",
    "duckdb_archivo",
    "duckdb_tabla",
)


def __getattr__(nombre: str) -> Any:
    if nombre == "MOTORES":
        motores: dict[str, ModuleType] = {
            n: importlib.import_module(f"motores.{n}") for n in NOMBRES
        }
        return motores
    raise AttributeError(nombre)

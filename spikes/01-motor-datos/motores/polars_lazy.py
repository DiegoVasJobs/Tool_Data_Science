"""Polars perezoso: escanea el archivo y cada operación hace `collect` (motor streaming)."""

from pathlib import Path

import polars as pl

from motores import comun
from motores.polars_memoria import (  # noqa: F401
    TIPOS,
    agrupar,
    filas,
    leer_excel,
    muestra,
    pagina,
    perfil,
)

NOMBRE = "polars_lazy"


def abrir(ruta: Path) -> pl.LazyFrame:
    formato = comun.formato(ruta)
    if formato == "csv":
        return pl.scan_csv(ruta, schema_overrides=TIPOS)
    if formato == "parquet":
        return pl.scan_parquet(ruta)
    return leer_excel(ruta).lazy()

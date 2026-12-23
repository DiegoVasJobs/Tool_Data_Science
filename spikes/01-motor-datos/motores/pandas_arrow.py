"""pandas con lectores y tipos de pyarrow, y calamine para Excel."""

from pathlib import Path

import pandas as pd
import pyarrow as pa

from motores import comun
from motores.pandas_c import agrupar, filas, muestra, pagina, perfil  # noqa: F401

NOMBRE = "pandas_arrow"

_TIPOS = {
    "id": pd.ArrowDtype(pa.int64()),
    "monto": pd.ArrowDtype(pa.float64()),
    "categoria": pd.ArrowDtype(pa.string()),
    "texto": pd.ArrowDtype(pa.string()),
    "fecha": pd.ArrowDtype(pa.date32()),
    "activo": pd.ArrowDtype(pa.bool_()),
}


def abrir(ruta: Path) -> pd.DataFrame:
    formato = comun.formato(ruta)
    if formato == "csv":
        df = pd.read_csv(ruta, engine="pyarrow", dtype_backend="pyarrow")
    elif formato == "parquet":
        df = pd.read_parquet(ruta, dtype_backend="pyarrow")
    else:
        df = pd.read_excel(ruta, engine="calamine")
        df["activo"] = df["activo"].astype("boolean")
        df["fecha"] = df["fecha"].astype("datetime64[s]")
    return df.astype(_TIPOS)

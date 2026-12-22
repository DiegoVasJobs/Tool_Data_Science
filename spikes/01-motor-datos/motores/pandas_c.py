"""pandas con el lector C de CSV y openpyxl para Excel (referencia de la comparación)."""

from pathlib import Path
from typing import Any

import pandas as pd

from motores import comun
from motores.comun import Perfil, PerfilColumna

NOMBRE = "pandas_c"


def _canonizar(df: pd.DataFrame) -> pd.DataFrame:
    """Lleva cualquier lectura a los tipos canónicos (numpy / nullable de pandas)."""
    return df.astype(
        {
            "id": "int64",
            "monto": "float64",
            "categoria": "str",
            "texto": "str",
            "fecha": "datetime64[s]",
            "activo": "boolean",
        }
    )


def abrir(ruta: Path) -> pd.DataFrame:
    formato = comun.formato(ruta)
    if formato == "csv":
        df = pd.read_csv(ruta, dtype={"categoria": "str", "texto": "str", "activo": "boolean"})
    elif formato == "parquet":
        df = pd.read_parquet(ruta)
    else:
        df = pd.read_excel(ruta, engine="openpyxl")
    return _canonizar(df)


def filas(datos: pd.DataFrame) -> int:
    return len(datos)


def perfil_serie(nombre: str, s: pd.Series) -> PerfilColumna:
    """Perfil de una columna; sirve para dtypes de numpy y de pyarrow."""
    tipo = comun.ESQUEMA[nombre]
    sin_nulos = s.dropna()
    numerico = tipo in ("entero", "decimal")
    minimo = maximo = None
    if tipo in ("entero", "decimal", "fecha") and len(sin_nulos):
        minimo, maximo = sin_nulos.min(), sin_nulos.max()
    mayor_igual = None
    if nombre in comun.COLUMNAS_HISTOGRAMA:
        # Mismo algoritmo que los otros motores: 30 conteos "valor >= borde", sin ordenar
        # ni copiar la columna (revisión del PR, R-1).
        limites = comun.bordes(
            None if minimo is None else float(minimo), None if maximo is None else float(maximo)
        )[: comun.TRAMOS]
        mayor_igual = [int((sin_nulos >= b).sum()) for b in limites]
    frecuentes = None
    if nombre in comun.COLUMNAS_FRECUENTES:
        cuentas = sin_nulos.value_counts()
        tabla = pd.DataFrame({"v": cuentas.index, "c": cuentas.to_numpy()})
        top = tabla.sort_values(["c", "v"], ascending=[False, True]).head(comun.TOP_FRECUENTES)
        frecuentes = [(v, int(c)) for v, c in zip(top["v"], top["c"], strict=True)]
        if tipo == "booleano":
            frecuentes = [(bool(v), c) for v, c in frecuentes]
    return comun.perfil_columna(
        nombre,
        int(s.isna().sum()),
        int(s.nunique()),
        minimo,
        maximo,
        float(sin_nulos.mean()) if numerico and len(sin_nulos) else None,
        mayor_igual,
        frecuentes,
    )


def perfil(datos: pd.DataFrame) -> Perfil:
    return {
        "filas": len(datos),
        "columnas": {c: perfil_serie(c, datos[c]) for c in comun.ESQUEMA},
    }


def pagina(datos: pd.DataFrame, desde: int, cantidad: int) -> list[dict[str, Any]]:
    orden = datos.sort_values(["monto", "id"], ascending=[False, True], na_position="last")
    corte = orden.iloc[desde : desde + cantidad]
    objetos = corte.astype(object).where(corte.notna(), None)
    return [
        {k: comun.normalizar(v) for k, v in fila.items()} for fila in objetos.to_dict("records")
    ]


def agrupar(datos: pd.DataFrame) -> dict[str | None, float]:
    sumas = datos.groupby("categoria", dropna=False)["monto"].sum()
    return {
        None if pd.isna(clave) else str(clave): float(valor)
        for clave, valor in zip(sumas.index, sumas.to_numpy(), strict=True)
    }


def muestra(datos: pd.DataFrame, n: int, semilla: int) -> int:
    return len(datos.sample(n=min(n, len(datos)), random_state=semilla))

"""Definiciones compartidas por los 6 motores: tipos, esquema canónico y normalización."""

import datetime
from pathlib import Path
from typing import Any, TypedDict

import numpy as np

TOLERANCIA = 1e-9
TRAMOS = 30
TOP_FRECUENTES = 10
PAGINA_ORDEN = "monto descendente (nulos al final), desempate por id ascendente"

# Esquema canónico: nombre de columna -> tipo del perfil.
ESQUEMA: dict[str, str] = {
    "id": "entero",
    "monto": "decimal",
    "categoria": "texto",
    "texto": "texto",
    "fecha": "fecha",
    "activo": "booleano",
}
COLUMNAS_HISTOGRAMA = ("id", "monto")
COLUMNAS_FRECUENTES = ("categoria", "texto", "activo")

RAIZ = Path(__file__).resolve().parent.parent
TEMP_DUCKDB = RAIZ / "archivos" / "tmp_duckdb"


class PerfilColumna(TypedDict):
    tipo: str
    nulos: int
    unicos: int
    min: float | str | None
    max: float | str | None
    media: float | None
    histograma: dict[str, list[Any]] | None
    frecuentes: list[list[Any]] | None


class Perfil(TypedDict):
    filas: int
    columnas: dict[str, PerfilColumna]


def formato(ruta: Path) -> str:
    """Devuelve 'csv', 'parquet' o 'xlsx' según la extensión."""
    extension = ruta.suffix.lower().lstrip(".")
    if extension not in ("csv", "parquet", "xlsx"):
        raise ValueError(f"Formato no soportado: {ruta.suffix}")
    return extension


def bordes(minimo: float | None, maximo: float | None) -> list[float]:
    """31 bordes de igual ancho, con la misma regla que numpy.histogram."""
    if minimo is None or maximo is None:
        minimo, maximo = 0.0, 1.0
    if minimo == maximo:
        minimo, maximo = minimo - 0.5, maximo + 0.5
    return [float(b) for b in np.linspace(minimo, maximo, TRAMOS + 1)]


def conteos_desde_cumulativos(mayor_igual: list[int]) -> list[int]:
    """Convierte 'cuántos valores >= borde i' (30 bordes, sin el último) en conteos por tramo.

    Los tramos son [b_i, b_i+1) y el último incluye el máximo, igual que numpy.histogram.
    """
    return [mayor_igual[i] - mayor_igual[i + 1] for i in range(TRAMOS - 1)] + [mayor_igual[-1]]


def fecha_texto(valor: Any) -> str:
    return str(valor.isoformat())[:10]


def normalizar(valor: Any) -> Any:
    """Convierte un valor a tipos de Python: fecha como 'YYYY-MM-DD', nulos como None."""
    if valor is None:
        return None
    if isinstance(valor, datetime.date):  # incluye datetime y Timestamp
        return fecha_texto(valor)
    if isinstance(valor, float) and valor != valor:
        return None
    if isinstance(valor, np.generic):
        return normalizar(valor.item())
    return valor


def perfil_columna(
    nombre: str,
    nulos: int,
    unicos: int,
    minimo: Any,
    maximo: Any,
    media: float | None,
    mayor_igual: list[int] | None,
    frecuentes: list[tuple[Any, int]] | None,
) -> PerfilColumna:
    """Arma el perfil de una columna con los valores calculados por el motor."""
    tipo = ESQUEMA[nombre]
    if tipo == "fecha":
        minimo = None if minimo is None else fecha_texto(minimo)
        maximo = None if maximo is None else fecha_texto(maximo)
    elif tipo in ("entero", "decimal"):
        minimo = None if minimo is None else float(minimo)
        maximo = None if maximo is None else float(maximo)
    else:
        minimo = maximo = None
    histograma: dict[str, list[Any]] | None = None
    if nombre in COLUMNAS_HISTOGRAMA:
        assert mayor_igual is not None
        histograma = {
            "bordes": bordes(minimo, maximo),
            "conteos": conteos_desde_cumulativos(mayor_igual),
        }
    return {
        "tipo": tipo,
        "nulos": int(nulos),
        "unicos": int(unicos),
        "min": minimo,
        "max": maximo,
        "media": None if media is None else float(media),
        "histograma": histograma,
        "frecuentes": None
        if frecuentes is None
        else [[normalizar(v), int(c)] for v, c in frecuentes],
    }

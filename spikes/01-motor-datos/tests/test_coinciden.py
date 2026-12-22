"""Las 6 variantes de motor, en los 3 formatos, deben dar los mismos resultados."""

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import generar
from motores import MOTORES, comun, pandas_c

FILAS = 1000
FORMATOS = ["csv", "parquet", "xlsx"]


@pytest.fixture(scope="module")
def rutas(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    carpeta = tmp_path_factory.mktemp("datos")
    generar.escribir(FILAS, FORMATOS, carpeta)
    return {f: carpeta / f"datos_{FILAS}.{f}" for f in FORMATOS}


@pytest.fixture(scope="module")
def referencia(rutas: dict[str, Path]) -> dict[str, Any]:
    datos = pandas_c.abrir(rutas["parquet"])
    return {
        "perfil": pandas_c.perfil(datos),
        "pagina0": pandas_c.pagina(datos, 0, 100),
        "pagina950": pandas_c.pagina(datos, 950, 100),
        "agrupar": pandas_c.agrupar(datos),
    }


def iguales(a: Any, b: Any, ruta: str = "") -> None:
    """Compara estructuras: decimales con TOLERANCIA, el resto exacto."""
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None:
        assert a is b or (a == b and type(a) is type(b)), f"{ruta}: {a!r} != {b!r}"
    elif isinstance(a, float) or isinstance(b, float):
        assert isinstance(a, float) and isinstance(b, float), f"{ruta}: {a!r} != {b!r}"
        assert math.isclose(a, b, rel_tol=comun.TOLERANCIA, abs_tol=comun.TOLERANCIA), (
            f"{ruta}: {a!r} != {b!r}"
        )
    elif isinstance(a, dict) and isinstance(b, dict):
        assert set(a) == set(b), f"{ruta}: claves {set(a)} != {set(b)}"
        for k in a:
            iguales(a[k], b[k], f"{ruta}.{k}")
    elif isinstance(a, list | tuple) and isinstance(b, list | tuple):
        assert len(a) == len(b), f"{ruta}: largo {len(a)} != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b, strict=True)):
            iguales(x, y, f"{ruta}[{i}]")
    else:
        assert a == b and type(a) is type(b), f"{ruta}: {a!r} != {b!r}"


@pytest.mark.parametrize("formato", FORMATOS)
@pytest.mark.parametrize("motor", list(MOTORES))
def test_coincide_con_la_referencia(
    motor: str, formato: str, rutas: dict[str, Path], referencia: dict[str, Any]
) -> None:
    m = MOTORES[motor]
    datos = m.abrir(rutas[formato])
    iguales(m.perfil(datos), referencia["perfil"], "perfil")
    iguales(m.pagina(datos, 0, 100), referencia["pagina0"], "pagina0")
    iguales(m.pagina(datos, 950, 100), referencia["pagina950"], "pagina950")
    iguales(m.agrupar(datos), referencia["agrupar"], "agrupar")


@pytest.mark.parametrize("formato", FORMATOS)
@pytest.mark.parametrize("motor", list(MOTORES))
def test_filas_y_muestra(motor: str, formato: str, rutas: dict[str, Path]) -> None:
    m = MOTORES[motor]
    datos = m.abrir(rutas[formato])
    assert m.filas(datos) == FILAS
    assert m.muestra(datos, 100, 42) == 100


def test_la_referencia_es_correcta_por_su_cuenta(referencia: dict[str, Any]) -> None:
    perfil = referencia["perfil"]
    assert perfil["filas"] == FILAS
    for nombre, columna in perfil["columnas"].items():
        assert columna["nulos"] == (0 if nombre == "id" else 50), nombre
    histograma = perfil["columnas"]["monto"]["histograma"]
    assert sum(histograma["conteos"]) == FILAS - 50
    assert len(histograma["bordes"]) == 31
    assert len(histograma["conteos"]) == 30
    # Cálculo independiente con numpy sobre los datos generados (no pasa por ningún motor):
    # detecta un error que fuera común a los 6 motores, como una regla de histograma equivocada.
    monto = generar.generar_tabla(FILAS)["monto"].dropna().to_numpy(dtype="float64")
    columna = perfil["columnas"]["monto"]
    assert math.isclose(columna["min"], float(monto.min()), abs_tol=comun.TOLERANCIA)
    assert math.isclose(columna["max"], float(monto.max()), abs_tol=comun.TOLERANCIA)
    assert math.isclose(columna["media"], float(monto.mean()), abs_tol=comun.TOLERANCIA)
    conteos_numpy, bordes_numpy = np.histogram(monto, bins=comun.TRAMOS)
    assert histograma["conteos"] == [int(c) for c in conteos_numpy]
    assert all(
        math.isclose(a, float(b), abs_tol=comun.TOLERANCIA)
        for a, b in zip(histograma["bordes"], bordes_numpy, strict=True)
    )
    # Los 50 nulos de monto quedan al final de la página 950..1049 (solo hay 1000 filas).
    ultimas = referencia["pagina950"]
    assert len(ultimas) == 50
    assert all(fila["monto"] is None for fila in ultimas)
    assert [f["id"] for f in ultimas] == sorted(f["id"] for f in ultimas)

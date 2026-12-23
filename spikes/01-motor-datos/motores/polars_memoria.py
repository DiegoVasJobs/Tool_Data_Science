"""Polars en memoria: lee todo a un DataFrame y opera con expresiones."""

from pathlib import Path
from typing import Any

import polars as pl
from python_calamine import CalamineWorkbook

from motores import comun
from motores.comun import Perfil, PerfilColumna

NOMBRE = "polars_memoria"

TIPOS: dict[str, Any] = {
    "id": pl.Int64,
    "monto": pl.Float64,
    "categoria": pl.String,
    "texto": pl.String,
    "fecha": pl.Date,
    "activo": pl.Boolean,
}


def leer_excel(ruta: Path) -> pl.DataFrame:
    """Lee la primera hoja con calamine. Las celdas vacías llegan como '' y pasan a nulo."""
    hoja = CalamineWorkbook.from_path(str(ruta)).get_sheet_by_index(0)
    filas_hoja = hoja.to_python(skip_empty_area=False)
    columnas = zip(*filas_hoja[1:], strict=True)
    datos = {
        nombre: [None if v == "" else v for v in valores]
        for nombre, valores in zip(filas_hoja[0], columnas, strict=True)
    }
    return pl.DataFrame(datos, schema_overrides=TIPOS, strict=False)


def abrir(ruta: Path) -> pl.DataFrame:
    formato = comun.formato(ruta)
    if formato == "csv":
        return pl.read_csv(ruta, schema_overrides=TIPOS)
    if formato == "parquet":
        return pl.read_parquet(ruta)
    return leer_excel(ruta)


def ejecutar(datos: pl.DataFrame | pl.LazyFrame) -> pl.DataFrame:
    """Devuelve un DataFrame; si es perezoso, lo calcula con el motor streaming."""
    if isinstance(datos, pl.LazyFrame):
        return datos.collect(engine="streaming")
    return datos


def filas(datos: pl.DataFrame | pl.LazyFrame) -> int:
    return int(ejecutar(datos.select(pl.len()))["len"][0])


def perfil(datos: pl.DataFrame | pl.LazyFrame) -> Perfil:
    expresiones: list[pl.Expr] = [pl.len().alias("__filas")]
    for nombre, tipo in comun.ESQUEMA.items():
        col = pl.col(nombre)
        expresiones += [
            col.null_count().alias(f"{nombre}|nulos"),
            col.drop_nulls().n_unique().alias(f"{nombre}|unicos"),
        ]
        if tipo in ("entero", "decimal", "fecha"):
            expresiones += [col.min().alias(f"{nombre}|min"), col.max().alias(f"{nombre}|max")]
        if tipo in ("entero", "decimal"):
            expresiones.append(col.mean().alias(f"{nombre}|media"))
    base = ejecutar(datos.select(expresiones)).row(0, named=True)
    columnas: dict[str, PerfilColumna] = {}
    for nombre in comun.ESQUEMA:
        minimo, maximo = base.get(f"{nombre}|min"), base.get(f"{nombre}|max")
        mayor_igual = None
        if nombre in comun.COLUMNAS_HISTOGRAMA:
            limites = comun.bordes(minimo, maximo)[: comun.TRAMOS]
            fila = ejecutar(
                datos.select(
                    [(pl.col(nombre) >= b).sum().alias(str(i)) for i, b in enumerate(limites)]
                )
            ).row(0)
            mayor_igual = [int(v) for v in fila]
        frecuentes = None
        if nombre in comun.COLUMNAS_FRECUENTES:
            tabla = ejecutar(
                datos.select(pl.col(nombre))
                .drop_nulls()
                .group_by(nombre)
                .agg(pl.len().alias("c"))
                .sort(["c", nombre], descending=[True, False])
                .head(comun.TOP_FRECUENTES)
            )
            frecuentes = list(zip(tabla[nombre], tabla["c"], strict=True))
        columnas[nombre] = comun.perfil_columna(
            nombre,
            base[f"{nombre}|nulos"],
            base[f"{nombre}|unicos"],
            minimo,
            maximo,
            base.get(f"{nombre}|media"),
            mayor_igual,
            frecuentes,
        )
    return {"filas": int(base["__filas"]), "columnas": columnas}


def pagina(datos: pl.DataFrame | pl.LazyFrame, desde: int, cantidad: int) -> list[dict[str, Any]]:
    corte = ejecutar(
        datos.sort(["monto", "id"], descending=[True, False], nulls_last=True).slice(
            desde, cantidad
        )
    )
    return [
        {k: comun.normalizar(v) for k, v in fila.items()} for fila in corte.iter_rows(named=True)
    ]


def agrupar(datos: pl.DataFrame | pl.LazyFrame) -> dict[str | None, float]:
    tabla = ejecutar(datos.group_by("categoria").agg(pl.col("monto").sum().alias("suma")))
    return {k: float(v) for k, v in zip(tabla["categoria"], tabla["suma"], strict=True)}


def muestra(datos: pl.DataFrame | pl.LazyFrame, n: int, semilla: int) -> int:
    completo = ejecutar(datos)
    return completo.sample(n=min(n, completo.height), seed=semilla).height

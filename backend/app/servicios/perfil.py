"""Perfil de columnas del archivo abierto: conteos, extremos, histograma y valores frecuentes."""

# ruff: noqa: S608
# Justificación: el SQL solo incluye nombres de columna de la tabla, citados con ident(), y
# constantes de este módulo. Los valores (bordes, límites) van como parámetros.

import duckdb

from app.esquemas import Frecuente, Histograma, InfoDataset, Perfil, PerfilColumna
from app.motor.conexion import ident, normalizar

TRAMOS = 30
TOP_FRECUENTES = 10
# Con más filas que esto, los valores únicos y los más frecuentes de texto se calculan con
# métodos aproximados: el conteo exacto de columnas con millones de valores distintos llena la
# memoria de DuckDB.
UMBRAL_APROXIMADO = 1_000_000


def numerico(columna: str) -> str:
    """Expresión SQL de una columna numérica como DOUBLE; infinitos y NaN pasan a nulo."""
    valor = f"CAST({ident(columna)} AS DOUBLE)"
    return f"CASE WHEN isfinite({valor}) THEN {valor} END"


def bordes(minimo: float | None, maximo: float | None) -> list[float]:
    """31 bordes de igual ancho, con la regla de numpy.histogram (sin datos: de 0 a 1).

    Si todos los valores son iguales, el rango se abre en medio punto hacia cada lado.
    """
    if minimo is None or maximo is None:
        minimo, maximo = 0.0, 1.0
    if minimo == maximo:
        minimo, maximo = minimo - 0.5, maximo + 0.5
    paso = (maximo - minimo) / TRAMOS
    lista = [minimo + i * paso for i in range(TRAMOS)]
    return [*lista, maximo]


def histograma(
    con: duckdb.DuckDBPyConnection, expresion: str, minimo: float | None, maximo: float | None
) -> Histograma:
    """Conteos por tramo con una sola consulta (GROUP BY del índice del tramo).

    Los tramos son [borde i, borde i+1) y el último incluye el máximo, como numpy.histogram.
    El índice se estima con aritmética y se corrige contra los bordes, para que un valor justo
    en un borde caiga en el mismo tramo que en numpy.
    """
    lista = bordes(minimo, maximo)
    inferior, ancho = lista[0], lista[-1] - lista[0]
    sql = f"""
        SELECT i, count(*) FROM (
            SELECT CASE
                WHEN i0 > 0 AND v < CAST($1 AS DOUBLE[])[i0 + 1] THEN i0 - 1
                WHEN i0 < {TRAMOS - 1} AND v >= CAST($1 AS DOUBLE[])[i0 + 2] THEN i0 + 1
                ELSE i0 END AS i
            FROM (
                SELECT v, least({TRAMOS - 1},
                    greatest(0, CAST(floor((v - $2) / $3 * {TRAMOS}) AS BIGINT))) AS i0
                FROM (SELECT {expresion} AS v FROM datos) WHERE v IS NOT NULL
            )
        ) GROUP BY i"""
    conteos = [0] * TRAMOS
    for indice, cantidad in con.execute(sql, [lista, inferior, ancho]).fetchall():
        conteos[int(indice)] = int(cantidad)
    return Histograma(bordes=lista, conteos=conteos)


def perfilar(con: duckdb.DuckDBPyConnection, info: InfoDataset) -> Perfil:
    """Perfil de todas las columnas con una consulta de conteos y una por histograma o lista."""
    aproximado = info.filas > UMBRAL_APROXIMADO
    partes = ["count(*)"]
    for c in info.columnas:
        col = ident(c.nombre)
        unicos_sql = f"approx_count_distinct({col})" if aproximado else f"count(DISTINCT {col})"
        partes += [f"count(*) - count({col})", unicos_sql]
        if c.tipo == "entero":
            partes += [f"min({col})", f"max({col})", f"avg({col})"]
        elif c.tipo == "decimal":
            valor = numerico(c.nombre)
            partes += [f"min({valor})", f"max({valor})", f"avg({valor})"]
        elif c.tipo == "fecha":
            partes += [f"min({col})", f"max({col})"]
    base = iter(con.execute(f"SELECT {', '.join(partes)} FROM datos").fetchall()[0])
    total = int(next(base))
    columnas: list[PerfilColumna] = []
    for c in info.columnas:
        nulos, unicos = int(next(base)), int(next(base))
        minimo = maximo = media = None
        if c.tipo in ("entero", "decimal", "fecha"):
            minimo, maximo = next(base), next(base)
        if c.tipo in ("entero", "decimal"):
            media = next(base)
        hist = frecuentes = None
        frecuentes_aprox = False
        if c.tipo in ("entero", "decimal"):
            hist = histograma(
                con,
                numerico(c.nombre),
                None if minimo is None else float(minimo),
                None if maximo is None else float(maximo),
            )
        elif c.tipo in ("texto", "booleano"):
            col = ident(c.nombre)
            frecuentes_aprox = aproximado and c.tipo == "texto"
            # Aproximado: los 10 candidatos salen de approx_top_k (ignora nulos) y sus conteos
            # se calculan exactos en una segunda pasada. Se ordena igual que el método exacto.
            candidatos = (
                f"AND {col} IN (SELECT unnest(approx_top_k({col}, {TOP_FRECUENTES})) FROM datos) "
                if frecuentes_aprox
                else ""
            )
            filas = con.execute(
                f"SELECT {col}, count(*) AS n FROM datos WHERE {col} IS NOT NULL {candidatos}"
                f"GROUP BY {col} ORDER BY n DESC, {col} ASC LIMIT {TOP_FRECUENTES}"
            ).fetchall()
            frecuentes = [Frecuente(valor=normalizar(v), conteo=int(n)) for v, n in filas]
        columnas.append(
            PerfilColumna(
                nombre=c.nombre,
                tipo=c.tipo,
                nulos=nulos,
                unicos=unicos,
                unicos_aproximado=aproximado,
                min=normalizar(minimo),
                max=normalizar(maximo),
                media=None if media is None else float(media),
                histograma=hist,
                frecuentes=frecuentes,
                frecuentes_aproximado=frecuentes_aprox,
            )
        )
    return Perfil(filas=total, columnas=columnas)

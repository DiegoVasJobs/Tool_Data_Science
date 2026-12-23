"""Perfil de columnas del archivo abierto: conteos, extremos, histograma y valores frecuentes."""

# ruff: noqa: S608
# Justificación: el SQL solo incluye nombres de columna de la tabla, citados con ident(), y
# constantes de este módulo. Los valores (bordes, límites) van como parámetros.

from collections.abc import Iterable
from typing import Any, TypeVar

import duckdb

from app.dominio.sql import ident
from app.esquemas import (
    Columna,
    Frecuente,
    Histograma,
    InfoDataset,
    Perfil,
    PerfilColumna,
)
from app.motor.conexion import normalizar, para_mostrar

TRAMOS = 30
TOP_FRECUENTES = 10
_T = TypeVar("_T")
# Con más filas que esto, los valores únicos y los más frecuentes de texto se calculan con
# métodos aproximados: el conteo exacto de columnas con millones de valores distintos llena la
# memoria de DuckDB.
UMBRAL_APROXIMADO = 1_000_000
# Columnas por consulta: una sola consulta con cientos de columnas tarda más en planificarse y
# arma SQL muy grande. Por lotes quedan unas pocas consultas, no una por columna.
LOTE_AGREGADOS = 100
LOTE_DETALLE = 50
# Hasta esta cantidad de celdas (filas x columnas) los únicos y los histogramas se calculan con
# un UNPIVOT en una sola consulta; con más celdas, con una rama de UNION ALL por columna. El
# primero evita el costo fijo de ~2 ms por columna y es unas 5 veces más rápido en tablas
# chicas; el segundo reparte el trabajo entre hilos y es unas 5 veces más rápido en las grandes.
CELDAS_UNPIVOT = 3_000_000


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


def _sql_histograma(expresion: str, p: int = 1, rel: str = '"datos"') -> str:
    """Consulta (i, n) con los conteos por tramo; usa los parámetros $p (bordes), $p+1 y $p+2.

    Los tramos son [borde i, borde i+1) y el último incluye el máximo, como numpy.histogram.
    El índice se estima con aritmética y se corrige contra los bordes, para que un valor justo
    en un borde caiga en el mismo tramo que en numpy.
    """
    return f"""
        SELECT i, count(*) AS n FROM (
            SELECT CASE
                WHEN i0 > 0 AND v < CAST(${p} AS DOUBLE[])[i0 + 1] THEN i0 - 1
                WHEN i0 < {TRAMOS - 1} AND v >= CAST(${p} AS DOUBLE[])[i0 + 2] THEN i0 + 1
                ELSE i0 END AS i
            FROM (
                SELECT v, least({TRAMOS - 1},
                    greatest(0, CAST(floor((v - ${p + 1}) / ${p + 2} * {TRAMOS}) AS BIGINT))) AS i0
                FROM (SELECT {expresion} AS v FROM {rel}) WHERE v IS NOT NULL
            )
        ) GROUP BY i"""


def _parametros_histograma(minimo: float | None, maximo: float | None) -> list[Any]:
    lista = bordes(minimo, maximo)
    return [lista, lista[0], lista[-1] - lista[0]]


def _armar_histograma(
    minimo: float | None, maximo: float | None, conteos_por_tramo: Iterable[tuple[Any, Any]]
) -> Histograma:
    conteos = [0] * TRAMOS
    for indice, cantidad in conteos_por_tramo:
        conteos[int(indice)] = int(cantidad)
    return Histograma(bordes=bordes(minimo, maximo), conteos=conteos)


def histograma(
    con: duckdb.DuckDBPyConnection,
    expresion: str,
    minimo: float | None,
    maximo: float | None,
    relacion: str = "datos",
) -> Histograma:
    """Conteos por tramo de una columna con una sola consulta (GROUP BY del índice del tramo)."""
    filas = con.execute(
        _sql_histograma(expresion, 1, ident(relacion)), _parametros_histograma(minimo, maximo)
    )
    return _armar_histograma(minimo, maximo, filas.fetchall())


def _lotes(lista: list[_T], tamano: int) -> list[list[_T]]:
    return [lista[i : i + tamano] for i in range(0, len(lista), tamano)]


Agregados = tuple[int, int, Any, Any, Any]  # nulos, únicos, mínimo, máximo, media


def _agregados(
    con: duckdb.DuckDBPyConnection,
    columnas: list[Columna],
    tipos: dict[str, str],
    aproximado: bool,
    pequena: bool,
    rel: str,
) -> tuple[int, dict[str, Agregados]]:
    """Total de filas y, por columna, nulos, únicos, mínimo, máximo y media.

    Los nulos, extremos y medias van en una consulta por lote de columnas. Los únicos van aparte,
    una rama de UNION ALL por columna: un count(DISTINCT) por columna dentro de una sola fila de
    agregados es mucho más lento y llega a agotar la memoria con cientos de columnas.
    """
    resultado: dict[str, Agregados] = {}
    total = 0
    for numero, lote in enumerate(_lotes(columnas, LOTE_AGREGADOS) or [[]]):
        partes = ["count(*)"]
        for c in lote:
            col = ident(c.nombre)
            partes.append(f"count(*) - count({col})")
            if c.tipo == "entero":
                partes += [f"min({col})", f"max({col})", f"avg({col})"]
            elif c.tipo == "decimal":
                valor = numerico(c.nombre)
                partes += [f"min({valor})", f"max({valor})", f"avg({valor})"]
            elif c.tipo == "fecha":
                partes += [f"min({col})", f"max({col})"]
        fila = iter(con.execute(f"SELECT {', '.join(partes)} FROM {rel}").fetchall()[0])
        if numero == 0:
            total = int(next(fila))
        else:
            next(fila)
        for c in lote:
            nulos = int(next(fila))
            minimo = maximo = media = None
            if c.tipo in ("entero", "decimal", "fecha"):
                minimo, maximo = next(fila), next(fila)
            if c.tipo in ("entero", "decimal"):
                media = next(fila)
            resultado[c.nombre] = (nulos, 0, minimo, maximo, media)
    unicos = _unicos(con, columnas, tipos, aproximado, pequena, rel)
    for nombre, (nulos, _, minimo, maximo, media) in resultado.items():
        resultado[nombre] = (nulos, unicos[nombre], minimo, maximo, media)
    return total, resultado


def _unicos(
    con: duckdb.DuckDBPyConnection,
    columnas: list[Columna],
    tipos: dict[str, str],
    aproximado: bool,
    pequena: bool,
    rel: str,
) -> dict[str, int]:
    """Valores distintos por columna (aproximados si `aproximado`)."""
    resultado: dict[str, int] = {}
    if pequena and not aproximado:
        # UNPIVOT por tipo de DuckDB (los valores de un grupo deben tener el mismo tipo; sin
        # convertirlos, dos valores son distintos igual que en count(DISTINCT)). No cuenta nulos.
        grupos: dict[str, list[Columna]] = {}
        for c in columnas:
            grupos.setdefault(tipos.get(c.nombre, ""), []).append(c)
        for grupo in grupos.values():
            for lote in _lotes(grupo, LOTE_AGREGADOS):
                proyeccion = ", ".join(f"{ident(c.nombre)} AS c{k}" for k, c in enumerate(lote))
                for k, n in con.execute(
                    f"SELECT CAST(substr(n, 2) AS INTEGER), count(DISTINCT v) FROM "
                    f"(UNPIVOT (SELECT {proyeccion} FROM {rel}) ON COLUMNS(*) "
                    "INTO NAME n VALUE v) GROUP BY n"
                ).fetchall():
                    resultado[lote[k].nombre] = int(n)
        # Una columna sin ningún valor no aparece en el UNPIVOT: tiene 0 distintos.
        return {c.nombre: resultado.get(c.nombre, 0) for c in columnas}
    for lote in _lotes(columnas, LOTE_DETALLE):
        ramas = []
        for k, c in enumerate(lote):
            col = ident(c.nombre)
            funcion = f"approx_count_distinct({col})" if aproximado else f"count(DISTINCT {col})"
            ramas.append(f"SELECT {k} AS k, {funcion} AS n FROM {rel}")
        for k, n in con.execute(" UNION ALL ".join(ramas)).fetchall():
            resultado[lote[k].nombre] = int(n)
    return resultado


def _histogramas(
    con: duckdb.DuckDBPyConnection,
    columnas: list[Columna],
    agregados: dict[str, Agregados],
    pequena: bool,
    rel: str,
) -> dict[str, Histograma]:
    """Histograma de las columnas numéricas: un UNPIVOT (tablas chicas) o un UNION ALL por lote."""
    resultado: dict[str, Histograma] = {}
    for lote in _lotes([c for c in columnas if c.tipo in ("entero", "decimal")], LOTE_DETALLE):
        parametros: list[Any] = []
        extremos: list[tuple[float | None, float | None]] = []
        ramas: list[str] = []
        valores: list[str] = []
        for k, c in enumerate(lote):
            _, _, minimo, maximo, _ = agregados[c.nombre]
            minimo = None if minimo is None else float(minimo)
            maximo = None if maximo is None else float(maximo)
            extremos.append((minimo, maximo))
            p = 3 * k + 1
            parametros += _parametros_histograma(minimo, maximo)
            if not pequena:  # las ramas solo las usa el UNION ALL de las tablas grandes
                ramas.append(
                    f"SELECT {k} AS k, i, n FROM ({_sql_histograma(numerico(c.nombre), p, rel)})"
                )
            valores.append(f"({k}, ${p}::DOUBLE[], ${p + 1}::DOUBLE, ${p + 2}::DOUBLE)")
        if pequena:
            proyeccion = ", ".join(f"{numerico(c.nombre)} AS c{k}" for k, c in enumerate(lote))
            sql = f"""
                WITH b(k, l, inferior, ancho) AS (VALUES {", ".join(valores)}),
                u AS (
                    SELECT CAST(substr(n, 2) AS INTEGER) AS k, v FROM
                    (UNPIVOT (SELECT {proyeccion} FROM {rel}) ON COLUMNS(*) INTO NAME n VALUE v)
                ),
                j AS (
                    SELECT u.k, v, l, least({TRAMOS - 1}, greatest(0,
                        CAST(floor((v - inferior) / ancho * {TRAMOS}) AS BIGINT))) AS i0
                    FROM u JOIN b ON u.k = b.k
                )
                SELECT k, CASE
                    WHEN i0 > 0 AND v < l[i0 + 1] THEN i0 - 1
                    WHEN i0 < {TRAMOS - 1} AND v >= l[i0 + 2] THEN i0 + 1
                    ELSE i0 END AS i, count(*) FROM j GROUP BY ALL"""
        else:
            sql = " UNION ALL ".join(ramas)
        filas = con.execute(sql, parametros).fetchall()
        por_columna: dict[int, list[tuple[Any, Any]]] = {}
        for k, i, n in filas:
            por_columna.setdefault(int(k), []).append((i, n))
        for k, c in enumerate(lote):
            minimo, maximo = extremos[k]
            resultado[c.nombre] = _armar_histograma(minimo, maximo, por_columna.get(k, []))
    return resultado


def _frecuentes(
    con: duckdb.DuckDBPyConnection,
    columnas: list[Columna],
    tipos: dict[str, str],
    aproximado: bool,
    rel: str,
) -> dict[str, list[Frecuente]]:
    """Los 10 valores más frecuentes de las columnas de texto y booleanas, por lotes.

    Las ramas de un UNION ALL deben tener el mismo tipo, así que las columnas se agrupan por su
    tipo de DuckDB: el valor sale sin convertir y se ordena igual que con una consulta por columna.
    Aproximado: los 10 candidatos salen de approx_top_k (ignora nulos) y sus conteos se calculan
    exactos en una segunda pasada. Se ordena igual que el método exacto.
    """
    grupos: dict[str, list[Columna]] = {}
    for c in columnas:
        if c.tipo in ("texto", "booleano"):
            grupos.setdefault(tipos.get(c.nombre, ""), []).append(c)
    resultado: dict[str, list[Frecuente]] = {}
    for grupo in grupos.values():
        for lote in _lotes(grupo, LOTE_DETALLE):
            ramas = []
            for k, c in enumerate(lote):
                col = ident(c.nombre)
                candidatos = (
                    f"AND {col} IN (SELECT unnest(approx_top_k({col}, {TOP_FRECUENTES})) "
                    f"FROM {rel}) "
                    if aproximado and c.tipo == "texto"
                    else ""
                )
                ramas.append(
                    f"SELECT {k} AS k, {col} AS valor, count(*) AS n FROM {rel} "
                    f"WHERE {col} IS NOT NULL {candidatos}GROUP BY {col}"
                )
            filas = con.execute(
                f"""SELECT k, valor, n FROM (
                        SELECT k, valor, n,
                            row_number() OVER (PARTITION BY k ORDER BY n DESC, valor ASC) AS r
                        FROM ({" UNION ALL ".join(ramas)})
                    ) WHERE r <= {TOP_FRECUENTES} ORDER BY k, r"""
            ).fetchall()
            for k, c in enumerate(lote):
                resultado[c.nombre] = [
                    Frecuente(valor=para_mostrar(v), conteo=int(n)) for kk, v, n in filas if kk == k
                ]
    return resultado


def perfilar(con: duckdb.DuckDBPyConnection, info: InfoDataset, relacion: str = "datos") -> Perfil:
    """Perfil de todas las columnas con unas pocas consultas por lotes de columnas (no una por
    columna): agregados, histogramas de las numéricas y valores frecuentes de texto y booleanos.
    `relacion` es la tabla o vista que se perfila (`datos` o `paso_N`); `info` describe
    sus columnas."""
    rel = ident(relacion)
    aproximado = info.filas > UMBRAL_APROXIMADO
    pequena = info.filas * len(info.columnas) <= CELDAS_UNPIVOT
    tipos = {str(n): str(t) for n, t, *_ in con.execute(f"DESCRIBE {rel}").fetchall()}
    total, agregados = _agregados(con, info.columnas, tipos, aproximado, pequena, rel)
    histogramas = _histogramas(con, info.columnas, agregados, pequena, rel)
    frecuentes = _frecuentes(con, info.columnas, tipos, aproximado, rel)
    columnas: list[PerfilColumna] = []
    for c in info.columnas:
        nulos, unicos, minimo, maximo, media = agregados[c.nombre]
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
                histograma=histogramas.get(c.nombre),
                frecuentes=frecuentes.get(c.nombre),
                frecuentes_aproximado=aproximado and c.tipo == "texto",
            )
        )
    return Perfil(filas=total, columnas=columnas)

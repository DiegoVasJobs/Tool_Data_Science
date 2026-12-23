"""Datos ya agregados para los gráficos del archivo abierto, con límites de tamaño."""

# ruff: noqa: S608
# Justificación: el SQL solo incluye nombres de columna validados contra la tabla y citados con
# ident(), y constantes de este módulo. Los valores van como parámetros.

import duckdb

from app.dominio.sql import ident
from app.errores import ParametroInvalido
from app.esquemas import Agregacion, Columna, Grafico, InfoDataset, TipoGrafico, Valor
from app.motor.conexion import normalizar, para_mostrar
from app.servicios.formato import miles
from app.servicios.perfil import TRAMOS, histograma, numerico

MAX_CATEGORIAS = 50
MAX_PUNTOS_LINEA = 2000
MAX_PUNTOS_DISPERSION = 10_000
SEMILLA_MUESTRA = 42
_NUMERICOS = ("entero", "decimal")


def _columna(info: InfoDataset, nombre: str | None, rol: str) -> Columna:
    for c in info.columnas:
        if c.nombre == nombre:
            return c
    raise ParametroInvalido(f"La columna «{nombre}» (eje {rol}) no existe en el archivo abierto.")


def _y_numerica(info: InfoDataset, y: str | None, agregacion: Agregacion) -> Columna:
    if y is None:
        raise ParametroInvalido(
            f"Para {'sumar' if agregacion == 'suma' else 'promediar'} elija también una "
            "columna numérica en el eje y."
        )
    columna = _columna(info, y, "y")
    if columna.tipo not in _NUMERICOS:
        raise ParametroInvalido(
            f"La columna «{y}» no es numérica: elija una columna de números en el eje y."
        )
    return columna


def _valor_agregado(agregacion: Agregacion, y: str | None) -> str:
    """Expresión SQL del valor de cada grupo; `y` es la expresión numérica de la columna y."""
    if agregacion == "conteo" or y is None:
        return "count(*)"
    return f"{'sum' if agregacion == 'suma' else 'avg'}({y})"


def _puntos(filas: list[tuple[object, object]]) -> list[tuple[Valor, Valor]]:
    return [(para_mostrar(a), normalizar(b)) for a, b in filas]


def _barras(
    con: duckdb.DuckDBPyConnection,
    x: Columna,
    y: Columna | None,
    agregacion: Agregacion,
    rel: str,
) -> Grafico:
    columna = ident(x.nombre)
    valor = _valor_agregado(agregacion, None if y is None else numerico(y.nombre))
    filas = con.execute(
        f"SELECT {columna} AS k, {valor} AS v FROM {rel} "
        f"WHERE {columna} IS NOT NULL GROUP BY {columna} "
        f"ORDER BY v DESC NULLS LAST, k ASC LIMIT {MAX_CATEGORIAS + 1}"
    ).fetchall()
    recortado = len(filas) > MAX_CATEGORIAS
    return Grafico(
        tipo="barras",
        x=x.nombre,
        y=None if y is None else y.nombre,
        agregacion=agregacion,
        puntos=_puntos(filas[:MAX_CATEGORIAS]),
        muestreado=recortado,
        nota=f"Se muestran las {MAX_CATEGORIAS} categorías con mayor valor." if recortado else None,
    )


def _lineas(
    con: duckdb.DuckDBPyConnection,
    x: Columna,
    y: Columna | None,
    agregacion: Agregacion,
    rel: str,
) -> Grafico:
    if x.tipo not in (*_NUMERICOS, "fecha"):
        raise ParametroInvalido(
            f"Para un gráfico de líneas, el eje x debe ser una fecha o un número; "
            f"«{x.nombre}» no lo es."
        )
    clave = numerico(x.nombre) if x.tipo in _NUMERICOS else ident(x.nombre)
    y_sql = None if y is None else numerico(y.nombre)
    distintos, minimo, maximo = con.execute(
        f"SELECT count(DISTINCT k), min(k), max(k) FROM (SELECT {clave} AS k FROM {rel})"
    ).fetchall()[0]
    nota = None
    parametros: list[object] = []
    if distintos <= MAX_PUNTOS_LINEA:
        agrupa = "k"
    elif x.tipo == "fecha":
        agrupa = "CAST(date_trunc('month', k) AS DATE)"
        nota = f"Hay más de {miles(MAX_PUNTOS_LINEA)} fechas distintas: se agrupó por mes."
    else:
        # Inicio del tramo: mínimo + índice del tramo * ancho del tramo.
        agrupa = (
            f"$1 + least({MAX_PUNTOS_LINEA - 1}, floor((k - $1) / $2 * {MAX_PUNTOS_LINEA})) "
            f"* $2 / {MAX_PUNTOS_LINEA}"
        )
        parametros = [float(minimo), float(maximo) - float(minimo)]
        nota = (
            f"Hay más de {miles(MAX_PUNTOS_LINEA)} valores distintos en x: "
            f"se agruparon en {miles(MAX_PUNTOS_LINEA)} tramos."
        )
    filas = con.execute(
        f"SELECT {agrupa} AS g, {_valor_agregado(agregacion, 'y' if y_sql else None)} AS v "
        f"FROM (SELECT {clave} AS k, {y_sql or 'NULL'} AS y FROM {rel}) "
        "WHERE k IS NOT NULL GROUP BY g ORDER BY g",
        parametros,
    ).fetchall()
    return Grafico(
        tipo="lineas",
        x=x.nombre,
        y=None if y is None else y.nombre,
        agregacion=agregacion,
        puntos=_puntos(filas),
        muestreado=False,
        nota=nota,
    )


def _dispersion(
    con: duckdb.DuckDBPyConnection, x: Columna, y: Columna, agregacion: Agregacion, rel: str
) -> Grafico:
    base = f"SELECT {numerico(x.nombre)} AS x, {numerico(y.nombre)} AS y FROM {rel}"
    pares = f"SELECT x, y FROM ({base}) WHERE x IS NOT NULL AND y IS NOT NULL"
    total = con.execute(f"SELECT count(*) FROM ({pares})").fetchall()[0][0]
    muestra = total > MAX_PUNTOS_DISPERSION
    # El muestreo va en una consulta externa: así se aplica a los pares ya filtrados.
    sql = f"SELECT x, y FROM ({pares}) "
    if muestra:
        sql += (
            f"USING SAMPLE reservoir({MAX_PUNTOS_DISPERSION} ROWS) REPEATABLE ({SEMILLA_MUESTRA})"
        )
    filas = con.execute(f"SELECT x, y FROM ({sql}) ORDER BY x, y").fetchall()
    return Grafico(
        tipo="dispersion",
        x=x.nombre,
        y=y.nombre,
        agregacion=agregacion,
        puntos=_puntos(filas),
        muestreado=muestra,
        nota=(
            f"Se muestran {miles(MAX_PUNTOS_DISPERSION)} puntos elegidos al azar de {miles(total)}."
            if muestra
            else None
        ),
    )


def _histograma(
    con: duckdb.DuckDBPyConnection, x: Columna, agregacion: Agregacion, relacion: str
) -> Grafico:
    expresion = numerico(x.nombre)
    minimo, maximo = con.execute(
        f"SELECT min(v), max(v) FROM (SELECT {expresion} AS v FROM {ident(relacion)})"
    ).fetchall()[0]
    h = histograma(con, expresion, minimo, maximo, relacion)
    return Grafico(
        tipo="histograma",
        x=x.nombre,
        y=None,
        agregacion=agregacion,
        puntos=[(h.bordes[i], h.conteos[i]) for i in range(TRAMOS)],
        muestreado=False,
        nota=None,
    )


def graficar(
    con: duckdb.DuckDBPyConnection,
    info: InfoDataset,
    tipo: TipoGrafico,
    x: str,
    y: str | None,
    agregacion: Agregacion,
    relacion: str = "datos",
) -> Grafico:
    """Valida columnas y combinaciones y arma los puntos del gráfico pedido.

    `relacion` es la tabla o vista que se grafica (`datos` o `paso_N`); `info` describe
    sus columnas.
    """
    rel = ident(relacion)
    cx = _columna(info, x, "x")
    if tipo == "dispersion":
        if y is None:
            raise ParametroInvalido(
                "El gráfico de dispersión necesita dos columnas numéricas: x e y."
            )
        cy = _columna(info, y, "y")
        if cx.tipo not in _NUMERICOS or cy.tipo not in _NUMERICOS:
            raise ParametroInvalido(
                "El gráfico de dispersión necesita dos columnas numéricas: "
                f"«{x}» y «{y}» deben ser números."
            )
        return _dispersion(con, cx, cy, agregacion, rel)
    if tipo == "histograma":
        if cx.tipo not in _NUMERICOS:
            raise ParametroInvalido(f"El histograma necesita una columna numérica; «{x}» no lo es.")
        return _histograma(con, cx, agregacion, relacion)
    columna_y = None if agregacion == "conteo" else _y_numerica(info, y, agregacion)
    if tipo == "barras":
        return _barras(con, cx, columna_y, agregacion, rel)
    return _lineas(con, cx, columna_y, agregacion, rel)

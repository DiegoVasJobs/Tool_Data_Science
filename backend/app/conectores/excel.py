"""Excel: hojas (python-calamine) y carga con detección de tipos propia sobre DuckDB.

`read_xlsx` infiere los tipos con la primera fila de datos y falla si esa fila tiene celdas
vacías. Por eso la hoja se lee como texto y los tipos se deciden con todos los valores.
Excel guarda fechas y booleanos como números: el texto leído trae '45296' o '1'. Para saber si
una columna numérica es en realidad de fechas o de booleanos se lee, con DuckDB, la primera fila
no vacía de esa columna con su tipo nativo.
"""

# ruff: noqa: S608
# Justificación: el SQL se arma con nombres de columna citados (dominio.sql.ident) que salen
# de la propia tabla, y con constantes de este módulo. Ningún texto de la persona usuaria llega
# sin pasar por un parámetro o por ident().

import contextlib
import datetime
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

import duckdb
from python_calamine import CalamineError, CalamineWorkbook

from app.dominio.sql import ident
from app.errores import ArchivoInvalido
from app.motor.corte import Corte

_ENTERO = r"^[+-]?[0-9]+$"
_DECIMAL = r"^[+-]?([0-9]+[.]?[0-9]*|[.][0-9]+)([eE][+-]?[0-9]+)?$"
_PALABRAS_BOOLEANAS = ("true", "false", "verdadero", "falso", "sí", "si", "no")
_PALABRAS_VERDADERO = ("true", "verdadero", "sí", "si")
_ORIGEN_FECHAS_EXCEL = datetime.date(1899, 12, 30)
_MAX_SONDEOS = 4
# Filas con las que `columnas` decide los tipos sin abrir el archivo (la hoja entera tardaría y
# ocuparía memoria).
FILAS_MUESTRA = 10_000
_MSG_SIN_EXTENSION = (
    "Falta la extensión de Excel de DuckDB. Ejecute una vez `uv run python -m app.preparar`."
)


_BLOQUE = 1024 * 1024


def _demasiado_grande(total: int, max_descomprimido: int) -> ArchivoInvalido:
    return ArchivoInvalido(
        f"El archivo Excel es demasiado grande para abrirlo: ocupa {total // 1024**2} MB "
        f"descomprimido y el máximo es {max_descomprimido // 1024**2} MB."
    )


def _comprobar_tamano(ruta: Path, max_descomprimido: int, corte: Corte | None = None) -> None:
    """Rechaza un .xlsx cuyo contenido descomprimido pasa el tope.

    python-calamine lee el libro completo en memoria; esto se mide antes de abrirlo. Primero
    se suma el tamaño declarado en el zip (rápido) y después se cuentan los bytes descomprimidos,
    por bloques, cortando apenas se pasa del tope. Si el tamaño declarado es falso, `zipfile`
    corta la lectura en ese tamaño y el control de CRC falla, así que el archivo se rechaza como
    inválido; python-calamine también rechaza una entrada más grande que lo declarado.

    Con `corte`, la lectura se detiene (`CorteSolicitado`) entre bloques si se pidió cortar o
    venció el tiempo: es trabajo de Python, que DuckDB no puede interrumpir.
    """
    try:
        with zipfile.ZipFile(ruta) as zip_xlsx:
            entradas = zip_xlsx.infolist()
            declarado = sum(entrada.file_size for entrada in entradas)
            if declarado > max_descomprimido:
                raise _demasiado_grande(declarado, max_descomprimido)
            real = 0
            for entrada in entradas:
                if entrada.is_dir():
                    continue
                with zip_xlsx.open(entrada.filename) as contenido:
                    while bloque := contenido.read(_BLOQUE):
                        if corte is not None:
                            corte.comprobar()
                        real += len(bloque)
                        if real > max_descomprimido:
                            raise _demasiado_grande(real, max_descomprimido)
    except (zipfile.BadZipFile, OSError, zlib.error, EOFError, NotImplementedError) as error:
        raise ArchivoInvalido(
            f"No se pudo leer el archivo «{ruta.name}»: no es un Excel válido."
        ) from error


def hojas(ruta: Path, max_descomprimido: int, corte: Corte | None = None) -> list[str]:
    """Nombres de las hojas, en orden. ArchivoInvalido si no es un Excel o es demasiado grande."""
    _comprobar_tamano(ruta, max_descomprimido, corte)
    try:
        with CalamineWorkbook.from_path(ruta) as libro:
            nombres = list(libro.sheet_names)
    except (CalamineError, OSError, ValueError) as error:
        raise ArchivoInvalido(
            f"No se pudo leer el archivo «{ruta.name}»: no es un Excel válido."
        ) from error
    if not nombres:
        raise ArchivoInvalido(f"No se pudo leer el archivo «{ruta.name}»: no tiene hojas.")
    return nombres


@dataclass
class _Columna:
    """Conteos de una columna leída como texto (las celdas vacías no cuentan)."""

    nombre: str
    n: int
    enteros: int
    decimales: int
    fechas: int
    marcas: int
    booleanos: int
    binarios: int
    primera_fila: int | None


def _estadisticas(con: duckdb.DuckDBPyConnection, nombres: list[str]) -> list[_Columna]:
    partes: list[str] = []
    for nombre in nombres:
        v = f"NULLIF(trim({ident(nombre)}), '')"
        partes += [
            f"count({v})",
            f"count(TRY_CAST({v} AS BIGINT)) FILTER (WHERE regexp_matches({v}, '{_ENTERO}'))",
            f"count(*) FILTER (WHERE regexp_matches({v}, '{_DECIMAL}'))",
            f"count(TRY_CAST({v} AS DATE))",
            f"count(TRY_CAST({v} AS TIMESTAMP))",
            f"count(*) FILTER (WHERE lower({v}) IN {_PALABRAS_BOOLEANAS})",
            f"count(*) FILTER (WHERE {v} IN ('0', '1'))",
            f"min(rowid) FILTER (WHERE {v} IS NOT NULL)",
        ]
    fila = con.execute(f"SELECT {', '.join(partes)} FROM crudo").fetchall()[0]
    return [_Columna(nombre, *fila[i * 8 : (i + 1) * 8]) for i, nombre in enumerate(nombres)]


def _letra(indice: int) -> str:
    """Letra de columna de Excel (0 → A, 26 → AA)."""
    letras = ""
    indice += 1
    while indice:
        indice, resto = divmod(indice - 1, 26)
        letras = chr(65 + resto) + letras
    return letras


def _sondear(
    con: duckdb.DuckDBPyConnection,
    ruta: Path,
    hoja: str,
    nombres: list[str],
    columnas: list[_Columna],
) -> dict[str, str]:
    """Para las columnas numéricas, dice si Excel las guardó como fecha o booleano.

    Lee la primera fila no vacía de cada columna con el tipo nativo de `read_xlsx`. Una lectura
    por cada fila distinta (como máximo `_MAX_SONDEOS`) y se descarta si la celda leída no
    coincide con el texto ya cargado (hoja que no empieza en la columna A, por ejemplo).
    """
    candidatas = [
        (i, c.primera_fila)
        for i, c in enumerate(columnas)
        if c.n and c.decimales == c.n and c.primera_fila is not None
    ]
    por_fila: dict[int, list[int]] = {}
    for i, fila in candidatas:
        por_fila.setdefault(int(fila), []).append(i)
    resultado: dict[str, str] = {}
    for fila, indices in list(por_fila.items())[:_MAX_SONDEOS]:
        fila_hoja = fila + 2  # la fila 1 es el encabezado
        rango = f"A{fila_hoja}:{_letra(len(nombres) - 1)}{fila_hoja}"
        try:
            cursor = con.execute(
                "SELECT * FROM read_xlsx(?, sheet = ?, header = false, range = ?)",
                [str(ruta), hoja, rango],
            )
            tipos = [str(d[1]) for d in cursor.description]
            nativa = cursor.fetchall()[0]
            textos = con.execute(
                f"SELECT {', '.join(ident(nombres[i]) for i in indices)} FROM crudo "
                "WHERE rowid = ?",
                [fila],
            ).fetchall()[0]
        except (duckdb.Error, IndexError):
            continue
        for i, texto in zip(indices, textos, strict=True):
            if i >= len(nativa) or texto is None:
                continue
            valor = nativa[i]
            if tipos[i] == "BOOLEAN" and isinstance(valor, bool) and texto.strip() in ("0", "1"):
                if texto.strip() == str(int(valor)):
                    resultado[nombres[i]] = "booleano"
            elif isinstance(valor, datetime.date):
                dia = valor.date() if isinstance(valor, datetime.datetime) else valor
                serie = (dia - _ORIGEN_FECHAS_EXCEL).days
                if abs(float(texto) - serie) < 1:
                    resultado[nombres[i]] = "fecha"
    return resultado


def _texto(v: str) -> str:
    return f"CASE WHEN trim({v}) = '' THEN NULL ELSE {v} END"


def _expresion(nombre: str, c: _Columna, marca: str | None) -> str:
    """Expresión SQL que convierte la columna de texto a su tipo (entero → decimal → fecha →
    booleano → texto). Una columna toma un tipo solo si todos sus valores no vacíos convierten."""
    col = ident(nombre)
    v = f"NULLIF(trim({col}), '')"
    if c.n == 0:
        return _texto(col)
    if c.decimales == c.n:
        if marca == "booleano" and c.binarios == c.n:
            return f"({v} = '1')"
        if marca == "fecha":
            if c.enteros == c.n:
                return f"(DATE '1899-12-30' + CAST(CAST({v} AS DOUBLE) AS INTEGER))"
            return (
                "(TIMESTAMP '1899-12-30' + "
                f"to_microseconds(CAST(round(CAST({v} AS DOUBLE) * 86400000000) AS BIGINT)))"
            )
        if c.enteros == c.n:
            return f"TRY_CAST({v} AS BIGINT)"
        return f"TRY_CAST({v} AS DOUBLE)"
    if c.marcas == c.n:
        return f"TRY_CAST({v} AS DATE)" if c.fechas == c.n else f"TRY_CAST({v} AS TIMESTAMP)"
    if c.booleanos == c.n:
        return f"(lower({v}) IN {_PALABRAS_VERDADERO})"
    return _texto(col)


def _preparar(
    con: duckdb.DuckDBPyConnection,
    ruta: Path,
    hoja: str | None,
    max_descomprimido: int,
    corte: Corte | None,
) -> str:
    """Comprueba el archivo, elige la hoja y carga la extensión. Devuelve el nombre de la hoja."""
    nombres_hojas = hojas(ruta, max_descomprimido, corte)
    if hoja is None:
        hoja = nombres_hojas[0]
    elif hoja not in nombres_hojas:
        raise ArchivoInvalido(
            f"No se pudo leer el archivo «{ruta.name}»: no tiene la hoja «{hoja}»."
        )
    try:
        con.execute("LOAD excel")
    except duckdb.Error as error:
        raise ArchivoInvalido(_MSG_SIN_EXTENSION) from error
    return hoja


def _hoja_danada(ruta: Path, hoja: str) -> ArchivoInvalido:
    return ArchivoInvalido(
        f"No se pudo leer el archivo «{ruta.name}»: la hoja «{hoja}» está vacía o dañada."
    )


def _expresiones(columnas: list[_Columna], marcas: dict[str, str]) -> str:
    return ", ".join(
        f"{_expresion(c.nombre, c, marcas.get(c.nombre))} AS {ident(c.nombre)}" for c in columnas
    )


def cargar(
    con: duckdb.DuckDBPyConnection,
    ruta: Path,
    hoja: str | None,
    max_descomprimido: int,
    corte: Corte | None = None,
) -> str:
    """Crea la tabla `datos` con la hoja pedida (la primera por defecto) y devuelve su nombre.

    Lanza ArchivoInvalido si el archivo no es un Excel o es demasiado grande, si la hoja no
    existe o si falta la extensión. Una interrupción de DuckDB (`InterruptException`) no se
    traduce: quien interrumpió sabe por qué.
    """
    hoja = _preparar(con, ruta, hoja, max_descomprimido, corte)
    try:
        con.execute(
            "CREATE TEMP TABLE crudo AS SELECT * FROM read_xlsx(?, sheet = ?, header = true, "
            "all_varchar = true, stop_at_empty = false)",
            [str(ruta), hoja],
        )
        nombres = [str(d[0]) for d in con.execute("SELECT * FROM crudo LIMIT 0").description]
        columnas = _estadisticas(con, nombres)
        marcas = _sondear(con, ruta, hoja, nombres, columnas)
        con.execute(f"CREATE TABLE datos AS SELECT {_expresiones(columnas, marcas)} FROM crudo")
    except duckdb.InterruptException:
        raise
    except duckdb.Error as error:
        raise _hoja_danada(ruta, hoja) from error
    finally:
        with contextlib.suppress(duckdb.InterruptException):
            con.execute("DROP TABLE IF EXISTS crudo")
    return hoja


def _marcas_nativas(
    con: duckdb.DuckDBPyConnection, ruta: Path, hoja: str, columnas: list[_Columna]
) -> dict[str, str]:
    """Fechas y booleanos de Excel (guardados como números) por el tipo que DuckDB lee en la
    primera fila de datos. Es barato (solo lee el encabezado y esa fila), pero menos exacto que
    `_sondear`: si la primera celda de una columna está vacía, la columna se informa como número."""
    descripcion = con.execute(
        "DESCRIBE SELECT * FROM read_xlsx(?, sheet = ?, header = true, stop_at_empty = false)",
        [str(ruta), hoja],
    ).fetchall()
    if len(descripcion) != len(columnas):
        return {}
    marcas: dict[str, str] = {}
    for c, fila in zip(columnas, descripcion, strict=True):
        tipo = str(fila[1]).upper()
        if c.n == 0 or c.decimales != c.n:
            continue
        if tipo in ("DATE", "TIMESTAMP"):
            marcas[c.nombre] = "fecha"
        elif tipo == "BOOLEAN" and c.binarios == c.n:
            marcas[c.nombre] = "booleano"
    return marcas


def columnas(
    con: duckdb.DuckDBPyConnection,
    ruta: Path,
    hoja: str | None,
    max_descomprimido: int,
    corte: Corte | None = None,
) -> list[tuple[str, str]]:
    """(nombre, tipo de DuckDB) de las columnas de la hoja, sin cargarla entera.

    Lee las primeras `FILAS_MUESTRA` filas (DuckDB recorre la hoja en orden y se detiene al llegar
    al límite) y decide los tipos igual que `cargar`. Los tipos pueden diferir de los de abrir el
    archivo completo en dos casos: un valor de otro tipo después de la muestra, y una fecha o un
    booleano cuya primera celda está vacía (se informan como número). La unión no depende de
    esto: valida con las columnas reales al copiar el archivo.
    """
    hoja = _preparar(con, ruta, hoja, max_descomprimido, corte)
    try:
        con.execute(
            "CREATE TEMP TABLE crudo AS SELECT * FROM read_xlsx(?, sheet = ?, header = true, "
            f"all_varchar = true, stop_at_empty = false) LIMIT {int(FILAS_MUESTRA)}",
            [str(ruta), hoja],
        )
        nombres = [str(d[0]) for d in con.execute("SELECT * FROM crudo LIMIT 0").description]
        estadisticas = _estadisticas(con, nombres)
        marcas = _marcas_nativas(con, ruta, hoja, estadisticas)
        filas = con.execute(
            f"DESCRIBE SELECT {_expresiones(estadisticas, marcas)} FROM crudo"
        ).fetchall()
        return [(str(f[0]), str(f[1])) for f in filas]
    except duckdb.InterruptException:
        raise
    except duckdb.Error as error:
        raise _hoja_danada(ruta, hoja) from error
    finally:
        with contextlib.suppress(duckdb.InterruptException):
            con.execute("DROP TABLE IF EXISTS crudo")

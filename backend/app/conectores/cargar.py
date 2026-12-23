"""Carga de un archivo en la tabla `datos` de DuckDB, según su formato.

Es el único punto que conoce todos los formatos: `servicios/dataset.py` llama a `cargar` y
`api/archivos.py` a `tablas`. La conexión todavía no está bloqueada: la bloquea quien llama.
"""

# ruff: noqa: S608
# Justificación: el SQL solo incluye las expresiones de lectura de `_LECTORES` (constantes de este
# módulo); la ruta del archivo siempre va como parámetro preparado.

from pathlib import Path

import duckdb
import pyarrow
import pyarrow.feather

from app.conectores import base_archivo, excel
from app.config import Config
from app.errores import ArchivoInvalido, ParametroInvalido
from app.esquemas import Columna, Formato
from app.motor.conexion import tipo_contrato
from app.motor.corte import Corte, CorteSolicitado

INTERVALO_CORTE = 0.2  # cada cuánto se repite la interrupción de una lectura que venció

# Extensión (en minúsculas) → formato del contrato.
FORMATOS: dict[str, Formato] = {
    ".csv": "csv",
    ".tsv": "tsv",
    ".json": "json",
    ".jsonl": "jsonl",
    ".ndjson": "jsonl",
    ".parquet": "parquet",
    ".feather": "feather",
    ".arrow": "feather",
    ".xlsx": "xlsx",
    ".sqlite": "sqlite",
    ".sqlite3": "sqlite",
    ".db": "sqlite",
    ".duckdb": "duckdb",
}


# Lectura de los formatos que DuckDB lee directo; el `?` es la ruta.
_LECTORES: dict[Formato, str] = {
    "csv": "read_csv(?, auto_detect = true)",
    "tsv": "read_csv(?, delim = '\t', auto_detect = true)",
    "parquet": "read_parquet(?)",
    "json": "read_json(?)",
    "jsonl": "read_json(?, format = 'newline_delimited')",
}


def formato_de(ruta: Path) -> Formato:
    """Formato según la extensión. ParametroInvalido si no es un formato que se pueda abrir."""
    formato = FORMATOS.get(ruta.suffix.lower())
    if formato is None:
        raise ParametroInvalido("Ese tipo de archivo no se puede abrir.")
    return formato


def no_se_pudo(ruta: Path, motivo: str) -> ArchivoInvalido:
    # Solo el nombre del archivo: la ruta completa del equipo no sale en los mensajes.
    return ArchivoInvalido(f"No se pudo leer el archivo «{ruta.name}»: {motivo}")


def tablas(ruta: Path, config: Config) -> list[str]:
    """Hojas de un Excel o tablas de un SQLite o DuckDB, en orden."""
    formato = formato_de(ruta)
    if formato == "xlsx":
        return excel.hojas(ruta, config.max_excel_descomprimido)
    if formato in ("sqlite", "duckdb"):
        return base_archivo.tablas(ruta, base_archivo.tipo_de_base(ruta, formato), config)
    raise ParametroInvalido("Este tipo de archivo no tiene hojas ni tablas para elegir.")


def cargar(
    con: duckdb.DuckDBPyConnection,
    ruta: Path,
    tabla: str | None,
    config: Config,
    corte: Corte | None = None,
    fraccion_memoria: float = 1.0,
) -> str | None:
    """Crea la tabla `datos` con el contenido del archivo. Devuelve la hoja o tabla abierta.

    `corte` y `fraccion_memoria` son para una unión: la conexión desechable que adjunta un SQLite
    o DuckDB queda registrada en el corte (para interrumpirla) y usa esa parte de la memoria, y la
    lectura del zip de un Excel se detiene si se pide cortar. Una interrupción (`InterruptException`
    o `CorteSolicitado`) sale tal cual: quien interrumpió sabe por qué.
    """
    formato = FORMATOS.get(ruta.suffix.lower())
    if formato is None:
        raise no_se_pudo(ruta, "ese tipo de archivo no se puede abrir.")
    try:
        if not ruta.is_file() or ruta.stat().st_size == 0:
            raise no_se_pudo(ruta, "el archivo está vacío o no existe.")
        if formato == "xlsx":
            return excel.cargar(con, ruta, tabla, config.max_excel_descomprimido, corte)
        # La ruta va como parámetro preparado, nunca dentro del texto del SQL.
        if formato in ("csv", "tsv", "parquet"):
            con.execute(f"CREATE TABLE datos AS SELECT * FROM {_LECTORES[formato]}", [str(ruta)])
        elif formato in ("json", "jsonl"):
            base_archivo.crear_datos(con, _LECTORES[formato], [str(ruta)])
        elif formato == "feather":
            _cargar_feather(con, ruta)
        else:  # sqlite o duckdb
            return base_archivo.cargar(
                con,
                ruta,
                base_archivo.tipo_de_base(ruta, formato),
                tabla,
                config,
                corte,
                fraccion_memoria,
            )
    except duckdb.InterruptException:
        raise
    except duckdb.Error as error:
        raise no_se_pudo(ruta, "el formato no es válido o el archivo está dañado.") from error
    except OSError as error:
        raise no_se_pudo(
            ruta, "no se pudo abrir el archivo. Revise que exista y que no esté en uso."
        ) from error
    return None


def columnas(ruta: Path, tabla: str | None, config: Config) -> list[Columna]:
    """Columnas y tipos que tendría el archivo (y su hoja o tabla) al abrirlo, sin abrirlo.

    Los formatos que DuckDB lee directo solo describen la consulta (no copian filas). Un Excel se
    describe con una muestra de sus primeras filas (`excel.columnas`: los tipos pueden diferir de
    los de abrir la hoja entera; la unión valida con los reales). Todo tiene un tiempo máximo
    (`config.segundos_columnas`) y, si otra lectura usa la conexión desechable más de unos
    segundos, responde `Ocupado`. Lanza ArchivoInvalido (una frase, sin la ruta completa) si el
    archivo no se puede leer.
    """
    formato = formato_de(ruta)
    corte = Corte()
    try:
        if formato in ("sqlite", "duckdb"):
            with corte.vigilar(config.segundos_columnas, INTERVALO_CORTE):
                descripcion = base_archivo.columnas(
                    ruta, base_archivo.tipo_de_base(ruta, formato), tabla, config, corte
                )
        else:
            if not ruta.is_file() or ruta.stat().st_size == 0:
                raise no_se_pudo(ruta, "el archivo está vacío o no existe.")
            with (
                base_archivo.desechable(config, corte) as con,
                corte.vigilar(config.segundos_columnas, INTERVALO_CORTE),
            ):
                if formato == "xlsx":
                    descripcion = excel.columnas(
                        con, ruta, tabla, config.max_excel_descomprimido, corte
                    )
                else:
                    if formato == "feather":
                        try:
                            origen = pyarrow.feather.read_table(str(ruta), memory_map=True)
                        except (pyarrow.ArrowException, OSError) as error:
                            raise no_se_pudo(ruta, "no es un archivo Feather válido.") from error
                        con.register("origen_arrow", origen)
                        consulta, parametros = "origen_arrow", list[str]()
                    else:
                        consulta, parametros = _LECTORES[formato], [str(ruta)]
                    filas = con.execute(f"DESCRIBE SELECT * FROM {consulta}", parametros).fetchall()
                    descripcion = [(str(f[0]), str(f[1])) for f in filas]
    except (duckdb.InterruptException, CorteSolicitado):
        segundos = config.segundos_columnas
        raise ParametroInvalido(
            f"Leer las columnas tardó más de {segundos} segundo{'s' if segundos != 1 else ''} "
            f"y se canceló. Abra el archivo para ver sus columnas."
        ) from None
    except duckdb.Error as error:
        raise no_se_pudo(ruta, "el formato no es válido o el archivo está dañado.") from error
    except OSError as error:
        raise no_se_pudo(
            ruta, "no se pudo abrir el archivo. Revise que exista y que no esté en uso."
        ) from error
    if not descripcion:
        raise no_se_pudo(ruta, "no tiene columnas.")
    return [Columna(nombre=n, tipo=tipo_contrato(t)) for n, t in descripcion]


def _cargar_feather(con: duckdb.DuckDBPyConnection, ruta: Path) -> None:
    try:
        origen = pyarrow.feather.read_table(str(ruta), memory_map=True)
    except (pyarrow.ArrowException, OSError) as error:
        raise no_se_pudo(ruta, "no es un archivo Feather válido o está dañado.") from error
    con.register("origen_arrow", origen)
    try:
        base_archivo.crear_datos(con, "origen_arrow", [])
    finally:
        con.unregister("origen_arrow")

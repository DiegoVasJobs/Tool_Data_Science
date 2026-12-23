"""Carga de un archivo en la tabla `datos` de DuckDB, según su formato.

Es el único punto que conoce todos los formatos: `servicios/dataset.py` llama a `cargar` y
`api/archivos.py` a `tablas`. La conexión todavía no está bloqueada: la bloquea quien llama.
"""

from pathlib import Path

import duckdb

from app.conectores import excel
from app.config import Config
from app.errores import ArchivoInvalido, ParametroInvalido, SinImplementar
from app.esquemas import Formato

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
        raise SinImplementar()  # Tarea 1 de la Fase 3a
    raise ParametroInvalido("Este tipo de archivo no tiene hojas ni tablas para elegir.")


def cargar(
    con: duckdb.DuckDBPyConnection, ruta: Path, tabla: str | None, config: Config
) -> str | None:
    """Crea la tabla `datos` con el contenido del archivo. Devuelve la hoja o tabla abierta."""
    formato = FORMATOS.get(ruta.suffix.lower())
    if formato is None:
        raise no_se_pudo(ruta, "ese tipo de archivo no se puede abrir.")
    try:
        if not ruta.is_file() or ruta.stat().st_size == 0:
            raise no_se_pudo(ruta, "el archivo está vacío o no existe.")
        if formato == "xlsx":
            return excel.cargar(con, ruta, tabla, config.max_excel_descomprimido)
        # La ruta va como parámetro preparado, nunca dentro del texto del SQL.
        if formato == "csv":
            con.execute(
                "CREATE TABLE datos AS SELECT * FROM read_csv(?, auto_detect = true)",
                [str(ruta)],
            )
        elif formato == "parquet":
            con.execute("CREATE TABLE datos AS SELECT * FROM read_parquet(?)", [str(ruta)])
        else:
            raise SinImplementar()  # Tarea 1 de la Fase 3a
    except duckdb.Error as error:
        raise no_se_pudo(ruta, "el formato no es válido o el archivo está dañado.") from error
    return None

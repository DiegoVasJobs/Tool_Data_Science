"""Exportar las filas de un paso a CSV, Parquet o Excel.

La conexión principal está bloqueada y no puede escribir archivos. Las filas del paso salen por un
lector de Arrow de un cursor de esa conexión (lo registra `GestorDataset._consulta`, que lo corta
al abrir, cerrar o deshacer y le pone tiempo máximo) y las escribe una conexión aparte:
- con su propia carpeta temporal, dentro de la carpeta de salida de cada exportación;
- con acceso solo a esa carpeta (`allowed_directories`) y sin poder cambiar la configuración;
- sin SQL de la persona usuaria: el texto del `COPY` lo arma este módulo con constantes y con la
  ruta de salida (que arma el servidor) como parámetro.

El archivo queda en `<carpeta temporal>_exportar/<carpeta única>/` hasta que se envía; después la
ruta lo borra. La carpeta se vacía al arrancar (por si un proceso se cortó antes de borrarla).
"""

import contextlib
import dataclasses
import shutil
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path

import duckdb
import pyarrow

from app.conectores.cargar import FORMATOS
from app.config import Config
from app.dominio.nombres import sanear, sin_extension
from app.errores import ArchivoInvalido, Ocupado
from app.esquemas import MAX_FILAS_EXCEL, FormatoExportacion
from app.motor.conexion import abrir_conexion
from app.servicios.formato import miles

MSG_OCUPADO = "Ya hay una exportación en curso. Espere a que termine y vuelva a intentarlo."
MSG_SIN_EXTENSION = (
    "Falta la extensión de Excel de DuckDB. Ejecute una vez `uv run python -m app.preparar`."
)
MSG_FALLO = (
    "No se pudo exportar el paso con estos datos. Pruebe con otro formato o con menos filas."
)
TIPOS: dict[FormatoExportacion, str] = {
    "csv": "text/csv",
    "parquet": "application/vnd.apache.parquet",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
# Opciones del `COPY` de cada formato: constantes de este módulo.
_OPCIONES: dict[FormatoExportacion, str] = {
    "csv": "FORMAT csv, HEADER true",
    "parquet": "FORMAT parquet",
    "xlsx": "FORMAT xlsx, HEADER true",
}
_CUPO = threading.Semaphore(1)  # una exportación a la vez: cada una usa memoria y disco propios


@dataclasses.dataclass(frozen=True)
class ArchivoExportado:
    ruta: Path  # el archivo
    carpeta: Path  # la carpeta única que lo contiene: se borra después de enviarlo
    nombre: str  # nombre sugerido para la descarga
    tipo: str  # tipo de contenido


def mensaje_excel() -> str:
    return (
        f"Excel admite hasta {miles(MAX_FILAS_EXCEL)} filas: "
        "exporte en CSV o Parquet, o agregue un filtro."
    )


def comprobar_filas(formato: FormatoExportacion, filas: int) -> None:
    """Excel no admite más de `MAX_FILAS_EXCEL` filas por hoja."""
    if formato == "xlsx" and filas > MAX_FILAS_EXCEL:
        raise ArchivoInvalido(mensaje_excel())


@contextlib.contextmanager
def cupo() -> Iterator[None]:
    """Reserva el lugar de la única exportación posible; si está tomado, lanza `Ocupado`."""
    if not _CUPO.acquire(blocking=False):
        raise Ocupado(MSG_OCUPADO)
    try:
        yield
    finally:
        _CUPO.release()


def carpeta_exportar(config: Config) -> Path:
    return config.carpeta_temporal.with_name(config.carpeta_temporal.name + "_exportar")


def limpiar_exportar(config: Config) -> None:
    """Borra la carpeta de las exportaciones (no toca una carpeta de datos permitida)."""
    carpeta = carpeta_exportar(config)
    if carpeta not in config.carpetas:
        shutil.rmtree(carpeta, ignore_errors=True)


def reservar_salida(config: Config) -> Path:
    """Carpeta única, vacía y propia de una exportación."""
    carpeta = carpeta_exportar(config)
    carpeta.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="exportar_", dir=carpeta))


def borrar_salida(salida: Path) -> None:
    shutil.rmtree(salida, ignore_errors=True)


def abrir_escritor(
    config: Config, salida: Path, formato: FormatoExportacion
) -> duckdb.DuckDBPyConnection:
    """Conexión aparte que solo puede leer y escribir en `salida`, y no puede cambiar su
    configuración. Usa la mitad de la memoria configurada (suma a la de la principal)."""
    escritor = abrir_conexion(
        dataclasses.replace(config, carpeta_temporal=salida / "tmp"), fraccion_memoria=0.5
    )
    try:
        if formato == "xlsx":
            try:
                escritor.execute("LOAD excel")
            except duckdb.Error:
                raise ArchivoInvalido(MSG_SIN_EXTENSION) from None
        escritor.execute("SET allowed_directories = [?]", [str(salida)])
        escritor.execute("SET enable_external_access = false")
        escritor.execute("SET lock_configuration = true")
    except BaseException:
        escritor.close()
        raise
    return escritor


def escribir(
    escritor: duckdb.DuckDBPyConnection,
    lector: pyarrow.RecordBatchReader,
    formato: FormatoExportacion,
    salida: Path,
) -> Path:
    """Escribe las filas del lector en `salida` y devuelve la ruta del archivo."""
    destino = salida / f"datos.{formato}"
    escritor.register("lote", lector)
    try:
        sql = f"COPY (SELECT * FROM lote) TO ? ({_OPCIONES[formato]})"  # noqa: S608
        escritor.execute(sql, [str(destino)])
    finally:
        escritor.unregister("lote")
    return destino


def nombre_descarga(nombre: str, tabla: str | None, paso: int, formato: FormatoExportacion) -> str:
    """`<archivo>[_<tabla>]_paso<N>.<extensión>` sin caracteres de ruta ni de cabecera."""
    base = sin_extension(nombre, frozenset(FORMATOS))
    if tabla:
        base = f"{base}_{tabla}"
    return f"{sanear(base)}_paso{paso}.{formato}"

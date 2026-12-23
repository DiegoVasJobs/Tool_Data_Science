"""Exportar las filas de un paso a CSV, Parquet o Excel.

La conexión principal está bloqueada y no puede escribir archivos. Las filas del paso salen por un
lector de Arrow de un cursor de esa conexión (lo registra `GestorDataset._consulta`, que lo corta
al abrir, cerrar o deshacer y le pone tiempo máximo) y las escribe una conexión aparte:
- con su propia carpeta temporal, dentro de la carpeta de salida de cada exportación;
- con acceso solo a esa carpeta (`allowed_directories`) y sin poder cambiar la configuración;
- sin SQL de la persona usuaria: el texto del `COPY` lo arma este módulo con constantes y con la
  ruta de salida (que arma el servidor) como parámetro.

El archivo queda en `<carpeta temporal>_exportar/<carpeta única>/` hasta que se envía; después la
ruta llama a `ArchivoExportado.terminar`, que libera el cupo de la única exportación y borra la
carpeta. Si el navegador corta la descarga mientras se escribe, la ruta lo detecta y la escritura
se interrumpe (`Cancelada`). Si el envío se cuelga o el cliente corta durante el envío, un
temporizador termina el archivo a los `SEGUNDOS_MAX_ENVIO`. La carpeta se vacía al arrancar, y
cada exportación nueva borra las carpetas `exportar_*` que llevan más de `MINUTOS_RESTO` minutos
(por si un proceso murió antes de borrarlas).
"""

import dataclasses
import shutil
import tempfile
import threading
import time
from pathlib import Path

import duckdb
import pyarrow
import pyarrow.types

from app.conectores.cargar import FORMATOS
from app.config import Config
from app.dominio.nombres import sanear, sin_extension
from app.dominio.sql import ident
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
# Primer carácter de un texto que una hoja de cálculo toma como fórmula (constante del módulo).
_APOSTROFO = "''''"  # el texto `'` como literal de SQL
_INICIOS_PELIGROSOS = "'=', '+', '-', '@', chr(9), chr(13)"
_CARACTERES_PELIGROSOS = frozenset("=+-@\t\r")  # los mismos, para los nombres de columna
_CUPO = threading.Semaphore(1)  # una exportación a la vez: cada una usa memoria y disco propios
# A lo sumo un pedido espera el cupo: los demás reciben `Ocupado` enseguida y no ocupan un hilo.
_ESPERA = threading.Semaphore(1)
# Un pedido que llega justo cuando la anterior termina de enviarse espera esto antes del 429.
SEGUNDOS_ESPERA_CUPO = 2.0
SEGUNDOS_MAX_ENVIO = 600.0  # después de este tiempo se borra el archivo y se libera el cupo
MINUTOS_RESTO = 15  # una carpeta `exportar_*` más vieja que esto es resto de un proceso muerto
_PREFIJO_SALIDA = "exportar_"


@dataclasses.dataclass
class ArchivoExportado:
    """Un archivo listo para enviar. Quien lo recibe tiene que llamar a `terminar`."""

    ruta: Path  # el archivo
    carpeta: Path  # la carpeta única que lo contiene: se borra al terminar
    nombre: str  # nombre sugerido para la descarga
    tipo: str  # tipo de contenido
    _candado: threading.Lock = dataclasses.field(
        default_factory=threading.Lock, init=False, repr=False, compare=False
    )
    _terminado: bool = dataclasses.field(default=False, init=False, repr=False, compare=False)
    _temporizador: threading.Timer | None = dataclasses.field(
        default=None, init=False, repr=False, compare=False
    )

    def vigilar(self) -> None:
        """Arma el temporizador que termina el archivo si nadie lo hace."""
        temporizador = threading.Timer(SEGUNDOS_MAX_ENVIO, self.terminar)
        temporizador.daemon = True
        with self._candado:
            if self._terminado:
                return
            self._temporizador = temporizador
        temporizador.start()

    def terminar(self) -> None:
        """Libera el cupo y borra la carpeta. Se puede llamar más de una vez: libera una sola.

        El cupo se libera antes de borrar: la carpeta es única y una exportación nueva no la usa.
        """
        with self._candado:
            if self._terminado:
                return
            self._terminado = True
            temporizador = self._temporizador
        if temporizador is not None:
            temporizador.cancel()
        _CUPO.release()
        borrar_salida(self.carpeta)


def mensaje_excel() -> str:
    return (
        f"Excel admite hasta {miles(MAX_FILAS_EXCEL)} filas: "
        "exporte en CSV o Parquet, o agregue un filtro."
    )


def comprobar_filas(formato: FormatoExportacion, filas: int) -> None:
    """Excel no admite más de `MAX_FILAS_EXCEL` filas por hoja."""
    if formato == "xlsx" and filas > MAX_FILAS_EXCEL:
        raise ArchivoInvalido(mensaje_excel())


def tomar_cupo() -> None:
    """Reserva el lugar de la única exportación posible. Si sigue tomado después de
    `SEGUNDOS_ESPERA_CUPO` (la anterior puede estar terminando de enviarse), lanza `Ocupado`.
    Solo un pedido espera a la vez; si ya hay uno esperando, `Ocupado` enseguida.

    Se libera con `liberar_cupo` si la exportación falla, o con `ArchivoExportado.terminar`.
    """
    if _CUPO.acquire(blocking=False):
        return
    if not _ESPERA.acquire(blocking=False):
        raise Ocupado(MSG_OCUPADO)
    try:
        if not _CUPO.acquire(timeout=SEGUNDOS_ESPERA_CUPO):
            raise Ocupado(MSG_OCUPADO)
    finally:
        _ESPERA.release()


def liberar_cupo() -> None:
    _CUPO.release()


def carpeta_exportar(config: Config) -> Path:
    return config.carpeta_temporal.with_name(config.carpeta_temporal.name + "_exportar")


def limpiar_exportar(config: Config) -> None:
    """Borra la carpeta de las exportaciones (no toca una carpeta de datos permitida)."""
    carpeta = carpeta_exportar(config)
    if carpeta not in config.carpetas:
        shutil.rmtree(carpeta, ignore_errors=True)


def _borrar_viejas(carpeta: Path) -> None:
    """Borra las carpetas `exportar_*` de más de `MINUTOS_RESTO` minutos."""
    limite = time.time() - MINUTOS_RESTO * 60
    for hijo in carpeta.glob(f"{_PREFIJO_SALIDA}*"):
        try:
            if hijo.is_dir() and hijo.stat().st_mtime < limite:
                shutil.rmtree(hijo, ignore_errors=True)
        except OSError:
            continue


def reservar_salida(config: Config) -> Path:
    """Carpeta única, vacía y propia de una exportación (borra antes las viejas)."""
    carpeta = carpeta_exportar(config)
    carpeta.mkdir(parents=True, exist_ok=True)
    _borrar_viejas(carpeta)
    return Path(tempfile.mkdtemp(prefix=_PREFIJO_SALIDA, dir=carpeta))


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
    """Escribe las filas del lector en `salida` y devuelve la ruta del archivo.

    CSV: a los valores de texto que empiezan con `=`, `+`, `-`, `@`, tabulación o retorno de carro
    se les antepone `'` para que una hoja de cálculo no los ejecute como fórmula (los números no
    cambian; Parquet y Excel guardan el texto tal cual).
    """
    destino = salida / f"datos.{formato}"
    escritor.register("lote", lector)
    try:
        seleccion = _seleccion_csv(lector.schema) if formato == "csv" else "*"
        sql = f"COPY (SELECT {seleccion} FROM lote) TO ? ({_OPCIONES[formato]})"  # noqa: S608
        escritor.execute(sql, [str(destino)])
    finally:
        escritor.unregister("lote")
    return destino


def _es_texto(tipo: pyarrow.DataType) -> bool:
    """Texto, también como diccionario (un ENUM de DuckDB llega a Arrow como dictionary<string>)."""
    if pyarrow.types.is_dictionary(tipo):
        tipo = tipo.value_type
    return bool(pyarrow.types.is_string(tipo) or pyarrow.types.is_large_string(tipo))


def _seleccion_csv(esquema: pyarrow.Schema) -> str:
    """Columnas del `SELECT` del CSV, con el texto peligroso neutralizado (nombres con `ident`)."""
    columnas = []
    usados: set[str] = set()
    for campo in esquema:
        nombre = ident(campo.name)
        # El encabezado también es una celda: un nombre de columna peligroso lleva el apóstrofo.
        visible = "'" + campo.name if campo.name[:1] in _CARACTERES_PELIGROSOS else campo.name
        # «=a» y «'=a» darían el mismo encabezado: se numeran los repetidos («'=a_2»).
        base, n = visible, 2
        while visible.casefold() in usados:
            visible, n = f"{base}_{n}", n + 1
        usados.add(visible.casefold())
        alias = ident(visible)
        if _es_texto(campo.type):
            columnas.append(
                f"CASE WHEN left({nombre}::VARCHAR, 1) IN ({_INICIOS_PELIGROSOS}) "
                f"THEN {_APOSTROFO} || {nombre}::VARCHAR ELSE {nombre}::VARCHAR END AS {alias}"
            )
        else:
            columnas.append(f"{nombre} AS {alias}")
    return ", ".join(columnas) or "*"


def nombre_descarga(nombre: str, tabla: str | None, paso: int, formato: FormatoExportacion) -> str:
    """`<archivo>[_<tabla>]_paso<N>.<extensión>` sin caracteres de ruta ni de cabecera."""
    base = sin_extension(nombre, frozenset(FORMATOS))
    if tabla:
        base = f"{base}_{tabla}"
    return f"{sanear(base)}_paso{paso}.{formato}"

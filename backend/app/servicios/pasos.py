"""Apoyo de los pasos del viaje: describir vistas y cargar el archivo de una unión (ADR 0005).

El archivo que se une nunca se adjunta ni se lee con la conexión de trabajo (E-012): se carga en
una conexión desechable propia y sus filas pasan por un lector de Arrow a la tabla `aux_N`.
"""

import contextlib
import dataclasses
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path

import duckdb
import pyarrow

from app.conectores import cargar
from app.config import Config
from app.dominio.pasos import columnas_de_union
from app.dominio.sql import ident
from app.errores import ArchivoInvalido, ParametroInvalido
from app.esquemas import Columna, PasoUnir
from app.motor.conexion import abrir_conexion, tipo_contrato
from app.servicios.formato import miles

MSG_UNION_MULTIPLICA = "La unión multiplica las filas: revise las columnas de unión."


class Construccion:
    """Las conexiones que trabajan en crear un paso, para poder interrumpirlas desde otro hilo.

    La interrupción de DuckDB se ignora si la consulta todavía no empezó: quien interrumpe repite
    el aviso hasta que la construcción termina.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._conexiones: list[duckdb.DuckDBPyConnection] = []
        self.cancelada = False  # abrir o cerrar pidieron cortar el paso
        self.vencida = False  # pasó el tiempo máximo

    @contextlib.contextmanager
    def registrar(self, con: duckdb.DuckDBPyConnection) -> Iterator[None]:
        with self._lock:
            self._conexiones.append(con)
        try:
            yield
        finally:
            with self._lock:
                self._conexiones.remove(con)

    def interrumpir(self) -> None:
        with self._lock:
            for con in self._conexiones:
                with contextlib.suppress(duckdb.Error):
                    con.interrupt()

    def cancelar(self) -> None:
        self.cancelada = True
        self.interrumpir()

    @contextlib.contextmanager
    def vigilar(self, segundos: int, intervalo: float) -> Iterator[None]:
        """Pasado `segundos`, marca la construcción como vencida y la interrumpe (repitiendo el
        aviso cada `intervalo`) hasta que el bloque termina."""
        fin = threading.Event()

        def vigilante() -> None:
            if fin.wait(segundos):
                return
            self.vencida = True
            while True:
                self.interrumpir()
                if fin.wait(intervalo):
                    return

        hilo = threading.Thread(target=vigilante, name="vigilante-paso", daemon=True)
        hilo.start()
        try:
            yield
        finally:
            fin.set()
            hilo.join()


def describir(cursor: duckdb.DuckDBPyConnection, relacion: str) -> list[Columna]:
    """Columnas y tipos de una tabla o vista."""
    return [
        Columna(nombre=str(f[0]), tipo=tipo_contrato(str(f[1])))
        for f in cursor.execute(f"DESCRIBE {ident(relacion)}").fetchall()
    ]


def contar(cursor: duckdb.DuckDBPyConnection, relacion: str) -> int:
    resultado = cursor.execute(f"SELECT count(*) FROM {ident(relacion)}").fetchall()  # noqa: S608
    return int(resultado[0][0])


def comprobar_union(cursor: duckdb.DuckDBPyConnection, sql: str, maximo: int) -> None:
    """Rechaza una unión cuyo resultado pasa de `maximo` filas, sin calcularla entera: cuenta con
    un tope (LIMIT) y se detiene al pasarlo. `sql` es el SELECT de la unión ya armado."""
    contadas = cursor.execute(
        f"SELECT count(*) FROM (SELECT 1 FROM ({sql}) LIMIT {int(maximo) + 1})"  # noqa: S608
    ).fetchall()
    if int(contadas[0][0]) > maximo:
        raise ParametroInvalido(MSG_UNION_MULTIPLICA)


def _carpeta_union(config: Config) -> Path:
    return config.carpeta_temporal.with_name(config.carpeta_temporal.name + "_union")


def limpiar_union(config: Config) -> None:
    """Borra la carpeta temporal de las uniones (no toca una carpeta de datos permitida)."""
    carpeta = _carpeta_union(config)
    if carpeta not in config.carpetas:
        shutil.rmtree(carpeta, ignore_errors=True)


def copiar_archivo(
    config: Config,
    con: duckdb.DuckDBPyConnection,
    ruta: Path,
    paso: PasoUnir,
    columnas_izquierda: list[Columna],
    destino: str,
    construccion: Construccion | None = None,
) -> list[Columna]:
    """Crea la tabla `destino` en `con` con las filas del archivo y devuelve sus columnas.

    Valida las columnas de unión antes de copiar. `con` es la conexión de trabajo, ya bloqueada:
    registrar un lector de Arrow y crear una tabla desde él funciona sin acceso a archivos.
    La conexión que lee el archivo usa la mitad de la memoria configurada y el archivo no puede
    pasar de `config.max_filas_archivo_union` filas. `construccion` permite interrumpir la copia.
    """
    construccion = construccion or Construccion()
    config_union = dataclasses.replace(config, carpeta_temporal=_carpeta_union(config))
    fuente = abrir_conexion(config_union, fraccion_memoria=0.5)
    try:
        with construccion.registrar(fuente), construccion.registrar(con):
            cargar.cargar(fuente, ruta, paso.tabla, config)
            columnas = describir(fuente, "datos")
            if not columnas:
                raise ArchivoInvalido(
                    f"No se pudo leer el archivo «{ruta.name}»: no tiene columnas."
                )
            columnas_de_union(paso, columnas_izquierda, columnas)  # valida antes de copiar
            filas = contar(fuente, "datos")
            if filas > config.max_filas_archivo_union:
                raise ParametroInvalido(
                    f"El archivo «{ruta.name}» tiene demasiadas filas para unirlo "
                    f"({miles(filas)}; el máximo es {miles(config.max_filas_archivo_union)}). "
                    "Una con un archivo más chico."
                )
            lector = fuente.sql("SELECT * FROM datos").to_arrow_reader()
            con.register("origen_union", lector)
            try:
                con.execute(
                    f"CREATE TABLE {ident(destino)} AS SELECT * FROM origen_union"  # noqa: S608
                )
            finally:
                con.unregister("origen_union")
    except pyarrow.ArrowException:
        raise ArchivoInvalido(
            f"No se pudo leer el archivo «{ruta.name}» para unirlo: el contenido no es válido."
        ) from None
    finally:
        fuente.close()
        limpiar_union(config)
    return columnas

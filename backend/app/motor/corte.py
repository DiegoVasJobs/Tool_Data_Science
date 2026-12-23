"""Corte de un trabajo largo desde otro hilo: interrumpe las conexiones de DuckDB que lo hacen.

La interrupción de DuckDB se ignora si la consulta todavía no empezó (E-025): quien corta repite
el aviso hasta que el trabajo termina. Lo usan la creación de un paso, las consultas de lectura y
la lectura de las columnas de un archivo.
"""

import contextlib
import threading
from collections.abc import Iterator

import duckdb


class CorteSolicitado(Exception):
    """El trabajo en Python (que DuckDB no puede interrumpir) debe terminar: se pidió cortarlo o
    se acabó el tiempo. Quien llama traduce esto a un error de una frase."""


class Corte:
    """Las conexiones que trabajan en una tarea, para poder interrumpirlas desde otro hilo."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._conexiones: list[duckdb.DuckDBPyConnection] = []
        self.cancelada = False  # otro hilo pidió cortar la tarea
        self.motivo: str | None = None  # frase para la persona usuaria cuando se canceló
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

    def cancelar(self, motivo: str | None = None) -> None:
        with self._lock:
            self.cancelada = True
            if motivo is not None:
                self.motivo = motivo
        self.interrumpir()

    def comprobar(self) -> None:
        """Lanza `CorteSolicitado` si se pidió cortar o venció el tiempo. Para los trabajos en
        Python (por ejemplo, leer un zip) que se interrumpen revisando esto entre bloques."""
        if self.cancelada or self.vencida:
            raise CorteSolicitado

    @contextlib.contextmanager
    def vigilar(self, segundos: int, intervalo: float) -> Iterator[None]:
        """Pasado `segundos`, marca la tarea como vencida y la interrumpe (repitiendo el aviso
        cada `intervalo`) hasta que el bloque termina."""
        fin = threading.Event()

        def vigilante() -> None:
            if fin.wait(segundos):
                return
            self.vencida = True
            while True:
                self.interrumpir()
                if fin.wait(intervalo):
                    return

        hilo = threading.Thread(target=vigilante, name="vigilante-corte", daemon=True)
        hilo.start()
        try:
            yield
        finally:
            fin.set()
            hilo.join()

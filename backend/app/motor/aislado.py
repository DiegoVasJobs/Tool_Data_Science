"""Lanza `proceso_sql.py` en un proceso aparte, con tope de memoria del sistema, y se puede matar.

El tope es del proceso entero, no solo de DuckDB (`memory_limit` no cubre todo lo que se reserva).
En Windows lo pone un Job Object que además mata al hijo si muere el servidor y no le deja crear
otros procesos; si no se puede crear o asignar, no se ejecuta nada. En Linux lo pone el propio
hijo con `setrlimit` antes de analizar la consulta. En otros sistemas no se ejecuta.
"""

import ctypes
import json
import os
import queue
import re
import subprocess
import sys
import threading
from pathlib import Path
from types import TracebackType
from typing import IO, Any

from app.motor.corte import Corte

GUION = Path(__file__).with_name("proceso_sql.py")
# Por encima del `memory_limit` del hijo (Python, DuckDB y pyarrow). En Linux el tope es sobre la
# memoria reservada (RLIMIT_DATA), que con varios hilos es mucho mayor que la usada.
MARGEN_PROCESO = 1024**3 if sys.platform == "win32" else 3 * 1024**3
MEMORIA_MINIMA = 256 * 1024**2
ESPERA_MUERTE = 10  # segundos que se espera a que el hijo muerto termine
_INTERVALO = 0.05
_MAX_RESPUESTA = 16 * 1024**2
_UNIDADES = {
    "kb": 10**3,
    "mb": 10**6,
    "gb": 10**9,
    "tb": 10**12,
    "kib": 2**10,
    "mib": 2**20,
    "gib": 2**30,
    "tib": 2**40,
}


class SinAislamiento(Exception):
    """No se pudo poner el tope al proceso: no se le manda la consulta."""


class ProcesoMuerto(Exception):
    """El hijo terminó sin responder (casi siempre por el tope de memoria)."""


def bytes_de(tamano: str) -> int:
    """Bytes de un tamaño como los de la configuración («2GB», «512 MiB»)."""
    partes = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*([KMGT]i?B)\s*", tamano, re.IGNORECASE)
    if partes is None:
        raise ValueError(f"Tamaño no válido: {tamano!r}")
    return int(float(partes.group(1)) * _UNIDADES[partes.group(2).lower()])


def memoria_del_hijo(memoria_configurada: str) -> int:
    """La mitad de lo configurado: el proceso principal sigue usando su parte mientras tanto."""
    return max(bytes_de(memoria_configurada) // 2, MEMORIA_MINIMA)


def _job_de_windows(proceso: "subprocess.Popen[bytes]", tope: int) -> int:
    """Mete el proceso en un Job Object con tope de memoria, sin hijos y que muere al cerrarlo."""
    if sys.platform != "win32":  # pragma: no cover
        raise SinAislamiento
    from ctypes import wintypes

    class Basicos(ctypes.Structure):
        _fields_ = [
            ("tiempo_por_proceso", ctypes.c_int64),
            ("tiempo_por_job", ctypes.c_int64),
            ("banderas", wintypes.DWORD),
            ("minimo", ctypes.c_size_t),
            ("maximo", ctypes.c_size_t),
            ("procesos_activos", wintypes.DWORD),
            ("afinidad", ctypes.c_size_t),
            ("prioridad", wintypes.DWORD),
            ("clase", wintypes.DWORD),
        ]

    class Extendidos(ctypes.Structure):
        _fields_ = [
            ("basicos", Basicos),
            ("es", ctypes.c_uint64 * 6),
            ("memoria_por_proceso", ctypes.c_size_t),
            ("memoria_del_job", ctypes.c_size_t),
            ("pico_por_proceso", ctypes.c_size_t),
            ("pico_del_job", ctypes.c_size_t),
        ]

    nucleo = ctypes.WinDLL("kernel32", use_last_error=True)
    nucleo.CreateJobObjectW.restype = wintypes.HANDLE
    nucleo.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    nucleo.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    nucleo.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    nucleo.CloseHandle.argtypes = [wintypes.HANDLE]
    job = nucleo.CreateJobObjectW(None, None)
    if not job:
        raise SinAislamiento
    limites = Extendidos()
    # PROCESS_MEMORY | KILL_ON_JOB_CLOSE | ACTIVE_PROCESS
    limites.basicos.banderas = 0x100 | 0x2000 | 0x8
    limites.basicos.procesos_activos = 1
    limites.memoria_por_proceso = tope
    if not nucleo.SetInformationJobObject(
        job, 9, ctypes.byref(limites), ctypes.sizeof(limites)
    ) or not nucleo.AssignProcessToJobObject(job, int(proceso._handle)):  # type: ignore[attr-defined]
        nucleo.CloseHandle(job)
        raise SinAislamiento
    return int(job)


def _cerrar_job(job: int) -> None:
    if sys.platform == "win32":
        from ctypes import wintypes

        cerrar = ctypes.WinDLL("kernel32").CloseHandle
        cerrar.argtypes = [wintypes.HANDLE]
        cerrar(job)


def _ejecutable_y_entorno(carpeta: Path) -> tuple[str, dict[str, str]]:
    """El intérprete y un entorno mínimo (sin las variables del servidor).

    En Windows el `python.exe` de un entorno virtual lanza otro proceso: se llama directo al
    intérprete base diciéndole qué entorno usar (como hace `multiprocessing`), así el proceso que
    se limita es el que trabaja.
    """
    nombres = ("SystemRoot", "SystemDrive", "HOME", "LANG", "LC_ALL", "TZ", "LD_LIBRARY_PATH")
    entorno = {n: os.environ[n] for n in nombres if n in os.environ}
    entorno["TEMP"] = entorno["TMP"] = entorno["TMPDIR"] = str(carpeta)
    ejecutable = sys.executable
    if sys.platform == "win32" and sys.prefix != sys.base_prefix:
        ejecutable = str(getattr(sys, "_base_executable", sys.executable))
        entorno["__PYVENV_LAUNCHER__"] = sys.executable
    return ejecutable, entorno


def _leer_lineas(salida: IO[bytes], cola: "queue.Queue[bytes]") -> None:
    try:
        while linea := salida.readline(_MAX_RESPUESTA):
            cola.put(linea)
    except (OSError, ValueError):
        pass
    cola.put(b"")


class ProcesoSql:
    """Un hijo para una sola consulta. Al salir del bloque queda muerto, pase lo que pase."""

    def __init__(self, carpeta: Path, tope_memoria: int) -> None:
        self.carpeta = carpeta
        self.tope = tope_memoria
        self._job: int | None = None
        self._cola: queue.Queue[bytes] = queue.Queue()

    def __enter__(self) -> "ProcesoSql":
        if sys.platform != "win32" and not sys.platform.startswith("linux"):
            raise SinAislamiento  # en otros sistemas no hay cómo poner el tope de memoria
        ejecutable, entorno = _ejecutable_y_entorno(self.carpeta)
        try:
            self.proceso = subprocess.Popen(  # noqa: S603
                [ejecutable, "-I", str(GUION)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                cwd=self.carpeta,
                env=entorno,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as error:
            raise SinAislamiento from error
        try:
            # El hijo espera el pedido antes de hacer nada: el tope está puesto cuando empieza.
            if sys.platform == "win32":
                self._job = _job_de_windows(self.proceso, self.tope)
            assert self.proceso.stdout is not None
            self._lector = threading.Thread(
                target=_leer_lineas, args=(self.proceso.stdout, self._cola), daemon=True
            )
            self._lector.start()
        except BaseException:
            self._terminar()
            raise
        return self

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        error: BaseException | None,
        traza: TracebackType | None,
    ) -> None:
        self._terminar()

    def _terminar(self) -> None:
        self.proceso.kill()  # no hace nada si ya terminó
        try:
            self.proceso.wait(ESPERA_MUERTE)
        finally:
            if self._job is not None:
                _cerrar_job(self._job)
                self._job = None
            lector = getattr(self, "_lector", None)
            if lector is not None:
                lector.join(ESPERA_MUERTE)
            for tuberia in (self.proceso.stdin, self.proceso.stdout):
                if tuberia is not None:
                    try:
                        tuberia.close()
                    except OSError:
                        pass

    def pedir(self, pedido: dict[str, Any], corte: Corte) -> dict[str, Any]:
        """Manda un pedido y espera la respuesta, mirando el `corte` (lanza `CorteSolicitado`)."""
        assert self.proceso.stdin is not None
        try:
            self.proceso.stdin.write(json.dumps(pedido).encode() + b"\n")
            self.proceso.stdin.flush()
        except OSError as error:
            raise ProcesoMuerto from error
        while True:
            corte.comprobar()
            try:
                linea = self._cola.get(timeout=_INTERVALO)
            except queue.Empty:
                continue
            try:
                respuesta = json.loads(linea)
            except ValueError as error:  # vacía o cortada: el hijo murió
                raise ProcesoMuerto from error
            if not isinstance(respuesta, dict):
                raise ProcesoMuerto
            return respuesta

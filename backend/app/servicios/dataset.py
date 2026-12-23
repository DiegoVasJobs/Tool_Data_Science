"""Archivo abierto (uno a la vez) sobre DuckDB: abrir, filas, perfil y gráficos."""

# ruff: noqa: S608
# Justificación: el SQL solo incluye el nombre de columna de `orden`, validado contra las columnas
# de la tabla y citado con ident(); los números van como parámetros.

import contextlib
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from pathlib import Path

import duckdb

from app.conectores import base_archivo, cargar
from app.config import Config
from app.errores import ArchivoInvalido, ParametroInvalido, SinDataset
from app.esquemas import (
    Agregacion,
    Columna,
    Direccion,
    Grafico,
    InfoDataset,
    PaginaFilas,
    Perfil,
    TipoGrafico,
)
from app.motor.conexion import (
    abrir_conexion,
    bloquear,
    ident,
    normalizar,
    tipo_contrato,
    vaciar_temporal,
)
from app.servicios.grafico import graficar
from app.servicios.perfil import perfilar

ESPERA_MAXIMA_CIERRE = 30.0  # segundos que se espera a que las consultas cortadas terminen
# Cada cuánto se repite la interrupción: un cursor registrado puede no haber empezado todavía su
# consulta cuando llega la primera, y en ese caso DuckDB la ignora.
INTERVALO_INTERRUPCION = 0.2


class GestorDataset:
    """Mantiene el archivo abierto. Abrir otro cierra el anterior. Seguro entre hilos.

    Concurrencia: abrir y cerrar son exclusivos (`_lock_abrir`). Cada consulta usa su propio
    cursor y no bloquea a las demás. Al abrir o cerrar, se interrumpen los cursores en curso, se
    espera a que terminen y recién entonces se cierra la conexión; las consultas cortadas
    responden `SinDataset`. `_estado` protege los campos y es una sección crítica muy corta.
    """

    def __init__(self, config: Config) -> None:
        self.config = config
        self._lock_abrir = threading.Lock()
        self._estado = threading.Condition()
        self._con: duckdb.DuckDBPyConnection | None = None
        self._info: InfoDataset | None = None
        self._generacion = 0  # cambia en cada apertura o cierre
        self._cursores: set[duckdb.DuckDBPyConnection] = set()
        # El perfil no cambia mientras el archivo sigue abierto: se calcula una vez (una sola
        # vez aunque lleguen varios pedidos juntos: los demás esperan el mismo resultado).
        self._perfil: Perfil | None = None
        self._perfil_futuro: Future[Perfil] | None = None
        vaciar_temporal(config)
        base_archivo.limpiar_desechable(config)

    # --- abrir y cerrar ---------------------------------------------------------------------

    def abrir(self, ruta: Path, tabla: str | None) -> InfoDataset:
        def cargar_archivo(con: duckdb.DuckDBPyConnection) -> tuple[str | None, str | None]:
            return cargar.cargar(con, ruta, tabla, self.config), None

        return self._abrir(ruta.name, cargar_archivo, lambda m: cargar.no_se_pudo(ruta, m))

    def abrir_bd(
        self,
        nombre: str,
        tabla: str,
        cargar_bd: Callable[[duckdb.DuckDBPyConnection], tuple[str | None, str | None]],
    ) -> InfoDataset:
        """Abre una tabla de una base de datos. `cargar_bd(con)` crea `datos` y devuelve
        (nombre de la tabla, nota). `nombre` es el de la conexión y `tabla`, el que va en los
        mensajes de error."""

        def sin_datos(motivo: str) -> ArchivoInvalido:
            return ArchivoInvalido(f"No se pudo leer la tabla «{tabla}»: {motivo}")

        return self._abrir(nombre, cargar_bd, sin_datos)

    def _abrir(
        self,
        nombre: str,
        cargar_datos: Callable[[duckdb.DuckDBPyConnection], tuple[str | None, str | None]],
        no_se_pudo: Callable[[str], ArchivoInvalido],
    ) -> InfoDataset:
        with self._lock_abrir:
            self._cerrar()
            con = abrir_conexion(self.config)
            try:
                nombre_tabla, nota = cargar_datos(con)
                columnas = [
                    Columna(nombre=str(f[0]), tipo=tipo_contrato(str(f[1])))
                    for f in con.execute("DESCRIBE datos").fetchall()
                ]
                filas = int(con.execute("SELECT count(*) FROM datos").fetchall()[0][0])
                if not columnas:
                    raise no_se_pudo("no tiene columnas.")
                if filas == 0:
                    raise no_se_pudo("no tiene filas de datos.")
                bloquear(con)
            except BaseException:
                con.close()
                vaciar_temporal(self.config)
                raise
            info = InfoDataset(
                nombre=nombre, tabla=nombre_tabla, filas=filas, columnas=columnas, nota=nota
            )
            with self._estado:
                self._con, self._info = con, info
            return info

    def cerrar(self) -> None:
        """Cierra la conexión y vacía la carpeta temporal de DuckDB."""
        with self._lock_abrir:
            self._cerrar()

    def _cerrar(self) -> None:
        """Corta las consultas en curso, espera a que terminen y cierra. Requiere `_lock_abrir`."""
        with self._estado:
            con = self._con
            self._con = None
            self._info = None
            self._perfil = None
            self._perfil_futuro = None
            self._generacion += 1
            limite = time.monotonic() + ESPERA_MAXIMA_CIERRE
            terminaron = not self._cursores
            while not terminaron:
                for cursor in self._cursores:
                    with contextlib.suppress(duckdb.Error):
                        cursor.interrupt()
                restante = limite - time.monotonic()
                if restante <= 0:
                    break
                terminaron = self._estado.wait_for(
                    lambda: not self._cursores, timeout=min(INTERVALO_INTERRUPCION, restante)
                )
        # Si alguna consulta no terminó a tiempo no se cierra a la fuerza ni se vacía la carpeta
        # temporal que todavía usa: la conexión se libera cuando su último cursor se cierre.
        if not terminaron:
            return
        if con is not None:
            con.close()
        vaciar_temporal(self.config)

    # --- consultas --------------------------------------------------------------------------

    @contextlib.contextmanager
    def _consulta(self) -> Iterator[tuple[duckdb.DuckDBPyConnection, InfoDataset, int]]:
        """Cursor propio del archivo abierto, registrado para poder interrumpirlo al cerrar."""
        with self._estado:
            if self._con is None or self._info is None:
                raise SinDataset()
            cursor = self._con.cursor()
            info, generacion = self._info, self._generacion
            self._cursores.add(cursor)
        try:
            yield cursor, info, generacion
            with self._estado:
                cambio = self._generacion != generacion
            if cambio:
                # Terminó después de que se cerró o se abrió otro archivo: no se entrega.
                raise _cortada()
        except duckdb.InterruptException:
            raise _cortada() from None
        finally:
            with self._estado:
                self._cursores.discard(cursor)
                self._estado.notify_all()
            cursor.close()

    def info(self) -> InfoDataset:
        with self._estado:
            if self._info is None:
                raise SinDataset()
            return self._info

    def filas(
        self, desde: int, cantidad: int, orden: str | None, direccion: Direccion
    ) -> PaginaFilas:
        with self._consulta() as (cursor, info, _):
            if orden is None:
                clausula = "rowid ASC"
            else:
                if orden not in {c.nombre for c in info.columnas}:
                    raise ParametroInvalido(
                        f"No existe la columna «{orden}» en el archivo abierto."
                    )
                sentido = "DESC" if direccion == "desc" else "ASC"
                # Nulos al final en ambas direcciones; rowid desempata de forma estable.
                clausula = f"{ident(orden)} {sentido} NULLS LAST, rowid ASC"
            resultado = cursor.execute(
                f"SELECT * FROM datos ORDER BY {clausula} LIMIT ? OFFSET ?", [cantidad, desde]
            )
            nombres = [str(d[0]) for d in resultado.description]
            filas = [
                {n: normalizar(v) for n, v in zip(nombres, fila, strict=True)}
                for fila in resultado.fetchall()
            ]
            return PaginaFilas(total=info.filas, filas=filas)

    def perfil(self) -> Perfil:
        with self._estado:
            if self._info is None:
                raise SinDataset()
            if self._perfil is not None:
                return self._perfil
            futuro = self._perfil_futuro
            if futuro is None:
                futuro = self._perfil_futuro = Future()
                calcular = True
            else:
                calcular = False
        if not calcular:
            return futuro.result()
        try:
            with self._consulta() as (cursor, info, generacion):
                perfil = perfilar(cursor, info)
        except BaseException as error:
            with self._estado:
                if self._perfil_futuro is futuro:
                    self._perfil_futuro = None
            futuro.set_exception(error)
            raise
        with self._estado:
            if self._generacion == generacion:
                self._perfil = perfil
                self._perfil_futuro = None
        futuro.set_result(perfil)
        return perfil

    def grafico(self, tipo: TipoGrafico, x: str, y: str | None, agregacion: Agregacion) -> Grafico:
        with self._consulta() as (cursor, info, _):
            return graficar(cursor, info, tipo, x, y, agregacion)


def _cortada() -> SinDataset:
    return SinDataset(
        "El archivo se cerró o se abrió otro mientras se calculaba. Vuelva a intentarlo."
    )

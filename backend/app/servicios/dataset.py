"""Archivo abierto (uno a la vez) sobre DuckDB: abrir, filas, perfil y gráficos."""

# ruff: noqa: S608
# Justificación: el SQL solo incluye el nombre de columna de `orden`, validado contra las columnas
# de la tabla y citado con ident(); los números van como parámetros.

import threading
from pathlib import Path

import duckdb

from app.conectores import cargar
from app.config import Config
from app.errores import ParametroInvalido, SinDataset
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


class GestorDataset:
    """Mantiene el archivo abierto. Abrir otro cierra el anterior. Seguro entre hilos."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._con: duckdb.DuckDBPyConnection | None = None
        self._info: InfoDataset | None = None
        # El perfil no cambia mientras el archivo sigue abierto: se calcula una vez.
        self._perfil: Perfil | None = None
        vaciar_temporal(config)

    # --- abrir y cerrar ---------------------------------------------------------------------

    def abrir(self, ruta: Path, tabla: str | None) -> InfoDataset:
        with self._lock:
            self._cerrar()
            con = abrir_conexion(self.config)
            try:
                nombre_tabla = cargar.cargar(con, ruta, tabla, self.config)
                columnas = [
                    Columna(nombre=str(f[0]), tipo=tipo_contrato(str(f[1])))
                    for f in con.execute("DESCRIBE datos").fetchall()
                ]
                filas = int(con.execute("SELECT count(*) FROM datos").fetchall()[0][0])
                if not columnas:
                    raise cargar.no_se_pudo(ruta, "no tiene columnas.")
                if filas == 0:
                    raise cargar.no_se_pudo(ruta, "no tiene filas de datos.")
                bloquear(con)
            except BaseException:
                con.close()
                vaciar_temporal(self.config)
                raise
            self._con = con
            self._info = InfoDataset(
                nombre=ruta.name, tabla=nombre_tabla, filas=filas, columnas=columnas
            )
            return self._info

    def cerrar(self) -> None:
        """Cierra la conexión y vacía la carpeta temporal de DuckDB."""
        with self._lock:
            self._cerrar()

    def _cerrar(self) -> None:
        if self._con is not None:
            self._con.close()
        self._con = None
        self._info = None
        self._perfil = None
        vaciar_temporal(self.config)

    def _abierto(self) -> tuple[duckdb.DuckDBPyConnection, InfoDataset]:
        if self._con is None or self._info is None:
            raise SinDataset()
        return self._con, self._info

    # --- consultas --------------------------------------------------------------------------

    def info(self) -> InfoDataset:
        with self._lock:
            return self._abierto()[1]

    def filas(
        self, desde: int, cantidad: int, orden: str | None, direccion: Direccion
    ) -> PaginaFilas:
        with self._lock:
            con, info = self._abierto()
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
            cursor = con.execute(
                f"SELECT * FROM datos ORDER BY {clausula} LIMIT ? OFFSET ?", [cantidad, desde]
            )
            nombres = [str(d[0]) for d in cursor.description]
            filas = [
                {n: normalizar(v) for n, v in zip(nombres, fila, strict=True)}
                for fila in cursor.fetchall()
            ]
            return PaginaFilas(total=info.filas, filas=filas)

    def perfil(self) -> Perfil:
        with self._lock:
            con, info = self._abierto()
            if self._perfil is None:
                self._perfil = perfilar(con, info)
            return self._perfil

    def grafico(self, tipo: TipoGrafico, x: str, y: str | None, agregacion: Agregacion) -> Grafico:
        with self._lock:
            con, info = self._abierto()
            return graficar(con, info, tipo, x, y, agregacion)

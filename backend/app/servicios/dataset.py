"""Archivo abierto (uno a la vez) sobre DuckDB. Lo implementa la Tarea 2."""

from pathlib import Path

from app.api.esquemas import (
    Agregacion,
    Direccion,
    Grafico,
    InfoDataset,
    PaginaFilas,
    Perfil,
    TipoGrafico,
)
from app.config import Config
from app.errores import SinImplementar


class GestorDataset:
    """Mantiene el archivo abierto. Abrir otro cierra el anterior. Seguro entre hilos."""

    def __init__(self, config: Config) -> None:
        self.config = config

    def abrir(self, ruta: Path, hoja: str | None) -> InfoDataset:
        raise SinImplementar()

    def info(self) -> InfoDataset:
        raise SinImplementar()

    def filas(
        self, desde: int, cantidad: int, orden: str | None, direccion: Direccion
    ) -> PaginaFilas:
        raise SinImplementar()

    def perfil(self) -> Perfil:
        raise SinImplementar()

    def grafico(self, tipo: TipoGrafico, x: str, y: str | None, agregacion: Agregacion) -> Grafico:
        raise SinImplementar()

    def cerrar(self) -> None:
        """Cierra la conexión y vacía la carpeta temporal de DuckDB."""

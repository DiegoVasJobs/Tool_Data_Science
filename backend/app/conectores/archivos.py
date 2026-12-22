"""Listado de archivos y resolución segura de rutas (ADR 0003). Lo implementa la Tarea 1."""

from pathlib import Path

from app.api.esquemas import Archivo
from app.config import Config
from app.errores import SinImplementar


def listar(config: Config) -> list[Archivo]:
    """Archivos csv, xlsx y parquet de las carpetas permitidas, sin seguir enlaces que salgan."""
    raise SinImplementar()


def resolver(config: Config, archivo_id: str) -> Path:
    """Convierte un id de `listar` en una ruta real dentro de una carpeta permitida.

    Lanza RutaNoPermitida, ArchivoNoEncontrado o ParametroInvalido.
    """
    raise SinImplementar()

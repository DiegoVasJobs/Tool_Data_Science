"""Rutas de archivos. Contrato fijo; la lógica vive en app/conectores/."""

from fastapi import APIRouter, Query, Request

from app.conectores import archivos, cargar
from app.config import Config
from app.esquemas import Archivo, Columna, respuestas_error

router = APIRouter(prefix="/api/archivos", tags=["archivos"])
ERRORES = respuestas_error(400, 401, 403, 404, 422, 429)


def _config(request: Request) -> Config:
    config: Config = request.app.state.config
    return config


@router.get("", response_model=list[Archivo], responses=ERRORES)
def listar(request: Request) -> list[Archivo]:
    """Archivos que se pueden abrir, de las carpetas permitidas."""
    return archivos.listar(_config(request))


@router.get("/tablas", response_model=list[str], responses=ERRORES)
def tablas(request: Request, id: str = Query(min_length=1, max_length=1024)) -> list[str]:  # noqa: A002
    """Hojas de un Excel o tablas de un SQLite o DuckDB, en orden."""
    config = _config(request)
    return cargar.tablas(archivos.resolver(config, id), config)


@router.get("/columnas", response_model=list[Columna], responses=ERRORES)
def columnas(
    request: Request,
    id: str = Query(min_length=1, max_length=1024),  # noqa: A002
    tabla: str | None = Query(default=None, max_length=256),
) -> list[Columna]:
    """Columnas de un archivo (y su hoja o tabla), sin abrirlo; para elegir con qué unir."""
    config = _config(request)
    return cargar.columnas(archivos.resolver(config, id), tabla, config)

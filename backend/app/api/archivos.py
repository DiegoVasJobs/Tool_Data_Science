"""Rutas de archivos. Contrato fijo; la lógica vive en app/conectores/archivos.py y excel.py."""

from fastapi import APIRouter, Query, Request

from app.api.esquemas import Archivo, ErrorRespuesta
from app.conectores import archivos, excel
from app.config import Config

router = APIRouter(prefix="/api/archivos", tags=["archivos"])
ERRORES = {c: {"model": ErrorRespuesta} for c in (400, 401, 403, 404, 422)}


def _config(request: Request) -> Config:
    config: Config = request.app.state.config
    return config


@router.get("", response_model=list[Archivo], responses=ERRORES)
def listar(request: Request) -> list[Archivo]:
    """Archivos que se pueden abrir, de las carpetas permitidas."""
    return archivos.listar(_config(request))


@router.get("/hojas", response_model=list[str], responses=ERRORES)
def hojas(request: Request, id: str = Query(min_length=1, max_length=1024)) -> list[str]:  # noqa: A002
    """Hojas de un Excel, en orden."""
    return excel.hojas(archivos.resolver(_config(request), id))

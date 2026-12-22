"""Rutas del archivo abierto. Contrato fijo; la lógica vive en app/servicios/."""

from fastapi import APIRouter, Query, Request

from app.api.esquemas import (
    MAX_CANTIDAD_FILAS,
    AbrirDataset,
    Agregacion,
    Direccion,
    ErrorRespuesta,
    Grafico,
    InfoDataset,
    PaginaFilas,
    Perfil,
    TipoGrafico,
)
from app.conectores import archivos
from app.servicios.dataset import GestorDataset

router = APIRouter(prefix="/api/dataset", tags=["dataset"])
ERRORES = {c: {"model": ErrorRespuesta} for c in (400, 401, 403, 404, 409, 422)}


def _gestor(request: Request) -> GestorDataset:
    gestor: GestorDataset = request.app.state.gestor
    return gestor


@router.post("", response_model=InfoDataset, responses=ERRORES)
def abrir(request: Request, cuerpo: AbrirDataset) -> InfoDataset:
    """Abre un archivo de la lista (cierra el anterior)."""
    ruta = archivos.resolver(request.app.state.config, cuerpo.archivo_id)
    return _gestor(request).abrir(ruta, cuerpo.hoja)


@router.get("", response_model=InfoDataset, responses=ERRORES)
def actual(request: Request) -> InfoDataset:
    """El archivo abierto ahora."""
    return _gestor(request).info()


@router.get("/filas", response_model=PaginaFilas, responses=ERRORES)
def filas(
    request: Request,
    desde: int = Query(default=0, ge=0),
    cantidad: int = Query(default=100, ge=1, le=MAX_CANTIDAD_FILAS),
    orden: str | None = Query(default=None, max_length=256),
    direccion: Direccion = "asc",
) -> PaginaFilas:
    """Una página de filas, opcionalmente ordenada por una columna."""
    return _gestor(request).filas(desde, cantidad, orden, direccion)


@router.get("/perfil", response_model=Perfil, responses=ERRORES)
def perfil(request: Request) -> Perfil:
    """Perfil de todas las columnas."""
    return _gestor(request).perfil()


@router.get("/grafico", response_model=Grafico, responses=ERRORES)
def grafico(
    request: Request,
    tipo: TipoGrafico,
    x: str = Query(min_length=1, max_length=256),
    y: str | None = Query(default=None, max_length=256),
    agregacion: Agregacion = "conteo",
) -> Grafico:
    """Datos ya agregados para un gráfico."""
    return _gestor(request).grafico(tipo, x, y, agregacion)

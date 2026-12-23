"""Rutas de los pasos del viaje de los datos. Contrato fijo; la lógica vive en app/servicios/."""

from fastapi import APIRouter, Request

from app.errores import SinImplementar
from app.esquemas import Paso, Viaje, respuestas_error

router = APIRouter(prefix="/api/pasos", tags=["pasos"])
ERRORES = respuestas_error(400, 401, 403, 404, 409, 422)


@router.get("", response_model=Viaje, responses=ERRORES)
def viaje(request: Request) -> Viaje:
    """El origen y cada paso, con filas y columnas antes y después."""
    raise SinImplementar()


@router.post("", response_model=Viaje, responses=ERRORES)
def agregar(request: Request, paso: Paso) -> Viaje:
    """Agrega un paso al final y devuelve el viaje."""
    raise SinImplementar()


@router.delete("/ultimo", response_model=Viaje, responses=ERRORES)
def deshacer(request: Request) -> Viaje:
    """Quita el último paso (deshacer)."""
    raise SinImplementar()


@router.delete("", response_model=Viaje, responses=ERRORES)
def quitar_todos(request: Request) -> Viaje:
    """Quita todos los pasos; queda el origen."""
    raise SinImplementar()

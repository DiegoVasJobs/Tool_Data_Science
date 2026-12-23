"""Rutas de los pasos del viaje de los datos. Contrato fijo; la lógica vive en app/servicios/."""

from fastapi import APIRouter, Query, Request

from app.api.cancelable import correr_cancelable
from app.esquemas import MAX_PASOS, Paso, ScriptPython, Viaje, respuestas_error
from app.servicios.dataset import MSG_PASO_CANCELADO, GestorDataset

router = APIRouter(prefix="/api/pasos", tags=["pasos"])
ERRORES = respuestas_error(400, 401, 403, 404, 409, 422)


def _gestor(request: Request) -> GestorDataset:
    gestor: GestorDataset = request.app.state.gestor
    return gestor


@router.get("", response_model=Viaje, responses=ERRORES)
def viaje(request: Request) -> Viaje:
    """El origen y cada paso, con filas y columnas antes y después."""
    return _gestor(request).viaje()


@router.post("", response_model=Viaje, responses=ERRORES)
async def agregar(request: Request, paso: Paso) -> Viaje:
    """Agrega un paso al final y devuelve el viaje. Si el navegador cancela, el paso se corta."""
    return await correr_cancelable(
        request, _gestor(request).agregar_paso, paso, mensaje=MSG_PASO_CANCELADO
    )


@router.delete("/ultimo", response_model=Viaje, responses=ERRORES)
def deshacer(request: Request) -> Viaje:
    """Quita el último paso (deshacer)."""
    return _gestor(request).deshacer_paso()


@router.delete("", response_model=Viaje, responses=ERRORES)
def quitar_todos(request: Request) -> Viaje:
    """Quita todos los pasos; queda el origen."""
    return _gestor(request).quitar_pasos()


@router.get("/script", response_model=ScriptPython, responses=ERRORES)
def script(
    request: Request,
    paso: int | None = Query(
        default=None, ge=0, le=MAX_PASOS, description="Hasta qué paso; por defecto, el último"
    ),
) -> ScriptPython:
    """Script de Python con DuckDB que repite el viaje hasta el paso elegido."""
    return _gestor(request).script(paso)

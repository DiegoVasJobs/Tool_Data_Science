"""Exportar los datos de un paso. Contrato fijo; la lógica vive en app/servicios/."""

import asyncio
import threading

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from app.errores import Cancelada
from app.esquemas import MAX_PASOS, FormatoExportacion, respuestas_error
from app.servicios.dataset import MSG_EXPORTACION_CANCELADA, GestorDataset

SEGUNDOS_REVISAR_CLIENTE = 0.25  # cada cuánto se mira si el navegador cortó la descarga

router = APIRouter(prefix="/api/exportar", tags=["exportar"])
ERRORES = respuestas_error(400, 401, 403, 404, 409, 422, 429)
TIPOS_DE_ARCHIVO: dict[str, dict[str, object]] = {
    "text/csv": {},
    "application/vnd.apache.parquet": {},
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {},
}


@router.get(
    "",
    response_class=FileResponse,
    responses={**ERRORES, 200: {"content": TIPOS_DE_ARCHIVO, "description": "El archivo"}},
)
async def exportar(
    request: Request,
    formato: FormatoExportacion,
    paso: int | None = Query(
        default=None, ge=0, le=MAX_PASOS, description="0 es el origen; por defecto, el último"
    ),
) -> FileResponse:
    """Descarga las filas del paso elegido en CSV, Parquet o Excel.

    La escritura corre en un hilo. Si mientras tanto el navegador corta la petición (la persona
    canceló o cerró la página), se le avisa al servicio, que interrumpe la escritura y libera el
    cupo: así no queda una exportación larga ocupándolo para nadie.
    """
    gestor: GestorDataset = request.app.state.gestor
    cancelado = threading.Event()
    trabajo = asyncio.ensure_future(run_in_threadpool(gestor.exportar, formato, paso, cancelado))
    while not trabajo.done():
        if await request.is_disconnected():
            cancelado.set()
            break
        await asyncio.wait({trabajo}, timeout=SEGUNDOS_REVISAR_CLIENTE)
    archivo = await trabajo
    if cancelado.is_set():
        # Terminó justo cuando el navegador cortó: nadie lo va a recibir.
        archivo.terminar()
        raise Cancelada(MSG_EXPORTACION_CANCELADA)
    return FileResponse(
        archivo.ruta,
        media_type=archivo.tipo,
        filename=archivo.nombre,
        # Después de enviarlo se borra la carpeta y se libera el cupo.
        background=BackgroundTask(archivo.terminar),
    )

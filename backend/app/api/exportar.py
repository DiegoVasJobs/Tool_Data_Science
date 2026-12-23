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
from app.servicios.exportar import ArchivoExportado

SEGUNDOS_REVISAR_CLIENTE = 0.25  # cada cuánto se mira si el navegador cortó la descarga


def _terminar_si_hay_archivo(trabajo: "asyncio.Future[ArchivoExportado]") -> None:
    """Termina el archivo que entregó una exportación cuya ruta ya no lo va a enviar."""
    if not trabajo.cancelled() and trabajo.exception() is None:
        trabajo.result().terminar()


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
    try:
        # `asyncio.wait` no cancela `trabajo`: su resultado siempre llega y se puede terminar.
        while not trabajo.done():
            if not cancelado.is_set() and await request.is_disconnected():
                cancelado.set()
            await asyncio.wait({trabajo}, timeout=SEGUNDOS_REVISAR_CLIENTE)
    except BaseException:
        # Se canceló la ruta (por ejemplo, al cerrar el servidor) con el hilo trabajando: se le
        # pide cortar y, si igual entrega un archivo, se borra y se libera el cupo.
        cancelado.set()
        trabajo.add_done_callback(_terminar_si_hay_archivo)
        raise
    archivo = trabajo.result()
    if cancelado.is_set():
        # Terminó justo cuando el navegador cortó: nadie lo va a recibir.
        await run_in_threadpool(archivo.terminar)
        raise Cancelada(MSG_EXPORTACION_CANCELADA)
    return FileResponse(
        archivo.ruta,
        media_type=archivo.tipo,
        filename=archivo.nombre,
        # Después de enviarlo se borra la carpeta y se libera el cupo.
        background=BackgroundTask(archivo.terminar),
    )

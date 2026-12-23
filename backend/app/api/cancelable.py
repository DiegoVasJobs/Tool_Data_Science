"""Correr una función del servicio en un hilo y cortarla si el navegador cancela el pedido."""

import asyncio
import threading
from collections.abc import Callable
from typing import Any, TypeVar

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request

from app.errores import Cancelada

SEGUNDOS_REVISAR_CLIENTE = 0.25  # cada cuánto se mira si el navegador cortó el pedido

T = TypeVar("T")


async def correr_cancelable(
    request: Request,
    funcion: Callable[..., T],
    *args: Any,
    mensaje: str,
    descartar: Callable[[T], None] | None = None,
) -> T:
    """Llama `funcion(*args, cancelado=<Event>)` en un hilo.

    Si mientras tanto el navegador corta la petición, activa el `Event` para que el servicio
    interrumpa su consulta. Si la función igual termina, su resultado no se entrega: se pasa a
    `descartar` (si hay) y se responde `Cancelada(mensaje)`.
    """
    cancelado = threading.Event()
    trabajo = asyncio.ensure_future(run_in_threadpool(funcion, *args, cancelado=cancelado))
    try:
        # `asyncio.wait` no cancela `trabajo`: su resultado siempre llega y se puede descartar.
        while not trabajo.done():
            if not cancelado.is_set() and await request.is_disconnected():
                cancelado.set()
            await asyncio.wait({trabajo}, timeout=SEGUNDOS_REVISAR_CLIENTE)
    except BaseException:
        # Se canceló la ruta (por ejemplo, al cerrar el servidor) con el hilo trabajando: se le
        # pide cortar y, si igual entrega un resultado, se descarta.
        cancelado.set()
        trabajo.add_done_callback(lambda t: _descartar_si_hay_resultado(t, descartar))
        raise
    resultado = trabajo.result()
    if cancelado.is_set():
        # Terminó justo cuando el navegador cortó: nadie lo va a recibir.
        if descartar is not None:
            await run_in_threadpool(descartar, resultado)
        raise Cancelada(mensaje)
    return resultado


def _descartar_si_hay_resultado(
    trabajo: "asyncio.Future[T]", descartar: Callable[[T], None] | None
) -> None:
    if descartar is not None and not trabajo.cancelled() and trabajo.exception() is None:
        descartar(trabajo.result())

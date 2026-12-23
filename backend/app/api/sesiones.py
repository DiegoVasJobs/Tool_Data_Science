"""Rutas de las sesiones guardadas (ADR 0006). Contrato fijo; la lógica vive en app/servicios/."""

import re
import unicodedata
from urllib.parse import quote

from fastapi import APIRouter, Path, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.errores import ParametroInvalido
from app.esquemas import (
    MAX_BYTES_SESION,
    ContenidoSesion,
    GuardarSesion,
    RenombrarSesion,
    Sesion,
    SesionAbierta,
    respuestas_error,
)
from app.servicios.sesiones import GestorSesiones

router = APIRouter(prefix="/api/sesiones", tags=["sesiones"])
ERRORES = respuestas_error(400, 401, 403, 404, 409, 413, 422, 429, 502)
ID = Path(min_length=1, max_length=64, pattern=r"^[0-9a-f]+$")
MSG_MUY_GRANDE = "El archivo de sesión es demasiado grande (más de 1 MB). Elija otro archivo."
MSG_NO_ES_SESION = (
    "El archivo no es una sesión válida de Tool Data Science. "
    "Elija un archivo que se haya descargado con «Exportar»."
)


def disposicion_adjunto(nombre_archivo: str) -> str:
    """`Content-Disposition` de una sesión exportada con cualquier nombre (RFC 6266 y 5987).

    Las cabeceras solo admiten latin-1: `filename` lleva una versión ASCII y `filename*`, la
    completa en UTF-8 (los navegadores usan esta).
    """
    base = nombre_archivo.removesuffix(".sesion.json")
    ascii_ = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode("ascii")
    ascii_ = re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_).strip("._") or "sesion"
    completo = quote(nombre_archivo, safe="")
    return f"attachment; filename=\"{ascii_}.sesion.json\"; filename*=UTF-8''{completo}"


class SesionMuyGrande(ParametroInvalido):
    estado = 413


def _gestor(request: Request) -> GestorSesiones:
    gestor: GestorSesiones = request.app.state.sesiones
    return gestor


@router.get("", response_model=list[Sesion], responses=ERRORES)
def listar(request: Request) -> list[Sesion]:
    """Sesiones guardadas, la más reciente primero."""
    return _gestor(request).listar()


@router.post("", response_model=Sesion, status_code=201, responses=ERRORES)
def guardar(request: Request, cuerpo: GuardarSesion) -> Sesion:
    """Guarda lo abierto y sus pasos con un nombre."""
    return _gestor(request).guardar(cuerpo.nombre)


@router.patch("/{sesion_id}", response_model=Sesion, responses=ERRORES)
def renombrar(request: Request, cuerpo: RenombrarSesion, sesion_id: str = ID) -> Sesion:
    return _gestor(request).renombrar(sesion_id, cuerpo.nombre)


@router.delete("/{sesion_id}", status_code=204, responses=ERRORES)
def borrar(request: Request, sesion_id: str = ID) -> None:
    _gestor(request).borrar(sesion_id)


@router.get("/{sesion_id}/archivo", response_model=ContenidoSesion, responses=ERRORES)
def exportar(request: Request, sesion_id: str = ID) -> JSONResponse:
    """El archivo de la sesión, para guardarlo o llevarlo a otra computadora."""
    contenido, nombre_archivo = _gestor(request).exportar(sesion_id)
    return JSONResponse(
        contenido.model_dump(mode="json"),
        headers={"Content-Disposition": disposicion_adjunto(nombre_archivo)},
    )


@router.post(
    "/importar",
    response_model=Sesion,
    status_code=201,
    responses=ERRORES,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/ContenidoSesion"}}
            },
        }
    },
)
async def importar(request: Request) -> Sesion:
    """Agrega a la lista una sesión exportada. El cuerpo se lee por partes con tope de 1 MB."""
    partes: list[bytes] = []
    total = 0
    async for parte in request.stream():
        total += len(parte)
        if total > MAX_BYTES_SESION:
            raise SesionMuyGrande(MSG_MUY_GRANDE)
        partes.append(parte)
    try:
        contenido = ContenidoSesion.model_validate_json(b"".join(partes))
    except ValidationError:
        raise ParametroInvalido(MSG_NO_ES_SESION) from None
    return await run_in_threadpool(_gestor(request).importar, contenido)


@router.post("/{sesion_id}/abrir", response_model=SesionAbierta, responses=ERRORES)
def abrir(request: Request, sesion_id: str = ID) -> SesionAbierta:
    """Abre el origen de la sesión y le aplica sus pasos en orden (cierra lo abierto)."""
    return _gestor(request).abrir(sesion_id)

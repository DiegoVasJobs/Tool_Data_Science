"""Exportar los datos de un paso. Contrato fijo; la lógica vive en app/servicios/."""

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse

from app.errores import SinImplementar
from app.esquemas import MAX_PASOS, FormatoExportacion, respuestas_error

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
def exportar(
    request: Request,
    formato: FormatoExportacion,
    paso: int | None = Query(
        default=None, ge=0, le=MAX_PASOS, description="0 es el origen; por defecto, el último"
    ),
) -> FileResponse:
    """Descarga las filas del paso elegido en CSV, Parquet o Excel."""
    raise SinImplementar()

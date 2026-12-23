"""Rutas del archivo abierto. Contrato fijo; la lógica vive en app/servicios/."""

from fastapi import APIRouter, Query, Request

from app.api.cancelable import correr_cancelable
from app.conectores import archivos
from app.esquemas import (
    MAX_CANTIDAD_FILAS,
    MAX_PASOS,
    AbrirDataset,
    AbrirTablaBD,
    Agregacion,
    Direccion,
    Grafico,
    InfoDataset,
    OrigenArchivo,
    OrigenBD,
    PaginaFilas,
    Perfil,
    TipoGrafico,
    respuestas_error,
)
from app.servicios.conexiones import GestorConexiones
from app.servicios.dataset import MSG_CONSULTA_CANCELADA, GestorDataset

router = APIRouter(prefix="/api/dataset", tags=["dataset"])
ERRORES = respuestas_error(400, 401, 403, 404, 409, 422)
PASO = Query(
    default=None,
    ge=0,
    le=MAX_PASOS,
    description="Paso del viaje: 0 es el origen; por defecto, el último",
)
ERRORES_BD = respuestas_error(400, 401, 403, 404, 409, 422, 429, 502)


def _gestor(request: Request) -> GestorDataset:
    gestor: GestorDataset = request.app.state.gestor
    return gestor


@router.post("", response_model=InfoDataset, responses=ERRORES)
def abrir(request: Request, cuerpo: AbrirDataset) -> InfoDataset:
    """Abre un archivo de la lista (cierra el anterior)."""
    ruta = archivos.resolver(request.app.state.config, cuerpo.archivo_id)
    origen = OrigenArchivo(**cuerpo.model_dump())
    return _gestor(request).abrir(ruta, cuerpo.tabla, origen)


@router.post("/bd", response_model=InfoDataset, responses=ERRORES_BD)
def abrir_bd(request: Request, cuerpo: AbrirTablaBD) -> InfoDataset:
    """Copia una tabla de una base de datos (toda o sus primeras filas) y la abre."""
    conexiones: GestorConexiones = request.app.state.conexiones
    carga = conexiones.preparar_carga(cuerpo)
    try:
        return _gestor(request).abrir_bd(
            carga.nombre, carga.tabla, carga.cargar, carga.fuente, OrigenBD(**cuerpo.model_dump())
        )
    except BaseException:
        # Si falló antes de cargar, la función de carga no llegó a desechar el motor.
        carga.descartar()
        raise


@router.get("", response_model=InfoDataset, responses=ERRORES)
def actual(request: Request) -> InfoDataset:
    """El archivo abierto ahora."""
    return _gestor(request).info()


@router.get("/filas", response_model=PaginaFilas, responses=ERRORES)
async def filas(
    request: Request,
    desde: int = Query(default=0, ge=0),
    cantidad: int = Query(default=100, ge=1, le=MAX_CANTIDAD_FILAS),
    orden: str | None = Query(default=None, max_length=256),
    direccion: Direccion = "asc",
    paso: int | None = PASO,
) -> PaginaFilas:
    """Una página de filas, opcionalmente ordenada por una columna.

    Si el navegador cancela el pedido, se corta la consulta en curso.
    """
    return await correr_cancelable(
        request,
        _gestor(request).filas,
        desde,
        cantidad,
        orden,
        direccion,
        paso,
        mensaje=MSG_CONSULTA_CANCELADA,
    )


@router.get("/perfil", response_model=Perfil, responses=ERRORES)
async def perfil(request: Request, paso: int | None = PASO) -> Perfil:
    """Perfil de todas las columnas. Si el navegador cancela el pedido, se corta el cálculo."""
    return await correr_cancelable(
        request, _gestor(request).perfil, paso, mensaje=MSG_CONSULTA_CANCELADA
    )


@router.get("/grafico", response_model=Grafico, responses=ERRORES)
async def grafico(
    request: Request,
    tipo: TipoGrafico,
    x: str = Query(min_length=1, max_length=256),
    y: str | None = Query(default=None, max_length=256),
    agregacion: Agregacion = "conteo",
    paso: int | None = PASO,
) -> Grafico:
    """Datos ya agregados para un gráfico. Si el navegador cancela el pedido, se corta."""
    return await correr_cancelable(
        request,
        _gestor(request).grafico,
        tipo,
        x,
        y,
        agregacion,
        paso,
        mensaje=MSG_CONSULTA_CANCELADA,
    )

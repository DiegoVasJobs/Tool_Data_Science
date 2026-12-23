"""Rutas de las conexiones a bases de datos. Contrato fijo; la lógica vive en app/servicios/."""

from fastapi import APIRouter, Path, Request

from app.esquemas import Conexion, Mensaje, NuevaConexion, TablaBD, respuestas_error
from app.servicios.conexiones import GestorConexiones

router = APIRouter(prefix="/api/conexiones", tags=["conexiones"])
ERRORES = respuestas_error(400, 401, 403, 404, 422, 429, 502)
ID = Path(min_length=1, max_length=64)


def _gestor(request: Request) -> GestorConexiones:
    gestor: GestorConexiones = request.app.state.conexiones
    return gestor


@router.get("", response_model=list[Conexion], responses=ERRORES)
def listar(request: Request) -> list[Conexion]:
    """Conexiones guardadas, sin contraseñas."""
    return _gestor(request).listar()


@router.post("", response_model=Conexion, status_code=201, responses=ERRORES)
def crear(request: Request, cuerpo: NuevaConexion) -> Conexion:
    """Guarda una conexión; la contraseña va al almacén de credenciales de Windows."""
    return _gestor(request).crear(cuerpo)


@router.post("/probar", response_model=Mensaje, responses=ERRORES)
def probar(request: Request, cuerpo: NuevaConexion) -> Mensaje:
    """Prueba una conexión sin guardarla."""
    return _gestor(request).probar(cuerpo)


@router.delete("/{conexion_id}", status_code=204, responses=ERRORES)
def borrar(request: Request, conexion_id: str = ID) -> None:
    """Borra la conexión y su contraseña."""
    _gestor(request).borrar(conexion_id)


@router.get("/{conexion_id}/tablas", response_model=list[TablaBD], responses=ERRORES)
def tablas(request: Request, conexion_id: str = ID) -> list[TablaBD]:
    """Tablas y vistas de la base que la persona usuaria puede leer, por esquema."""
    return _gestor(request).tablas(conexion_id)

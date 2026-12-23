"""Rutas de las conexiones a bases de datos. Contrato fijo; la lógica vive en app/servicios/."""

from fastapi import APIRouter, Path, Request

from app.errores import SinImplementar
from app.esquemas import Conexion, Mensaje, NuevaConexion, TablaBD, respuestas_error

router = APIRouter(prefix="/api/conexiones", tags=["conexiones"])
ERRORES = respuestas_error(400, 401, 403, 404, 422, 502)
ID = Path(min_length=1, max_length=64)


@router.get("", response_model=list[Conexion], responses=ERRORES)
def listar(request: Request) -> list[Conexion]:
    """Conexiones guardadas, sin contraseñas."""
    raise SinImplementar()


@router.post("", response_model=Conexion, status_code=201, responses=ERRORES)
def crear(request: Request, cuerpo: NuevaConexion) -> Conexion:
    """Guarda una conexión; la contraseña va al almacén de credenciales de Windows."""
    raise SinImplementar()


@router.post("/probar", response_model=Mensaje, responses=ERRORES)
def probar(request: Request, cuerpo: NuevaConexion) -> Mensaje:
    """Prueba una conexión sin guardarla."""
    raise SinImplementar()


@router.delete("/{conexion_id}", status_code=204, responses=ERRORES)
def borrar(request: Request, conexion_id: str = ID) -> None:
    """Borra la conexión y su contraseña."""
    raise SinImplementar()


@router.get("/{conexion_id}/tablas", response_model=list[TablaBD], responses=ERRORES)
def tablas(request: Request, conexion_id: str = ID) -> list[TablaBD]:
    """Tablas y vistas de la base que la persona usuaria puede leer, por esquema."""
    raise SinImplementar()

"""Arma la aplicación: middlewares de seguridad, rutas de la API y la interfaz compilada."""

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import archivos, conexiones, dataset, exportar, pasos, sesiones
from app.config import Config
from app.errores import ErrorUsuario
from app.seguridad.middleware import ProteccionLocal
from app.servicios.conexiones import GestorConexiones
from app.servicios.dataset import GestorDataset
from app.servicios.sesiones import GestorSesiones

MARCA_TOKEN = "%TDS_TOKEN%"  # noqa: S105 (marca que se reemplaza, no un secreto)
SIN_INTERFAZ = (
    "<!doctype html><html lang='es'><meta charset='utf-8'><title>Tool Data Science</title>"
    "<p>Falta compilar la interfaz: ejecute <code>npm run build</code> en la carpeta "
    "<code>frontend</code> y vuelva a iniciar.</p></html>"
)

_NOMBRE_DE_CAMPO = re.compile(r"[a-z][a-z0-9_]{0,40}")
_UBICACIONES = {"body", "query", "path", "header", "cookie"}
MSG_DATO_INVALIDO = "Revise los datos enviados: alguno no es válido."


def mensaje_de_validacion(error: RequestValidationError) -> str:
    """Frase fija para un 422. Nombra el campo del contrato, nunca el valor enviado.

    El `input` de los errores de FastAPI trae el cuerpo completo (con la contraseña de una
    conexión), por eso no se usa nada de él: solo el nombre del campo, si es del contrato.
    """
    for detalle in error.errors():
        campo = detalle["loc"][-1] if detalle["loc"] else None
        if (
            isinstance(campo, str)
            and campo not in _UBICACIONES
            and _NOMBRE_DE_CAMPO.fullmatch(campo)
        ):
            return f"Revise el dato «{campo}»: no es válido."
    return MSG_DATO_INVALIDO


def crear_app(config: Config) -> FastAPI:
    gestor = GestorDataset(config)

    @asynccontextmanager
    async def ciclo(_: FastAPI) -> AsyncIterator[None]:
        yield
        gestor.cerrar()

    # Sin /docs ni /openapi.json en ejecución: el esquema se genera con `python -m app.openapi`.
    app = FastAPI(
        title="Tool Data Science",
        lifespan=ciclo,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.config = config
    app.state.gestor = gestor
    app.state.conexiones = GestorConexiones(config)
    app.state.sesiones = GestorSesiones(config, gestor, app.state.conexiones)

    @app.exception_handler(ErrorUsuario)
    async def error_usuario(_: Request, error: ErrorUsuario) -> JSONResponse:
        return JSONResponse({"detalle": error.detalle}, status_code=error.estado)

    @app.exception_handler(RequestValidationError)
    async def datos_invalidos(_: Request, error: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detalle": mensaje_de_validacion(error)}, status_code=422)

    app.include_router(archivos.router)
    app.include_router(dataset.router)
    app.include_router(conexiones.router)
    app.include_router(pasos.router)
    app.include_router(exportar.router)
    app.include_router(sesiones.router)

    indice = config.dist / "index.html"
    html = (
        indice.read_text(encoding="utf-8").replace(MARCA_TOKEN, config.token)
        if indice.exists()
        else None
    )

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def inicio() -> HTMLResponse:
        # no-store: el token cambia en cada arranque y no debe quedar en la caché.
        return HTMLResponse(html or SIN_INTERFAZ, headers={"Cache-Control": "no-store"})

    if (config.dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=config.dist / "assets"), name="assets")

    # ProteccionLocal valida Host, token y Origin, agrega las cabeceras y convierte un error no
    # controlado en un 500 genérico. Va dentro de ServerErrorMiddleware, que por eso nunca actúa.
    app.add_middleware(
        ProteccionLocal, token=config.token, origenes=config.origenes, hosts=config.hosts
    )
    return app

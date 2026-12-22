"""Arma la aplicación: middlewares de seguridad, rutas de la API y la interfaz compilada."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api import archivos, dataset
from app.config import Config
from app.errores import ErrorUsuario
from app.seguridad.middleware import ProteccionLocal
from app.servicios.dataset import GestorDataset

MARCA_TOKEN = "%TDS_TOKEN%"  # noqa: S105 (marca que se reemplaza, no un secreto)
SIN_INTERFAZ = (
    "<!doctype html><html lang='es'><meta charset='utf-8'><title>Tool Data Science</title>"
    "<p>Falta compilar la interfaz: ejecute <code>npm run build</code> en la carpeta "
    "<code>frontend</code> y vuelva a iniciar.</p></html>"
)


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

    @app.exception_handler(ErrorUsuario)
    async def error_usuario(_: Request, error: ErrorUsuario) -> JSONResponse:
        return JSONResponse({"detalle": error.detalle}, status_code=error.estado)

    app.include_router(archivos.router)
    app.include_router(dataset.router)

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

    # El último que se agrega es el más externo: primero se valida el Host, después el resto.
    app.add_middleware(ProteccionLocal, token=config.token, origenes=config.origenes)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    return app

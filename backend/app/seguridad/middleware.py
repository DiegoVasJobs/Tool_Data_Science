"""Protección del servidor local (ADR 0003, punto 6).

Middleware ASGI puro `ProteccionLocal(app, token=..., origenes=..., hosts=...)`, el más externo
de la aplicación (main.py), que
- agrega las cabeceras de seguridad y la CSP a TODAS las respuestas HTTP, también al 400 de Host,
  al 401, al 403 y al 500;
- exige que `Host` (con puerto) sea uno de `hosts` (400): protege contra DNS rebinding;
- convierte una excepción no controlada en un 500 con mensaje genérico, sin trazas ni rutas;
- en /api/*: agrega `Cache-Control: no-store` (son datos de la persona usuaria);
- en /assets/*: caché de un año (`immutable`): los nombres llevan un hash del contenido;
- en /api/*: exige la cabecera X-TDS-Token igual a `token` (401 si falta o no coincide);
- en métodos que no son GET, HEAD ni OPTIONS: exige Origin dentro de `origenes` (403);
- nunca agrega cabeceras CORS.
"""

import logging
import secrets

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

CABECERA_TOKEN = "x-tds-token"  # noqa: S105 (nombre de la cabecera, no un secreto)
LOG = logging.getLogger("tds.seguridad")
METODOS_SEGUROS = frozenset({"GET", "HEAD", "OPTIONS"})

CABECERAS_SEGURIDAD = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
        "form-action 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

SIN_TOKEN = "No se pudo validar la sesión. Recargue la página e intente de nuevo."  # noqa: S105 (mensaje, no un secreto)
HOST_NO_PERMITIDO = "Solicitud rechazada: la dirección no es la de esta herramienta."
ERROR_INESPERADO = "Ocurrió un error inesperado. Intente de nuevo; si sigue, reinicie el programa."
ORIGEN_NO_PERMITIDO = "Solicitud rechazada: no viene de esta herramienta. Recargue la página."


class ProteccionLocal:
    def __init__(
        self, app: ASGIApp, token: str, origenes: tuple[str, ...], hosts: tuple[str, ...]
    ) -> None:
        self.app = app
        self.hosts = frozenset(hosts)
        self.token = token.encode("utf-8")
        self.origenes = frozenset(origenes)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            # La herramienta no usa WebSocket: se cierra antes de que llegue a la aplicación, que
            # no validaría Host, token ni Origin.
            await receive()
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        iniciada = False
        en_api = scope["path"] == "/api" or scope["path"].startswith("/api/")
        en_assets = scope["path"].startswith("/assets/")

        async def enviar(mensaje: Message) -> None:
            nonlocal iniciada
            if mensaje["type"] == "http.response.start":
                iniciada = True
                cabeceras = MutableHeaders(scope=mensaje)
                for nombre, valor in CABECERAS_SEGURIDAD.items():
                    cabeceras[nombre] = valor
                if en_api:
                    cabeceras["Cache-Control"] = "no-store"
                elif en_assets and mensaje.get("status") == 200:
                    cabeceras["Cache-Control"] = "public, max-age=31536000, immutable"
            await send(mensaje)

        rechazo = self._rechazo(scope)
        try:
            if rechazo is not None:
                await rechazo(scope, receive, enviar)
            else:
                await self.app(scope, receive, enviar)
        except Exception as error:
            # Solo el tipo del error: ni trazas ni rutas ni datos salen en el log ni al cliente.
            LOG.error("Error no controlado: %s", type(error).__name__)
            if iniciada:
                raise
            respuesta = JSONResponse({"detalle": ERROR_INESPERADO}, status_code=500)
            await respuesta(scope, receive, enviar)

    def _rechazo(self, scope: Scope) -> JSONResponse | None:
        cabeceras = Headers(scope=scope)
        ruta: str = scope["path"]
        if cabeceras.get("host", "").lower() not in self.hosts:
            return JSONResponse({"detalle": HOST_NO_PERMITIDO}, status_code=400)
        if (ruta == "/api" or ruta.startswith("/api/")) and not self._token_valido(scope):
            return JSONResponse({"detalle": SIN_TOKEN}, status_code=401)
        if scope["method"] not in METODOS_SEGUROS and cabeceras.get("origin") not in self.origenes:
            return JSONResponse({"detalle": ORIGEN_NO_PERMITIDO}, status_code=403)
        return None

    def _token_valido(self, scope: Scope) -> bool:
        for nombre, valor in scope["headers"]:
            if nombre == CABECERA_TOKEN.encode("latin-1"):
                return secrets.compare_digest(valor, self.token)
        return False

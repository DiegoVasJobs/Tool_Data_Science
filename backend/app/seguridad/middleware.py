"""Protección del servidor local (ADR 0003, punto 6).

Middleware ASGI puro `ProteccionLocal(app, token=..., origenes=...)` que
- agrega las cabeceras de seguridad y la CSP a todas las respuestas HTTP que pasan por él;
- en /api/*: exige la cabecera X-TDS-Token igual a `token` (401 si falta o no coincide);
- en métodos que no son GET, HEAD ni OPTIONS: exige Origin dentro de `origenes` (403);
- nunca agrega cabeceras CORS.
El Host lo valida TrustedHostMiddleware, que se agrega en app/main.py por fuera de este:
su respuesta 400 se genera antes de llegar aquí y por eso no lleva estas cabeceras.
"""

import secrets

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

CABECERA_TOKEN = "x-tds-token"  # noqa: S105 (nombre de la cabecera, no un secreto)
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
}

SIN_TOKEN = "No se pudo validar la sesión. Recargue la página e intente de nuevo."  # noqa: S105 (mensaje, no un secreto)
ORIGEN_NO_PERMITIDO = "Solicitud rechazada: no viene de esta herramienta. Recargue la página."


class ProteccionLocal:
    def __init__(self, app: ASGIApp, token: str, origenes: tuple[str, ...]) -> None:
        self.app = app
        self.token = token.encode("utf-8")
        self.origenes = frozenset(origenes)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def enviar(mensaje: Message) -> None:
            if mensaje["type"] == "http.response.start":
                cabeceras = MutableHeaders(scope=mensaje)
                for nombre, valor in CABECERAS_SEGURIDAD.items():
                    cabeceras[nombre] = valor
            await send(mensaje)

        rechazo = self._rechazo(scope)
        if rechazo is not None:
            await rechazo(scope, receive, enviar)
            return
        await self.app(scope, receive, enviar)

    def _rechazo(self, scope: Scope) -> JSONResponse | None:
        cabeceras = Headers(scope=scope)
        ruta: str = scope["path"]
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

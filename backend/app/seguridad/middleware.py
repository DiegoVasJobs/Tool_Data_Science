"""Protección del servidor local (ADR 0003, punto 6). Lo implementa la Tarea 1.

Contrato: middleware ASGI puro `ProteccionLocal(app, token=..., origenes=...)` que
- agrega las cabeceras de seguridad y la CSP a TODAS las respuestas;
- en /api/*: exige la cabecera X-TDS-Token igual a `token` (401 si falta o no coincide);
- en métodos que no son GET/HEAD: exige Origin dentro de `origenes` (403);
- nunca agrega cabeceras CORS.
El Host lo valida TrustedHostMiddleware, que se agrega en app/main.py por fuera de este.
"""

from starlette.types import ASGIApp, Receive, Scope, Send

CABECERA_TOKEN = "x-tds-token"  # noqa: S105 (nombre de la cabecera, no un secreto)


class ProteccionLocal:
    def __init__(self, app: ASGIApp, token: str, origenes: tuple[str, ...]) -> None:
        self.app = app
        self.token = token
        self.origenes = origenes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.app(scope, receive, send)

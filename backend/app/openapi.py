"""Imprime el esquema OpenAPI de la API para generar los tipos del frontend (npm run tipos)."""

import json
import sys
import tempfile
from pathlib import Path

from fastapi.openapi.utils import get_openapi

from app.config import Config
from app.main import crear_app


def main() -> None:
    with tempfile.TemporaryDirectory() as carpeta:
        config = Config(
            carpetas=(Path(carpeta),), carpeta_temporal=Path(carpeta) / "tmp", dist=Path(carpeta)
        )
        app = crear_app(config)
        esquema = get_openapi(title=app.title, version="0.1.0", routes=app.routes)
    # En Windows la salida estándar escribiría CRLF; el repositorio usa LF.
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[union-attr]
    print(json.dumps(esquema, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

"""Inicia la herramienta: `uv run python -m app [--puerto 8765] [--datos RUTA]`."""

import argparse
from pathlib import Path

import uvicorn

from app.config import HOST, PUERTO, cargar_config
from app.main import crear_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Tool Data Science (solo en este equipo)")
    parser.add_argument("--puerto", type=int, default=PUERTO)
    parser.add_argument(
        "--datos", type=Path, default=None, help="carpeta de datos (por defecto datos/)"
    )
    args = parser.parse_args()
    config = cargar_config(args.datos, args.puerto)
    print(f"Tool Data Science en http://{HOST}:{config.puerto}")
    uvicorn.run(crear_app(config), host=HOST, port=config.puerto, log_level="warning")


if __name__ == "__main__":
    main()

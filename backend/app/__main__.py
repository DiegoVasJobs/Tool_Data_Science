"""Inicia la herramienta: `uv run python -m app [--puerto 8765] [--datos RUTA]`."""

import argparse
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from app.config import HOST, PUERTO, cargar_config
from app.main import crear_app


def _abrir_al_arrancar(servidor: uvicorn.Server, puerto: int) -> None:
    """Espera a que el servidor acepte conexiones y entonces abre el navegador."""
    for _ in range(100):
        if servidor.started:
            webbrowser.open(f"http://{HOST}:{puerto}")
            return
        if servidor.should_exit:
            return
        time.sleep(0.1)


def main() -> None:
    parser = argparse.ArgumentParser(description="Tool Data Science (solo en este equipo)")
    parser.add_argument("--puerto", type=int, default=PUERTO)
    parser.add_argument(
        "--datos", type=Path, default=None, help="carpeta de datos (por defecto datos/)"
    )
    parser.add_argument(
        "--abrir", action="store_true", help="abre el navegador al iniciar (por defecto, no)"
    )
    args = parser.parse_args()
    try:
        config = cargar_config(args.datos, args.puerto)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    print(f"Tool Data Science en http://{HOST}:{config.puerto}")
    servidor = uvicorn.Server(
        uvicorn.Config(crear_app(config), host=HOST, port=config.puerto, log_level="warning")
    )
    if args.abrir:
        threading.Thread(target=_abrir_al_arrancar, args=(servidor, config.puerto)).start()
    servidor.run()


if __name__ == "__main__":
    main()

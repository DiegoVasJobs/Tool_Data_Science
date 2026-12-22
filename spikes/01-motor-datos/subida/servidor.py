"""Servidor del spike: compara subir un archivo desde el navegador con abrirlo por ruta.

Solo escucha en 127.0.0.1. No es el backend definitivo.

NO REUTILIZAR este código en la herramienta: es solo para medir. `/subir` y `/subir-crudo`
no tienen límite de tamaño, y ningún endpoint valida `Host`, `Origin` ni un token, así que
otra página abierta en el navegador podría llamarlos. Ver ADR 0003 y la auditoría del PR.
"""

import argparse
import time
import uuid
from pathlib import Path, PurePosixPath, PureWindowsPath

import uvicorn
from fastapi import FastAPI, HTTPException, Request, UploadFile

BLOQUE = 1024 * 1024  # 1 MiB
HOST = "127.0.0.1"


def _es_absoluta(ruta: str) -> bool:
    """Detecta rutas absolutas de Windows (C:\\, \\\\servidor\\, C:x) y de POSIX (/etc)."""
    ruta_win = PureWindowsPath(ruta)
    return bool(ruta_win.anchor) or PurePosixPath(ruta).is_absolute()


def crear_app(carpeta_permitida: Path, carpeta_temporal: Path) -> FastAPI:
    raiz = carpeta_permitida.resolve()
    temporal = carpeta_temporal.resolve()
    app = FastAPI()

    @app.post("/subir")
    def subir(archivo: UploadFile) -> dict[str, float | int]:
        # Starlette ya guardó el contenido en un SpooledTemporaryFile (memoria hasta 1 MiB,
        # luego un archivo en la carpeta temporal del sistema). Aquí se copia una vez más.
        destino = temporal / uuid.uuid4().hex
        inicio = time.perf_counter()
        total = 0
        try:
            with destino.open("wb") as salida:
                while bloque := archivo.file.read(BLOQUE):
                    salida.write(bloque)
                    total += len(bloque)
            return {"bytes": total, "segundos_servidor": time.perf_counter() - inicio}
        finally:
            destino.unlink(missing_ok=True)

    @app.post("/subir-crudo")
    async def subir_crudo(request: Request) -> dict[str, float | int]:
        destino = temporal / uuid.uuid4().hex
        inicio = time.perf_counter()
        total = 0
        try:
            with destino.open("wb") as salida:
                async for bloque in request.stream():
                    salida.write(bloque)
                    total += len(bloque)
            return {"bytes": total, "segundos_servidor": time.perf_counter() - inicio}
        finally:
            destino.unlink(missing_ok=True)

    @app.get("/abrir")
    def abrir(ruta: str) -> dict[str, float | int]:
        if not ruta or "\x00" in ruta or _es_absoluta(ruta):
            raise HTTPException(status_code=400, detail="Ruta no válida.")
        try:
            # resolve() sigue enlaces simbólicos y junctions antes de comparar.
            destino = (raiz / ruta).resolve()
        except (OSError, ValueError):
            raise HTTPException(status_code=400, detail="Ruta no válida.") from None
        if not destino.is_relative_to(raiz):
            raise HTTPException(status_code=403, detail="Ruta fuera de la carpeta permitida.")
        if not destino.is_file():
            raise HTTPException(status_code=404, detail="Archivo no encontrado.")
        inicio = time.perf_counter()
        total = 0
        with destino.open("rb") as entrada:
            while bloque := entrada.read(BLOQUE):
                total += len(bloque)
        return {"bytes": total, "segundos_lectura": time.perf_counter() - inicio}

    return app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--puerto", type=int, default=8765)
    parser.add_argument("--permitida", type=Path, required=True)
    parser.add_argument("--temporal", type=Path, required=True)
    args = parser.parse_args()
    args.temporal.mkdir(parents=True, exist_ok=True)
    uvicorn.run(
        crear_app(args.permitida, args.temporal), host=HOST, port=args.puerto, log_level="warning"
    )


if __name__ == "__main__":
    main()

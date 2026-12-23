"""Mide subida multipart, subida cruda y apertura por ruta contra un servidor local.

Uso: uv run python -m subida.medir_subida [--solo-100mb]
"""

import argparse
import json
import os
import socket
import statistics
import subprocess  # noqa: S404 (se lanza solo el servidor del propio spike)
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx2 as httpx  # sucesor de httpx (mismo autor y API)
import psutil

RAIZ = Path(__file__).resolve().parent.parent
CARPETA_ARCHIVOS = RAIZ / "archivos" / "subida"
SALIDA = RAIZ / "resultados" / "subida.json"
BLOQUE = 1024 * 1024
TAMANOS = {"100mb": 100 * BLOQUE, "1gb": 1024 * BLOQUE}
REPETICIONES = 3


def crear_archivo(ruta: Path, tamano: int) -> None:
    if ruta.exists() and ruta.stat().st_size == tamano:
        return
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("wb") as salida:
        restante = tamano
        while restante:
            n = min(BLOQUE, restante)
            salida.write(os.urandom(n))
            restante -= n


def puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def bloques(ruta: Path) -> Iterator[bytes]:
    with ruta.open("rb") as f:
        while bloque := f.read(BLOQUE):
            yield bloque


def subir_multipart(cliente: httpx.Client, url: str, ruta: Path) -> httpx.Response:
    with ruta.open("rb") as f:
        return cliente.post(url + "/subir", files={"archivo": (ruta.name, f)})


def esperar_servidor(url: str) -> None:
    for _ in range(100):
        try:
            httpx.get(url + "/abrir", params={"ruta": "x"}, timeout=1)
            return
        except httpx.TransportError:
            time.sleep(0.1)
    raise RuntimeError("El servidor no arrancó.")


def medir(modo: str, ruta: Path, temporal: Path) -> dict[str, float | int]:
    """Lanza un servidor nuevo (para separar la memoria pico) y repite la operación."""
    puerto = puerto_libre()
    url = f"http://127.0.0.1:{puerto}"
    cmd = [
        sys.executable,
        "-m",
        "subida.servidor",
        "--puerto",
        str(puerto),
        "--permitida",
        str(ruta.parent),
        "--temporal",
        str(temporal),
    ]
    proceso = subprocess.Popen(cmd, cwd=RAIZ)  # noqa: S603
    try:
        esperar_servidor(url)
        acciones: dict[str, Callable[[httpx.Client], httpx.Response]] = {
            "multipart": lambda c: subir_multipart(c, url, ruta),
            "crudo": lambda c: c.post(url + "/subir-crudo", content=bloques(ruta)),
            "ruta": lambda c: c.get(url + "/abrir", params={"ruta": ruta.name}),
        }
        total, servidor = [], []
        with httpx.Client(timeout=3600) as cliente:
            for _ in range(REPETICIONES):
                inicio = time.perf_counter()
                r = acciones[modo](cliente)
                total.append(time.perf_counter() - inicio)
                r.raise_for_status()
                datos = r.json()
                assert datos["bytes"] == ruta.stat().st_size
                servidor.append(datos.get("segundos_servidor", datos.get("segundos_lectura")))
        # En Windows el python del venv es un lanzador que crea el proceso real como hijo.
        raiz_proc = psutil.Process(proceso.pid)
        pico = max(
            p.memory_info().peak_wset  # type: ignore[attr-defined]
            for p in [raiz_proc, *raiz_proc.children(recursive=True)]
        )
        return {
            "segundos_cliente": statistics.median(total),
            "segundos_servidor": statistics.median(servidor),
            "memoria_pico_mb": round(pico / BLOQUE, 1),
        }
    finally:
        proceso.terminate()
        proceso.wait(timeout=10)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--solo-100mb", action="store_true")
    args = parser.parse_args()
    tamanos = {"100mb": TAMANOS["100mb"]} if args.solo_100mb else TAMANOS
    resultados: dict[str, dict[str, dict[str, float | int]]] = {}
    # Starlette guarda el multipart de más de 1 MiB en la carpeta temporal del sistema: se
    # comparan sus entradas antes y después para comprobar que no queda ninguna copia.
    temp_sistema = Path(tempfile.gettempdir())
    antes_sistema = {p.name for p in temp_sistema.iterdir()}
    with tempfile.TemporaryDirectory(prefix="spike_subida_") as temporal:
        for nombre, tamano in tamanos.items():
            ruta = CARPETA_ARCHIVOS / f"prueba_{nombre}.bin"
            crear_archivo(ruta, tamano)
            resultados[nombre] = {
                m: medir(m, ruta, Path(temporal)) for m in ("multipart", "crudo", "ruta")
            }
        sobrantes = [p.name for p in Path(temporal).iterdir()]
    # Solo cuenta lo que apareció durante la medición; otros programas también usan esa carpeta.
    nuevos_sistema = sorted({p.name for p in temp_sistema.iterdir()} - antes_sistema)
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    SALIDA.write_text(
        json.dumps(
            {
                "mediana_de": REPETICIONES,
                "sobrantes_temporal": sobrantes,
                # Solo la cantidad: los nombres pueden ser de otros programas; el JSON se versiona.
                "entradas_nuevas_temp_sistema": len(nuevos_sistema),
                **resultados,
            },
            indent=2,
        )
    )
    print(f"{'tamaño':8}{'modo':11}{'cliente s':>11}{'servidor s':>12}{'pico MB':>10}")
    for nombre, modos in resultados.items():
        for modo, v in modos.items():
            print(
                f"{nombre:8}{modo:11}{v['segundos_cliente']:11.2f}"
                f"{v['segundos_servidor']:12.2f}{v['memoria_pico_mb']:10.1f}"
            )
    print("Sobrantes en carpeta temporal:", sobrantes or "ninguno")
    print("Entradas nuevas en la carpeta temporal del sistema:", nuevos_sistema or "ninguna")


if __name__ == "__main__":
    main()

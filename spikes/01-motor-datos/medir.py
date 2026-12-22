"""Mide tiempo y memoria pico de cada motor en un subproceso aislado por caso.

Uso:
    uv run medir.py --filas 100000 --repeticiones 3
    uv run medir.py --resumen resultados/resultados.json
"""

import argparse
import importlib
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import psutil

RAIZ = Path(__file__).resolve().parent
ARCHIVOS = RAIZ / "archivos"
FORMATOS = ("csv", "parquet", "xlsx")
OPERACIONES = ("filas", "perfil", "pagina", "agrupar", "muestra")
MOTORES = (
    "pandas_c",
    "pandas_arrow",
    "polars_lazy",
    "polars_memoria",
    "duckdb_archivo",
    "duckdb_tabla",
)
VARIABLE_PRUEBAS = "MEDIR_PERMITIR_INTERNAS"
INTERVALO_S = 0.2
MB = 1024 * 1024


# --------------------------------------------------------------------------- subproceso


def _memoria_mb(pico: bool) -> float:
    """Memoria del proceso actual. En Windows, el pico es `peak_wset`."""
    info = psutil.Process().memory_info()
    if sys.platform == "win32":
        return float(info.peak_wset if pico else info.rss) / MB
    if pico:
        import resource

        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # KB en Linux
    return float(info.rss) / MB


def _operacion_interna(operacion: str) -> None:
    """Operaciones falsas para probar los límites. Solo se aceptan si la prueba lo permite."""
    nombre, _, valor = operacion.partition(":")
    if nombre == "_dormir":
        time.sleep(float(valor))
    elif nombre == "_consumir_memoria":
        reservado = b"\x01" * (int(valor) * MB)  # escribe todas las páginas
        time.sleep(5)
        del reservado
    else:
        raise ValueError(f"Operación interna desconocida: {nombre}")


def _hijo(motor: str, ruta: Path, operacion: str) -> None:
    if operacion.startswith("_"):
        if os.environ.get(VARIABLE_PRUEBAS) != "1":
            raise SystemExit(f"Operación interna no permitida: {operacion}")
        base = _memoria_mb(pico=True)
        inicio = time.perf_counter()
        _operacion_interna(operacion)
        segundos_abrir, segundos_operacion = 0.0, time.perf_counter() - inicio
    else:
        # Se importa solo este motor: los otros no deben aportar memoria.
        modulo = importlib.import_module(f"motores.{motor}")
        base = _memoria_mb(pico=True)
        inicio = time.perf_counter()
        datos = modulo.abrir(ruta)
        segundos_abrir = time.perf_counter() - inicio
        llamadas = {
            "filas": lambda: modulo.filas(datos),
            "perfil": lambda: modulo.perfil(datos),
            "pagina": lambda: modulo.pagina(datos, 0, 100),
            "agrupar": lambda: modulo.agrupar(datos),
            "muestra": lambda: modulo.muestra(datos, 10_000, 42),
        }
        inicio = time.perf_counter()
        llamadas[operacion]()
        segundos_operacion = time.perf_counter() - inicio
    print(
        json.dumps(
            {
                "segundos_abrir": segundos_abrir,
                "segundos_operacion": segundos_operacion,
                "memoria_base_mb": base,
                "memoria_pico_mb": _memoria_mb(pico=True),
            }
        )
    )


# --------------------------------------------------------------------------- padre


def _arbol(proceso: psutil.Process) -> list[psutil.Process]:
    """El proceso y todos sus descendientes. En Windows, `python.exe` del entorno virtual es un
    lanzador y el intérprete real es su hijo: hay que medir y matar el árbol completo."""
    try:
        return [proceso, *proceso.children(recursive=True)]
    except psutil.NoSuchProcess:
        return []


def _memoria_arbol_mb(proceso: psutil.Process) -> tuple[float, set[int]]:
    """Mayor memoria (rss) entre el proceso y sus descendientes, y los pids vistos."""
    mayor, pids = 0.0, set()
    for p in _arbol(proceso):
        pids.add(p.pid)
        try:
            mayor = max(mayor, p.memory_info().rss / MB)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return mayor, pids


def _matar_arbol(proceso: psutil.Process) -> None:
    procesos = _arbol(proceso)
    for p in reversed(procesos):  # primero los hijos, al final el lanzador
        try:
            p.kill()
        except psutil.NoSuchProcess:
            pass
    psutil.wait_procs(procesos, timeout=10)


def correr_proceso(
    comando: list[str],
    limite_mb: float,
    limite_s: float,
    entorno: dict[str, str] | None = None,
    pids_vistos: set[int] | None = None,
) -> dict[str, Any]:
    """Ejecuta `comando` vigilando memoria (todo el árbol) y tiempo. Devuelve el resultado."""
    resultado: dict[str, Any] = {"salida": "", "error": "", "motivo": None, "pico_vigilado_mb": 0.0}
    with (
        tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as sal,
        tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as err,
    ):
        # El comando lo arma `correr_caso` con sys.executable y datos propios; no viene de afuera.
        hijo = subprocess.Popen(comando, stdout=sal, stderr=err, env=entorno)  # noqa: S603
        proceso = psutil.Process(hijo.pid)
        inicio = time.monotonic()
        while hijo.poll() is None:
            memoria, pids = _memoria_arbol_mb(proceso)
            resultado["pico_vigilado_mb"] = max(resultado["pico_vigilado_mb"], memoria)
            if pids_vistos is not None:
                pids_vistos |= pids
            if memoria > limite_mb:
                resultado["motivo"] = f"memoria: superó {limite_mb:.0f} MB"
            elif time.monotonic() - inicio > limite_s:
                resultado["motivo"] = f"tiempo: superó {limite_s:.0f} s"
            if resultado["motivo"]:
                _matar_arbol(proceso)
                break
            time.sleep(INTERVALO_S)
        hijo.wait()
        sal.seek(0)
        err.seek(0)
        resultado["salida"] = sal.read()
        resultado["error"] = err.read().strip()[-500:]
        resultado["codigo"] = hijo.returncode
    return resultado


def correr_caso(
    motor: str,
    formato: str,
    filas: int,
    operacion: str,
    repeticion: int,
    limite_mb: float = 6000,
    limite_s: float = 600,
    ruta: Path | None = None,
    entorno: dict[str, str] | None = None,
    pids_vistos: set[int] | None = None,
) -> dict[str, Any]:
    """Corre un caso en un subproceso nuevo y devuelve la fila de resultados."""
    ruta = ruta or ARCHIVOS / f"datos_{filas}.{formato}"
    fila: dict[str, Any] = {
        "motor": motor,
        "formato": formato,
        "filas": filas,
        "operacion": operacion,
        "repeticion": repeticion,
        "segundos_abrir": None,
        "segundos_operacion": None,
        "memoria_base_mb": None,
        "memoria_pico_mb": None,
        "completo": False,
        "motivo": None,
    }
    comando = [sys.executable, str(Path(__file__).resolve()), "--hijo", motor, str(ruta), operacion]
    r = correr_proceso(comando, limite_mb, limite_s, entorno, pids_vistos)
    if r["motivo"]:
        fila["motivo"] = r["motivo"]
        fila["memoria_pico_mb"] = r["pico_vigilado_mb"]
        return fila
    try:
        if r["codigo"] != 0:
            raise ValueError(f"código de salida {r['codigo']}")
        medidas = json.loads(r["salida"].strip().splitlines()[-1])
    except (ValueError, IndexError):
        ultima = r["error"].splitlines()[-1] if r["error"] else "sin detalle"
        fila["motivo"] = f"error: {ultima}"
        return fila
    fila.update(medidas)
    fila["completo"] = True
    return fila


def _guardar(filas: list[dict[str, Any]], salida: Path) -> None:
    """Escritura incremental: se reemplaza el archivo completo tras cada caso."""
    salida.parent.mkdir(parents=True, exist_ok=True)
    temporal = salida.with_suffix(".tmp")
    temporal.write_text(json.dumps(filas, indent=1), encoding="utf-8")
    temporal.replace(salida)


def _tamanos_existentes() -> list[int]:
    tamanos = {
        int(p.stem.removeprefix("datos_"))
        for formato in FORMATOS
        for p in ARCHIVOS.glob(f"datos_*.{formato}")
        if p.stem.removeprefix("datos_").isdigit()
    }
    return sorted(tamanos)


def medir(args: argparse.Namespace) -> None:
    tamanos = _tamanos_existentes() if args.todo else args.filas
    filas_resultado: list[dict[str, Any]] = []
    for filas in tamanos:
        for formato in args.formatos:
            ruta = ARCHIVOS / f"datos_{filas}.{formato}"
            if not ruta.exists():
                print(f"AVISO: falta {ruta.name}; se salta (no se genera).", file=sys.stderr)
                continue
            for motor in args.motores:
                for operacion in args.operaciones:
                    for repeticion in range(1, args.repeticiones + 1):
                        fila = correr_caso(
                            motor,
                            formato,
                            filas,
                            operacion,
                            repeticion,
                            args.limite_mb,
                            args.limite_s,
                        )
                        filas_resultado.append(fila)
                        _guardar(filas_resultado, args.salida)
                        estado = "ok" if fila["completo"] else f"NO COMPLETO ({fila['motivo']})"
                        print(f"{motor} {formato} {filas} {operacion} #{repeticion}: {estado}")
    print(f"Resultados en {args.salida}")


# --------------------------------------------------------------------------- resumen


def _celda(casos: list[dict[str, Any]]) -> str:
    completos = [c for c in casos if c["completo"]]
    if not completos:
        return f"no completó ({casos[0]['motivo']})" if casos else "-"
    segundos = statistics.median(c["segundos_abrir"] + c["segundos_operacion"] for c in completos)
    pico = statistics.median(c["memoria_pico_mb"] for c in completos)
    return f"{segundos:.2f} s / {pico:.0f} MB"


def resumen(ruta: Path) -> str:
    """Tablas Markdown (mediana por caso), una por operación."""
    filas_json: list[dict[str, Any]] = json.loads(ruta.read_text(encoding="utf-8"))
    casos: dict[tuple[str, str, int, str], list[dict[str, Any]]] = defaultdict(list)
    for f in filas_json:
        casos[(f["operacion"], f["motor"], f["formato"], f["filas"])].append(f)
    salida = []
    for operacion in OPERACIONES:
        columnas = sorted(
            {(f, n) for (o, _, f, n) in casos if o == operacion},
            key=lambda c: (c[1], FORMATOS.index(c[0])),
        )
        if not columnas:
            continue
        salida.append(f"### {operacion}: abrir + operación (s) / pico (MB)\n")
        salida.append(
            "| motor | " + " | ".join(f"{f} {n:,}".replace(",", ".") for f, n in columnas) + " |"
        )
        salida.append("|---|" + "---|" * len(columnas))
        for motor in MOTORES:
            celdas = [_celda(casos.get((operacion, motor, f, n), [])) for f, n in columnas]
            salida.append(f"| {motor} | " + " | ".join(celdas) + " |")
        salida.append("")
    return "\n".join(salida)


# --------------------------------------------------------------------------- entrada


def main() -> None:
    if len(sys.argv) >= 5 and sys.argv[1] == "--hijo":
        _hijo(sys.argv[2], Path(sys.argv[3]), sys.argv[4])
        return
    parser = argparse.ArgumentParser(description="Mide los motores de datos del spike 01.")
    parser.add_argument("--filas", type=int, nargs="+", default=[100_000])
    parser.add_argument("--formatos", nargs="+", choices=FORMATOS, default=list(FORMATOS))
    parser.add_argument("--motores", nargs="+", choices=MOTORES, default=list(MOTORES))
    parser.add_argument("--operaciones", nargs="+", choices=OPERACIONES, default=list(OPERACIONES))
    parser.add_argument("--repeticiones", type=int, default=3)
    parser.add_argument("--todo", action="store_true", help="todos los tamaños con archivo")
    parser.add_argument("--limite-mb", type=float, default=6000)
    parser.add_argument("--limite-s", type=float, default=600)
    parser.add_argument("--salida", type=Path, default=RAIZ / "resultados" / "resultados.json")
    parser.add_argument("--resumen", type=Path, help="imprime las tablas de un JSON y termina")
    args = parser.parse_args()
    if args.resumen:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        print(resumen(args.resumen))
    else:
        medir(args)


if __name__ == "__main__":
    main()

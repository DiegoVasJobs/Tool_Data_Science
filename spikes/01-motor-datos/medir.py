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
    elif nombre == "_consumir_memoria":  # "_consumir_memoria:MB" o "_consumir_memoria:MB:segundos"
        megas, _, espera = valor.partition(":")
        reservado = b"\x01" * (int(megas) * MB)  # escribe todas las páginas
        time.sleep(float(espera or 5))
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
        except (psutil.NoSuchProcess, psutil.AccessDenied):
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
        try:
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
                    break
                time.sleep(INTERVALO_S)
        finally:
            # También con Ctrl+C o una excepción: un hijo vivo falsearía las mediciones siguientes.
            if hijo.poll() is None:
                _matar_arbol(proceso)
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
        "limite_mb": limite_mb,
        "duckdb_memoria": os.environ.get("MEDIR_DUCKDB_MEMORIA", "4GB (valor por defecto)"),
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
        # Solo el tipo de error: el mensaje puede traer rutas y el JSON se versiona en público.
        # El detalle completo queda en la consola de quien mide.
        print(f"Error en {motor} {formato} {filas} {operacion}: {ultima}", file=sys.stderr)
        fila["motivo"] = f"error: {ultima.split(':', 1)[0].strip()}"
        return fila
    fila.update(medidas)
    # El vigilante muestrea cada INTERVALO_S y puede no ver un pico breve; el pico real lo
    # informa el hijo, así que el límite se aplica también sobre ese valor.
    if fila["memoria_pico_mb"] > limite_mb:
        fila["motivo"] = (
            f"memoria: el pico ({fila['memoria_pico_mb']:.0f} MB) superó {limite_mb:.0f} MB"
        )
        return fila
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


def _clave(f: dict[str, Any]) -> tuple[str, str, int, str]:
    return (f["motor"], f["formato"], f["filas"], f["operacion"])


def medir(args: argparse.Namespace) -> None:
    tamanos = _tamanos_existentes() if args.todo else args.filas
    filas_resultado: list[dict[str, Any]] = []
    if args.reemplazar and args.salida.exists():
        # Conserva lo ya medido y quita solo los casos que se van a volver a medir.
        nuevos = {
            (m, f, n, o)
            for m in args.motores
            for f in args.formatos
            for n in tamanos
            for o in args.operaciones
        }
        anteriores = json.loads(args.salida.read_text(encoding="utf-8"))
        filas_resultado = [f for f in anteriores if _clave(f) not in nuevos]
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


def _completo(caso: dict[str, Any], limite_mb: float) -> bool:
    """Completo = terminó y su pico no pasó el límite. Las filas medidas antes de que
    correr_caso aplicara la regla del pico no traen `limite_mb`: se usa el del resumen."""
    limite = caso.get("limite_mb", limite_mb)
    return bool(caso["completo"]) and caso["memoria_pico_mb"] <= limite


def _celda(casos: list[dict[str, Any]], parte: str, limite_mb: float) -> str:
    """Mediana de los casos completos. `parte`: total (abrir + operación), operacion o abrir."""
    completos = [c for c in casos if _completo(c, limite_mb)]
    if not completos:
        if not casos:
            return "-"
        motivo = casos[0]["motivo"] or f"memoria: el pico superó {limite_mb:.0f} MB"
        return f"no completó ({motivo})"
    tiempo = {
        "total": lambda c: c["segundos_abrir"] + c["segundos_operacion"],
        "operacion": lambda c: c["segundos_operacion"],
        "abrir": lambda c: c["segundos_abrir"],
    }[parte]
    segundos = statistics.median(tiempo(c) for c in completos)
    if parte == "abrir":
        texto = f"{segundos:.2f} s"
    else:
        pico = statistics.median(c["memoria_pico_mb"] for c in completos)
        texto = f"{segundos:.2f} s / {pico:.0f} MB"
    if len(completos) < len(casos):
        texto += f" ({len(completos)}/{len(casos)} completas)"
    return texto


def _tabla(
    titulo: str,
    casos: dict[tuple[str, str, int, str], list[dict[str, Any]]],
    operaciones: tuple[str, ...],
    parte: str,
    limite_mb: float,
) -> list[str]:
    columnas = sorted(
        {(f, n) for (_, f, n, o) in casos if o in operaciones},
        key=lambda c: (c[1], FORMATOS.index(c[0])),
    )
    if not columnas:
        return []
    lineas = [f"### {titulo}\n"]
    lineas.append(
        "| motor | " + " | ".join(f"{f} {n:,}".replace(",", ".") for f, n in columnas) + " |"
    )
    lineas.append("|---|" + "---|" * len(columnas))
    for motor in MOTORES:
        celdas = [
            _celda(
                [c for o in operaciones for c in casos.get((motor, f, n, o), [])], parte, limite_mb
            )
            for f, n in columnas
        ]
        lineas.append(f"| {motor} | " + " | ".join(celdas) + " |")
    return [*lineas, ""]


def resumen(ruta: Path, limite_mb: float = 2000) -> str:
    """Tablas Markdown con la mediana por caso: abrir, y por operación el total y la operación."""
    filas_json: list[dict[str, Any]] = json.loads(ruta.read_text(encoding="utf-8"))
    casos: dict[tuple[str, str, int, str], list[dict[str, Any]]] = defaultdict(list)
    for f in filas_json:
        casos[_clave(f)].append(f)
    salida = [f"Un caso cuenta como completo si terminó y su pico no pasó {limite_mb:.0f} MB.\n"]
    salida += _tabla(
        "abrir (s), mediana de las 5 operaciones", casos, OPERACIONES, "abrir", limite_mb
    )
    for operacion in OPERACIONES:
        salida += _tabla(
            f"{operacion}: solo la operación (s) / pico (MB)",
            casos,
            (operacion,),
            "operacion",
            limite_mb,
        )
        salida += _tabla(
            f"{operacion}: abrir + operación (s) / pico (MB)",
            casos,
            (operacion,),
            "total",
            limite_mb,
        )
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
    parser.add_argument(
        "--reemplazar",
        action="store_true",
        help="conserva el JSON de --salida y reemplaza solo los casos que se vuelven a medir",
    )
    args = parser.parse_args()
    if args.resumen:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        print(resumen(args.resumen, args.limite_mb))
    else:
        medir(args)


if __name__ == "__main__":
    main()

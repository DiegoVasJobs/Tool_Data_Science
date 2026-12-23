"""Maneja los contenedores de bases de datos de prueba (docker/compose.bd-pruebas.yml).

Uso, desde backend/:
    uv run python ../scripts/bd_pruebas.py arriba    # sube y espera a que estén sanos
    uv run python ../scripts/bd_pruebas.py pruebas   # corre `pytest -m bd` (acepta más argumentos)
    uv run python ../scripts/bd_pruebas.py abajo     # baja los contenedores y borra sus volúmenes
    uv run python ../scripts/bd_pruebas.py e2e       # sube solo PostgreSQL y corre `npm run e2e`
                                                     # (más argumentos; antes `npm run build`)

La contraseña (TDS_PRUEBA_CONTRASENA) nunca se imprime ni se escribe en un archivo:
- `pruebas` sin la variable definida: genera una al azar, sube los contenedores, corre las pruebas
  y los baja siempre al terminar (ciclo completo).
- Con la variable definida en el entorno (por ejemplo para `arriba` y luego `pruebas` por separado):
  se usa esa, y `pruebas` no baja los contenedores; hay que usar `abajo`.
- `arriba` necesita la variable definida, porque si no la contraseña se perdería al terminar.
  Para generar una: python -c "import secrets; print('Aa1-' + secrets.token_urlsafe(18))"
- `e2e` hace el ciclo completo con solo PostgreSQL (o usa la variable si ya está definida, sin
  bajarlo). Las semillas las carga frontend/tests/e2e/global-setup.ts.
"""

import os
import secrets
import shutil
import string
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
COMPOSE = RAIZ / "docker" / "compose.bd-pruebas.yml"
BACKEND = RAIZ / "backend"
FRONTEND = RAIZ / "frontend"
VARIABLE = "TDS_PRUEBA_CONTRASENA"
# Sin caracteres que Compose, el shell o una URL interpreten ($ ; ' " % @ : /).
_ALFABETO = string.ascii_letters + string.digits + "-_"


def generar_contrasena(largo: int = 24) -> str:
    """Cumple la complejidad de SQL Server: mayúscula, minúscula, número y símbolo."""
    while True:
        texto = "".join(secrets.choice(_ALFABETO) for _ in range(largo))
        if (
            any(c.isupper() for c in texto)
            and any(c.islower() for c in texto)
            and any(c.isdigit() for c in texto)
            and any(c in "-_" for c in texto)
        ):
            return texto


def _compose(entorno: dict[str, str], *args: str) -> int:
    orden = ["docker", "compose", "-f", str(COMPOSE), *args]
    return subprocess.run(orden, env=entorno, check=False).returncode  # noqa: S603


def _entorno(contrasena: str) -> dict[str, str]:
    return {**os.environ, VARIABLE: contrasena}


def arriba(contrasena: str, servicios: tuple[str, ...] = ()) -> int:
    entorno = _entorno(contrasena)
    codigo = _compose(entorno, "up", "-d", "--wait", "--wait-timeout", "600", *servicios)
    _compose(entorno, "ps")
    return codigo


def abajo(contrasena: str) -> int:
    return _compose(_entorno(contrasena), "down", "-v", "--remove-orphans")


def pruebas(contrasena: str, extra: list[str], bajar: bool) -> int:
    try:
        codigo = arriba(contrasena)
        if codigo != 0:
            print("No se pudieron levantar los contenedores.", file=sys.stderr)
            return codigo
        orden = [sys.executable, "-m", "pytest", "-m", "bd", "-v", *extra]
        return subprocess.run(  # noqa: S603
            orden, cwd=BACKEND, env=_entorno(contrasena), check=False
        ).returncode
    finally:
        if bajar:
            abajo(contrasena)


def e2e(contrasena: str, extra: list[str], bajar: bool) -> int:
    npm = shutil.which("npm")
    if npm is None:
        print("No se encontró npm.", file=sys.stderr)
        return 2
    if not (FRONTEND / "dist" / "index.html").exists():
        print("Falta el build: corra `npm run build` en frontend/ primero.", file=sys.stderr)
        return 2
    try:
        codigo = arriba(contrasena, ("postgres",))
        if codigo != 0:
            print("No se pudo levantar PostgreSQL.", file=sys.stderr)
            return codigo
        orden = [npm, "run", "e2e", *(["--", *extra] if extra else [])]
        return subprocess.run(  # noqa: S603
            orden, cwd=FRONTEND, env=_entorno(contrasena), check=False
        ).returncode
    finally:
        if bajar:
            abajo(contrasena)


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("arriba", "pruebas", "abajo", "e2e"):
        print(__doc__)
        return 2
    modo, extra = argv[0], argv[1:]
    definida = os.environ.get(VARIABLE)
    if modo == "arriba":
        if not definida:
            print(f"Defina {VARIABLE} antes de usar `arriba` (vea el uso).", file=sys.stderr)
            return 2
        return arriba(definida)
    if modo == "abajo":
        return abajo(definida or generar_contrasena())  # Compose pide la variable aunque baje
    if modo == "e2e":
        return e2e(definida or generar_contrasena(), extra, bajar=not definida)
    return pruebas(definida or generar_contrasena(), extra, bajar=not definida)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

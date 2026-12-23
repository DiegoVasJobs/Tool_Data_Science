"""El hook `.githooks/pre-commit` bloquea lo que no se debe versionar (en un repo temporal)."""

import shutil
import subprocess
from pathlib import Path

import pytest

from app.config import RAIZ_REPO

HOOK = RAIZ_REPO / ".githooks" / "pre-commit"
BASH = shutil.which("bash")
GIT = shutil.which("git")

pytestmark = pytest.mark.skipif(BASH is None or GIT is None, reason="hace falta bash y git")


def _correr_hook(repo: Path, archivos: dict[str, bytes]) -> subprocess.CompletedProcess[str]:
    assert GIT is not None and BASH is not None
    subprocess.run([GIT, "init", "-q", str(repo)], check=True)
    for nombre, contenido in archivos.items():
        ruta = repo / nombre
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(contenido)
        # -f: el .gitignore del proyecto no está en este repositorio, pero así se simula forzarlo.
        subprocess.run([GIT, "-C", str(repo), "add", "-f", nombre], check=True)
    return subprocess.run(
        [BASH, str(HOOK)], cwd=repo, capture_output=True, text=True, encoding="utf-8", check=False
    )


@pytest.mark.parametrize(
    "nombre",
    [
        "CREDENCIALES.md",
        "credenciales.md",
        "datos/real.csv",
        "Datos/real.csv",
        "privado/patrones.txt",
        ".env",
        "informe.Csv",
        "libro.XLSM",
        "base.SQLite3",
        "eventos.Ndjson",
    ],
)
def test_bloquea_archivos_prohibidos_sin_importar_mayusculas(tmp_path: Path, nombre: str) -> None:
    resultado = _correr_hook(tmp_path, {nombre: b"a,b\n1,2\n"})
    assert resultado.returncode == 1
    assert f"BLOQUEADO: {nombre}" in resultado.stdout


def test_bloquea_un_json_de_mas_de_1_mb_y_deja_pasar_uno_chico(tmp_path: Path) -> None:
    grande = b"[" + b",".join([b"1"] * 600_000) + b"]"
    resultado = _correr_hook(tmp_path, {"grande.json": grande, "config.json": b"{}"})
    assert resultado.returncode == 1
    assert "BLOQUEADO: grande.json" in resultado.stdout
    assert "config.json" not in resultado.stdout


def test_deja_pasar_codigo_y_datos_ficticios_permitidos(tmp_path: Path) -> None:
    resultado = _correr_hook(
        tmp_path, {"app/modulo.py": b"x = 1\n", "datos_ejemplo/ventas.csv": b"a\n1\n"}
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr

"""El hook `.githooks/pre-commit` bloquea lo que no se debe versionar (en un repo temporal)."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from app.config import RAIZ_REPO

HOOK = RAIZ_REPO / ".githooks" / "pre-commit"
BASH = shutil.which("bash")
GIT = shutil.which("git")

pytestmark = pytest.mark.skipif(BASH is None or GIT is None, reason="hace falta bash y git")


def _correr_hook(
    repo: Path,
    archivos: dict[str, bytes],
    patrones: str | None = None,
    entorno: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """`patrones`: contenido de privado/patrones-nombres.txt (local, sin agregar al índice)."""
    assert GIT is not None and BASH is not None
    subprocess.run([GIT, "init", "-q", str(repo)], check=True)
    if patrones is not None:
        (repo / "privado").mkdir()
        (repo / "privado" / "patrones-nombres.txt").write_text(patrones, encoding="utf-8")
    for nombre, contenido in archivos.items():
        ruta = repo / nombre
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(contenido)
        # -f: el .gitignore del proyecto no está en este repositorio, pero así se simula forzarlo.
        subprocess.run([GIT, "-C", str(repo), "add", "-f", nombre], check=True)
    # timeout: un hook colgado debe fallar la prueba, no dejarla esperando (E-022). La salida va a
    # archivos y no a tuberías: un proceso nieto colgado mantendría abierta la tubería y la espera
    # no terminaría nunca, aunque se corte el proceso del hook.
    salida, errores = repo / "salida.txt", repo / "errores.txt"
    with salida.open("wb") as out, errores.open("wb") as err:
        codigo = subprocess.run(
            [BASH, str(HOOK)],
            cwd=repo,
            stdout=out,
            stderr=err,
            check=False,
            timeout=60,
            env=entorno,
        ).returncode
    return subprocess.CompletedProcess(
        [BASH, str(HOOK)],
        codigo,
        salida.read_text(encoding="utf-8"),
        errores.read_text(encoding="utf-8"),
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


# Bytes de una sola línea agregada. Con «<<<», bash de Git para Windows se colgaba cuando el texto
# medía entre 65.536 y unos 66.000 bytes (medido); se prueban esa ventana y tamaños mayores.
@pytest.mark.parametrize("largo", [65_534, 65_540, 65_600, 65_900, 70_000, 600_000])
def test_no_se_cuelga_con_mucho_contenido_agregado_y_lo_revisa_entero(
    tmp_path: Path, largo: int
) -> None:
    """E-022: el hook leía el contenido agregado con «<<<» y se colgaba con ciertos tamaños."""
    relleno = b"a" * largo + b"\n"
    patron = "NombreInventadoXq9\n"
    sin_secreto = _correr_hook(tmp_path / "a", {"app/grande.txt": relleno}, patron)
    assert sin_secreto.returncode == 0, sin_secreto.stdout + sin_secreto.stderr
    # Una clave o un nombre al final del contenido grande también se encuentran.
    clave = b"clave = 'AKIA" + b"ABCDEFGHIJKLMNOP" + b"'\n"
    con_secreto = _correr_hook(tmp_path / "b", {"app/grande.txt": relleno + clave}, patron)
    assert con_secreto.returncode == 1
    assert "forma de clave secreta" in con_secreto.stdout
    con_nombre = _correr_hook(
        tmp_path / "c", {"app/grande.txt": relleno + b"x = 'NombreInventadoXq9'\n"}, patron
    )
    assert con_nombre.returncode == 1
    assert "nombre real" in con_nombre.stdout


# S-2 (auditoría): Git escribe los nombres con letras no ASCII entre comillas y en octal
# ("datos/a\303\261o.csv") salvo que se use core.quotepath=false, y los patrones no coincidían.
@pytest.mark.parametrize(
    "nombre",
    [
        "datos/año.csv",
        "Datos/Ñandú/real.txt",
        "informe_ñandú.csv",
        "libro_café.XLSX",
        "imágenes/foto_ñ.png",
        "privado/clave_ñ.txt",
    ],
)
def test_bloquea_nombres_con_letras_no_ascii(tmp_path: Path, nombre: str) -> None:
    resultado = _correr_hook(tmp_path, {nombre: b"a,b\n1,2\n"})
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert f"BLOQUEADO: {nombre}" in resultado.stdout


def test_un_json_grande_con_nombre_no_ascii_se_bloquea(tmp_path: Path) -> None:
    grande = b"[" + b",".join([b"1"] * 600_000) + b"]"
    resultado = _correr_hook(tmp_path, {"configuración/año.json": grande})
    assert resultado.returncode == 1
    assert "BLOQUEADO: configuración/año.json" in resultado.stdout


def test_deja_pasar_nombres_no_ascii_permitidos(tmp_path: Path) -> None:
    resultado = _correr_hook(
        tmp_path, {"app/módulo_ñ.py": b"x = 1\n", "datos_ejemplo/año.csv": b"a\n1\n"}
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr


# S-3 (auditoría): el filtro que quitaba el encabezado «+++» del diff también descartaba una línea
# agregada cuyo texto empieza con «++».
def test_encuentra_una_clave_en_una_linea_que_empieza_con_dos_mas(tmp_path: Path) -> None:
    clave = b"AKIA" + b"ABCDEFGHIJKLMNOP"
    resultado = _correr_hook(tmp_path, {"app/c.txt": b"++" + clave + b"\n"})
    assert resultado.returncode == 1
    assert "forma de clave secreta" in resultado.stdout


def test_los_encabezados_del_diff_no_se_revisan_como_contenido(tmp_path: Path) -> None:
    # El nombre del archivo aparece en el encabezado «+++ b/...»: no es contenido agregado.
    # Partido en dos para que el propio hook no lo bloquee al versionar esta prueba.
    nombre = "app/AKIA" + "ABCDEFGHIJKLMNOP.txt"
    resultado = _correr_hook(tmp_path, {nombre: b"x = 1\n"})
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr


def test_el_hook_borra_su_archivo_temporal_al_terminar(tmp_path: Path) -> None:
    temporal = tmp_path / "tmp_hook"
    temporal.mkdir()
    entorno = {**os.environ, "TMPDIR": str(temporal), "TMP": str(temporal), "TEMP": str(temporal)}
    resultado = _correr_hook(tmp_path / "r", {"app/x.py": b"x = 1\n"}, entorno=entorno)
    assert resultado.returncode == 0
    assert list(temporal.iterdir()) == []

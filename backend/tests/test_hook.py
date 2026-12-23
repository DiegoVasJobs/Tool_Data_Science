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


# --- N-2: nombres con mayúsculas y tildes (grep -i no pliega letras no ASCII en Git Bash) ------


@pytest.mark.parametrize(
    "texto",
    [
        "x = 'Ñandú Pérez'",  # igual al patrón
        "x = 'ÑANDÚ PÉREZ'",  # mayúsculas con tilde
        "x = 'nandu perez'",  # sin tildes
        "x = 'NANDU PEREZ'",  # mayúsculas sin tildes
        "x = 'ñandú pérez'",  # minúsculas con tilde
    ],
)
def test_encuentra_un_nombre_sin_importar_mayusculas_ni_tildes(tmp_path: Path, texto: str) -> None:
    resultado = _correr_hook(
        tmp_path, {"app/n.py": (texto + "\n").encode()}, patrones="Ñandú Pérez\n"
    )
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert "nombre real" in resultado.stdout


@pytest.mark.parametrize("texto", ["x = 'GARCÍA'", "x = 'GARCIA'", "x = 'garcía'", "x = 'García'"])
def test_encuentra_un_nombre_con_tilde_escrito_de_otra_forma(tmp_path: Path, texto: str) -> None:
    resultado = _correr_hook(tmp_path, {"app/n.py": (texto + "\n").encode()}, patrones="García\n")
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert "nombre real" in resultado.stdout


def test_un_nombre_distinto_no_se_bloquea(tmp_path: Path) -> None:
    resultado = _correr_hook(
        tmp_path, {"app/n.py": b"x = 'Garza Perea'\n"}, patrones="García\nÑandú Pérez\n"
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr


def test_los_patrones_con_escapes_de_regex_no_cambian_al_plegar(tmp_path: Path) -> None:
    # «\D» (no dígito) no debe volverse «\d» (dígito) al pasar a minúsculas.
    patrones = "cliente\\D\n"
    sin = _correr_hook(tmp_path / "a", {"app/n.py": b"x = 'cliente7'\n"}, patrones=patrones)
    assert sin.returncode == 0, sin.stdout + sin.stderr
    con = _correr_hook(tmp_path / "b", {"app/n.py": b"x = 'cliente_'\n"}, patrones=patrones)
    assert con.returncode == 1


def test_un_patron_invalido_cancela_el_commit(tmp_path: Path) -> None:
    resultado = _correr_hook(tmp_path, {"app/n.py": b"x = 1\n"}, patrones="abc(\n")
    assert resultado.returncode == 1
    assert "BLOQUEADO" in resultado.stdout and "patrón" in resultado.stdout


def _sin_python(tmp_path: Path) -> dict[str, str]:
    """Entorno con una carpeta de atajos `python3`, `python` y `py` que fallan: simula un equipo
    sin Python 3. El resto de las herramientas (bash, git, grep, awk) siguen en el PATH."""
    atajos = tmp_path / "atajos"
    atajos.mkdir()
    for nombre in ("python3", "python", "py"):
        (atajos / nombre).write_text(
            "#!/usr/bin/env bash\nexit 127\n", encoding="utf-8", newline="\n"
        )
        (atajos / nombre).chmod(0o755)
    return {**os.environ, "PATH": f"{atajos}{os.pathsep}{os.environ['PATH']}"}


def test_sin_python_el_hook_falla_cerrado_si_hay_patrones(tmp_path: Path) -> None:
    resultado = _correr_hook(
        tmp_path / "r", {"app/n.py": b"x = 1\n"}, "Nombre\n", entorno=_sin_python(tmp_path)
    )
    assert resultado.returncode == 1
    assert "BLOQUEADO" in resultado.stdout and "Python" in resultado.stdout


# --- N-3: el temporal de nombres no se confunde con los patrones ------------------------------


def test_con_patrones_no_queda_ningun_temporal_ni_se_borra_un_archivo_de_trabajo(
    tmp_path: Path,
) -> None:
    temporal = tmp_path / "tmp_hook"
    temporal.mkdir()
    entorno = {**os.environ, "TMPDIR": str(temporal), "TMP": str(temporal), "TEMP": str(temporal)}
    # El archivo de trabajo se llama igual que el patrón: antes, el «trap» borraba «$lista», que
    # contenía el texto del patrón, y no los temporales.
    resultado = _correr_hook(
        tmp_path / "r",
        {"NombreInventadoXq9": b"x = 1\n"},
        patrones="NombreInventadoXq9\n",
        entorno=entorno,
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert list(temporal.iterdir()) == []
    assert (tmp_path / "r" / "NombreInventadoXq9").is_file()


# --- N-4: una señal de terminar corta el hook ------------------------------------------------


def test_una_senal_de_terminar_corta_el_hook_con_error(tmp_path: Path) -> None:
    """Un `python3` de prueba le manda TERM al hook mientras revisa los nombres. Antes, el «trap»
    solo borraba los temporales y el hook seguía hasta salir con 0 sin haber revisado."""
    atajos = tmp_path / "atajos"
    atajos.mkdir()
    atajo = atajos / "python3"
    atajo.write_text(
        "#!/usr/bin/env bash\n"
        'case "$*" in *version_info*) exit 0 ;; esac\n'
        # Sube por los procesos padre hasta el bash del hook (entre medio puede estar «timeout»)
        # y le manda TERM a él.
        "pid=$PPID\n"
        "for _ in 1 2 3 4; do\n"
        '  if tr "\\0" " " < "/proc/$pid/cmdline" 2> /dev/null | grep -q pre-commit; then\n'
        '    kill -TERM "$pid"; break\n'
        "  fi\n"
        # Padre: /proc/PID/ppid en Git para Windows; en Linux ese archivo no existe y el dato es el
        # cuarto campo de /proc/PID/stat.
        '  pid=$(cat "/proc/$pid/ppid" 2> /dev/null \\\n'
        "    || awk '{print $4}' \"/proc/$pid/stat\") || break\n"
        "done\n"
        "exit 0\n",
        encoding="utf-8",
        newline="\n",
    )
    atajo.chmod(0o755)
    entorno = {**os.environ, "PATH": f"{atajos}{os.pathsep}{os.environ['PATH']}"}
    resultado = _correr_hook(
        tmp_path / "r", {"app/n.py": b"x = 1\n"}, patrones="Nombre\n", entorno=entorno
    )
    assert resultado.returncode != 0, resultado.stdout + resultado.stderr


# --- S-9 a S-11 (tercera pasada de seguridad) ------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "patron"),
    [
        # Una sola barra invertida en el archivo (como en «C:\Users\García»); con dos barras el
        # hook anterior ya lo bloqueaba.
        ("ruta = r'C:\\Users\\García\\f'", "García"),  # ruta de Windows
        ("ruta = r'base\\ÑANDÚ'", "Ñandú"),
        ("ruta = r'dir\\Perez'", "perez"),  # también sin tildes
        ('{"nota": "linea\\nGarcía"}', "García"),  # JSON con un escape
    ],
)
def test_un_nombre_precedido_por_una_barra_invertida_se_bloquea(
    tmp_path: Path, texto: str, patron: str
) -> None:
    """S-9: los escapes de regex se respetan solo en los patrones, nunca en el texto revisado."""
    resultado = _correr_hook(tmp_path, {"app/n.py": (texto + "\n").encode()}, patron + "\n")
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert "nombre real" in resultado.stdout


def test_las_lineas_de_comentario_del_archivo_de_patrones_se_ignoran(tmp_path: Path) -> None:
    patrones = "# Nombres reales, uno por línea\nGarcía\n"
    comentario = _correr_hook(tmp_path / "a", {"app/n.py": b"x = 'Nombres reales'\n"}, patrones)
    assert comentario.returncode == 0, comentario.stdout + comentario.stderr
    nombre = _correr_hook(tmp_path / "b", {"app/n.py": "x = 'García'\n".encode()}, patrones)
    assert nombre.returncode == 1


@pytest.mark.skipif(shutil.which("timeout") is None, reason="hace falta el comando timeout")
def test_un_patron_con_retroceso_catastrofico_no_cuelga_el_commit(tmp_path: Path) -> None:
    """S-10: «(a+)+$» contra muchas «a» seguidas de otro carácter tarda minutos; el hook lo corta a
    los 30 s y cancela el commit (nunca lo deja pasar)."""
    texto = b"x = '" + b"a" * 40 + b"!'\n"
    resultado = _correr_hook(tmp_path, {"app/n.py": texto}, "(a+)+$\n")
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert "no se pudo revisar" in resultado.stdout


def test_no_usa_un_python_que_este_dentro_del_repositorio(tmp_path: Path) -> None:
    """S-11: con «.» en el PATH, un «python» del propio repositorio no debe ejecutarse."""
    repo = tmp_path / "r"
    repo.mkdir()
    for nombre in ("python3", "python", "py"):
        falso = repo / nombre
        falso.write_text(
            "#!/usr/bin/env bash\necho ejecutado > hook_engannado.txt\nexit 0\n",
            encoding="utf-8",
            newline="\n",
        )
        falso.chmod(0o755)
    entorno = {**os.environ, "PATH": f".{os.pathsep}{os.environ['PATH']}"}
    resultado = _correr_hook(repo, {"app/n.py": "x = 'García'\n".encode()}, "García\n", entorno)
    assert not (repo / "hook_engannado.txt").exists()
    # Con el Python real del sistema la revisión se hace y encuentra el nombre.
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr


# S-3 y S-4 (auditoría completa): secretos y carpetas locales en subcarpetas, y claves por nombre.
# Los nombres son solo datos de la prueba: no son archivos de este repositorio.
@pytest.mark.parametrize(
    "nombre",
    [
        "backend/.env.local",
        "frontend/.env.production",
        "backend/.env",
        "docs/CREDENCIALES.md",
        "a/privado/x.txt",
        "backend/datos/x.txt",
        "clave.pem",
        "sub/certificado.PFX",
        "sub/clave.key",
        "almacen.p12",
        "id_rsa",
        "sub/id_rsa.pub",
        ".tds/conexiones.json",
        "datos_ejemplo/.tds/conexiones.json",
        "backend/datos_ejemplo/.tds/conexiones.json",
        ".tmp_duckdb_exportar/x.txt",
        "datos_ejemplo/.tmp_duckdb_exportar/x.txt",
        "datos_ejemplo/.tmp_duckdb_desechable/x.txt",
    ],
)
def test_bloquea_secretos_y_carpetas_locales_en_subcarpetas(tmp_path: Path, nombre: str) -> None:
    resultado = _correr_hook(tmp_path, {nombre: b"x\n"})
    assert resultado.returncode == 1, resultado.stdout + resultado.stderr
    assert f"BLOQUEADO: {nombre}" in resultado.stdout


@pytest.mark.parametrize(
    "nombre",
    [
        "frontend/.env.example",
        "backend/app/datos_utiles.py",
        "backend/privado_no.py",
        "docs/llaves.md",
        "datos_ejemplo/README.txt",
    ],
)
def test_deja_pasar_nombres_parecidos_pero_permitidos(tmp_path: Path, nombre: str) -> None:
    resultado = _correr_hook(tmp_path, {nombre: b"x = 1\n"})
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr


@pytest.mark.parametrize(
    "nombre",
    [
        "datos_ejemplo/.tds/conexiones.json",
        ".tds/conexiones.json",
        "datos_ejemplo/.tmp_duckdb_exportar/x",
        "datos_ejemplo/.tmp_duckdb_desechable/x",
        "datos_ejemplo/.tmp_duckdb/x",
    ],
)
def test_el_gitignore_ignora_lo_local_aunque_este_en_datos_ejemplo(
    tmp_path: Path, nombre: str
) -> None:
    """S-4: `!datos_ejemplo/**` re-incluía estas carpetas; las reglas del final las ignoran."""
    assert GIT is not None
    subprocess.run([GIT, "init", "-q", str(tmp_path)], check=True)
    shutil.copy(RAIZ_REPO / ".gitignore", tmp_path / ".gitignore")
    resultado = subprocess.run(  # noqa: S603
        [GIT, "-C", str(tmp_path), "check-ignore", "-q", nombre], check=False, timeout=30
    )
    assert resultado.returncode == 0, f"{nombre} no está ignorado"

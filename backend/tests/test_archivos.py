"""Listado y resolución segura de archivos."""

import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.conectores import archivos
from app.config import Config
from app.errores import ArchivoNoEncontrado, ParametroInvalido, RutaNoPermitida
from tests.conftest import TOKEN_PRUEBA


@pytest.fixture
def fuera(tmp_path: Path) -> Path:
    """Carpeta hermana de `datos`, fuera de las carpetas permitidas, con un archivo real."""
    carpeta = tmp_path / "fuera"
    carpeta.mkdir()
    (carpeta / "fuera.csv").write_text("a\n1\n", encoding="utf-8")
    (tmp_path / "fuera.csv").write_text("a\n1\n", encoding="utf-8")
    return carpeta


def _crear(base: Path, *relativas: str) -> None:
    for r in relativas:
        ruta = base / r
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(b"a\n1\n")


def test_listar_solo_formatos_permitidos(config_prueba: Config, carpeta_datos: Path) -> None:
    _crear(
        carpeta_datos,
        "b.csv", "A.CSV", "x.xlsx", "p.parquet", "sub/z.csv", "nota.txt", "sin_ext",
        ".oculto.csv", ".tmp_duckdb/t.parquet", ".git/c.csv", "~$libro.xlsx", "sub/.o/q.csv",
    )  # fmt: skip
    lista = archivos.listar(config_prueba)
    assert [a.id for a in lista] == [
        "0/A.CSV", "0/b.csv", "0/p.parquet", "0/sub/z.csv", "0/x.xlsx",
    ]  # fmt: skip
    por_id = {a.id: a for a in lista}
    assert por_id["0/A.CSV"].formato == "csv"
    assert por_id["0/sub/z.csv"].nombre == "z.csv"
    assert por_id["0/sub/z.csv"].carpeta == carpeta_datos.name
    assert por_id["0/x.xlsx"].tamano_bytes == 4


def test_listar_dos_carpetas(config_prueba: Config, carpeta_datos: Path, tmp_path: Path) -> None:
    otra = tmp_path / "otra"
    otra.mkdir()
    _crear(carpeta_datos, "a.csv")
    _crear(otra, "b.csv")
    config = Config(
        carpetas=(carpeta_datos.resolve(), otra.resolve()),
        carpeta_temporal=config_prueba.carpeta_temporal,
        dist=config_prueba.dist,
        token=TOKEN_PRUEBA,
    )
    lista = archivos.listar(config)
    assert [(a.id, a.carpeta) for a in lista] == [("0/a.csv", "datos"), ("1/b.csv", "otra")]
    assert archivos.resolver(config, "1/b.csv") == (otra / "b.csv").resolve()


# --- enlaces ---------------------------------------------------------------------------------


def _enlace_archivo(enlace: Path, destino: Path) -> None:
    try:
        enlace.symlink_to(destino)
    except OSError as e:
        pytest.skip(f"No se pueden crear enlaces simbólicos sin permisos: {e}")


def _enlace_carpeta(enlace: Path, destino: Path) -> None:
    try:
        enlace.symlink_to(destino, target_is_directory=True)
    except OSError as e:
        pytest.skip(f"No se pueden crear enlaces simbólicos sin permisos: {e}")


def test_symlink_de_archivo_hacia_fuera(
    config_prueba: Config, carpeta_datos: Path, fuera: Path
) -> None:
    _enlace_archivo(carpeta_datos / "enlace.csv", fuera / "fuera.csv")
    assert archivos.listar(config_prueba) == []
    with pytest.raises(RutaNoPermitida):
        archivos.resolver(config_prueba, "0/enlace.csv")


def test_symlink_de_carpeta_hacia_fuera(
    config_prueba: Config, carpeta_datos: Path, fuera: Path
) -> None:
    _enlace_carpeta(carpeta_datos / "enlace", fuera)
    assert archivos.listar(config_prueba) == []
    with pytest.raises(RutaNoPermitida):
        archivos.resolver(config_prueba, "0/enlace/fuera.csv")


@pytest.mark.skipif(sys.platform != "win32", reason="Las junctions solo existen en Windows")
def test_junction_hacia_fuera(config_prueba: Config, carpeta_datos: Path, fuera: Path) -> None:
    enlace = carpeta_datos / "junction"
    r = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(enlace), str(fuera)],
        capture_output=True,
        text=True,
        check=False,
    )
    if r.returncode != 0:
        pytest.skip(f"No se pudo crear la junction: {r.stderr or r.stdout}")
    assert archivos.listar(config_prueba) == []
    with pytest.raises(RutaNoPermitida):
        archivos.resolver(config_prueba, "0/junction/fuera.csv")


def test_symlink_interno_si_se_acepta(config_prueba: Config, carpeta_datos: Path) -> None:
    _crear(carpeta_datos, "real/a.csv")
    _enlace_carpeta(carpeta_datos / "alias", carpeta_datos / "real")
    ids = [a.id for a in archivos.listar(config_prueba)]
    assert "0/real/a.csv" in ids


# --- resolver --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("archivo_id", "error"),
    [
        ("9/a.csv", ParametroInvalido),
        ("x/a.csv", ParametroInvalido),
        ("-1/a.csv", ParametroInvalido),
        ("a.csv", ParametroInvalido),
        ("", ParametroInvalido),
        ("0/", ParametroInvalido),
        ("0/a\x00.csv", ParametroInvalido),
        ("0/C:\\Windows\\win.ini", ParametroInvalido),
        ("0/C:x.csv", ParametroInvalido),
        ("0//etc/passwd", ParametroInvalido),
        ("0/\\\\servidor\\x.csv", ParametroInvalido),
        ("0/\\x.csv", ParametroInvalido),
        ("0/sub//a.csv", ParametroInvalido),
        ("0/../fuera.csv", RutaNoPermitida),
        ("0/..\\fuera.csv", RutaNoPermitida),
        ("0/sub/../../fuera.csv", RutaNoPermitida),
        ("0/a.csv:flujo", RutaNoPermitida),
        ("0/a.csv.", RutaNoPermitida),
        ("0/a.csv ", RutaNoPermitida),
        ("0/./a.csv", RutaNoPermitida),
        ("0/.tmp_duckdb/t.csv", RutaNoPermitida),
        ("0/~$libro.xlsx", RutaNoPermitida),  # `listar` los oculta: tampoco se pueden abrir
        ("0/sub/~$b.csv", RutaNoPermitida),
        ("0/nada.csv", ArchivoNoEncontrado),
        ("0/sub", ArchivoNoEncontrado),
        ("0/nota.txt", ParametroInvalido),
    ],
)
def test_resolver_rechaza(
    config_prueba: Config,
    carpeta_datos: Path,
    fuera: Path,
    archivo_id: str,
    error: type[Exception],
) -> None:
    _crear(
        carpeta_datos, "a.csv", "sub/b.csv", "nota.txt", ".tmp_duckdb/t.csv", "~$libro.xlsx",
        "sub/~$b.csv",
    )  # fmt: skip
    with pytest.raises(error) as info:
        archivos.resolver(config_prueba, archivo_id)
    mensaje = str(info.value)
    assert str(carpeta_datos) not in mensaje
    assert str(fuera) not in mensaje


def test_resolver_acepta_los_ids_de_listar(config_prueba: Config, carpeta_datos: Path) -> None:
    _crear(carpeta_datos, "a.csv", "sub/b.parquet", "sub/c.XLSX")
    lista = archivos.listar(config_prueba)
    assert len(lista) == 3
    for a in lista:
        ruta = archivos.resolver(config_prueba, a.id)
        assert ruta == (carpeta_datos / a.id.split("/", 1)[1]).resolve()
        assert ruta.is_file()


# --- API -------------------------------------------------------------------------------------


def test_api_lista_archivos(cliente: TestClient, carpeta_datos: Path) -> None:
    _crear(carpeta_datos, "a.csv")
    r = cliente.get("/api/archivos", headers={"X-TDS-Token": TOKEN_PRUEBA})
    assert r.status_code == 200
    assert r.json() == [
        {
            "id": "0/a.csv",
            "nombre": "a.csv",
            "carpeta": "datos",
            "formato": "csv",
            "tamano_bytes": 4,
        }
    ]


def test_api_tablas_resuelve_antes_de_leer(cliente: TestClient, fuera: Path) -> None:
    r = cliente.get(
        "/api/archivos/tablas",
        params={"id": "0/../fuera.xlsx"},
        headers={"X-TDS-Token": TOKEN_PRUEBA},
    )
    assert r.status_code == 403
    assert str(fuera) not in r.text


@pytest.mark.parametrize("segmento", ["a*.csv", "a?.csv", "[ab].csv", "a].csv", "*", "d[1]/x.csv"])
def test_resolver_rechaza_patrones_glob(
    config_prueba: Config, carpeta_datos: Path, segmento: str
) -> None:
    # Aunque exista un archivo que coincida con el patrón, no se abre con glob.
    _crear(carpeta_datos, "ab.csv", "a1.csv")
    with pytest.raises(RutaNoPermitida):
        archivos.resolver(config_prueba, f"0/{segmento}")


def test_listar_no_ofrece_archivos_con_caracteres_de_glob(
    config_prueba: Config, carpeta_datos: Path
) -> None:
    _crear(carpeta_datos, "ok.csv", "d[1]/x.csv")
    try:
        _crear(carpeta_datos, "[ab].csv")
    except OSError:
        pass
    assert [a.id for a in archivos.listar(config_prueba)] == ["0/ok.csv"]

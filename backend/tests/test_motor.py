"""Seguridad de la conexión de DuckDB: después de cargar, no se puede salir de la tabla."""

from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest

from app.config import Config
from app.motor.conexion import abrir_conexion
from app.servicios.dataset import GestorDataset
from tests.datos import escribir_csv, hacer_config, tabla_ficticia


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def otro_archivo(tmp_path: Path) -> Path:
    """Un archivo real fuera de la carpeta de datos permitida."""
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    return escribir_csv({"secreto": [1, 2, 3]}, fuera / "otro.csv")


@pytest.fixture
def gestor(config: Config) -> Iterator[GestorDataset]:
    g = GestorDataset(config)
    g.abrir(escribir_csv(tabla_ficticia(50), config.carpetas[0] / "datos.csv"), None)
    yield g
    g.cerrar()


def _con(gestor: GestorDataset) -> duckdb.DuckDBPyConnection:
    assert gestor._con is not None
    return gestor._con


def test_control_sin_bloqueo_el_otro_archivo_si_se_lee(config: Config, otro_archivo: Path) -> None:
    """Control: sin el bloqueo, la misma consulta funciona; así las pruebas de abajo fallan
    por el bloqueo y no por un error de la consulta."""
    con = abrir_conexion(config)
    try:
        filas = con.execute("SELECT * FROM read_csv(?)", [str(otro_archivo)]).fetchall()
    finally:
        con.close()
    assert len(filas) == 3


def test_no_puede_leer_otro_archivo(gestor: GestorDataset, otro_archivo: Path) -> None:
    with pytest.raises(duckdb.PermissionException, match="disabled by configuration"):
        _con(gestor).execute("SELECT * FROM read_csv(?)", [str(otro_archivo)])


def test_no_puede_escribir_un_archivo(gestor: GestorDataset, tmp_path: Path) -> None:
    destino = tmp_path / "copia.csv"
    with pytest.raises(duckdb.PermissionException, match="disabled by configuration"):
        _con(gestor).execute(f"COPY datos TO '{destino.as_posix()}'")
    assert not destino.exists()


def test_no_puede_adjuntar_una_base(gestor: GestorDataset, tmp_path: Path) -> None:
    destino = tmp_path / "otra.duckdb"
    with pytest.raises(duckdb.PermissionException, match="disabled by configuration"):
        _con(gestor).execute(f"ATTACH '{destino.as_posix()}'")
    assert not destino.exists()


@pytest.mark.parametrize(
    "sentencia",
    [
        "SET enable_external_access = true",
        "SET memory_limit = '10GB'",
        "SET lock_configuration = false",
        "SET temp_directory = 'otra_carpeta'",
        "SET max_temp_directory_size = '1TB'",
    ],
)
def test_no_puede_cambiar_la_configuracion(gestor: GestorDataset, sentencia: str) -> None:
    with pytest.raises(duckdb.InvalidInputException, match="configuration has been locked"):
        _con(gestor).execute(sentencia)


@pytest.mark.parametrize(
    ("sentencia", "causa"),
    [
        ("INSTALL httpfs", "file system operations are disabled by configuration"),
        ("LOAD httpfs", "Loading external extensions is disabled through configuration"),
    ],
)
def test_no_puede_instalar_ni_cargar_extensiones(
    gestor: GestorDataset, sentencia: str, causa: str
) -> None:
    with pytest.raises(duckdb.PermissionException, match=causa):
        _con(gestor).execute(sentencia)


def test_la_tabla_sigue_consultable_despues_del_bloqueo(gestor: GestorDataset) -> None:
    assert _con(gestor).execute("SELECT count(*) FROM datos").fetchall() == [(50,)]


def test_la_carpeta_temporal_se_vacia_al_construir_y_al_cerrar(config: Config) -> None:
    config.carpeta_temporal.mkdir(parents=True)
    resto = config.carpeta_temporal / "duckdb_temp_storage_resto.tmp"
    resto.write_bytes(b"x")
    (config.carpeta_temporal / "subcarpeta").mkdir()
    gestor = GestorDataset(config)
    assert list(config.carpeta_temporal.iterdir()) == []
    gestor.abrir(escribir_csv(tabla_ficticia(20), config.carpetas[0] / "d.csv"), None)
    resto.write_bytes(b"y")
    gestor.cerrar()
    assert list(config.carpeta_temporal.iterdir()) == []


def test_no_vacia_una_carpeta_de_datos_permitida(tmp_path: Path) -> None:
    """Si por error la carpeta temporal fuera una carpeta de datos, no se borra su contenido."""
    config = hacer_config(tmp_path)
    propia = Config(
        carpetas=config.carpetas,
        carpeta_temporal=config.carpetas[0],
        dist=config.dist,
        puerto=config.puerto,
        token=config.token,
    )
    archivo = escribir_csv({"a": [1]}, propia.carpetas[0] / "a.csv")
    GestorDataset(propia)
    assert archivo.exists()


def test_la_carpeta_temporal_se_crea_si_falta(config: Config) -> None:
    assert not config.carpeta_temporal.exists()
    gestor = GestorDataset(config)
    gestor.abrir(escribir_csv(tabla_ficticia(20), config.carpetas[0] / "d.csv"), None)
    assert config.carpeta_temporal.is_dir()
    gestor.cerrar()


def test_los_limites_de_memoria_y_disco_quedan_aplicados(gestor: GestorDataset) -> None:
    memoria, disco = (
        _con(gestor)
        .execute(
            "SELECT current_setting('memory_limit'), current_setting('max_temp_directory_size')"
        )
        .fetchall()[0]
    )
    assert memoria.endswith("GiB")  # "2GB" configurado
    assert disco.endswith("GiB")  # "20GB" configurado

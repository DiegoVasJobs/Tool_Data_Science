"""SQLite y DuckDB como archivo: tablas, tipos, solo lectura y bloqueo (datos ficticios)."""

import hashlib
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest

from app.conectores import base_archivo, cargar
from app.config import Config
from app.errores import ArchivoInvalido, ParametroInvalido
from app.motor.conexion import abrir_conexion
from app.servicios.dataset import GestorDataset
from tests.datos import (
    escribir_csv,
    escribir_duckdb,
    escribir_sqlite,
    hacer_config,
    tabla_ficticia,
)


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def gestor(config: Config) -> Iterator[GestorDataset]:
    g = GestorDataset(config)
    yield g
    g.cerrar()


def _con(gestor: GestorDataset) -> duckdb.DuckDBPyConnection:
    assert gestor._con is not None
    return gestor._con


CAUSAS = "Cannot access file|disabled through configuration"


def _hash(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def _nombres(carpeta: Path) -> set[str]:
    return {p.name for p in carpeta.iterdir()}


def _duckdb_con_varias(ruta: Path) -> Path:
    """Base DuckDB con tablas en `main` y en el esquema `ventas`, una vista y una macro."""
    con = duckdb.connect(str(ruta))
    try:
        con.execute("CREATE TABLE zeta (a INTEGER)")
        con.execute("INSERT INTO zeta VALUES (1), (2)")
        con.execute("CREATE TABLE alfa (a INTEGER)")
        con.execute("INSERT INTO alfa VALUES (10)")
        con.execute("CREATE SCHEMA ventas")
        con.execute("CREATE TABLE ventas.pedidos (n INTEGER)")
        con.execute("INSERT INTO ventas.pedidos VALUES (7)")
        con.execute("CREATE VIEW vista_alfa AS SELECT * FROM alfa")
    finally:
        con.close()
    return ruta


# --- formatos y tipos ----------------------------------------------------------------------


def test_duckdb_abre_con_tipos_correctos(config: Config, gestor: GestorDataset) -> None:
    ruta = escribir_duckdb(tabla_ficticia(50), config.carpetas[0] / "base.duckdb")
    info = gestor.abrir(ruta, None)
    assert info.tabla == "datos"
    assert info.filas == 50
    assert {c.nombre: c.tipo for c in info.columnas} == {
        "id": "entero",
        "lote": "entero",
        "monto": "decimal",
        "categoria": "texto",
        "texto": "texto",
        "fecha": "fecha",
        "activo": "booleano",
    }


def test_sqlite_abre_con_tipos_correctos(config: Config, gestor: GestorDataset) -> None:
    ruta = escribir_sqlite(tabla_ficticia(50), config.carpetas[0] / "base.sqlite")
    info = gestor.abrir(ruta, None)
    assert info.tabla == "datos"
    assert info.filas == 50
    # SQLite guarda las fechas como texto y los booleanos como 0/1: los tipos son los de la base.
    assert {c.nombre: c.tipo for c in info.columnas} == {
        "id": "entero",
        "lote": "texto",
        "monto": "decimal",
        "categoria": "texto",
        "texto": "texto",
        "fecha": "texto",
        "activo": "entero",
    }
    assert _con(gestor).execute("SELECT sum(id) FROM datos").fetchall()[0][0] == 1275


def test_sqlite_con_extension_sqlite3_y_db(config: Config, gestor: GestorDataset) -> None:
    for nombre in ("a.sqlite3", "b.db"):
        ruta = escribir_sqlite(tabla_ficticia(5), config.carpetas[0] / nombre)
        assert gestor.abrir(ruta, None).filas == 5


def test_duckdb_con_columnas_anidadas_las_pasa_a_texto_json(
    config: Config, gestor: GestorDataset
) -> None:
    ruta = config.carpetas[0] / "anidado.duckdb"
    con = duckdb.connect(str(ruta))
    try:
        con.execute("CREATE TABLE t (id INTEGER, p STRUCT(x INTEGER), l INTEGER[])")
        con.execute("INSERT INTO t VALUES (1, {'x': 5}, [1, 2])")
    finally:
        con.close()
    info = gestor.abrir(ruta, None)
    assert {c.nombre: c.tipo for c in info.columnas} == {
        "id": "entero",
        "p": "texto",
        "l": "texto",
    }
    assert _con(gestor).execute("SELECT p, l FROM datos").fetchall() == [('{"x":5}', "[1,2]")]


# --- lista de tablas ------------------------------------------------------------------------


def test_duckdb_lista_solo_tablas_base_con_main_primero(config: Config) -> None:
    ruta = _duckdb_con_varias(config.carpetas[0] / "varias.duckdb")
    assert cargar.tablas(ruta, config) == ["alfa", "zeta", "ventas.pedidos"]
    assert cargar.tablas(ruta, config) == cargar.tablas(ruta, config)  # orden estable


def test_sqlite_lista_tablas_sin_vistas_ni_internas(config: Config) -> None:
    ruta = config.carpetas[0] / "varias.sqlite"
    base = sqlite3.connect(ruta)
    try:
        base.execute("CREATE TABLE zeta (id INTEGER PRIMARY KEY AUTOINCREMENT, a TEXT)")
        base.execute("INSERT INTO zeta (a) VALUES ('x')")  # crea sqlite_sequence
        base.execute("CREATE TABLE alfa (a TEXT)")
        base.execute("CREATE VIEW vista_alfa AS SELECT * FROM alfa")
        base.commit()
    finally:
        base.close()
    assert cargar.tablas(ruta, config) == ["alfa", "zeta"]


def test_elegir_tabla_de_otro_esquema_por_su_nombre_completo(
    config: Config, gestor: GestorDataset
) -> None:
    ruta = _duckdb_con_varias(config.carpetas[0] / "varias.duckdb")
    assert gestor.abrir(ruta, "ventas.pedidos").tabla == "ventas.pedidos"
    assert _con(gestor).execute("SELECT n FROM datos").fetchall() == [(7,)]
    assert gestor.abrir(ruta, "zeta").filas == 2
    assert gestor.abrir(ruta, None).tabla == "alfa"  # la primera de la lista


def test_la_conexion_aparte_usa_su_propia_carpeta_temporal_y_la_deja_limpia(
    config: Config, gestor: GestorDataset
) -> None:
    ruta = escribir_sqlite(tabla_ficticia(5), config.carpetas[0] / "base.sqlite")
    carpeta = config.carpeta_temporal.with_name(config.carpeta_temporal.name + "_desechable")
    assert cargar.tablas(ruta, config) == ["datos"]
    assert gestor.abrir(ruta, None).filas == 5
    assert not carpeta.exists()


def test_tabla_de_main_con_punto_no_se_confunde_con_la_de_otro_esquema(
    config: Config, gestor: GestorDataset
) -> None:
    ruta = config.carpetas[0] / "puntos.duckdb"
    con = duckdb.connect(str(ruta))
    con.execute('CREATE TABLE main."a.b" AS SELECT 1 AS n')
    con.execute("CREATE SCHEMA a")
    con.execute("CREATE TABLE a.b AS SELECT 2 AS n UNION ALL SELECT 3")
    con.close()
    assert cargar.tablas(ruta, config) == ["main.a.b", "a.b"]
    assert gestor.abrir(ruta, "main.a.b").filas == 1
    assert gestor.abrir(ruta, "a.b").filas == 2


@pytest.mark.parametrize(
    "pedida",
    ["no_existe", "vista_alfa", "pedidos", "main.zeta", '"zeta"', 'zeta"; DROP TABLE zeta; --', ""],
)
def test_tabla_que_no_esta_en_la_lista_da_400(
    config: Config, gestor: GestorDataset, pedida: str
) -> None:
    ruta = _duckdb_con_varias(config.carpetas[0] / "varias.duckdb")
    antes = _hash(ruta)
    with pytest.raises(ParametroInvalido, match="no tiene la tabla") as error:
        gestor.abrir(ruta, pedida)
    assert error.value.estado == 400
    assert str(ruta.parent) not in error.value.detalle
    assert _hash(ruta) == antes


def test_base_sin_tablas_da_error_claro(config: Config, gestor: GestorDataset) -> None:
    ruta = config.carpetas[0] / "vacia.duckdb"
    duckdb.connect(str(ruta)).close()
    with pytest.raises(ArchivoInvalido, match="no tiene tablas"):
        cargar.tablas(ruta, config)
    with pytest.raises(ArchivoInvalido, match="no tiene tablas"):
        gestor.abrir(ruta, None)


def test_tabla_vacia_da_error_de_filas(config: Config, gestor: GestorDataset) -> None:
    ruta = config.carpetas[0] / "sin_filas.sqlite"
    sqlite3.connect(ruta).execute("CREATE TABLE t (a TEXT)").connection.close()
    with pytest.raises(ArchivoInvalido, match="no tiene filas de datos"):
        gestor.abrir(ruta, None)


# --- cabecera de .db y archivos que no son base ----------------------------------------------


def test_db_con_cabecera_de_duckdb_abre_como_duckdb(config: Config, gestor: GestorDataset) -> None:
    ruta = escribir_duckdb(tabla_ficticia(5), config.carpetas[0] / "base.db")
    assert cargar.tablas(ruta, config) == ["datos"]
    assert gestor.abrir(ruta, None).filas == 5


def test_db_con_cabecera_de_sqlite_abre_como_sqlite(config: Config, gestor: GestorDataset) -> None:
    ruta = escribir_sqlite(tabla_ficticia(5), config.carpetas[0] / "base.db")
    assert cargar.tablas(ruta, config) == ["datos"]
    assert gestor.abrir(ruta, None).filas == 5


def test_db_que_no_es_base_da_error_claro(config: Config, gestor: GestorDataset) -> None:
    ruta = config.carpetas[0] / "falsa.db"
    ruta.write_bytes(b"esto no es ninguna base de datos, solo texto de relleno")
    for accion in (lambda: cargar.tablas(ruta, config), lambda: gestor.abrir(ruta, None)):
        with pytest.raises(ArchivoInvalido, match="no es una base de datos SQLite ni DuckDB") as e:
            accion()
        assert e.value.estado == 422
        assert str(ruta.parent) not in e.value.detalle


@pytest.mark.parametrize("nombre", ["falsa.sqlite", "falsa.duckdb", "falsa.sqlite3"])
def test_extension_de_base_con_contenido_falso_da_error_claro(
    config: Config, gestor: GestorDataset, nombre: str
) -> None:
    ruta = config.carpetas[0] / nombre
    ruta.write_bytes(b"x" * 4096)
    with pytest.raises(ArchivoInvalido, match="no es una base de datos válida") as error:
        gestor.abrir(ruta, None)
    assert error.value.estado == 422
    assert str(ruta.parent) not in error.value.detalle
    with pytest.raises(ArchivoInvalido, match="no es una base de datos válida"):
        cargar.tablas(ruta, config)


# --- seguridad -----------------------------------------------------------------------------


@pytest.fixture
def duckdb_con_vista_y_macro(config: Config, tmp_path: Path) -> tuple[Path, Path]:
    """`.duckdb` con una tabla buena, una vista que lee otro CSV y una macro que lee otro CSV."""
    secreto = escribir_csv({"secreto": [111, 222]}, tmp_path / "secreto.csv")
    ruta = config.carpetas[0] / "trampa.duckdb"
    con = duckdb.connect(str(ruta))
    try:
        con.execute("CREATE TABLE buena (a INTEGER)")
        con.execute("INSERT INTO buena VALUES (1), (2), (3)")
        literal = secreto.as_posix()
        con.execute(f"CREATE VIEW espia AS SELECT * FROM read_csv('{literal}')")
        con.execute(f"CREATE MACRO lee_otro() AS TABLE SELECT * FROM read_csv('{literal}')")
    finally:
        con.close()
    return ruta, secreto


def test_control_la_vista_si_lee_el_otro_archivo_sin_el_bloqueo(
    duckdb_con_vista_y_macro: tuple[Path, Path],
) -> None:
    """Control: sin cortar el acceso a archivos, la vista lee el otro CSV. Así la prueba de abajo
    falla por el bloqueo y no por un error de la consulta."""
    ruta, _ = duckdb_con_vista_y_macro
    con = duckdb.connect(":memory:")
    try:
        con.execute("ATTACH ? AS fuente (READ_ONLY)", [str(ruta)])
        assert con.execute("SELECT count(*) FROM fuente.espia").fetchall() == [(2,)]
        assert con.execute("SELECT count(*) FROM fuente.lee_otro()").fetchall() == [(2,)]
        con.execute("SET enable_external_access = false")
        with pytest.raises(duckdb.PermissionException, match="disabled by configuration"):
            con.execute("SELECT * FROM fuente.espia").fetchall()
    finally:
        con.close()


def test_vista_y_macro_no_se_ofrecen_ni_se_abren_y_no_se_lee_el_otro_archivo(
    config: Config, gestor: GestorDataset, duckdb_con_vista_y_macro: tuple[Path, Path]
) -> None:
    ruta, _ = duckdb_con_vista_y_macro
    assert cargar.tablas(ruta, config) == ["buena"]
    for pedida in ("espia", "lee_otro", "lee_otro()"):
        with pytest.raises(ParametroInvalido, match="no tiene la tabla"):
            gestor.abrir(ruta, pedida)
    info = gestor.abrir(ruta, "buena")
    assert [c.nombre for c in info.columnas] == ["a"]
    assert _con(gestor).execute("SELECT a FROM datos ORDER BY a").fetchall() == [(1,), (2,), (3,)]
    # La base original ya no está adjunta: la vista no es alcanzable ni con SQL directo.
    with pytest.raises(duckdb.CatalogException):
        _con(gestor).execute("SELECT * FROM fuente.espia")


@pytest.mark.parametrize("formato", ["sqlite", "duckdb"])
def test_el_archivo_original_no_cambia_y_no_deja_archivos_nuevos(
    config: Config, gestor: GestorDataset, formato: str
) -> None:
    carpeta = config.carpetas[0]
    tabla = tabla_ficticia(30)
    ruta = (
        escribir_sqlite(tabla, carpeta / "base.sqlite")
        if formato == "sqlite"
        else escribir_duckdb(tabla, carpeta / "base.duckdb")
    )
    hash_antes, nombres_antes = _hash(ruta), _nombres(carpeta)
    cargar.tablas(ruta, config)
    gestor.abrir(ruta, None)
    assert _hash(ruta) == hash_antes
    assert _nombres(carpeta) == nombres_antes  # sin `-journal`, `.wal` ni `.tmp`
    gestor.cerrar()
    assert _hash(ruta) == hash_antes
    assert _nombres(carpeta) == nombres_antes


@pytest.mark.parametrize("formato", ["sqlite", "duckdb"])
def test_conexion_bloqueada_rechaza_archivos_y_cambios(
    config: Config, gestor: GestorDataset, tmp_path: Path, formato: str
) -> None:
    carpeta = config.carpetas[0]
    ruta = (
        escribir_sqlite(tabla_ficticia(10), carpeta / "base.sqlite")
        if formato == "sqlite"
        else escribir_duckdb(tabla_ficticia(10), carpeta / "base.duckdb")
    )
    otro = escribir_csv({"x": [1]}, tmp_path / "otro.csv")
    destino = tmp_path / "copia.csv"
    gestor.abrir(ruta, None)
    con = _con(gestor)
    with pytest.raises(duckdb.PermissionException, match="disabled by configuration"):
        con.execute("SELECT * FROM read_csv(?)", [str(otro)])
    ajena = _duckdb_con_varias(tmp_path / "ajena.duckdb")
    with pytest.raises(duckdb.PermissionException, match="Cannot access file"):
        con.execute("ATTACH ? AS otra", [str(ajena)])
    with pytest.raises(duckdb.PermissionException, match="disabled by configuration"):
        con.execute(f"COPY datos TO '{destino.as_posix()}'")
    assert not destino.exists()
    with pytest.raises(duckdb.InvalidInputException, match="configuration has been locked"):
        con.execute("SET enable_external_access = true")
    assert con.execute("SELECT count(*) FROM datos").fetchall() == [(10,)]


def test_sqlite_sin_la_extension_pide_prepararla(
    config: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ruta = escribir_sqlite(tabla_ficticia(5), config.carpetas[0] / "base.sqlite")

    def sin_extensiones(
        _config: Config, fraccion_memoria: float = 1.0
    ) -> duckdb.DuckDBPyConnection:
        return duckdb.connect(
            ":memory:",
            config={
                "autoinstall_known_extensions": False,
                "autoload_known_extensions": False,
                "extension_directory": str(tmp_path / "sin_extensiones"),
            },
        )

    monkeypatch.setattr(base_archivo, "abrir_conexion", sin_extensiones)
    con = duckdb.connect(":memory:")
    try:
        with pytest.raises(ArchivoInvalido, match=r"uv run python -m app\.preparar"):
            cargar.cargar(con, ruta, None, config)
        with pytest.raises(ArchivoInvalido, match=r"uv run python -m app\.preparar"):
            cargar.tablas(ruta, config)
    finally:
        con.close()


@pytest.mark.parametrize("formato", ["sqlite", "duckdb"])
def test_el_archivo_abierto_no_se_puede_volver_a_adjuntar_en_la_conexion_bloqueada(
    config: Config, gestor: GestorDataset, formato: str
) -> None:
    carpeta = config.carpetas[0]
    ruta = (
        escribir_sqlite(tabla_ficticia(10), carpeta / "base.sqlite")
        if formato == "sqlite"
        else escribir_duckdb(tabla_ficticia(10), carpeta / "base.duckdb")
    )
    literal = ruta.as_posix()
    sentencias = [f"ATTACH '{literal}' AS a1 (READ_ONLY)", f"ATTACH '{literal}' AS a2"]
    if formato == "sqlite":
        sentencias += [f"ATTACH '{literal}' AS a3 (TYPE sqlite)"]
    # Control: en una conexión sin bloquear, las mismas sentencias sí funcionan; así los
    # rechazos de abajo se deben al bloqueo y no a un error de la sentencia.
    libre = abrir_conexion(config)
    try:
        libre.execute("LOAD sqlite")
        for sentencia in sentencias:
            libre.execute(sentencia)
            libre.execute(f"DETACH {sentencia.split(' AS ')[1].split()[0]}")
    finally:
        libre.close()
    gestor.abrir(ruta, None)
    hash_antes = _hash(ruta)
    for sentencia in sentencias:
        with pytest.raises(duckdb.PermissionException, match=CAUSAS):
            _con(gestor).execute(sentencia)
    assert _hash(ruta) == hash_antes

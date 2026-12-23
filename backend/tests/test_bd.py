"""Conector de bases de datos: solo lectura, tiempos, errores sin datos de acceso y copia a DuckDB.

La copia y el listado se prueban con SQLite a través de SQLAlchemy (sin servidor). Los parámetros
de PostgreSQL, MySQL y SQL Server se prueban capturando lo que SQLAlchemy entregaría al driver.
Las contraseñas y nombres de estas pruebas son ficticios.
"""

import datetime
import socket
import sqlite3
import time
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import duckdb
import pytest
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.pool import NullPool

from app.conectores import bd
from app.config import Config
from app.errores import ArchivoInvalido, ConexionFallida
from app.esquemas import Conexion, MotorBD, TablaBD
from app.motor.conexion import abrir_conexion
from tests.datos import hacer_config

CLAVE = "clave-ficticia-Zx81!"
USUARIO = "usuario_ficticio"


def conexion_de(motor: MotorBD, puerto: int = 5432, servidor: str = "127.0.0.1") -> Conexion:
    return Conexion(
        id="c1",
        nombre="Prueba",
        motor=motor,
        servidor=servidor,
        puerto=puerto,
        base="ventas",
        usuario=USUARIO,
        tiene_contrasena=True,
    )


def sqlite_con(ruta: Path, sentencias: list[str], filas: list[tuple[str, tuple[Any, ...]]]) -> None:
    """Crea una base SQLite ficticia: sentencias DDL y luego inserciones (sql, valores)."""
    with sqlite3.connect(ruta) as c:
        for s in sentencias:
            c.execute(s)
        for sql, valores in filas:
            c.execute(sql, valores)


def motor_sqlite(ruta: Path) -> Engine:
    return create_engine(f"sqlite:///{ruta}", poolclass=NullPool)


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def con(config: Config) -> Iterator[duckdb.DuckDBPyConnection]:
    c = abrir_conexion(config)
    yield c
    c.close()


# --- parámetros de solo lectura y tiempos ------------------------------------------------------


class _Parar(Exception):  # noqa: N818
    pass


def parametros_reales(motor: Engine) -> dict[str, Any]:
    """Lo que SQLAlchemy le entregaría al driver al conectar (sin servidor)."""
    capturado: dict[str, Any] = {}

    @event.listens_for(motor, "do_connect")
    def _capturar(dialect: Any, conn_rec: Any, cargs: Any, cparams: dict[str, Any]) -> None:
        capturado.update(cparams)
        raise _Parar

    with pytest.raises(_Parar):
        motor.connect()
    return capturado


def test_postgresql_solo_lectura_y_tiempos(config: Config) -> None:
    motor = bd.crear_motor(conexion_de("postgresql"), CLAVE, config)
    assert motor.dialect.name == "postgresql" and motor.dialect.driver == "psycopg"
    assert isinstance(motor.pool, NullPool)
    p = parametros_reales(motor)
    assert p["connect_timeout"] == 10
    assert "-c default_transaction_read_only=on" in p["options"]
    assert f"-c statement_timeout={config.segundos_consulta_bd * 1000}" in p["options"]
    assert (p["host"], p["port"], p["user"], p["dbname"]) == (
        "127.0.0.1",
        5432,
        USUARIO,
        "ventas",
    )


def test_mysql_solo_lectura_y_tiempos(config: Config) -> None:
    motor = bd.crear_motor(conexion_de("mysql", 3306), CLAVE, config)
    assert motor.dialect.name == "mysql" and motor.dialect.driver == "pymysql"
    assert isinstance(motor.pool, NullPool)
    p = parametros_reales(motor)
    assert p["connect_timeout"] == 10
    assert p["read_timeout"] == config.segundos_consulta_bd
    assert p["init_command"] == "SET SESSION TRANSACTION READ ONLY"


def test_sqlserver_tiempos_y_sin_modo_solo_lectura_de_sesion(config: Config) -> None:
    motor = bd.crear_motor(conexion_de("sqlserver", 1433), CLAVE, config)
    assert motor.dialect.name == "mssql" and motor.dialect.driver == "pymssql"
    assert isinstance(motor.pool, NullPool)
    p = parametros_reales(motor)
    assert p["login_timeout"] == 10
    assert p["timeout"] == config.segundos_consulta_bd
    assert (p["host"], p["user"], p["database"]) == ("127.0.0.1:1433", USUARIO, "ventas")


@pytest.mark.parametrize("motor_bd", ["postgresql", "mysql", "sqlserver"])
def test_la_contrasena_no_aparece_en_repr_ni_en_str_del_motor(
    config: Config, motor_bd: MotorBD
) -> None:
    motor = bd.crear_motor(conexion_de(motor_bd), CLAVE, config)
    for texto in (repr(motor), str(motor), repr(motor.url), str(motor.url)):
        assert CLAVE not in texto


def test_el_servidor_se_arma_con_url_y_no_con_texto(config: Config) -> None:
    # Caracteres que romperían una URL armada a mano: ":", "@", "/" y "?" en usuario y contraseña.
    c = conexion_de("postgresql").model_copy(update={"usuario": "u@x:y/z"})
    motor = bd.crear_motor(c, "p@ss:/word?#", config)
    assert motor.url.username == "u@x:y/z" and motor.url.password == "p@ss:/word?#"
    assert motor.url.host == "127.0.0.1"


# --- fallo de conexión sin filtrar datos ------------------------------------------------------


def puerto_cerrado() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.mark.parametrize("motor_bd", ["postgresql", "mysql", "sqlserver"])
def test_conexion_a_puerto_cerrado_falla_rapido_y_sin_datos_de_acceso(
    config: Config, motor_bd: MotorBD, caplog: pytest.LogCaptureFixture
) -> None:
    motor = bd.crear_motor(conexion_de(motor_bd, puerto_cerrado()), CLAVE, config)
    inicio = time.monotonic()
    with pytest.raises(ConexionFallida) as error:
        bd.probar(motor)
    assert time.monotonic() - inicio < 15
    texto = str(error.value) + error.value.detalle + repr(error.value)
    assert texto.count(bd.MSG_NO_CONECTO) >= 1
    for secreto in (CLAVE, USUARIO, "127.0.0.1", "ventas"):
        assert secreto not in texto
    assert error.value.__cause__ is None and error.value.__suppress_context__
    assert CLAVE not in caplog.text


def test_listar_tablas_con_servidor_inexistente_tambien_responde_conexion_fallida(
    config: Config,
) -> None:
    motor = bd.crear_motor(conexion_de("mysql", puerto_cerrado()), CLAVE, config)
    with pytest.raises(ConexionFallida):
        bd.listar_tablas(motor)


def test_probar_con_sqlite_correcto(tmp_path: Path) -> None:
    ruta = tmp_path / "a.sqlite"
    sqlite_con(ruta, ["CREATE TABLE t (a INTEGER)"], [])
    bd.probar(motor_sqlite(ruta))


# --- listado de tablas ------------------------------------------------------------------------


def test_esquemas_de_sistema_se_excluyen_segun_el_motor() -> None:
    def inspector(dialecto: str, esquemas: list[str]) -> Any:
        return SimpleNamespace(
            dialect=SimpleNamespace(name=dialecto),
            get_schema_names=lambda: esquemas,
            default_schema_name="ventas",
        )

    pg = ["public", "ventas", "information_schema", "pg_catalog", "pg_toast", "pg_temp_3"]
    assert bd._esquemas(inspector("postgresql", pg)) == ["public", "ventas"]
    ms = ["dbo", "INFORMATION_SCHEMA", "sys", "guest", "db_datareader", "db_owner", "Ventas"]
    assert bd._esquemas(inspector("mssql", ms)) == ["dbo", "Ventas"]
    # En PostgreSQL un esquema que empieza con db_ es legítimo.
    assert bd._esquemas(inspector("postgresql", ["db_propio"])) == ["db_propio"]
    # En MySQL solo la base de la conexión.
    mysql = ["ventas", "mysql", "sys", "otra_base"]
    assert bd._esquemas(inspector("mysql", mysql)) == ["ventas"]


def test_listar_tablas_incluye_tablas_y_vistas_y_no_las_internas(tmp_path: Path) -> None:
    ruta = tmp_path / "a.sqlite"
    sqlite_con(
        ruta,
        [
            "CREATE TABLE pedidos (id INTEGER PRIMARY KEY AUTOINCREMENT, total REAL)",
            "CREATE TABLE clientes (id INTEGER)",
            "CREATE VIEW resumen AS SELECT id FROM clientes",
        ],
        [("INSERT INTO pedidos (total) VALUES (?)", (1.5,))],  # crea sqlite_sequence
    )
    assert bd.listar_tablas(motor_sqlite(ruta)) == [
        TablaBD(esquema="main", nombre="clientes"),
        TablaBD(esquema="main", nombre="pedidos"),
        TablaBD(esquema="main", nombre="resumen"),
    ]


# --- copia a DuckDB ---------------------------------------------------------------------------


def columnas_duckdb(con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    return {str(f[0]): str(f[1]) for f in con.execute("DESCRIBE datos").fetchall()}


def test_copia_tipos_y_nulos(tmp_path: Path, con: duckdb.DuckDBPyConnection) -> None:
    ruta = tmp_path / "t.sqlite"
    sqlite_con(
        ruta,
        [
            "CREATE TABLE t (id INTEGER, monto NUMERIC(10,2), nombre TEXT, dia DATE, "
            "momento DATETIME, activo BOOLEAN)"
        ],
        [
            (
                "INSERT INTO t VALUES (?,?,?,?,?,?)",
                (1, 10.5, "Ana", "2024-01-31", "2024-01-31 08:30:00", 1),
            ),
            ("INSERT INTO t VALUES (?,?,?,?,?,?)", (2, None, None, None, None, None)),
        ],
    )
    copia = bd.copiar_tabla(motor_sqlite(ruta), "main", "t", None, con)
    assert copia.filas == 2 and not copia.hay_mas and copia.binarias == []
    assert columnas_duckdb(con) == {
        "id": "BIGINT",
        "monto": "DOUBLE",
        "nombre": "VARCHAR",
        "dia": "DATE",
        "momento": "TIMESTAMP",
        "activo": "BOOLEAN",
    }
    filas = con.execute("SELECT * FROM datos ORDER BY id").fetchall()
    assert filas[0] == (
        1,
        10.5,
        "Ana",
        datetime.date(2024, 1, 31),
        datetime.datetime(2024, 1, 31, 8, 30),
        True,
    )
    assert filas[1] == (2, None, None, None, None, None)


@pytest.mark.parametrize(
    ("total", "limite", "filas", "hay_mas"),
    [(10, 5, 5, True), (5, 5, 5, False), (3, 5, 3, False), (10, None, 10, False)],
)
def test_limite_de_filas_y_si_hay_mas(
    tmp_path: Path,
    con: duckdb.DuckDBPyConnection,
    total: int,
    limite: int | None,
    filas: int,
    hay_mas: bool,
) -> None:
    ruta = tmp_path / "t.sqlite"
    sqlite_con(
        ruta,
        ["CREATE TABLE t (n INTEGER)"],
        [("INSERT INTO t VALUES (?)", (i,)) for i in range(total)],
    )
    copia = bd.copiar_tabla(motor_sqlite(ruta), "main", "t", limite, con)
    assert (copia.filas, copia.hay_mas) == (filas, hay_mas)
    assert con.execute("SELECT count(*) FROM datos").fetchall()[0][0] == filas


def test_lee_por_partes_sin_perder_filas(
    tmp_path: Path, con: duckdb.DuckDBPyConnection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bd, "FILAS_POR_LOTE", 7)
    ruta = tmp_path / "t.sqlite"
    sqlite_con(
        ruta,
        ["CREATE TABLE t (n INTEGER)"],
        [("INSERT INTO t VALUES (?)", (i,)) for i in range(30)],
    )
    copia = bd.copiar_tabla(motor_sqlite(ruta), "main", "t", 20, con)
    assert (copia.filas, copia.hay_mas) == (20, True)
    assert con.execute("SELECT count(*), sum(n) FROM datos").fetchall()[0] == (20, sum(range(20)))


def test_columna_binaria_se_excluye_y_se_informa(
    tmp_path: Path, con: duckdb.DuckDBPyConnection
) -> None:
    ruta = tmp_path / "t.sqlite"
    sqlite_con(
        ruta,
        ["CREATE TABLE t (id INTEGER, foto BLOB, nombre TEXT)"],
        [("INSERT INTO t VALUES (?,?,?)", (1, b"\x00\x01", "x"))],
    )
    copia = bd.copiar_tabla(motor_sqlite(ruta), "main", "t", None, con)
    assert copia.binarias == ["foto"]
    assert list(columnas_duckdb(con)) == ["id", "nombre"]


def test_tabla_solo_con_columnas_binarias_dice_que_no_tiene_columnas(
    tmp_path: Path, con: duckdb.DuckDBPyConnection
) -> None:
    ruta = tmp_path / "t.sqlite"
    sqlite_con(ruta, ["CREATE TABLE t (foto BLOB)"], [])
    with pytest.raises(ArchivoInvalido, match="no tiene columnas"):
        bd.copiar_tabla(motor_sqlite(ruta), "main", "t", None, con)


def test_tabla_vacia_crea_datos_sin_filas(tmp_path: Path, con: duckdb.DuckDBPyConnection) -> None:
    ruta = tmp_path / "t.sqlite"
    sqlite_con(ruta, ["CREATE TABLE t (id INTEGER, nombre TEXT)"], [])
    copia = bd.copiar_tabla(motor_sqlite(ruta), "main", "t", None, con)
    assert copia.filas == 0 and not copia.hay_mas
    assert columnas_duckdb(con) == {"id": "BIGINT", "nombre": "VARCHAR"}


def test_nombres_con_comillas_espacios_puntos_y_mayusculas(
    tmp_path: Path, con: duckdb.DuckDBPyConnection
) -> None:
    ruta = tmp_path / "t.sqlite"
    sqlite_con(
        ruta,
        ['CREATE TABLE "Mi ""tabla"".v1" ("Id Cliente" INTEGER, "a.b" TEXT, "NOMBRE" TEXT)'],
        [('INSERT INTO "Mi ""tabla"".v1" VALUES (?,?,?)', (7, "x", "Y"))],
    )
    motor = motor_sqlite(ruta)
    assert bd.listar_tablas(motor) == [TablaBD(esquema="main", nombre='Mi "tabla".v1')]
    bd.copiar_tabla(motor, "main", 'Mi "tabla".v1', None, con)
    assert list(columnas_duckdb(con)) == ["Id Cliente", "a.b", "NOMBRE"]
    assert con.execute("SELECT * FROM datos").fetchall() == [(7, "x", "Y")]


def test_un_valor_que_no_coincide_con_el_tipo_da_un_error_de_una_frase(
    tmp_path: Path, con: duckdb.DuckDBPyConnection
) -> None:
    ruta = tmp_path / "t.sqlite"
    sqlite_con(
        ruta, ["CREATE TABLE t (n INTEGER)"], [("INSERT INTO t VALUES (?)", ("no es número",))]
    )
    with pytest.raises(ArchivoInvalido, match="no coincide con el tipo") as error:
        bd.copiar_tabla(motor_sqlite(ruta), "main", "t", None, con)
    assert "no es número" not in str(error.value)  # no se muestran datos de la tabla


def test_tabla_que_no_existe_da_error_sin_texto_del_driver(
    tmp_path: Path, con: duckdb.DuckDBPyConnection
) -> None:
    ruta = tmp_path / "t.sqlite"
    sqlite_con(ruta, ["CREATE TABLE t (n INTEGER)"], [])
    with pytest.raises(ConexionFallida) as error:
        bd.copiar_tabla(motor_sqlite(ruta), "main", "no_existe", None, con)
    assert error.value.detalle == bd.MSG_NO_LEYO


# --- conversión de tipos que SQLite no tiene --------------------------------------------------


def test_conversion_de_decimal_uuid_json_zona_horaria_y_otros() -> None:
    import uuid

    from sqlalchemy.sql import sqltypes

    tabla = bd._a_arrow(
        [
            (
                Decimal("12.50"),
                uuid.UUID("12345678-1234-5678-1234-567812345678"),
                {"a": [1, "é"]},
                datetime.datetime(
                    2024, 5, 1, 12, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=-5))
                ),
                datetime.time(8, 30),
                datetime.timedelta(hours=1),
            ),
            (None, None, None, None, None, None),
        ],
        ["float", "str", "str", "ts", "str", "str"],
        ["a", "b", "c", "d", "e", "f"],
    )
    fila = tabla.to_pylist()[0]
    assert fila["a"] == 12.5
    assert fila["b"] == "12345678-1234-5678-1234-567812345678"
    assert fila["c"] == '{"a": [1, "é"]}'
    assert fila["d"] == datetime.datetime(2024, 5, 1, 17, 0)  # pasado a UTC
    assert fila["e"] == "08:30:00" and fila["f"] == "1:00:00"
    assert tabla.to_pylist()[1] == dict.fromkeys("abcdef")
    # Clasificación de tipos de columna.
    assert bd._clase(sqltypes.BigInteger()) == "int"
    assert bd._clase(sqltypes.Boolean()) == "bool"
    assert bd._clase(sqltypes.Float()) == "float"
    assert bd._clase(sqltypes.Numeric(10, 2)) == "float"
    assert bd._clase(sqltypes.DateTime(timezone=True)) == "ts"
    assert bd._clase(sqltypes.Date()) == "date"
    assert bd._clase(sqltypes.Time()) == "str"
    assert bd._clase(sqltypes.Uuid()) == "str"
    assert bd._clase(sqltypes.JSON()) == "str"
    assert bd._clase(sqltypes.Interval()) == "str"
    assert bd._clase(sqltypes.Enum("a", "b")) == "str"
    assert bd._clase(sqltypes.LargeBinary()) == "binario"
    assert bd._clase(sqltypes.NullType()) == "str"

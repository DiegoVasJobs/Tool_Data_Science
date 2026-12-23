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
from app.errores import ArchivoInvalido, ConexionFallida, ParametroInvalido
from app.esquemas import Cifrado, Conexion, MotorBD, TablaBD
from app.motor.conexion import abrir_conexion
from tests.datos import hacer_config

CLAVE = "clave-ficticia-Zx81!"
USUARIO = "usuario_ficticio"


def conexion_de(
    motor: MotorBD,
    puerto: int = 5432,
    servidor: str = "127.0.0.1",
    cifrado: Cifrado = "verificado",
) -> Conexion:
    return Conexion(
        id="c1",
        nombre="Prueba",
        motor=motor,
        servidor=servidor,
        puerto=puerto,
        base="ventas",
        usuario=USUARIO,
        cifrado=cifrado,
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


# --- cifrado (TLS) según el servidor y el modo elegido ----------------------------------------

LOCALES = [
    "127.0.0.1",
    "127.0.0.2",
    "localhost",
    "LOCALHOST",
    "localhost.",
    "::1",
    "::ffff:127.0.0.1",
    "0:0:0:0:0:0:0:1",
    "::ffff:7f00:1",
]
REMOTOS = ["db.ejemplo.test", "10.0.0.5", "192.168.1.20", "2001:db8::1", "localhost.ejemplo.test"]
# Casos que el frontend (`esServidorLocal`) también debe tratar como no locales.
NO_LOCALES_BORDE = ["127.999.1.1", "localhost..", "::2", "::ffff:10.0.0.1"]
# pymssql arma `host:puerto`: en SQL Server no se aceptan direcciones IPv6 (se prueba aparte).
REMOTOS_SQLSERVER = [s for s in REMOTOS if ":" not in s]
LOCALES_SQLSERVER = [s for s in LOCALES if ":" not in s]
CLAVES_TLS = {"sslmode", "sslrootcert", "ssl", "ssl_disabled", "encryption"}


def args_de(motor: MotorBD, servidor: str, cifrado: Cifrado, config: Config) -> dict[str, Any]:
    return bd.parametros_motor(conexion_de(motor, 1, servidor, cifrado), CLAVE, config)[1]


@pytest.mark.parametrize("servidor", LOCALES)
def test_es_local_reconoce_las_direcciones_de_este_equipo(servidor: str) -> None:
    assert bd.es_local(servidor)


@pytest.mark.parametrize("servidor", REMOTOS + NO_LOCALES_BORDE)
def test_es_local_no_confunde_servidores_remotos(servidor: str) -> None:
    assert not bd.es_local(servidor)


@pytest.mark.parametrize("motor_bd", ["postgresql", "mysql", "sqlserver"])
@pytest.mark.parametrize("cifrado", ["verificado", "sin_verificar", "sin_cifrado"])
@pytest.mark.parametrize("servidor", LOCALES)
def test_en_este_equipo_no_se_exige_tls_y_se_ignora_el_modo(
    config: Config, motor_bd: MotorBD, cifrado: Cifrado, servidor: str
) -> None:
    if motor_bd == "sqlserver" and ":" in servidor:
        pytest.skip("SQL Server no acepta IPv6 (ver test_sqlserver_rechaza_ipv6)")
    assert not CLAVES_TLS & set(args_de(motor_bd, servidor, cifrado, config))


@pytest.mark.parametrize("servidor", REMOTOS)
@pytest.mark.parametrize(
    ("cifrado", "esperado"),
    [
        ("sin_verificar", {"sslmode": "require"}),
        ("sin_cifrado", {"sslmode": "prefer"}),
    ],
)
def test_postgresql_remoto_segun_el_modo(
    config: Config, servidor: str, cifrado: Cifrado, esperado: dict[str, str]
) -> None:
    args = args_de("postgresql", servidor, cifrado, config)
    assert {k: v for k, v in args.items() if k.startswith("ssl")} == esperado
    assert "-c default_transaction_read_only=on" in args["options"]  # sigue en solo lectura


@pytest.mark.parametrize("servidor", REMOTOS)
def test_postgresql_verificado_usa_los_certificados_raiz_del_sistema(
    config: Config, servidor: str
) -> None:
    args = args_de("postgresql", servidor, "verificado", config)
    assert args["sslmode"] == "verify-full"
    assert args["sslrootcert"] == bd.certificados_sistema(config)


def test_los_certificados_del_sistema_se_exportan_a_un_pem_que_libpq_puede_leer(
    config: Config,
) -> None:
    import ssl

    if not ssl.create_default_context().get_ca_certs():
        pytest.skip("Este sistema no lista sus certificados raíz (se usa `system`)")
    ruta = Path(bd.certificados_sistema(config))
    assert ruta.parent == config.archivo_conexiones.parent
    texto = ruta.read_text(encoding="ascii")
    assert texto.count("-----BEGIN CERTIFICATE-----") >= 1
    # El archivo exportado lo acepta OpenSSL como almacén de certificados raíz.
    ssl.create_default_context(cafile=str(ruta))
    # Una segunda llamada no lo reescribe si no cambió.
    antes = ruta.stat().st_mtime_ns
    assert bd.certificados_sistema(config) == str(ruta)
    assert ruta.stat().st_mtime_ns == antes


def test_varios_hilos_exportan_los_certificados_a_la_vez_sin_error(config: Config) -> None:
    import ssl
    import threading

    if not ssl.create_default_context().get_ca_certs():
        pytest.skip("Este sistema no lista sus certificados raíz (se usa `system`)")
    resultados: list[str] = []
    errores: list[BaseException] = []

    def exportar() -> None:
        try:
            resultados.append(bd.certificados_sistema(config))
        except BaseException as e:  # noqa: BLE001 (se informa en la aserción)
            errores.append(e)

    hilos = [threading.Thread(target=exportar) for _ in range(8)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=30)
    assert not errores and len(set(resultados)) == 1
    carpeta = config.archivo_conexiones.parent
    assert not list(carpeta.glob("*.tmp"))  # no quedan temporales
    ssl.create_default_context(cafile=resultados[0])


def test_si_no_se_puede_escribir_el_archivo_de_certificados_da_un_error_claro(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ssl
    import tempfile

    if not ssl.create_default_context().get_ca_certs():
        pytest.skip("Este sistema no lista sus certificados raíz (se usa `system`)")

    def falla(*_a: object, **_k: object) -> None:
        raise PermissionError("acceso denegado a C:/ruta/secreta")

    monkeypatch.setattr(tempfile, "NamedTemporaryFile", falla)
    with pytest.raises(ConexionFallida, match="certificados") as error:
        bd.certificados_sistema(config)
    assert "secreta" not in error.value.detalle
    assert error.value.__cause__ is None


def test_un_archivo_de_certificados_danado_se_reescribe(config: Config) -> None:
    import ssl

    if not ssl.create_default_context().get_ca_certs():
        pytest.skip("Este sistema no lista sus certificados raíz (se usa `system`)")
    ruta = Path(bd.certificados_sistema(config))
    ruta.write_bytes(b"\xff\xfe basura que no es ASCII")
    assert bd.certificados_sistema(config) == str(ruta)
    assert ruta.read_text(encoding="ascii").startswith("-----BEGIN CERTIFICATE-----")


def test_sin_certificados_listados_se_usa_system(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ssl

    monkeypatch.setattr(ssl.SSLContext, "get_ca_certs", lambda *_a, **_k: [])
    assert bd.certificados_sistema(config) == "system"


@pytest.mark.parametrize("servidor", ["::1", "2001:db8::1", "fe80::1"])
@pytest.mark.parametrize("cifrado", ["verificado", "sin_verificar", "sin_cifrado"])
def test_sqlserver_rechaza_ipv6(config: Config, servidor: str, cifrado: Cifrado) -> None:
    with pytest.raises(ParametroInvalido, match="IPv4") as error:
        args_de("sqlserver", servidor, cifrado, config)
    assert servidor not in error.value.detalle


def test_la_libpq_incluida_admite_sslrootcert_system() -> None:
    import psycopg

    assert psycopg.pq.version() >= 160000


@pytest.mark.parametrize("servidor", REMOTOS)
def test_mysql_verificado_verifica_certificado_y_nombre_con_los_certificados_del_sistema(
    config: Config, servidor: str
) -> None:
    import ssl

    args = args_de("mysql", servidor, "verificado", config)
    contexto = args["ssl"]
    assert isinstance(contexto, ssl.SSLContext)
    assert contexto.verify_mode == ssl.CERT_REQUIRED and contexto.check_hostname is True
    assert "ssl_disabled" not in args and "ssl_ca" not in args
    assert args["init_command"] == "SET SESSION TRANSACTION READ ONLY"


@pytest.mark.parametrize("servidor", REMOTOS)
def test_mysql_sin_verificar_usa_tls_sin_comprobar_el_certificado(
    config: Config, servidor: str
) -> None:
    import ssl

    contexto = args_de("mysql", servidor, "sin_verificar", config)["ssl"]
    assert isinstance(contexto, ssl.SSLContext)
    assert contexto.verify_mode == ssl.CERT_NONE and contexto.check_hostname is False


@pytest.mark.parametrize("servidor", REMOTOS)
def test_mysql_sin_cifrado_desactiva_tls(config: Config, servidor: str) -> None:
    args = args_de("mysql", servidor, "sin_cifrado", config)
    assert args["ssl_disabled"] is True and "ssl" not in args


@pytest.mark.parametrize("servidor", REMOTOS_SQLSERVER)
def test_sqlserver_sin_verificar_exige_cifrado_y_sin_cifrado_no_lo_exige(
    config: Config, servidor: str
) -> None:
    assert args_de("sqlserver", servidor, "sin_verificar", config)["encryption"] == "require"
    assert args_de("sqlserver", servidor, "sin_cifrado", config)["encryption"] == "request"


@pytest.mark.parametrize("servidor", REMOTOS_SQLSERVER)
def test_sqlserver_verificado_remoto_se_rechaza_con_una_frase_clara(
    config: Config, servidor: str
) -> None:
    with pytest.raises(ParametroInvalido, match="Cifrado sin verificar el certificado") as error:
        args_de("sqlserver", servidor, "verificado", config)
    assert error.value.estado == 400
    assert servidor not in error.value.detalle and "\n" not in error.value.detalle
    with pytest.raises(ParametroInvalido):
        bd.crear_motor(conexion_de("sqlserver", 1, servidor, "verificado"), CLAVE, config)


def test_sqlserver_verificado_en_este_equipo_no_se_rechaza(config: Config) -> None:
    bd.crear_motor(conexion_de("sqlserver", 1433, "127.0.0.1", "verificado"), CLAVE, config)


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
    # Sin la excepción original del driver, ni como causa ni como contexto (S-4).
    assert error.value.__cause__ is None and error.value.__context__ is None
    assert CLAVE not in caplog.text


def test_listar_tablas_con_servidor_inexistente_tambien_responde_conexion_fallida(
    config: Config,
) -> None:
    motor = bd.crear_motor(conexion_de("mysql", puerto_cerrado()), CLAVE, config)
    with pytest.raises(ConexionFallida) as error:
        bd.listar_tablas(motor)
    # N-3: el mensaje cubre también la falta de permiso para ver las tablas.
    assert error.value.detalle == bd.MSG_NO_LISTA and "permiso" in bd.MSG_NO_LISTA
    assert error.value.__context__ is None and error.value.__cause__ is None


def test_probar_con_sqlite_correcto(tmp_path: Path) -> None:
    ruta = tmp_path / "a.sqlite"
    sqlite_con(ruta, ["CREATE TABLE t (a INTEGER)"], [])
    bd.probar(motor_sqlite(ruta))


# --- listado de tablas ------------------------------------------------------------------------


def _inspector(dialecto: str, esquemas: list[str]) -> Any:
    return SimpleNamespace(
        dialect=SimpleNamespace(name=dialecto),
        get_schema_names=lambda: esquemas,
        default_schema_name="ventas",
    )


def test_esquemas_de_sistema_se_excluyen_segun_el_motor() -> None:
    pg = ["public", "ventas", "information_schema", "pg_catalog", "pg_toast", "pg_temp_3"]
    pg += ["pg_toast_temp_3", "PG_CATALOG"]
    assert bd._esquemas(_inspector("postgresql", pg)) == ["public", "ventas"]
    ms = ["dbo", "INFORMATION_SCHEMA", "sys", "guest", "db_datareader", "db_owner", "Ventas"]
    assert bd._esquemas(_inspector("mssql", ms)) == ["dbo", "Ventas"]
    # En MySQL solo la base de la conexión.
    mysql = ["ventas", "mysql", "sys", "otra_base"]
    assert bd._esquemas(_inspector("mysql", mysql)) == ["ventas"]


def test_un_esquema_de_usuario_con_nombre_de_sistema_de_otro_motor_si_se_lista() -> None:
    # S-2 del revisor: `sys` es del sistema en SQL Server, no en PostgreSQL; `db_*` es del sistema
    # solo para los nueve roles fijos de SQL Server.
    assert bd._esquemas(_inspector("postgresql", ["sys", "db_propio", "guest", "pg_temporal"])) == [
        "sys",
        "db_propio",
        "guest",
        "pg_temporal",
    ]
    assert bd._esquemas(
        _inspector("mssql", ["db_ventas", "dbo", "db_datawriter", "pg_catalog"])
    ) == [
        "db_ventas",
        "dbo",
        "pg_catalog",
    ]


@pytest.mark.parametrize(
    "rol",
    [
        "db_owner",
        "db_accessadmin",
        "db_securityadmin",
        "db_ddladmin",
        "db_backupoperator",
        "db_datareader",
        "db_datawriter",
        "db_denydatareader",
        "db_denydatawriter",
    ],
)
def test_los_nueve_roles_fijos_de_sql_server_no_se_listan(rol: str) -> None:
    assert bd._esquemas(_inspector("mssql", ["dbo", rol])) == ["dbo"]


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


# --- columnas binarias por tipos públicos ------------------------------------------------------


def test_los_binarios_se_detectan_por_tipos_publicos_en_todos_los_motores() -> None:
    from sqlalchemy.dialects import mssql, mysql, postgresql
    from sqlalchemy.sql import sqltypes

    binarios = [
        sqltypes.LargeBinary(),
        sqltypes.BLOB(),
        sqltypes.BINARY(16),
        sqltypes.VARBINARY(16),
        postgresql.BYTEA(),
        mysql.LONGBLOB(),
        mysql.TINYBLOB(),
        mssql.IMAGE(),
        mssql.VARBINARY("max"),
        mssql.TIMESTAMP(),  # rowversion: 8 bytes
    ]
    for tipo in binarios:
        assert bd._clase(tipo) == "binario", tipo
    for otro in (sqltypes.String(), sqltypes.Text(), sqltypes.NullType(), sqltypes.Integer()):
        assert bd._clase(otro) != "binario", otro


def test_un_tipo_sin_equivalente_en_python_no_es_binario() -> None:
    from sqlalchemy.sql import sqltypes

    class SinPython(sqltypes.TypeEngine[Any]):
        @property
        def python_type(self) -> type:
            raise NotImplementedError

    assert bd._es_binario(SinPython()) is False


# --- columnas repetidas en distinto caso -------------------------------------------------------


def test_las_columnas_repetidas_en_distinto_caso_se_renombran_y_se_informan(
    tmp_path: Path, con: duckdb.DuckDBPyConnection, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy.engine import reflection
    from sqlalchemy.sql import sqltypes

    ruta = tmp_path / "t.sqlite"
    sqlite_con(ruta, ["CREATE TABLE t (ID INTEGER)"], [("INSERT INTO t VALUES (?)", (5,))])
    # SQLite no admite dos columnas que solo difieren en mayúsculas, pero PostgreSQL sí: se
    # simula la lista del inspector (ambas leen la misma columna).
    monkeypatch.setattr(
        reflection.Inspector,
        "get_columns",
        lambda *_, **__: [
            {"name": "ID", "type": sqltypes.Integer()},
            {"name": "id", "type": sqltypes.Integer()},
        ],
    )
    copia = bd.copiar_tabla(motor_sqlite(ruta), "main", "t", None, con)
    assert copia.renombradas == [("id", "id_1")]
    assert list(columnas_duckdb(con)) == ["ID", "id_1"]
    assert con.execute("SELECT * FROM datos").fetchall() == [(5, 5)]


def test_sin_columnas_repetidas_no_hay_renombradas(
    tmp_path: Path, con: duckdb.DuckDBPyConnection
) -> None:
    ruta = tmp_path / "t.sqlite"
    sqlite_con(ruta, ["CREATE TABLE t (a INTEGER, b TEXT)"], [])
    assert bd.copiar_tabla(motor_sqlite(ruta), "main", "t", None, con).renombradas == []


# --- tiempo agotado ----------------------------------------------------------------------------


def _envuelto(original: Exception) -> Exception:
    from sqlalchemy.exc import OperationalError

    return OperationalError("SELECT 1", {}, original)


def _error_de_tiempo(motor_bd: str) -> Exception:
    import psycopg.errors
    import pymssql
    import pymysql.err

    if motor_bd == "postgresql":
        return psycopg.errors.QueryCanceled("canceling statement due to statement timeout")
    if motor_bd == "mysql":
        return pymysql.err.OperationalError(2013, "Lost connection to MySQL server (timed out)")
    return pymssql.exceptions.OperationalError(
        (20003, b"DB-Lib error message 20003, severity 6:\nAdaptive Server connection timed out")
    )


@pytest.mark.parametrize("motor_bd", ["postgresql", "mysql", "sqlserver"])
def test_un_tiempo_agotado_da_el_mensaje_propio_sin_el_texto_del_driver(motor_bd: str) -> None:
    def falla() -> None:
        raise _envuelto(_error_de_tiempo(motor_bd))

    with pytest.raises(ConexionFallida) as error:
        bd._sin_filtrar(bd.MSG_NO_LEYO, falla, bd.mensaje_tiempo_agotado(45))
    assert error.value.detalle == (
        "La lectura de la tabla superó el tiempo máximo (45 segundos). Pruebe con una parte de "
        "la tabla o aumente TDS_SEGUNDOS_CONSULTA_BD."
    )
    assert "timed out" not in error.value.detalle and "DB-Lib" not in error.value.detalle
    assert error.value.__context__ is None and error.value.__cause__ is None


def test_codigos_de_tiempo_agotado_de_mysql_y_mariadb() -> None:
    import pymysql.err

    for codigo in (3024, 1969):
        assert bd._es_tiempo_agotado(_envuelto(pymysql.err.OperationalError(codigo, "x")))
    # Perder la conexión por otra causa no es un tiempo agotado.
    assert not bd._es_tiempo_agotado(pymysql.err.OperationalError(2013, "Lost connection"))
    assert not bd._es_tiempo_agotado(pymysql.err.OperationalError(1045, "Access denied"))


def test_otros_fallos_dan_el_mensaje_general_aunque_haya_mensaje_de_tiempo() -> None:
    def falla() -> None:
        raise _envuelto(ValueError("otra cosa"))

    with pytest.raises(ConexionFallida) as error:
        bd._sin_filtrar(bd.MSG_NO_LEYO, falla, bd.mensaje_tiempo_agotado(45))
    assert error.value.detalle == bd.MSG_NO_LEYO


def test_el_mensaje_de_tiempo_sin_segundos_no_deja_parentesis_vacios() -> None:
    assert "()" not in bd.mensaje_tiempo_agotado(None)


def test_copiar_tabla_pasa_los_segundos_al_mensaje(
    tmp_path: Path, con: duckdb.DuckDBPyConnection, monkeypatch: pytest.MonkeyPatch
) -> None:
    ruta = tmp_path / "t.sqlite"
    sqlite_con(ruta, ["CREATE TABLE t (n INTEGER)"], [("INSERT INTO t VALUES (1)", ())])

    def agotada(*_: Any, **__: Any) -> Any:
        raise _envuelto(_error_de_tiempo("postgresql"))

    monkeypatch.setattr(bd, "_a_arrow", agotada)  # falla dentro de la lectura, como un corte
    monkeypatch.setattr(bd, "_a_arrow_o_none", agotada)
    with pytest.raises(ConexionFallida, match=r"\(30 segundos\)"):
        bd.copiar_tabla(motor_sqlite(ruta), "main", "t", None, con, segundos_consulta=30)


# --- solo SQL Server avisa que el usuario puede escribir ---------------------------------------


def test_fuera_de_sql_server_no_se_avisa_de_escritura(tmp_path: Path) -> None:
    ruta = tmp_path / "a.sqlite"
    sqlite_con(ruta, ["CREATE TABLE t (a INTEGER)"], [])
    assert bd.probar(motor_sqlite(ruta)) is False


def test_el_camino_directo_de_arrow_da_lo_mismo_que_convertir_valor_por_valor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import datetime
    import decimal
    import uuid

    filas = [
        (1, 1.5, True, datetime.date(2024, 1, 2), "a", datetime.datetime(2024, 1, 2, 3)),
        (None, None, None, None, None, None),
        # Tipos que no pasan directo: bool en entero, Decimal e int en decimal, datetime en fecha,
        # uuid y dict en texto, fecha ISO en texto para fecha y hora con zona.
        (
            True,
            decimal.Decimal("2.25"),
            False,
            datetime.datetime(2024, 5, 6, 7),
            uuid.UUID(int=1),
            datetime.datetime(2024, 1, 2, 3, tzinfo=datetime.UTC),
        ),
        (3, 4, True, "2024-07-08", {"k": [1, 2]}, "2024-01-02T03:04:05+02:00"),
    ]
    clases = ["int", "float", "bool", "date", "str", "ts"]
    nombres = [f"c{i}" for i in range(len(clases))]
    con_directo = bd._a_arrow(filas, clases, nombres)
    monkeypatch.setattr(bd, "_TIPOS_DIRECTOS", {})
    solo_conversores = bd._a_arrow(filas, clases, nombres)
    assert con_directo.equals(solo_conversores)
    assert con_directo.column("c0").to_pylist() == [1, None, 1, 3]

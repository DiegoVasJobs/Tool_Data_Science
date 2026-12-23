"""Bases de datos en servidores (PostgreSQL, MySQL/MariaDB y SQL Server), en solo lectura.

Ver ADR 0004. La herramienta no ejecuta SQL libre: solo el `SELECT` que arma aquí, con nombres que
salen de la lista del inspector de SQLAlchemy y citados por SQLAlchemy. Las filas pasan por lotes
de Arrow a la tabla `datos` de DuckDB, sin cargar la tabla completa en memoria.

Los errores del driver nunca salen tal cual: su texto puede incluir el servidor, el usuario o
parte de la contraseña. Se responde siempre con una frase fija, lanzada fuera del `except` para que
la excepción nueva no arrastre la original (`__context__` y `__cause__` quedan vacíos).
"""

import datetime
import ipaddress
import json
import re
import ssl
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

import duckdb
import pyarrow as pa
from sqlalchemy import URL, Engine, create_engine, inspect, select, text
from sqlalchemy import column as sa_column
from sqlalchemy import table as sa_table
from sqlalchemy.engine import Inspector
from sqlalchemy.pool import NullPool
from sqlalchemy.sql import sqltypes

from app.config import Config
from app.errores import ArchivoInvalido, ConexionFallida, ErrorUsuario, ParametroInvalido
from app.esquemas import Cifrado, Conexion, MotorBD, TablaBD

SEGUNDOS_CONEXION = 10
FILAS_POR_LOTE = 50_000
_DRIVERS: dict[MotorBD, str] = {
    "postgresql": "postgresql+psycopg",
    "mysql": "mysql+pymysql",
    "sqlserver": "mssql+pymssql",
}
# Esquemas del sistema que no se listan, por motor (en minúsculas). Un esquema de usuario con el
# mismo nombre en otro motor (por ejemplo `sys` en PostgreSQL) sí se lista.
_SISTEMA_POSTGRESQL = {"information_schema", "pg_catalog", "pg_toast"}
_TEMPORALES_POSTGRESQL = re.compile(r"pg_(toast_)?temp_\d+")
_SISTEMA_SQLSERVER = {
    "information_schema",
    "sys",
    "guest",
    # Roles fijos de la base: SQL Server crea un esquema con el nombre de cada uno.
    "db_owner",
    "db_accessadmin",
    "db_securityadmin",
    "db_ddladmin",
    "db_backupoperator",
    "db_datareader",
    "db_datawriter",
    "db_denydatareader",
    "db_denydatawriter",
}
MSG_NO_CONECTO = "No se pudo conectar: revise servidor, puerto, usuario y contraseña."
MSG_NO_LISTA = (
    "No se pudo leer la lista de tablas: revise la conexión y que el usuario tenga permiso "
    "para verlas."
)
MSG_NO_LEYO = (
    "No se pudo leer la tabla de la base. Revise que la conexión siga activa y que el usuario "
    "tenga permiso de lectura."
)
MSG_SQLSERVER_SIN_VERIFICAR = (
    "SQL Server no permite verificar el certificado desde esta herramienta: elija «Cifrado sin "
    "verificar el certificado»."
)
AVISO_PUEDE_ESCRIBIR = (
    "Este usuario puede modificar la base. La herramienta solo lee, pero conviene usar un usuario "
    "con permiso solo de lectura (db_datareader)."
)

T = TypeVar("T")


def mensaje_tiempo_agotado(segundos: int | None) -> str:
    cuanto = f" ({segundos} segundos)" if segundos else ""
    return (
        f"La lectura de la tabla superó el tiempo máximo{cuanto}. Pruebe con una parte de la "
        "tabla o aumente TDS_SEGUNDOS_CONSULTA_BD."
    )


def _es_tiempo_agotado(error: BaseException) -> bool:
    """Reconoce por el tipo de error del driver que una consulta superó el tiempo máximo.

    Solo mira códigos y tipos, nunca se muestra su texto. Se importan los drivers aquí para no
    cargarlos si no se usan.
    """
    original = getattr(error, "orig", error)  # SQLAlchemy envuelve el error del driver en `orig`
    import psycopg.errors
    import pymssql
    import pymysql.err

    if isinstance(original, psycopg.errors.QueryCanceled):  # statement_timeout
        return True
    if isinstance(original, pymysql.err.OperationalError) and original.args:
        codigo = original.args[0]
        # 3024: MySQL max_execution_time; 1969: MariaDB max_statement_time; 2013: se perdió la
        # conexión, y solo cuenta si fue por `read_timeout` (el texto del driver dice «timed out»).
        return bool(
            codigo in (3024, 1969) or (codigo == 2013 and "timed out" in str(original).lower())
        )
    # FreeTDS: «DB-Lib error message 20003 ... Adaptive Server connection timed out» (SYBETIME).
    return isinstance(original, pymssql.exceptions.OperationalError) and "20003" in str(original)


def _sin_filtrar(mensaje: str, accion: Callable[[], T], mensaje_tiempo: str | None = None) -> T:
    """Ejecuta `accion` y convierte cualquier fallo del driver o de SQLAlchemy en una frase fija.

    Se captura `Exception` a propósito: algunos drivers lanzan errores propios sin envolver y su
    texto puede traer datos de acceso. El error nuevo se lanza FUERA del bloque `except`: dentro,
    Python lo encadenaría con el original (`__context__`) y el traceback lo mostraría.
    """
    tiempo = False
    try:
        return accion()
    except ErrorUsuario:
        raise
    except Exception as error:
        tiempo = _es_tiempo_agotado(error)
    raise ConexionFallida(mensaje_tiempo if tiempo and mensaje_tiempo else mensaje)


# --- Cifrado (TLS) ---------------------------------------------------------------------------


def es_local(servidor: str) -> bool:
    """True si el servidor es este equipo (localhost o una dirección de loopback)."""
    nombre = servidor.strip().lower().removesuffix(".")
    if nombre == "localhost":
        return True
    try:
        direccion = ipaddress.ip_address(nombre)
    except ValueError:
        return False
    if isinstance(direccion, ipaddress.IPv6Address) and direccion.ipv4_mapped is not None:
        direccion = direccion.ipv4_mapped
    return direccion.is_loopback


MSG_SQLSERVER_IPV6 = (
    "En SQL Server escriba el nombre del equipo o una dirección IPv4: el driver no admite IPv6."
)


def validar_cifrado(conexion: Conexion) -> None:
    """Rechaza combinaciones que el driver no puede cumplir.

    - SQL Server (FreeTDS) no verifica el certificado: el modo verificado no se acepta en un
      servidor remoto. No se promete una verificación que no ocurre.
    - pymssql arma el servidor como `host:puerto`; con una dirección IPv6 eso es ambiguo.
    """
    if conexion.motor == "sqlserver" and ":" in conexion.servidor:
        raise ParametroInvalido(MSG_SQLSERVER_IPV6)
    if (
        conexion.motor == "sqlserver"
        and conexion.cifrado == "verificado"
        and not es_local(conexion.servidor)
    ):
        raise ParametroInvalido(MSG_SQLSERVER_SIN_VERIFICAR)


_TLS_POSTGRESQL: dict[Cifrado, dict[str, str]] = {
    "sin_verificar": {"sslmode": "require"},
    "sin_cifrado": {"sslmode": "prefer"},  # TLS si el servidor lo ofrece, si no sin cifrar
}


_LOCK_CERTIFICADOS = threading.Lock()
MSG_SIN_CERTIFICADOS = (
    "No se pudieron preparar los certificados para cifrar la conexión. Revise que la carpeta de "
    "datos se pueda escribir, o elija «Cifrada sin comprobar el certificado»."
)


def certificados_sistema(config: Config) -> str:
    """Valor de `sslrootcert` de libpq con los certificados raíz del sistema.

    libpq con `system` lee el archivo por defecto de OpenSSL, que en Windows no existe
    (`C:\\Program Files\\Common Files\\SSL\\cert.pem`): la verificación fallaría siempre. Python sí
    lee el almacén de Windows (`ssl.create_default_context`): se exportan esos certificados a un
    PEM en `datos/.tds/` y se usa ese archivo. Si Python no expone ninguno (en Linux se cargan
    desde una carpeta, sin listarlos), se usa `system`, que ahí sí funciona.
    """
    der = ssl.create_default_context().get_ca_certs(binary_form=True)
    if not der:
        return "system"
    # Con binary_form=True cada elemento es `bytes`; el tipo declarado incluye `dict`.
    pem = "".join(ssl.DER_cert_to_PEM_cert(c) for c in der)  # type: ignore[arg-type]
    archivo = config.archivo_conexiones.parent / "certificados_sistema.pem"
    # Hasta 4 operaciones con bases corren a la vez: un solo hilo escribe el archivo, con un
    # temporal propio en la misma carpeta y reemplazo atómico.
    with _LOCK_CERTIFICADOS:
        try:
            archivo.parent.mkdir(parents=True, exist_ok=True)
            # Se comparan bytes: un archivo dañado (no ASCII) no falla al leerse, se reescribe.
            if not archivo.is_file() or archivo.read_bytes() != pem.encode("ascii"):
                # En binario: en modo texto Windows escribe \r\n y la comparación fallaría.
                with tempfile.NamedTemporaryFile(
                    "wb", dir=archivo.parent, suffix=".tmp", delete=False
                ) as f:
                    f.write(pem.encode("ascii"))
                Path(f.name).replace(archivo)
        except OSError:
            raise ConexionFallida(MSG_SIN_CERTIFICADOS) from None
    return str(archivo)


def _tls_mysql(cifrado: Cifrado) -> dict[str, Any]:
    if cifrado == "sin_cifrado":
        return {"ssl_disabled": True}
    # Contexto propio: con `ssl_verify_*` y sin `ssl_ca`, PyMySQL no comprueba el nombre del
    # servidor. `create_default_context` carga los certificados del sistema y comprueba ambos.
    contexto = ssl.create_default_context()
    if cifrado == "sin_verificar":
        contexto.check_hostname = False
        contexto.verify_mode = ssl.CERT_NONE
    return {"ssl": contexto}


def parametros_motor(
    conexion: Conexion, contrasena: str | None, config: Config
) -> tuple[URL, dict[str, Any]]:
    """URL y `connect_args` de cada motor: solo lectura, tiempos máximos y cifrado (ADR 0004).

    Con un servidor de este equipo no se exige TLS (los datos no pasan por la red) y se ignora
    `cifrado`; con uno remoto, `cifrado` decide.
    """
    validar_cifrado(conexion)
    url = URL.create(
        _DRIVERS[conexion.motor],
        username=conexion.usuario,
        password=contrasena or None,
        host=conexion.servidor,
        port=conexion.puerto,
        database=conexion.base,
    )
    segundos = config.segundos_consulta_bd
    remoto = not es_local(conexion.servidor)
    args: dict[str, Any]
    if conexion.motor == "postgresql":
        args = {
            "connect_timeout": SEGUNDOS_CONEXION,
            "options": (
                f"-c default_transaction_read_only=on -c statement_timeout={segundos * 1000}"
            ),
        }
        if remoto and conexion.cifrado == "verificado":
            args.update(sslmode="verify-full", sslrootcert=certificados_sistema(config))
        elif remoto:
            args.update(_TLS_POSTGRESQL[conexion.cifrado])
    elif conexion.motor == "mysql":
        args = {
            "connect_timeout": SEGUNDOS_CONEXION,
            "read_timeout": segundos,
            "init_command": "SET SESSION TRANSACTION READ ONLY",
        }
        if remoto:
            args.update(_tls_mysql(conexion.cifrado))
    else:
        # SQL Server no tiene solo lectura de sesión: la herramienta solo ejecuta los SELECT que
        # arma y termina cada conexión con ROLLBACK.
        args = {"login_timeout": SEGUNDOS_CONEXION, "timeout": segundos}
        if remoto:
            # FreeTDS cifra pero no verifica el certificado (`validar_cifrado` ya rechazó el modo
            # verificado). `request`: cifra si el servidor lo ofrece, sin exigirlo.
            args["encryption"] = "require" if conexion.cifrado == "sin_verificar" else "request"
    return url, args


def crear_motor(conexion: Conexion, contrasena: str | None, config: Config) -> Engine:
    """Motor de SQLAlchemy en solo lectura y con tiempos máximos, sin pool de conexiones.

    Cada operación abre su conexión y se desecha el motor al terminar (`motor.dispose()`).
    """
    url, args = parametros_motor(conexion, contrasena, config)
    return _sin_filtrar(
        MSG_NO_CONECTO, lambda: create_engine(url, poolclass=NullPool, connect_args=args)
    )


# SQL Server no tiene solo lectura de sesión: se consulta si el usuario podría escribir.
_PUEDE_ESCRIBIR_SQLSERVER = text(
    """
    SELECT CASE WHEN
        COALESCE(IS_SRVROLEMEMBER('sysadmin'), 0) = 1
        OR COALESCE(IS_MEMBER('db_owner'), 0) = 1
        OR COALESCE(IS_MEMBER('db_datawriter'), 0) = 1
        OR COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'INSERT'), 0) = 1
        OR COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'UPDATE'), 0) = 1
        OR COALESCE(HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'DELETE'), 0) = 1
    THEN 1 ELSE 0 END
    """
)


def _puede_escribir(conexion: Any) -> bool:
    """Solo SQL Server; en los otros motores la sesión ya es de solo lectura. Nunca bloquea."""
    if conexion.dialect.name != "mssql":
        return False
    try:
        return bool(conexion.execute(_PUEDE_ESCRIBIR_SQLSERVER).scalar())
    except Exception:  # noqa: BLE001 (es solo un aviso: si no se puede saber, no se avisa)
        return False


def probar(motor: Engine) -> bool:
    """Abre una conexión y ejecuta una consulta trivial. Lanza ConexionFallida si no responde.

    Devuelve True si el usuario puede escribir en la base (solo se averigua en SQL Server).
    """

    def abrir() -> bool:
        with motor.connect() as conexion:
            conexion.execute(select(1))
            escribe = _puede_escribir(conexion)
            conexion.rollback()
            return escribe

    return _sin_filtrar(MSG_NO_CONECTO, abrir)


def _es_esquema_de_sistema(dialecto: str, esquema: str) -> bool:
    nombre = esquema.lower()
    if dialecto == "mssql":
        return nombre in _SISTEMA_SQLSERVER
    return nombre in _SISTEMA_POSTGRESQL or bool(_TEMPORALES_POSTGRESQL.fullmatch(nombre))


def _esquemas(inspector: Inspector) -> list[str]:
    if inspector.dialect.name == "mysql":
        # En MySQL el «esquema» es la base: solo la de la conexión.
        actual = inspector.default_schema_name
        return [actual] if actual else []
    dialecto = inspector.dialect.name
    return [e for e in inspector.get_schema_names() if not _es_esquema_de_sistema(dialecto, e)]


def listar_tablas(motor: Engine) -> list[TablaBD]:
    """Tablas y vistas (en PostgreSQL, también las materializadas), sin esquemas del sistema."""

    def leer() -> list[TablaBD]:
        with motor.connect() as conexion:
            inspector = inspect(conexion)
            encontradas: set[tuple[str, str]] = set()
            for esquema in _esquemas(inspector):
                nombres = [
                    *inspector.get_table_names(schema=esquema),
                    *inspector.get_view_names(schema=esquema),
                ]
                if inspector.dialect.name == "postgresql":
                    nombres += inspector.get_materialized_view_names(schema=esquema)
                encontradas.update((esquema, n) for n in nombres)
            conexion.rollback()
        return [TablaBD(esquema=e, nombre=n) for e, n in sorted(encontradas)]

    return _sin_filtrar(MSG_NO_LISTA, leer)


# --- Copia a DuckDB --------------------------------------------------------------------------


@dataclass(frozen=True)
class ResultadoCopia:
    filas: int
    hay_mas: bool  # la tabla tiene más filas que el límite pedido
    binarias: list[str]  # columnas que no se copiaron por ser binarias
    renombradas: list[tuple[str, str]]  # (nombre en la base, nombre en DuckDB) si cambió
    puede_escribir: bool  # el usuario tiene permiso de escritura (solo se averigua en SQL Server)


def _es_binario(tipo: Any) -> bool:
    """Binarios por tipos públicos de SQLAlchemy (BYTEA, BLOB, BINARY, VARBINARY, IMAGE, etc.)."""
    if isinstance(tipo, sqltypes.LargeBinary | sqltypes.BINARY | sqltypes.VARBINARY):
        return True
    try:
        return bool(tipo.python_type is bytes)
    except NotImplementedError:  # tipos sin equivalente en Python (por ejemplo NullType)
        return False


def _clase(tipo: Any) -> str:
    """Clase de copia de una columna según su tipo de SQLAlchemy."""
    if _es_binario(tipo):
        return "binario"
    if isinstance(tipo, sqltypes.Boolean):
        return "bool"
    if isinstance(tipo, sqltypes.Integer):
        return "int"
    if isinstance(tipo, sqltypes.Numeric | sqltypes.Float):  # Float y Double no son Numeric
        return "float"
    if isinstance(tipo, sqltypes.DateTime):
        return "ts"
    if isinstance(tipo, sqltypes.Date):
        return "date"
    return "str"


_TIPO_ARROW: dict[str, pa.DataType] = {
    "int": pa.int64(),
    "float": pa.float64(),
    "bool": pa.bool_(),
    "date": pa.date32(),
    "ts": pa.timestamp("us"),
    "str": pa.string(),
}


def _a_texto(v: Any) -> str:
    if isinstance(v, dict | list):
        return json.dumps(v, ensure_ascii=False, default=str)
    return str(v)


def _a_fecha(v: Any) -> datetime.date:
    if isinstance(v, str):
        return datetime.date.fromisoformat(v)
    return v.date() if isinstance(v, datetime.datetime) else v  # type: ignore[no-any-return]


def _a_ts(v: Any) -> datetime.datetime:
    if isinstance(v, str):
        v = datetime.datetime.fromisoformat(v)
    elif not isinstance(v, datetime.datetime):
        v = datetime.datetime(v.year, v.month, v.day)
    if v.tzinfo is not None:  # con zona horaria: se guarda en UTC
        v = v.astimezone(datetime.UTC).replace(tzinfo=None)
    return v  # type: ignore[no-any-return]


_CONVERSORES: dict[str, Callable[[Any], Any]] = {
    "int": int,
    "float": float,
    "bool": bool,
    "date": _a_fecha,
    "ts": _a_ts,
    "str": _a_texto,
}


# Tipos de Python que Arrow toma tal cual para cada clase, sin convertir valor por valor (la
# conversión en Python era ~30 % del tiempo de copia). `type(v)` exacto: un bool no pasa como int
# ni un datetime como date, y van por el conversor como antes.
_TIPOS_DIRECTOS: dict[str, frozenset[type]] = {
    "int": frozenset({int, type(None)}),
    "float": frozenset({float, type(None)}),
    "bool": frozenset({bool, type(None)}),
    "date": frozenset({datetime.date, type(None)}),
    "str": frozenset({str, type(None)}),
}


def _a_arrow(filas: list[Any], clases: list[str], nombres: list[str]) -> pa.Table:
    """Lote de filas de la base → tabla de Arrow con el esquema fijo de las columnas."""
    esquema = pa.schema([(n, _TIPO_ARROW[c]) for n, c in zip(nombres, clases, strict=True)])
    columnas = list(zip(*filas, strict=True))
    arreglos = []
    for valores, clase in zip(columnas, clases, strict=True):
        if set(map(type, valores)) <= _TIPOS_DIRECTOS.get(clase, frozenset()):
            arreglos.append(pa.array(valores, _TIPO_ARROW[clase]))
            continue
        conv = _CONVERSORES[clase]
        valores_convertidos = [None if v is None else conv(v) for v in valores]
        arreglos.append(pa.array(valores_convertidos, _TIPO_ARROW[clase]))
    return pa.Table.from_arrays(arreglos, schema=esquema)


def copiar_tabla(
    motor: Engine,
    esquema: str,
    tabla: str,
    limite: int | None,
    con: duckdb.DuckDBPyConnection,
    segundos_consulta: int | None = None,
) -> ResultadoCopia:
    """Crea `datos` en `con` con la tabla `esquema.tabla` (ya validada contra `listar_tablas`).

    `limite` = cuántas filas copiar (las primeras que entrega la base); None = todas. Se piden
    `limite + 1` para saber si hay más, sin `count(*)`. Se lee por partes de 50.000 filas: en
    los tres motores (también pymssql, medido con 300.000 y 600.000 filas) el pico de memoria
    no crece con el tamaño de la tabla.

    La copia no se puede cancelar desde la interfaz: dura hasta terminar o hasta el tiempo
    máximo de consulta (`segundos_consulta`, que se nombra en el error si se supera).

    Si falla a mitad, `datos` queda a medias en `con`: quien llama debe cerrar `con` (lo hace
    `GestorDataset._abrir`, que antes ya cerró el archivo anterior; no queda nada abierto).
    """

    def leer() -> ResultadoCopia:
        with motor.connect() as conexion:
            columnas = inspect(conexion).get_columns(tabla, schema=esquema)
            binarias = [str(c["name"]) for c in columnas if _clase(c["type"]) == "binario"]
            copiadas = [c for c in columnas if _clase(c["type"]) != "binario"]
            if not copiadas:
                raise ArchivoInvalido(
                    f"No se pudo leer la tabla «{esquema}.{tabla}»: no tiene columnas."
                )
            nombres = [str(c["name"]) for c in copiadas]
            clases = [_clase(c["type"]) for c in copiadas]
            consulta = select(
                sa_table(
                    tabla, *[sa_column(c["name"], c["type"]) for c in copiadas], schema=esquema
                )
            )
            if limite is not None:
                consulta = consulta.limit(limite + 1)
            consulta = consulta.execution_options(stream_results=True, yield_per=FILAS_POR_LOTE)

            # `datos` se crea vacía con el esquema fijo; así existe aunque la tabla no tenga filas.
            vacia = pa.Table.from_arrays(
                [pa.array([], _TIPO_ARROW[c]) for c in clases],
                schema=pa.schema(
                    [(n, _TIPO_ARROW[c]) for n, c in zip(nombres, clases, strict=True)]
                ),
            )
            _ejecutar(con, "CREATE TABLE datos AS SELECT * FROM lote_bd", vacia)
            # DuckDB no distingue mayúsculas en las columnas: `ID` e `id` pasan a `ID` e `id_1`.
            en_duckdb = [str(f[0]) for f in con.execute("DESCRIBE datos").fetchall()]
            renombradas = [(a, b) for a, b in zip(nombres, en_duckdb, strict=True) if a != b]

            # Antes de la consulta de datos: con «una parte» el resultado queda sin agotar y pymssql
            # no admite otra consulta en esa conexión.
            escribe = _puede_escribir(conexion)
            total = 0
            hay_mas = False
            for parte in conexion.execute(consulta).partitions():
                filas = list(parte)
                if limite is not None and total + len(filas) > limite:
                    filas = filas[: limite - total]
                    hay_mas = True
                if filas:
                    lote = _a_arrow_o_none(filas, clases, nombres)
                    if lote is None:  # sin `except`: el error nuevo no arrastra el valor original
                        raise ArchivoInvalido(
                            f"No se pudo copiar la tabla «{esquema}.{tabla}»: un valor no "
                            "coincide con el tipo de su columna."
                        )
                    _ejecutar(con, "INSERT INTO datos SELECT * FROM lote_bd", lote)
                    total += len(filas)
                if hay_mas:
                    break
            conexion.rollback()
        return ResultadoCopia(total, hay_mas, binarias, renombradas, escribe)

    return _sin_filtrar(MSG_NO_LEYO, leer, mensaje_tiempo_agotado(segundos_consulta))


def _a_arrow_o_none(filas: list[Any], clases: list[str], nombres: list[str]) -> pa.Table | None:
    """Como `_a_arrow`, pero devuelve None si un valor no coincide con el tipo de su columna."""
    try:
        return _a_arrow(filas, clases, nombres)
    except (ValueError, TypeError, ArithmeticError, pa.ArrowException):
        return None


def _ejecutar(con: duckdb.DuckDBPyConnection, sql: str, lote: pa.Table) -> None:
    con.register("lote_bd", lote)
    try:
        con.execute(sql)
    finally:
        con.unregister("lote_bd")

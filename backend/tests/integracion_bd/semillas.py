"""Datos ficticios de las bases de prueba: destinos por motor y semillas idempotentes.

Todo es inventado y determinista (semilla fija). Se crea con una conexión de administración
(sin solo lectura) y se borra y vuelve a crear cada vez.
"""

import datetime
import json
import random
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import URL, Engine, create_engine, text

FILAS_PEDIDOS = 2500
FILAS_RARA = 3
NOMBRE_RARO = 'Tabla "Rara" 2'
VISTA = "pedidos_vista"
VACIA = "sin_filas"
COLUMNA_BINARIA = "adjunto"
USUARIO_LECTOR = "tds_lector"  # SQL Server: solo db_datareader (la contraseña es la de las pruebas)
RESUMEN = "pedidos_resumen"  # PostgreSQL: vista materializada
REPETIDAS = "repetidas"  # PostgreSQL: columnas "ID" e "id"
TABLA_CATALOGO = "catalogo"
# Esquemas de usuario con nombre de esquema de sistema de OTRO motor: sí deben listarse.
ESQUEMA_CON_NOMBRE_AJENO = {"postgresql": "sys", "sqlserver": "db_ventas"}
_ESQUEMAS_SISTEMA = {
    "postgresql": {"information_schema", "pg_catalog", "pg_toast"},
    "mysql": {"information_schema", "mysql", "performance_schema", "sys"},
    "sqlserver": {"INFORMATION_SCHEMA", "sys", "guest", "db_owner", "db_datareader"},
}


def esquemas_sistema(motor: str) -> set[str]:
    """Esquemas que la herramienta nunca debe listar en ese motor."""
    return _ESQUEMAS_SISTEMA[motor]


_NOMBRES = ("Ripilo", "Tolmina", "Quenzo", "Burmala", "Zipeto", "Marlinda", "Okapo", "Fruvia")
_APELLIDOS = ("Pipimo", "Zurbal", "Quintopa", "Nerumo", "Talvira", "Bosquelo", "Dimpara")


@dataclass(frozen=True)
class Destino:
    """Dónde está cada base de prueba (ver docker/compose.bd-pruebas.yml)."""

    motor: str
    driver: str
    puerto: int
    base: str
    usuario: str
    esquema: str


DESTINOS = {
    "postgresql": Destino(
        "postgresql", "postgresql+psycopg", 55432, "tds_prueba", "tds_prueba", "ventas"
    ),
    "mysql": Destino("mysql", "mysql+pymysql", 53306, "tds_prueba", "tds_prueba", "tds_prueba"),
    "sqlserver": Destino("sqlserver", "mssql+pymssql", 51433, "tds_prueba", "sa", "ventas"),
}


@dataclass(frozen=True)
class Entorno:
    """Un motor listo para usar: destino más la contraseña de la variable de entorno."""

    destino: Destino
    contrasena: str = field(repr=False)  # no se muestra en los informes de fallos

    @property
    def motor(self) -> str:
        return self.destino.motor

    @property
    def esquema(self) -> str:
        return self.destino.esquema

    def cuerpo(
        self,
        contrasena: str | None = None,
        nombre: str | None = None,
        usuario: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        """Cuerpo de POST /api/conexiones; la contraseña por defecto es la correcta."""
        return {
            "nombre": nombre or f"prueba {self.motor}",
            "motor": self.motor,
            "servidor": "127.0.0.1",
            "puerto": self.destino.puerto,
            "base": self.destino.base,
            "usuario": usuario or self.destino.usuario,
            "contrasena": self.contrasena if contrasena is None else contrasena,
            **extra,
        }

    def motor_admin(self, base: str | None = None) -> Engine:
        url = URL.create(
            self.destino.driver,
            username=self.destino.usuario,
            password=self.contrasena,
            host="127.0.0.1",
            port=self.destino.puerto,
            database=base or self.destino.base,
        )
        if self.motor == "sqlserver":
            return create_engine(url, isolation_level="AUTOCOMMIT", pool_pre_ping=True)
        return create_engine(url, pool_pre_ping=True)


def generar_pedidos(cantidad: int = FILAS_PEDIDOS) -> Iterator[dict[str, Any]]:
    """Pedidos ficticios: mismos valores en cada llamada."""
    azar = random.Random(20261222)  # noqa: S311
    for i in range(1, cantidad + 1):
        yield {
            "id": i,
            "monto": Decimal(azar.randint(100, 9_999_999)) / 100,
            "cliente": f"{azar.choice(_NOMBRES)} {azar.choice(_APELLIDOS)}",
            "fecha": datetime.date(2024, 1, 1) + datetime.timedelta(days=azar.randint(0, 700)),
            "creado": datetime.datetime(2024, 1, 1, azar.randint(0, 23), azar.randint(0, 59), 0)
            + datetime.timedelta(days=azar.randint(0, 700)),
            "activo": azar.random() < 0.6,
            "nota": None if i % 4 == 0 else f"nota {i}",
            "codigo": str(uuid.UUID(int=azar.getrandbits(128), version=4)),
            "datos": json.dumps({"lote": i % 17, "prioridad": ("alta", "baja")[i % 2]}),
            "adjunto": bytes(azar.getrandbits(8) for _ in range(8)),
        }


_TIPOS = {
    "postgresql": {
        "entero": "integer",
        "decimal": "numeric(10,2)",
        "texto": "text",
        "fecha": "date",
        "fecha_hora": "timestamp",
        "booleano": "boolean",
        "binario": "bytea",
    },
    "mysql": {
        "entero": "int",
        "decimal": "decimal(10,2)",
        "texto": "varchar(100)",
        "fecha": "date",
        "fecha_hora": "datetime",
        "booleano": "boolean",
        "binario": "blob",
    },
    "sqlserver": {
        "entero": "int",
        "decimal": "decimal(10,2)",
        "texto": "nvarchar(100)",
        "fecha": "date",
        "fecha_hora": "datetime2(0)",
        "booleano": "bit",
        "binario": "varbinary(16)",
    },
}


def _calificada(motor: Engine, esquema: str, nombre: str) -> str:
    comillas = motor.dialect.identifier_preparer
    return f"{comillas.quote_identifier(esquema)}.{comillas.quote_identifier(nombre)}"


def _crear_base_sqlserver(entorno: Entorno) -> None:
    with entorno.motor_admin(base="master").connect() as con:
        con.execute(text("IF DB_ID('tds_prueba') IS NULL CREATE DATABASE tds_prueba"))


def sembrar(entorno: Entorno) -> None:
    """Crea (o recrea) las tablas, la vista y los datos ficticios del motor."""
    if entorno.motor == "sqlserver":
        _crear_base_sqlserver(entorno)
    motor = entorno.motor_admin()
    try:
        _sembrar(entorno, motor)
        if entorno.motor == "sqlserver":
            _sembrar_lector(entorno, motor)
    finally:
        motor.dispose()


def _sembrar_lector(entorno: Entorno, motor: Engine) -> None:
    """Login y usuario `tds_lector` de SQL Server, solo con db_datareader (idempotente)."""
    clave = entorno.contrasena.replace("'", "''")
    with motor.connect() as con:
        con.execute(
            text(
                f"IF SUSER_ID('{USUARIO_LECTOR}') IS NULL "
                f"CREATE LOGIN {USUARIO_LECTOR} WITH PASSWORD = '{clave}', CHECK_POLICY = OFF"
            )
        )
        con.execute(
            text(
                f"IF USER_ID('{USUARIO_LECTOR}') IS NULL "
                f"CREATE USER {USUARIO_LECTOR} FOR LOGIN {USUARIO_LECTOR}"
            )
        )
        con.execute(text(f"ALTER ROLE db_datareader ADD MEMBER {USUARIO_LECTOR}"))


def _sembrar_extras(entorno: Entorno, con: Any) -> None:
    """Objetos que solo existen en algunos motores (ver las constantes de arriba)."""
    calificada = lambda esq, nom: _calificada(con.engine, esq, nom)  # noqa: E731
    if entorno.motor == "postgresql":
        con.execute(
            text(
                f"CREATE MATERIALIZED VIEW {calificada(entorno.esquema, RESUMEN)} AS "
                f"SELECT id, cliente FROM {calificada(entorno.esquema, 'pedidos')}"
            )
        )
        repetidas = calificada(entorno.esquema, REPETIDAS)
        con.execute(text(f'CREATE TABLE {repetidas} ("ID" integer PRIMARY KEY, "id" integer)'))
        con.execute(text(f'INSERT INTO {repetidas} ("ID", "id") VALUES (1, 2)'))
    esquema = ESQUEMA_CON_NOMBRE_AJENO.get(entorno.motor)
    if esquema is None:
        return
    if entorno.motor == "postgresql":
        con.execute(text(f"DROP SCHEMA IF EXISTS {esquema} CASCADE"))
        con.execute(text(f"CREATE SCHEMA {esquema}"))
    else:
        con.execute(text(f"IF SCHEMA_ID('{esquema}') IS NULL EXEC('CREATE SCHEMA {esquema}')"))
        con.execute(text(f"DROP TABLE IF EXISTS {calificada(esquema, TABLA_CATALOGO)}"))
    catalogo = calificada(esquema, TABLA_CATALOGO)
    t = _TIPOS[entorno.motor]
    con.execute(text(f"CREATE TABLE {catalogo} (id {t['entero']} PRIMARY KEY)"))
    con.execute(text(f"INSERT INTO {catalogo} (id) VALUES (1)"))


def _sembrar(entorno: Entorno, motor: Engine) -> None:
    t = _TIPOS[entorno.motor]
    esquema = entorno.esquema
    pedidos = _calificada(motor, esquema, "pedidos")
    vista = _calificada(motor, esquema, VISTA)
    vacia = _calificada(motor, esquema, VACIA)
    rara = _calificada(motor, esquema, NOMBRE_RARO)
    con_pg = entorno.motor == "postgresql"
    extra = ", codigo uuid, datos jsonb" if con_pg else ""
    extra_insert = ", codigo, datos" if con_pg else ""
    extra_valores = ", CAST(:codigo AS uuid), CAST(:datos AS jsonb)" if con_pg else ""

    with motor.begin() as con:
        if con_pg:
            con.execute(text(f"DROP SCHEMA IF EXISTS {esquema} CASCADE"))
            con.execute(text(f"CREATE SCHEMA {esquema}"))
        elif entorno.motor == "sqlserver":
            con.execute(text(f"IF SCHEMA_ID('{esquema}') IS NULL EXEC('CREATE SCHEMA {esquema}')"))
        if not con_pg:
            con.execute(text(f"DROP VIEW IF EXISTS {vista}"))
            for tabla in (pedidos, vacia, rara):
                con.execute(text(f"DROP TABLE IF EXISTS {tabla}"))
        con.execute(
            text(
                f"CREATE TABLE {pedidos} (id {t['entero']} PRIMARY KEY, monto {t['decimal']}, "
                f"cliente {t['texto']}, fecha {t['fecha']}, creado {t['fecha_hora']}, "
                f"activo {t['booleano']}, nota {t['texto']} NULL, "
                f"{COLUMNA_BINARIA} {t['binario']}{extra})"
            )
        )
        con.execute(text(f"CREATE VIEW {vista} AS SELECT id, cliente, monto FROM {pedidos}"))
        con.execute(text(f"CREATE TABLE {vacia} (id {t['entero']} PRIMARY KEY)"))
        con.execute(text(f"CREATE TABLE {rara} (id {t['entero']} PRIMARY KEY, valor {t['texto']})"))
        filas = list(generar_pedidos())
        adjunto = ":adjunto"
        if entorno.motor == "sqlserver":  # pymssql envía bytes como texto: se pasa en hexadecimal
            adjunto = "CONVERT(varbinary(16), :adjunto, 2)"
            for fila in filas:
                fila["adjunto"] = fila["adjunto"].hex()
        insertar = text(
            f"INSERT INTO {pedidos} (id, monto, cliente, fecha, creado, activo, nota, "
            f"{COLUMNA_BINARIA}{extra_insert}) VALUES (:id, :monto, :cliente, :fecha, :creado, "
            f":activo, :nota, {adjunto}{extra_valores})"
        )
        for inicio in range(0, len(filas), 500):
            con.execute(insertar, filas[inicio : inicio + 500])
        con.execute(
            text(f"INSERT INTO {rara} (id, valor) VALUES (:id, :valor)"),
            [{"id": i, "valor": f"valor raro {i}"} for i in range(1, FILAS_RARA + 1)],
        )
        _sembrar_extras(entorno, con)

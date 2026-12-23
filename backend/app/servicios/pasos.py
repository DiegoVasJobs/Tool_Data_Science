"""Apoyo de los pasos del viaje: describir vistas y cargar el archivo de una unión (ADR 0005).

El archivo que se une nunca se adjunta ni se lee con la conexión de trabajo (E-012): se carga en
una conexión desechable propia y sus filas pasan por un lector de Arrow a la tabla `aux_N`.
"""

import dataclasses
import shutil
from pathlib import Path

import duckdb
import pyarrow

from app.conectores import cargar
from app.config import Config
from app.dominio.pasos import columnas_de_union
from app.dominio.sql import ident
from app.errores import ArchivoInvalido
from app.esquemas import Columna, PasoUnir
from app.motor.conexion import abrir_conexion, tipo_contrato


def describir(cursor: duckdb.DuckDBPyConnection, relacion: str) -> list[Columna]:
    """Columnas y tipos de una tabla o vista."""
    return [
        Columna(nombre=str(f[0]), tipo=tipo_contrato(str(f[1])))
        for f in cursor.execute(f"DESCRIBE {ident(relacion)}").fetchall()
    ]


def contar(cursor: duckdb.DuckDBPyConnection, relacion: str) -> int:
    resultado = cursor.execute(f"SELECT count(*) FROM {ident(relacion)}").fetchall()  # noqa: S608
    return int(resultado[0][0])


def _carpeta_union(config: Config) -> Path:
    return config.carpeta_temporal.with_name(config.carpeta_temporal.name + "_union")


def limpiar_union(config: Config) -> None:
    """Borra la carpeta temporal de las uniones (no toca una carpeta de datos permitida)."""
    carpeta = _carpeta_union(config)
    if carpeta not in config.carpetas:
        shutil.rmtree(carpeta, ignore_errors=True)


def copiar_archivo(
    config: Config,
    con: duckdb.DuckDBPyConnection,
    ruta: Path,
    paso: PasoUnir,
    columnas_izquierda: list[Columna],
    destino: str,
) -> list[Columna]:
    """Crea la tabla `destino` en `con` con las filas del archivo y devuelve sus columnas.

    Valida las columnas de unión antes de copiar. `con` es la conexión de trabajo, ya bloqueada:
    registrar un lector de Arrow y crear una tabla desde él funciona sin acceso a archivos.
    """
    config_union = dataclasses.replace(config, carpeta_temporal=_carpeta_union(config))
    fuente = abrir_conexion(config_union)
    try:
        cargar.cargar(fuente, ruta, paso.tabla, config)
        columnas = describir(fuente, "datos")
        if not columnas:
            raise ArchivoInvalido(f"No se pudo leer el archivo «{ruta.name}»: no tiene columnas.")
        columnas_de_union(paso, columnas_izquierda, columnas)  # valida antes de copiar
        lector = fuente.sql("SELECT * FROM datos").to_arrow_reader()
        con.register("origen_union", lector)
        try:
            con.execute(f"CREATE TABLE {ident(destino)} AS SELECT * FROM origen_union")  # noqa: S608
        finally:
            con.unregister("origen_union")
    except pyarrow.ArrowException:
        raise ArchivoInvalido(
            f"No se pudo leer el archivo «{ruta.name}» para unirlo: el contenido no es válido."
        ) from None
    finally:
        fuente.close()
        limpiar_union(config)
    return columnas

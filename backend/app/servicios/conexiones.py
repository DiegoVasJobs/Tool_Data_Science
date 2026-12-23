"""Conexiones guardadas a bases de datos y copia de una tabla al archivo abierto.

Las conexiones se guardan en un JSON local SIN contraseña. La contraseña va solo al almacén de
credenciales de Windows (keyring), con el id de la conexión como cuenta. Nunca se devuelve, ni se
escribe en logs ni en mensajes de error.
"""

import contextlib
import json
import os
import secrets
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

import duckdb
import keyring
from keyring.errors import KeyringError, PasswordDeleteError
from pydantic import ValidationError
from sqlalchemy import Engine

from app.conectores import bd
from app.config import Config
from app.errores import ArchivoNoEncontrado, ErrorUsuario, ParametroInvalido
from app.esquemas import AbrirTablaBD, Conexion, Mensaje, NuevaConexion, TablaBD

SERVICIO_KEYRING = "tool-data-science"
MSG_SIN_ALMACEN = (
    "No se pudo usar el almacén de credenciales de Windows para guardar la contraseña."
)
MSG_ARCHIVO_DANADO = (
    "No se pudo leer el archivo de conexiones guardadas. Revíselo o bórrelo para empezar de nuevo."
)

FabricaMotor = Callable[[Conexion, str | None, Config], Engine]
Carga = Callable[[duckdb.DuckDBPyConnection], tuple[str | None, str | None]]


def _miles(n: int) -> str:
    return f"{n:,}".replace(",", ".")


class GestorConexiones:
    """Guarda, lista, prueba y borra conexiones. Seguro entre hilos."""

    def __init__(self, config: Config, crear_motor: FabricaMotor = bd.crear_motor) -> None:
        self.config = config
        # Solo las pruebas lo reemplazan (por ejemplo con SQLite); la API no lo expone.
        self.crear_motor = crear_motor
        self._lock = threading.Lock()

    # --- guardado ---------------------------------------------------------------------------

    def _leer(self) -> list[Conexion]:
        archivo = self.config.archivo_conexiones
        if not archivo.exists():
            return []
        try:
            datos = json.loads(archivo.read_text(encoding="utf-8"))
            if not isinstance(datos, list):
                raise ValueError  # noqa: TRY004
            return [Conexion.model_validate({**d, "tiene_contrasena": False}) for d in datos]
        except (OSError, ValueError, TypeError, ValidationError):
            raise ErrorUsuario(MSG_ARCHIVO_DANADO) from None

    def _escribir(self, conexiones: list[Conexion]) -> None:
        """Escritura atómica: archivo temporal en la misma carpeta y reemplazo."""
        archivo = self.config.archivo_conexiones
        archivo.parent.mkdir(parents=True, exist_ok=True)
        contenido = [c.model_dump(exclude={"tiene_contrasena"}) for c in conexiones]
        descriptor, temporal = tempfile.mkstemp(dir=archivo.parent, suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as f:
                json.dump(contenido, f, ensure_ascii=False, indent=2)
            Path(temporal).replace(archivo)
        except BaseException:
            Path(temporal).unlink(missing_ok=True)
            raise

    # --- contraseña (keyring) ---------------------------------------------------------------

    @staticmethod
    def _contrasena(conexion_id: str) -> str | None:
        try:
            return keyring.get_password(SERVICIO_KEYRING, conexion_id)
        except KeyringError:
            raise ErrorUsuario(MSG_SIN_ALMACEN) from None

    def _con_contrasena(self, c: Conexion) -> Conexion:
        try:
            tiene = keyring.get_password(SERVICIO_KEYRING, c.id) is not None
        except KeyringError:
            tiene = False  # al listar no se corta por el almacén; falla al usar la contraseña
        return c.model_copy(update={"tiene_contrasena": tiene})

    # --- operaciones ------------------------------------------------------------------------

    def listar(self) -> list[Conexion]:
        with self._lock:
            return [self._con_contrasena(c) for c in self._leer()]

    def crear(self, nueva: NuevaConexion) -> Conexion:
        contrasena = nueva.contrasena.get_secret_value() if nueva.contrasena else ""
        conexion = Conexion(
            id=secrets.token_hex(8),
            **nueva.model_dump(exclude={"contrasena"}),
            tiene_contrasena=bool(contrasena),
        )
        with self._lock:
            existentes = self._leer()
            if contrasena:
                try:
                    keyring.set_password(SERVICIO_KEYRING, conexion.id, contrasena)
                except KeyringError:
                    raise ErrorUsuario(MSG_SIN_ALMACEN) from None
            try:
                self._escribir([*existentes, conexion])
            except BaseException:
                self._borrar_contrasena(conexion.id)
                raise
        return conexion

    @staticmethod
    def _borrar_contrasena(conexion_id: str) -> None:
        with contextlib.suppress(PasswordDeleteError, KeyringError):
            keyring.delete_password(SERVICIO_KEYRING, conexion_id)

    def borrar(self, conexion_id: str) -> None:
        with self._lock:
            existentes = self._leer()
            if all(c.id != conexion_id for c in existentes):
                raise ArchivoNoEncontrado("No existe esa conexión.")
            self._escribir([c for c in existentes if c.id != conexion_id])
            self._borrar_contrasena(conexion_id)

    def _buscar(self, conexion_id: str) -> Conexion:
        with self._lock:
            for c in self._leer():
                if c.id == conexion_id:
                    return c
        raise ArchivoNoEncontrado("No existe esa conexión.")

    def probar(self, nueva: NuevaConexion) -> Mensaje:
        """Prueba una conexión sin guardarla."""
        contrasena = nueva.contrasena.get_secret_value() if nueva.contrasena else None
        conexion = Conexion(
            id="prueba",
            **nueva.model_dump(exclude={"contrasena"}),
            tiene_contrasena=bool(contrasena),
        )
        motor = self.crear_motor(conexion, contrasena, self.config)
        try:
            bd.probar(motor)
        finally:
            motor.dispose()
        return Mensaje(mensaje="Conexión correcta.")

    def _motor(self, conexion: Conexion) -> Engine:
        return self.crear_motor(conexion, self._contrasena(conexion.id), self.config)

    def tablas(self, conexion_id: str) -> list[TablaBD]:
        motor = self._motor(self._buscar(conexion_id))
        try:
            return bd.listar_tablas(motor)
        finally:
            motor.dispose()

    def preparar_carga(self, pedido: AbrirTablaBD) -> tuple[str, str, Carga]:
        """Valida la tabla pedida contra la lista de la base y arma la función de carga.

        Devuelve (nombre de la conexión, `esquema.tabla`, función). Si la tabla no está en la
        lista no se arma ningún SQL.
        """
        conexion = self._buscar(pedido.conexion_id)
        motor = self._motor(conexion)
        try:
            pedida = TablaBD(esquema=pedido.esquema, nombre=pedido.tabla)
            if pedida not in bd.listar_tablas(motor):
                raise ParametroInvalido(
                    f"La base no tiene la tabla «{pedido.tabla}» en «{pedido.esquema}». "
                    "Elija una de la lista."
                )
        except BaseException:
            motor.dispose()
            raise
        limite = None if pedido.modo == "completa" else (pedido.filas or self.config.filas_bd)
        nombre = f"{pedido.esquema}.{pedido.tabla}"

        def cargar(con: duckdb.DuckDBPyConnection) -> tuple[str | None, str | None]:
            try:
                copia = bd.copiar_tabla(motor, pedido.esquema, pedido.tabla, limite, con)
            finally:
                motor.dispose()
            avisos = []
            if copia.hay_mas and limite is not None:
                avisos.append(
                    f"Se cargaron las primeras {_miles(limite)} filas; la tabla tiene más."
                )
            if copia.binarias:
                avisos.append(f"No se copiaron las columnas binarias: {', '.join(copia.binarias)}.")
            return nombre, " ".join(avisos) or None

        return conexion.nombre, nombre, cargar

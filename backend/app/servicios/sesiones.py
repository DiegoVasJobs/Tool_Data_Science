"""Sesiones guardadas: la receta de lo abierto y sus pasos, para reabrirla después (ADR 0006).

Cada sesión es un `ContenidoSesion` en `datos/.tds/sesiones/<id>.json`, escrito de forma atómica
(como las conexiones guardadas). Nunca guarda datos ni contraseñas.
"""

import datetime
import json
import os
import re
import secrets
import tempfile
import threading
from pathlib import Path

from pydantic import ValidationError

from app.conectores import archivos
from app.config import Config
from app.dominio import nombres
from app.dominio import pasos as dominio_pasos
from app.errores import ArchivoInvalido, ArchivoNoEncontrado, ErrorUsuario, ParametroInvalido
from app.esquemas import (
    AbrirTablaBD,
    ContenidoSesion,
    InfoDataset,
    OrigenArchivo,
    OrigenBD,
    Sesion,
    SesionAbierta,
)
from app.servicios.conexiones import GestorConexiones
from app.servicios.dataset import GestorDataset

MSG_NO_EXISTE = "No existe esa sesión. Actualice la lista."
MSG_DANADA = "No se pudo leer la sesión guardada: el archivo está dañado. Bórrela de la lista."
SIN_CONEXION = "una conexión que ya no existe"
_ID = re.compile(r"[0-9a-f]{1,64}")
# Tope de sesiones guardadas: guardar o importar sin fin no puede llenar el disco.
MAX_SESIONES = 500


def aviso_de_pasos(aplicados: int, total: int, descripcion: str, motivo: str) -> str:
    """Frase de un paso que no se pudo aplicar, con singular y plural correctos."""
    motivo = motivo.rstrip(". ")
    if total == 1:
        return f"No se pudo aplicar el único paso ({descripcion}): {motivo}."
    if aplicados == 0:
        inicio = f"No se aplicó ninguno de los {total} pasos"
    elif aplicados == 1:
        inicio = f"Se aplicó 1 de {total} pasos"
    else:
        inicio = f"Se aplicaron {aplicados} de {total} pasos"
    return f"{inicio}; el paso {aplicados + 1} ({descripcion}) no se pudo aplicar: {motivo}."


class GestorSesiones:
    """Guardar, listar, renombrar, borrar, exportar, importar y reabrir sesiones."""

    def __init__(
        self, config: Config, dataset: GestorDataset, conexiones: GestorConexiones
    ) -> None:
        self.config = config
        self.dataset = dataset
        self.conexiones = conexiones
        self._lock = threading.Lock()  # escrituras y borrados de archivos de sesión
        self._lock_abrir = threading.Lock()  # una reapertura a la vez

    # --- archivos ---------------------------------------------------------------------------

    def _ruta(self, sesion_id: str) -> Path:
        """Ruta del archivo de una sesión; el id solo puede ser hexadecimal (sin separadores)."""
        if not _ID.fullmatch(sesion_id):
            raise ArchivoNoEncontrado(MSG_NO_EXISTE)
        return self.config.carpeta_sesiones / f"{sesion_id}.json"

    @staticmethod
    def _leer(ruta: Path) -> ContenidoSesion:
        """Lee y valida un archivo de sesión. Lanza ValueError si falta o está dañado."""
        try:
            return ContenidoSesion.model_validate_json(ruta.read_bytes())
        except (OSError, ValidationError) as error:
            raise ValueError from error

    def _leer_o_error(self, sesion_id: str) -> ContenidoSesion:
        ruta = self._ruta(sesion_id)
        if not ruta.is_file():
            raise ArchivoNoEncontrado(MSG_NO_EXISTE)
        try:
            return self._leer(ruta)
        except ValueError:
            pass
        raise ArchivoInvalido(MSG_DANADA)  # fuera del `except`: sin la excepción original

    def _escribir(self, sesion_id: str, contenido: ContenidoSesion) -> None:
        """Escritura atómica: archivo temporal en la misma carpeta y reemplazo."""
        ruta = self._ruta(sesion_id)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporal = tempfile.mkstemp(dir=ruta.parent, suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as f:
                json.dump(contenido.model_dump(mode="json"), f, ensure_ascii=False, indent=2)
            Path(temporal).replace(ruta)
        except BaseException:
            Path(temporal).unlink(missing_ok=True)
            raise

    def _nuevo(self, contenido: ContenidoSesion) -> Sesion:
        sesion_id = secrets.token_hex(8)
        with self._lock:
            carpeta = self.config.carpeta_sesiones
            guardadas = (
                sum(1 for r in carpeta.glob("*.json") if _ID.fullmatch(r.stem))
                if carpeta.is_dir()
                else 0
            )
            if guardadas >= MAX_SESIONES:
                raise ParametroInvalido(
                    f"Hay {MAX_SESIONES} sesiones guardadas, el máximo. "
                    "Borre alguna para guardar otra."
                )
            self._escribir(sesion_id, contenido)
        return self._resumen(sesion_id, contenido, self._nombres_de_conexiones())

    # --- resumen ----------------------------------------------------------------------------

    def _nombres_de_conexiones(self) -> dict[str, str]:
        try:
            return {c.id: c.nombre for c in self.conexiones.listar()}
        except ErrorUsuario:
            return {}  # el archivo de conexiones dañado no impide ver las sesiones

    @staticmethod
    def _resumen(sesion_id: str, c: ContenidoSesion, conexiones: dict[str, str]) -> Sesion:
        if isinstance(c.origen, OrigenArchivo):
            nombre = c.origen.archivo_id.replace("\\", "/").rsplit("/", 1)[-1]
            origen = f"{nombre}, {c.origen.tabla}" if c.origen.tabla else nombre
        else:
            conexion = conexiones.get(c.origen.conexion_id)
            tabla = f"{c.origen.esquema}.{c.origen.tabla}"
            origen = f"{conexion}: {tabla}" if conexion else f"{SIN_CONEXION} ({tabla})"
        return Sesion(
            id=sesion_id,
            nombre=c.nombre,
            creada=c.creada,
            actualizada=c.actualizada,
            origen=origen,
            pasos=len(c.pasos),
        )

    # --- operaciones ------------------------------------------------------------------------

    def listar(self) -> list[Sesion]:
        """Las sesiones guardadas, la más reciente primero. Un archivo dañado se omite."""
        carpeta = self.config.carpeta_sesiones
        if not carpeta.is_dir():
            return []
        conexiones = self._nombres_de_conexiones()
        encontradas: list[Sesion] = []
        for ruta in carpeta.glob("*.json"):
            if not _ID.fullmatch(ruta.stem):
                continue
            try:
                encontradas.append(self._resumen(ruta.stem, self._leer(ruta), conexiones))
            except ValueError:
                continue
        return sorted(encontradas, key=lambda s: (s.actualizada, s.id), reverse=True)

    def guardar(self, nombre: str) -> Sesion:
        """Guarda `GestorDataset.receta()` con un id nuevo. Sin nada abierto: `SinDataset`."""
        origen, pasos = self.dataset.receta()
        ahora = datetime.datetime.now(datetime.UTC)
        return self._nuevo(
            ContenidoSesion(
                nombre=nombre, creada=ahora, actualizada=ahora, origen=origen, pasos=pasos
            )
        )

    def renombrar(self, sesion_id: str, nombre: str) -> Sesion:
        with self._lock:
            contenido = self._leer_o_error(sesion_id)
            nuevo = contenido.model_copy(
                update={"nombre": nombre, "actualizada": datetime.datetime.now(datetime.UTC)}
            )
            self._escribir(sesion_id, nuevo)
        return self._resumen(sesion_id, nuevo, self._nombres_de_conexiones())

    def borrar(self, sesion_id: str) -> None:
        ruta = self._ruta(sesion_id)
        with self._lock:
            try:
                ruta.unlink()
            except FileNotFoundError:
                raise ArchivoNoEncontrado(MSG_NO_EXISTE) from None

    def exportar(self, sesion_id: str) -> tuple[ContenidoSesion, str]:
        """El contenido y un nombre de archivo seguro (`<nombre>.sesion.json`)."""
        contenido = self._leer_o_error(sesion_id)
        return contenido, f"{nombres.sanear(contenido.nombre)}.sesion.json"

    def importar(self, contenido: ContenidoSesion) -> Sesion:
        """Guarda una sesión ya validada por la ruta, con un id nuevo. No comprueba rutas ni
        conexiones: eso pasa al abrir."""
        return self._nuevo(
            contenido.model_copy(update={"actualizada": datetime.datetime.now(datetime.UTC)})
        )

    def abrir(self, sesion_id: str) -> SesionAbierta:
        """Abre el origen (archivo por el resolvedor de rutas permitidas, o tabla de una base por
        `GestorConexiones.preparar_carga`) y aplica los pasos en orden con
        `GestorDataset.agregar_paso`. Si uno falla, se detiene y lo informa en `aviso`."""
        contenido = self._leer_o_error(sesion_id)
        with self._lock_abrir:
            info = self._abrir_origen(contenido.origen)
            total = len(contenido.pasos)
            for numero, paso in enumerate(contenido.pasos, start=1):
                try:
                    self.dataset.agregar_paso(paso)
                except ErrorUsuario as error:
                    aviso = aviso_de_pasos(
                        numero - 1, total, dominio_pasos.descripcion(paso), error.detalle
                    )
                    return SesionAbierta(
                        info=info,
                        aplicados=numero - 1,
                        total=total,
                        aviso=aviso,
                        origen=self.dataset.receta()[0],
                    )
            return SesionAbierta(
                info=info, aplicados=total, total=total, origen=self.dataset.receta()[0]
            )

    def _abrir_origen(self, origen: OrigenArchivo | OrigenBD) -> InfoDataset:
        if isinstance(origen, OrigenArchivo):
            ruta = archivos.resolver(self.config, origen.archivo_id)
            return self.dataset.abrir(ruta, origen.tabla, origen)
        pedido = AbrirTablaBD(**origen.model_dump(exclude={"tipo"}))
        carga = self.conexiones.preparar_carga(pedido)
        try:
            return self.dataset.abrir_bd(
                carga.nombre, carga.tabla, carga.cargar, carga.fuente, origen
            )
        except BaseException:
            # Si falló antes de cargar, la función de carga no llegó a desechar el motor.
            carga.descartar()
            raise

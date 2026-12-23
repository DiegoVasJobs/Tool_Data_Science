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
from app.errores import (
    ArchivoInvalido,
    ArchivoNoEncontrado,
    ErrorUsuario,
    ParametroInvalido,
    SinDataset,
)
from app.esquemas import (
    AbrirTablaBD,
    ContenidoSesion,
    InfoDataset,
    OrigenArchivo,
    OrigenBD,
    Paso,
    PasoSQL,
    Sesion,
    SesionAbierta,
)
from app.servicios.conexiones import GestorConexiones
from app.servicios.dataset import MSG_OTRA_APERTURA, GestorDataset

MSG_NO_EXISTE = "No existe esa sesión. Actualice la lista."
MSG_DANADA = "No se pudo leer la sesión guardada: el archivo está dañado. Bórrela de la lista."
SIN_CONEXION = "una conexión que ya no existe"
_ID = re.compile(r"[0-9a-f]{1,64}")
# Tope de sesiones guardadas: guardar o importar sin fin no puede llenar el disco.
MAX_SESIONES = 500
# Tope de espacio de todas las sesiones juntas (cada una ocupa unos pocos KB; un archivo importado,
# hasta 1 MB): importar sin fin tampoco puede llenar el disco.
MAX_BYTES_SESIONES = 50_000_000


def _mismo_origen(abierto: OrigenArchivo | OrigenBD, guardado: OrigenArchivo | OrigenBD) -> bool:
    """Lo abierto corresponde al origen guardado (la hoja o tabla real puede venir completada)."""
    if isinstance(abierto, OrigenArchivo) and isinstance(guardado, OrigenArchivo):
        return abierto.archivo_id == guardado.archivo_id and (
            guardado.tabla is None or abierto.tabla == guardado.tabla
        )
    return abierto == guardado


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
        # Resumen de cada archivo ya leído, con su fecha de cambio y tamaño: `listar` solo vuelve
        # a leer los que cambiaron (con cientos de sesiones grandes, releerlas todas era caro).
        self._resumenes: dict[str, tuple[int, int, ContenidoSesion]] = {}
        # Un temporal que quedó de una escritura cortada (el proceso murió antes del reemplazo).
        if config.carpeta_sesiones.is_dir():
            for resto in config.carpeta_sesiones.glob("*.tmp"):
                resto.unlink(missing_ok=True)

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
            ocupado = (
                sum(r.stat().st_size for r in carpeta.glob("*.json")) if carpeta.is_dir() else 0
            )
            nuevo = len(contenido.model_dump_json(indent=2).encode("utf-8"))
            if ocupado + nuevo > MAX_BYTES_SESIONES:
                raise ParametroInvalido(
                    "Las sesiones guardadas ya usan todo el espacio permitido. "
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
            consultas_sql=sum(isinstance(p, PasoSQL) for p in c.pasos),
            importada=c.importada,
        )

    # --- operaciones ------------------------------------------------------------------------

    def listar(self) -> list[Sesion]:
        """Las sesiones guardadas, la más reciente primero. Un archivo dañado se omite."""
        carpeta = self.config.carpeta_sesiones
        if not carpeta.is_dir():
            return []
        conexiones = self._nombres_de_conexiones()
        encontradas: list[Sesion] = []
        vistos: set[str] = set()
        for ruta in carpeta.glob("*.json"):
            if not _ID.fullmatch(ruta.stem):
                continue
            vistos.add(ruta.stem)
            contenido = self._leer_con_memoria(ruta)
            if contenido is not None:
                encontradas.append(self._resumen(ruta.stem, contenido, conexiones))
        for borrada in self._resumenes.keys() - vistos:
            del self._resumenes[borrada]
        return sorted(encontradas, key=lambda s: (s.actualizada, s.id), reverse=True)

    def _leer_con_memoria(self, ruta: Path) -> ContenidoSesion | None:
        """El contenido de un archivo de sesión, sin volver a leerlo si no cambió (misma fecha de
        cambio y tamaño). None si no se puede leer o está dañado."""
        try:
            estado = ruta.stat()
        except OSError:
            return None
        guardado = self._resumenes.get(ruta.stem)
        if guardado is not None and guardado[:2] == (estado.st_mtime_ns, estado.st_size):
            return guardado[2]
        try:
            contenido = self._leer(ruta)
        except ValueError:
            self._resumenes.pop(ruta.stem, None)
            return None
        self._resumenes[ruta.stem] = (estado.st_mtime_ns, estado.st_size, contenido)
        return contenido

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
        # Siempre queda marcada como importada: un archivo ajeno no puede presentarse como revisado.
        return self._nuevo(
            contenido.model_copy(
                update={"actualizada": datetime.datetime.now(datetime.UTC), "importada": True}
            )
        )

    def abrir(self, sesion_id: str) -> SesionAbierta:
        """Abre el origen (archivo por el resolvedor de rutas permitidas, o tabla de una base por
        `GestorConexiones.preparar_carga`) y aplica los pasos en orden con
        `GestorDataset.agregar_paso`. Si uno falla, se detiene y lo informa en `aviso`."""
        contenido = self._leer_o_error(sesion_id)
        with self._lock_abrir:
            info = self._abrir_origen(contenido.origen)
            # Lo abierto tiene que ser el origen de la sesión: si otra petición abrió otra cosa
            # entretanto, sus pasos no se aplican a eso (cada paso vuelve a comprobarlo).
            generacion, abierto = self.dataset.apertura()
            if abierto is None or not _mismo_origen(abierto, contenido.origen):
                raise SinDataset(MSG_OTRA_APERTURA)
            total = len(contenido.pasos)
            try:
                for numero, paso in enumerate(contenido.pasos, start=1):
                    try:
                        self.dataset.agregar_paso(paso, generacion=generacion)
                    except SinDataset as error:
                        if error.detalle == MSG_OTRA_APERTURA:
                            raise
                        self._marcar_revisada(sesion_id, contenido)
                        return self._con_aviso(info, abierto, numero, total, paso, error)
                    except ErrorUsuario as error:
                        self._marcar_revisada(sesion_id, contenido)
                        return self._con_aviso(info, abierto, numero, total, paso, error)
            except ErrorUsuario:
                raise
            except BaseException:
                # Un error inesperado no deja lo abierto a medias (la interfaz lo da por cerrado).
                self.dataset.cerrar()
                raise
            self._marcar_revisada(sesion_id, contenido)
            return SesionAbierta(info=info, aplicados=total, total=total, origen=abierto)

    def _marcar_revisada(self, sesion_id: str, contenido: ContenidoSesion) -> None:
        """Una sesión importada deja de estarlo la primera vez que se abre."""
        if not contenido.importada:
            return
        with self._lock:
            if self._ruta(sesion_id).is_file():
                self._escribir(sesion_id, contenido.model_copy(update={"importada": False}))

    @staticmethod
    def _con_aviso(
        info: InfoDataset,
        origen: OrigenArchivo | OrigenBD,
        numero: int,
        total: int,
        paso: Paso,
        error: ErrorUsuario,
    ) -> SesionAbierta:
        aviso = aviso_de_pasos(numero - 1, total, dominio_pasos.descripcion(paso), error.detalle)
        return SesionAbierta(
            info=info, aplicados=numero - 1, total=total, aviso=aviso, origen=origen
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

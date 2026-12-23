"""Sesiones guardadas: la receta de lo abierto y sus pasos, para reabrirla después (ADR 0006).

Cada sesión es un `ContenidoSesion` en `datos/.tds/sesiones/<id>.json`, escrito de forma atómica
(como las conexiones guardadas). Nunca guarda datos ni contraseñas.
"""

from app.config import Config
from app.esquemas import ContenidoSesion, Sesion, SesionAbierta
from app.servicios.conexiones import GestorConexiones
from app.servicios.dataset import GestorDataset


class GestorSesiones:
    """Guardar, listar, renombrar, borrar, exportar, importar y reabrir sesiones."""

    def __init__(
        self, config: Config, dataset: GestorDataset, conexiones: GestorConexiones
    ) -> None:
        self.config = config
        self.dataset = dataset
        self.conexiones = conexiones

    def listar(self) -> list[Sesion]:
        """Las sesiones guardadas, la más reciente primero."""
        raise NotImplementedError

    def guardar(self, nombre: str) -> Sesion:
        """Guarda `GestorDataset.receta()` con un id nuevo. Sin nada abierto: `SinDataset`."""
        raise NotImplementedError

    def renombrar(self, sesion_id: str, nombre: str) -> Sesion:
        raise NotImplementedError

    def borrar(self, sesion_id: str) -> None:
        raise NotImplementedError

    def exportar(self, sesion_id: str) -> tuple[ContenidoSesion, str]:
        """El contenido y un nombre de archivo seguro (`<nombre>.sesion.json`)."""
        raise NotImplementedError

    def importar(self, contenido: ContenidoSesion) -> Sesion:
        """Guarda una sesión ya validada por la ruta, con un id nuevo."""
        raise NotImplementedError

    def abrir(self, sesion_id: str) -> SesionAbierta:
        """Abre el origen (archivo por el resolvedor de rutas permitidas, o tabla de una base por
        `GestorConexiones.preparar_carga`) y aplica los pasos en orden con
        `GestorDataset.agregar_paso`. Si uno falla, se detiene y lo informa en `aviso`."""
        raise NotImplementedError

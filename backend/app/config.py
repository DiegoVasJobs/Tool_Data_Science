"""Configuración local. Las carpetas permitidas salen solo de este equipo, nunca de la interfaz."""

import os
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path

RAIZ_REPO = Path(__file__).resolve().parents[2]
HOST = "127.0.0.1"
PUERTO = 8765
MAX_EXCEL_DESCOMPRIMIDO = 2 * 1024**3  # 2 GB
FILAS_BD = 1_000_000  # filas que se copian de una tabla de una base con "Una parte"
SEGUNDOS_CONSULTA_BD = 3600  # tiempo máximo de la consulta que copia una tabla
SEGUNDOS_PASO = 60  # tiempo máximo para crear un paso del viaje (y copiar el archivo de una unión)
SEGUNDOS_CONSULTA = 60  # tiempo máximo de una consulta de lectura (filas, perfil, gráfico)
SEGUNDOS_COLUMNAS = 15  # tiempo máximo de leer las columnas de un archivo sin abrirlo
SEGUNDOS_EXPORTAR = 600  # tiempo máximo de exportar las filas de un paso a un archivo
MAX_FILAS_UNION = 50_000_000  # filas máximas del resultado de una unión
MAX_FILAS_ARCHIVO_UNION = 10_000_000  # filas máximas del archivo que se une


@dataclass(frozen=True)
class Config:
    # Carpetas desde las que se pueden abrir archivos, ya resueltas. El id de un archivo es
    # "<índice de la carpeta>/<ruta relativa con />" (ver app/conectores/archivos.py).
    carpetas: tuple[Path, ...]
    # Carpeta temporal de DuckDB (se vacía al arrancar y al cerrar).
    carpeta_temporal: Path
    # Build del frontend (frontend/dist).
    dist: Path
    puerto: int = PUERTO
    # Token aleatorio por arranque; se inyecta en index.html y se exige en /api/*.
    token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    memoria_duckdb: str = "2GB"
    max_temp_duckdb: str = "20GB"
    # Tope de bytes descomprimidos de un .xlsx (python-calamine lo lee entero en memoria).
    max_excel_descomprimido: int = MAX_EXCEL_DESCOMPRIMIDO
    # Bases de datos en servidores: filas por defecto de "Una parte" y tiempo máximo de consulta.
    filas_bd: int = FILAS_BD
    segundos_consulta_bd: int = SEGUNDOS_CONSULTA_BD
    # Pasos del viaje: tiempo máximo al crear un paso y topes de filas de una unión.
    segundos_paso: int = SEGUNDOS_PASO
    max_filas_union: int = MAX_FILAS_UNION
    # Tiempo máximo de una consulta de lectura de un paso y de leer las columnas de un archivo.
    segundos_consulta: int = SEGUNDOS_CONSULTA
    segundos_columnas: int = SEGUNDOS_COLUMNAS
    segundos_exportar: int = SEGUNDOS_EXPORTAR
    max_filas_archivo_union: int = MAX_FILAS_ARCHIVO_UNION

    @property
    def archivo_conexiones(self) -> Path:
        """Conexiones guardadas, sin contraseñas (van al almacén de credenciales de Windows)."""
        return self.carpetas[0] / ".tds" / "conexiones.json"

    @property
    def carpeta_sesiones(self) -> Path:
        """Sesiones guardadas (recetas en JSON, sin datos ni contraseñas)."""
        return self.carpetas[0] / ".tds" / "sesiones"

    @property
    def hosts(self) -> tuple[str, ...]:
        """Valores válidos de la cabecera Host: dirección y puerto del propio servidor."""
        return (f"{HOST}:{self.puerto}", f"localhost:{self.puerto}")

    @property
    def origenes(self) -> tuple[str, ...]:
        """Orígenes del propio servidor, los únicos aceptados en peticiones que cambian estado."""
        return (f"http://{HOST}:{self.puerto}", f"http://localhost:{self.puerto}")


def _entero_env(nombre: str, defecto: int) -> int:
    """Entero positivo de una variable de entorno; si falta o no es válido, el valor por defecto."""
    texto = os.environ.get(nombre, "").strip()
    return int(texto) if texto.isascii() and texto.isdecimal() and int(texto) > 0 else defecto


_TAMANO_DUCKDB = re.compile(r"[0-9]+(?:\.[0-9]+)?\s?(?:[KMGT]i?B)", re.IGNORECASE)


def _tamano_env(nombre: str, defecto: str) -> str:
    """Tamaño de una variable de entorno (número con unidad: KB, MB, GB, TB, KiB, MiB, GiB, TiB);
    si falta o no es válido, el valor por defecto."""
    texto = os.environ.get(nombre, "").strip()
    return texto if _TAMANO_DUCKDB.fullmatch(texto) else defecto


def _tiene_comodines(ruta: Path) -> bool:
    """DuckDB interpreta * ? [ ] en la ruta de un archivo como patrón: esas carpetas no sirven."""
    return any(c in str(ruta) for c in "*?[]")


def cargar_config(carpeta_datos: Path | None = None, puerto: int = PUERTO) -> Config:
    """Arma la configuración. `TDS_CARPETAS_EXTRA` agrega carpetas separadas por `os.pathsep`.

    Lanza ValueError si la carpeta de datos tiene * ? [ ] en su ruta; las carpetas extra con
    esos caracteres se ignoran.
    """
    datos = (carpeta_datos or RAIZ_REPO / "datos").absolute()
    if _tiene_comodines(datos):
        raise ValueError(
            f"La carpeta de datos «{datos.name}» no puede usarse porque su ruta tiene alguno de "
            "estos caracteres: * ? [ ]. Elija o cree otra carpeta."
        )
    datos.mkdir(parents=True, exist_ok=True)
    datos = datos.resolve()
    extras = [
        Path(p).resolve()
        for p in os.environ.get("TDS_CARPETAS_EXTRA", "").split(os.pathsep)
        if p.strip() and not _tiene_comodines(Path(p))
    ]
    return Config(
        carpetas=(datos, *[p for p in extras if p.is_dir()]),
        carpeta_temporal=datos / ".tmp_duckdb",
        dist=RAIZ_REPO / "frontend" / "dist",
        puerto=puerto,
        memoria_duckdb=_tamano_env("TDS_MEMORIA_DUCKDB", "2GB"),
        max_temp_duckdb=_tamano_env("TDS_MAX_TEMP_DUCKDB", "20GB"),
        max_excel_descomprimido=_entero_env("TDS_MAX_EXCEL_DESCOMPRIMIDO", MAX_EXCEL_DESCOMPRIMIDO),
        filas_bd=_entero_env("TDS_FILAS_BD", FILAS_BD),
        segundos_consulta_bd=_entero_env("TDS_SEGUNDOS_CONSULTA_BD", SEGUNDOS_CONSULTA_BD),
        segundos_paso=_entero_env("TDS_SEGUNDOS_PASO", SEGUNDOS_PASO),
        segundos_consulta=_entero_env("TDS_SEGUNDOS_CONSULTA", SEGUNDOS_CONSULTA),
        segundos_columnas=_entero_env("TDS_SEGUNDOS_COLUMNAS", SEGUNDOS_COLUMNAS),
        segundos_exportar=_entero_env("TDS_SEGUNDOS_EXPORTAR", SEGUNDOS_EXPORTAR),
        max_filas_union=_entero_env("TDS_MAX_FILAS_UNION", MAX_FILAS_UNION),
        max_filas_archivo_union=_entero_env("TDS_MAX_FILAS_ARCHIVO_UNION", MAX_FILAS_ARCHIVO_UNION),
    )

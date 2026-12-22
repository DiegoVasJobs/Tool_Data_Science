"""Listado de archivos y resolución segura de rutas (ADR 0003)."""

import os
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import cast, get_args

from app.config import Config
from app.errores import ArchivoNoEncontrado, ParametroInvalido, RutaNoPermitida
from app.esquemas import Archivo, Formato

EXTENSIONES = frozenset(f".{f}" for f in get_args(Formato))


def _es_absoluta(ruta: str) -> bool:
    """Detecta rutas absolutas de Windows (C:\\, \\\\servidor\\, C:x, \\) y de POSIX (/etc)."""
    return bool(PureWindowsPath(ruta).anchor) or PurePosixPath(ruta).is_absolute()


# DuckDB interpreta estos caracteres de la ruta como patrón (glob) y abriría varios archivos.
_GLOB = frozenset("*?[]")


def _tiene_glob(texto: str) -> bool:
    return any(c in _GLOB for c in texto)


def _es_oculto_o_temporal(nombre: str) -> bool:
    return nombre.startswith((".", "~$"))


def _dentro(ruta: Path, raiz: Path) -> bool:
    """True si la ruta, ya con enlaces resueltos, queda dentro de la carpeta permitida."""
    try:
        return ruta.resolve().is_relative_to(raiz)
    except (OSError, RuntimeError):
        return False


def listar(config: Config) -> list[Archivo]:
    """Archivos csv, xlsx y parquet de las carpetas permitidas, sin seguir enlaces que salgan."""
    resultado: list[Archivo] = []
    for indice, carpeta in enumerate(config.carpetas):
        raiz = carpeta.resolve()
        encontrados: list[tuple[str, Archivo]] = []
        for actual, subcarpetas, nombres in os.walk(raiz, followlinks=False):
            base = Path(actual)
            # Se poda en el lugar: no se entra a ocultas ni a enlaces/junctions que salgan.
            subcarpetas[:] = [
                d for d in subcarpetas if not _es_oculto_o_temporal(d) and _dentro(base / d, raiz)
            ]
            for nombre in nombres:
                ruta = base / nombre
                extension = ruta.suffix.lower()
                if _es_oculto_o_temporal(nombre) or extension not in EXTENSIONES:
                    continue
                if not _dentro(ruta, raiz) or not ruta.is_file():
                    continue
                relativa = ruta.relative_to(raiz).as_posix()
                if _tiene_glob(relativa):
                    continue  # no se podría abrir (resolver lo rechaza): no se ofrece
                encontrados.append(
                    (
                        relativa,
                        Archivo(
                            id=f"{indice}/{relativa}",
                            nombre=nombre,
                            carpeta=carpeta.name,
                            formato=cast(Formato, extension[1:]),
                            tamano_bytes=ruta.stat().st_size,
                        ),
                    )
                )
        resultado.extend(a for _, a in sorted(encontrados, key=lambda t: t[0]))
    return resultado


def resolver(config: Config, archivo_id: str) -> Path:
    """Convierte un id de `listar` en una ruta real dentro de una carpeta permitida.

    Lanza RutaNoPermitida, ArchivoNoEncontrado o ParametroInvalido.
    """
    texto_indice, _, ruta = archivo_id.partition("/")
    if not (texto_indice.isascii() and texto_indice.isdecimal()):
        raise ParametroInvalido("El identificador del archivo no es válido.")
    indice = int(texto_indice)
    if indice >= len(config.carpetas):
        raise ParametroInvalido("La carpeta indicada no existe.")
    if not ruta or "\x00" in ruta or _es_absoluta(ruta):
        raise ParametroInvalido("La ruta del archivo no es válida.")
    # "\" separa segmentos igual que "/" en Windows, así que se trata igual.
    segmentos = ruta.replace("\\", "/").split("/")
    if any(not s for s in segmentos):
        raise ParametroInvalido("La ruta del archivo no es válida.")
    for segmento in segmentos:
        if (
            _tiene_glob(segmento)
            or ":" in segmento
            or segmento.endswith((".", " "))
            or segmento.startswith(".")
        ):
            raise RutaNoPermitida("La ruta del archivo no está permitida.")

    raiz = config.carpetas[indice].resolve()
    candidata = (raiz.joinpath(*segmentos)).resolve()
    if not candidata.is_relative_to(raiz):
        raise RutaNoPermitida("La ruta del archivo no está permitida.")
    if not candidata.is_file():
        raise ArchivoNoEncontrado("No se encontró el archivo. Actualice la lista.")
    if candidata.suffix.lower() not in EXTENSIONES:
        raise ParametroInvalido("Solo se pueden abrir archivos csv, xlsx y parquet.")
    return candidata

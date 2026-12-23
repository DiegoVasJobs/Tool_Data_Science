"""Nombres de archivo seguros a partir de texto libre (funciones puras)."""

import re

MAX_NOMBRE = 80  # caracteres de un nombre saneado


def sanear(texto: str) -> str:
    """Deja solo letras (también con tilde), números, guion y guion bajo; lo demás pasa a `_`.

    Sin caracteres de ruta, de cabecera ni de línea nueva. Máximo `MAX_NOMBRE` caracteres; si no
    queda nada, `datos`.
    """
    texto = re.sub(r"[^\w-]+", "_", texto)
    return re.sub(r"_+", "_", texto)[:MAX_NOMBRE].strip("_") or "datos"


def sin_extension(nombre: str, extensiones: set[str] | frozenset[str]) -> str:
    """Último componente de la ruta (con `/` o `\\`) sin su extensión si es una de `extensiones`."""
    base = re.split(r"[/\\]", nombre)[-1]
    punto = base.rfind(".")
    if punto > 0 and base[punto:].lower() in extensiones:
        return base[:punto]
    return base

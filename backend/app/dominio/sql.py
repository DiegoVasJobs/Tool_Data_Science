"""Escritura segura de SQL: identificadores y literales (ADR 0005).

Una vista de DuckDB no acepta parámetros, así que los valores de los pasos se escriben como
literales. `literal()` es la única forma de hacerlo: cualquier valor nuevo pasa por ella y por sus
pruebas. Los nombres de columna se citan con `ident()` y siempre se validan antes contra las
columnas de la relación.
"""

import datetime
import math
import re

from app.errores import ParametroInvalido
from app.esquemas import TipoColumna, Valor

MAX_TEXTO = 10_000  # caracteres de un valor de texto
_MIN_ENTERO = -(2**63)  # rango exacto de un entero de 64 bits (BIGINT)
_MAX_ENTERO = 2**63 - 1
_ENTERO = re.compile(r"[+-]?[0-9]{1,30}")
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_FECHA = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_VERDADERO = frozenset({"true", "verdadero"})
_FALSO = frozenset({"false", "falso"})
_NOMBRES_DE_TIPO: dict[TipoColumna, str] = {
    "entero": "un número entero",
    "decimal": "un número",
    "texto": "un texto",
    "fecha": "una fecha con el formato AAAA-MM-DD",
    "booleano": "verdadero o falso",
}


def ident(nombre: str) -> str:
    """Cita un nombre de columna como identificador (comillas dobles, duplicando las internas).

    Solo se usa con nombres que ya se validaron contra las columnas de la tabla.
    """
    return '"' + nombre.replace('"', '""') + '"'


def mostrar_numero(numero: float) -> str:
    """Número para un texto en español, como la interfaz: 2 (no 2.0), 2,5, 2500, 10.000."""
    if isinstance(numero, float) and numero.is_integer() and abs(numero) < 1e15:
        numero = int(numero)
    texto = str(numero) if isinstance(numero, int) else f"{numero:.15g}"
    if "e" in texto or "n" in texto:  # notación científica, inf o nan: tal cual, con coma
        return texto.replace(".", ",")
    entero, _, decimales = texto.partition(".")
    signo = "-" if entero.startswith("-") else ""
    digitos = entero.lstrip("-")
    if len(digitos) >= 5:  # la norma del español no separa los números de cuatro cifras
        digitos = f"{int(digitos):,}".replace(",", ".")
    return signo + digitos + ("," + decimales if decimales else "")


def mostrar(valor: object) -> str:
    """Valor acortado y sin saltos de línea, para citarlo en un mensaje."""
    texto = " ".join(str(valor).split())
    return texto if len(texto) <= 40 else texto[:37] + "..."


def _no_sirve(valor: object, tipo: TipoColumna, columna: str | None) -> ParametroInvalido:
    destino = f"la columna «{columna}»" if columna else "ese tipo de dato"
    return ParametroInvalido(
        f"El valor «{mostrar(valor)}» no sirve para {destino}: debe ser {_NOMBRES_DE_TIPO[tipo]}."
    )


def _texto(valor: str, columna: str | None) -> str:
    if len(valor) > MAX_TEXTO:
        raise ParametroInvalido(f"El texto es demasiado largo (máximo {MAX_TEXTO} caracteres).")
    if "\x00" in valor:
        raise _no_sirve(valor, "texto", columna)
    try:
        valor.encode("utf-8")
    except UnicodeEncodeError:
        raise _no_sirve(valor, "texto", columna) from None
    return "'" + valor.replace("'", "''") + "'"


def _entero(valor: Valor, columna: str | None) -> str:
    numero: int | None = None
    if isinstance(valor, bool):
        pass
    elif isinstance(valor, int):
        numero = valor
    elif isinstance(valor, float):
        if math.isfinite(valor) and valor.is_integer():
            numero = int(valor)
    elif isinstance(valor, str) and _ENTERO.fullmatch(valor.strip()):
        numero = int(valor.strip())
    if numero is None or not _MIN_ENTERO <= numero <= _MAX_ENTERO:
        raise _no_sirve(valor, "entero", columna)
    return str(numero)


def _decimal(valor: Valor, columna: str | None) -> str:
    numero: float | None = None
    if isinstance(valor, bool):
        pass
    elif isinstance(valor, int | float):
        try:
            numero = float(valor)
        except OverflowError:
            numero = None
    elif isinstance(valor, str) and _DECIMAL.fullmatch(valor.strip()):
        numero = float(valor.strip())
    if numero is None or not math.isfinite(numero):
        raise _no_sirve(valor, "decimal", columna)
    return repr(numero)


def _fecha(valor: Valor, columna: str | None) -> str:
    if isinstance(valor, str) and _FECHA.fullmatch(valor.strip()):
        try:
            fecha = datetime.date.fromisoformat(valor.strip())
        except ValueError:
            raise _no_sirve(valor, "fecha", columna) from None
        return f"DATE '{fecha.isoformat()}'"
    raise _no_sirve(valor, "fecha", columna)


def _booleano(valor: Valor, columna: str | None) -> str:
    if isinstance(valor, bool):
        return "TRUE" if valor else "FALSE"
    if isinstance(valor, str):
        texto = valor.strip().casefold()
        if texto in _VERDADERO:
            return "TRUE"
        if texto in _FALSO:
            return "FALSE"
    raise _no_sirve(valor, "booleano", columna)


def literal(valor: Valor, tipo_columna: TipoColumna, columna: str | None = None) -> str:
    """Valor como literal SQL del tipo de la columna. `columna` solo mejora el mensaje de error.

    - texto: entre comillas simples, duplicando las internas; también acepta números;
    - entero y decimal: número finito (sin NaN ni infinito); un texto solo si es un número;
    - fecha: texto AAAA-MM-DD válido, como `DATE '...'`;
    - booleano: `TRUE` o `FALSE`;
    - None: `NULL`.
    Cualquier otro valor o tipo incompatible lanza ParametroInvalido.
    """
    if valor is None:
        return "NULL"
    if tipo_columna == "texto":
        if isinstance(valor, bool):
            raise _no_sirve(valor, "texto", columna)
        if isinstance(valor, int | float):
            return _texto(
                _decimal(valor, columna) if isinstance(valor, float) else str(valor), columna
            )
        if isinstance(valor, str):
            return _texto(valor, columna)
        raise _no_sirve(valor, "texto", columna)
    if tipo_columna == "entero":
        return _entero(valor, columna)
    if tipo_columna == "decimal":
        return _decimal(valor, columna)
    if tipo_columna == "fecha":
        return _fecha(valor, columna)
    if tipo_columna == "booleano":
        return _booleano(valor, columna)
    raise _no_sirve(valor, "texto", columna)  # tipo desconocido: no se escribe nada

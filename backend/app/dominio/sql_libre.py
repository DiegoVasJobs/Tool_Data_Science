"""Consultas SQL escritas a mano (ADR 0007): funciones puras, sin DuckDB ni archivos.

La consulta se valida sobre el árbol que devuelve `json_serialize_sql` (lo lee `servicios.pasos`),
con listas de lo permitido: lo que no se conoce se rechaza. Se ejecuta el texto de la persona,
envuelto, y se comprueba que su árbol dentro del texto final sea el mismo que se validó.

Los mensajes nunca llevan el texto de DuckDB: solo frases propias, que nombran únicamente lo que
la persona escribió en su consulta.
"""

# ruff: noqa: S608
# Justificación: la consulta de la persona se valida antes (árbol con listas de lo permitido) y el
# resto del SQL son constantes de este módulo y nombres citados con ident().

import re
from typing import Any, NoReturn

from app.dominio.funciones_sql import FUNCIONES, OPERADORES
from app.dominio.sql import ident, mostrar
from app.errores import ParametroInvalido

MAX_LARGO_RELLENO = 10_000  # segundo argumento de `lpad` y `rpad`
MAX_NOMBRE_COLUMNA = 256  # el mismo máximo de `esquemas.NombreColumna`
TIPOS_DE_NODO = ("SELECT_NODE", "SET_OPERATION_NODE", "RECURSIVE_CTE_NODE")
FUNCIONES_DE_TABLA = frozenset({"range", "generate_series", "unnest"})

MSG_VACIA = "Escriba una consulta que empiece con SELECT."
MSG_CARACTERES = "La consulta tiene caracteres de control que no se permiten."
MSG_ANIDADA = "La consulta tiene demasiados niveles anidados."
MSG_UNA_SENTENCIA = "Escriba una sola consulta: quite lo que está después del primer «;»."
MSG_SOLO_SELECT = "Solo se permiten consultas que leen datos (SELECT)."
MSG_PIVOT = "PIVOT necesita la lista de valores: escriba PIVOT … ON columna IN ('a', 'b') USING …"
MSG_SHOW = "SHOW, DESCRIBE y SUMMARIZE no se pueden usar: escriba un SELECT."
MSG_PARAMETRO = "La consulta no admite parámetros (? o $1): escriba los valores."
MSG_NO_PERMITIDA = "La consulta usa algo que no está permitido."
MSG_ESQUEMA = "Escriba los nombres de tablas y tipos sin esquema ni base delante."
MSG_METODO = "Escriba las funciones como funcion(columna), sin esquema ni punto delante."
MSG_RELLENO = "En lpad y rpad, el largo tiene que ser un número escrito entre 0 y 10.000."
MSG_TAMANO_FIJO = "No se permiten listas de tamaño fijo: use una lista sin tamaño (INTEGER[])."
MSG_DISTINTA = "La consulta no se pudo comprobar. Revise paréntesis, comillas y comentarios."
MSG_GENERAL = "La consulta no es válida. Revise nombres de columnas, tipos y funciones."
MSG_SINTAXIS = "Error de sintaxis en la consulta."
MSG_NUMERO_GRANDE = (
    "Un número del resultado es demasiado grande. Conviértalo a DOUBLE en la consulta."
)

_MINUSCULAS = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_RELACION_ANTERIOR = re.compile(r"datos|paso_[0-9]{1,3}")
# Nombres sin paréntesis que DuckDB resuelve como función de la sesión si no hay esa columna.
_PALABRAS_DE_SESION = frozenset(
    {
        "current_catalog",
        "current_database",
        "current_role",
        "current_schema",
        "current_user",
        "session_user",
        "user",
    }
)
_CATALOGOS = ("duckdb_", "pragma_", "sqlite_", "pg_", "information_schema", "aux_", "paso_")
_RESERVADOS = frozenset({"anterior", "origen", "datos"})
_INTERCALACIONES = frozenset({"binary", "c", "noaccent", "nocase", "nfc", "posix"})
# `type` de los nodos del árbol que no son expresiones, consultas ni tablas.
_OTROS_NODOS = frozenset(
    {
        "ASCENDING",
        "DESCENDING",
        "DISTINCT_MODIFIER",
        "LIMIT_MODIFIER",
        "LIMIT_PERCENT_MODIFIER",
        "ORDER_DEFAULT",
        "ORDER_MODIFIER",
    }
)
_CLASES = frozenset(
    {
        "BETWEEN",
        "CASE",
        "CAST",
        "COLLATE",
        "COLUMN_REF",
        "COMPARISON",
        "CONJUNCTION",
        "CONSTANT",
        "FUNCTION",
        "LAMBDA",
        "OPERATOR",
        "POSITIONAL_REFERENCE",
        "STAR",
        "SUBQUERY",
        "TYPE",
        "WINDOW",
    }
)


def _clave(nombre: str) -> str:
    """Nombre sin distinguir mayúsculas como lo hace DuckDB (solo las letras ASCII)."""
    return nombre.translate(_MINUSCULAS)


def _rechazar(mensaje: str = MSG_NO_PERMITIDA) -> NoReturn:
    raise ParametroInvalido(mensaje)


# --- texto -----------------------------------------------------------------------------------


def comprobar_caracteres(consulta: str) -> None:
    """Rechaza los caracteres de control (salvo tabulación y saltos de línea) y los que no se
    pueden codificar. Va antes de separar la consulta en símbolos."""
    if any((ord(c) < 32 and c not in "\t\n\r") or ord(c) == 127 for c in consulta):
        _rechazar(MSG_CARACTERES)
    try:
        consulta.encode("utf-8")
    except UnicodeEncodeError:
        _rechazar(MSG_CARACTERES)


def limpiar(consulta: str, simbolos: list[tuple[int, bool]]) -> str:
    """La consulta sin la tanda final de «;» y comentarios (desde el primer «;» de esa tanda) ni
    espacios al final. Rechaza una consulta vacía o con solo comentarios.

    `simbolos` son los de DuckDB: (posición en bytes de UTF-8, es un comentario). Así un «;» o un
    «--» dentro de un texto no se confunden con los de la consulta.
    """
    comprobar_caracteres(consulta)
    datos = consulta.encode("utf-8")
    corte = None
    for posicion, comentario in reversed(simbolos):
        if comentario:
            continue
        if datos[posicion : posicion + 1] != b";":
            break
        corte = posicion
    # Se decide con los símbolos y no con una expresión regular: una línea de guiones largos la
    # hacía crecer de forma exponencial, sin poder cortarla.
    if not any(not comentario and (corte is None or p < corte) for p, comentario in simbolos):
        _rechazar(MSG_VACIA)
    return (consulta if corte is None else datos[:corte].decode("utf-8")).rstrip()


def nombres_permitidos(n: int) -> list[str]:
    """Nombres que puede leer la consulta del paso `n`."""
    return ["anterior", "origen", *(f"paso_{i}" for i in range(1, n))]


def envolver(consulta: str, relacion_anterior: str) -> str:
    """El texto que se ejecuta. Los saltos de línea evitan que un comentario final de la consulta
    se coma el paréntesis que la cierra."""
    if not _RELACION_ANTERIOR.fullmatch(relacion_anterior):
        raise ValueError("Relación de origen no válida.")
    return (
        f"WITH anterior AS (SELECT * FROM {ident(relacion_anterior)}), "
        f'origen AS (SELECT * FROM "datos") SELECT * FROM (\n{consulta}\n)'
    )


def comprobar_sentencias(tipos: list[str], consulta: str) -> None:
    """`tipos` son los de las sentencias que separa DuckDB: tiene que haber un solo SELECT."""
    if tipos == ["SELECT"]:
        return
    # Un PIVOT sin IN se convierte en varias sentencias (crea un tipo y después consulta).
    if re.search(r"\bpivot\b", consulta, re.IGNORECASE):
        _rechazar(MSG_PIVOT)
    _rechazar(MSG_UNA_SENTENCIA if len(tipos) > 1 else MSG_SOLO_SELECT)


# --- árbol -----------------------------------------------------------------------------------


def validar(
    nodo: dict[str, Any], permitidos: list[str], columnas: frozenset[str] = frozenset()
) -> frozenset[str]:
    """Valida el árbol de una consulta (el `node` de `json_serialize_sql`).

    `permitidos` son los nombres de tabla que puede leer; `columnas`, las columnas de esas tablas
    (para distinguir una columna llamada `user` de la función de la sesión). Recorre todo el árbol
    sin recursión; cada nodo lleva los nombres de `WITH` visibles en ese punto.

    Devuelve los nombres permitidos que la consulta lee de verdad, en minúsculas.
    """
    validador = _Validador(permitidos, columnas)
    validador.recorrer(nodo)
    return frozenset(validador.usados)


class _Validador:
    def __init__(self, permitidos: list[str], columnas: frozenset[str]) -> None:
        self.permitidos = permitidos
        self.nombres = frozenset(_clave(p) for p in permitidos)
        self.columnas = frozenset(_clave(c) for c in columnas)
        self.usados: set[str] = set()
        # (valor, contexto: "consulta", "tabla" u "otro", nombres de WITH visibles)
        self.pendientes: list[tuple[Any, str, frozenset[str]]] = []

    def recorrer(self, nodo: dict[str, Any]) -> None:
        self.pendientes.append((nodo, "consulta", frozenset()))
        while self.pendientes:
            valor, contexto, visibles = self.pendientes.pop()
            if contexto == "consulta":
                self._consulta(valor, visibles)
            elif contexto == "tabla":
                self._tabla(valor, visibles)
            elif isinstance(valor, list):
                self.pendientes.extend((v, "otro", visibles) for v in valor)
            elif isinstance(valor, dict):
                self._otro(valor, visibles)

    def _hijos(self, valor: dict[str, Any], visibles: frozenset[str], *salvo: str) -> None:
        for clave, hijo in valor.items():
            if clave in salvo:
                continue
            if clave in ("node", "query_node") and hijo is not None:
                self.pendientes.append((hijo, "consulta", visibles))
            elif clave == "from_table" and hijo is not None:
                self.pendientes.append((hijo, "tabla", visibles))
            else:
                self.pendientes.append((hijo, "otro", visibles))

    @staticmethod
    def _sin_esquema(valor: dict[str, Any], mensaje: str = MSG_ESQUEMA) -> None:
        if any(valor.get(c) for c in ("schema", "schema_name", "catalog", "catalog_name")):
            _rechazar(mensaje)
        calificado = valor.get("qualified_name")
        if calificado and len(calificado.get("path") or []) > 1:
            _rechazar(mensaje)

    def _nombre_de_with(self, nombre: object) -> str:
        if not isinstance(nombre, str):
            _rechazar()
        clave = _clave(nombre)
        if clave in self.nombres or clave in _RESERVADOS or clave.startswith(_CATALOGOS):
            _rechazar(f"No se puede usar «{mostrar(nombre)}» como nombre en WITH: está reservado.")
        return clave

    def _consulta(self, nodo: Any, visibles: frozenset[str]) -> None:
        if not isinstance(nodo, dict) or nodo.get("type") not in TIPOS_DE_NODO:
            _rechazar()
        self._sin_esquema(nodo)
        # Cada WITH ve los de afuera y los anteriores de su lista, no a sí mismo.
        for entrada in (nodo.get("cte_map") or {}).get("map") or []:
            nombre = self._nombre_de_with(entrada.get("key"))
            self._hijos(entrada.get("value") or {}, visibles)
            visibles = visibles | {nombre}
        salvo = ["type", "cte_map"]
        if nodo["type"] == "SET_OPERATION_NODE":
            hijos = [*(nodo.get("children") or []), nodo.get("left"), nodo.get("right")]
            self.pendientes.extend((h, "consulta", visibles) for h in hijos if h is not None)
            salvo += ["children", "left", "right"]
        elif nodo["type"] == "RECURSIVE_CTE_NODE":
            nombre = self._nombre_de_with(nodo.get("cte_name"))
            self.pendientes.append((nodo.get("left"), "consulta", visibles))
            # Solo la parte que se repite se puede leer a sí misma.
            self.pendientes.append((nodo.get("right"), "consulta", visibles | {nombre}))
            salvo += ["left", "right"]
        self._hijos(nodo, visibles, *salvo)

    def _tabla(self, tabla: Any, visibles: frozenset[str]) -> None:
        if not isinstance(tabla, dict):
            _rechazar()
        tipo = tabla.get("type")
        self._sin_esquema(tabla)
        salvo = ["type"]
        if tipo == "BASE_TABLE":
            nombre = str(tabla.get("table_name") or "")
            if tabla.get("at_clause"):
                _rechazar()
            if _clave(nombre) not in self.nombres and _clave(nombre) not in visibles:
                _rechazar(
                    f"No existe la tabla «{mostrar(nombre)}». Puede leer: "
                    f"{', '.join(self.permitidos)}."
                )
            if _clave(nombre) in self.nombres:
                self.usados.add(_clave(nombre))
        elif tipo == "TABLE_FUNCTION":
            funcion = tabla.get("function")
            if not isinstance(funcion, dict) or funcion.get("class") != "FUNCTION":
                _rechazar()
            self._sin_esquema(funcion, MSG_METODO)
            nombre = str(funcion.get("function_name") or "")
            if _clave(nombre) not in FUNCIONES_DE_TABLA:
                _rechazar(
                    f"La función «{mostrar(nombre)}» no se puede usar como tabla. Solo range, "
                    "generate_series y unnest."
                )
            self._hijos(funcion, visibles, "type", "class")
            salvo.append("function")
        elif tipo == "JOIN":
            self.pendientes.append((tabla.get("left"), "tabla", visibles))
            self.pendientes.append((tabla.get("right"), "tabla", visibles))
            salvo += ["left", "right"]
        elif tipo == "PIVOT":
            self.pendientes.append((tabla.get("source"), "tabla", visibles))
            if any(p.get("pivot_enum") for p in tabla.get("pivots") or []):
                _rechazar(MSG_PIVOT)
            salvo.append("source")
        elif tipo == "SHOW_REF":
            _rechazar(MSG_SHOW)
        elif tipo not in ("SUBQUERY", "EMPTY", "EXPRESSION_LIST"):
            _rechazar()
        self._hijos(tabla, visibles, *salvo)

    def _otro(self, valor: dict[str, Any], visibles: frozenset[str]) -> None:
        self._sin_esquema(
            valor, MSG_METODO if valor.get("class") in ("FUNCTION", "WINDOW") else MSG_ESQUEMA
        )
        if "class" in valor:
            self._expresion(valor)
        else:
            tipo = valor.get("type")
            if isinstance(tipo, str) and tipo not in _OTROS_NODOS:
                _rechazar()
        self._hijos(valor, visibles)

    def _expresion(self, nodo: dict[str, Any]) -> None:
        clase = nodo["class"]
        if clase == "PARAMETER":
            _rechazar(MSG_PARAMETRO)
        if clase not in _CLASES:
            _rechazar()
        if clase in ("FUNCTION", "WINDOW"):
            self._funcion(nodo)
        elif clase == "COLUMN_REF":
            nombres = nodo.get("column_names") or []
            if len(nombres) == 1:
                clave = _clave(str(nombres[0]))
                if clave in _PALABRAS_DE_SESION and clave not in self.columnas:
                    _rechazar(f"No existe la columna «{mostrar(nombres[0])}».")
        elif clase == "TYPE":
            if _clave(str(nodo.get("type_name") or "")) == "array":
                _rechazar(MSG_TAMANO_FIJO)
        elif clase == "COLLATE":
            partes = _clave(str(nodo.get("collation") or "")).split(".")
            if not set(partes) <= _INTERCALACIONES:
                _rechazar("Esa intercalación (COLLATE) no está permitida: use nocase o noaccent.")

    def _funcion(self, nodo: dict[str, Any]) -> None:
        nombre = _clave(str(nodo.get("function_name") or ""))
        if nombre not in FUNCIONES and nombre not in OPERADORES:
            _rechazar(f"La función «{mostrar(nombre)}» no existe o no está permitida.")
        if nodo.get("export_state"):
            _rechazar()
        if nombre in ("lpad", "rpad"):
            argumentos = nodo.get("arguments") or []
            largo = argumentos[1].get("expression") if len(argumentos) > 1 else None
            literal = (largo or {}).get("literal") or {}
            texto = str(literal.get("text", ""))
            if (
                (largo or {}).get("class") != "CONSTANT"
                or literal.get("kind") != "INTEGER"
                or not re.fullmatch(r"[0-9]{1,5}", texto)
                or int(texto) > MAX_LARGO_RELLENO
            ):
                _rechazar(MSG_RELLENO)


def columnas_nombradas(nodo: dict[str, Any]) -> frozenset[str] | None:
    """Los textos del árbol (con `casefold`), entre los que están todas las columnas que la
    consulta puede leer; `None` si puede leer columnas que no nombra.

    Sirve para copiar al proceso aparte solo esas columnas. Ante la duda sobran nombres: un texto
    o un alias que coincide con una columna solo hace copiar una de más.
    """
    textos: set[str] = set()
    tablas: set[str] = set()
    sueltas: set[str] = set()
    pendientes: list[Any] = [nodo]
    while pendientes:
        valor = pendientes.pop()
        if isinstance(valor, str):
            textos.add(valor.casefold())
        elif isinstance(valor, list):
            pendientes.extend(valor)
        elif isinstance(valor, dict):
            # `*`, COLUMNS(…), #1, NATURAL JOIN, PIVOT y UNPIVOT, y los alias de columnas por
            # posición: `anterior AS t(a, b)`.
            if (
                valor.get("class") in ("STAR", "POSITIONAL_REFERENCE")
                or valor.get("type") == "PIVOT"
                or valor.get("ref_type") == "NATURAL"
                or valor.get("column_name_alias")
            ):
                return None
            nombres = valor.get("column_names")
            if valor.get("class") == "COLUMN_REF" and nombres and len(nombres) == 1:
                sueltas.add(str(nombres[0]).casefold())
            elif "class" not in valor:
                tablas.update(
                    str(valor[c]).casefold() for c in ("alias", "table_name") if valor.get(c)
                )
            pendientes.extend(valor.values())
    # `SELECT t FROM anterior t` devuelve la fila entera.
    return None if sueltas & tablas else frozenset(textos)


def _sin_posiciones(valor: Any) -> Any:
    if isinstance(valor, dict):
        return {
            k: _sin_posiciones(v)
            for k, v in valor.items()
            if k not in ("query_location", "query_location_length")
        }
    if isinstance(valor, list):
        return [_sin_posiciones(v) for v in valor]
    return valor


def misma_consulta(validado: dict[str, Any], final: dict[str, Any]) -> None:
    """Comprueba que el texto final sea `SELECT * FROM (<lo validado>)` y nada más."""
    try:
        tabla = final.get("from_table") or {}
        igual = (
            tabla.get("type") == "SUBQUERY"
            and not final.get("modifiers")
            and not final.get("where_clause")
            and [e.get("class") for e in final.get("select_list") or []] == ["STAR"]
            and _sin_posiciones(tabla["subquery"]["node"]) == _sin_posiciones(validado)
        )
    except RecursionError:
        _rechazar(MSG_ANIDADA)
    if not igual:
        _rechazar(MSG_DISTINTA)


# --- resultado -------------------------------------------------------------------------------

_TIPOS_QUE_SE_CONSERVAN = frozenset(
    """BOOLEAN TINYINT SMALLINT INTEGER BIGINT UTINYINT USMALLINT UINTEGER UBIGINT FLOAT DOUBLE
    DATE TIMESTAMP TIMESTAMP_S TIMESTAMP_MS TIMESTAMP_NS TIME UUID VARCHAR""".split()
)


def _nombres_unicos(nombres: list[str]) -> list[str]:
    """Nombres sin repetir (sin distinguir mayúsculas), con sufijo `_1`, `_2`, ..."""
    usados: set[str] = set()
    resultado = []
    for original in nombres:
        nombre, numero = original[:MAX_NOMBRE_COLUMNA] or "columna", 0
        while _clave(nombre) in usados:
            numero += 1
            sufijo = f"_{numero}"
            nombre = original[: MAX_NOMBRE_COLUMNA - len(sufijo)] + sufijo
        usados.add(_clave(nombre))
        resultado.append(nombre)
    return resultado


def _convertida(columna: str, tipo: str) -> str:
    """Expresión que deja la columna en un tipo que la herramienta maneja."""
    if tipo in _TIPOS_QUE_SE_CONSERVAN or tipo.startswith("DECIMAL("):
        return columna
    if tipo in ("HUGEINT", "UHUGEINT"):  # sum() de enteros
        return f"CAST({columna} AS BIGINT)"
    if tipo == "TIMESTAMP WITH TIME ZONE":
        return f"CAST({columna} AS TIMESTAMP)"
    if tipo.startswith(("STRUCT(", "MAP(", "UNION(")) or tipo.endswith("]"):
        return f"CAST(to_json({columna}) AS VARCHAR)"
    return f"CAST({columna} AS VARCHAR)"


def sql_del_resultado(envuelta: str, columnas: list[tuple[str, str]]) -> str:
    """SELECT que guarda el resultado. `columnas` son (nombre, tipo de DuckDB) de `envuelta`.

    Las columnas se nombran por posición (`c0`, `c1`, ...) porque la consulta puede repetir
    nombres.
    """
    posiciones = [f"c{i}" for i in range(len(columnas))]
    finales = _nombres_unicos([nombre for nombre, _ in columnas])
    partes = [
        f"{_convertida(posicion, tipo)} AS {ident(nombre)}"
        for posicion, (_, tipo), nombre in zip(posiciones, columnas, finales, strict=True)
    ]
    return f"SELECT {', '.join(partes)} FROM (\n{envuelta}\n) AS resultado({', '.join(posiciones)})"


# --- errores ---------------------------------------------------------------------------------

_SINTAXIS = re.compile(r'\A(?:Parser Error: )?syntax error at or near "([^\n]+?)"\s*(?:\n|\Z)')
# (patrón anclado al comienzo del mensaje, frase con el nombre citado)
_CON_NOMBRE: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(r"\A(?:[A-Za-z ]+Error: )?" + patron), frase)
    for patron, frase in (
        (r'Referenced column "([^\n"]+)" not found', "No existe la columna «{}»."),
        (r'Table "[^\n"]+" does not have a column named "([^\n"]+)"', "No existe la columna «{}»."),
        (r'Referenced table "([^\n"]+)" not found', "No existe la tabla «{}»."),
        (r"Table with name ([^\s!]+) does not exist", "No existe la tabla «{}»."),
        (r"\w+ Function with name ([^\s!]+) does not exist", "No existe la función «{}»."),
        (
            r"No function matches the given name and argument types '([^\n'(]+)\(",
            "«{}» no admite esos tipos de datos. Convierta las columnas con CAST.",
        ),
        (
            r'column "([^\n"]+)" must appear in the GROUP BY',
            "La columna «{}» tiene que estar en GROUP BY o dentro de una función de agregación "
            "(por ejemplo, sum o any_value).",
        ),
        (
            r'Ambiguous reference to column name "([^\n"]+)"',
            "La columna «{}» está en más de una tabla: escriba tabla.columna.",
        ),
    )
)
_SIN_NOMBRE: tuple[tuple[str, str], ...] = (
    ("unterminated string", "Falta cerrar una comilla."),
    ("unterminated quoted identifier", "Falta cerrar una comilla."),
    ("unterminated /* comment", "Falta cerrar un comentario."),
    ("Max expression depth", MSG_ANIDADA),
    (
        "Set operations can only apply",
        "Las consultas unidas con UNION tienen que devolver la misma cantidad de columnas.",
    ),
)
MSG_CONVERSION = (
    "Un valor no se pudo convertir a ese tipo. Use TRY_CAST para que quede vacío lo que no sirve."
)
MSG_DESBORDE = "Un cálculo da un número fuera de rango. Convierta a DOUBLE antes de calcular."


# Un entero de más de 64 bits (por ejemplo, una suma muy grande) no cabe en el resultado.
_NO_CABE = re.compile(r"\A[A-Za-z ]+Error: Type U?INT128 [^\n]*destination type U?INT64")


def traducir_error(clase: str, mensaje: str, consulta: str) -> str:
    """Frase para un error de DuckDB. `clase` es el nombre de la excepción. Solo cita un nombre si
    aparece en la consulta de la persona (así no salen nombres internos, rutas ni datos)."""
    escrito = consulta.casefold()
    if _NO_CABE.match(mensaje):
        return MSG_NUMERO_GRANDE
    encontrado = _SINTAXIS.match(mensaje)
    if encontrado:
        cerca = encontrado.group(1)
        if cerca.casefold() in escrito:
            return f"Error de sintaxis cerca de «{mostrar(cerca)}»."
        return MSG_SINTAXIS
    for patron, frase in _CON_NOMBRE:
        encontrado = patron.match(mensaje)
        if encontrado:
            nombre = encontrado.group(1)
            return frase.format(mostrar(nombre)) if nombre.casefold() in escrito else MSG_GENERAL
    primera = mensaje.partition("\n")[0]
    for texto, frase in _SIN_NOMBRE:
        if texto in primera:
            return frase
    if clase == "ConversionException" or "Could not parse string" in primera:
        return MSG_CONVERSION
    if clase == "OutOfRangeException":
        return MSG_DESBORDE
    if clase == "ParserException":
        return MSG_SINTAXIS
    return MSG_GENERAL

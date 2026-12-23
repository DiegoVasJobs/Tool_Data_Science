"""Pasos del viaje de los datos como SQL (ADR 0005): funciones puras, sin DuckDB ni archivos.

Cada paso se convierte en un SELECT sobre la relación anterior (`datos` o `paso_N`). Reglas
(salvo el paso SQL, que se valida en `dominio/sql_libre.py`, ADR 0007):
- no hay SQL escrito por la persona usuaria: el paso es un modelo cerrado y se arma el texto aquí;
- los nombres de columna se validan contra las columnas de la relación y se citan con `ident()`;
- los valores se escriben solo con `literal()`;
- los nombres de columna se comparan sin distinguir mayúsculas (así lo hace DuckDB).

Decisiones de comportamiento:
- "vacío" en una columna de texto es nulo, cadena vacía o solo espacios; en las demás, nulo.
  Lo usan igual el filtro y «limpiar vacíos» (`_vacio`);
- `distinto` incluye las filas vacías (`IS DISTINCT FROM`), igual que `!=` en pandas;
- dividir por cero da vacío (DuckDB daría infinito o NaN);
- las agregaciones se llaman `conteo`, `suma_<col>`, `promedio_<col>`, `minimo_<col>`,
  `maximo_<col>`; si un nombre ya existe se agrega `_2`, `_3`, ...;
- al unir, una columna del otro archivo que repite un nombre lleva el sufijo `_2` (`_3`, ...) y
  la columna de unión del otro lado no se repite si se llama igual.
"""

# ruff: noqa: S608
# Justificación: el SQL solo incluye nombres de columna validados contra la relación y citados con
# ident(), la relación de origen (validada con una expresión regular), constantes de este módulo
# y valores escritos con literal(). Nunca texto libre.

import re

from app.dominio.sql import ident, literal, mostrar, mostrar_numero
from app.dominio.sql_libre import envolver, limpiar
from app.errores import ParametroInvalido
from app.esquemas import (
    Columna,
    Paso,
    PasoAgrupar,
    PasoCambiarTipo,
    PasoColumnaCalculada,
    PasoFiltrar,
    PasoLimpiarNulos,
    PasoRenombrar,
    PasoSQL,
    PasoUnir,
    TipoColumna,
)

_RELACION = re.compile(r"(?:datos|paso_[0-9]{1,3}|aux_[0-9]{1,3})")
_NUMERICOS: tuple[TipoColumna, ...] = ("entero", "decimal")
_SIMBOLO = {"suma": "+", "resta": "-", "multiplicacion": "*"}
_SIMBOLO_TEXTO = {"suma": "+", "resta": "−", "multiplicacion": "×", "division": "÷"}
_OPERADOR_SQL = {
    "igual": "=",
    "mayor": ">",
    "mayor_igual": ">=",
    "menor": "<",
    "menor_igual": "<=",
}
_OPERADOR_TEXTO = {
    "igual": "igual a",
    "distinto": "distinto de",
    "mayor": "mayor que",
    "mayor_igual": "mayor o igual que",
    "menor": "menor que",
    "menor_igual": "menor o igual que",
    "contiene": "contiene",
    "vacio": "está vacío",
    "no_vacio": "no está vacío",
}
_FUNCION_SQL = {
    "conteo": "count",
    "suma": "sum",
    "promedio": "avg",
    "minimo": "min",
    "maximo": "max",
}
_FUNCION_TEXTO = {
    "conteo": "conteo",
    "suma": "suma",
    "promedio": "promedio",
    "minimo": "mínimo",
    "maximo": "máximo",
}
_PATRON_ENTERO_SQL = "'^[+-]?[0-9]+$'"
_PATRON_DECIMAL_SQL = "'^[+-]?([0-9]+[.]?[0-9]*|[.][0-9]+)([eE][+-]?[0-9]+)?$'"
_PATRON_FECHA_SQL = "'^[0-9]{4}-[0-9]{2}-[0-9]{2}$'"
_VERDADERO_SQL = "('true', 'verdadero')"
_FALSO_SQL = "('false', 'falso')"

# Relación auxiliar de una unión: (nombre de la tabla, sus columnas).
Derecha = tuple[str, list[Columna]]


# --- ayudas ---------------------------------------------------------------------------------


def _clave(nombre: str) -> str:
    return nombre.casefold()


def _buscar(columnas: list[Columna], nombre: str) -> Columna:
    for c in columnas:
        if c.nombre == nombre:
            return c
    raise ParametroInvalido(f"No existe la columna «{nombre}» en el paso anterior.")


def _numerica(columnas: list[Columna], nombre: str) -> Columna:
    c = _buscar(columnas, nombre)
    if c.tipo not in _NUMERICOS:
        raise ParametroInvalido(f"La columna «{nombre}» no es numérica.")
    return c


def _nombre_nuevo(nombre: str, existentes: list[str], para: str) -> None:
    """Valida el nombre de una columna nueva: con texto, sin caracteres de control y sin repetir."""
    if not nombre.strip() or any(ord(c) < 32 for c in nombre):
        raise ParametroInvalido(f"El nombre de {para} no es válido: escriba un nombre con letras.")
    if _clave(nombre) in {_clave(e) for e in existentes}:
        raise ParametroInvalido(f"Ya existe una columna llamada «{nombre}».")


def _proyeccion(columnas: list[Columna], cambios: dict[str, str] | None = None) -> str:
    """Lista de columnas; `cambios` reemplaza la expresión de algunas (con su mismo nombre)."""
    partes = []
    for c in columnas:
        col = ident(c.nombre)
        if cambios and c.nombre in cambios:
            partes.append(f"{cambios[c.nombre]} AS {col}")
        else:
            partes.append(col)
    return ", ".join(partes)


def _origen(origen: str) -> str:
    if not _RELACION.fullmatch(origen):
        raise ValueError("Relación de origen no válida.")
    return origen


def _unica(base: str, usados: set[str]) -> str:
    """`base` o `base_2`, `base_3`... el primero que no esté en `usados` (sin mayúsculas)."""
    nombre, n = base, 2
    while _clave(nombre) in usados:
        nombre = f"{base}_{n}"
        n += 1
    usados.add(_clave(nombre))
    return nombre


def _como_texto(col: str) -> str:
    return f"CAST({col} AS VARCHAR)"


# --- filtrar --------------------------------------------------------------------------------


def _escapar_like(texto: str) -> str:
    return texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _vacio(c: Columna) -> str:
    col = ident(c.nombre)
    if c.tipo == "texto":
        return f"({col} IS NULL OR trim({_como_texto(col)}) = '')"
    return f"{col} IS NULL"


def _no_vacio(c: Columna) -> str:
    return f"NOT {_vacio(c)}"


def _con_valor(p: PasoFiltrar | PasoLimpiarNulos) -> None:
    if p.valor is None:
        raise ParametroInvalido("Falta el valor del paso.")


def _valor_comparable(c: Columna, p: PasoFiltrar) -> str:
    _con_valor(p)
    try:
        return literal(p.valor, c.tipo, c.nombre)
    except ParametroInvalido:
        if c.tipo != "entero":
            raise
        # Una columna entera se puede comparar con 1.5 (mayor que 1.5): el literal es decimal.
        try:
            return literal(p.valor, "decimal", c.nombre)
        except ParametroInvalido:
            return literal(p.valor, "entero", c.nombre)  # lanza el error del tipo entero


def _filtrar(p: PasoFiltrar, origen: str, columnas: list[Columna]) -> str:
    c = _buscar(columnas, p.columna)
    col = ident(c.nombre)
    if p.operador == "vacio":
        condicion = _vacio(c)
    elif p.operador == "no_vacio":
        condicion = _no_vacio(c)
    elif p.operador == "contiene":
        _con_valor(p)
        if isinstance(p.valor, bool):
            raise ParametroInvalido("El texto a buscar no puede ser verdadero o falso.")
        buscado = _escapar_like(p.valor if isinstance(p.valor, str) else str(p.valor))
        condicion = (
            f"{_como_texto(col)} ILIKE '%' || {literal(buscado, 'texto', c.nombre)} || '%' "
            "ESCAPE '\\'"
        )
    else:
        if c.tipo == "booleano" and p.operador not in ("igual", "distinto"):
            raise ParametroInvalido(
                f"La columna «{c.nombre}» es de verdadero o falso: solo se puede filtrar por "
                "igual o distinto."
            )
        valor = _valor_comparable(c, p)
        if p.operador == "distinto":
            condicion = f"{col} IS DISTINCT FROM {valor}"
        else:
            condicion = f"{col} {_OPERADOR_SQL[p.operador]} {valor}"
    return f"SELECT * FROM {_origen(origen)} WHERE {condicion}"


# --- cambiar tipo ---------------------------------------------------------------------------


def _expresion_tipo(c: Columna, nuevo: TipoColumna) -> str:
    """Expresión que convierte la columna al tipo nuevo; lo que no se puede convertir queda nulo.

    No se confía en TRY_CAST para texto a entero (E-005: '1.5' daría 2) ni para texto a decimal
    ('nan' daría NaN): se valida el texto con una expresión regular antes.
    """
    col = ident(c.nombre)
    viejo = c.tipo
    if viejo == nuevo:
        raise ParametroInvalido(f"La columna «{c.nombre}» ya es de tipo {nuevo}.")
    if viejo == "fecha" and nuevo != "texto":
        raise ParametroInvalido(f"Una fecha solo se puede convertir a texto («{c.nombre}»).")
    if nuevo == "fecha" and viejo != "texto":
        raise ParametroInvalido(f"Solo un texto se puede convertir a fecha («{c.nombre}»).")
    limpio = f"trim({_como_texto(col)})"
    if nuevo == "texto":
        return f"TRY_CAST({col} AS VARCHAR)"
    if nuevo == "fecha":
        # DuckDB también acepta 'infinity', 'epoch', '2024-1-5' o con hora: solo AAAA-MM-DD.
        return (
            f"CASE WHEN regexp_matches({limpio}, {_PATRON_FECHA_SQL}) "
            f"THEN TRY_CAST({limpio} AS DATE) END"
        )
    if nuevo == "entero":
        if viejo == "texto":
            return (
                f"CASE WHEN regexp_matches({limpio}, {_PATRON_ENTERO_SQL}) "
                f"THEN TRY_CAST({limpio} AS BIGINT) END"
            )
        return f"TRY_CAST({col} AS BIGINT)"  # un decimal se redondea
    if nuevo == "decimal":
        if viejo == "texto":
            return (
                f"CASE WHEN regexp_matches({limpio}, {_PATRON_DECIMAL_SQL}) "
                f"THEN TRY_CAST({limpio} AS DOUBLE) END"
            )
        return f"TRY_CAST({col} AS DOUBLE)"
    # booleano
    if viejo == "texto":
        minusculas = f"lower({limpio})"
        return (
            f"CASE WHEN {minusculas} IN {_VERDADERO_SQL} THEN TRUE "
            f"WHEN {minusculas} IN {_FALSO_SQL} THEN FALSE END"
        )
    return f"CASE WHEN {col} = 1 THEN TRUE WHEN {col} = 0 THEN FALSE END"


def _cambiar_tipo(p: PasoCambiarTipo, origen: str, columnas: list[Columna]) -> str:
    c = _buscar(columnas, p.columna)
    expresion = _expresion_tipo(c, p.nuevo_tipo)
    return f"SELECT {_proyeccion(columnas, {c.nombre: expresion})} FROM {_origen(origen)}"


def sql_no_convertidos(paso: PasoCambiarTipo, origen: str, columnas: list[Columna]) -> str:
    """Consulta que cuenta los valores con contenido que quedan vacíos al cambiar el tipo.

    En una columna de texto, la cadena vacía o con solo espacios no cuenta como contenido.
    """
    c = _buscar(columnas, paso.columna)
    col = ident(c.nombre)
    contenido = f"{col} IS NOT NULL"
    if c.tipo == "texto":
        contenido += f" AND trim({_como_texto(col)}) <> ''"
    return (
        f"SELECT count(*) FROM {_origen(origen)} "
        f"WHERE {contenido} AND ({_expresion_tipo(c, paso.nuevo_tipo)}) IS NULL"
    )


# --- limpiar nulos --------------------------------------------------------------------------


def _limpiar_nulos(p: PasoLimpiarNulos, origen: str, columnas: list[Columna]) -> str:
    elegidas: list[Columna] = []
    vistas: set[str] = set()
    for nombre in p.columnas:
        if nombre not in vistas:
            vistas.add(nombre)
            elegidas.append(_buscar(columnas, nombre))
    if not elegidas:
        elegidas = list(columnas)
    if p.accion == "eliminar_filas":
        condicion = " AND ".join(_no_vacio(c) for c in elegidas)
        return f"SELECT * FROM {_origen(origen)} WHERE {condicion}"
    _con_valor(p)
    cambios = {
        c.nombre: f"CASE WHEN {_vacio(c)} THEN {literal(p.valor, c.tipo, c.nombre)} "
        f"ELSE {ident(c.nombre)} END"
        for c in elegidas
    }
    return f"SELECT {_proyeccion(columnas, cambios)} FROM {_origen(origen)}"


# --- renombrar ------------------------------------------------------------------------------


def _renombrar(p: PasoRenombrar, origen: str, columnas: list[Columna]) -> str:
    c = _buscar(columnas, p.columna)
    if p.nuevo_nombre == c.nombre:
        raise ParametroInvalido(f"La columna «{c.nombre}» ya se llama así.")
    _nombre_nuevo(
        p.nuevo_nombre, [x.nombre for x in columnas if x.nombre != c.nombre], "la columna"
    )
    partes = []
    for x in columnas:
        if x.nombre == c.nombre:
            partes.append(f"{ident(x.nombre)} AS {ident(p.nuevo_nombre)}")
        else:
            partes.append(ident(x.nombre))
    return f"SELECT {', '.join(partes)} FROM {_origen(origen)}"


# --- columna calculada ----------------------------------------------------------------------


def _columna_calculada(p: PasoColumnaCalculada, origen: str, columnas: list[Columna]) -> str:
    if (p.derecha_columna is None) == (p.derecha_numero is None):
        raise ParametroInvalido("Elija una columna o escriba un número para la parte derecha.")
    _nombre_nuevo(p.nombre, [c.nombre for c in columnas], "la columna nueva")
    izquierda = _numerica(columnas, p.izquierda)
    a = ident(izquierda.nombre)
    if p.derecha_columna is not None:
        derecha = _numerica(columnas, p.derecha_columna)
        b = ident(derecha.nombre)
        enteros = izquierda.tipo == "entero" and derecha.tipo == "entero"
        a_hugeint, b_hugeint = f"CAST({a} AS HUGEINT)", f"CAST({b} AS HUGEINT)"
        a_doble, b_doble = f"CAST({a} AS DOUBLE)", f"CAST({b} AS DOUBLE)"
    else:
        numero = p.derecha_numero
        assert numero is not None
        texto = literal(numero, "decimal", "el número")
        entero = numero.is_integer() and abs(numero) <= 2**53
        if p.operador == "division" and numero == 0:
            raise ParametroInvalido("No se puede dividir por cero.")
        enteros = izquierda.tipo == "entero" and entero
        a_hugeint, b_hugeint = (
            f"CAST({a} AS HUGEINT)",
            f"CAST({int(numero)} AS HUGEINT)" if entero else texto,
        )
        a_doble, b_doble = f"CAST({a} AS DOUBLE)", texto
    if p.operador == "division":
        # Dividir por cero da vacío: DuckDB daría infinito o NaN.
        expresion = f"{a_doble} / NULLIF({b_doble}, 0)"
    elif enteros:
        # Se calcula en HUGEINT para no desbordar en medio de la cuenta y se vuelve a BIGINT: si no
        # cabe queda vacío (un HUGEINT rompería los pasos siguientes, ADR 0005).
        expresion = f"TRY_CAST({a_hugeint} {_SIMBOLO[p.operador]} {b_hugeint} AS BIGINT)"
    else:
        expresion = f"{a_doble} {_SIMBOLO[p.operador]} {b_doble}"
    return f"SELECT *, {expresion} AS {ident(p.nombre)} FROM {_origen(origen)}"


# --- agrupar --------------------------------------------------------------------------------


def _agrupar(p: PasoAgrupar, origen: str, columnas: list[Columna]) -> str:
    por: list[Columna] = []
    for nombre in p.por:
        if nombre in {c.nombre for c in por}:
            raise ParametroInvalido(f"La columna «{nombre}» está repetida en «agrupar por».")
        por.append(_buscar(columnas, nombre))
    usados = {_clave(c.nombre) for c in por}
    partes = [ident(c.nombre) for c in por]
    for a in p.agregaciones:
        if a.columna is None:
            if a.funcion != "conteo":
                raise ParametroInvalido("Elija la columna sobre la que calcular la agregación.")
            nombre = _unica("conteo", usados)
            partes.append(f"count(*) AS {ident(nombre)}")
            continue
        c = (
            _numerica(columnas, a.columna)
            if a.funcion in ("suma", "promedio")
            else _buscar(columnas, a.columna)
        )
        base = f"{a.funcion}_{c.nombre}"
        nombre = _unica(base, usados)
        partes.append(f"{_FUNCION_SQL[a.funcion]}({ident(c.nombre)}) AS {ident(nombre)}")
    if not por:
        # Sin columnas de grupo: un resumen de toda la tabla en una sola fila (con 0 filas de
        # entrada también da una fila, con conteo 0).
        return f"SELECT {', '.join(partes)} FROM {_origen(origen)}"
    posiciones = ", ".join(str(i) for i in range(1, len(por) + 1))
    orden = ", ".join(f"{i} ASC NULLS LAST" for i in range(1, len(por) + 1))
    # El ORDER BY deja las filas en un orden estable para paginar (un GROUP BY no lo garantiza).
    return (
        f"SELECT {', '.join(partes)} FROM {_origen(origen)} GROUP BY {posiciones} ORDER BY {orden}"
    )


# --- unir -----------------------------------------------------------------------------------


def columnas_de_union(
    p: PasoUnir, izquierda: list[Columna], derecha: list[Columna]
) -> list[tuple[Columna, str]]:
    """Valida la unión y devuelve las columnas del otro lado que se agregan: (columna, nombre
    final). Lanza ParametroInvalido si falta una columna de unión o sus tipos no se comparan."""
    ci = _buscar(izquierda, p.columna_izquierda)
    try:
        cd = _buscar(derecha, p.columna_derecha)
    except ParametroInvalido:
        raise ParametroInvalido(
            f"No existe la columna «{p.columna_derecha}» en el archivo que se une."
        ) from None
    numericos = ci.tipo in _NUMERICOS and cd.tipo in _NUMERICOS
    if ci.tipo != cd.tipo and not numericos:
        raise ParametroInvalido(
            f"No se pueden unir «{ci.nombre}» ({ci.tipo}) con «{cd.nombre}» ({cd.tipo}): "
            "los tipos no son comparables. Cambie el tipo de una de las dos columnas."
        )
    usados = {_clave(c.nombre) for c in izquierda}
    resultado: list[tuple[Columna, str]] = []
    for c in derecha:
        if c.nombre == cd.nombre and ci.nombre == cd.nombre:
            continue  # misma columna de unión en los dos lados: no se repite
        resultado.append((c, _unica(c.nombre, usados)))
    return resultado


def _unir(p: PasoUnir, origen: str, columnas: list[Columna], derecha: Derecha | None) -> str:
    if derecha is None:
        raise ValueError("Falta la relación del archivo que se une.")
    tabla, columnas_derecha = derecha
    agregadas = columnas_de_union(p, columnas, columnas_derecha)
    partes = [f"i.{ident(c.nombre)}" for c in columnas]
    partes += [f"d.{ident(c.nombre)} AS {ident(final)}" for c, final in agregadas]
    union = "LEFT JOIN" if p.tipo_union == "izquierda" else "INNER JOIN"
    return (
        f"SELECT {', '.join(partes)} FROM {_origen(origen)} AS i {union} {_origen(tabla)} AS d "
        f"ON i.{ident(p.columna_izquierda)} = d.{ident(p.columna_derecha)}"
    )


# --- API del módulo -------------------------------------------------------------------------


def sql_de(paso: Paso, origen: str, columnas: list[Columna], derecha: Derecha | None = None) -> str:
    """SELECT del paso sobre la relación `origen`, que tiene las `columnas` indicadas.

    `derecha` solo se usa al unir: la tabla `aux_N` con el otro archivo y sus columnas.
    Lanza ParametroInvalido (una frase) si una columna no existe o un valor no sirve.
    """
    if isinstance(paso, PasoFiltrar):
        return _filtrar(paso, origen, columnas)
    if isinstance(paso, PasoCambiarTipo):
        return _cambiar_tipo(paso, origen, columnas)
    if isinstance(paso, PasoLimpiarNulos):
        return _limpiar_nulos(paso, origen, columnas)
    if isinstance(paso, PasoRenombrar):
        return _renombrar(paso, origen, columnas)
    if isinstance(paso, PasoColumnaCalculada):
        return _columna_calculada(paso, origen, columnas)
    if isinstance(paso, PasoAgrupar):
        return _agrupar(paso, origen, columnas)
    if isinstance(paso, PasoSQL):
        # La consulta ya se validó al agregar el paso (`servicios.pasos.crear_sql`).
        return envolver(limpiar(paso.consulta), _origen(origen))
    return _unir(paso, origen, columnas, derecha)


def _valor_texto(valor: object) -> str:
    if isinstance(valor, bool):
        return "verdadero" if valor else "falso"
    if isinstance(valor, str):
        return f"«{mostrar(valor)}»"
    if isinstance(valor, int | float):
        return mostrar_numero(valor)
    return mostrar(valor)


def descripcion(paso: Paso) -> str:
    """Qué hace el paso, en una frase en español."""
    if isinstance(paso, PasoFiltrar):
        resto = "" if paso.operador in ("vacio", "no_vacio") else f" {_valor_texto(paso.valor)}"
        return f"Filtrar: {paso.columna} {_OPERADOR_TEXTO[paso.operador]}{resto}"
    if isinstance(paso, PasoCambiarTipo):
        return f"Cambiar el tipo de {paso.columna} a {paso.nuevo_tipo}"
    if isinstance(paso, PasoLimpiarNulos):
        donde = ", ".join(paso.columnas) if paso.columnas else "todas las columnas"
        if paso.accion == "eliminar_filas":
            return f"Limpiar vacíos: quitar las filas con valores vacíos en {donde}"
        return f"Limpiar vacíos: rellenar {donde} con {_valor_texto(paso.valor)}"
    if isinstance(paso, PasoRenombrar):
        return f"Renombrar la columna {paso.columna} como {paso.nuevo_nombre}"
    if isinstance(paso, PasoColumnaCalculada):
        derecha = (
            paso.derecha_columna
            if paso.derecha_columna is not None
            else mostrar_numero(paso.derecha_numero or 0.0)
        )
        simbolo = _SIMBOLO_TEXTO[paso.operador]
        return f"Columna nueva {paso.nombre} = {paso.izquierda} {simbolo} {derecha}"
    if isinstance(paso, PasoAgrupar):
        calculos = ", ".join(
            _FUNCION_TEXTO[a.funcion] + (f" de {a.columna}" if a.columna else "")
            for a in paso.agregaciones
        )
        if not paso.por:
            return f"Resumir toda la tabla y calcular {calculos}"
        return f"Agrupar por {', '.join(paso.por)} y calcular {calculos}"
    if isinstance(paso, PasoSQL):
        lineas = [linea.strip() for linea in paso.consulta.splitlines() if linea.strip()]
        return f"Consulta SQL: {mostrar(lineas[0]) if lineas else ''}"
    archivo = paso.archivo_id.replace("\\", "/").rsplit("/", 1)[-1]
    modo = "conservando todas las filas" if paso.tipo_union == "izquierda" else "solo coincidencias"
    columnas = f"{paso.columna_izquierda} = {paso.columna_derecha}"
    return f"Unir con {mostrar(archivo)} por {columnas} ({modo})"

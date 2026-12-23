"""Dominio de los pasos (funciones puras): literales seguros, SQL de cada paso y descripciones."""

import math

import pytest

from app.dominio.pasos import columnas_de_union, descripcion, sql_de
from app.dominio.sql import ident, literal
from app.errores import ParametroInvalido
from app.esquemas import (
    AgregacionPaso,
    Columna,
    PasoAgrupar,
    PasoCambiarTipo,
    PasoColumnaCalculada,
    PasoFiltrar,
    PasoLimpiarNulos,
    PasoRenombrar,
    PasoSQL,
    PasoUnir,
)

COLUMNAS = [
    Columna(nombre="id", tipo="entero"),
    Columna(nombre="region", tipo="texto"),
    Columna(nombre="monto", tipo="decimal"),
    Columna(nombre="fecha", tipo="fecha"),
    Columna(nombre="activo", tipo="booleano"),
]

# --- literal --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("valor", "tipo", "esperado"),
    [
        (None, "texto", "NULL"),
        (None, "entero", "NULL"),
        ("hola", "texto", "'hola'"),
        ("it's", "texto", "'it''s'"),
        ("a\\b", "texto", "'a\\b'"),
        ("línea 1\nlínea 2", "texto", "'línea 1\nlínea 2'"),
        ("ñandú 日本 😀", "texto", "'ñandú 日本 😀'"),
        (5, "texto", "'5'"),
        (1.5, "texto", "'1.5'"),
        (7, "entero", "7"),
        (-7, "entero", "-7"),
        (2**63 - 1, "entero", "9223372036854775807"),
        (-(2**63), "entero", "-9223372036854775808"),  # el rango exacto de int64
        (7.0, "entero", "7"),
        ("12", "entero", "12"),
        (" -12 ", "entero", "-12"),
        ("+3", "entero", "3"),
        (2.5, "decimal", "2.5"),
        (3, "decimal", "3.0"),
        ("1e3", "decimal", "1000.0"),
        (".5", "decimal", "0.5"),
        ("-2.50", "decimal", "-2.5"),
        ("2024-02-29", "fecha", "DATE '2024-02-29'"),
        (" 2024-01-05 ", "fecha", "DATE '2024-01-05'"),
        (True, "booleano", "TRUE"),
        (False, "booleano", "FALSE"),
        ("true", "booleano", "TRUE"),
        ("Falso", "booleano", "FALSE"),
    ],
)
def test_literal_acepta_los_valores_validos(valor: object, tipo: str, esperado: str) -> None:
    assert literal(valor, tipo) == esperado  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("valor", "tipo"),
    [
        (True, "texto"),
        (True, "entero"),
        (False, "decimal"),
        (1, "booleano"),
        ("sí", "booleano"),
        (1.5, "entero"),
        ("1.5", "entero"),
        ("12abc", "entero"),
        ("1_000", "entero"),
        ("١٢٣", "entero"),  # dígitos árabes: no son ASCII
        (2**70, "entero"),
        (2**63, "entero"),
        (-(2**63) - 1, "entero"),
        (math.nan, "decimal"),
        (math.inf, "decimal"),
        (-math.inf, "entero"),
        ("nan", "decimal"),
        ("inf", "decimal"),
        ("1_0.5", "decimal"),
        ("abc", "decimal"),
        (10**400, "decimal"),
        ("2024-02-30", "fecha"),
        ("2024-13-01", "fecha"),
        ("20240105", "fecha"),
        ("2024-W01-1", "fecha"),
        ("2024-01-05T10:00", "fecha"),
        ("05/01/2024", "fecha"),
        (20240105, "fecha"),
        ("a\x00b", "texto"),
        ("\ud800", "texto"),
        ("x" * 10_001, "texto"),
    ],
)
def test_literal_rechaza_lo_que_no_sirve_con_una_frase(valor: object, tipo: str) -> None:
    with pytest.raises(ParametroInvalido) as error:
        literal(valor, tipo)  # type: ignore[arg-type]
    assert "\n" not in error.value.detalle and error.value.detalle.endswith(".")


def test_describir_agrupar_sin_columnas() -> None:
    paso = PasoAgrupar(por=[], agregaciones=[AgregacionPaso(funcion="conteo")])
    assert descripcion(paso) == "Resumir toda la tabla y calcular conteo"


def test_el_error_de_literal_nombra_la_columna_y_no_deja_pasar_saltos_de_linea() -> None:
    with pytest.raises(ParametroInvalido, match="columna «monto»"):
        literal("abc", "decimal", "monto")
    with pytest.raises(ParametroInvalido) as error:
        literal("uno\ndos", "entero")
    assert "\n" not in error.value.detalle


@pytest.mark.parametrize(
    "malicioso",
    [
        "'; DROP VIEW datos; --",
        "' OR '1'='1",
        "\\'; DROP TABLE datos; --",
        "x' || (SELECT 1) || '",
        "''''",
        "\\",
        "%_%",
        "a\r\nb",
        "-- comentario",
        "/* c */",
        '"; DROP TABLE datos; --',
    ],
)
def test_un_texto_malicioso_queda_dentro_de_las_comillas(malicioso: str) -> None:
    resultado = literal(malicioso, "texto")
    assert resultado[0] == "'" and resultado[-1] == "'"
    interior = resultado[1:-1]
    # Toda comilla simple del interior va duplicada: no hay forma de cerrar el literal.
    assert interior.replace("''", "").count("'") == 0
    assert interior.replace("''", "'") == malicioso


def test_ident_duplica_las_comillas_dobles() -> None:
    assert ident('a"b') == '"a""b"'
    assert ident("con espacio.y punto") == '"con espacio.y punto"'


# --- sql_de: validaciones --------------------------------------------------------------------


def _sql(paso: object) -> str:
    return sql_de(paso, "datos", COLUMNAS)  # type: ignore[arg-type]


def test_el_origen_solo_puede_ser_una_relacion_conocida() -> None:
    with pytest.raises(ValueError, match="Relación"):
        sql_de(PasoFiltrar(columna="id", operador="vacio"), "datos; DROP TABLE x", COLUMNAS)


@pytest.mark.parametrize(
    ("paso", "fragmento"),
    [
        (PasoFiltrar(columna="no_existe", operador="igual", valor=1), "No existe la columna"),
        (PasoFiltrar(columna="ID", operador="igual", valor=1), "No existe la columna"),
        (PasoFiltrar(columna="id", operador="igual", valor=None), "Falta el valor"),
        (PasoFiltrar(columna="id", operador="mayor", valor="abc"), "no sirve para la columna"),
        (PasoFiltrar(columna="id", operador="contiene", valor=None), "Falta el valor"),
        (PasoFiltrar(columna="id", operador="contiene", valor=True), "no puede ser verdadero"),
        (PasoFiltrar(columna="activo", operador="mayor", valor=True), "solo se puede filtrar"),
        (
            PasoFiltrar(columna="fecha", operador="igual", valor="mañana"),
            "no sirve para la columna",
        ),
        (PasoCambiarTipo(columna="id", nuevo_tipo="entero"), "ya es de tipo"),
        (PasoCambiarTipo(columna="fecha", nuevo_tipo="entero"), "solo se puede convertir a texto"),
        (PasoCambiarTipo(columna="monto", nuevo_tipo="fecha"), "Solo un texto"),
        (PasoLimpiarNulos(columnas=["nada"], accion="eliminar_filas"), "No existe la columna"),
        (PasoLimpiarNulos(columnas=["id"], accion="rellenar", valor=None), "Falta el valor"),
        (
            PasoLimpiarNulos(columnas=["id"], accion="rellenar", valor="x"),
            "no sirve para la columna",
        ),
        (PasoLimpiarNulos(columnas=[], accion="rellenar", valor="x"), "no sirve para la columna"),
        (PasoRenombrar(columna="id", nuevo_nombre="id"), "ya se llama así"),
        (PasoRenombrar(columna="id", nuevo_nombre="REGION"), "Ya existe una columna"),
        (PasoRenombrar(columna="id", nuevo_nombre="   "), "no es válido"),
        (PasoRenombrar(columna="id", nuevo_nombre="a\nb"), "no es válido"),
        (PasoRenombrar(columna="nada", nuevo_nombre="x"), "No existe la columna"),
        (PasoColumnaCalculada(nombre="x", izquierda="id", operador="suma"), "Elija una columna"),
        (
            PasoColumnaCalculada(
                nombre="x", izquierda="id", operador="suma", derecha_columna="id", derecha_numero=1
            ),
            "Elija una columna",
        ),
        (
            PasoColumnaCalculada(nombre="id", izquierda="id", operador="suma", derecha_numero=1),
            "Ya existe una columna",
        ),
        (
            PasoColumnaCalculada(nombre="x", izquierda="region", operador="suma", derecha_numero=1),
            "no es numérica",
        ),
        (
            PasoColumnaCalculada(
                nombre="x", izquierda="id", operador="suma", derecha_columna="region"
            ),
            "no es numérica",
        ),
        (
            PasoColumnaCalculada(nombre="x", izquierda="id", operador="division", derecha_numero=0),
            "dividir por cero",
        ),
        (
            PasoAgrupar(por=["nada"], agregaciones=[AgregacionPaso(funcion="conteo")]),
            "No existe la columna",
        ),
        (
            PasoAgrupar(por=["id", "id"], agregaciones=[AgregacionPaso(funcion="conteo")]),
            "está repetida",
        ),
        (
            PasoAgrupar(por=["id"], agregaciones=[AgregacionPaso(funcion="suma")]),
            "Elija la columna",
        ),
        (
            PasoAgrupar(
                por=["id"], agregaciones=[AgregacionPaso(funcion="suma", columna="region")]
            ),
            "no es numérica",
        ),
        (
            PasoAgrupar(por=["id"], agregaciones=[AgregacionPaso(funcion="promedio", columna="x")]),
            "No existe la columna",
        ),
    ],
)
def test_un_paso_con_datos_invalidos_da_un_error_de_una_frase(paso: object, fragmento: str) -> None:
    with pytest.raises(ParametroInvalido) as error:
        _sql(paso)
    assert fragmento in error.value.detalle
    assert "\n" not in error.value.detalle and error.value.detalle.endswith(".")


def test_filtrar_escapa_los_comodines_de_contiene() -> None:
    sql = _sql(PasoFiltrar(columna="region", operador="contiene", valor="100%_\\x"))
    assert "'%' || '100\\%\\_\\\\x' || '%' ESCAPE '\\'" in sql


def test_un_entero_se_compara_con_un_decimal_como_decimal() -> None:
    assert "> 1.5" in _sql(PasoFiltrar(columna="id", operador="mayor", valor=1.5))
    assert "> 2" in _sql(PasoFiltrar(columna="id", operador="mayor", valor="2"))


def test_renombrar_solo_cambiando_mayusculas_se_permite() -> None:
    assert '"region" AS "Region"' in _sql(PasoRenombrar(columna="region", nuevo_nombre="Region"))


def test_los_nombres_de_las_agregaciones_no_chocan() -> None:
    columnas = [Columna(nombre="conteo", tipo="entero"), Columna(nombre="monto", tipo="decimal")]
    paso = PasoAgrupar(
        por=["conteo"],
        agregaciones=[
            AgregacionPaso(funcion="conteo"),
            AgregacionPaso(funcion="conteo"),
            AgregacionPaso(funcion="suma", columna="monto"),
            AgregacionPaso(funcion="suma", columna="monto"),
            AgregacionPaso(funcion="conteo", columna="monto"),
            AgregacionPaso(funcion="maximo", columna="monto"),
        ],
    )
    sql = sql_de(paso, "datos", columnas)
    for nombre in (
        '"conteo_2"',
        '"conteo_3"',
        '"suma_monto"',
        '"suma_monto_2"',
        '"conteo_monto"',
        '"maximo_monto"',
    ):
        assert f" AS {nombre}" in sql
    assert 'AS "conteo",' not in sql  # el nombre de la columna de grupo no se repite


def test_unir_agrega_sufijo_y_no_repite_la_columna_de_union() -> None:
    derecha = [
        Columna(nombre="id", tipo="entero"),
        Columna(nombre="Region", tipo="texto"),
        Columna(nombre="REGION_2", tipo="texto"),
        Columna(nombre="extra", tipo="decimal"),
    ]
    paso = PasoUnir(archivo_id="0/b.csv", columna_izquierda="id", columna_derecha="id")
    final = [(c.nombre, nombre) for c, nombre in columnas_de_union(paso, COLUMNAS, derecha)]
    # `Region` choca con `region` aunque cambien las mayúsculas; `REGION_2` choca con el sufijo.
    assert final == [("Region", "Region_2"), ("REGION_2", "REGION_2_2"), ("extra", "extra")]


def test_unir_con_distinto_nombre_conserva_la_columna_de_union_del_otro_lado() -> None:
    derecha = [Columna(nombre="clave", tipo="entero"), Columna(nombre="x", tipo="texto")]
    paso = PasoUnir(archivo_id="0/b.csv", columna_izquierda="id", columna_derecha="clave")
    assert [n for _, n in columnas_de_union(paso, COLUMNAS, derecha)] == ["clave", "x"]


@pytest.mark.parametrize(
    ("izquierda", "derecha", "tipo_derecha"),
    [
        ("id", "k", "texto"),
        ("region", "k", "entero"),
        ("fecha", "k", "texto"),
        ("activo", "k", "entero"),
    ],
)
def test_unir_rechaza_tipos_no_comparables(izquierda: str, derecha: str, tipo_derecha: str) -> None:
    paso = PasoUnir(archivo_id="0/b.csv", columna_izquierda=izquierda, columna_derecha=derecha)
    with pytest.raises(ParametroInvalido, match="no son comparables"):
        columnas_de_union(paso, COLUMNAS, [Columna(nombre="k", tipo=tipo_derecha)])  # type: ignore[arg-type]


def test_unir_acepta_entero_con_decimal_y_rechaza_columnas_que_no_existen() -> None:
    paso = PasoUnir(archivo_id="0/b.csv", columna_izquierda="id", columna_derecha="k")
    assert columnas_de_union(paso, COLUMNAS, [Columna(nombre="k", tipo="decimal")])
    with pytest.raises(ParametroInvalido, match="archivo que se une"):
        columnas_de_union(paso, COLUMNAS, [Columna(nombre="otra", tipo="entero")])
    malo = PasoUnir(archivo_id="0/b.csv", columna_izquierda="nada", columna_derecha="k")
    with pytest.raises(ParametroInvalido, match="paso anterior"):
        columnas_de_union(malo, COLUMNAS, [Columna(nombre="k", tipo="entero")])


# --- descripción ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("paso", "texto"),
    [
        (PasoFiltrar(columna="monto", operador="mayor", valor=100), "Filtrar: monto mayor que 100"),
        (
            PasoFiltrar(columna="region", operador="igual", valor="Norte"),
            "Filtrar: region igual a «Norte»",
        ),
        (PasoFiltrar(columna="region", operador="vacio"), "Filtrar: region está vacío"),
        (
            PasoFiltrar(columna="activo", operador="igual", valor=True),
            "Filtrar: activo igual a verdadero",
        ),
        (
            PasoCambiarTipo(columna="fecha", nuevo_tipo="fecha"),
            "Cambiar el tipo de fecha a fecha",
        ),
        (
            PasoLimpiarNulos(columnas=["a", "b"], accion="rellenar", valor=0),
            "Limpiar vacíos: rellenar a, b con 0",
        ),
        (
            PasoLimpiarNulos(accion="eliminar_filas"),
            "Limpiar vacíos: quitar las filas con valores vacíos en todas las columnas",
        ),
        (PasoRenombrar(columna="a", nuevo_nombre="b"), "Renombrar la columna a como b"),
        (
            PasoColumnaCalculada(
                nombre="total", izquierda="a", operador="multiplicacion", derecha_columna="b"
            ),
            "Columna nueva total = a × b",
        ),
        (
            PasoColumnaCalculada(
                nombre="t", izquierda="a", operador="division", derecha_numero=2.5
            ),
            "Columna nueva t = a ÷ 2,5",
        ),
        (
            PasoAgrupar(
                por=["a", "b"],
                agregaciones=[
                    AgregacionPaso(funcion="conteo"),
                    AgregacionPaso(funcion="suma", columna="m"),
                ],
            ),
            "Agrupar por a, b y calcular conteo, suma de m",
        ),
        (
            PasoUnir(archivo_id="0/sub/b.csv", columna_izquierda="x", columna_derecha="y"),
            "Unir con b.csv por x = y (solo coincidencias)",
        ),
    ],
)
def test_descripcion_en_espanol(paso: object, texto: str) -> None:
    assert descripcion(paso) == texto  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("numero", "texto"),
    [
        (2.0, "2"),
        (2, "2"),
        (2.5, "2,5"),
        (2500.0, "2500"),
        (10_000, "10.000"),
        (-12_345.75, "-12.345,75"),
        (0.1, "0,1"),
        (1e20, "1e+20"),
    ],
)
def test_mostrar_numero_escribe_como_la_interfaz(numero: float, texto: str) -> None:
    from app.dominio.sql import mostrar_numero

    assert mostrar_numero(numero) == texto


def test_la_descripcion_no_muestra_punto_cero() -> None:
    from app.esquemas import PasoColumnaCalculada, PasoFiltrar

    calculada = PasoColumnaCalculada(
        nombre="doble", izquierda="monto", operador="multiplicacion", derecha_numero=2.0
    )
    assert descripcion(calculada).endswith("monto × 2")
    filtro = PasoFiltrar(columna="monto", operador="mayor", valor=1500.5)
    assert descripcion(filtro).endswith("1500,5")


def test_sql_de_no_arma_el_sql_de_un_paso_sql() -> None:
    with pytest.raises(ValueError, match="paso SQL"):
        sql_de(PasoSQL(consulta="select 1"), "datos", COLUMNAS)  # type: ignore[arg-type]

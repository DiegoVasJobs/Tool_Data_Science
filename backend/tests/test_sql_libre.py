"""Funciones puras de las consultas SQL (ADR 0007): texto, árbol, lista de funciones y errores.

Los árboles se leen con `json_serialize_sql` de DuckDB, que no ejecuta la consulta.
"""

import json
import time
from typing import Any

import duckdb
import pytest

from app.dominio import sql_libre
from app.dominio.funciones_sql import FUNCIONES, OPERADORES, VENTANA
from app.errores import ParametroInvalido

# Lo que el ADR 0007 deja fuera (muestra explícita).
PROHIBIDAS = """
current_setting getvariable getenv version current_database current_schema current_schemas
current_catalog current_query current_user current_role session_user user in_search_path
txid_current current_connection_id current_query_id current_transaction_id has_table_privilege
has_schema_privilege inet_client_addr inet_server_addr obj_description col_description
shobj_description pg_get_viewdef pg_get_expr pg_sleep pg_conf_load_time pg_postmaster_start_time
map_to_pg_oid format_type format_pg_type get_block_size nextval currval setval setseed
json_serialize_sql json_deserialize_sql json_serialize_plan from_json from_json_strict
json_transform json_transform_strict write_log parse_duckdb_log_message sleep_ms combine finalize
to_aggregate_state create_sort_key cast_to_type replace_type remap_struct make_type error
list_aggregate list_aggr array_aggregate array_aggr aggregate range generate_series repeat
list_resize array_resize bitstring bitstring_agg editdist3 format printf bar factorial to_base
approx_top_k
reservoir_quantile equi_width_bins combine_aggr enum_range query query_table
json_execute_serialized_sql read_csv read_text read_blob glob
""".split()
# No aparecen en `duckdb_functions()`: se escriben con OVER o son sintaxis.
SIN_FICHA = VENTANA | {"unnest"}


def limpiar(consulta: str) -> str:
    """Como lo hace el servicio: los símbolos salen de DuckDB."""
    sql_libre.comprobar_caracteres(consulta)
    simbolos = [(int(p), t == duckdb.token_type.comment) for p, t in duckdb.tokenize(consulta)]
    return sql_libre.limpiar(consulta, simbolos)


def arbol(consulta: str) -> dict[str, Any]:
    with duckdb.connect(":memory:") as con:
        texto = con.execute("SELECT json_serialize_sql(?::VARCHAR)", [consulta]).fetchall()[0][0]
    leido = json.loads(texto)
    assert not leido["error"], leido
    nodo: dict[str, Any] = leido["statements"][0]["node"]
    return nodo


def test_cada_funcion_de_la_lista_existe_en_la_version_instalada() -> None:
    with duckdb.connect(":memory:") as con:
        existentes = {
            str(f[0]).lower()
            for f in con.execute("SELECT function_name FROM duckdb_functions()").fetchall()
        }
    assert sorted((FUNCIONES | OPERADORES) - existentes - SIN_FICHA) == []


def test_ninguna_funcion_prohibida_esta_en_la_lista() -> None:
    assert sorted(set(PROHIBIDAS) & (FUNCIONES | OPERADORES)) == []
    assert all(f == f.lower() for f in FUNCIONES)
    assert not [f for f in FUNCIONES if f.startswith(("__", "pg_get", "duckdb_", "variant_"))]


@pytest.mark.parametrize(
    ("consulta", "esperada"),
    [
        ("select 1", "select 1"),
        ("select 1  \n\t ", "select 1"),
        ("select 1 ;  ", "select 1"),
        ("select 1;;", "select 1"),
        ("select 'a;' -- fin", "select 'a;' -- fin"),
        ("select 1; -- listo", "select 1"),
        ("select 1; /* x */", "select 1"),
        ("select 1; /* x */ ; -- y\n ;", "select 1"),
        ("select * from anterior;\n-- fin", "select * from anterior"),
        ("select 'año; --x' ; -- ñandú", "select 'año; --x'"),
        ("select '; --x'", "select '; --x'"),
        ("select 1 -- a; b", "select 1 -- a; b"),
        ("select 1; select 2; -- z", "select 1; select 2"),
        ("\tselect\r\n1", "\tselect\r\n1"),
    ],
)
def test_limpiar(consulta: str, esperada: str) -> None:
    assert limpiar(consulta) == esperada


@pytest.mark.parametrize(
    "consulta",
    ["   ", ";", "-- nada", "/* nada */", "  -- a\n/* b\n c */ ;", "\n\n", "-- a\n;;\n/* b */;"],
)
def test_limpiar_rechaza_una_consulta_vacia(consulta: str) -> None:
    with pytest.raises(ParametroInvalido) as error:
        limpiar(consulta)
    assert error.value.detalle == sql_libre.MSG_VACIA


@pytest.mark.parametrize(
    "consulta",
    ["-- " + "-" * 200 + "\nselect 1", "/**/" * 2_000 + "select 1", "-- -" * 2_000 + "\nselect 1"],
)
def test_los_separadores_largos_no_congelan_la_validacion(consulta: str) -> None:
    """S-5: una línea de 36 guiones tardaba 4 s y con 60 no terminaba, sin poder cortarla."""
    inicio = time.perf_counter()
    assert limpiar(consulta) == consulta
    assert time.perf_counter() - inicio < 1


@pytest.mark.parametrize(
    ("consulta", "necesarias"),
    [
        ("select ID, count(*) from anterior group by all", {"id"}),
        ("select a.id from anterior a join origen b using (region)", {"id", "region"}),
        ("select 1 from anterior where Región > 1 order by monto", {"región", "monto"}),
        ("with t as (select id from anterior) select x.id from t x", {"id"}),
        ("select sum(id) over (partition by region) from anterior", {"id", "region"}),
        ('select "Mi Col" from anterior', {"mi col"}),
    ],
)
def test_columnas_nombradas(consulta: str, necesarias: set[str]) -> None:
    nombradas = sql_libre.columnas_nombradas(arbol(consulta))
    assert nombradas is not None and necesarias <= nombradas
    assert "otra" not in nombradas


@pytest.mark.parametrize(
    "consulta",
    [
        "select * from anterior",
        "from anterior",
        "select * exclude (id) from anterior",
        "select columns('i.*') from anterior",
        "select a.* from anterior a",
        "select #1 from anterior",
        "select x from anterior t(x)",
        "select t from anterior t",
        "select anterior from anterior",
        "select count(*) from anterior natural join origen",
        "select id from anterior order by all",
        "select id from (pivot anterior on region in ('a') using sum(id))",
        "select id from (select * from anterior)",
        "select value from (unpivot anterior on id, monto)",
    ],
)
def test_columnas_nombradas_ante_la_duda_pide_todas(consulta: str) -> None:
    assert sql_libre.columnas_nombradas(arbol(consulta)) is None


@pytest.mark.parametrize("caracter", ["\x00", "\x01", "\x08", "\x0b", "\x1b", "\x7f", "\ud800"])
def test_limpiar_rechaza_los_caracteres_de_control(caracter: str) -> None:
    with pytest.raises(ParametroInvalido) as error:
        limpiar(f"select '{caracter}'")
    assert error.value.detalle == sql_libre.MSG_CARACTERES


def test_nombres_permitidos_y_envoltura() -> None:
    assert sql_libre.nombres_permitidos(1) == ["anterior", "origen"]
    assert sql_libre.nombres_permitidos(3) == ["anterior", "origen", "paso_1", "paso_2"]
    assert sql_libre.envolver("select 1 -- x", "paso_2") == (
        'WITH anterior AS (SELECT * FROM "paso_2"), origen AS (SELECT * FROM "datos") '
        "SELECT * FROM (\nselect 1 -- x\n)"
    )
    with pytest.raises(ValueError, match="no válida"):
        sql_libre.envolver("select 1", "duckdb_views")


@pytest.mark.parametrize(
    "consulta",
    [
        "with x as (select * from anterior) select * from x",
        "with x as (select 1), y as (select * from x) select * from y",
        "with x as (select 1) select * from (select * from x)",
        "with x as (select 1) select (select count(*) from X)",
        "select * from (with x as (select 1) select * from x)",
        "with recursive r as (select 1 n union all select n + 1 from r where n < 3) "
        "select * from r",
        'select user from "ANTERIOR"',
    ],
)
def test_validar_respeta_el_alcance_de_with(consulta: str) -> None:
    sql_libre.validar(arbol(consulta), ["anterior", "origen"], frozenset({"User"}))


@pytest.mark.parametrize(
    "consulta",
    [
        "select * from x, (with x as (select 1) select * from x)",
        "select * from (with x as (select 1) select * from x), x",
        "with a as (select * from b), b as (select 1) select * from a",
        "with x as (select * from x) select * from x",
        "with recursive r as (select n from r union all select 1) select * from r",
        "select (with x as (select 1) select * from x), (select count(*) from x)",
        "(with x as (select 1) select * from x) union select * from x",
        "with x as (with y as (select 1) select * from y) select * from y",
    ],
)
def test_validar_un_with_no_autoriza_su_nombre_fuera_de_su_alcance(consulta: str) -> None:
    with pytest.raises(ParametroInvalido, match="No existe la tabla"):
        sql_libre.validar(arbol(consulta), ["anterior", "origen"])


@pytest.mark.parametrize(
    ("consulta", "usadas"),
    [
        ("select 1", set()),
        ("select * from Anterior", {"anterior"}),
        ("select * from origen, paso_2 where exists (select 1 from paso_1)",
         {"origen", "paso_1", "paso_2"}),
        ("with x as (select * from paso_1) select * from x", {"paso_1"}),
    ],
)  # fmt: skip
def test_validar_devuelve_las_relaciones_que_se_leen(consulta: str, usadas: set[str]) -> None:
    assert sql_libre.validar(arbol(consulta), sql_libre.nombres_permitidos(3)) == usadas


def test_validar_rechaza_un_nodo_que_no_conoce() -> None:
    for cambio in (
        {"type": "OTRO_NODO"},
        {"from_table": {"type": "COLUMN_DATA"}},
        {"select_list": [{"class": "DEFAULT"}]},
        {"modifiers": [{"type": "OTRO_MODIFICADOR"}]},
        {"oculto": {"type": "SELECT_NODE"}},
    ):
        with pytest.raises(ParametroInvalido):
            sql_libre.validar(arbol("select 1") | cambio, ["anterior"])


def test_misma_consulta_exige_que_el_texto_final_sea_lo_validado() -> None:
    validado = arbol("select 1")
    sql_libre.misma_consulta(validado, arbol("select * from (\nselect 1\n)"))
    for distinta in (
        "select * from (select 2)",
        "select * from (select 1) union select 2",
        "select * from (select 1) where 1 = 0",
        "select * from (select 1) limit 1",
        "select * from (select 1), (select 2)",
        "select 1",
    ):
        with pytest.raises(ParametroInvalido) as error:
            sql_libre.misma_consulta(validado, arbol(distinta))
        assert error.value.detalle == sql_libre.MSG_DISTINTA


def test_los_nombres_del_resultado_no_se_repiten_ni_pasan_del_maximo() -> None:
    largo = "a" * 300
    sql = sql_libre.sql_del_resultado(
        "SELECT 1",
        [("id", "INTEGER"), ("ID", "INTEGER"), ("id_1", "INTEGER"), (largo, "VARCHAR")],
    )
    assert '"id", c1 AS "ID_1", c2 AS "id_1_1", c3 AS "' + "a" * 256 + '" FROM' in sql


@pytest.mark.parametrize(
    ("clase", "mensaje", "consulta", "frase"),
    [
        (
            "ParserException",
            'Parser Error: syntax error at or near "FORM"\n\nLINE 1: x',
            "select * FORM t",
            "Error de sintaxis cerca de «FORM».",
        ),
        (
            "ParserException",
            'Parser Error: syntax error at or near "datos"',
            "select (",
            "Error de sintaxis en la consulta.",
        ),
        (
            "BinderException",
            'Binder Error: Referenced column "nope" not found in FROM!\nCandidate: "secreta"',
            "select nope from anterior",
            "No existe la columna «nope».",
        ),
        (
            "CatalogException",
            "Catalog Error: Table with name aux_1 does not exist!",
            "select 1",
            sql_libre.MSG_GENERAL,
        ),
        (
            "ConversionException",
            "Conversion Error: Could not convert string 'secreto' to INT32",
            "select 1",
            sql_libre.MSG_CONVERSION,
        ),
        ("OutOfRangeException", "Out of Range Error: Overflow", "x", sql_libre.MSG_DESBORDE),
        (
            "ConversionException",
            "Conversion Error: Type INT128 with value 1 can't be cast because the value is out of "
            "range for the destination type INT64",
            "x",
            sql_libre.MSG_NUMERO_GRANDE,
        ),
        ("Otra", "Algo en C:/ruta/interna", "x", sql_libre.MSG_GENERAL),
    ],
)
def test_traducir_error(clase: str, mensaje: str, consulta: str, frase: str) -> None:
    assert sql_libre.traducir_error(clase, mensaje, consulta) == frase

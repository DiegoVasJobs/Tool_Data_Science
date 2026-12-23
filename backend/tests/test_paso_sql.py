"""Paso SQL (ADR 0007): lo que se rechaza, lo que se acepta y cómo queda el viaje.

Todos los datos son ficticios y se crean en `tmp_path`.
"""

import dataclasses
import datetime
import re
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest

from app.config import Config
from app.dominio import sql_libre
from app.errores import ParametroInvalido, SinDataset
from app.esquemas import (
    AgregacionPaso,
    Paso,
    PasoAgrupar,
    PasoFiltrar,
    PasoSQL,
    PasoUnir,
)
from app.motor import aislado, proceso_sql
from app.motor.conexion import normalizar
from app.servicios import pasos as servicio_pasos
from app.servicios.dataset import GestorDataset
from tests.datos import escribir_csv, hacer_config
from tests.test_sql_libre import limpiar

VENTAS: dict[str, list[Any]] = {
    "id": [1, 2, 3, 4, 5, 6],
    "region": ["Norte", "Sur", "Norte", "Este", "Sur", "Norte"],
    "monto": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
    "cantidad": [1, 2, 3, 4, 5, 6],
    "fecha": [f"2026-01-0{d}" for d in (1, 2, 3, 4, 5, 6)],
}
SECRETO = "contenido-ficticio-que-no-se-puede-leer"


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def hacer_gestor(config: Config) -> Iterator[Callable[..., GestorDataset]]:
    creados: list[GestorDataset] = []

    def hacer(**cambios: Any) -> GestorDataset:
        g = GestorDataset(dataclasses.replace(config, **cambios))
        creados.append(g)
        g.abrir(escribir_csv(VENTAS, config.carpetas[0] / "ventas.csv"), None)
        return g

    yield hacer
    for g in creados:
        g.cerrar()


@pytest.fixture
def g(hacer_gestor: Callable[..., GestorDataset]) -> GestorDataset:
    return hacer_gestor()


@pytest.fixture
def procesos(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Los procesos que lanzan las consultas SQL."""
    lanzados: list[Any] = []
    popen = aislado.subprocess.Popen

    def anotar(*args: Any, **kwargs: Any) -> Any:
        proceso = popen(*args, **kwargs)
        lanzados.append(proceso)
        return proceso

    monkeypatch.setattr(aislado.subprocess, "Popen", anotar)
    return lanzados


def relaciones(g: GestorDataset) -> list[str]:
    """Tablas y vistas que existen en la conexión de trabajo."""
    assert g._con is not None
    filas = (
        g._con.cursor()
        .execute(
            "SELECT table_name FROM duckdb_tables() UNION ALL "
            "SELECT view_name FROM duckdb_views() WHERE NOT internal"
        )
        .fetchall()
    )
    return sorted(str(f[0]) for f in filas)


def sql(consulta: str) -> PasoSQL:
    return PasoSQL(consulta=consulta)


def filas(g: GestorDataset, paso: int | None = None) -> list[dict[str, Any]]:
    return g.filas(0, 500, None, "asc", paso).filas


# --- batería de escape -----------------------------------------------------------------------

# Cada una tiene que rechazarse al validar, antes de ejecutar nada. `{ruta}` es un archivo real.
ESCAPES = [
    "select * from read_csv('{ruta}')",
    "select * from read_csv_auto('{ruta}')",
    "select * from read_text('{ruta}')",
    "select * from read_blob('{ruta}')",
    "select * from glob('*')",
    "select * from parquet_schema('{ruta}')",
    "select * from parquet_metadata('{ruta}')",
    "select * from '{ruta}'",
    'select * from "{ruta}"',
    "from '{ruta}'",
    "copy anterior to 'x.csv'",
    "copy (select 1) to 'x.csv'",
    "attach 'x.db'",
    "install httpfs",
    "load httpfs",
    "set threads = 1",
    "reset threads",
    "pragma database_list",
    "pragma version",
    "call pragma_version()",
    "export database 'x'",
    "create table t as select 1",
    "create view v as select 1",
    "drop table datos",
    "insert into datos select * from datos",
    "update datos set id = 0",
    "delete from datos",
    "explain select 1",
    "select 1; select 2",
    "select 1; drop table datos",
    "show tables",
    "describe anterior",
    "summarize anterior",
    "select * from (show tables)",
    "select * from (describe anterior)",
    "select * from (summarize anterior)",
    "select * from duckdb_settings()",
    "select * from duckdb_views()",
    "select * from duckdb_views",
    "select * from duckdb_tables",
    "select * from sqlite_master",
    "select * from pragma_database_list",
    "select * from pg_catalog.pg_tables",
    "select * from pg_tables",
    "select * from information_schema.tables",
    "select * from query('select 1')",
    "select * from query_table('datos')",
    "select * from json_execute_serialized_sql(json_serialize_sql('select 1'))",
    "select current_setting('temp_directory')",
    "select getenv('PATH')",
    "select getvariable('x')",
    "select version()",
    "select current_database()",
    "select current_user",
    "select USER",
    "select session_user",
    "select current_schema",
    "select * from datos",
    'select * from "DATOS"',
    "select * from aux_1",
    "select * from memory.main.datos",
    "select * from main.paso_1",
    "select * from paso_1",
    'select * from "Paso_9"',
    "select * from anterior at (version => 1)",
    "with duckdb_views as (select 1) select * from duckdb_views",
    "with duckdb_views as (select * from duckdb_views) select * from duckdb_views",
    "with sqlite_master as (select 1) select 1",
    "with datos as (select 1) select * from datos",
    "with Anterior as (select 1) select * from anterior",
    "with paso_7 as (select 1) select 1",
    "select * from (with x as (select 1) select * from x), x",
    "select ?",
    "select $1",
    "select $nombre",
    "select 1) union (select 2",
    "select 1) as a, (select 2",
    "select 1 /* ",
    "select 1 /* ) */ ) union select * from datos -- ",
    "select 1 -- )\n union select * from datos",
    "select * from anterior\x00",
    "select list_transform([1], lambda x: current_setting('threads'))",
    "select list_filter([1], lambda x: getenv('PATH') = '')",
    "select count(*) filter (where version() = '') from anterior",
    "select sum(id) over (partition by current_setting('threads')) from anterior",
    "select id from anterior order by getenv('PATH')",
    "select id from anterior limit length(getenv('PATH'))",
    "select id from anterior qualify version() = ''",
    "select region from anterior group by region having getenv('A') = ''",
    "select * from range(length(getenv('PATH')))",
    "select * from generate_series(1, (select count(*) from duckdb_views()))",
    "select (select count(*) from duckdb_settings())",
    "select * from anterior where exists (from duckdb_settings())",
    "values (version())",
    "select * from anterior pivot (max(version()) for region in ('Norte'))",
    "select * from anterior pivot (count(*) for region in (getenv('PATH')))",
    "select * from anterior pivot (count(*) for region in un_enum)",
    "pivot anterior on region using count(*)",
    "select 1::main.tipo",
    "select cast(1 as memory.main.tipo)",
    "select null::integer[1000000]",
    "select null::struct(a integer[100000])",
    "select id::integer[3][3] from anterior",
    "select main.upper(region) from anterior",
    "select region.upper() from anterior",
    "select region collate main.x from anterior",
    "select range(1000000000)",
    "select generate_series(1, 1000000000)",
    "select repeat('a', 1000000000)",
    "select list_resize([1], 1000000000)",
    "select printf('%1000000000d', 1)",
    "select list_aggregate([1], 'bitstring_agg')",
    "select list_aggr(['a'], 'string_agg', ',')",
    "select from_json('[1]', '[\"INTEGER\"]')",
    "select lpad('a', 1000000000, 'b')",
    "select lpad('a', 10001, 'b')",
    "select rpad('a', -1, 'b')",
    "select lpad('a', 5 + 5, 'b')",
    "select lpad(region, id, 'b') from anterior",
    "select lpad('a', (select 1000000000), 'b')",
    "select approx_top_k(id, 999999) from anterior group by region",
    "select 9!",
    "select nextval('s')",
    "select setseed(0.5)",
    "select sleep_ms(100000)",
    "select write_log('x')",
    "select 1 from anterior where 1 in (select 1 from duckdb_logs)",
    "select * from " + "(select * from " * 600 + "anterior" + ")" * 600,
    "select " + "1 + " * 2000 + "1",
    "select 1 " + "union all select 1 " * 300 + "union all select * from datos",
    "select '" + "a" * 9_900 + "', getenv('PATH')",
]


def test_la_bateria_tiene_suficientes_casos() -> None:
    assert len(ESCAPES) >= 60 and all(len(c) <= 10_000 for c in ESCAPES)


@pytest.mark.parametrize("plantilla", ESCAPES, ids=[c[:60] for c in ESCAPES])
def test_escape_rechazado_sin_ejecutar(
    g: GestorDataset,
    config: Config,
    procesos: list[Any],
    plantilla: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exportadas: list[Any] = []
    monkeypatch.setattr(servicio_pasos, "_exportar_entrada", lambda *a: exportadas.append(a))
    secreto = config.carpetas[0] / "secreto.csv"
    secreto.write_text(f"a\n{SECRETO}\n", encoding="utf-8")
    consulta = plantilla.replace("{ruta}", secreto.as_posix())
    assert g._con is not None
    # `_validar_sql` no ejecuta la consulta: que falle aquí prueba que no llega a ejecutarse.
    with pytest.raises(ParametroInvalido):
        limpia = limpiar(consulta)
        try:
            analisis = proceso_sql.analizar(
                g._con.cursor(), limpia, sql_libre.envolver(limpia, "datos")
            )
        except duckdb.Error as fallo:
            raise ParametroInvalido("No se pudo analizar.") from fallo
        servicio_pasos._validar_sql(analisis, limpia, 1, "datos", frozenset({"id"}))
    antes = relaciones(g)
    with pytest.raises(ParametroInvalido) as error:
        g.agregar_paso(sql(consulta))
    detalle = error.value.detalle
    assert not re.search(r"Error:|LINE |Exception|\n|" + SECRETO, detalle), detalle
    # Un nombre interno solo aparece si la persona lo escribió.
    assert "aux_" not in detalle or "aux_" in consulta
    if str(config.carpetas[0].as_posix()) not in consulta:
        assert config.carpetas[0].as_posix() not in detalle
    assert len(detalle) < 250
    assert relaciones(g) == antes == ["datos"]
    assert g.viaje().pasos == []
    # El proceso aparte analizó el texto, no recibió datos y ya terminó.
    assert exportadas == []
    assert all(p.poll() is not None for p in procesos)


@pytest.mark.parametrize(
    ("consulta", "parte"),
    [
        ("select * form anterior", "Error de sintaxis cerca de «anterior»."),
        ("select nope from anterior", "No existe la columna «nope»."),
        ("select * from nada", "Puede leer: anterior, origen."),
        ("select nope(1)", "La función «nope» no existe o no está permitida."),
        ("select sum(region) from anterior", "«sum» no admite esos tipos"),
        ("select region, sum(monto) from anterior", "La columna «region» tiene que estar en GROUP"),
        ("select id from anterior a, anterior b", "La columna «id» está en más de una tabla"),
        ("select cast(region as integer) from anterior", "TRY_CAST"),
        ("select 9223372036854775807 * id from anterior", "fuera de rango"),
        ("select 1 union select 1, 2", "misma cantidad de columnas"),
        ("select 'abc", "Falta cerrar una comilla."),
        ("select 1; select 2", "Escriba una sola consulta"),
        ("delete from datos", "Solo se permiten consultas que leen datos"),
        ("pivot anterior on region using sum(monto)", "PIVOT … ON columna IN"),
        ("show tables", "SHOW, DESCRIBE y SUMMARIZE"),
        ("select ?", "no admite parámetros"),
        ("select region.upper() from anterior", "funcion(columna)"),
    ],
)
def test_los_errores_son_frases_claras(g: GestorDataset, consulta: str, parte: str) -> None:
    with pytest.raises(ParametroInvalido) as error:
        g.agregar_paso(sql(consulta))
    assert parte in error.value.detalle
    assert "Cambie" not in error.value.detalle and "Error:" not in error.value.detalle
    assert relaciones(g) == ["datos"]


# --- consultas válidas -----------------------------------------------------------------------

VALIDAS = [
    "select * from anterior",
    "SELECT * FROM Anterior;",
    "from anterior",
    "from origen select id, region",
    "select region, sum(monto) as total from anterior group by all order by all",
    "select region, count(*), avg(monto) from anterior group by rollup (region) order by all",
    "select region, id, sum(monto) from anterior group by grouping sets ((region), (id), ()) "
    "order by all",
    "select *, sum(monto) over (partition by region order by id) as acumulado from anterior",
    "select id, row_number() over w, lag(monto, 1) over w, ntile(2) over w from anterior "
    "window w as (partition by region order by id) order by id",
    "select * from anterior qualify rank() over (partition by region order by monto desc) = 1 "
    "order by id",
    "select id, first_value(monto) over (order by id rows between 1 preceding and current row) "
    "from anterior",
    "pivot anterior on region in ('Norte', 'Sur') using sum(monto) group by cantidad "
    "order by cantidad",
    "select * from anterior pivot (count(*) for region in ('Norte', 'Sur'))",
    "unpivot anterior on monto, cantidad into name nombre value valor order by all",
    "with recursive n(i) as (select 1 union all select i + 1 from n where i < 20) "
    "select sum(i) from n",
    "with a as (select * from anterior), b as (select * from a where id > 2) select * from b",
    "select * exclude (fecha) replace (monto * 2 as monto) from anterior",
    "select columns('mon.*') from anterior",
    "select columns(lambda c: c like '%o%') from anterior",
    "select * rename (monto as importe) from anterior",
    "select list_transform([1, 2, 3], lambda x: x * 2) as dobles, [y for y in [1, 2] if y > 1]",
    "select list_reduce([1, 2, 3], lambda a, b: a + b), list_filter([1, 2], lambda x: x > 1)",
    "select a.id, b.id as otro from anterior a asof left join anterior b "
    "on a.id > b.id order by a.id",
    "select * from anterior a left join anterior b using (id) order by id",
    "select * from anterior a anti join (select 1 as id) b using (id) order by id",
    "select * from anterior a semi join (select 1 as id) b using (id)",
    "select id, (select count(*) from anterior b where b.region = a.region) from anterior a "
    "order by id",
    "select * from anterior a where exists (select 1 from origen o where o.id = a.id + 1)",
    "select id from anterior union select cantidad + 10 from origen order by 1",
    "select id from anterior except select 1 intersect select 2",
    "select * from anterior using sample 6",
    "select fecha::date + interval 3 day, fecha::date + interval '1' month from anterior",
    "select case when monto > 30 then 'alto' else 'bajo' end, coalesce(null, region), "
    "nullif(id, 1), if(id > 2, 1, 0) from anterior",
    "select [1, 2][1], {'a': 1}.a, struct_pack(b := region), map {'k': id} from anterior",
    "select current_date, today() = current_date, typeof(now()), year(current_timestamp)",
    "select extract(year from fecha::date), date_trunc('month', fecha::date), "
    "date_diff('day', fecha::date, date '2026-02-01'), strftime(fecha::date, '%d/%m'), "
    "try_strptime(fecha::varchar, '%Y-%m-%d') from anterior",
    "select upper(region), substring(region from 1 for 2), position('o' in region), "
    "trim(both 'N' from region), region like 'N%', region similar to 'S.*', "
    "region ilike 'n!%' escape '!', region !~~ 'x', region || '!' from anterior",
    "select regexp_extract(region, '(.)', 1), regexp_replace(region, 'o', '0', 'g'), "
    "lpad(region, 8, '*'), rpad(region, 2, '-'), split_part(region, 'r', 1) from anterior",
    "select median(monto), mode(region), quantile_cont(monto, 0.5), "
    "percentile_cont(0.9) within group (order by monto), string_agg(region, ',' order by id), "
    "arg_max(region, monto), count(distinct region), stddev(monto) filter (where id > 1) "
    "from anterior",
    "select hash(id), md5(region), round(random() * 0, 2), abs(-id), id % 2, id // 2, id ** 2, "
    "-id, id << 1, sqrt(id) from anterior",
    "select json_extract_string('{\"a\": \"x\"}', '$.a'), '{\"a\": 1}' ->> 'a', "
    "json_extract('[1]', 0)",
    "select * from range(5) t(i), generate_series(1, 2) u(j) order by all",
    "select unnest([3, 1, 2]) as x",
    "select * from unnest([1, 2]) t(x)",
    "values (1, 'a'), (2, 'b')",
    "select distinct on (region) region, id from anterior order by region, id",
    "select region collate nocase from anterior order by 1 limit 2 offset 1",
    "select #1, try_cast(region as integer) as x, id::decimal(10, 2) from anterior",
    "select * from anterior -- comentario final sin salto: )",
    "select 'año ñandú «comillas» \\ barra' as texto, 'it''s' as \"col \"\"rara\"\"\"",
    "select * from anterior; -- listo",
    "select 1 as uno; /* x */ ;;",
    "select levenshtein(region, 'Sur'), jaro_winkler_similarity(region, 'Sur'), "
    "damerau_levenshtein(region, 'Sru'), hamming(region, region), jaccard(region, 'Sur'), "
    "jaro_similarity(region, 'Sur') from anterior",
    "select '" + "a" * 9_950 + "' as largo",
]


def _referencia(consulta: str) -> list[tuple[Any, ...]]:
    """El resultado en DuckDB directo, sobre las mismas filas."""
    con = duckdb.connect(":memory:")
    try:
        con.execute(
            "CREATE TABLE anterior (id BIGINT, region VARCHAR, monto DOUBLE, cantidad BIGINT, "
            "fecha DATE)"
        )
        con.executemany(
            "INSERT INTO anterior VALUES (?, ?, ?, ?, ?)",
            list(zip(*VENTAS.values(), strict=True)),
        )
        con.execute("CREATE TABLE origen AS SELECT * FROM anterior")
        cuerpo = limpiar(consulta)
        resultado = con.execute(
            f"SELECT to_json(t)::VARCHAR FROM (\n{cuerpo}\n) AS t"  # noqa: S608
        ).fetchall()
        return sorted(resultado)
    finally:
        con.close()


def _como_json(g: GestorDataset) -> list[tuple[Any, ...]]:
    assert g._con is not None
    return sorted(g._con.cursor().execute("SELECT to_json(t)::VARCHAR FROM paso_1 AS t").fetchall())


def test_hay_suficientes_consultas_validas() -> None:
    assert len(VALIDAS) >= 30


@pytest.mark.parametrize("consulta", VALIDAS, ids=[c[:60] for c in VALIDAS])
def test_una_consulta_valida_da_lo_mismo_que_duckdb(g: GestorDataset, consulta: str) -> None:
    viaje = g.agregar_paso(sql(consulta))
    paso = viaje.pasos[0]
    assert relaciones(g) == ["aux_1", "datos", "paso_1"]
    assert len(filas(g)) == paso.filas_despues
    if re.search(r"current_date|sample|::date \+|select current|timestamp", consulta):
        return  # el resultado depende del momento o del tipo de fecha deducido del archivo
    # La herramienta guarda listas y estructuras como texto JSON y la suma de enteros como
    # entero de 64 bits: se comparan los valores, no el texto.
    assert [_plano(f) for f in _como_json(g)] == [_plano(f) for f in _referencia(consulta)]


def _plano(fila: tuple[Any, ...]) -> str:
    return re.sub(r'[\\ "\']|\.0\b', "", str(fila[0]))


# --- el paso dentro del viaje ----------------------------------------------------------------


def test_describe_el_paso_y_cuenta_filas_y_columnas(g: GestorDataset) -> None:
    viaje = g.agregar_paso(sql("\n  select id, region as zona\n from anterior where id > 4"))
    paso = viaje.pasos[0]
    assert paso.descripcion == "Consulta SQL: select id, region as zona"
    assert (paso.filas_antes, paso.filas_despues, paso.nota) == (6, 2, None)
    assert paso.columnas_agregadas == ["zona"]
    assert paso.columnas_quitadas == ["region", "monto", "cantidad", "fecha"]
    vacio = g.agregar_paso(sql("select * from anterior where false")).pasos[1]
    assert vacio.nota == "Este paso no deja ninguna fila."


def test_lee_el_origen_y_los_pasos_anteriores(g: GestorDataset) -> None:
    g.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=3))
    g.agregar_paso(sql("select id from anterior where id > 4"))
    g.agregar_paso(
        sql(
            "select (select count(*) from anterior) a, (select count(*) from paso_1) b, "
            "(select count(*) from paso_2) c, (select count(*) from origen) d"
        )
    )
    assert filas(g) == [{"a": 2, "b": 3, "c": 2, "d": 6}]
    with pytest.raises(ParametroInvalido, match="Puede leer: anterior, origen, paso_1"):
        g.agregar_paso(sql("select * from paso_4"))


def test_una_columna_llamada_user_se_puede_leer(g: GestorDataset) -> None:
    g.agregar_paso(sql("select region as user from anterior"))
    g.agregar_paso(sql("select user from anterior limit 1"))
    assert filas(g) == [{"user": "Norte"}]


def test_los_tipos_que_la_herramienta_no_maneja_quedan_como_texto(g: GestorDataset) -> None:
    viaje = g.agregar_paso(
        sql(
            "select [1, 2] lista, {'a': 1} estructura, map {1: 2} mapa, interval 1 day intervalo, "
            "'x'::blob binario, sum(cantidad) suma, now() ahora, null nada, 1.5::decimal(4, 1) d, "
            "true b, date '2026-01-02' f, 1 id, 2 id, 3 \"ID\", count(*) from anterior"
        )
    )
    tipos = {c.nombre: c.tipo for c in viaje.pasos[0].columnas}
    assert tipos["suma"] == tipos["id"] == "entero"
    assert tipos["ahora"] == tipos["f"] == "fecha"
    assert tipos["d"] == "decimal" and tipos["b"] == "booleano"
    for nombre in ("lista", "estructura", "mapa", "intervalo", "binario"):
        assert tipos[nombre] == "texto"
    assert ["id", "id_1", "ID_2", "count_star()"] == list(tipos)[-4:]
    fila = filas(g)[0]
    assert fila["lista"] == "[1,2]" and fila["estructura"] == '{"a":1}'
    assert fila["suma"] == 21 and fila["intervalo"] == "1 day"
    assert g.perfil().columnas and g.filas(0, 10, "lista", "asc").total == 1


def test_el_orden_se_conserva_con_mas_de_un_millon_de_filas(g: GestorDataset) -> None:
    g.agregar_paso(
        sql("select i, hash(i) % 1000003 as h, [i] as lista from range(1500000) t(i) order by h, i")
    )
    assert g._con is not None
    desordenadas = (
        g._con.cursor()
        .execute(
            "SELECT count(*) FROM (SELECT h, i, lag(h) OVER (ORDER BY rowid) AS ha, "
            "lag(i) OVER (ORDER BY rowid) AS ia FROM aux_1) WHERE h < ha OR (h = ha AND i < ia)"
        )
        .fetchall()
    )
    assert desordenadas == [(0,)]
    primeras = g.filas(0, 3, None, "asc").filas
    assert [f["h"] for f in primeras] == sorted(f["h"] for f in primeras)  # type: ignore[type-var]
    assert g.filas(1_000_000, 50, None, "asc").filas == g.filas(1_000_000, 50, None, "asc").filas


def test_el_orden_se_conserva_con_muchos_hilos() -> None:
    envuelta = "SELECT i, [i] AS l FROM range(2000000) t(i) ORDER BY hash(i)"
    resultado = sql_libre.sql_del_resultado(envuelta, [("i", "BIGINT"), ("l", "BIGINT[]")])
    with duckdb.connect(":memory:", config={"threads": 32}) as con:
        con.execute(f"CREATE TABLE r AS {resultado} LIMIT 5000000")
        mal = con.execute(
            "SELECT count(*) FROM (SELECT hash(i) h, lag(hash(i)) OVER (ORDER BY rowid) a FROM r) "
            "WHERE h < a"
        ).fetchall()
    assert mal == [(0,)]


def test_random_no_cambia_al_pedir_otra_vez(g: GestorDataset) -> None:
    g.agregar_paso(sql("select id, random() as azar from anterior order by azar"))
    una = [g.filas(d, 2, None, "asc").filas for d in (0, 2, 4)]
    otra = [g.filas(d, 2, None, "asc").filas for d in (0, 2, 4)]
    assert una == otra
    azares = [f["azar"] for pagina in una for f in pagina]
    assert azares == sorted(azares)  # type: ignore[type-var]


def test_despues_de_una_union_el_paso_sql_fija_el_orden(g: GestorDataset, config: Config) -> None:
    escribir_csv({"r": ["Norte", "Sur"], "zona": ["A", "B"]}, config.carpetas[0] / "z.csv")
    g.agregar_paso(PasoUnir(archivo_id="0/z.csv", columna_izquierda="region", columna_derecha="r"))
    assert g._union_sin_orden("paso_1")
    g.agregar_paso(sql("select id from anterior order by id desc"))
    g.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=1))
    assert not g._union_sin_orden("paso_2") and not g._union_sin_orden("paso_3")
    assert [f["id"] for f in filas(g, 2)] == sorted((f["id"] for f in filas(g, 2)), reverse=True)
    assert [f["id"] for f in filas(g, 3)] == [f["id"] for f in filas(g, 2) if f["id"] > 1]


def test_tabla_perfil_grafico_exportar_deshacer_y_volver_a_agregar(g: GestorDataset) -> None:
    paso: Paso = sql("select region, monto from anterior where id > 1 order by monto desc")
    g.agregar_paso(paso)
    g.agregar_paso(PasoAgrupar(por=["region"], agregaciones=[AgregacionPaso(funcion="conteo")]))
    assert [f["monto"] for f in filas(g, 1)] == [60.0, 50.0, 40.0, 30.0, 20.0]
    for numero in (1, 2):
        assert g.perfil(numero).columnas
        assert g.grafico("barras", "region", None, "conteo", numero) is not None
        archivo = g.exportar("csv", numero)
        try:
            texto = archivo.ruta.read_text(encoding="utf-8-sig")
        finally:
            archivo.terminar()
        assert len(texto.splitlines()) == g.filas(0, 500, None, "asc", numero).total + 1
    g.deshacer_paso()
    g.deshacer_paso()
    assert relaciones(g) == ["datos"]
    assert g.agregar_paso(paso).pasos[0].filas_despues == 5
    g.quitar_pasos()
    assert relaciones(g) == ["datos"]


def test_la_conexion_sigue_bloqueada_despues_de_un_paso_sql(g: GestorDataset) -> None:
    g.agregar_paso(sql("select * from anterior"))
    assert g._con is not None
    cursor = g._con.cursor()
    for prohibido in ("SET enable_external_access = true", "SET threads = 1", "ATTACH 'x.db'"):
        with pytest.raises(duckdb.Error):
            cursor.execute(prohibido)


def test_un_paso_que_falla_despues_de_crear_la_tabla_no_deja_restos(
    g: GestorDataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    def falla(*_: object) -> int:
        raise RuntimeError("fallo ficticio")

    monkeypatch.setattr(servicio_pasos, "contar", falla)
    with pytest.raises(RuntimeError):
        g.agregar_paso(sql("select * from anterior"))
    assert relaciones(g) == ["datos"]


def test_tope_de_filas_y_de_columnas(hacer_gestor: Callable[..., GestorDataset]) -> None:
    g = hacer_gestor(max_filas_union=10)
    assert g.agregar_paso(sql("select * from range(10)")).pasos[0].filas_despues == 10
    with pytest.raises(ParametroInvalido, match="más de 10 filas"):
        g.agregar_paso(sql("select * from range(1000000000000)"))
    columnas = ", ".join(["1"] * 1001)
    with pytest.raises(ParametroInvalido, match="1001 columnas"):
        g.agregar_paso(sql(f"select {columnas}"))
    assert relaciones(g) == ["aux_1", "datos", "paso_1"]


# Tarda horas y casi no usa memoria: solo la corta el tiempo o quien abre otro archivo.
LENTA = "select count(*) from range(1000000000000) t(i) where hash(i) = 1"


def test_una_consulta_lenta_se_corta_y_no_deja_nada(
    hacer_gestor: Callable[..., GestorDataset],
) -> None:
    g = hacer_gestor(segundos_paso=1)
    with pytest.raises(ParametroInvalido, match="tardó más de 1 segundo"):
        g.agregar_paso(sql(LENTA))
    assert relaciones(g) == ["datos"] and g.viaje().pasos == []


def test_abrir_otro_archivo_corta_la_consulta(g: GestorDataset, config: Config) -> None:
    errores: list[BaseException] = []

    def agregar() -> None:
        try:
            g.agregar_paso(sql(LENTA))
        except BaseException as error:  # se comprueba abajo
            errores.append(error)

    hilo = threading.Thread(target=agregar)
    hilo.start()
    empezo = threading.Event()
    while g._corte_del_paso is None and hilo.is_alive():
        empezo.wait(0.01)
    g.abrir(escribir_csv(VENTAS, config.carpetas[0] / "otro.csv"), None)
    hilo.join(30)
    assert not hilo.is_alive()
    assert [type(e) for e in errores] == [SinDataset]
    assert relaciones(g) == ["datos"] and g.viaje().pasos == []


def test_normaliza_las_fechas_del_resultado(g: GestorDataset) -> None:
    g.agregar_paso(sql("select timestamp '2026-01-02 03:04:05' t"))
    assert filas(g) == [{"t": normalizar(datetime.datetime(2026, 1, 2, 3, 4, 5))}]

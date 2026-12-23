"""Las consultas SQL corren en un proceso aparte que se puede matar (ADR 0007).

Sirve en Windows y en Linux. Las consultas de ataque son cortas y pasan la validación: se comprueba
que respondan con una frase a tiempo, que la memoria del proceso principal no crezca y que no
queden procesos, carpetas ni tablas. Todos los datos son ficticios y se crean en `tmp_path`.
"""

import ctypes
import dataclasses
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest

from app.config import Config
from app.errores import ErrorUsuario, ParametroInvalido, SinDataset
from app.esquemas import AgregacionPaso, PasoAgrupar, PasoSQL, PasoUnir
from app.motor import aislado
from app.motor.corte import Corte, CorteSolicitado
from app.servicios import pasos as servicio_pasos
from app.servicios.dataset import GestorDataset
from tests.datos import escribir_csv, hacer_config

VENTAS: dict[str, list[Any]] = {
    "id": [1, 2, 3, 4, 5, 6],
    "region": ["Norte", "Sur", "Norte", "Este", "Sur", "Norte"],
}
SEGUNDOS = 3
MAX_CRECIMIENTO = 200 * 1024**2
RELLENO = "lpad('', 10000, 'a')"
ATAQUES = {
    "reduce que duplica": "select length(list_reduce(string_split(lpad('', 31, 'a'), ''), "
    "lambda a, b: a || a)) n",
    "flatten": f"select len(flatten(list_transform(string_split({RELLENO}, ''), "
    f"lambda x: string_split({RELLENO}, '')))) n",
    "replace anidados": f"select length(replace(replace(replace({RELLENO}, 'a', {RELLENO}), "
    "'a', 'aaaaaaaaaa'), 'a', 'aaaa')) n",
    "replace de ocho niveles": "select length("
    + "replace(" * 8
    + "'aaaaaaaaaaaaaaaaaaaa'"
    + ", 'a', 'aaaaaaaaaaaaaaaaaaaa')" * 8
    + ") n",
    "alias repetidos": "select 1 as a0, "
    + ", ".join(f"a{i} + a{i} as a{i + 1}" for i in range(28)),
    "with no materializados": "with c0 as not materialized (select 1 as x), "
    + ", ".join(
        f"c{i} as not materialized (select a.x from c{i - 1} a, c{i - 1} b)" for i in range(1, 30)
    )
    + " select count(*) from c29",
}


# Textos que congelaban el servidor porque los analizaba él (S-6): lo que tarda o reserva memoria es
# el analizador de DuckDB, antes de planificar nada.
TEXTOS = {
    "paréntesis abiertos": "select " + "(" * 9_000,
    "paréntesis con error adentro": "(" * 4_000 + "1 1" + ")" * 4_000,
    "paréntesis mal cerrados": "(" * 4_000 + "]" * 4_000,
    "signos menos": "select " + "- " * 4_990,
}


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
    lanzados: list[Any] = []
    popen = aislado.subprocess.Popen

    def anotar(*args: Any, **kwargs: Any) -> Any:
        proceso = popen(*args, **kwargs)
        lanzados.append(proceso)
        return proceso

    monkeypatch.setattr(aislado.subprocess, "Popen", anotar)
    return lanzados


def sql(consulta: str) -> PasoSQL:
    return PasoSQL(consulta=consulta)


def relaciones(g: GestorDataset) -> list[str]:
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


def sin_restos(g: GestorDataset, procesos: list[Any]) -> None:
    assert all(p.poll() is not None for p in procesos)
    assert not servicio_pasos._carpeta_sql(g.config).exists()
    assert relaciones(g) == ["datos"] and g.viaje().pasos == []


def memoria_propia() -> int:
    """Memoria privada de este proceso, en bytes."""
    if sys.platform != "win32":
        for linea in Path("/proc/self/status").read_text(encoding="ascii").splitlines():
            if linea.startswith("VmRSS:"):
                return int(linea.split()[1]) * 1024
        raise RuntimeError("Sin VmRSS")
    from ctypes import wintypes

    class Contadores(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("fallos", wintypes.DWORD)] + [
            (f"c{i}", ctypes.c_size_t) for i in range(9)
        ]

    psapi = ctypes.WinDLL("psapi")
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
    actual = ctypes.WinDLL("kernel32").GetCurrentProcess
    actual.restype = wintypes.HANDLE
    contadores = Contadores()
    assert psapi.GetProcessMemoryInfo(actual(), ctypes.byref(contadores), ctypes.sizeof(contadores))
    return int(contadores.c8)  # PrivateUsage


class Vigia:
    """El pico de memoria de este proceso mientras dura el bloque."""

    def __enter__(self) -> "Vigia":
        self.base = self.pico = memoria_propia()
        self._fin = threading.Event()

        def mirar() -> None:
            while not self._fin.wait(0.05):
                self.pico = max(self.pico, memoria_propia())

        self._hilo = threading.Thread(target=mirar, daemon=True)
        self._hilo.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._fin.set()
        self._hilo.join()


@pytest.mark.parametrize("consulta", list(ATAQUES.values()), ids=list(ATAQUES))
def test_un_ataque_queda_contenido_en_el_proceso_aparte(
    hacer_gestor: Callable[..., GestorDataset], procesos: list[Any], consulta: str
) -> None:
    g = hacer_gestor(segundos_paso=SEGUNDOS)
    inicio = time.monotonic()
    with Vigia() as vigia, pytest.raises(ErrorUsuario) as error:
        g.agregar_paso(sql(consulta))
    assert time.monotonic() - inicio < SEGUNDOS + 3
    assert any(
        parte in error.value.detalle
        for parte in ("tardó más de", "No alcanzó la memoria", "demasiada memoria")
    ), error.value.detalle
    assert vigia.pico - vigia.base < MAX_CRECIMIENTO
    sin_restos(g, procesos)
    assert g.agregar_paso(sql("select count(*) as n from anterior")).pasos[0].filas_despues == 1
    assert g.filas(0, 5, None, "asc").filas == [{"n": 6}]


@pytest.mark.parametrize("consulta", list(TEXTOS.values()), ids=list(TEXTOS))
def test_analizar_un_texto_hostil_no_congela_el_servidor(
    hacer_gestor: Callable[..., GestorDataset], procesos: list[Any], consulta: str
) -> None:
    g = hacer_gestor(segundos_paso=SEGUNDOS)
    fin = threading.Event()
    pausas = [0.0]

    def latir() -> None:
        """La pausa más larga de otro hilo: si algo retiene el GIL, crece."""
        antes = time.monotonic()
        while not fin.wait(0.01):
            ahora = time.monotonic()
            pausas[0] = max(pausas[0], ahora - antes)
            antes = ahora

    hilo = threading.Thread(target=latir)
    hilo.start()
    inicio = time.monotonic()
    try:
        with Vigia() as vigia, pytest.raises(ErrorUsuario):
            g.agregar_paso(sql(consulta))
    finally:
        fin.set()
        hilo.join()
    assert time.monotonic() - inicio < SEGUNDOS + 3
    assert pausas[0] < 1.5
    assert vigia.pico - vigia.base < MAX_CRECIMIENTO
    sin_restos(g, procesos)


def test_abrir_otro_archivo_mata_el_proceso_enseguida(
    g: GestorDataset, config: Config, procesos: list[Any]
) -> None:
    errores: list[BaseException] = []

    def agregar() -> None:
        try:
            g.agregar_paso(sql(ATAQUES["alias repetidos"]))
        except BaseException as error:  # se comprueba abajo
            errores.append(error)

    hilo = threading.Thread(target=agregar)
    hilo.start()
    espera = threading.Event()
    while not procesos and hilo.is_alive():
        espera.wait(0.01)
    otro = escribir_csv(VENTAS, config.carpetas[0] / "otro.csv")
    inicio = time.monotonic()
    g.abrir(otro, None)
    assert time.monotonic() - inicio < 2
    hilo.join(30)
    assert [type(e) for e in errores] == [SinDataset]
    sin_restos(g, procesos)


@pytest.mark.parametrize(
    "guion",
    [
        "raise SystemExit(3)",
        "import sys\nsys.stdin.readline()\nraise SystemExit(3)",
        "import sys\nsys.stdin.readline()\nprint('{\"cortado', end='')",
    ],
)
def test_un_hijo_que_muere_sin_responder_da_una_frase(
    g: GestorDataset,
    procesos: list[Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    guion: str,
) -> None:
    falso = tmp_path / "hijo_falso.py"
    falso.write_text(guion, encoding="utf-8")
    monkeypatch.setattr(aislado, "GUION", falso)
    with pytest.raises(ParametroInvalido) as error:
        g.agregar_paso(sql("select * from anterior"))
    assert error.value.detalle == servicio_pasos.MSG_PROCESO
    sin_restos(g, procesos)


def test_si_no_se_puede_lanzar_el_proceso_no_se_ejecuta(
    g: GestorDataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    def falla(*_: object, **__: object) -> None:
        raise OSError("fallo ficticio")

    monkeypatch.setattr(aislado.subprocess, "Popen", falla)
    with pytest.raises(ParametroInvalido) as error:
        g.agregar_paso(sql("select * from anterior"))
    assert error.value.detalle == servicio_pasos.MSG_SIN_AISLAMIENTO
    sin_restos(g, [])


@pytest.mark.skipif(sys.platform != "win32", reason="El Job Object es de Windows")
def test_sin_job_no_se_manda_la_consulta(
    g: GestorDataset, procesos: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def falla(*_: object) -> int:
        raise aislado.SinAislamiento

    def mandar(*_: object) -> None:
        raise AssertionError("se mandó la consulta a un proceso sin tope")

    monkeypatch.setattr(aislado, "_job_de_windows", falla)
    monkeypatch.setattr(aislado.ProcesoSql, "pedir", mandar)
    with pytest.raises(ParametroInvalido) as error:
        g.agregar_paso(sql("select * from anterior"))
    assert error.value.detalle == servicio_pasos.MSG_SIN_AISLAMIENTO
    assert len(procesos) == 1
    sin_restos(g, procesos)


def test_un_corte_pedido_antes_de_responder_mata_al_hijo(tmp_path: Path) -> None:
    corte = Corte()
    corte.cancelar()
    with aislado.ProcesoSql(tmp_path, 2 * 1024**3) as proceso, pytest.raises(CorteSolicitado):
        proceso.pedir({}, corte)
    assert proceso.proceso.poll() is not None


@pytest.mark.parametrize(
    ("texto", "bytes_"),
    [("2GB", 2 * 10**9), ("512 MiB", 512 * 2**20), ("1.5gib", 3 * 2**29), ("20gb", 2 * 10**10)],
)
def test_bytes_de_un_tamano(texto: str, bytes_: int) -> None:
    assert aislado.bytes_de(texto) == bytes_


def test_el_entorno_del_hijo_no_lleva_las_variables_del_servidor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TDS_VARIABLE_FICTICIA", "x")
    _, entorno = aislado._ejecutable_y_entorno(tmp_path)
    assert "TDS_VARIABLE_FICTICIA" not in entorno and "PATH" not in entorno


# --- lo que viaja entre los dos procesos ------------------------------------------------------

TIPOS = {
    "booleano": "true",
    "pequeno": "7::tinyint",
    "enorme": "170141183460469231731687303715884105727::hugeint",
    "enorme_sin_signo": "340282366920938463463374607431768211455::uhugeint",
    "sin_signo": "18446744073709551615::ubigint",
    "real": "1.5::float",
    "exacto": "12345678901234567890.1234567890::decimal(38, 10)",
    "dia": "date '2026-01-02'",
    "momento": "timestamp '2026-01-02 03:04:05.123456'",
    "momento_s": "timestamp_s '2026-01-02 03:04:05'",
    "momento_ns": "timestamp_ns '2026-01-02 03:04:05.123456789'",
    "con_zona": "timestamptz '2026-01-02 03:04:05+00'",
    "hora": "time '03:04:05.5'",
    "hora_con_zona": "'03:04:05+05'::timetz",
    "lapso": "interval '1 month 2 days 3 seconds'",
    "identificador": "'550e8400-e29b-41d4-a716-446655440000'::uuid",
    "binario": "'\\x00a'::blob",
    "bits": "'0101'::bit",
    "opcion": "'b'::enum('a', 'b')",
    "lista": "[1, 2]",
    "fija": "[1, 2]::integer[2]",
    "estructura": "{'a': 1, 'b c': 'x'}",
    "mapa": "map {'k': 1}",
    "documento": "'{\"a\": 1}'::json",
    "gigante": "123456789012345678901234567890123456789012::bignum",
    "nada": "null",
    'con "comillas" y ñ': "'texto'",
}


@pytest.mark.parametrize("nombre", list(TIPOS))
def test_cada_tipo_llega_igual_al_proceso_aparte(config: Config, nombre: str) -> None:
    columna = '"' + nombre.replace('"', '""') + '"'
    consulta = f"select typeof({columna}) as t, {columna}::varchar as v from anterior"
    with duckdb.connect(":memory:") as con:
        con.execute("SET GLOBAL TimeZone = 'America/Lima'")
        con.execute(f"CREATE TABLE datos AS SELECT {TIPOS[nombre]} AS {columna}")
        con.execute("INSERT INTO datos SELECT NULL")
        esperado = con.execute(consulta.replace("anterior", "datos")).fetchall()
        servicio_pasos.crear_sql(
            config,
            con.cursor(),
            sql(consulta),
            1,
            "datos",
            frozenset({nombre}),
            "aux_1",
            "paso_1",
            lambda _: "",
            Corte(),
        )
        assert con.execute("SELECT * FROM paso_1").fetchall() == esperado


def test_la_suma_de_un_paso_anterior_llega_como_entero_grande(g: GestorDataset) -> None:
    g.agregar_paso(
        PasoAgrupar(por=["region"], agregaciones=[AgregacionPaso(funcion="suma", columna="id")])
    )
    g.agregar_paso(sql("select typeof(suma_id) t, sum(suma_id) s from anterior group by all"))
    assert g.filas(0, 5, None, "asc").filas == [{"t": "HUGEINT", "s": 21}]


def test_solo_se_exportan_las_relaciones_que_la_consulta_lee(
    g: GestorDataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    for consulta in ("select * from anterior", "select id from anterior where id > 2"):
        g.agregar_paso(sql(consulta))
    pedidas: list[tuple[str, str]] = []
    exportar = servicio_pasos._exportar_entrada

    def anotar(cursor: Any, relacion: str, final: str, *resto: Any) -> str:
        pedidas.append((relacion, final))
        return exportar(cursor, relacion, final, *resto)

    monkeypatch.setattr(servicio_pasos, "_exportar_entrada", anotar)
    g.agregar_paso(sql("select * from paso_1"))
    assert pedidas == [("datos", "LIMIT 0"), ("paso_1", ""), ("paso_2", "LIMIT 0")]
    pedidas.clear()
    g.agregar_paso(sql("select 1 as uno"))
    assert pedidas == [("datos", "LIMIT 0"), ("paso_3", "LIMIT 0")]
    pedidas.clear()
    g.agregar_paso(sql("select * from origen"))
    assert pedidas == [("datos", ""), ("paso_4", "LIMIT 0")]


@pytest.mark.parametrize(
    ("consulta", "columnas"),
    [
        ("select sum(ID) s from anterior", ["id"]),
        ("select count(*) n from anterior", ["id"]),  # al menos una, para contar las filas
        ("select region from anterior", ["region"]),
        ("select * from anterior", ["id", "region"]),
        ("select t from anterior t", ["id", "region"]),
    ],
)
def test_solo_se_exportan_las_columnas_que_la_consulta_nombra(
    g: GestorDataset, monkeypatch: pytest.MonkeyPatch, consulta: str, columnas: list[str]
) -> None:
    copiadas: list[str] = []
    exportar = servicio_pasos._exportar_entrada

    def anotar(*args: Any) -> str:
        seleccion = exportar(*args)
        copiadas.append(seleccion)
        return seleccion

    monkeypatch.setattr(servicio_pasos, "_exportar_entrada", anotar)
    g.agregar_paso(sql(consulta))
    assert [[c for c in ("id", "region") if f'AS "{c}"' in s] for s in copiadas] == [columnas]


def test_una_suma_despues_de_una_union_llega_en_orden_de_numero(
    g: GestorDataset, config: Config
) -> None:
    """La suma viaja como texto: el orden tiene que ser el del número (9 antes que 10)."""
    escribir_csv({"n": [9, 10, 100], "k": [1, 2, 3]}, config.carpetas[0] / "n.csv")
    g.agregar_paso(PasoUnir(archivo_id="0/n.csv", columna_izquierda="id", columna_derecha="k"))
    g.agregar_paso(
        PasoAgrupar(por=["k"], agregaciones=[AgregacionPaso(funcion="suma", columna="n")])
    )
    g.agregar_paso(sql("select suma_n from anterior"))
    assert [f["suma_n"] for f in g.filas(0, 5, None, "asc").filas] == [9, 10, 100]


def test_una_pagina_con_celdas_grandes_se_recorta(g: GestorDataset) -> None:
    """S-8: doce columnas de 262.144 letras y cien filas daban una página de 314 MB."""
    texto = "list_reduce(string_split(lpad('', 19, 'a'), ''), lambda a, b: a || a)"
    columnas = ", ".join(f"s as c{i}" for i in range(12))
    g.agregar_paso(sql(f"with a as (select {texto} s) select {columnas} from a, range(100)"))
    filas = g.filas(0, 100, None, "asc").filas
    assert len(filas) == 100
    assert sum(len(str(v)) for f in filas for v in f.values()) < 21_000_000
    assert str(filas[0]["c0"]).endswith("… (texto recortado)")
    g.agregar_paso(sql("select length(c0) n from anterior limit 1"))
    assert g.filas(0, 1, None, "asc").filas == [{"n": 2**18}]  # el dato sigue entero


def test_un_arbol_enorme_se_rechaza_con_su_frase(g: GestorDataset, procesos: list[Any]) -> None:
    ventanas = ", ".join(["max(id) over w"] * 480)
    particion = ", ".join(["id"] * 500)
    consulta = f"select {ventanas} from anterior window w as (partition by {particion})"
    assert len(consulta) <= 10_000
    with pytest.raises(ParametroInvalido, match="demasiado compleja"):
        g.agregar_paso(sql(consulta))
    sin_restos(g, procesos)


def test_sin_tope_de_memoria_en_el_sistema_no_se_ejecuta(
    g: GestorDataset, procesos: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(aislado.sys, "platform", "darwin")
    with pytest.raises(ParametroInvalido) as error:
        g.agregar_paso(sql("select * from anterior"))
    monkeypatch.undo()
    assert error.value.detalle == servicio_pasos.MSG_SIN_AISLAMIENTO
    assert procesos == []


def test_despues_de_una_union_la_consulta_ve_las_filas_en_el_orden_de_la_tabla(
    g: GestorDataset, config: Config
) -> None:
    zonas = {"r": ["Sur", "Norte", "Este"], "zona": ["B", "A", "C"]}
    escribir_csv(zonas, config.carpetas[0] / "z.csv")
    g.agregar_paso(PasoUnir(archivo_id="0/z.csv", columna_izquierda="region", columna_derecha="r"))
    visibles = g.filas(0, 3, None, "asc").filas
    g.agregar_paso(sql("select * from anterior limit 3"))
    assert g.filas(0, 3, None, "asc").filas == visibles


def test_una_celda_enorme_se_rechaza(g: GestorDataset, procesos: list[Any]) -> None:
    with pytest.raises(ParametroInvalido, match="1.000.000 de caracteres"):
        g.agregar_paso(sql(f"select string_agg({RELLENO}, '') from range(101)"))
    sin_restos(g, procesos)
    g.agregar_paso(sql(f"select string_agg({RELLENO}, '') as t from range(100)"))
    # Se guarda entera; en la tabla, el perfil y los gráficos se ve recortada.
    assert g._con is not None
    assert g._con.cursor().execute("SELECT length(t) FROM paso_1").fetchall() == [(1_000_000,)]
    frecuentes = g.perfil().columnas[0].frecuentes
    assert frecuentes is not None
    assert len(str(frecuentes[0].valor)) < 11_000


def test_un_resultado_de_varios_lotes_conserva_el_orden(g: GestorDataset) -> None:
    g.agregar_paso(
        sql("select i, lpad('', 10000, 'x') as relleno from range(20000) t(i) order by i desc")
    )
    assert [f["i"] for f in g.filas(9998, 4, None, "asc").filas] == [10001, 10000, 9999, 9998]

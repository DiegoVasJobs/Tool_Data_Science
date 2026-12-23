"""Pasos del viaje sobre DuckDB: cada resultado se compara con un cálculo en Python puro."""

import datetime
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import duckdb
import pytest

from app.config import Config
from app.errores import ErrorUsuario, ParametroInvalido, SinDataset
from app.esquemas import (
    MAX_PASOS,
    AgregacionPaso,
    InfoDataset,
    Paso,
    PasoAgrupar,
    PasoCambiarTipo,
    PasoColumnaCalculada,
    PasoFiltrar,
    PasoLimpiarNulos,
    PasoRenombrar,
    PasoUnir,
    Perfil,
    Viaje,
)
from app.servicios import dataset as modulo_dataset
from app.servicios.dataset import GestorDataset
from tests.datos import escribir_csv, hacer_config

D = datetime.date
NOMBRES = ["id", "region", "monto", "cant", "fecha", "activo", "codigo"]
TIPOS = {
    "id": "BIGINT",
    "region": "VARCHAR",
    "monto": "DOUBLE",
    "cant": "BIGINT",
    "fecha": "DATE",
    "activo": "BOOLEAN",
    "codigo": "VARCHAR",
}
Fila = tuple[Any, ...]
FILAS: list[Fila] = [
    (1, "Norte", 100.0, 1, D(2024, 1, 5), True, "1"),
    (2, "Sur", 250.5, 2, D(2024, 2, 10), False, " 2 "),
    (3, "Norte", None, 3, D(2024, 3, 15), True, "3.5"),
    (4, None, 80.0, None, None, None, "abc"),
    (5, "Sur", 100.0, 5, D(2024, 1, 5), True, None),
    (6, "Este", 0.0, 6, D(2024, 2, 29), False, ""),
    (7, "Norte", 300.0, 7, D(2024, 12, 31), True, "+4"),
    (8, "  ", 10.0, 0, D(2023, 6, 1), False, "1e3"),
    (9, "a_b%c", 5.0, 9, D(2024, 1, 5), True, "nan"),
    (10, "x\\y", -3.5, 10, D(2024, 7, 7), False, "true"),
]


def escribir_parquet(ruta: Path, tipos: dict[str, str], filas: list[Fila]) -> Path:
    """Parquet con tipos exactos y celdas vacías de verdad (un CSV las leería como nulas)."""
    con = duckdb.connect(":memory:")
    try:
        columnas = ", ".join(f'"{n}" {t}' for n, t in tipos.items())
        con.execute(f"CREATE TABLE t ({columnas})")
        con.executemany(f"INSERT INTO t VALUES ({', '.join('?' for _ in tipos)})", filas)
        destino = str(ruta).replace("'", "''")
        con.execute(f"COPY t TO '{destino}' (FORMAT parquet)")
    finally:
        con.close()
    return ruta


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def gestor(config: Config) -> Iterator[GestorDataset]:
    g = GestorDataset(config)
    yield g
    g.cerrar()


@pytest.fixture
def abierto(gestor: GestorDataset, config: Config) -> GestorDataset:
    ruta = escribir_parquet(config.carpetas[0] / "ventas.parquet", TIPOS, FILAS)
    gestor.abrir(ruta, None)
    return gestor


def leer(g: GestorDataset, paso: int | None = None) -> list[Fila]:
    """Todas las filas del paso, como tuplas en el orden de las columnas (fechas en ISO)."""
    pagina = g.filas(0, 500, None, "asc", paso)
    return [tuple(f.values()) for f in pagina.filas]


def iso(fila: Fila) -> Fila:
    return tuple(v.isoformat() if isinstance(v, datetime.date) else v for v in fila)


ESPERADO = [iso(f) for f in FILAS]


def nombres(viaje: Viaje, paso: int) -> list[str]:
    return [c.nombre for c in viaje.pasos[paso - 1].columnas]


def _relaciones(g: GestorDataset) -> tuple[list[str], list[str]]:
    """Vistas y tablas (salvo `datos`) que existen en la conexión de trabajo."""
    assert g._con is not None
    vistas = g._con.execute(
        "SELECT view_name FROM duckdb_views() WHERE NOT internal ORDER BY view_name"
    ).fetchall()
    tablas = g._con.execute(
        "SELECT table_name FROM duckdb_tables() WHERE table_name <> 'datos' ORDER BY table_name"
    ).fetchall()
    return [str(v[0]) for v in vistas], [str(t[0]) for t in tablas]


# --- filtrar --------------------------------------------------------------------------------

CASOS_FILTRO: list[tuple[PasoFiltrar, Callable[[Fila], bool]]] = [
    (PasoFiltrar(columna="monto", operador="igual", valor=100), lambda f: f[2] == 100.0),
    # `distinto` incluye los vacíos, igual que != en pandas.
    (PasoFiltrar(columna="monto", operador="distinto", valor=100), lambda f: f[2] != 100.0),
    (
        PasoFiltrar(columna="monto", operador="mayor", valor="100"),
        lambda f: f[2] is not None and f[2] > 100,
    ),
    (
        PasoFiltrar(columna="monto", operador="mayor_igual", valor=100.0),
        lambda f: f[2] is not None and f[2] >= 100,
    ),
    (
        PasoFiltrar(columna="monto", operador="menor", valor=10),
        lambda f: f[2] is not None and f[2] < 10,
    ),
    (
        PasoFiltrar(columna="monto", operador="menor_igual", valor=10),
        lambda f: f[2] is not None and f[2] <= 10,
    ),
    (  # una columna entera se compara con un decimal como decimal
        PasoFiltrar(columna="cant", operador="mayor", valor=4.5),
        lambda f: f[3] is not None and f[3] > 4.5,
    ),
    (PasoFiltrar(columna="cant", operador="igual", valor="7"), lambda f: f[3] == 7),
    (PasoFiltrar(columna="region", operador="igual", valor="Norte"), lambda f: f[1] == "Norte"),
    (
        PasoFiltrar(columna="region", operador="mayor", valor="Norte"),
        lambda f: f[1] is not None and f[1] > "Norte",
    ),
    (
        PasoFiltrar(columna="region", operador="contiene", valor="NOR"),
        lambda f: f[1] is not None and "nor" in f[1].casefold(),
    ),
    (
        PasoFiltrar(columna="region", operador="contiene", valor="_"),
        lambda f: f[1] is not None and "_" in f[1],
    ),
    (
        PasoFiltrar(columna="region", operador="contiene", valor="%"),
        lambda f: f[1] is not None and "%" in f[1],
    ),
    (
        PasoFiltrar(columna="region", operador="contiene", valor="\\"),
        lambda f: f[1] is not None and "\\" in f[1],
    ),
    (
        PasoFiltrar(columna="region", operador="contiene", valor="a_b%"),
        lambda f: f[1] is not None and "a_b%" in f[1],
    ),
    (
        PasoFiltrar(columna="monto", operador="contiene", valor="5"),
        lambda f: f[2] is not None and "5" in str(f[2]),
    ),
    (  # vacío en texto: nulo, cadena vacía o solo espacios
        PasoFiltrar(columna="region", operador="vacio"),
        lambda f: f[1] is None or f[1].strip() == "",
    ),
    (
        PasoFiltrar(columna="region", operador="no_vacio"),
        lambda f: f[1] is not None and f[1].strip() != "",
    ),
    (PasoFiltrar(columna="codigo", operador="vacio"), lambda f: f[6] is None or f[6] == ""),
    (PasoFiltrar(columna="monto", operador="vacio"), lambda f: f[2] is None),
    (PasoFiltrar(columna="monto", operador="no_vacio"), lambda f: f[2] is not None),
    (
        PasoFiltrar(columna="fecha", operador="mayor_igual", valor="2024-02-10"),
        lambda f: f[4] is not None and f[4] >= D(2024, 2, 10),
    ),
    (
        PasoFiltrar(columna="fecha", operador="igual", valor="2024-01-05"),
        lambda f: f[4] == D(2024, 1, 5),
    ),
    (PasoFiltrar(columna="activo", operador="igual", valor=True), lambda f: f[5] is True),
    (
        PasoFiltrar(columna="activo", operador="distinto", valor="verdadero"),
        lambda f: f[5] is not True,
    ),
]


@pytest.mark.parametrize(("paso", "predicado"), CASOS_FILTRO)
def test_filtrar_da_lo_mismo_que_python(
    abierto: GestorDataset, paso: PasoFiltrar, predicado: Callable[[Fila], bool]
) -> None:
    viaje = abierto.agregar_paso(paso)
    esperado = [iso(f) for f in FILAS if predicado(f)]
    assert leer(abierto) == esperado
    info = viaje.pasos[0]
    assert (info.filas_antes, info.filas_despues) == (10, len(esperado))
    assert info.columnas_agregadas == [] and info.columnas_quitadas == []
    assert [c.nombre for c in info.columnas] == NOMBRES


def test_un_filtro_sin_filas_lo_avisa_y_perfil_y_grafico_siguen_funcionando(
    abierto: GestorDataset,
) -> None:
    viaje = abierto.agregar_paso(PasoFiltrar(columna="monto", operador="mayor", valor=1000))
    assert viaje.pasos[0].filas_despues == 0
    assert viaje.pasos[0].nota == "Este paso no deja ninguna fila."
    assert leer(abierto) == []
    perfil = abierto.perfil()
    assert perfil.filas == 0 and perfil.columnas[2].nulos == 0 and perfil.columnas[2].min is None
    assert abierto.grafico("barras", "region", None, "conteo").puntos == []
    assert abierto.grafico("histograma", "monto", None, "conteo").puntos[0][1] == 0
    assert abierto.grafico("dispersion", "monto", "cant", "conteo").puntos == []
    assert abierto.grafico("lineas", "fecha", None, "conteo").puntos == []


def test_los_pasos_se_encadenan_y_cada_uno_conserva_su_resultado(abierto: GestorDataset) -> None:
    abierto.agregar_paso(PasoFiltrar(columna="monto", operador="mayor_igual", valor=100))
    viaje = abierto.agregar_paso(PasoFiltrar(columna="region", operador="igual", valor="Norte"))
    paso1 = [iso(f) for f in FILAS if f[2] is not None and f[2] >= 100]
    paso2 = [f for f in paso1 if f[1] == "Norte"]
    assert leer(abierto, 0) == ESPERADO
    assert leer(abierto, 1) == paso1
    assert leer(abierto, 2) == leer(abierto) == paso2
    assert [(p.indice, p.filas_antes, p.filas_despues) for p in viaje.pasos] == [
        (1, 10, len(paso1)),
        (2, len(paso1), len(paso2)),
    ]
    assert abierto.viaje() == viaje
    assert viaje.origen.filas == 10


# --- cambiar tipo ---------------------------------------------------------------------------


def _cambiar(g: GestorDataset, columna: str, tipo: Any) -> tuple[Viaje, list[Any]]:
    viaje = g.agregar_paso(PasoCambiarTipo(columna=columna, nuevo_tipo=tipo))
    posicion = [c.nombre for c in viaje.origen.columnas].index(columna)
    return viaje, [f[posicion] for f in leer(g)]


def test_cambiar_texto_a_entero_no_redondea_y_cuenta_lo_que_no_se_pudo(
    abierto: GestorDataset,
) -> None:
    viaje, valores = _cambiar(abierto, "codigo", "entero")
    # "1", " 2 " y "+4" son enteros; "3.5", "abc", "1e3", "nan" y "true" no (E-005: 3.5 no es 4).
    assert valores == [1, 2, None, None, None, None, 4, None, None, None]
    # Los vacíos de origen (None y "") no cuentan: quedan 5 con contenido que no se convirtió.
    assert viaje.pasos[0].nota == "5 valores no se pudieron convertir y quedaron vacíos."
    assert viaje.pasos[0].columnas[6].tipo == "entero"
    assert viaje.pasos[0].columnas_agregadas == [] == viaje.pasos[0].columnas_quitadas


def test_cambiar_texto_a_decimal_rechaza_nan_e_infinito(abierto: GestorDataset) -> None:
    viaje, valores = _cambiar(abierto, "codigo", "decimal")
    assert valores == [1.0, 2.0, 3.5, None, None, None, 4.0, 1000.0, None, None]
    assert viaje.pasos[0].nota == "3 valores no se pudieron convertir y quedaron vacíos."


def test_cambiar_sin_valores_perdidos_no_deja_nota(abierto: GestorDataset) -> None:
    viaje, valores = _cambiar(abierto, "cant", "texto")
    assert valores == [None if f[3] is None else str(f[3]) for f in FILAS]
    assert viaje.pasos[0].nota is None
    assert viaje.pasos[0].columnas[3].tipo == "texto"


def test_cambiar_a_fecha_y_a_booleano(abierto: GestorDataset, config: Config) -> None:
    filas: list[Fila] = [
        ("2024-02-29",),
        ("2024-02-30",),
        (" 2023-12-01 ",),
        ("x",),
        (None,),
        ("",),
    ]
    ruta = escribir_parquet(config.carpetas[0] / "t.parquet", {"c": "VARCHAR"}, filas)
    abierto.abrir(ruta, None)
    viaje, valores = _cambiar(abierto, "c", "fecha")
    assert valores == ["2024-02-29", None, "2023-12-01", None, None, None]
    assert viaje.pasos[0].nota == "2 valores no se pudieron convertir y quedaron vacíos."

    filas = [("true",), (" Falso ",), ("VERDADERO",), ("quizá",), (None,)]
    ruta = escribir_parquet(config.carpetas[0] / "u.parquet", {"c": "VARCHAR"}, filas)
    abierto.abrir(ruta, None)
    viaje, valores = _cambiar(abierto, "c", "booleano")
    assert valores == [True, False, True, None, None]
    assert viaje.pasos[0].nota == "1 valor no se pudo convertir y quedó vacío."


def test_cambiar_texto_a_fecha_solo_acepta_aaaa_mm_dd(
    abierto: GestorDataset, config: Config
) -> None:
    # DuckDB aceptaría estas palabras y formatos; aquí quedan vacíos y cuentan en la nota.
    palabras = ["infinity", "-infinity", "epoch", "today", "2024-1-5", "2024-01-05 10:00:00"]
    filas: list[Fila] = [(p,) for p in [*palabras, "20240105", "05/01/2024"]]
    filas.append(("2024-01-05",))
    ruta = escribir_parquet(config.carpetas[0] / "f.parquet", {"c": "VARCHAR"}, filas)
    abierto.abrir(ruta, None)
    viaje, valores = _cambiar(abierto, "c", "fecha")
    assert valores == [None] * 8 + ["2024-01-05"]
    assert viaje.pasos[0].nota == "8 valores no se pudieron convertir y quedaron vacíos."


def test_cambiar_decimal_a_entero_redondea_y_fecha_a_texto(abierto: GestorDataset) -> None:
    _, valores = _cambiar(abierto, "monto", "entero")
    assert valores == [None if f[2] is None else round(f[2]) for f in FILAS]
    abierto.quitar_pasos()
    _, fechas = _cambiar(abierto, "fecha", "texto")
    assert fechas == [None if f[4] is None else f[4].isoformat() for f in FILAS]


def test_cambiar_tipo_sin_conversion_posible_da_error_y_no_deja_pasos(
    abierto: GestorDataset,
) -> None:
    with pytest.raises(ParametroInvalido, match="Solo un texto se puede convertir a fecha"):
        abierto.agregar_paso(PasoCambiarTipo(columna="cant", nuevo_tipo="fecha"))
    with pytest.raises(ParametroInvalido, match="ya es de tipo"):
        abierto.agregar_paso(PasoCambiarTipo(columna="cant", nuevo_tipo="entero"))
    assert abierto.viaje().pasos == [] and _relaciones(abierto) == ([], [])


# --- limpiar nulos --------------------------------------------------------------------------


def _vacio_py(v: Any) -> bool:
    """Lo mismo que el filtro «está vacío»: nulo, y en texto también cadena vacía o espacios."""
    return v is None or (isinstance(v, str) and v.strip() == "")


def test_limpiar_eliminando_filas_de_unas_columnas_y_de_todas(abierto: GestorDataset) -> None:
    abierto.agregar_paso(PasoLimpiarNulos(columnas=["monto", "cant"], accion="eliminar_filas"))
    assert leer(abierto) == [iso(f) for f in FILAS if f[2] is not None and f[3] is not None]
    abierto.quitar_pasos()
    viaje = abierto.agregar_paso(PasoLimpiarNulos(accion="eliminar_filas"))
    sin_vacios = [iso(f) for f in FILAS if not any(_vacio_py(v) for v in f)]
    assert leer(abierto) == sin_vacios
    assert viaje.pasos[0].filas_despues == len(sin_vacios) == 5


def test_limpiar_y_el_filtro_vacio_tratan_igual_el_texto_en_blanco(abierto: GestorDataset) -> None:
    abierto.agregar_paso(PasoLimpiarNulos(columnas=["region", "codigo"], accion="eliminar_filas"))
    conservadas = leer(abierto)
    assert conservadas == [iso(f) for f in FILAS if not _vacio_py(f[1]) and not _vacio_py(f[6])]
    abierto.quitar_pasos()
    for columna in ("region", "codigo"):
        abierto.agregar_paso(PasoFiltrar(columna=columna, operador="no_vacio"))
    assert leer(abierto) == conservadas


def test_limpiar_rellenando_con_el_tipo_de_cada_columna(abierto: GestorDataset) -> None:
    abierto.agregar_paso(PasoLimpiarNulos(columnas=["monto"], accion="rellenar", valor="0"))
    assert leer(abierto) == [iso((*f[:2], 0.0 if f[2] is None else f[2], *f[3:])) for f in FILAS]
    abierto.agregar_paso(PasoLimpiarNulos(columnas=["region"], accion="rellenar", valor="sin dato"))
    # Un texto vacío o con solo espacios también se rellena (igual que «está vacío»).
    assert [f[1] for f in leer(abierto)] == ["sin dato" if _vacio_py(f[1]) else f[1] for f in FILAS]
    abierto.agregar_paso(
        PasoLimpiarNulos(columnas=["fecha"], accion="rellenar", valor="2000-01-01")
    )
    esperadas = ["2000-01-01" if f[4] is None else f[4].isoformat() for f in FILAS]
    assert [f[4] for f in leer(abierto)] == esperadas
    abierto.agregar_paso(PasoLimpiarNulos(columnas=["activo"], accion="rellenar", valor=False))
    assert [f[5] for f in leer(abierto)] == [False if f[5] is None else f[5] for f in FILAS]
    assert len(abierto.viaje().pasos) == 4


def test_rellenar_con_un_valor_que_no_sirve_da_error_claro(abierto: GestorDataset) -> None:
    with pytest.raises(ParametroInvalido, match="no sirve para la columna «id»"):
        abierto.agregar_paso(PasoLimpiarNulos(accion="rellenar", valor="x"))
    with pytest.raises(ParametroInvalido, match="Falta el valor"):
        abierto.agregar_paso(PasoLimpiarNulos(columnas=["monto"], accion="rellenar"))


# --- renombrar ------------------------------------------------------------------------------


def test_renombrar_cambia_solo_el_nombre(abierto: GestorDataset) -> None:
    viaje = abierto.agregar_paso(PasoRenombrar(columna="monto", nuevo_nombre="Importe total ($)"))
    esperado = [*NOMBRES]
    esperado[2] = "Importe total ($)"
    assert nombres(viaje, 1) == esperado
    assert leer(abierto) == ESPERADO
    assert (viaje.pasos[0].columnas_agregadas, viaje.pasos[0].columnas_quitadas) == (
        ["Importe total ($)"],
        ["monto"],
    )
    # Se ordena por el nombre nuevo; el viejo ya no existe en este paso.
    pagina = abierto.filas(0, 3, "Importe total ($)", "desc")
    assert [f["Importe total ($)"] for f in pagina.filas] == [300.0, 250.5, 100.0]
    with pytest.raises(ParametroInvalido):
        abierto.filas(0, 3, "monto", "asc")
    with pytest.raises(ParametroInvalido, match="Ya existe una columna"):
        abierto.agregar_paso(PasoRenombrar(columna="id", nuevo_nombre="REGION"))


# --- columna calculada ----------------------------------------------------------------------


def test_columna_calculada_con_otra_columna(abierto: GestorDataset) -> None:
    operaciones: dict[str, Callable[[float, float], float | None]] = {
        "suma": lambda a, b: a + b,
        "resta": lambda a, b: a - b,
        "multiplicacion": lambda a, b: a * b,
        "division": lambda a, b: None if b == 0 else a / b,
    }
    for operador, calculo in operaciones.items():
        paso = PasoColumnaCalculada(
            nombre=f"r_{operador}",
            izquierda="monto",
            operador=operador,  # type: ignore[arg-type]
            derecha_columna="cant",
        )
        viaje = abierto.agregar_paso(paso)
        esperado = [None if f[2] is None or f[3] is None else calculo(f[2], f[3]) for f in FILAS]
        assert [x[-1] for x in leer(abierto)] == esperado, operador
        assert viaje.pasos[-1].columnas_agregadas == [f"r_{operador}"]
        assert viaje.pasos[-1].columnas[-1].tipo == "decimal"


def test_dividir_por_cero_da_vacio_y_no_infinito(abierto: GestorDataset) -> None:
    # La fila 8 tiene cant = 0.
    abierto.agregar_paso(
        PasoColumnaCalculada(
            nombre="q", izquierda="monto", operador="division", derecha_columna="cant"
        )
    )
    assert leer(abierto)[7][-1] is None
    with pytest.raises(ParametroInvalido, match="dividir por cero"):
        abierto.agregar_paso(
            PasoColumnaCalculada(nombre="z", izquierda="id", operador="division", derecha_numero=0)
        )


def test_columna_calculada_con_un_numero(abierto: GestorDataset) -> None:
    viaje = abierto.agregar_paso(
        PasoColumnaCalculada(
            nombre="doble", izquierda="id", operador="multiplicacion", derecha_numero=2
        )
    )
    assert [f[-1] for f in leer(abierto)] == [f[0] * 2 for f in FILAS]
    assert viaje.pasos[0].columnas[-1].tipo == "entero"
    abierto.agregar_paso(
        PasoColumnaCalculada(nombre="mitad", izquierda="id", operador="division", derecha_numero=4)
    )
    assert [f[-1] for f in leer(abierto)] == [f[0] / 4 for f in FILAS]
    viaje = abierto.agregar_paso(
        PasoColumnaCalculada(nombre="mas", izquierda="id", operador="suma", derecha_numero=0.5)
    )
    assert [f[-1] for f in leer(abierto)] == [f[0] + 0.5 for f in FILAS]
    assert viaje.pasos[-1].columnas[-1].tipo == "decimal"


def test_el_producto_de_enteros_grandes_no_desborda_y_si_no_cabe_queda_vacio(
    abierto: GestorDataset, config: Config
) -> None:
    grandes: list[Fila] = [(3_000_000_000,), (-4_000_000_000,), (None,), (2,)]
    ruta = escribir_parquet(config.carpetas[0] / "g.parquet", {"n": "BIGINT"}, grandes)
    abierto.abrir(ruta, None)
    viaje = abierto.agregar_paso(
        PasoColumnaCalculada(
            nombre="p", izquierda="n", operador="multiplicacion", derecha_columna="n"
        )
    )
    assert viaje.pasos[0].columnas[-1].tipo == "entero"
    # 16e18 no cabe en un entero de 64 bits: queda vacío en vez de romper los pasos siguientes.
    assert [f[-1] for f in leer(abierto)] == [9 * 10**18, None, None, 4]
    assert abierto.perfil().columnas[1].max == 9 * 10**18
    assert abierto.grafico("barras", "p", None, "conteo").puntos
    # Un paso siguiente sobre esa columna funciona.
    abierto.agregar_paso(PasoFiltrar(columna="p", operador="mayor", valor=3))
    abierto.agregar_paso(PasoCambiarTipo(columna="p", nuevo_tipo="decimal"))
    assert [f[-1] for f in leer(abierto)] == [9e18, 4.0]
    abierto.agregar_paso(
        PasoColumnaCalculada(nombre="q", izquierda="n", operador="suma", derecha_numero=1)
    )
    assert abierto.perfil().filas == 2


def test_un_filtro_acepta_el_rango_exacto_de_int64(abierto: GestorDataset, config: Config) -> None:
    extremos: list[Fila] = [(-(2**63),), (2**63 - 1,), (0,)]
    ruta = escribir_parquet(config.carpetas[0] / "e.parquet", {"n": "BIGINT"}, extremos)
    abierto.abrir(ruta, None)
    abierto.agregar_paso(PasoFiltrar(columna="n", operador="igual", valor=-(2**63)))
    assert [f[0] for f in leer(abierto)] == [-(2**63)]
    abierto.quitar_pasos()
    abierto.agregar_paso(PasoFiltrar(columna="n", operador="mayor_igual", valor=2**63 - 1))
    assert [f[0] for f in leer(abierto)] == [2**63 - 1]


# --- mensajes de error de DuckDB ------------------------------------------------------------


def test_un_paso_sin_memoria_o_con_error_de_disco_dice_la_causa(
    abierto: GestorDataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    def sin_memoria(*_: Any) -> Any:
        raise duckdb.OutOfMemoryException("Out of Memory Error: detalle interno")

    def sin_disco(*_: Any) -> Any:
        raise duckdb.IOException("IO Error: detalle interno C:/ruta")

    for fallo, texto in ((sin_memoria, "memoria"), (sin_disco, "disco")):
        monkeypatch.setattr(abierto, "_crear_paso", fallo)
        with pytest.raises(ParametroInvalido, match=texto) as error:
            abierto.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=1))
        assert "detalle interno" not in error.value.detalle
    monkeypatch.undo()
    with pytest.raises(ParametroInvalido, match="No se pudo aplicar el paso") as error:
        monkeypatch.setattr(
            abierto, "_crear_paso", lambda *_: (_ for _ in ()).throw(duckdb.Error("x"))
        )
        abierto.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=1))


def test_una_consulta_sin_memoria_responde_con_la_causa(
    abierto: GestorDataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    abierto.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=1))

    def sin_memoria(*_: Any) -> Any:
        raise duckdb.OutOfMemoryException("Out of Memory Error: detalle interno")

    monkeypatch.setattr(modulo_dataset, "perfilar", sin_memoria)
    with pytest.raises(ErrorUsuario, match="memoria") as error:
        abierto.perfil()
    assert "detalle interno" not in error.value.detalle


# --- agrupar --------------------------------------------------------------------------------


def _por_grupo(clave: Callable[[Fila], Any]) -> dict[Any, list[Fila]]:
    grupos: dict[Any, list[Fila]] = {}
    for f in FILAS:
        grupos.setdefault(clave(f), []).append(f)
    return grupos


def test_agrupar_por_una_columna_con_todas_las_funciones(abierto: GestorDataset) -> None:
    viaje = abierto.agregar_paso(
        PasoAgrupar(
            por=["region"],
            agregaciones=[
                AgregacionPaso(funcion="conteo"),
                AgregacionPaso(funcion="conteo", columna="monto"),
                AgregacionPaso(funcion="suma", columna="monto"),
                AgregacionPaso(funcion="promedio", columna="monto"),
                AgregacionPaso(funcion="minimo", columna="cant"),
                AgregacionPaso(funcion="maximo", columna="fecha"),
            ],
        )
    )
    assert nombres(viaje, 1) == [
        "region",
        "conteo",
        "conteo_monto",
        "suma_monto",
        "promedio_monto",
        "minimo_cant",
        "maximo_fecha",
    ]
    assert viaje.pasos[0].columnas_agregadas == nombres(viaje, 1)[1:]
    assert viaje.pasos[0].columnas_quitadas == [n for n in NOMBRES if n != "region"]
    grupos = _por_grupo(lambda f: f[1])
    esperado = []
    # Orden: ascendente y el grupo vacío al final.
    for clave in sorted(grupos, key=lambda k: (k is None, k or "")):
        filas = grupos[clave]
        montos = [f[2] for f in filas if f[2] is not None]
        cants = [f[3] for f in filas if f[3] is not None]
        fechas = [f[4] for f in filas if f[4] is not None]
        esperado.append(
            (
                clave,
                len(filas),
                len(montos),
                sum(montos) if montos else None,
                sum(montos) / len(montos) if montos else None,
                min(cants) if cants else None,
                max(fechas).isoformat() if fechas else None,
            )
        )
    obtenido = leer(abierto)
    assert len(obtenido) == len(esperado) == len(grupos) == 7
    for o, e in zip(obtenido, esperado, strict=True):
        assert o[:3] == e[:3] and o[5:] == e[5:]
        assert (o[3] is None) == (e[3] is None) and o[3] == pytest.approx(e[3])
        assert (o[4] is None) == (e[4] is None) and o[4] == pytest.approx(e[4])
    assert viaje.pasos[0].filas_despues == 7
    assert obtenido[-1][0] is None  # el grupo de valores vacíos es una fila más


def test_agrupar_por_varias_columnas(abierto: GestorDataset) -> None:
    viaje = abierto.agregar_paso(
        PasoAgrupar(
            por=["activo", "fecha"],
            agregaciones=[AgregacionPaso(funcion="suma", columna="id")],
        )
    )
    grupos = _por_grupo(lambda f: (f[5], f[4]))

    def orden(k: tuple[Any, Any]) -> tuple[Any, ...]:
        return (k[0] is None, k[0] or False, k[1] is None, k[1] or D(1, 1, 1))

    esperado = [
        (k[0], None if k[1] is None else k[1].isoformat(), sum(f[0] for f in grupos[k]))
        for k in sorted(grupos, key=orden)
    ]
    assert leer(abierto) == esperado
    assert len(esperado) == 8
    assert nombres(viaje, 1) == ["activo", "fecha", "suma_id"]
    assert viaje.pasos[0].columnas[2].tipo == "entero"  # suma de enteros


def test_las_paginas_de_una_agrupacion_son_estables(abierto: GestorDataset) -> None:
    abierto.agregar_paso(PasoAgrupar(por=["id"], agregaciones=[AgregacionPaso(funcion="conteo")]))
    paginas = [abierto.filas(d, 3, None, "asc").filas for d in (0, 3, 6, 9)]
    assert [f["id"] for p in paginas for f in p] == list(range(1, 11))
    ordenadas = [abierto.filas(d, 4, "id", "desc").filas for d in (0, 4, 8)]
    assert [f["id"] for p in ordenadas for f in p] == list(range(10, 0, -1))


def test_agrupar_sin_columnas_resume_toda_la_tabla_en_una_fila(abierto: GestorDataset) -> None:
    viaje = abierto.agregar_paso(
        PasoAgrupar(
            por=[],
            agregaciones=[
                AgregacionPaso(funcion="conteo"),
                AgregacionPaso(funcion="suma", columna="monto"),
                AgregacionPaso(funcion="maximo", columna="cant"),
            ],
        )
    )
    montos = [f[2] for f in FILAS if f[2] is not None]
    assert nombres(viaje, 1) == ["conteo", "suma_monto", "maximo_cant"]
    assert viaje.pasos[0].filas_despues == 1
    assert leer(abierto) == [(10, sum(montos), 10)]


def test_agrupar_sin_columnas_con_cero_filas_da_una_fila_con_conteo_cero(
    abierto: GestorDataset,
) -> None:
    abierto.agregar_paso(PasoFiltrar(columna="monto", operador="mayor", valor=1000))
    viaje = abierto.agregar_paso(
        PasoAgrupar(
            por=[],
            agregaciones=[
                AgregacionPaso(funcion="conteo"),
                AgregacionPaso(funcion="suma", columna="monto"),
            ],
        )
    )
    assert viaje.pasos[1].filas_antes == 0 and viaje.pasos[1].filas_despues == 1
    assert leer(abierto) == [(0, None)]


# --- unir -----------------------------------------------------------------------------------


def _otro(config: Config, nombre: str, tipos: dict[str, str], filas: list[Fila]) -> str:
    escribir_parquet(config.carpetas[0] / nombre, tipos, filas)
    return f"0/{nombre}"


def test_unir_interna_y_a_la_izquierda_con_nombres_repetidos(
    abierto: GestorDataset, config: Config
) -> None:
    otro: list[Fila] = [
        (1, "A", 11.0),
        (2, "B", 22.0),
        (2, "B2", 23.0),
        (7, "C", 77.0),
        (99, "Z", 0.0),
    ]
    tipos = {"id": "BIGINT", "region": "VARCHAR", "extra": "DOUBLE"}
    archivo = _otro(config, "otro.parquet", tipos, otro)
    viaje = abierto.agregar_paso(
        PasoUnir(archivo_id=archivo, columna_izquierda="id", columna_derecha="id")
    )
    esperado = [iso((*f, o[1], o[2])) for f in FILAS for o in otro if f[0] == o[0]]
    assert nombres(viaje, 1) == [*NOMBRES, "region_2", "extra"]
    assert viaje.pasos[0].columnas_agregadas == ["region_2", "extra"]
    assert sorted(leer(abierto)) == sorted(esperado)
    assert viaje.pasos[0].filas_despues == 4  # el id 2 aparece dos veces en el otro archivo

    abierto.quitar_pasos()
    viaje = abierto.agregar_paso(
        PasoUnir(
            archivo_id=archivo,
            columna_izquierda="id",
            columna_derecha="id",
            tipo_union="izquierda",
        )
    )
    esperado = []
    for f in FILAS:
        for o in [o for o in otro if o[0] == f[0]] or [(None, None, None)]:
            esperado.append(iso((*f, o[1], o[2])))

    def clave(t: Fila) -> tuple[Any, str]:
        return (t[0], str(t[-2]))

    assert sorted(leer(abierto), key=clave) == sorted(esperado, key=clave)
    assert viaje.pasos[0].filas_despues == len(esperado) == 11
    assert viaje.pasos[0].filas_antes == 10


def _parquet_grande(ruta: Path, consulta: str) -> None:
    con = duckdb.connect(":memory:")
    try:
        destino = str(ruta).replace("'", "''")
        con.execute(f"COPY ({consulta}) TO '{destino}' (FORMAT parquet)")
    finally:
        con.close()


def test_las_paginas_sin_orden_de_una_union_grande_son_estables(
    gestor: GestorDataset, config: Config
) -> None:
    # Un hash join en paralelo no devuelve las filas siempre en el mismo orden (R-2).
    _parquet_grande(
        config.carpetas[0] / "grande.parquet",
        "SELECT i AS id, i % 7 AS k, 'x' || (i % 1000) AS t FROM range(1500000) t(i)",
    )
    _parquet_grande(
        config.carpetas[0] / "chica.parquet",
        "SELECT i % 7 AS k, i AS v FROM range(21) t(i)",
    )
    gestor.abrir(config.carpetas[0] / "grande.parquet", None)
    gestor.agregar_paso(
        PasoUnir(archivo_id="0/chica.parquet", columna_izquierda="k", columna_derecha="k")
    )
    for relacion_hija in (False, True):
        if relacion_hija:  # un paso posterior a la unión también debe ser estable
            gestor.agregar_paso(PasoFiltrar(columna="id", operador="mayor_igual", valor=0))
        for desde in (0, 700_000):
            lecturas = [gestor.filas(desde, 25, None, "asc").filas for _ in range(5)]
            assert all(x == lecturas[0] for x in lecturas), (relacion_hija, desde)
    pagina = gestor.filas(0, 25, None, "asc").filas
    claves = [(f["id"], f["k"], f["t"], f["v"]) for f in pagina]
    assert claves == sorted(claves)  # el orden de las páginas es el de las columnas


def test_unir_con_columnas_de_distinto_nombre_y_tipo_numerico_distinto(
    abierto: GestorDataset, config: Config
) -> None:
    filas: list[Fila] = [(3.0, "tres"), (5.0, "cinco")]
    archivo = _otro(config, "claves.parquet", {"clave": "DOUBLE", "etiqueta": "VARCHAR"}, filas)
    viaje = abierto.agregar_paso(
        PasoUnir(archivo_id=archivo, columna_izquierda="id", columna_derecha="clave")
    )
    assert nombres(viaje, 1)[-2:] == ["clave", "etiqueta"]
    assert [(f[0], f[-1]) for f in sorted(leer(abierto))] == [(3, "tres"), (5, "cinco")]


def test_unir_con_un_csv_y_rechaza_tipos_y_columnas_que_no_van(
    abierto: GestorDataset, config: Config
) -> None:
    csv = escribir_csv({"id": [1, 2, 3], "nota": ["x", "y", "z"]}, config.carpetas[0] / "n.csv")
    viaje = abierto.agregar_paso(
        PasoUnir(archivo_id=f"0/{csv.name}", columna_izquierda="id", columna_derecha="id")
    )
    assert [(f[0], f[-1]) for f in leer(abierto)] == [(1, "x"), (2, "y"), (3, "z")]
    assert viaje.pasos[0].columnas_agregadas == ["nota"]
    with pytest.raises(ParametroInvalido, match="no son comparables"):
        abierto.agregar_paso(
            PasoUnir(archivo_id=f"0/{csv.name}", columna_izquierda="id", columna_derecha="nota")
        )
    with pytest.raises(ParametroInvalido, match="archivo que se une"):
        abierto.agregar_paso(
            PasoUnir(archivo_id=f"0/{csv.name}", columna_izquierda="id", columna_derecha="nada")
        )
    with pytest.raises(ErrorUsuario):
        abierto.agregar_paso(
            PasoUnir(archivo_id="0/no_existe.csv", columna_izquierda="id", columna_derecha="id")
        )
    with pytest.raises(ErrorUsuario):
        abierto.agregar_paso(
            PasoUnir(archivo_id="0/../fuera.csv", columna_izquierda="id", columna_derecha="id")
        )
    # Los rechazos no dejan tablas auxiliares ni vistas.
    assert len(abierto.viaje().pasos) == 1
    assert _relaciones(abierto) == (["paso_1"], ["aux_1"])


def test_unir_no_deja_el_archivo_en_las_rutas_permitidas_de_la_conexion(
    abierto: GestorDataset, config: Config
) -> None:
    archivo = _otro(config, "o.parquet", {"id": "BIGINT"}, [(1,)])
    abierto.agregar_paso(PasoUnir(archivo_id=archivo, columna_izquierda="id", columna_derecha="id"))
    assert abierto._con is not None
    ruta = (config.carpetas[0] / "o.parquet").as_posix()
    for sql in (
        f"SELECT * FROM read_parquet('{ruta}')",
        f"COPY (SELECT 1) TO '{ruta}.x.csv'",
        "SET enable_external_access = true",
    ):
        with pytest.raises(duckdb.Error):
            abierto._con.execute(sql)


# --- deshacer y quitar ----------------------------------------------------------------------


def test_deshacer_borra_la_ultima_vista_y_quitar_todos_borra_todas(
    abierto: GestorDataset, config: Config
) -> None:
    archivo = _otro(config, "o.parquet", {"id": "BIGINT", "x": "BIGINT"}, [(1, 5)])
    abierto.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=2))
    abierto.agregar_paso(
        PasoUnir(
            archivo_id=archivo,
            columna_izquierda="id",
            columna_derecha="id",
            tipo_union="izquierda",
        )
    )
    abierto.agregar_paso(PasoRenombrar(columna="id", nuevo_nombre="codigo_id"))
    assert _relaciones(abierto) == (["paso_1", "paso_2", "paso_3"], ["aux_2"])
    viaje = abierto.deshacer_paso()
    assert [p.indice for p in viaje.pasos] == [1, 2]
    assert _relaciones(abierto) == (["paso_1", "paso_2"], ["aux_2"])
    viaje = abierto.deshacer_paso()
    assert [p.indice for p in viaje.pasos] == [1]
    assert _relaciones(abierto) == (["paso_1"], [])  # la tabla de la unión se borró con su paso
    with pytest.raises(ParametroInvalido, match="No existe el paso 2"):
        abierto.filas(0, 5, None, "asc", 2)
    # Se puede volver a agregar un paso con el mismo número.
    abierto.agregar_paso(PasoFiltrar(columna="id", operador="menor", valor=6))
    assert [f[0] for f in leer(abierto)] == [3, 4, 5]
    abierto.agregar_paso(PasoFiltrar(columna="id", operador="igual", valor=4))
    viaje = abierto.quitar_pasos()
    assert viaje.pasos == []
    assert _relaciones(abierto) == ([], [])
    assert leer(abierto) == ESPERADO
    with pytest.raises(ParametroInvalido, match="No hay pasos que deshacer"):
        abierto.deshacer_paso()
    assert abierto.quitar_pasos().pasos == []  # quitar sin pasos no falla


def test_sin_archivo_abierto_los_pasos_dan_409(gestor: GestorDataset) -> None:
    for operacion in (
        gestor.viaje,
        gestor.deshacer_paso,
        gestor.quitar_pasos,
        lambda: gestor.agregar_paso(PasoFiltrar(columna="a", operador="vacio")),
    ):
        with pytest.raises(SinDataset):
            operacion()


def test_abrir_otro_archivo_borra_los_pasos(abierto: GestorDataset, config: Config) -> None:
    abierto.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=5))
    abierto.perfil()
    otro = escribir_csv({"a": [1, 2, 3]}, config.carpetas[0] / "otro.csv")
    abierto.abrir(otro, None)
    assert abierto.viaje().pasos == []
    assert _relaciones(abierto) == ([], [])
    assert abierto.perfil().filas == 3
    assert abierto.filas(0, 5, None, "asc").total == 3
    abierto.agregar_paso(PasoFiltrar(columna="a", operador="mayor", valor=1))
    abierto.cerrar()
    with pytest.raises(SinDataset):
        abierto.viaje()


def test_mas_de_50_pasos_da_un_error_claro(abierto: GestorDataset) -> None:
    for _ in range(MAX_PASOS):
        abierto.agregar_paso(PasoFiltrar(columna="id", operador="mayor_igual", valor=1))
    assert len(abierto.viaje().pasos) == MAX_PASOS
    with pytest.raises(ParametroInvalido, match="máximo de 50 pasos"):
        abierto.agregar_paso(PasoFiltrar(columna="id", operador="mayor_igual", valor=1))
    assert len(abierto.viaje().pasos) == MAX_PASOS
    assert len(leer(abierto)) == 10
    abierto.deshacer_paso()
    abierto.agregar_paso(PasoFiltrar(columna="id", operador="mayor_igual", valor=1))


# --- paso en filas, perfil y gráfico --------------------------------------------------------


def test_filas_perfil_y_grafico_consultan_el_paso_elegido(abierto: GestorDataset) -> None:
    abierto.agregar_paso(PasoFiltrar(columna="monto", operador="mayor_igual", valor=100))
    abierto.agregar_paso(PasoFiltrar(columna="region", operador="igual", valor="Norte"))
    en_paso1 = [f for f in FILAS if f[2] is not None and f[2] >= 100]
    en_paso2 = [f for f in en_paso1 if f[1] == "Norte"]
    for paso, esperado in ((0, FILAS), (1, en_paso1), (2, en_paso2), (None, en_paso2)):
        pagina = abierto.filas(0, 100, "id", "asc", paso)
        assert pagina.total == len(esperado)
        assert [f["id"] for f in pagina.filas] == [f[0] for f in esperado]
        assert abierto.perfil(paso).filas == len(esperado)
        puntos = abierto.grafico("barras", "region", None, "conteo", paso).puntos
        assert sum(int(v) for _, v in puntos if v is not None) == len(
            [f for f in esperado if f[1] is not None]
        )
    assert abierto.perfil(1).columnas[2].min == min(f[2] for f in en_paso1)
    suma = dict(abierto.grafico("barras", "region", "monto", "suma", 1).puntos)
    assert suma == pytest.approx({"Norte": 400.0, "Sur": 350.5})
    for fuera in (3, 50):
        with pytest.raises(ParametroInvalido, match="No existe el paso"):
            abierto.filas(0, 5, None, "asc", fuera)
        with pytest.raises(ParametroInvalido, match="No existe el paso"):
            abierto.perfil(fuera)
        with pytest.raises(ParametroInvalido, match="No existe el paso"):
            abierto.grafico("barras", "id", None, "conteo", fuera)


def test_las_columnas_del_paso_son_las_que_validan_orden_y_grafico(abierto: GestorDataset) -> None:
    abierto.agregar_paso(PasoRenombrar(columna="region", nuevo_nombre="zona"))
    with pytest.raises(ParametroInvalido):
        abierto.filas(0, 5, "region", "asc")
    assert abierto.filas(0, 5, "region", "asc", 0).total == 10
    with pytest.raises(ParametroInvalido):
        abierto.grafico("barras", "region", None, "conteo")
    assert abierto.grafico("barras", "zona", None, "conteo").puntos
    assert abierto.perfil(0).columnas[1].nombre == "region"
    assert abierto.perfil().columnas[1].nombre == "zona"


def test_el_perfil_se_cachea_por_paso_y_se_invalida_al_cambiar_los_pasos(
    abierto: GestorDataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    llamadas: list[str] = []
    real = modulo_dataset.perfilar

    def espia(con: duckdb.DuckDBPyConnection, info: InfoDataset, relacion: str = "datos") -> Perfil:
        llamadas.append(relacion)
        return real(con, info, relacion)

    monkeypatch.setattr(modulo_dataset, "perfilar", espia)
    origen = abierto.perfil(0)
    assert abierto.perfil(0) is origen and abierto.perfil() is origen  # sin pasos, el último es 0
    abierto.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=3))
    p1 = abierto.perfil()
    assert p1 is not origen and abierto.perfil(1) is p1 and abierto.perfil(0) is origen
    assert llamadas == ["datos", "paso_1"]
    # Quitar el paso 1 y poner otro: el perfil nuevo no es el viejo.
    abierto.deshacer_paso()
    abierto.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=8))
    p1b = abierto.perfil()
    assert p1b is not p1 and p1b.filas == 2 and p1.filas == 7
    assert abierto.perfil(0) is origen  # el origen no se recalcula
    assert llamadas == ["datos", "paso_1", "paso_1"]
    abierto.quitar_pasos()
    assert abierto.perfil() is origen and len(llamadas) == 3


# --- concurrencia ---------------------------------------------------------------------------


def _perfil_lento(monkeypatch: pytest.MonkeyPatch, iniciado: threading.Event) -> None:
    real = modulo_dataset.perfilar

    def lento(
        cursor: duckdb.DuckDBPyConnection, info: InfoDataset, relacion: str = "datos"
    ) -> Perfil:
        iniciado.set()
        # La consulta larga lee la vista del paso, como lo haría un perfil real.
        cursor.execute(
            f'SELECT sum(i) FROM range(100000000000) t(i), (SELECT count(*) AS n FROM "{relacion}")'
        ).fetchall()
        return real(cursor, info, relacion)

    monkeypatch.setattr(modulo_dataset, "perfilar", lento)


def test_deshacer_con_el_perfil_del_ultimo_paso_en_curso_responde_409_sin_romper_nada(
    abierto: GestorDataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    abierto.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=2))
    abierto.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=4))
    iniciado = threading.Event()
    _perfil_lento(monkeypatch, iniciado)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futuros = [pool.submit(abierto.perfil)]
        try:
            assert iniciado.wait(timeout=10)
            # Un segundo pedido del mismo perfil espera el mismo resultado y también se corta.
            futuros.append(pool.submit(abierto.perfil, 2))
            time.sleep(0.3)
            inicio = time.perf_counter()
            viaje = abierto.deshacer_paso()
            assert time.perf_counter() - inicio < 10
            assert [p.indice for p in viaje.pasos] == [1]
            for futuro in futuros:
                error = futuro.exception(timeout=30)
                assert isinstance(error, SinDataset) and error.estado == 409
                assert "Se quitó un paso" in error.detalle
        finally:
            if not all(f.done() for f in futuros):
                abierto.cerrar()  # corta los hilos largos antes de salir del `with` (E-013)
    monkeypatch.undo()
    # La conexión sigue sana y el paso 1 sigue consultable; el paso quitado ya no existe.
    assert [f[0] for f in leer(abierto)] == [3, 4, 5, 6, 7, 8, 9, 10]
    assert abierto.perfil().filas == 8
    with pytest.raises(ParametroInvalido):
        abierto.filas(0, 5, None, "asc", 2)
    assert _relaciones(abierto) == (["paso_1"], [])


def test_deshacer_no_corta_las_consultas_de_los_pasos_anteriores(
    abierto: GestorDataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    abierto.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=2))
    abierto.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=4))
    iniciado = threading.Event()
    liberar = threading.Event()
    real = modulo_dataset.perfilar

    def con_pausa(
        cursor: duckdb.DuckDBPyConnection, info: InfoDataset, relacion: str = "datos"
    ) -> Perfil:
        iniciado.set()
        assert liberar.wait(timeout=30)
        return real(cursor, info, relacion)

    monkeypatch.setattr(modulo_dataset, "perfilar", con_pausa)
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            perfil = pool.submit(abierto.perfil, 1)
            assert iniciado.wait(timeout=10)
            abierto.deshacer_paso()  # no espera ni corta la consulta del paso 1
            assert not perfil.done()
        finally:
            liberar.set()
        assert perfil.result(timeout=30).filas == 8


def test_agregar_y_deshacer_con_lecturas_en_paralelo_nunca_da_500(
    abierto: GestorDataset,
) -> None:
    errores: list[BaseException] = []
    parar = threading.Event()

    def leer_sin_parar() -> None:
        while not parar.is_set():
            try:
                abierto.filas(0, 5, "id", "desc")
                abierto.grafico("barras", "region", None, "conteo")
                abierto.perfil()
            except ErrorUsuario:
                continue  # 409 o 400 de una frase: es lo esperado
            except BaseException as error:
                errores.append(error)
                return

    with ThreadPoolExecutor(max_workers=3) as pool:
        lectores = [pool.submit(leer_sin_parar) for _ in range(3)]
        try:
            for _ in range(15):
                abierto.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=0))
                abierto.agregar_paso(PasoRenombrar(columna="id", nuevo_nombre="id2"))
                abierto.deshacer_paso()
                abierto.quitar_pasos()
        finally:
            parar.set()
        for lector in lectores:
            lector.result(timeout=60)
    assert errores == []
    assert leer(abierto) == ESPERADO


# --- inyección ------------------------------------------------------------------------------

MALICIOSOS = [
    "'; DROP VIEW datos; --",
    "x'; DROP TABLE datos; --",
    "\\'; DROP TABLE datos; --",
    "' OR '1'='1",
    "'||(SELECT count(*) FROM datos)||'",
    "%_\\%_\\",
    "línea 1\r\nlínea 2\n; SELECT 1",
    "日本語 ñandú 😀 \u202e",
    "'' ''",
    "/*",
    '"; DROP TABLE datos; --',
]
NOMBRES_RAROS = [
    'con "comillas"',
    "con 'simples'",
    "con espacios  y.puntos",
    "MAYÚSCULAS",
    "a;b--c",
    "`atrás` [corchetes]",
    "$1 ? :nombre",
    "日本",
    '"; DROP TABLE datos; --',
]


def _intacta(g: GestorDataset) -> None:
    """`datos` sigue igual y la conexión sigue bloqueada."""
    assert g._con is not None
    assert g.filas(0, 100, None, "asc", 0).total == 10
    assert leer(g, 0) == ESPERADO
    for sql in (
        "SELECT * FROM read_csv('x.csv')",
        "COPY datos TO 'x.csv'",
        "ATTACH 'x.db' AS x",
        "SET enable_external_access = true",
    ):
        with pytest.raises(duckdb.Error):
            g._con.execute(sql)


@pytest.mark.parametrize("malicioso", MALICIOSOS)
def test_un_valor_malicioso_no_sale_del_literal(abierto: GestorDataset, malicioso: str) -> None:
    abierto.agregar_paso(PasoFiltrar(columna="region", operador="igual", valor=malicioso))
    assert leer(abierto) == []  # ninguna región se llama así
    abierto.quitar_pasos()
    abierto.agregar_paso(PasoFiltrar(columna="region", operador="distinto", valor=malicioso))
    assert len(leer(abierto)) == 10  # distinto de un texto raro: todas, vacías incluidas
    abierto.quitar_pasos()
    abierto.agregar_paso(PasoFiltrar(columna="region", operador="contiene", valor=malicioso))
    esperado = [
        iso(f) for f in FILAS if f[1] is not None and malicioso.casefold() in f[1].casefold()
    ]
    assert leer(abierto) == esperado
    abierto.quitar_pasos()
    abierto.agregar_paso(PasoLimpiarNulos(columnas=["region"], accion="rellenar", valor=malicioso))
    assert [f[1] for f in leer(abierto)] == [malicioso if _vacio_py(f[1]) else f[1] for f in FILAS]
    abierto.quitar_pasos()
    _intacta(abierto)


@pytest.mark.parametrize("nombre", NOMBRES_RAROS)
def test_un_nombre_de_columna_raro_se_cita_bien(abierto: GestorDataset, nombre: str) -> None:
    abierto.agregar_paso(PasoRenombrar(columna="monto", nuevo_nombre=nombre))
    abierto.agregar_paso(PasoFiltrar(columna=nombre, operador="mayor", valor=99))
    abierto.agregar_paso(
        PasoColumnaCalculada(
            nombre=nombre + "2", izquierda=nombre, operador="suma", derecha_numero=1
        )
    )
    abierto.agregar_paso(
        PasoAgrupar(
            por=["region"], agregaciones=[AgregacionPaso(funcion="suma", columna=nombre + "2")]
        )
    )
    assert nombres(abierto.viaje(), 4) == ["region", f"suma_{nombre}2"]
    esperado = sum(f[2] + 1 for f in FILAS if f[2] is not None and f[2] > 99)
    assert sum(f[1] for f in leer(abierto)) == pytest.approx(esperado)
    abierto.quitar_pasos()
    _intacta(abierto)


def test_un_nombre_de_columna_inexistente_con_sql_no_se_ejecuta(abierto: GestorDataset) -> None:
    for columna in ('id"; DROP VIEW datos; --', "id; DROP TABLE datos", '" OR 1=1 --'):
        with pytest.raises(ParametroInvalido, match="No existe la columna"):
            abierto.agregar_paso(PasoFiltrar(columna=columna, operador="vacio"))
        with pytest.raises(ParametroInvalido, match="No existe la columna"):
            abierto.filas(0, 5, columna, "asc")
        with pytest.raises(ParametroInvalido, match="columna"):
            abierto.grafico("barras", columna, None, "conteo")
    _intacta(abierto)


# --- rendimiento ----------------------------------------------------------------------------


def test_tres_pasos_sobre_un_millon_de_filas_tardan_menos_de_2_segundos_cada_uno(
    gestor: GestorDataset, config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    ruta = config.carpetas[0] / "millon.parquet"
    con = duckdb.connect(":memory:")
    try:
        destino = str(ruta).replace("'", "''")
        con.execute(
            "COPY (SELECT i AS id, 'g' || (i % 1000) AS grupo, (i % 977) * 1.5 AS monto, "
            "CASE WHEN i % 13 = 0 THEN NULL ELSE i % 50 END AS cant FROM range(1000000) t(i)) "
            f"TO '{destino}' (FORMAT parquet)"
        )
    finally:
        con.close()
    gestor.abrir(ruta, None)
    pasos: list[Paso] = [
        PasoFiltrar(columna="monto", operador="mayor", valor=100),
        PasoColumnaCalculada(
            nombre="total", izquierda="monto", operador="multiplicacion", derecha_columna="cant"
        ),
        PasoAgrupar(
            por=["grupo"],
            agregaciones=[
                AgregacionPaso(funcion="suma", columna="total"),
                AgregacionPaso(funcion="conteo"),
            ],
        ),
    ]
    tiempos = []
    for paso in pasos:
        inicio = time.perf_counter()
        gestor.agregar_paso(paso)
        agregar = time.perf_counter() - inicio
        inicio = time.perf_counter()
        pagina = gestor.filas(0, 100, None, "asc")
        primera = time.perf_counter() - inicio
        tiempos.append((round(agregar, 3), round(primera, 3)))
        assert len(pagina.filas) == 100
        assert agregar < 2 and primera < 2
    with capsys.disabled():
        print("\n[rendimiento 1.000.000 de filas: (agregar, primera página) en segundos]", tiempos)
    # El resultado del último paso coincide con el cálculo en Python.
    esperado: dict[str, list[float]] = {}
    for i in range(1_000_000):
        monto = (i % 977) * 1.5
        cant = None if i % 13 == 0 else i % 50
        if monto > 100 and cant is not None:
            esperado.setdefault(f"g{i % 1000}", []).append(monto * cant)
    pagina = gestor.filas(0, 500, "grupo", "asc")
    for fila in pagina.filas:
        assert fila["suma_total"] == pytest.approx(sum(esperado[str(fila["grupo"])]))

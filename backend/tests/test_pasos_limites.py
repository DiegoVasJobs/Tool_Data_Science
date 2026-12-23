"""Pasos del viaje: tiempo máximo, uniones que multiplican filas, cortes y carreras (ADR 0005)."""

import dataclasses
import re
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest

from app.config import Config
from app.errores import ErrorUsuario, ParametroInvalido, SinDataset
from app.esquemas import InfoDataset, PasoFiltrar, PasoUnir, Perfil
from app.servicios import dataset as modulo_dataset
from app.servicios import pasos as modulo_pasos
from app.servicios.dataset import GestorDataset
from tests.datos import hacer_config


def _parquet(ruta: Path, consulta: str) -> Path:
    con = duckdb.connect(":memory:")
    try:
        destino = str(ruta).replace("'", "''")
        con.execute(f"COPY ({consulta}) TO '{destino}' (FORMAT parquet)")
    finally:
        con.close()
    return ruta


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def hacer_gestor() -> Iterator[Callable[..., GestorDataset]]:
    creados: list[GestorDataset] = []

    def hacer(config: Config, **cambios: Any) -> GestorDataset:
        g = GestorDataset(dataclasses.replace(config, **cambios))
        creados.append(g)
        return g

    yield hacer
    for g in creados:
        g.cerrar()


def _preparar(config: Config, lado: int) -> tuple[Path, str]:
    """Archivo base de `lado` filas con la misma clave y archivo a unir igual: lado² filas."""
    carpeta = config.carpetas[0]
    base = _parquet(carpeta / "base.parquet", f"SELECT i AS id, 1 AS k FROM range({lado}) t(i)")
    _parquet(carpeta / "mn.parquet", f"SELECT 1 AS k, i AS v FROM range({lado}) t(i)")
    _parquet(carpeta / "otro.parquet", "SELECT 1 AS x")
    return base, "0/mn.parquet"


def _relaciones(g: GestorDataset) -> tuple[list[str], list[str]]:
    assert g._con is not None
    vistas = g._con.execute("SELECT view_name FROM duckdb_views() WHERE NOT internal").fetchall()
    tablas = g._con.execute(
        "SELECT table_name FROM duckdb_tables() WHERE table_name <> 'datos'"
    ).fetchall()
    return sorted(str(v[0]) for v in vistas), sorted(str(t[0]) for t in tablas)


# --- S-3: tiempo máximo y uniones que multiplican las filas ---------------------------------


def test_una_union_muchos_a_muchos_se_rechaza_en_pocos_segundos(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    g = hacer_gestor(config, max_filas_union=1_000_000)
    base, archivo = _preparar(config, 30_000)  # 900 millones de filas
    g.abrir(base, None)
    inicio = time.perf_counter()
    with pytest.raises(ParametroInvalido) as error:
        g.agregar_paso(PasoUnir(archivo_id=archivo, columna_izquierda="k", columna_derecha="k"))
    assert time.perf_counter() - inicio < 20
    assert error.value.detalle == "La unión multiplica las filas: revise las columnas de unión."
    assert g.viaje().pasos == [] and _relaciones(g) == ([], [])
    # Después, la aplicación sigue respondiendo: se abre otro archivo y se consulta.
    assert g.abrir(config.carpetas[0] / "otro.parquet", None).filas == 1
    assert g.filas(0, 5, None, "asc").total == 1


def test_un_paso_que_tarda_mas_del_maximo_se_corta_con_un_error_claro(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    g = hacer_gestor(config, segundos_paso=1, max_filas_union=10**12)
    base, archivo = _preparar(config, 100_000)  # 10 mil millones de filas
    g.abrir(base, None)
    hilos = threading.active_count()
    inicio = time.perf_counter()
    with pytest.raises(ParametroInvalido) as error:
        g.agregar_paso(PasoUnir(archivo_id=archivo, columna_izquierda="k", columna_derecha="k"))
    assert time.perf_counter() - inicio < 30
    assert "tardó más de 1 segundo" in error.value.detalle
    assert threading.active_count() <= hilos  # el vigilante terminó (E-013)
    assert g.viaje().pasos == [] and _relaciones(g) == ([], [])
    assert g.abrir(config.carpetas[0] / "otro.parquet", None).filas == 1


@pytest.mark.parametrize("accion", ["abrir", "cerrar"])
def test_abrir_y_cerrar_interrumpen_un_paso_en_construccion(
    config: Config, hacer_gestor: Callable[..., GestorDataset], accion: str
) -> None:
    g = hacer_gestor(config, segundos_paso=300, max_filas_union=10**12)
    base, archivo = _preparar(config, 60_000)  # 3.600 millones de filas
    g.abrir(base, None)
    resultado: list[BaseException] = []

    def agregar() -> None:
        try:
            g.agregar_paso(PasoUnir(archivo_id=archivo, columna_izquierda="k", columna_derecha="k"))
        except BaseException as error:
            resultado.append(error)

    hilo = threading.Thread(target=agregar, daemon=True)
    hilo.start()
    try:
        limite = time.monotonic() + 10
        while g._construccion is None and time.monotonic() < limite:
            time.sleep(0.05)
        time.sleep(1.0)  # la unión ya está calculándose
        inicio = time.perf_counter()
        if accion == "abrir":
            g.abrir(config.carpetas[0] / "otro.parquet", None)
        else:
            g.cerrar()
        assert time.perf_counter() - inicio < 20
        hilo.join(timeout=20)
        assert not hilo.is_alive()
    finally:
        g.cerrar()  # corta lo que quede para no esperar a que termine (E-013)
        hilo.join(timeout=30)
    assert len(resultado) == 1 and isinstance(resultado[0], SinDataset)
    assert resultado[0].estado == 409 and "mientras se creaba el paso" in resultado[0].detalle
    assert threading.active_count() < 10


def test_despues_de_cortar_un_paso_abrir_y_consultar_funcionan(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    g = hacer_gestor(config, segundos_paso=1, max_filas_union=10**12)
    base, archivo = _preparar(config, 100_000)
    g.abrir(base, None)
    with pytest.raises(ParametroInvalido):
        g.agregar_paso(PasoUnir(archivo_id=archivo, columna_izquierda="k", columna_derecha="k"))
    # Un paso común, otra vez, en el mismo archivo abierto.
    g.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=10))
    assert g.perfil().filas == 99_989


# --- S-4: memoria y tamaño del archivo que se une -------------------------------------------


def _bytes(texto: str) -> float:
    numero, unidad = re.fullmatch(r"([0-9.]+)\s*([KMGT]?i?B)", texto.strip()).groups()  # type: ignore[union-attr]
    return float(numero) * 1024 ** ("B KiB MiB GiB TiB".split().index(unidad))


def test_la_conexion_de_la_union_usa_la_mitad_de_la_memoria(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    g = hacer_gestor(config)
    base, archivo = _preparar(config, 10)
    g.abrir(base, None)
    limites: list[str] = []
    real = modulo_pasos.abrir_conexion

    def espia(cfg: Config, *args: Any, **kwargs: Any) -> duckdb.DuckDBPyConnection:
        con = real(cfg, *args, **kwargs)
        limites.append(str(con.execute("SELECT current_setting('memory_limit')").fetchall()[0][0]))
        return con

    monkeypatch.setattr(modulo_pasos, "abrir_conexion", espia)
    g.agregar_paso(PasoUnir(archivo_id=archivo, columna_izquierda="id", columna_derecha="v"))
    assert g._con is not None
    principal = str(g._con.execute("SELECT current_setting('memory_limit')").fetchall()[0][0])
    assert len(limites) == 1
    assert abs(_bytes(limites[0]) * 2 - _bytes(principal)) / _bytes(principal) < 0.01


def test_un_archivo_a_unir_con_demasiadas_filas_se_rechaza(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    g = hacer_gestor(config, max_filas_archivo_union=100)
    base, archivo = _preparar(config, 500)
    g.abrir(base, None)
    with pytest.raises(ParametroInvalido) as error:
        g.agregar_paso(PasoUnir(archivo_id=archivo, columna_izquierda="id", columna_derecha="v"))
    assert "demasiadas filas" in error.value.detalle and "100" in error.value.detalle
    assert g.viaje().pasos == [] and _relaciones(g) == ([], [])


# --- S-1 y S-2: carreras al deshacer pasos --------------------------------------------------


def _con_dos_pasos(
    config: Config, hacer_gestor: Callable[..., GestorDataset], **cambios: Any
) -> GestorDataset:
    g = hacer_gestor(config, **cambios)
    _parquet(config.carpetas[0] / "t.parquet", "SELECT i AS id FROM range(1, 11) t(i)")
    g.abrir(config.carpetas[0] / "t.parquet", None)
    g.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=2))  # 8 filas
    g.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=4))  # 6 filas
    return g


def test_el_perfil_no_es_el_de_otro_paso_si_se_rehace_el_paso_a_mitad_de_camino(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    g = _con_dos_pasos(config, hacer_gestor)
    real = g._consulta
    hecho: list[bool] = []

    def con_cambio(paso: int | None = None, *args: Any, **kwargs: Any) -> Any:
        if not hecho:  # entre resolver el índice y consultar: se rehace el paso 2
            hecho.append(True)
            g.deshacer_paso()
            g.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=8))  # 2 filas
        return real(paso, *args, **kwargs)

    monkeypatch.setattr(g, "_consulta", con_cambio)
    with pytest.raises(SinDataset) as error:
        g.perfil(2)
    assert "Se quitó un paso" in error.value.detalle
    monkeypatch.undo()
    assert g.perfil(2).filas == 2  # el perfil guardado es el del paso nuevo


def test_si_una_consulta_no_termina_deshacer_da_409_y_no_borra_las_vistas(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    g = _con_dos_pasos(config, hacer_gestor)
    monkeypatch.setattr(modulo_dataset, "ESPERA_MAXIMA_CIERRE", 0.5)
    iniciado, liberar = threading.Event(), threading.Event()
    real = modulo_dataset.perfilar

    def sorda(cursor: duckdb.DuckDBPyConnection, info: InfoDataset, relacion: str) -> Perfil:
        iniciado.set()
        assert liberar.wait(timeout=30)  # no responde a la interrupción
        return real(cursor, info, relacion)

    monkeypatch.setattr(modulo_dataset, "perfilar", sorda)
    resultado: list[Any] = []
    hilo = threading.Thread(target=lambda: resultado.append(_intentar(g.perfil, 2)), daemon=True)
    hilo.start()
    try:
        assert iniciado.wait(timeout=10)
        with pytest.raises(ErrorUsuario) as error:
            g.deshacer_paso()
        assert error.value.estado == 409 and "Vuelva a intentarlo" in error.value.detalle
        # Nada se borró: los dos pasos y sus vistas siguen.
        assert [p.indice for p in g.viaje().pasos] == [1, 2]
        assert _relaciones(g) == (["paso_1", "paso_2"], [])
    finally:
        liberar.set()
        hilo.join(timeout=30)
    monkeypatch.undo()
    # Terminada la consulta, deshacer funciona y el paso 1 sigue consultable.
    assert [p.indice for p in g.deshacer_paso().pasos] == [1]
    assert _relaciones(g) == (["paso_1"], [])
    assert g.perfil(1).filas == 8


def _intentar(funcion: Callable[..., Any], *args: Any) -> Any:
    try:
        return funcion(*args)
    except BaseException as error:
        return error

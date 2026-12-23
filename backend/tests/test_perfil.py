"""Perfil de archivos grandes: consultas en paralelo, corte al abrir otro archivo y aproximados."""

import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import duckdb
import pytest

from app.config import RAIZ_REPO, Config
from app.errores import ErrorUsuario, SinDataset
from app.esquemas import InfoDataset, Perfil
from app.servicios import dataset as modulo_dataset
from app.servicios import perfil as modulo_perfil
from app.servicios.dataset import GestorDataset
from tests.datos import escribir_csv, hacer_config

PARQUET_10M = RAIZ_REPO / "spikes" / "01-motor-datos" / "archivos" / "datos_10000000.parquet"
# Dura unos 100 s si nadie la corta: sirve para simular un perfil largo y comprobar el corte.
CONSULTA_LARGA = "SELECT sum(i) FROM range(100000000000) t(i)"


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def gestor(config: Config) -> Iterator[GestorDataset]:
    g = GestorDataset(config)
    yield g
    g.cerrar()


def _csv(config: Config, nombre: str, filas: int = 100) -> Path:
    return escribir_csv({"id": list(range(filas)), "v": [1] * filas}, config.carpetas[0] / nombre)


def _perfil_lento(
    monkeypatch: pytest.MonkeyPatch, iniciado: threading.Event, calculos: list[int] | None = None
) -> None:
    """Reemplaza `perfilar` por una versión que tarda mucho en una consulta interrumpible."""
    real = modulo_dataset.perfilar

    def lento(cursor: duckdb.DuckDBPyConnection, info: InfoDataset) -> Perfil:
        if calculos is not None:
            calculos.append(1)
        iniciado.set()
        cursor.execute(CONSULTA_LARGA).fetchall()
        return real(cursor, info)

    monkeypatch.setattr(modulo_dataset, "perfilar", lento)


# --- concurrencia --------------------------------------------------------------------------


def test_filas_y_grafico_responden_mientras_el_perfil_esta_en_curso(
    gestor: GestorDataset, config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    gestor.abrir(_csv(config, "a.csv"), None)
    iniciado = threading.Event()
    _perfil_lento(monkeypatch, iniciado)
    with ThreadPoolExecutor(max_workers=1) as pool:
        futuro = pool.submit(gestor.perfil)
        assert iniciado.wait(timeout=10)
        try:
            inicio = time.perf_counter()
            assert len(gestor.filas(0, 5, "id", "desc").filas) == 5
            assert gestor.grafico("barras", "id", None, "conteo").puntos
            assert gestor.info().filas == 100
            # Margen amplio para un CI cargado: lo que importa es que no esperó al perfil (~100 s).
            assert time.perf_counter() - inicio < 2
            assert not futuro.done()
        finally:
            gestor.cerrar()  # corta el perfil; sin esto, la prueba esperaría a que termine
        with pytest.raises(SinDataset):
            futuro.result(timeout=30)


def test_abrir_otro_archivo_corta_el_perfil_con_un_error_claro_y_limpia_lo_temporal(
    gestor: GestorDataset, config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    gestor.abrir(_csv(config, "a.csv", filas=100), None)
    iniciado = threading.Event()
    _perfil_lento(monkeypatch, iniciado)
    with ThreadPoolExecutor(max_workers=1) as pool:
        futuro = pool.submit(gestor.perfil)
        assert iniciado.wait(timeout=10)
        inicio = time.perf_counter()
        info = gestor.abrir(_csv(config, "b.csv", filas=300), None)
        assert time.perf_counter() - inicio < 10
        error = futuro.exception(timeout=30)
    assert isinstance(error, ErrorUsuario)
    assert info.filas == 300
    assert gestor.filas(0, 5, None, "asc").total == 300
    gestor.cerrar()
    assert list(config.carpeta_temporal.iterdir()) == []


def test_un_perfil_cortado_no_queda_en_la_cache_del_archivo_nuevo(
    gestor: GestorDataset, config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    gestor.abrir(_csv(config, "a.csv", filas=100), None)
    iniciado = threading.Event()
    _perfil_lento(monkeypatch, iniciado)
    with ThreadPoolExecutor(max_workers=1) as pool:
        futuro = pool.submit(gestor.perfil)
        assert iniciado.wait(timeout=10)
        gestor.abrir(_csv(config, "b.csv", filas=300), None)
        assert isinstance(futuro.exception(timeout=30), ErrorUsuario)
    monkeypatch.undo()
    assert gestor.perfil().filas == 300


def test_dos_pedidos_de_perfil_juntos_calculan_una_sola_vez(
    gestor: GestorDataset, config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    gestor.abrir(_csv(config, "a.csv"), None)
    calculos: list[int] = []
    real = modulo_dataset.perfilar

    def con_pausa(*args: Any, **kwargs: Any) -> Perfil:
        calculos.append(1)
        time.sleep(0.5)  # da tiempo a que el segundo pedido llegue mientras se calcula
        return real(*args, **kwargs)

    monkeypatch.setattr(modulo_dataset, "perfilar", con_pausa)
    with ThreadPoolExecutor(max_workers=4) as pool:
        resultados = [f.result(timeout=30) for f in [pool.submit(gestor.perfil) for _ in range(4)]]
    assert len(calculos) == 1
    assert all(r is resultados[0] for r in resultados)


def test_cerrar_con_consultas_en_curso_no_deja_errores_de_duckdb(
    gestor: GestorDataset, config: Config
) -> None:
    gestor.abrir(_csv(config, "a.csv", filas=2000), None)
    errores: list[BaseException] = []
    fin = threading.Event()

    def consultar() -> None:
        while not fin.is_set():
            try:
                gestor.filas(0, 50, "id", "desc")
                gestor.grafico("barras", "id", None, "conteo")
            except SinDataset:
                pass
            except BaseException as error:
                errores.append(error)
                return

    with ThreadPoolExecutor(max_workers=4) as pool:
        futuros = [pool.submit(consultar) for _ in range(4)]
        for i in range(15):
            gestor.abrir(_csv(config, f"n{i % 2}.csv", filas=2000 + i % 2), None)
            if i % 5 == 4:
                gestor.cerrar()
        fin.set()
        for f in futuros:
            f.result(timeout=30)
    assert errores == []


@pytest.mark.skipif(not PARQUET_10M.exists(), reason="falta el parquet de 10 millones del spike 01")
def test_con_diez_millones_una_pagina_responde_en_menos_de_medio_segundo_durante_el_perfil(
    tmp_path: Path,
) -> None:
    gestor = GestorDataset(hacer_config(tmp_path))
    try:
        gestor.abrir(PARQUET_10M, None)
        with ThreadPoolExecutor(max_workers=1) as pool:
            futuro = pool.submit(gestor.perfil)
            time.sleep(0.05)  # el perfil ya está en curso
            inicio = time.perf_counter()
            pagina = gestor.filas(desde=0, cantidad=100, orden=None, direccion="asc")
            segundos = time.perf_counter() - inicio
            en_curso = not futuro.done()
            perfil = futuro.result(timeout=60)
        print(f"filas durante el perfil: {segundos:.3f} s (perfil en curso: {en_curso})")
        assert len(pagina.filas) == 100
        assert en_curso, "el perfil terminó antes de la medición; la prueba no concluye nada"
        assert segundos < 0.5
        assert perfil.filas == 10_000_000
    finally:
        gestor.cerrar()


# --- aproximados ---------------------------------------------------------------------------


def _parquet_sesgado(carpeta: Path, filas: int) -> Path:
    """Texto con 10 valores frecuentes (30 000 cada uno en 1,2 M), 5 000 medianos y únicos."""
    ruta = carpeta / "grande.parquet"
    con = duckdb.connect()
    con.execute(
        f"""COPY (SELECT i AS id,
            CASE i % 4 WHEN 0 THEN 'u' || i
                       WHEN 1 THEN 'g' || ((i // 4) % 10)
                       WHEN 2 THEN 'm' || ((i // 4) % 5000)
                       ELSE NULL END AS texto,
            i % 2 = 0 AS activo
            FROM range({filas}) t(i)) TO '{ruta.as_posix()}' (FORMAT parquet)"""
    )
    con.close()
    return ruta


def test_con_mas_de_un_millon_de_filas_unicos_y_frecuentes_son_aproximados(
    gestor: GestorDataset, config: Config
) -> None:
    ruta = _parquet_sesgado(config.carpetas[0], 1_200_000)
    gestor.abrir(ruta, None)
    perfil = {c.nombre: c for c in gestor.perfil().columnas}
    texto = perfil["texto"]
    assert texto.unicos_aproximado is True and texto.frecuentes_aproximado is True
    real = 300_000 + 10 + 5_000
    assert abs(texto.unicos - real) / real < 0.05
    assert perfil["id"].unicos_aproximado is True
    assert abs(perfil["id"].unicos - 1_200_000) / 1_200_000 < 0.05
    # Booleano: 2 valores, se deja el método exacto.
    assert perfil["activo"].frecuentes_aproximado is False
    assert perfil["activo"].unicos == 2
    # Los conteos de los 10 frecuentes son exactos y coinciden con un conteo independiente.
    assert texto.frecuentes is not None and len(texto.frecuentes) == 10
    con = duckdb.connect()
    for f in texto.frecuentes:
        exacto = con.execute(
            "SELECT count(*) FROM read_parquet(?) WHERE texto = ?", [str(ruta), f.valor]
        ).fetchall()[0][0]
        assert f.conteo == exacto == 30_000
    assert [f.valor for f in texto.frecuentes] == [f"g{n}" for n in range(10)]
    con.close()


def test_hasta_el_umbral_todo_es_exacto(
    gestor: GestorDataset, config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    ruta = _parquet_sesgado(config.carpetas[0], 2000)
    monkeypatch.setattr(modulo_perfil, "UMBRAL_APROXIMADO", 2000)  # justo en el umbral
    gestor.abrir(ruta, None)
    for c in gestor.perfil().columnas:
        assert c.unicos_aproximado is False and c.frecuentes_aproximado is False
    monkeypatch.setattr(modulo_perfil, "UMBRAL_APROXIMADO", 1999)
    gestor.abrir(ruta, None)
    texto = {c.nombre: c for c in gestor.perfil().columnas}["texto"]
    assert texto.unicos_aproximado is True and texto.frecuentes_aproximado is True


def test_una_consulta_que_termina_despues_de_un_cierre_no_entrega_datos(
    gestor: GestorDataset, config: Config
) -> None:
    gestor.abrir(_csv(config, "a.csv"), None)
    # Simula el caso en que la interrupción llega antes de que la consulta empiece y la consulta
    # termina igual: la generación cambió mientras corría, así que su resultado no se entrega.
    with pytest.raises(SinDataset, match="se cerró o se abrió otro"):
        with gestor._consulta() as (cursor, _info, _generacion):
            cursor.execute("SELECT count(*) FROM datos").fetchall()
            with gestor._estado:
                gestor._generacion += 1

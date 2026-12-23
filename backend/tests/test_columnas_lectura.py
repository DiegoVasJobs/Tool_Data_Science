"""Leer las columnas de un archivo sin abrirlo: muestra de un Excel, tiempo máximo y espera
acotada de la conexión desechable (N-1, N-6 y N-7 de la re-auditoría)."""

import dataclasses
import datetime
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest

from app.conectores import base_archivo, cargar, excel
from app.config import Config
from app.errores import Ocupado, ParametroInvalido
from app.esquemas import PasoUnir
from app.motor.corte import Corte, CorteSolicitado
from app.servicios.dataset import GestorDataset
from tests.datos import (
    escribir_csv,
    escribir_sqlite,
    escribir_xlsx,
    hacer_config,
    tabla_ficticia,
    xlsx_con_filas,
)

LENTA = "SELECT sum(i * i) FROM range(100000000000) t(i)"  # no termina en minutos


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def gestor(config: Config) -> Iterator[GestorDataset]:
    g = GestorDataset(config)
    yield g
    g.cerrar()


# --- N-1: un Excel se describe con una muestra, no con la hoja entera ---------------------------


def test_las_columnas_de_un_excel_se_leen_de_una_muestra_de_filas(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    ruta = xlsx_con_filas(
        config.carpetas[0] / "g.xlsx",
        ["id", "n"],
        [[i, i] for i in range(1, 300)] + [[300, "texto tarde"]],
    )
    leidas: list[int] = []
    real = excel._estadisticas

    def espia(con: duckdb.DuckDBPyConnection, nombres: list[str]) -> Any:
        leidas.append(int(con.execute("SELECT count(*) FROM crudo").fetchall()[0][0]))
        return real(con, nombres)

    monkeypatch.setattr(excel, "_estadisticas", espia)
    monkeypatch.setattr(excel, "FILAS_MUESTRA", 100)
    columnas = cargar.columnas(ruta, None, config)
    assert leidas == [100]  # no se cargó la hoja entera
    assert [(c.nombre, c.tipo) for c in columnas] == [("id", "entero"), ("n", "entero")]


def test_con_la_hoja_completa_el_tipo_de_la_muestra_puede_diferir_y_se_documenta(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un texto después de la muestra no se ve en la vista previa: al abrir el archivo, la columna
    es de texto. Quien decide con los tipos reales es la unión, al copiar el archivo."""
    ruta = xlsx_con_filas(
        config.carpetas[0] / "g.xlsx",
        ["id", "n"],
        [[i, i] for i in range(1, 300)] + [[300, "texto tarde"]],
    )
    monkeypatch.setattr(excel, "FILAS_MUESTRA", 100)
    previa = {c.nombre: c.tipo for c in cargar.columnas(ruta, None, config)}
    g = GestorDataset(config)
    try:
        real = {c.nombre: c.tipo for c in g.abrir(ruta, None).columnas}
    finally:
        g.cerrar()
    assert previa["n"] == "entero" and real["n"] == "texto"
    assert previa["id"] == real["id"]


def test_la_union_valida_con_los_tipos_reales_aunque_la_vista_previa_diga_otra_cosa(
    config: Config, gestor: GestorDataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    carpeta = config.carpetas[0]
    xlsx_con_filas(carpeta / "dim.xlsx", ["k", "v"], [[i, i] for i in range(1, 60)] + [[60, "x"]])
    xlsx_con_filas(carpeta / "base.xlsx", ["id", "k"], [[i, i] for i in range(1, 10)])
    monkeypatch.setattr(excel, "FILAS_MUESTRA", 20)
    previa = {c.nombre: c.tipo for c in cargar.columnas(carpeta / "dim.xlsx", None, config)}
    assert previa["v"] == "entero"
    gestor.abrir(carpeta / "base.xlsx", None)
    # La columna `v` es de texto en el archivo real: unir `k` con `v` falla con los tipos reales.
    with pytest.raises(ParametroInvalido) as error:
        gestor.agregar_paso(
            PasoUnir(archivo_id="0/dim.xlsx", columna_izquierda="k", columna_derecha="v")
        )
    assert "(entero)" in error.value.detalle and "(texto)" in error.value.detalle
    assert gestor.viaje().pasos == []


def test_una_fecha_de_excel_se_informa_como_fecha_en_la_vista_previa(config: Config) -> None:
    ruta = xlsx_con_filas(
        config.carpetas[0] / "f.xlsx",
        ["f", "b", "n"],
        [[datetime.date(2020, 1, i), i % 2 == 0, i] for i in range(1, 20)],
    )
    previa = {c.nombre: c.tipo for c in cargar.columnas(ruta, None, config)}
    g = GestorDataset(config)
    try:
        real = {c.nombre: c.tipo for c in g.abrir(ruta, None).columnas}
    finally:
        g.cerrar()
    assert previa == real == {"f": "fecha", "b": "booleano", "n": "entero"}


# --- N-1 y N-7: tiempo máximo (también el de la lectura del zip) ---------------------------------


def test_leer_las_columnas_tiene_tiempo_maximo_y_libera_la_conexion(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    ruta = escribir_xlsx(tabla_ficticia(20), config.carpetas[0] / "a.xlsx")
    config = dataclasses.replace(config, segundos_columnas=1)

    def lenta(con: duckdb.DuckDBPyConnection, nombres: list[str]) -> Any:
        con.execute(LENTA)

    monkeypatch.setattr(excel, "_estadisticas", lenta)
    hilos = threading.active_count()
    with pytest.raises(ParametroInvalido) as error:
        cargar.columnas(ruta, None, config)
    assert error.value.detalle.startswith("Leer las columnas tardó más de 1 segundo")
    assert threading.active_count() <= hilos  # el vigilante terminó (E-013)
    monkeypatch.undo()
    # El semáforo se liberó: otra lectura funciona de inmediato.
    assert cargar.columnas(ruta, None, config)[0].nombre == "id"


def test_la_lectura_del_zip_se_corta_si_se_pide(config: Config) -> None:
    ruta = escribir_xlsx(tabla_ficticia(20), config.carpetas[0] / "a.xlsx")
    corte = Corte()
    corte.cancelar()
    with pytest.raises(CorteSolicitado):
        excel._comprobar_tamano(ruta, 2 * 1024**3, corte)
    corte = Corte()
    corte.vencida = True
    with pytest.raises(CorteSolicitado):
        excel.hojas(ruta, 2 * 1024**3, corte)
    excel._comprobar_tamano(ruta, 2 * 1024**3, Corte())  # sin corte, pasa


def test_el_tiempo_maximo_de_un_paso_tambien_corta_la_lectura_del_zip(
    config: Config, gestor: GestorDataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    carpeta = config.carpetas[0]
    escribir_xlsx(tabla_ficticia(20), carpeta / "dim.xlsx")
    escribir_csv(tabla_ficticia(20), carpeta / "base.csv")
    gestor.abrir(carpeta / "base.csv", None)
    real = excel._comprobar_tamano

    def vencida_antes(ruta: Path, maximo: int, corte: Corte | None = None) -> None:
        assert corte is not None  # la unión le pasa el corte del paso
        corte.vencida = True
        real(ruta, maximo, corte)

    monkeypatch.setattr(excel, "_comprobar_tamano", vencida_antes)
    with pytest.raises(ParametroInvalido) as error:
        gestor.agregar_paso(
            PasoUnir(archivo_id="0/dim.xlsx", columna_izquierda="id", columna_derecha="id")
        )
    assert "tardó más de" in error.value.detalle
    assert gestor.viaje().pasos == []


# --- N-1: la espera de la conexión desechable es acotada ----------------------------------------


@pytest.mark.parametrize("lectura", ["columnas", "tablas"])
def test_si_la_conexion_desechable_esta_ocupada_se_responde_con_un_error_claro(
    config: Config, monkeypatch: pytest.MonkeyPatch, lectura: str
) -> None:
    escribir_csv(tabla_ficticia(20), config.carpetas[0] / "a.csv")
    escribir_sqlite(tabla_ficticia(20), config.carpetas[0] / "b.sqlite")
    monkeypatch.setattr(base_archivo, "ESPERA_DESECHABLE", 0.2)
    assert base_archivo._DESECHABLES.acquire(timeout=5)  # otra lectura en curso
    try:
        with pytest.raises(Ocupado) as error:
            if lectura == "columnas":
                cargar.columnas(config.carpetas[0] / "b.sqlite", None, config)
            else:
                cargar.tablas(config.carpetas[0] / "b.sqlite", config)
        assert error.value.estado == 429
        assert error.value.detalle == "Hay otra lectura en curso; intente de nuevo en un momento."
    finally:
        base_archivo._DESECHABLES.release()
    assert cargar.columnas(config.carpetas[0] / "b.sqlite", None, config)


# --- N-6 y N-7: la conexión desechable de una unión ---------------------------------------------


def test_la_conexion_desechable_de_una_union_esta_registrada_y_usa_la_mitad_de_la_memoria(
    config: Config, gestor: GestorDataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    carpeta = config.carpetas[0]
    escribir_sqlite(tabla_ficticia(30), carpeta / "dim.sqlite")
    escribir_csv(tabla_ficticia(30), carpeta / "base.csv")
    gestor.abrir(carpeta / "base.csv", None)
    fracciones: list[float] = []
    abiertas: list[duckdb.DuckDBPyConnection] = []
    registradas: list[duckdb.DuckDBPyConnection] = []
    real_abrir = base_archivo.abrir_conexion
    real_registrar = Corte.registrar

    def espia_abrir(cfg: Config, fraccion_memoria: float = 1.0) -> duckdb.DuckDBPyConnection:
        con = real_abrir(cfg, fraccion_memoria=fraccion_memoria)
        fracciones.append(fraccion_memoria)
        abiertas.append(con)
        return con

    def espia_registrar(self: Corte, con: duckdb.DuckDBPyConnection) -> Any:
        registradas.append(con)
        return real_registrar(self, con)

    monkeypatch.setattr(base_archivo, "abrir_conexion", espia_abrir)
    monkeypatch.setattr(Corte, "registrar", espia_registrar)
    gestor.agregar_paso(
        PasoUnir(archivo_id="0/dim.sqlite", columna_izquierda="id", columna_derecha="id")
    )
    assert fracciones == [0.5]  # N-6: la mitad, igual que la conexión de la unión
    assert len(abiertas) == 1 and any(c is abiertas[0] for c in registradas)  # N-7


def test_las_demas_lecturas_de_la_conexion_desechable_usan_la_memoria_completa(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    escribir_sqlite(tabla_ficticia(10), config.carpetas[0] / "b.sqlite")
    fracciones: list[float] = []
    real_abrir = base_archivo.abrir_conexion

    def espia(cfg: Config, fraccion_memoria: float = 1.0) -> duckdb.DuckDBPyConnection:
        fracciones.append(fraccion_memoria)
        return real_abrir(cfg, fraccion_memoria=fraccion_memoria)

    monkeypatch.setattr(base_archivo, "abrir_conexion", espia)
    cargar.tablas(config.carpetas[0] / "b.sqlite", config)
    assert fracciones == [1.0]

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
from app.errores import ArchivoInvalido, ErrorUsuario, ParametroInvalido, SinDataset
from app.esquemas import InfoDataset, PasoFiltrar, PasoUnir, Perfil
from app.motor.corte import Corte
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


def _esperar(condicion: Callable[[], bool], segundos: float = 30.0) -> None:
    """Espera a que se cumpla una condición de estado (no un tiempo fijo). El límite solo evita
    que una prueba que falla quede esperando para siempre."""
    limite = time.monotonic() + segundos
    while not condicion():
        assert time.monotonic() < limite, "la condición no se cumplió"
        time.sleep(0.01)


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
    # Sin medir segundos: si el tope no cortara la cuenta, el error sería el del tiempo máximo.
    with pytest.raises(ParametroInvalido) as error:
        g.agregar_paso(PasoUnir(archivo_id=archivo, columna_izquierda="k", columna_derecha="k"))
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
    with pytest.raises(ParametroInvalido) as error:
        g.agregar_paso(PasoUnir(archivo_id=archivo, columna_izquierda="k", columna_derecha="k"))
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

    hilos = threading.active_count()
    hilo = threading.Thread(target=agregar, daemon=True)
    hilo.start()
    try:
        # El paso ya tiene el candado y está publicado. No hace falta esperar a que la consulta
        # empiece: la interrupción se repite hasta que termina (E-025).
        _esperar(lambda: g._corte_del_paso is not None)
        if accion == "abrir":
            g.abrir(config.carpetas[0] / "otro.parquet", None)
        else:
            g.cerrar()
        hilo.join(timeout=30)
        assert not hilo.is_alive()
    finally:
        g.cerrar()  # corta lo que quede para no esperar a que termine (E-013)
        hilo.join(timeout=30)
    assert len(resultado) == 1 and isinstance(resultado[0], SinDataset)
    assert resultado[0].estado == 409 and "mientras se creaba el paso" in resultado[0].detalle
    assert threading.active_count() <= hilos  # no quedan hilos de más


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


# --- S-3 (2.ª revisión): un error que no es la interrupción no se muestra como tiempo agotado --


@pytest.mark.parametrize(
    ("error", "frase"),
    [
        (duckdb.OutOfMemoryException("secreto interno"), "No alcanzó la memoria"),
        (duckdb.IOException("secreto interno"), "disco"),
        (duckdb.BinderException("secreto interno"), "No se pudo aplicar el paso"),
    ],
)
def test_un_error_distinto_de_la_interrupcion_no_se_muestra_como_tiempo_agotado(
    config: Config,
    hacer_gestor: Callable[..., GestorDataset],
    monkeypatch: pytest.MonkeyPatch,
    error: duckdb.Error,
    frase: str,
) -> None:
    g = _con_dos_pasos(config, hacer_gestor)

    def falla_con_el_tiempo_ya_vencido(*args: Any, **kwargs: Any) -> Any:
        corte = args[-1]
        assert isinstance(corte, Corte)
        corte.vencida = True  # el tiempo se acabó, pero el paso falló por otra causa
        raise error

    monkeypatch.setattr(g, "_crear_paso", falla_con_el_tiempo_ya_vencido)
    with pytest.raises(ParametroInvalido) as visto:
        g.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=1))
    assert frase in visto.value.detalle
    assert "tardó más" not in visto.value.detalle and "secreto" not in visto.value.detalle


def test_un_error_que_no_es_de_duckdb_no_se_traduce_aunque_el_tiempo_haya_vencido(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    g = _con_dos_pasos(config, hacer_gestor)

    def falla(*args: Any, **kwargs: Any) -> Any:
        args[-1].vencida = True
        raise RuntimeError("error de programación")

    monkeypatch.setattr(g, "_crear_paso", falla)
    with pytest.raises(RuntimeError):
        g.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=1))
    assert _relaciones(g) == (["paso_1", "paso_2"], [])


# --- S-4 (2.ª revisión): mientras se quita un paso, los pedidos reciben 409, no «no existe» -----


def _perfil_sordo(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[threading.Event, threading.Event]:
    """Hace que el perfil no responda a la interrupción hasta que se libere. Devuelve (iniciado,
    liberar)."""
    iniciado, liberar = threading.Event(), threading.Event()
    real = modulo_dataset.perfilar

    def sorda(cursor: duckdb.DuckDBPyConnection, info: InfoDataset, relacion: str) -> Perfil:
        iniciado.set()
        assert liberar.wait(timeout=60)
        return real(cursor, info, relacion)

    monkeypatch.setattr(modulo_dataset, "perfilar", sorda)
    return iniciado, liberar


@pytest.mark.parametrize("accion", ["deshacer", "quitar"])
def test_mientras_se_quita_un_paso_los_otros_pedidos_reciben_409(
    config: Config,
    hacer_gestor: Callable[..., GestorDataset],
    monkeypatch: pytest.MonkeyPatch,
    accion: str,
) -> None:
    g = _con_dos_pasos(config, hacer_gestor)
    iniciado, liberar = _perfil_sordo(monkeypatch)
    consulta = threading.Thread(target=lambda: _intentar(g.perfil, 2), daemon=True)
    consulta.start()
    resultado: list[Any] = []
    quitar = g.deshacer_paso if accion == "deshacer" else g.quitar_pasos
    hilo = threading.Thread(target=lambda: resultado.append(_intentar(quitar)), daemon=True)
    try:
        assert iniciado.wait(timeout=30)
        hilo.start()
        _esperar(lambda: g._quitando is not None)
        # Los pasos siguen en el viaje hasta que se confirma el borrado.
        assert [p.indice for p in g.viaje().pasos] == [1, 2]
        for pedido in (
            lambda: g.filas(0, 5, None, "asc", 2),
            lambda: g.filas(0, 5, None, "asc"),  # el último
            lambda: g.perfil(2),
            lambda: g.grafico("barras", "id", None, "conteo", 2),
        ):
            error = _intentar(pedido)
            assert isinstance(error, SinDataset), error
            assert error.estado == 409 and "quitando" in error.detalle
        if accion == "deshacer":
            assert g.filas(0, 5, None, "asc", 1).total == 8  # el paso 1 se sigue pudiendo leer
    finally:
        liberar.set()
        hilo.join(timeout=30)
        consulta.join(timeout=30)
    assert not isinstance(resultado[0], BaseException), resultado
    assert g._quitando is None
    esperados = [1] if accion == "deshacer" else []
    assert [p.indice for p in g.viaje().pasos] == esperados
    # Con el paso ya quitado, pedirlo es un 422 de «no existe».
    error = _intentar(g.filas, 0, 5, None, "asc", 2)
    assert isinstance(error, ParametroInvalido)


def test_si_no_se_puede_quitar_el_paso_queda_consultable_de_nuevo(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    g = _con_dos_pasos(config, hacer_gestor)
    monkeypatch.setattr(modulo_dataset, "ESPERA_MAXIMA_CIERRE", 0.3)
    iniciado, liberar = _perfil_sordo(monkeypatch)
    consulta = threading.Thread(target=lambda: _intentar(g.perfil, 2), daemon=True)
    consulta.start()
    try:
        assert iniciado.wait(timeout=30)
        with pytest.raises(SinDataset) as error:
            g.deshacer_paso()
        assert error.value.estado == 409
        assert g._quitando is None
        assert g.filas(0, 5, None, "asc", 2).total == 6  # el paso 2 sigue ahí
    finally:
        liberar.set()
        consulta.join(timeout=30)


# --- N-1 (2.ª revisión): deshacer y quitar cortan un paso que se está creando -------------------


@pytest.mark.parametrize("accion", ["deshacer", "quitar"])
def test_deshacer_y_quitar_cortan_un_paso_en_construccion(
    config: Config, hacer_gestor: Callable[..., GestorDataset], accion: str
) -> None:
    g = hacer_gestor(config, segundos_paso=300, max_filas_union=10**12)
    base, archivo = _preparar(config, 60_000)  # 3.600 millones de filas
    g.abrir(base, None)
    g.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=1))
    creando: list[Any] = []
    quitando: list[Any] = []
    union = PasoUnir(archivo_id=archivo, columna_izquierda="k", columna_derecha="k")
    hilo_paso = threading.Thread(target=lambda: creando.append(_intentar(g.agregar_paso, union)))
    quitar = g.deshacer_paso if accion == "deshacer" else g.quitar_pasos
    hilo_quitar = threading.Thread(target=lambda: quitando.append(_intentar(quitar)))
    hilo_paso.daemon = hilo_quitar.daemon = True
    hilo_paso.start()
    try:
        _esperar(lambda: g._corte_del_paso is not None)
        hilo_quitar.start()
        hilo_quitar.join(timeout=30)
        assert not hilo_quitar.is_alive(), "quitar esperó a que terminara el paso en creación"
        hilo_paso.join(timeout=30)
        assert not hilo_paso.is_alive()
    finally:
        g.cerrar()  # corta lo que quede para no esperar a que termine (E-013)
        hilo_paso.join(timeout=30)
    assert len(creando) == 1 and isinstance(creando[0], SinDataset)
    assert creando[0].estado == 409 and "Se quitaron pasos" in creando[0].detalle
    assert len(quitando) == 1 and not isinstance(quitando[0], BaseException), quitando


# --- N-5: tiempo máximo de las consultas de lectura --------------------------------------------

LENTA = "SELECT sum(i * i) FROM range(100000000000) t(i)"  # no termina en minutos


def test_una_consulta_de_lectura_que_tarda_mas_del_maximo_se_corta_con_un_error_claro(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    g = _con_dos_pasos(config, hacer_gestor, segundos_consulta=1)
    hilos = threading.active_count()
    with pytest.raises(ParametroInvalido) as error, g._consulta(2) as (cursor, *_):
        cursor.execute(LENTA)
    assert error.value.detalle.startswith("La consulta tardó más de 1 segundo")
    assert threading.active_count() <= hilos  # el vigilante terminó (E-013)
    assert g._cursores == {}
    # La aplicación sigue respondiendo con la misma conexión.
    assert g.filas(0, 5, None, "asc", 2).total == 6


@pytest.mark.parametrize("lectura", ["perfil", "grafico"])
def test_el_perfil_y_el_grafico_tienen_tiempo_maximo(
    config: Config,
    hacer_gestor: Callable[..., GestorDataset],
    monkeypatch: pytest.MonkeyPatch,
    lectura: str,
) -> None:
    g = _con_dos_pasos(config, hacer_gestor, segundos_consulta=1)

    def lenta(cursor: duckdb.DuckDBPyConnection, *args: Any) -> Any:
        cursor.execute(LENTA)

    monkeypatch.setattr(modulo_dataset, "perfilar", lenta)
    monkeypatch.setattr(modulo_dataset, "graficar", lenta)
    with pytest.raises(ParametroInvalido) as error:
        if lectura == "perfil":
            g.perfil(2)
        else:
            g.grafico("barras", "id", None, "conteo", 2)
    assert "La consulta tardó más de 1 segundo" in error.value.detalle
    # Un perfil que venció no queda guardado como si estuviera calculado.
    monkeypatch.undo()
    assert g.perfil(2).filas == 6


def test_una_pagina_lejana_despues_de_una_union_grande_se_corta(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    """El caso medido: una página a la mitad de una unión grande ordena todas las filas."""
    g = hacer_gestor(config, segundos_consulta=1, max_filas_union=10**9)
    base, archivo = _preparar(config, 6_000)  # 36 millones de filas
    g.abrir(base, None)
    g.agregar_paso(PasoUnir(archivo_id=archivo, columna_izquierda="k", columna_derecha="k"))
    with pytest.raises(ParametroInvalido) as error:
        g.filas(18_000_000, 50, None, "asc")
    assert "La consulta tardó más de 1 segundo" in error.value.detalle
    assert g.filas(0, 5, "id", "asc", 0).total == 6_000  # el origen responde


def test_un_error_normal_de_consulta_no_se_confunde_con_el_tiempo_maximo(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    g = _con_dos_pasos(config, hacer_gestor, segundos_consulta=30)
    with pytest.raises(ArchivoInvalido) as error, g._consulta(2) as (cursor, *_):
        cursor.execute("SELECT * FROM tabla_que_no_existe")
    assert "tardó" not in error.value.detalle


def _intentar(funcion: Callable[..., Any], *args: Any) -> Any:
    try:
        return funcion(*args)
    except BaseException as error:
        return error

"""Cancelar los pedidos de filas, perfil y gráfico: el servidor corta la consulta de DuckDB.

Las consultas lentas se simulan con `LENTA` (no termina en minutos) y se esperan eventos, no
tiempo (E-037).
"""

import asyncio
import dataclasses
import threading
import time
import types
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

import duckdb
import pytest

from app.api import dataset as ruta_dataset
from app.api import pasos as ruta_pasos
from app.config import Config
from app.errores import Cancelada, ParametroInvalido
from app.esquemas import PasoFiltrar, PasoSQL
from app.motor.corte import Corte
from app.servicios import dataset as modulo_dataset
from app.servicios.dataset import GestorDataset
from tests.datos import escribir_csv, hacer_config

LENTA = "SELECT sum(i * i) FROM range(100000000000) t(i)"  # no termina en minutos
TABLA: dict[str, list[Any]] = {
    "id": [1, 2, 3, 4],
    "region": ["norte", "sur", "norte", None],
    "monto": [1.5, 2.25, None, 10.0],
}
LIMITE = 30  # segundos máximos de espera de un evento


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


def _abrir(config: Config, hacer_gestor: Callable[..., GestorDataset], **cambios: Any) -> Any:
    g = hacer_gestor(config, **cambios)
    escribir_csv(TABLA, config.carpetas[0] / "t.csv")
    g.abrir(config.carpetas[0] / "t.csv", None)
    return g


def _lenta(
    monkeypatch: pytest.MonkeyPatch, nombre: str, primera_vez: bool = False
) -> threading.Event:
    """Reemplaza `perfilar` o `graficar` por una consulta que no termina sola. Devuelve el aviso de
    que empezó. Con `primera_vez`, solo la primera llamada es lenta; las demás son las reales."""
    dentro = threading.Event()
    real = getattr(modulo_dataset, nombre)
    llamadas: list[int] = []

    def lenta(cursor: duckdb.DuckDBPyConnection, *args: Any, **kwargs: Any) -> Any:
        llamadas.append(1)
        if primera_vez and len(llamadas) > 1:
            return real(cursor, *args, **kwargs)
        dentro.set()
        cursor.execute(LENTA)

    monkeypatch.setattr(modulo_dataset, nombre, lenta)
    return dentro


def _filas_lentas(monkeypatch: pytest.MonkeyPatch) -> threading.Event:
    """El orden por defecto de las filas incluye una subconsulta que no termina sola."""
    dentro = threading.Event()

    def orden(self: GestorDataset, relacion: str, info: Any) -> str:
        dentro.set()
        return f"ORDER BY rowid ASC, ({LENTA})"

    monkeypatch.setattr(GestorDataset, "_orden_por_defecto", orden)
    return dentro


def _pedir_filas(g: GestorDataset, cancelado: threading.Event | None) -> Any:
    return g.filas(0, 10, None, "asc", None, cancelado)


def _pedir_perfil(g: GestorDataset, cancelado: threading.Event | None) -> Any:
    return g.perfil(None, cancelado)


def _pedir_grafico(g: GestorDataset, cancelado: threading.Event | None) -> Any:
    return g.grafico("barras", "region", None, "conteo", None, cancelado)


CASOS = [
    pytest.param(_pedir_filas, id="filas"),
    pytest.param(_pedir_perfil, id="perfil"),
    pytest.param(_pedir_grafico, id="grafico"),
]


def _preparar_lenta(monkeypatch: pytest.MonkeyPatch, pedir: Callable[..., Any]) -> threading.Event:
    if pedir is _pedir_filas:
        return _filas_lentas(monkeypatch)
    return _lenta(monkeypatch, "perfilar" if pedir is _pedir_perfil else "graficar")


def _en_hilo(funcion: Callable[[], Any]) -> tuple[threading.Thread, list[Any], list[BaseException]]:
    resultados: list[Any] = []
    errores: list[BaseException] = []

    def correr() -> None:
        try:
            resultados.append(funcion())
        except BaseException as error:
            errores.append(error)

    hilo = threading.Thread(target=correr, daemon=True)
    hilo.start()
    return hilo, resultados, errores


def _sin_vigilantes() -> bool:
    return not any(h.name == "vigilante-corte" and h.is_alive() for h in threading.enumerate())


@pytest.mark.parametrize("pedir", CASOS)
def test_cancelar_corta_la_consulta_en_curso_y_no_deja_cursores(
    config: Config,
    hacer_gestor: Callable[..., GestorDataset],
    monkeypatch: pytest.MonkeyPatch,
    pedir: Callable[..., Any],
) -> None:
    g = _abrir(config, hacer_gestor)
    dentro = _preparar_lenta(monkeypatch, pedir)
    cancelado = threading.Event()
    hilo, _, errores = _en_hilo(lambda: pedir(g, cancelado))
    assert dentro.wait(LIMITE)
    inicio = time.monotonic()
    cancelado.set()
    hilo.join(timeout=LIMITE)
    assert not hilo.is_alive() and time.monotonic() - inicio < 10
    assert len(errores) == 1 and isinstance(errores[0], Cancelada)
    assert errores[0].estado == 409 and errores[0].detalle == "Se canceló la consulta."
    assert g._cursores == {}
    assert _sin_vigilantes()
    assert g._perfiles == {} and g._perfiles_futuros == {}
    monkeypatch.undo()
    assert pedir(g, None) is not None  # la tabla sigue respondiendo


@pytest.mark.parametrize("pedir", CASOS)
def test_cancelar_antes_de_empezar_tambien_corta(
    config: Config,
    hacer_gestor: Callable[..., GestorDataset],
    monkeypatch: pytest.MonkeyPatch,
    pedir: Callable[..., Any],
) -> None:
    """Con el aviso ya activo, se repite la interrupción hasta cortar (E-025)."""
    g = _abrir(config, hacer_gestor)
    _preparar_lenta(monkeypatch, pedir)
    cancelado = threading.Event()
    cancelado.set()
    with pytest.raises(Cancelada):
        pedir(g, cancelado)
    assert g._cursores == {}


@pytest.mark.parametrize("pedir", CASOS)
def test_un_pedido_sin_cancelar_responde_igual_que_antes(
    config: Config, hacer_gestor: Callable[..., GestorDataset], pedir: Callable[..., Any]
) -> None:
    g = _abrir(config, hacer_gestor)
    sin_aviso = pedir(g, None)
    g._perfiles.clear()
    con_aviso = pedir(g, threading.Event())  # el aviso nunca se activa
    assert con_aviso == sin_aviso
    assert g._cursores == {} and _sin_vigilantes()


@pytest.mark.parametrize("pedir", CASOS)
def test_el_tiempo_maximo_sigue_cortando_con_un_aviso_inactivo(
    config: Config,
    hacer_gestor: Callable[..., GestorDataset],
    monkeypatch: pytest.MonkeyPatch,
    pedir: Callable[..., Any],
) -> None:
    g = _abrir(config, hacer_gestor, segundos_consulta=1)
    _preparar_lenta(monkeypatch, pedir)
    with pytest.raises(ParametroInvalido) as error:
        pedir(g, threading.Event())
    assert "tardó más de 1 segundo" in error.value.detalle
    assert g._cursores == {}
    assert g._perfiles == {} and g._perfiles_futuros == {}


def test_un_perfil_cancelado_no_queda_en_cache_y_el_siguiente_lo_calcula(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    g = _abrir(config, hacer_gestor)
    dentro = _lenta(monkeypatch, "perfilar", primera_vez=True)
    cancelado = threading.Event()
    hilo, _, errores = _en_hilo(lambda: g.perfil(None, cancelado))
    assert dentro.wait(LIMITE)
    cancelado.set()
    hilo.join(timeout=LIMITE)
    assert isinstance(errores[0], Cancelada)
    assert g._perfiles == {} and g._perfiles_futuros == {}
    perfil = g.perfil(None)  # el pedido siguiente calcula el perfil completo
    assert perfil.filas == 4 and [c.nombre for c in perfil.columnas] == ["id", "region", "monto"]
    assert 0 in g._perfiles


def test_el_pedido_que_espera_el_mismo_perfil_no_recibe_la_cancelacion_del_otro(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    g = _abrir(config, hacer_gestor)
    dentro = _lenta(monkeypatch, "perfilar", primera_vez=True)
    esperando = threading.Event()

    class FuturoVigilado(Future[Any]):
        def result(self, timeout: float | None = None) -> Any:
            esperando.set()
            return super().result(timeout)

    monkeypatch.setattr(modulo_dataset, "Future", FuturoVigilado)
    cancelado = threading.Event()
    duenio, _, errores_duenio = _en_hilo(lambda: g.perfil(None, cancelado))
    assert dentro.wait(LIMITE)
    otro, resultados, errores_otro = _en_hilo(lambda: g.perfil(None))
    assert esperando.wait(LIMITE)  # el segundo ya espera el resultado del primero
    cancelado.set()
    duenio.join(timeout=LIMITE)
    otro.join(timeout=LIMITE)
    assert not duenio.is_alive() and not otro.is_alive()
    assert isinstance(errores_duenio[0], Cancelada)
    assert errores_otro == []  # no recibió la cancelación ajena
    assert resultados[0].filas == 4
    assert g._perfiles[0] is resultados[0]
    assert g._cursores == {}


def test_el_pedido_que_espera_un_perfil_tambien_se_puede_cancelar(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quien espera el perfil de otro y se va, deja de esperar; el cálculo del primero sigue y se
    guarda."""
    g = _abrir(config, hacer_gestor)
    dentro = threading.Event()
    soltar = threading.Event()
    real = modulo_dataset.perfilar

    def en_python(cursor: duckdb.DuckDBPyConnection, *args: Any, **kwargs: Any) -> Any:
        dentro.set()
        assert soltar.wait(LIMITE)  # trabajo que la interrupción de DuckDB no corta
        return real(cursor, *args, **kwargs)

    monkeypatch.setattr(modulo_dataset, "perfilar", en_python)
    esperando = threading.Event()

    class FuturoVigilado(Future[Any]):
        def result(self, timeout: float | None = None) -> Any:
            esperando.set()
            return super().result(timeout)

    monkeypatch.setattr(modulo_dataset, "Future", FuturoVigilado)
    duenio, resultados, errores_duenio = _en_hilo(lambda: g.perfil(None))
    assert dentro.wait(LIMITE)
    cancelado = threading.Event()
    otro, _, errores_otro = _en_hilo(lambda: g.perfil(None, cancelado))
    assert esperando.wait(LIMITE)
    cancelado.set()
    otro.join(timeout=LIMITE)
    assert not otro.is_alive() and isinstance(errores_otro[0], Cancelada)
    assert duenio.is_alive()  # el primero sigue calculando
    soltar.set()
    duenio.join(timeout=LIMITE)
    assert errores_duenio == [] and g._perfiles[0] is resultados[0]


# --- las rutas ---------------------------------------------------------------------------------


class _PedidoFalso:
    """Lo que las rutas usan de `Request`: el gestor y si el navegador cortó."""

    def __init__(self, gestor: GestorDataset, cortar: threading.Event) -> None:
        self.app = types.SimpleNamespace(state=types.SimpleNamespace(gestor=gestor))
        self._cortar = cortar

    async def is_disconnected(self) -> bool:
        return self._cortar.is_set()


def _llamar_ruta(nombre: str, pedido: _PedidoFalso) -> Any:
    if nombre == "filas":
        return ruta_dataset.filas(pedido, 0, 10, None, "asc", None)  # type: ignore[arg-type]
    if nombre == "perfil":
        return ruta_dataset.perfil(pedido, None)  # type: ignore[arg-type]
    return ruta_dataset.grafico(pedido, "barras", "region", None, "conteo", None)  # type: ignore[arg-type]


@pytest.mark.parametrize("nombre", ["filas", "perfil", "grafico"])
def test_la_ruta_corta_la_consulta_cuando_el_navegador_cancela(
    config: Config,
    hacer_gestor: Callable[..., GestorDataset],
    monkeypatch: pytest.MonkeyPatch,
    nombre: str,
) -> None:
    g = _abrir(config, hacer_gestor)
    pedir = {"filas": _pedir_filas, "perfil": _pedir_perfil, "grafico": _pedir_grafico}[nombre]
    dentro = _preparar_lenta(monkeypatch, pedir)
    cortar = threading.Event()
    pedido = _PedidoFalso(g, cortar)

    async def correr() -> None:
        tarea = asyncio.ensure_future(_llamar_ruta(nombre, pedido))
        assert await asyncio.to_thread(dentro.wait, LIMITE)
        cortar.set()  # el navegador abortó el fetch
        with pytest.raises(Cancelada):
            await asyncio.wait_for(tarea, 10)

    asyncio.run(correr())
    assert g._cursores == {} and _sin_vigilantes()
    assert g._perfiles == {} and g._perfiles_futuros == {}
    monkeypatch.undo()
    assert g.filas(0, 10, None, "asc").total == 4  # la tabla sigue respondiendo


@pytest.mark.parametrize("nombre", ["filas", "perfil", "grafico"])
def test_la_ruta_sin_cancelar_entrega_el_resultado(
    config: Config, hacer_gestor: Callable[..., GestorDataset], nombre: str
) -> None:
    g = _abrir(config, hacer_gestor)

    async def correr() -> Any:
        return await _llamar_ruta(nombre, _PedidoFalso(g, threading.Event()))

    resultado = asyncio.run(correr())
    assert resultado is not None and g._cursores == {}


def test_esperar_un_perfil_cuyo_calculo_fallo_con_timeouterror_no_queda_en_bucle() -> None:
    """En Python 3.11 la espera con límite de `Future.result` y un `TimeoutError` del cálculo son
    la misma clase: si el cálculo falló así, quien espera recibe el error y no reintenta sin fin."""
    futuro: Future[Any] = Future()
    futuro.set_exception(TimeoutError("el cálculo agotó su tiempo"))
    errores: list[BaseException] = []

    def esperar() -> None:
        try:
            GestorDataset._esperar_perfil(futuro, None)
        except BaseException as error:
            errores.append(error)

    hilo = threading.Thread(target=esperar, daemon=True)
    hilo.start()
    hilo.join(timeout=5)
    assert not hilo.is_alive(), "quien espera quedó en un bucle"
    assert len(errores) == 1 and isinstance(errores[0], TimeoutError)


# --- cancelar mientras se agrega un paso (auditoría de accesibilidad de la Fase 7) ---------------

SQL_LENTO = PasoSQL(
    consulta="SELECT sum(a.range * b.range) s FROM range(10000000) a, range(9999999) b"
)


def test_cancelar_mientras_se_agrega_un_paso_lo_corta_y_no_lo_deja(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    g = _abrir(config, hacer_gestor)
    cortar = threading.Event()

    async def correr() -> None:
        pedido = _PedidoFalso(g, cortar)
        tarea = asyncio.ensure_future(ruta_pasos.agregar(pedido, SQL_LENTO))  # type: ignore[arg-type]
        limite = time.monotonic() + LIMITE
        while g._corte_del_paso is None:  # el paso empezó
            assert time.monotonic() < limite
            await asyncio.sleep(0.01)
        cortar.set()  # la persona pulsó «Cancelar»
        with pytest.raises(Cancelada):
            await asyncio.wait_for(tarea, 15)

    asyncio.run(correr())
    assert g.viaje().pasos == [] and g._cursores == {} and _sin_vigilantes()
    g.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=1))  # se puede seguir
    assert len(g.viaje().pasos) == 1


def test_un_paso_cancelado_antes_de_guardarse_no_queda(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    g = _abrir(config, hacer_gestor)
    cancelado = threading.Event()
    cancelado.set()
    with pytest.raises(Cancelada):
        g.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=1), cancelado=cancelado)
    assert g.viaje().pasos == []
    g.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=1))


def test_leer_el_viaje_espera_al_paso_que_se_esta_agregando(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Después de cancelar, la interfaz pregunta qué quedó: la respuesta debe ser definitiva."""
    g = _abrir(config, hacer_gestor)
    empezo, seguir = threading.Event(), threading.Event()
    crear = g._crear_paso

    def crear_despacio(*args: Any, **kwargs: Any) -> Any:
        empezo.set()
        assert seguir.wait(LIMITE)
        return crear(*args, **kwargs)

    monkeypatch.setattr(g, "_crear_paso", crear_despacio)
    with ThreadPoolExecutor(2) as hilos:
        paso = hilos.submit(g.agregar_paso, PasoFiltrar(columna="id", operador="mayor", valor=1))
        assert empezo.wait(LIMITE)

        async def leer() -> None:
            pedidos = [_PedidoFalso(g, threading.Event()) for _ in range(60)]
            lecturas = [asyncio.ensure_future(ruta_pasos.viaje(p)) for p in pedidos]  # type: ignore[arg-type]
            await asyncio.sleep(0.3)
            en_espera = not any(t.done() for t in lecturas)
            hilos_ocupados = threading.active_count()
            seguir.set()
            assert en_espera
            assert hilos_ocupados < 60  # esperar no ocupa hilos del servidor (S-7)
            assert {len(v.pasos) for v in await asyncio.gather(*lecturas)} == {1}

        asyncio.run(leer())
        paso.result(LIMITE)


def test_dejar_de_esperar_el_viaje_si_el_navegador_cancela(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    g = _abrir(config, hacer_gestor)
    cortar = threading.Event()
    cortar.set()
    g._corte_del_paso = Corte()
    with pytest.raises(Cancelada):
        asyncio.run(ruta_pasos.viaje(_PedidoFalso(g, cortar)))  # type: ignore[arg-type]
    g._corte_del_paso = None

"""GestorDataset: caché del perfil, abrir y consultar desde varios hilos, y falla al abrir."""

import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.config import Config
from app.errores import ArchivoInvalido, SinDataset
from app.servicios import dataset as modulo_dataset
from app.servicios.dataset import GestorDataset
from tests.datos import escribir_csv, hacer_config


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def gestor(config: Config) -> Iterator[GestorDataset]:
    g = GestorDataset(config)
    yield g
    g.cerrar()


def _csv(config: Config, nombre: str, valor: int, filas: int = 50) -> Path:
    tabla = {"id": list(range(filas)), "valor": [valor] * filas}
    return escribir_csv(tabla, config.carpetas[0] / nombre)


def test_perfil_se_calcula_una_sola_vez_por_archivo_abierto(
    gestor: GestorDataset, config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    llamadas: list[int] = []
    original = modulo_dataset.perfilar

    def espia(*args, **kwargs):  # type: ignore[no-untyped-def]
        llamadas.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(modulo_dataset, "perfilar", espia)
    gestor.abrir(_csv(config, "a.csv", 1), None)
    primero = gestor.perfil()
    assert gestor.perfil() is primero
    assert len(llamadas) == 1
    # Abrir otro archivo descarta el perfil anterior.
    gestor.abrir(_csv(config, "b.csv", 2), None)
    segundo = gestor.perfil()
    assert segundo is not primero
    assert len(llamadas) == 2
    # Cerrar también: después de cerrar no queda perfil.
    gestor.cerrar()
    with pytest.raises(SinDataset):
        gestor.perfil()


def test_abrir_y_leer_desde_varios_hilos_nunca_da_error_de_duckdb(
    gestor: GestorDataset, config: Config
) -> None:
    a = _csv(config, "a.csv", 111, filas=200)
    b = _csv(config, "b.csv", 222, filas=300)
    gestor.abrir(a, None)
    permitidos = {111, 222}
    errores: list[BaseException] = []

    def abrir_alternando(n: int) -> None:
        for i in range(10):
            gestor.abrir(a if (n + i) % 2 == 0 else b, None)

    def leer() -> None:
        for _ in range(60):
            try:
                pagina = gestor.filas(0, 5, None, "asc")
            except SinDataset:
                continue  # entre el cierre y la apertura puede no haber archivo; no es un fallo
            except BaseException as error:  # cualquier otra cosa (p. ej. error de DuckDB)
                errores.append(error)
                return
            assert {f["valor"] for f in pagina.filas} <= permitidos
            assert pagina.total in (200, 300)

    with ThreadPoolExecutor(max_workers=6) as pool:
        futuros = [pool.submit(abrir_alternando, n) for n in range(2)]
        futuros += [pool.submit(leer) for _ in range(4)]
        for f in futuros:
            f.result(timeout=60)
    assert errores == []


def test_abrir_cierra_el_anterior_y_un_abrir_fallido_deja_sin_dataset(
    gestor: GestorDataset, config: Config
) -> None:
    gestor.abrir(_csv(config, "a.csv", 1), None)
    malo = config.carpetas[0] / "malo.parquet"
    malo.write_bytes(b"no es parquet")
    with pytest.raises(ArchivoInvalido):
        gestor.abrir(malo, None)
    with pytest.raises(SinDataset):
        gestor.info()
    with pytest.raises(SinDataset):
        gestor.perfil()


def test_hilos_no_se_pisan_con_el_cerrojo(gestor: GestorDataset, config: Config) -> None:
    """El cerrojo es uno solo: dos hilos que piden filas a la vez reciben datos completos."""
    gestor.abrir(_csv(config, "a.csv", 7, filas=100), None)
    barrera = threading.Barrier(4)

    def pedir() -> int:
        barrera.wait(timeout=10)
        return len(gestor.filas(0, 100, "id", "desc").filas)

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert [f.result(timeout=30) for f in [pool.submit(pedir) for _ in range(4)]] == [100] * 4


def test_cancelar_escribe_el_estado_con_el_candado_tomado() -> None:
    import threading

    from app.motor.corte import Corte

    corte = Corte()
    with corte._lock:  # quien tiene el candado ve el estado completo o ninguno
        hilo = threading.Thread(target=corte.cancelar, args=("motivo",))
        hilo.start()
        hilo.join(timeout=0.3)
        assert hilo.is_alive()  # espera el candado
        assert not corte.cancelada and corte.motivo is None
    hilo.join(timeout=5)
    assert corte.cancelada and corte.motivo == "motivo"


def test_cancelar_desde_varios_hilos_deja_un_motivo_coherente() -> None:
    import threading

    from app.motor.corte import Corte

    corte = Corte()
    hilos = [threading.Thread(target=corte.cancelar, args=(f"motivo {i}",)) for i in range(16)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert corte.cancelada and corte.motivo is not None and corte.motivo.startswith("motivo ")

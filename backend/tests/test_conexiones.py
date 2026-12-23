"""GestorConexiones: guardado sin contraseña, almacén de credenciales y archivo dañado.

El almacén de credenciales es el de memoria de `conftest.py`; nunca se toca el de Windows.
Las contraseñas y nombres son ficticios.
"""

import json
import logging
import threading
from pathlib import Path
from typing import Any

import keyring
import pytest
from keyring.errors import NoKeyringError
from pydantic import SecretStr

from app.conectores import bd
from app.config import Config
from app.errores import ArchivoNoEncontrado, ErrorUsuario, ParametroInvalido
from app.esquemas import NuevaConexion
from app.servicios.conexiones import (
    MAX_OPERACIONES_BD,
    MSG_OCUPADO,
    SERVICIO_KEYRING,
    GestorConexiones,
)
from tests.conftest import KeyringMemoria
from tests.datos import hacer_config
from tests.test_bd import motor_sqlite

CLAVE = "clave-ficticia-Qw7#"


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def gestor(config: Config) -> GestorConexiones:
    return GestorConexiones(config)


def nueva(
    contrasena: str | None = CLAVE,
    nombre: str = "Ventas local",
    motor: str = "postgresql",
    servidor: str = "127.0.0.1",
    cifrado: str = "verificado",
) -> NuevaConexion:
    return NuevaConexion(
        nombre=nombre,
        motor=motor,  # type: ignore[arg-type]
        cifrado=cifrado,  # type: ignore[arg-type]
        servidor=servidor,
        puerto=5432,
        base="ventas",
        usuario="lector_ficticio",
        contrasena=SecretStr(contrasena) if contrasena is not None else None,
    )


def test_el_almacen_de_credenciales_de_las_pruebas_es_el_de_memoria(
    keyring_memoria: KeyringMemoria,
) -> None:
    assert keyring.get_keyring() is keyring_memoria
    keyring.set_password("servicio-x", "cuenta", "valor")
    assert keyring_memoria.guardado == {("servicio-x", "cuenta"): "valor"}


def test_crear_guarda_json_sin_contrasena_y_la_contrasena_en_el_almacen(
    gestor: GestorConexiones, config: Config, keyring_memoria: KeyringMemoria
) -> None:
    c = gestor.crear(nueva())
    assert c.tiene_contrasena and len(c.id) == 16
    texto = config.archivo_conexiones.read_text(encoding="utf-8")
    assert CLAVE not in texto
    assert json.loads(texto) == [
        {
            "id": c.id,
            "nombre": "Ventas local",
            "motor": "postgresql",
            "servidor": "127.0.0.1",
            "puerto": 5432,
            "base": "ventas",
            "usuario": "lector_ficticio",
            "cifrado": "verificado",
        }
    ]
    assert keyring_memoria.guardado == {(SERVICIO_KEYRING, c.id): CLAVE}
    assert gestor.listar() == [c]


def test_sin_contrasena_tiene_contrasena_es_falso(gestor: GestorConexiones) -> None:
    for valor in (None, ""):
        c = gestor.crear(nueva(valor))
        assert c.tiene_contrasena is False
    assert [x.tiene_contrasena for x in gestor.listar()] == [False, False]


def test_listar_sin_archivo_da_lista_vacia_y_no_crea_nada(
    gestor: GestorConexiones, config: Config
) -> None:
    assert gestor.listar() == []
    assert not config.archivo_conexiones.exists()


def test_borrar_quita_la_conexion_y_su_contrasena(
    gestor: GestorConexiones, config: Config, keyring_memoria: KeyringMemoria
) -> None:
    a, b = gestor.crear(nueva(nombre="A")), gestor.crear(nueva(nombre="B"))
    gestor.borrar(a.id)
    assert [c.id for c in gestor.listar()] == [b.id]
    assert list(keyring_memoria.guardado) == [(SERVICIO_KEYRING, b.id)]
    assert a.id not in config.archivo_conexiones.read_text(encoding="utf-8")


def test_borrar_una_sin_contrasena_no_falla(gestor: GestorConexiones) -> None:
    c = gestor.crear(nueva(None))
    gestor.borrar(c.id)
    assert gestor.listar() == []


def test_borrar_una_que_no_existe_da_404(gestor: GestorConexiones) -> None:
    with pytest.raises(ArchivoNoEncontrado):
        gestor.borrar("no-existe")


def test_la_escritura_no_deja_archivos_temporales(gestor: GestorConexiones, config: Config) -> None:
    for i in range(3):
        gestor.crear(nueva(nombre=f"c{i}"))
    assert [p.name for p in config.archivo_conexiones.parent.iterdir()] == ["conexiones.json"]


@pytest.mark.parametrize("contenido", ["{ no es json", '{"a": 1}', '[{"id": "x"}]', '["texto"]'])
def test_json_danado_da_error_claro_y_no_rompe_el_arranque(config: Config, contenido: str) -> None:
    config.archivo_conexiones.parent.mkdir(parents=True)
    config.archivo_conexiones.write_text(contenido, encoding="utf-8")
    gestor = GestorConexiones(config)  # crear el gestor no lee el archivo
    with pytest.raises(ErrorUsuario, match="archivo de conexiones guardadas"):
        gestor.listar()
    # El archivo dañado no se pisa al fallar.
    assert config.archivo_conexiones.read_text(encoding="utf-8") == contenido


def test_sin_almacen_de_credenciales_el_error_es_una_frase_sin_la_contrasena(
    gestor: GestorConexiones, config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    def sin_backend(*_: object) -> None:
        raise NoKeyringError(f"detalle interno con {CLAVE}")

    monkeypatch.setattr(keyring, "set_password", sin_backend)
    with pytest.raises(ErrorUsuario) as error:
        gestor.crear(nueva())
    assert CLAVE not in str(error.value) and "almacén de credenciales" in error.value.detalle
    assert not config.archivo_conexiones.exists()  # no quedó una conexión a medias


def test_si_falla_la_escritura_se_quita_la_contrasena(
    gestor: GestorConexiones, keyring_memoria: KeyringMemoria, monkeypatch: pytest.MonkeyPatch
) -> None:
    def falla(*_: object) -> None:
        raise OSError("disco lleno")

    monkeypatch.setattr(gestor, "_escribir", falla)
    with pytest.raises(OSError, match="disco lleno"):
        gestor.crear(nueva())
    assert keyring_memoria.guardado == {}


def test_la_contrasena_no_sale_en_repr_ni_en_logs(
    gestor: GestorConexiones, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    datos = nueva()
    c = gestor.crear(datos)
    gestor.listar()
    for texto in (repr(datos), str(datos), repr(c), c.model_dump_json(), caplog.text):
        assert CLAVE not in texto


# --- borrar: primero la contraseña, después la entrada (S-9) -----------------------------------


def test_si_un_corte_interrumpe_el_borrado_no_queda_una_contrasena_huerfana(
    gestor: GestorConexiones, keyring_memoria: KeyringMemoria, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = gestor.crear(nueva())

    def corte(*_: object) -> None:
        raise OSError("corte de luz")

    monkeypatch.setattr(gestor, "_escribir", corte)
    with pytest.raises(OSError, match="corte de luz"):
        gestor.borrar(c.id)
    # La conexión sigue, sin contraseña (se vuelve a escribir); no queda un secreto sin dueño.
    assert keyring_memoria.guardado == {}
    monkeypatch.undo()
    assert [x.tiene_contrasena for x in gestor.listar()] == [False]


# --- errores sin la excepción original (S-4) ---------------------------------------------------


def test_un_fallo_del_almacen_no_arrastra_la_excepcion_original(
    gestor: GestorConexiones, monkeypatch: pytest.MonkeyPatch
) -> None:
    def sin_backend(*_: object) -> None:
        raise NoKeyringError(f"detalle interno con {CLAVE}")

    for funcion, accion in (
        ("get_password", lambda: gestor._contrasena("x")),
        ("set_password", lambda: gestor.crear(nueva())),
    ):
        monkeypatch.setattr(keyring, funcion, sin_backend)
        with pytest.raises(ErrorUsuario) as error:
            accion()
        assert error.value.__context__ is None and error.value.__cause__ is None, funcion


def test_un_archivo_danado_no_arrastra_la_excepcion_original(
    config: Config, gestor: GestorConexiones
) -> None:
    config.archivo_conexiones.parent.mkdir(parents=True)
    config.archivo_conexiones.write_text("{ no es json", encoding="utf-8")
    with pytest.raises(ErrorUsuario) as error:
        gestor.listar()
    assert error.value.__context__ is None and error.value.__cause__ is None


# --- cifrado -----------------------------------------------------------------------------------


def test_un_archivo_de_antes_del_cifrado_se_lee_como_verificado(
    config: Config, gestor: GestorConexiones
) -> None:
    config.archivo_conexiones.parent.mkdir(parents=True)
    antigua = {k: v for k, v in nueva().model_dump(exclude={"contrasena", "cifrado"}).items()}
    config.archivo_conexiones.write_text(json.dumps([{"id": "abc", **antigua}]), encoding="utf-8")
    assert [c.cifrado for c in gestor.listar()] == ["verificado"]


def test_sql_server_remoto_verificado_no_se_guarda_ni_se_prueba(
    gestor: GestorConexiones, config: Config, keyring_memoria: KeyringMemoria
) -> None:
    remota = nueva(motor="sqlserver", servidor="db.ejemplo.test", cifrado="verificado")
    with pytest.raises(ParametroInvalido, match="Cifrado sin verificar el certificado"):
        gestor.crear(remota)
    with pytest.raises(ParametroInvalido, match="Cifrado sin verificar el certificado"):
        gestor.probar(remota)
    assert not config.archivo_conexiones.exists() and keyring_memoria.guardado == {}
    # Las otras combinaciones sí se guardan.
    gestor.crear(nueva(motor="sqlserver", servidor="db.ejemplo.test", cifrado="sin_verificar"))
    gestor.crear(nueva(motor="sqlserver", servidor="127.0.0.1", cifrado="verificado"))
    assert len(gestor.listar()) == 2


# --- aviso de escritura (S-6) ------------------------------------------------------------------


@pytest.mark.parametrize(("escribe", "aviso"), [(True, bd.AVISO_PUEDE_ESCRIBIR), (False, None)])
def test_probar_devuelve_el_aviso_si_el_usuario_puede_escribir(
    gestor: GestorConexiones,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    escribe: bool,
    aviso: str | None,
) -> None:
    (tmp_path / "a.sqlite").touch()
    gestor.crear_motor = lambda *_: motor_sqlite(tmp_path / "a.sqlite")
    monkeypatch.setattr(bd, "probar", lambda motor: escribe)
    resultado = gestor.probar(nueva())
    assert resultado.mensaje == "Conexión correcta." and resultado.aviso == aviso
    assert aviso is None or "db_datareader" in aviso


# --- límite de operaciones simultáneas con bases (S-3) -----------------------------------------


def test_con_el_cupo_lleno_otra_operacion_recibe_una_frase_y_al_liberar_se_recupera(
    gestor: GestorConexiones, tmp_path: Path
) -> None:
    (tmp_path / "a.sqlite").touch()
    liberar = threading.Event()
    adentro = threading.Semaphore(0)

    def lenta(*_: Any) -> Any:
        adentro.release()
        liberar.wait(timeout=30)
        return motor_sqlite(tmp_path / "a.sqlite")

    gestor.crear_motor = lenta
    resultados: list[object] = []
    hilos = [
        threading.Thread(target=lambda: resultados.append(gestor.probar(nueva())), daemon=True)
        for _ in range(MAX_OPERACIONES_BD)
    ]
    try:
        for h in hilos:
            h.start()
        for _ in hilos:
            assert adentro.acquire(timeout=10)  # las 4 están dentro, con el cupo tomado
        with pytest.raises(ErrorUsuario) as error:
            gestor.probar(nueva())
        assert (
            error.value.detalle
            == MSG_OCUPADO
            == ("Hay otras conexiones en prueba; espere un momento.")
        )
    finally:
        liberar.set()  # E-013: se cortan los hilos antes de salir
        for h in hilos:
            h.join(timeout=15)
    assert len(resultados) == MAX_OPERACIONES_BD
    gestor.probar(nueva())  # con el cupo libre vuelve a funcionar


def test_el_cupo_tambien_limita_el_listado_de_tablas_y_se_libera_si_falla(
    gestor: GestorConexiones, tmp_path: Path
) -> None:
    c = gestor.crear(nueva())
    gestor.crear_motor = lambda *_: motor_sqlite(tmp_path / "no_existe" / "a.sqlite")
    for _ in range(MAX_OPERACIONES_BD + 2):  # si fallar no liberara el cupo, se agotaría
        with pytest.raises(ErrorUsuario) as error:
            gestor.tablas(c.id)
        assert error.value.detalle != MSG_OCUPADO


def test_la_fabrica_de_motores_fallida_tampoco_retiene_el_cupo(
    gestor: GestorConexiones,
) -> None:
    def falla(*_: Any) -> Any:
        raise ErrorUsuario("no")

    gestor.crear_motor = falla
    for _ in range(MAX_OPERACIONES_BD + 2):
        with pytest.raises(ErrorUsuario) as error:
            gestor.probar(nueva())
        assert error.value.detalle == "no"

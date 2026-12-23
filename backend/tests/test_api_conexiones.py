"""Rutas /api/conexiones y /api/dataset/bd por HTTP.

Para no necesitar un servidor, el gestor usa un motor de SQLite en lugar del de cada motor real
(solo en estas pruebas: la API acepta únicamente los tres motores del contrato). Los datos y
las contraseñas son ficticios.
"""

import dataclasses
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from app.conectores import bd
from app.config import Config
from app.dominio.script import FuenteBD
from app.esquemas import AbrirTablaBD, Conexion, NuevaConexion
from app.main import crear_app
from app.servicios.conexiones import GestorConexiones
from tests.datos import hacer_config
from tests.test_bd import motor_sqlite, puerto_cerrado, sqlite_con

CLAVE = "clave-ficticia-Lm3$"
CUERPO: dict[str, Any] = {
    "nombre": "Ventas",
    "motor": "postgresql",
    "servidor": "127.0.0.1",
    "puerto": 5432,
    "base": "ventas",
    "usuario": "lector_ficticio",
    "contrasena": CLAVE,
}


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return dataclasses.replace(hacer_config(tmp_path), filas_bd=5)


@pytest.fixture
def sqlite_ruta(tmp_path: Path) -> Path:
    ruta = tmp_path / "origen.sqlite"
    sqlite_con(
        ruta,
        [
            "CREATE TABLE pedidos "
            "(id INTEGER, monto REAL, region TEXT, fecha DATE, activo BOOLEAN)",
            "CREATE TABLE con_foto (id INTEGER, foto BLOB)",
            "CREATE TABLE solo_foto (foto BLOB)",
            "CREATE TABLE vacia (id INTEGER)",
            'CREATE TABLE "Mi tabla.x" ("Id Cliente" INTEGER)',
        ],
        [
            (
                "INSERT INTO pedidos VALUES (?,?,?,?,?)",
                (i, i * 1.5, ("Norte", "Sur")[i % 2], f"2024-01-{i % 28 + 1:02d}", i % 2),
            )
            for i in range(1, 13)
        ]
        + [("INSERT INTO con_foto VALUES (?,?)", (1, b"\x01"))]
        + [('INSERT INTO "Mi tabla.x" VALUES (?)', (9,))],
    )
    return ruta


@pytest.fixture
def cliente(config: Config, sqlite_ruta: Path) -> Iterator[TestClient]:
    app = crear_app(config)
    gestor: GestorConexiones = app.state.conexiones

    def fabrica_sqlite(conexion: Conexion, contrasena: str | None, cfg: Config) -> Engine:
        return motor_sqlite(sqlite_ruta)

    gestor.crear_motor = fabrica_sqlite
    base = f"http://127.0.0.1:{config.puerto}"
    cabeceras = {"X-TDS-Token": config.token, "Origin": config.origenes[0]}
    with TestClient(app, base_url=base, headers=cabeceras) as c:
        yield c


def crear(cliente: TestClient, **cambios: Any) -> dict[str, Any]:
    respuesta = cliente.post("/api/conexiones", json={**CUERPO, **cambios})
    assert respuesta.status_code == 201
    resultado: dict[str, Any] = respuesta.json()
    return resultado


def abrir(cliente: TestClient, conexion_id: str, tabla: str, **extra: Any) -> Any:
    return cliente.post(
        "/api/dataset/bd",
        json={"conexion_id": conexion_id, "esquema": "main", "tabla": tabla, **extra},
    )


# --- conexiones -------------------------------------------------------------------------------


def test_crear_listar_y_borrar_sin_devolver_la_contrasena(
    cliente: TestClient, config: Config, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    creada = crear(cliente)
    assert creada["tiene_contrasena"] is True and "contrasena" not in creada
    listada = cliente.get("/api/conexiones")
    assert listada.json() == [creada]
    for texto in (
        listada.text,
        str(creada),
        config.archivo_conexiones.read_text(encoding="utf-8"),
        caplog.text,
    ):
        assert CLAVE not in texto
    assert cliente.delete(f"/api/conexiones/{creada['id']}").status_code == 204
    assert cliente.get("/api/conexiones").json() == []
    assert cliente.delete(f"/api/conexiones/{creada['id']}").status_code == 404


def test_sin_contrasena_se_guarda_y_lo_indica(cliente: TestClient) -> None:
    creada = crear(cliente, contrasena=None)
    assert creada["tiene_contrasena"] is False


@pytest.mark.parametrize(
    "cambio",
    [
        {"puerto": 0},
        {"puerto": 70000},
        {"motor": "oracle"},
        {"nombre": ""},
        {"servidor": ""},
        {"base": ""},
        {"usuario": ""},
        {"contrasena": "x" * 1025},
    ],
)
def test_campos_invalidos_dan_422(cliente: TestClient, cambio: dict[str, Any]) -> None:
    assert cliente.post("/api/conexiones", json={**CUERPO, **cambio}).status_code == 422
    assert cliente.post("/api/conexiones/probar", json={**CUERPO, **cambio}).status_code == 422
    assert cliente.get("/api/conexiones").json() == []


def _cuerpo_sin(campo: str) -> dict[str, Any]:
    return {k: v for k, v in CUERPO.items() if k != campo}


@pytest.mark.parametrize(
    ("cuerpo", "campo"),
    [
        (_cuerpo_sin("servidor"), "servidor"),  # campo faltante
        ({**CUERPO, "contrasena": CLAVE * 60}, "contrasena"),  # más de 1024 caracteres
        ({**CUERPO, "puerto": 0}, "puerto"),  # puerto inválido
        ({**CUERPO, "servidor": f"{CLAVE} /x"}, "servidor"),  # patrón de servidor
        ({**CUERPO, "puerto": CLAVE}, "puerto"),  # tipo equivocado con texto reconocible
    ],
)
@pytest.mark.parametrize("ruta", ["/api/conexiones", "/api/conexiones/probar"])
def test_un_error_422_no_repite_la_contrasena_ni_ningun_valor_enviado(
    cliente: TestClient,
    caplog: pytest.LogCaptureFixture,
    ruta: str,
    cuerpo: dict[str, Any],
    campo: str,
) -> None:
    caplog.set_level(logging.DEBUG)
    respuesta = cliente.post(ruta, json=cuerpo)
    assert respuesta.status_code == 422
    assert set(respuesta.json()) == {"detalle"}  # sin `input`, `ctx` ni `loc`
    assert f"«{campo}»" in respuesta.json()["detalle"]
    for texto in (respuesta.text, caplog.text):
        assert CLAVE not in texto and CLAVE[:12] not in texto
    # Una contraseña reconocible no debe aparecer ni siquiera dentro de otra prueba de campo.
    assert "lector_ficticio" not in respuesta.text


def test_un_cuerpo_que_no_es_un_objeto_da_422_con_frase_fija(cliente: TestClient) -> None:
    respuesta = cliente.post(
        "/api/conexiones", content=b"[1, 2", headers={"Content-Type": "application/json"}
    )
    assert respuesta.status_code == 422
    assert set(respuesta.json()) == {"detalle"} and "[1, 2" not in respuesta.text


def test_probar_correcta_no_guarda_nada(cliente: TestClient, config: Config) -> None:
    respuesta = cliente.post("/api/conexiones/probar", json=CUERPO)
    assert respuesta.status_code == 200 and respuesta.json() == {
        "mensaje": "Conexión correcta.",
        "aviso": None,
    }
    assert cliente.get("/api/conexiones").json() == []
    assert not config.archivo_conexiones.exists()


@pytest.mark.parametrize("motor", ["postgresql", "mysql", "sqlserver"])
def test_probar_un_servidor_que_no_responde_da_502_sin_datos_de_acceso(
    config: Config, motor: str, caplog: pytest.LogCaptureFixture
) -> None:
    # Sin la fábrica de SQLite: usa el motor real de cada base contra un puerto cerrado.
    base = f"http://127.0.0.1:{config.puerto}"
    cabeceras = {"X-TDS-Token": config.token, "Origin": config.origenes[0]}
    with TestClient(crear_app(config), base_url=base, headers=cabeceras) as c:
        respuesta = c.post(
            "/api/conexiones/probar",
            json={**CUERPO, "motor": motor, "puerto": puerto_cerrado()},
        )
    assert respuesta.status_code == 502
    assert respuesta.json() == {
        "detalle": "No se pudo conectar: revise servidor, puerto, usuario y contraseña."
    }
    for secreto in (CLAVE, "lector_ficticio", "ventas"):
        assert secreto not in respuesta.text + caplog.text


def test_tablas_de_una_conexion(cliente: TestClient) -> None:
    c = crear(cliente)
    respuesta = cliente.get(f"/api/conexiones/{c['id']}/tablas")
    assert respuesta.status_code == 200
    assert [t["nombre"] for t in respuesta.json()] == [
        "Mi tabla.x",
        "con_foto",
        "pedidos",
        "solo_foto",
        "vacia",
    ]
    assert {t["esquema"] for t in respuesta.json()} == {"main"}
    assert cliente.get("/api/conexiones/no-existe/tablas").status_code == 404


# --- abrir una tabla --------------------------------------------------------------------------


def test_abrir_parte_usa_el_limite_de_la_configuracion_y_avisa(cliente: TestClient) -> None:
    c = crear(cliente)
    respuesta = abrir(cliente, c["id"], "pedidos")  # filas_bd = 5 en esta configuración
    assert respuesta.status_code == 200
    info = respuesta.json()
    assert info["nombre"] == "Ventas" and info["tabla"] == "main.pedidos" and info["filas"] == 5
    assert info["nota"] == "Se cargaron las primeras 5 filas; la tabla tiene más."
    assert {"nombre": "monto", "tipo": "decimal"} in info["columnas"]
    assert {"nombre": "fecha", "tipo": "fecha"} in info["columnas"]
    assert {"nombre": "activo", "tipo": "booleano"} in info["columnas"]


def test_la_nota_usa_punto_de_miles_desde_cinco_cifras(tmp_path: Path, config: Config) -> None:
    ruta = tmp_path / "grande.sqlite"
    sqlite_con(
        ruta,
        ["CREATE TABLE t (n INTEGER)"],
        [("INSERT INTO t VALUES (?)", (i,)) for i in range(15_000)],
    )
    app = crear_app(config)
    app.state.conexiones.crear_motor = lambda *_: motor_sqlite(ruta)
    base = f"http://127.0.0.1:{config.puerto}"
    cabeceras = {"X-TDS-Token": config.token, "Origin": config.origenes[0]}
    with TestClient(app, base_url=base, headers=cabeceras) as c:
        conexion = crear(c)
        info = abrir(c, conexion["id"], "t", modo="parte", filas=12_000).json()
    assert info["filas"] == 12_000
    assert info["nota"] == "Se cargaron las primeras 12.000 filas; la tabla tiene más."


def test_abrir_parte_con_filas_explicitas_y_sin_nota_si_cabe_toda(cliente: TestClient) -> None:
    c = crear(cliente)
    info = abrir(cliente, c["id"], "pedidos", modo="parte", filas=12).json()
    assert info["filas"] == 12 and info["nota"] is None
    info = abrir(cliente, c["id"], "pedidos", modo="parte", filas=20).json()
    assert info["filas"] == 12 and info["nota"] is None


def test_abrir_completa_ignora_el_limite(cliente: TestClient) -> None:
    c = crear(cliente)
    info = abrir(cliente, c["id"], "pedidos", modo="completa", filas=3).json()
    assert info["filas"] == 12 and info["nota"] is None


def test_la_tabla_copiada_funciona_con_filas_perfil_y_grafico(cliente: TestClient) -> None:
    c = crear(cliente)
    abrir(cliente, c["id"], "pedidos", modo="completa")
    pagina = cliente.get("/api/dataset/filas", params={"cantidad": 2, "orden": "id"}).json()
    assert pagina["total"] == 12
    assert pagina["filas"][0] == {
        "id": 1,
        "monto": 1.5,
        "region": "Sur",
        "fecha": "2024-01-02",
        "activo": True,
    }
    perfil = cliente.get("/api/dataset/perfil").json()
    assert perfil["filas"] == 12 and [p["nombre"] for p in perfil["columnas"]][:2] == [
        "id",
        "monto",
    ]
    grafico = cliente.get("/api/dataset/grafico", params={"tipo": "barras", "x": "region"}).json()
    assert sorted(grafico["puntos"]) == [["Norte", 6], ["Sur", 6]]
    assert cliente.get("/api/dataset").json()["nombre"] == "Ventas"


def test_columna_binaria_excluida_con_nota(cliente: TestClient) -> None:
    c = crear(cliente)
    info = abrir(cliente, c["id"], "con_foto").json()
    assert [col["nombre"] for col in info["columnas"]] == ["id"]
    assert info["nota"] == "No se copiaron las columnas binarias: foto."


def test_nombre_con_espacios_y_puntos(cliente: TestClient) -> None:
    c = crear(cliente)
    info = abrir(cliente, c["id"], "Mi tabla.x").json()
    assert info["tabla"] == "main.Mi tabla.x" and info["columnas"][0]["nombre"] == "Id Cliente"


def test_tabla_o_esquema_no_listado_se_rechaza_sin_cerrar_el_anterior(
    cliente: TestClient,
) -> None:
    c = crear(cliente)
    assert abrir(cliente, c["id"], "pedidos").status_code == 200
    for esquema, tabla in [
        ("main", "no_existe"),
        ("otro", "pedidos"),
        ("main", "pedidos; DROP TABLE pedidos"),
        ("main", "PEDIDOS"),
        ("main", "sqlite_master"),
    ]:
        respuesta = cliente.post(
            "/api/dataset/bd",
            json={"conexion_id": c["id"], "esquema": esquema, "tabla": tabla},
        )
        assert respuesta.status_code == 400, (esquema, tabla)
        assert "Elija una de la lista" in respuesta.json()["detalle"]
    # La tabla que estaba abierta sigue abierta.
    assert cliente.get("/api/dataset").json()["tabla"] == "main.pedidos"


def test_conexion_inexistente_da_404(cliente: TestClient) -> None:
    assert abrir(cliente, "no-existe", "pedidos").status_code == 404


def test_tabla_vacia_y_sin_columnas_dan_el_error_de_una_frase(cliente: TestClient) -> None:
    c = crear(cliente)
    vacia = abrir(cliente, c["id"], "vacia")
    assert vacia.status_code == 422
    assert (
        vacia.json()["detalle"] == "No se pudo leer la tabla «main.vacia»: no tiene filas de datos."
    )
    sin_columnas = abrir(cliente, c["id"], "solo_foto")
    assert sin_columnas.status_code == 422
    assert sin_columnas.json()["detalle"] == (
        "No se pudo leer la tabla «main.solo_foto»: no tiene columnas."
    )
    # Tras el error no queda nada abierto.
    assert cliente.get("/api/dataset").status_code == 409


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"modo": "otro"},
        {"filas": 0},
        {"filas": 1_000_000_001},
        {"esquema": ""},
        {"tabla": ""},
        {"conexion_id": ""},
    ],
)
def test_abrir_con_campos_invalidos_da_422(cliente: TestClient, cuerpo: dict[str, Any]) -> None:
    base = {"conexion_id": "x", "esquema": "main", "tabla": "pedidos"}
    assert cliente.post("/api/dataset/bd", json={**base, **cuerpo}).status_code == 422


def test_las_rutas_exigen_token_y_origen(cliente: TestClient, config: Config) -> None:
    base = f"http://127.0.0.1:{config.puerto}"
    with TestClient(crear_app(config), base_url=base) as sin_token:
        assert sin_token.get("/api/conexiones").status_code == 401
    sin_origen = {"X-TDS-Token": config.token}
    with TestClient(crear_app(config), base_url=base, headers=sin_origen) as c:
        assert c.post("/api/conexiones/probar", json=CUERPO).status_code == 403


# --- cifrado, avisos y errores de la copia -----------------------------------------------------


def test_la_conexion_guardada_devuelve_el_cifrado_y_por_defecto_es_verificado(
    cliente: TestClient,
) -> None:
    assert crear(cliente)["cifrado"] == "verificado"
    assert crear(cliente, cifrado="sin_verificar")["cifrado"] == "sin_verificar"
    assert {c["cifrado"] for c in cliente.get("/api/conexiones").json()} == {
        "verificado",
        "sin_verificar",
    }


def test_sql_server_remoto_verificado_da_400_con_una_frase(cliente: TestClient) -> None:
    cuerpo = {**CUERPO, "motor": "sqlserver", "servidor": "db.ejemplo.test"}
    for ruta in ("/api/conexiones", "/api/conexiones/probar"):
        respuesta = cliente.post(ruta, json=cuerpo)
        assert respuesta.status_code == 400
        assert "Cifrada sin comprobar" in respuesta.json()["detalle"]
    assert cliente.get("/api/conexiones").json() == []


def test_con_el_cupo_lleno_la_api_responde_429(cliente: TestClient, config: Config) -> None:
    gestor: GestorConexiones = cliente.app.state.conexiones  # type: ignore[attr-defined]
    tomados = 0
    while gestor._cupo.acquire(blocking=False):
        tomados += 1
    try:
        respuesta = cliente.post("/api/conexiones/probar", json=CUERPO)
    finally:
        for _ in range(tomados):
            gestor._cupo.release()
    assert respuesta.status_code == 429
    assert respuesta.json() == {"detalle": "Hay otras conexiones en prueba; espere un momento."}
    assert cliente.post("/api/conexiones/probar", json=CUERPO).status_code == 200


def test_el_aviso_de_escritura_llega_en_probar_y_en_la_nota_al_abrir(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bd, "probar", lambda motor: True)
    monkeypatch.setattr(bd, "_puede_escribir", lambda conexion: True)
    probada = cliente.post("/api/conexiones/probar", json=CUERPO).json()
    assert probada["aviso"] == bd.AVISO_PUEDE_ESCRIBIR
    c = crear(cliente)
    info = abrir(cliente, c["id"], "pedidos", modo="parte", filas=3).json()
    assert info["nota"] == (
        "Se cargaron las primeras 3 filas; la tabla tiene más. " + bd.AVISO_PUEDE_ESCRIBIR
    )


def test_sin_permiso_de_escritura_no_hay_aviso(cliente: TestClient) -> None:
    assert cliente.post("/api/conexiones/probar", json=CUERPO).json()["aviso"] is None
    c = crear(cliente)
    assert abrir(cliente, c["id"], "pedidos", modo="completa").json()["nota"] is None


def test_la_nota_lista_las_columnas_renombradas(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy.engine import reflection
    from sqlalchemy.sql import sqltypes

    monkeypatch.setattr(
        reflection.Inspector,
        "get_columns",
        lambda *_, **__: [
            {"name": "id", "type": sqltypes.Integer()},
            {"name": "ID", "type": sqltypes.Integer()},
        ],
    )
    c = crear(cliente)
    info = abrir(cliente, c["id"], "pedidos", modo="completa").json()
    assert [col["nombre"] for col in info["columnas"]] == ["id", "ID_1"]
    assert info["nota"] == (
        "Se renombraron columnas que solo se distinguían por mayúsculas: «ID» pasó a «ID_1»."
    )


def test_una_copia_que_falla_a_mitad_no_deja_nada_abierto_y_cierra_lo_anterior(
    cliente: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ruta = tmp_path / "mala.sqlite"
    sqlite_con(
        ruta,
        ["CREATE TABLE t (n INTEGER)"],
        [("INSERT INTO t VALUES (?)", (i if i != 25 else "no es número",)) for i in range(30)],
    )
    monkeypatch.setattr(bd, "FILAS_POR_LOTE", 7)  # los lotes 1 a 3 se copian y el 4.º falla
    c = crear(cliente)
    cliente.app.state.conexiones.crear_motor = lambda *_: motor_sqlite(ruta)  # type: ignore[attr-defined]
    # Hay un archivo abierto antes de la copia que falla.
    previo = abrir(cliente, c["id"], "t", modo="parte", filas=5)
    assert previo.status_code == 200 and cliente.get("/api/dataset").status_code == 200
    respuesta = abrir(cliente, c["id"], "t", modo="completa")
    assert respuesta.status_code == 422
    assert "no coincide con el tipo" in respuesta.json()["detalle"]
    assert "no es número" not in respuesta.text
    # Ni el anterior ni uno parcial: no hay ningún archivo abierto.
    assert cliente.get("/api/dataset").status_code == 409
    assert cliente.get("/api/dataset/filas").status_code == 409


def test_un_tiempo_agotado_al_copiar_da_el_mensaje_propio_con_los_segundos(
    config: Config, cliente: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import psycopg.errors
    from sqlalchemy.exc import OperationalError

    def agotada(*_: object, **__: object) -> object:
        raise OperationalError("x", {}, psycopg.errors.QueryCanceled("statement timeout"))

    monkeypatch.setattr(bd, "_a_arrow_o_none", agotada)
    c = crear(cliente)
    respuesta = abrir(cliente, c["id"], "pedidos", modo="completa")
    assert respuesta.status_code == 502
    assert respuesta.json()["detalle"] == (
        f"La lectura de la tabla superó el tiempo máximo ({config.segundos_consulta_bd} segundos). "
        "Pruebe con una parte de la tabla o aumente TDS_SEGUNDOS_CONSULTA_BD."
    )


# --- el límite del script es el de la carga (R-1) ----------------------------------------------


@pytest.mark.parametrize(
    ("extra", "esperado"),
    [
        ({}, "LIMITE_FILAS = 5 "),  # sin modo: el de la configuración (filas_bd = 5)
        ({"modo": "parte"}, "LIMITE_FILAS = 5 "),
        ({"modo": "parte", "filas": 7}, "LIMITE_FILAS = 7 "),
        ({"modo": "completa"}, "LIMITE_FILAS = None "),
        ({"modo": "completa", "filas": 3}, "LIMITE_FILAS = None "),
    ],
)
def test_el_limite_del_script_coincide_con_las_filas_cargadas(
    cliente: TestClient, extra: dict[str, Any], esperado: str
) -> None:
    c = crear(cliente)
    info = abrir(cliente, c["id"], "pedidos", **extra).json()
    script = cliente.get("/api/pasos/script").json()["contenido"]
    assert esperado in script
    limite = esperado.split("=")[1].strip()
    assert info["filas"] == (12 if limite == "None" else min(int(limite), 12))


def test_preparar_carga_entrega_la_fuente_con_el_limite(config: Config, sqlite_ruta: Path) -> None:
    gestor = GestorConexiones(config, lambda *_: motor_sqlite(sqlite_ruta))
    conexion = gestor.crear(NuevaConexion(**CUERPO))
    pedido = AbrirTablaBD(conexion_id=conexion.id, esquema="main", tabla="pedidos", filas=7)
    carga = gestor.preparar_carga(pedido)
    assert carga.nombre == "Ventas" and carga.tabla == "main.pedidos"
    assert carga.fuente == FuenteBD("main", "pedidos", 7)


def test_si_abrir_falla_antes_de_cargar_el_motor_se_desecha(
    config: Config, sqlite_ruta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    motores: list[Engine] = []

    def fabrica(*_: Any) -> Engine:
        motores.append(motor_sqlite(sqlite_ruta))
        return motores[-1]

    desechados: list[Engine] = []
    real = Engine.dispose

    def dispose(self: Engine, *args: Any, **kwargs: Any) -> None:
        desechados.append(self)
        real(self, *args, **kwargs)

    monkeypatch.setattr(Engine, "dispose", dispose)

    def sin_conexion(_: Config) -> Any:
        raise RuntimeError("fallo antes de cargar")

    monkeypatch.setattr("app.servicios.dataset.abrir_conexion", sin_conexion)
    app = crear_app(config)
    app.state.conexiones = GestorConexiones(config, fabrica)
    conexion = app.state.conexiones.crear(NuevaConexion(**CUERPO))
    pedido = AbrirTablaBD(conexion_id=conexion.id, esquema="main", tabla="pedidos")
    desechados.clear()
    from app.api import dataset as api_dataset

    class Peticion:
        pass

    peticion = Peticion()
    peticion.app = app  # type: ignore[attr-defined]
    with pytest.raises(RuntimeError):
        api_dataset.abrir_bd(peticion, pedido)  # type: ignore[arg-type]
    assert motores and all(m in desechados for m in motores)

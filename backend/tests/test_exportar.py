"""Exportar las filas de un paso a CSV, Parquet o Excel (Fase 5).

Todos los datos son ficticios y se crean en `tmp_path`.
"""

import asyncio
import csv
import dataclasses
import datetime
import io
import os
import threading
import time
import types
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest
from fastapi.testclient import TestClient

from app.api import exportar as ruta_exportar
from app.config import Config
from app.errores import ArchivoInvalido, Cancelada, Ocupado, ParametroInvalido, SinDataset
from app.esquemas import MAX_FILAS_EXCEL, PasoFiltrar, TipoColumna
from app.main import crear_app
from app.motor.conexion import normalizar, tipo_contrato
from app.servicios import exportar as modulo_exportar
from app.servicios.dataset import GestorDataset
from tests.datos import escribir_csv, hacer_config

LENTA = "SELECT sum(i * i) FROM range(100000000000) t(i)"  # no termina en minutos

TABLA: dict[str, list[Any]] = {
    "id": [1, 2, 3, 4],
    "año": [2020, 2021, None, 2023],
    "descripción": ["café con leche", "ñandú", None, 'dice "hola", y sigue'],
    "precio": [1.5, 2.25, None, 1000000.125],
    "alta": [
        datetime.date(2020, 1, 31),
        datetime.date(2021, 2, 28),
        None,
        datetime.date(2023, 12, 1),
    ],
    "activo": [True, False, None, True],
}


@pytest.fixture(autouse=True)
def espera_corta(monkeypatch: pytest.MonkeyPatch) -> None:
    """Las pruebas que esperan `Ocupado` no tienen que esperar los 2 s del cupo."""
    monkeypatch.setattr(modulo_exportar, "SEGUNDOS_ESPERA_CUPO", 0.05)


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def cliente(config: Config) -> Iterator[TestClient]:
    base = f"http://127.0.0.1:{config.puerto}"
    cabeceras = {"X-TDS-Token": config.token, "Origin": config.origenes[0]}
    with TestClient(crear_app(config), base_url=base, headers=cabeceras) as c:
        yield c


@pytest.fixture
def abierto(cliente: TestClient, config: Config) -> TestClient:
    escribir_csv(TABLA, config.carpetas[0] / "Ventas Año.csv")
    r = cliente.post("/api/dataset", json={"archivo_id": "0/Ventas Año.csv"})
    assert r.status_code == 200, r.text
    return cliente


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


def _filas_del_paso(cliente: TestClient, paso: int | None) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"cantidad": 500, "orden": "id"}
    if paso is not None:
        params["paso"] = paso
    return list(cliente.get("/api/dataset/filas", params=params).json()["filas"])


def _leer_de_vuelta(
    ruta: Path, formato: str
) -> tuple[list[str], list[TipoColumna], list[tuple[Any, ...]]]:
    """(nombres, tipos del contrato, filas normalizadas ordenadas por id) del archivo exportado."""
    con = duckdb.connect(":memory:")
    try:
        if formato == "xlsx":
            con.execute("LOAD excel")
            origen = "read_xlsx(?, header = true)"
        else:
            origen = "read_csv(?, auto_detect = true)" if formato == "csv" else "read_parquet(?)"
        cursor = con.execute(f"SELECT * FROM {origen} ORDER BY id", [str(ruta)])
        nombres = [str(d[0]) for d in cursor.description]
        tipos = [tipo_contrato(str(d[1])) for d in cursor.description]
        filas = [tuple(normalizar(v) for v in f) for f in cursor.fetchall()]
    finally:
        con.close()
    return nombres, tipos, filas


def _guardar(tmp_path: Path, contenido: bytes, formato: str) -> Path:
    ruta = tmp_path / f"descargado.{formato}"
    ruta.write_bytes(contenido)
    return ruta


@pytest.mark.parametrize("formato", ["csv", "parquet", "xlsx"])
def test_exportar_el_origen_devuelve_las_mismas_filas_que_la_tabla(
    abierto: TestClient, tmp_path: Path, formato: str
) -> None:
    r = abierto.get("/api/exportar", params={"formato": formato, "paso": 0})
    assert r.status_code == 200, r.text
    nombres, tipos, filas = _leer_de_vuelta(_guardar(tmp_path, r.content, formato), formato)
    esperado = _filas_del_paso(abierto, 0)
    assert nombres == list(TABLA)  # tildes en los nombres de columna
    assert filas == [tuple(f[n] for n in nombres) for f in esperado]
    if formato != "xlsx":  # Excel guarda fechas y booleanos con otras marcas
        assert tipos == ["entero", "entero", "texto", "decimal", "fecha", "booleano"]
    assert filas[2][2] is None and filas[2][3] is None  # los nulos siguen siendo nulos
    assert filas[0][2] == "café con leche" and filas[3][2] == 'dice "hola", y sigue'


def test_el_tipo_de_contenido_de_cada_formato(abierto: TestClient) -> None:
    esperado = {
        "csv": "text/csv",
        "parquet": "application/vnd.apache.parquet",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }
    for formato, tipo in esperado.items():
        r = abierto.get("/api/exportar", params={"formato": formato})
        assert r.headers["content-type"].startswith(tipo)


@pytest.mark.parametrize("formato", ["csv", "parquet", "xlsx"])
def test_exportar_un_paso_intermedio_y_el_ultimo_por_defecto(
    abierto: TestClient, tmp_path: Path, formato: str
) -> None:
    abierto.post(
        "/api/pasos", json={"tipo": "filtrar", "columna": "id", "operador": "mayor", "valor": 1}
    )
    abierto.post(
        "/api/pasos", json={"tipo": "filtrar", "columna": "id", "operador": "menor", "valor": 4}
    )
    for paso, ids in ((0, [1, 2, 3, 4]), (1, [2, 3, 4]), (2, [2, 3]), (None, [2, 3])):
        params: dict[str, Any] = {"formato": formato}
        if paso is not None:
            params["paso"] = paso
        r = abierto.get("/api/exportar", params=params)
        assert r.status_code == 200
        _, _, filas = _leer_de_vuelta(_guardar(tmp_path, r.content, formato), formato)
        assert [f[0] for f in filas] == ids


def test_exportar_conserva_el_orden_de_la_tabla(abierto: TestClient, tmp_path: Path) -> None:
    r = abierto.get("/api/exportar", params={"formato": "csv"})
    lineas = r.text.splitlines()
    assert lineas[0].startswith("id,año,descripción")
    assert [linea.split(",")[0] for linea in lineas[1:5]] == ["1", "2", "3", "4"]


def test_el_paso_debe_existir(abierto: TestClient) -> None:
    r = abierto.get("/api/exportar", params={"formato": "csv", "paso": 3})
    assert r.status_code == 400 and "No existe el paso 3" in r.json()["detalle"]
    assert abierto.get("/api/exportar", params={"formato": "pdf"}).status_code == 422
    assert abierto.get("/api/exportar", params={"formato": "csv", "paso": -1}).status_code == 422
    assert abierto.get("/api/exportar", params={"formato": "csv", "paso": 51}).status_code == 422
    assert abierto.get("/api/exportar").status_code == 422


def test_sin_archivo_abierto_responde_409(cliente: TestClient) -> None:
    r = cliente.get("/api/exportar", params={"formato": "csv"})
    assert r.status_code == 409 and "No hay ningún archivo abierto" in r.json()["detalle"]


def test_la_exportacion_exige_el_token(config: Config) -> None:
    with TestClient(crear_app(config), base_url=f"http://127.0.0.1:{config.puerto}") as c:
        assert c.get("/api/exportar", params={"formato": "csv"}).status_code == 401


# --- nombre de la descarga -------------------------------------------------------------------


def test_el_nombre_de_la_descarga_lleva_el_archivo_el_paso_y_la_extension(
    abierto: TestClient,
) -> None:
    r = abierto.get("/api/exportar", params={"formato": "parquet", "paso": 0})
    disposicion = r.headers["content-disposition"]
    assert disposicion.startswith("attachment;")
    # Nombre con tilde (el espacio pasa a guion bajo): codificado según la RFC 5987.
    assert "filename*=utf-8''Ventas_A%C3%B1o_paso0.parquet" in disposicion


@pytest.mark.parametrize(
    ("nombre", "tabla", "paso", "formato", "esperado"),
    [
        ("ventas.csv", None, 2, "csv", "ventas_paso2.csv"),
        ("ventas.csv", "Hoja 1", 0, "xlsx", "ventas_Hoja_1_paso0.xlsx"),
        ("..\\..\\sistema/x.csv", None, 1, "csv", "x_paso1.csv"),
        ('a"b;c\r\nd.csv', None, 1, "csv", "a_b_c_d_paso1.csv"),
        ("café.csv", None, 1, "parquet", "café_paso1.parquet"),
        ("clientes", "public.pedidos", 3, "csv", "clientes_public_pedidos_paso3.csv"),
        ("...", None, 1, "csv", "datos_paso1.csv"),
        ("a" * 500 + ".csv", None, 1, "csv", "a" * 80 + "_paso1.csv"),
    ],
)
def test_nombre_de_descarga_saneado(
    nombre: str, tabla: str | None, paso: int, formato: str, esperado: str
) -> None:
    assert modulo_exportar.nombre_descarga(nombre, tabla, paso, formato) == esperado  # type: ignore[arg-type]


def test_el_nombre_de_descarga_nunca_tiene_caracteres_de_ruta_ni_de_cabecera(
    abierto: TestClient, config: Config
) -> None:
    escribir_csv({"id": [1]}, config.carpetas[0] / "x;y,z'w.csv")
    abierto.post("/api/dataset", json={"archivo_id": "0/x;y,z'w.csv"})
    r = abierto.get("/api/exportar", params={"formato": "csv"})
    disposicion = r.headers["content-disposition"]
    assert "x_y_z_w_paso0.csv" in disposicion
    assert "\n" not in disposicion and "/" not in disposicion and "\\" not in disposicion


# --- Excel: límite de filas ------------------------------------------------------------------


def test_excel_con_mas_filas_que_el_limite_responde_422(
    abierto: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert MAX_FILAS_EXCEL == 1_048_575
    monkeypatch.setattr(modulo_exportar, "MAX_FILAS_EXCEL", 3)
    r = abierto.get("/api/exportar", params={"formato": "xlsx"})
    assert r.status_code == 422
    assert r.json()["detalle"] == (
        "Excel admite hasta 3 filas: exporte en CSV o Parquet, o agregue un filtro."
    )
    # El mismo paso se exporta en los otros formatos, y con un filtro cabe en Excel.
    assert abierto.get("/api/exportar", params={"formato": "csv"}).status_code == 200
    abierto.post(
        "/api/pasos", json={"tipo": "filtrar", "columna": "id", "operador": "menor", "valor": 4}
    )
    assert abierto.get("/api/exportar", params={"formato": "xlsx"}).status_code == 200


def test_el_mensaje_de_excel_con_el_limite_real(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    g = hacer_gestor(config)
    escribir_csv(TABLA, config.carpetas[0] / "t.csv")
    g.abrir(config.carpetas[0] / "t.csv", None)
    monkeypatch.setattr(modulo_exportar, "MAX_FILAS_EXCEL", 3)
    with pytest.raises(ArchivoInvalido) as error:
        g.exportar("xlsx", None)
    assert "Excel admite hasta 3 filas" in error.value.detalle
    # No queda ninguna carpeta de salida.
    assert not list(modulo_exportar.carpeta_exportar(config).glob("*"))
    monkeypatch.undo()
    assert modulo_exportar.mensaje_excel() == (
        "Excel admite hasta 1.048.575 filas: exporte en CSV o Parquet, o agregue un filtro."
    )


# --- el temporal, la conexión principal y los errores ----------------------------------------


def test_el_archivo_temporal_se_borra_despues_de_enviarlo(
    abierto: TestClient, config: Config
) -> None:
    carpeta = modulo_exportar.carpeta_exportar(config)
    for formato in ("csv", "parquet", "xlsx"):
        assert abierto.get("/api/exportar", params={"formato": formato}).status_code == 200
        assert list(carpeta.glob("*")) == []


def test_un_error_al_exportar_no_deja_archivos_ni_texto_de_duckdb(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    g = hacer_gestor(config)
    escribir_csv(TABLA, config.carpetas[0] / "t.csv")
    g.abrir(config.carpetas[0] / "t.csv", None)

    def falla(*args: Any, **kwargs: Any) -> None:
        raise duckdb.InvalidInputException("detalle secreto de DuckDB C:\\ruta")

    monkeypatch.setattr(modulo_exportar, "escribir", falla)
    with pytest.raises(ArchivoInvalido) as error:
        g.exportar("csv", 0)
    assert "secreto" not in error.value.detalle and "DuckDB" not in error.value.detalle
    assert error.value.detalle.startswith("No se pudo exportar")
    assert not list(modulo_exportar.carpeta_exportar(config).glob("*"))
    assert g._cursores == {}


def test_exportar_no_desbloquea_la_conexion_principal(
    config: Config, hacer_gestor: Callable[..., GestorDataset], tmp_path: Path
) -> None:
    g = hacer_gestor(config)
    escribir_csv(TABLA, config.carpetas[0] / "t.csv")
    g.abrir(config.carpetas[0] / "t.csv", None)
    g.exportar("csv", 0).terminar()
    assert g._con is not None
    destino = str(tmp_path / "fuera.csv").replace("'", "''")
    with pytest.raises(duckdb.Error):
        g._con.execute(f"COPY (SELECT 1) TO '{destino}' (FORMAT csv)")
    assert not (tmp_path / "fuera.csv").exists()
    with pytest.raises(duckdb.Error):
        g._con.execute("SET enable_external_access = true")


def test_el_escritor_solo_puede_escribir_en_su_carpeta(config: Config, tmp_path: Path) -> None:
    salida = modulo_exportar.reservar_salida(config)
    escritor = modulo_exportar.abrir_escritor(config, salida, "csv")
    try:
        destino = str(tmp_path / "fuera.csv").replace("'", "''")
        with pytest.raises(duckdb.PermissionException):
            escritor.execute(f"COPY (SELECT 1) TO '{destino}' (FORMAT csv)")
        with pytest.raises(duckdb.PermissionException):
            escritor.execute("SELECT * FROM read_csv(?)", [str(tmp_path / "fuera.csv")])
        with pytest.raises(duckdb.Error):
            escritor.execute("SET allowed_directories = []")
        assert not (tmp_path / "fuera.csv").exists()
    finally:
        escritor.close()
        modulo_exportar.borrar_salida(salida)


def test_exportar_deja_la_carpeta_temporal_limpia_al_arrancar(config: Config) -> None:
    carpeta = modulo_exportar.carpeta_exportar(config)
    carpeta.mkdir(parents=True)
    (carpeta / "resto.csv").write_text("a", encoding="utf-8")
    GestorDataset(config)
    assert not carpeta.exists() or not list(carpeta.glob("*"))


def test_solo_una_exportacion_a_la_vez(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    g = hacer_gestor(config)
    escribir_csv(TABLA, config.carpetas[0] / "t.csv")
    g.abrir(config.carpetas[0] / "t.csv", None)
    dentro = threading.Event()
    soltar = threading.Event()
    escribir = modulo_exportar.escribir

    def lenta(*args: Any, **kwargs: Any) -> Any:
        dentro.set()
        assert soltar.wait(30)
        return escribir(*args, **kwargs)

    monkeypatch.setattr(modulo_exportar, "escribir", lenta)
    resultado: list[Any] = []
    hilo = threading.Thread(target=lambda: resultado.append(g.exportar("csv", 0)), daemon=True)
    hilo.start()
    try:
        assert dentro.wait(30)
        with pytest.raises(Ocupado) as error:
            g.exportar("csv", 0)
        assert error.value.estado == 429 and "exportación en curso" in error.value.detalle
    finally:
        soltar.set()
        hilo.join(timeout=30)
    resultado[0].terminar()
    # Cuando termina, se puede volver a exportar.
    g.exportar("csv", 0).terminar()


# --- tiempo máximo y cancelación -------------------------------------------------------------


def test_la_exportacion_tiene_tiempo_maximo(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    g = hacer_gestor(config, segundos_exportar=1)
    escribir_csv(TABLA, config.carpetas[0] / "t.csv")
    g.abrir(config.carpetas[0] / "t.csv", None)

    def lenta(escritor: duckdb.DuckDBPyConnection, *args: Any, **kwargs: Any) -> Any:
        escritor.execute(LENTA)

    monkeypatch.setattr(modulo_exportar, "escribir", lenta)
    hilos = threading.active_count()
    inicio = time.monotonic()
    with pytest.raises(ParametroInvalido) as error:
        g.exportar("csv", 0)
    assert time.monotonic() - inicio < 20
    assert error.value.detalle.startswith("La exportación tardó más de 1 segundo")
    assert "DuckDB" not in error.value.detalle
    assert threading.active_count() <= hilos
    assert g._cursores == {}
    assert not list(modulo_exportar.carpeta_exportar(config).glob("*"))
    monkeypatch.undo()
    g.exportar("csv", 0).terminar()  # sigue funcionando


@pytest.mark.parametrize("accion", ["cerrar", "abrir", "deshacer"])
def test_abrir_cerrar_o_deshacer_cortan_la_exportacion_en_curso(
    config: Config,
    hacer_gestor: Callable[..., GestorDataset],
    monkeypatch: pytest.MonkeyPatch,
    accion: str,
) -> None:
    g = hacer_gestor(config)
    escribir_csv(TABLA, config.carpetas[0] / "t.csv")
    g.abrir(config.carpetas[0] / "t.csv", None)
    g.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=1))
    dentro = threading.Event()

    def lenta(escritor: duckdb.DuckDBPyConnection, *args: Any, **kwargs: Any) -> Any:
        dentro.set()
        escritor.execute(LENTA)

    monkeypatch.setattr(modulo_exportar, "escribir", lenta)
    errores: list[BaseException] = []

    def exportar() -> None:
        try:
            g.exportar("csv", 1)
        except BaseException as error:
            errores.append(error)

    hilo = threading.Thread(target=exportar, daemon=True)
    hilo.start()
    try:
        assert dentro.wait(30)
        if accion == "cerrar":
            g.cerrar()
        elif accion == "abrir":
            g.abrir(config.carpetas[0] / "t.csv", None)
        else:
            g.deshacer_paso()
        hilo.join(timeout=30)
        assert not hilo.is_alive()
    finally:
        g.cerrar()  # corta lo que quede (E-013)
        hilo.join(timeout=30)
    assert len(errores) == 1 and isinstance(errores[0], SinDataset)
    assert "mientras se calculaba" in errores[0].detalle
    assert not list(modulo_exportar.carpeta_exportar(config).glob("*"))


def test_el_tiempo_maximo_corta_una_escritura_real_sin_dejar_archivos(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    """Sin simular nada: una tabla grande tarda más que el máximo y el lector de Arrow, cortado
    a mitad de la escritura, termina en el error de una frase."""
    grande = config.carpetas[0] / "grande.parquet"
    con = duckdb.connect(":memory:")
    try:
        destino = str(grande).replace("'", "''")
        con.execute(
            "COPY (SELECT i AS id, 'texto ñ ' || i AS t, i * 1.5 AS x, "
            "DATE '2020-01-01' + (i % 1000)::INT AS f, i % 2 = 0 AS b FROM range(15000000) t(i)) "
            f"TO '{destino}' (FORMAT parquet)"
        )
    finally:
        con.close()
    g = hacer_gestor(config, segundos_exportar=1)
    g.abrir(grande, None)
    inicio = time.monotonic()
    with pytest.raises(ParametroInvalido) as error:
        g.exportar("csv", 0)
    assert time.monotonic() - inicio < 20
    assert error.value.detalle.startswith("La exportación tardó más de 1 segundo")
    assert g._cursores == {}
    assert not list(modulo_exportar.carpeta_exportar(config).glob("*"))
    assert g.filas(0, 3, None, "asc").total == 15_000_000  # la tabla sigue respondiendo


# --- el cupo dura hasta borrar la carpeta (O-3) ------------------------------------------------


def _abrir_t(config: Config, hacer_gestor: Callable[..., GestorDataset]) -> GestorDataset:
    g = hacer_gestor(config)
    escribir_csv(TABLA, config.carpetas[0] / "t.csv")
    g.abrir(config.carpetas[0] / "t.csv", None)
    return g


def test_el_cupo_se_mantiene_hasta_terminar_y_terminar_es_idempotente(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    g = _abrir_t(config, hacer_gestor)
    archivo = g.exportar("csv", 0)
    assert archivo.ruta.exists()
    with pytest.raises(Ocupado):
        g.exportar("csv", 0)  # el archivo sigue sin borrarse: el cupo sigue tomado
    archivo.terminar()
    archivo.terminar()  # repetirlo no libera un segundo cupo
    assert not archivo.carpeta.exists()
    primero = g.exportar("csv", 0)
    with pytest.raises(Ocupado):
        g.exportar("csv", 0)
    primero.terminar()


def test_un_envio_colgado_no_retiene_el_cupo_para_siempre(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(modulo_exportar, "SEGUNDOS_MAX_ENVIO", 0.2)
    g = _abrir_t(config, hacer_gestor)
    archivo = g.exportar("csv", 0)  # nadie lo envía ni lo termina
    limite = time.monotonic() + 10
    while archivo.carpeta.exists() and time.monotonic() < limite:
        time.sleep(0.05)
    assert not archivo.carpeta.exists()
    g.exportar("csv", 0).terminar()  # el cupo se liberó


def test_al_exportar_se_borran_las_carpetas_viejas_y_no_las_recientes(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    g = _abrir_t(config, hacer_gestor)
    carpeta = modulo_exportar.carpeta_exportar(config)
    viejo, reciente, ajeno = (carpeta / n for n in ("exportar_viejo", "exportar_nuevo", "otra"))
    for d in (viejo, reciente, ajeno):
        d.mkdir(parents=True)
        (d / "datos.csv").write_text("a", encoding="utf-8")
    antes = time.time() - (modulo_exportar.MINUTOS_RESTO + 1) * 60
    os.utime(viejo, (antes, antes))
    os.utime(ajeno, (antes, antes))
    g.exportar("csv", 0).terminar()
    assert not viejo.exists()
    assert reciente.exists()
    assert ajeno.exists()  # solo se tocan las carpetas `exportar_*`


# --- validar antes de tomar el cupo (O-5) ------------------------------------------------------


def test_sin_archivo_o_con_un_paso_inexistente_no_se_toma_el_cupo_ni_se_crea_nada(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_debe_llamarse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("se preparó la exportación antes de validar")

    monkeypatch.setattr(modulo_exportar, "reservar_salida", no_debe_llamarse)
    monkeypatch.setattr(modulo_exportar, "abrir_escritor", no_debe_llamarse)
    g = hacer_gestor(config)
    with pytest.raises(SinDataset):
        g.exportar("csv", None)
    escribir_csv(TABLA, config.carpetas[0] / "t.csv")
    g.abrir(config.carpetas[0] / "t.csv", None)
    with pytest.raises(ParametroInvalido):
        g.exportar("csv", 3)
    assert not modulo_exportar.carpeta_exportar(config).exists()
    monkeypatch.undo()
    g.exportar("csv", 0).terminar()  # el cupo no quedó tomado


# --- inyección de fórmulas en el CSV (S-1) -----------------------------------------------------

PELIGROSOS = ['=HYPERLINK("http://ejemplo.invalido","x")', "@SUM(1)", "-5", "+1", "\t=1", "\r=1"]


def _tabla_con_formulas() -> dict[str, list[Any]]:
    return {
        "id": list(range(1, 9)),
        "texto": [*PELIGROSOS, "hola", "a-b=c"],
        "n": [-5, 5, 0, 3, -1, 7, 8, -9],
    }


def test_el_csv_neutraliza_las_formulas_solo_en_las_columnas_de_texto(
    cliente: TestClient, config: Config
) -> None:
    escribir_csv(_tabla_con_formulas(), config.carpetas[0] / "f.csv")
    assert cliente.post("/api/dataset", json={"archivo_id": "0/f.csv"}).status_code == 200
    r = cliente.get("/api/exportar", params={"formato": "csv", "paso": 0})
    assert r.status_code == 200
    filas = list(csv.reader(io.StringIO(r.text, newline="")))
    assert filas[0] == ["id", "texto", "n"]
    por_id = {int(f[0]): f for f in filas[1:]}
    esperado = [f"'{p}" for p in PELIGROSOS] + ["hola", "a-b=c"]  # solo si empieza por el peligro
    assert [por_id[i][1] for i in range(1, 9)] == esperado
    assert [por_id[i][2] for i in range(1, 9)] == ["-5", "5", "0", "3", "-1", "7", "8", "-9"]


def test_parquet_no_cambia_los_valores_de_texto(
    cliente: TestClient, config: Config, tmp_path: Path
) -> None:
    escribir_csv(_tabla_con_formulas(), config.carpetas[0] / "f.csv")
    cliente.post("/api/dataset", json={"archivo_id": "0/f.csv"})
    r = cliente.get("/api/exportar", params={"formato": "parquet", "paso": 0})
    _, _, filas = _leer_de_vuelta(_guardar(tmp_path, r.content, "parquet"), "parquet")
    assert [f[1] for f in filas] == [*PELIGROSOS, "hola", "a-b=c"]


def test_el_csv_neutraliza_tambien_los_nombres_de_columna_peligrosos(
    cliente: TestClient, config: Config
) -> None:
    """El encabezado del CSV también es una celda que una hoja de cálculo puede evaluar."""
    escribir_csv(
        {"=suma": [1, 2], "@total": ["a", "b"], "normal": [3, 4]}, config.carpetas[0] / "c.csv"
    )
    assert cliente.post("/api/dataset", json={"archivo_id": "0/c.csv"}).status_code == 200
    r = cliente.get("/api/exportar", params={"formato": "csv", "paso": 0})
    assert r.status_code == 200
    encabezado = next(csv.reader(io.StringIO(r.text, newline="")))
    assert encabezado == ["'=suma", "'@total", "normal"]


def test_el_csv_neutraliza_un_enum_y_no_repite_encabezados() -> None:
    """S-6: un ENUM llega a Arrow como diccionario de texto.

    S-7: «=a» y «'=a» no comparten el nombre del encabezado.
    """
    import duckdb
    import pyarrow

    con = duckdb.connect()
    con.execute("CREATE TYPE estado AS ENUM ('=a', 'ok')")
    tabla = con.sql(
        "SELECT CAST(v AS estado) AS e, 'x' AS \"=a\", 'y' AS \"'=a\" "
        "FROM (VALUES ('=a'), ('ok')) t(v)"
    ).to_arrow_table()
    assert pyarrow.types.is_dictionary(tabla.schema.field("e").type)
    seleccion = modulo_exportar._seleccion_csv(tabla.schema)
    con.register("lote", tabla)
    filas = con.sql(f"SELECT {seleccion} FROM lote").fetchall()  # noqa: S608
    columnas = [d[0] for d in con.sql(f"SELECT {seleccion} FROM lote").description]  # noqa: S608
    con.close()
    assert sorted(f[0] for f in filas) == ["'=a", "ok"]
    assert columnas == ["e", "'=a", "'=a_2"]


# --- la persona cancela la descarga o pide otra justo al terminar (auditoría de rendimiento) ---


def _escritura_lenta(
    monkeypatch: pytest.MonkeyPatch,
) -> threading.Event:
    """`escribir` queda en una consulta que no termina sola; devuelve el aviso de que empezó."""
    dentro = threading.Event()

    def lenta(escritor: duckdb.DuckDBPyConnection, *args: Any, **kwargs: Any) -> Any:
        dentro.set()
        escritor.execute(LENTA)

    monkeypatch.setattr(modulo_exportar, "escribir", lenta)
    return dentro


def test_cancelar_corta_la_escritura_libera_el_cupo_y_no_deja_archivos(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    g = _abrir_t(config, hacer_gestor)
    dentro = _escritura_lenta(monkeypatch)
    cancelado = threading.Event()
    errores: list[BaseException] = []

    def exportar() -> None:
        try:
            g.exportar("xlsx", 0, cancelado)
        except BaseException as error:
            errores.append(error)

    hilo = threading.Thread(target=exportar, daemon=True)
    hilo.start()
    assert dentro.wait(30)
    inicio = time.monotonic()
    cancelado.set()
    hilo.join(timeout=30)
    assert not hilo.is_alive() and time.monotonic() - inicio < 10
    assert len(errores) == 1 and isinstance(errores[0], Cancelada)
    assert errores[0].detalle == "Se canceló la exportación." and errores[0].estado == 409
    assert g._cursores == {}
    assert not list(modulo_exportar.carpeta_exportar(config).glob("*"))
    monkeypatch.undo()
    g.exportar("csv", 0).terminar()  # el cupo quedó libre


def test_cancelar_antes_de_empezar_tambien_corta(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el aviso ya está activo antes de que empiece la consulta, se repite hasta cortarla
    (DuckDB ignora la interrupción de una consulta que todavía no empezó, E-025)."""
    g = _abrir_t(config, hacer_gestor)
    _escritura_lenta(monkeypatch)
    cancelado = threading.Event()
    cancelado.set()
    with pytest.raises(Cancelada):
        g.exportar("csv", 0, cancelado)
    assert not list(modulo_exportar.carpeta_exportar(config).glob("*"))


class _PedidoFalso:
    """Lo que la ruta usa de `Request`: el gestor y si el navegador cortó."""

    def __init__(self, gestor: GestorDataset, cortar: threading.Event) -> None:
        self.app = types.SimpleNamespace(state=types.SimpleNamespace(gestor=gestor))
        self._cortar = cortar

    async def is_disconnected(self) -> bool:
        return self._cortar.is_set()


def test_la_ruta_cancela_la_exportacion_cuando_el_navegador_corta(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    g = _abrir_t(config, hacer_gestor)
    dentro = _escritura_lenta(monkeypatch)
    cortar = threading.Event()
    pedido = _PedidoFalso(g, cortar)

    async def correr() -> None:
        tarea = asyncio.ensure_future(
            ruta_exportar.exportar(pedido, "csv", 0)  # type: ignore[arg-type]
        )
        assert await asyncio.to_thread(dentro.wait, 30)
        cortar.set()  # el navegador cortó
        with pytest.raises(Cancelada):
            await asyncio.wait_for(tarea, 10)

    asyncio.run(correr())
    assert not list(modulo_exportar.carpeta_exportar(config).glob("*"))
    monkeypatch.undo()
    g.exportar("csv", 0).terminar()  # el cupo quedó libre


def test_si_el_navegador_corta_justo_al_terminar_no_retiene_el_cupo(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    g = _abrir_t(config, hacer_gestor)
    cortar = threading.Event()
    cortar.set()  # cortó antes de que la ruta mire: la exportación (rápida) puede terminar igual

    async def correr() -> None:
        with pytest.raises(Cancelada):
            await ruta_exportar.exportar(
                _PedidoFalso(g, cortar),  # type: ignore[arg-type]
                "csv",
                0,
            )

    asyncio.run(correr())
    assert not list(modulo_exportar.carpeta_exportar(config).glob("*"))
    g.exportar("csv", 0).terminar()


def test_un_pedido_justo_despues_de_terminar_espera_el_cupo_en_vez_de_dar_429(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(modulo_exportar, "SEGUNDOS_ESPERA_CUPO", 5.0)
    g = _abrir_t(config, hacer_gestor)
    anterior = g.exportar("csv", 0)
    # La anterior termina de enviarse (y libera el cupo) un momento después del pedido nuevo.
    temporizador = threading.Timer(0.3, anterior.terminar)
    temporizador.start()
    try:
        g.exportar("csv", 0).terminar()
    finally:
        temporizador.join()


def test_terminar_libera_el_cupo_aunque_no_pueda_borrar_la_carpeta(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    g = _abrir_t(config, hacer_gestor)
    archivo = g.exportar("csv", 0)

    def falla(_: Path) -> None:
        raise OSError("disco")

    monkeypatch.setattr(modulo_exportar, "borrar_salida", falla)
    with pytest.raises(OSError):
        archivo.terminar()
    monkeypatch.undo()
    g.exportar("csv", 0).terminar()  # el cupo ya estaba libre
    modulo_exportar.borrar_salida(archivo.carpeta)


# --- revisión de seguridad del tramo final (S-1, S-2) ---------------------------------------------


def test_a_lo_sumo_un_pedido_espera_el_cupo_y_los_demas_reciben_429_enseguida(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Muchos pedidos a la vez no dejan bloqueados muchos hilos del servidor durante la espera."""
    monkeypatch.setattr(modulo_exportar, "SEGUNDOS_ESPERA_CUPO", 2.0)
    g = _abrir_t(config, hacer_gestor)
    tomado = g.exportar("csv", 0)  # el cupo queda tomado
    esperando = threading.Thread(target=lambda: pytest.raises(Ocupado, modulo_exportar.tomar_cupo))
    esperando.start()
    # Sin tiempos fijos (E-037): se espera a que el primero ocupe de verdad el lugar de espera.
    limite = time.monotonic() + 10
    while modulo_exportar._ESPERA.acquire(blocking=False):
        modulo_exportar._ESPERA.release()
        assert time.monotonic() < limite, "el primer pedido nunca empezó a esperar"
        time.sleep(0.01)
    inicio = time.monotonic()
    with pytest.raises(Ocupado):
        modulo_exportar.tomar_cupo()
    assert time.monotonic() - inicio < 0.5
    esperando.join(timeout=10)
    tomado.terminar()
    g.exportar("csv", 0).terminar()


def test_si_se_cancela_la_ruta_el_archivo_que_termina_despues_se_borra_y_libera_el_cupo(
    config: Config, hacer_gestor: Callable[..., GestorDataset], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si la corrutina de la ruta se cancela (por ejemplo, al cerrar el servidor) mientras el hilo
    escribe, el archivo que el hilo termina igual no queda esperando el temporizador de 600 s."""
    g = _abrir_t(config, hacer_gestor)
    dentro = threading.Event()
    soltar = threading.Event()
    escribir = modulo_exportar.escribir

    def lenta(*args: Any, **kwargs: Any) -> Any:
        dentro.set()
        assert soltar.wait(30)  # trabajo en Python: la interrupción de DuckDB no lo corta
        return escribir(*args, **kwargs)

    monkeypatch.setattr(modulo_exportar, "escribir", lenta)

    async def correr() -> None:
        tarea = asyncio.ensure_future(
            ruta_exportar.exportar(_PedidoFalso(g, threading.Event()), "csv", 0)  # type: ignore[arg-type]
        )
        assert await asyncio.to_thread(dentro.wait, 30)
        tarea.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarea
        soltar.set()
        # El hilo termina y entrega el archivo: alguien tiene que borrarlo y liberar el cupo.
        limite = time.monotonic() + 10
        while list(modulo_exportar.carpeta_exportar(config).glob("exportar_*")):
            assert time.monotonic() < limite, "la carpeta temporal quedó"
            await asyncio.sleep(0.05)

    asyncio.run(correr())
    monkeypatch.undo()
    g.exportar("csv", 0).terminar()  # el cupo quedó libre

"""Rutas /api/pasos y el parámetro `paso` de /api/dataset: contrato y errores de una frase."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.esquemas import MAX_PASOS
from app.main import crear_app
from tests.datos import escribir_csv, hacer_config


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def cliente(config: Config) -> Iterator[TestClient]:
    base = f"http://127.0.0.1:{config.puerto}"
    cabeceras = {"X-TDS-Token": config.token, "Origin": config.origenes[0]}
    with TestClient(crear_app(config), base_url=base, headers=cabeceras) as c:
        yield c


TABLA: dict[str, list[Any]] = {
    "id": [1, 2, 3, 4, 5, 6],
    "region": ["Norte", "Sur", "Norte", "Este", "Sur", "Norte"],
    "monto": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
}


@pytest.fixture
def abierto(cliente: TestClient, config: Config) -> TestClient:
    escribir_csv(TABLA, config.carpetas[0] / "v.csv")
    assert cliente.post("/api/dataset", json={"archivo_id": "0/v.csv"}).status_code == 200
    return cliente


def _agregar(cliente: TestClient, cuerpo: dict[str, Any]) -> Any:
    return cliente.post("/api/pasos", json=cuerpo)


def test_sin_archivo_abierto_todas_las_rutas_de_pasos_dan_409(cliente: TestClient) -> None:
    respuestas = [
        cliente.get("/api/pasos"),
        _agregar(cliente, {"tipo": "filtrar", "columna": "a", "operador": "vacio"}),
        cliente.delete("/api/pasos/ultimo"),
        cliente.delete("/api/pasos"),
    ]
    for r in respuestas:
        assert r.status_code == 409
        assert "No hay ningún archivo abierto" in r.json()["detalle"]


def test_agregar_consultar_y_deshacer_un_paso(abierto: TestClient) -> None:
    viaje = abierto.get("/api/pasos").json()
    assert viaje["pasos"] == [] and viaje["origen"]["filas"] == 6

    r = _agregar(abierto, {"tipo": "filtrar", "columna": "monto", "operador": "mayor", "valor": 25})
    assert r.status_code == 200
    paso = r.json()["pasos"][0]
    assert paso["indice"] == 1
    assert paso["descripcion"] == "Filtrar: monto mayor que 25"
    assert (paso["filas_antes"], paso["filas_despues"]) == (6, 4)
    assert paso["paso"] == {"tipo": "filtrar", "columna": "monto", "operador": "mayor", "valor": 25}
    assert abierto.get("/api/pasos").json() == r.json()

    # Por defecto las consultas miran el último paso; paso=0 es el origen.
    ultimo = abierto.get("/api/dataset/filas", params={"orden": "id"}).json()
    assert ultimo["total"] == 4 and [f["id"] for f in ultimo["filas"]] == [3, 4, 5, 6]
    origen = abierto.get("/api/dataset/filas", params={"paso": 0, "orden": "id"}).json()
    assert origen["total"] == 6
    assert abierto.get("/api/dataset/perfil").json()["filas"] == 4
    assert abierto.get("/api/dataset/perfil", params={"paso": 0}).json()["filas"] == 6
    grafico = abierto.get(
        "/api/dataset/grafico", params={"tipo": "barras", "x": "region", "paso": 1}
    ).json()
    assert sorted(grafico["puntos"]) == [["Este", 1], ["Norte", 2], ["Sur", 1]]
    assert abierto.get("/api/dataset").json()["filas"] == 6  # la información sigue siendo el origen

    r = abierto.delete("/api/pasos/ultimo")
    assert r.status_code == 200 and r.json()["pasos"] == []
    assert abierto.get("/api/dataset/filas").json()["total"] == 6
    r = abierto.delete("/api/pasos/ultimo")
    assert r.status_code == 400 and r.json()["detalle"] == "No hay pasos que deshacer."


def test_cada_tipo_de_paso_se_acepta_por_la_api(abierto: TestClient, config: Config) -> None:
    escribir_csv({"id": [1, 2, 3], "nota": ["a", "b", "c"]}, config.carpetas[0] / "n.csv")
    cuerpos: list[dict[str, Any]] = [
        {"tipo": "filtrar", "columna": "monto", "operador": "mayor_igual", "valor": "10"},
        {"tipo": "cambiar_tipo", "columna": "id", "nuevo_tipo": "texto"},
        {"tipo": "limpiar_nulos", "columnas": ["monto"], "accion": "rellenar", "valor": 0},
        {"tipo": "renombrar", "columna": "monto", "nuevo_nombre": "importe"},
        {
            "tipo": "columna_calculada",
            "nombre": "doble",
            "izquierda": "importe",
            "operador": "multiplicacion",
            "derecha_numero": 2,
        },
        {
            "tipo": "unir",
            "archivo_id": "0/n.csv",
            "columna_izquierda": "id",
            "columna_derecha": "id",
        },
    ]
    for i, cuerpo in enumerate(cuerpos, start=1):
        r = _agregar(abierto, cuerpo)
        if cuerpo["tipo"] == "unir":
            # `id` es texto desde el paso 2 y el otro archivo lo tiene entero: no son comparables.
            assert r.status_code == 400 and "no son comparables" in r.json()["detalle"]
        else:
            assert r.status_code == 200, r.text
            assert r.json()["pasos"][-1]["indice"] == i
    abierto.delete("/api/pasos")
    r = _agregar(
        abierto,
        {
            "tipo": "unir",
            "archivo_id": "0/n.csv",
            "columna_izquierda": "id",
            "columna_derecha": "id",
        },
    )
    assert r.status_code == 200
    assert r.json()["pasos"][0]["columnas_agregadas"] == ["nota"]
    r = _agregar(
        abierto,
        {
            "tipo": "agrupar",
            "por": ["region"],
            "agregaciones": [{"funcion": "suma", "columna": "monto"}, {"funcion": "conteo"}],
        },
    )
    assert r.status_code == 200
    assert [c["nombre"] for c in r.json()["pasos"][-1]["columnas"]] == [
        "region",
        "suma_monto",
        "conteo",
    ]
    assert abierto.delete("/api/pasos").json()["pasos"] == []


def test_un_paso_con_datos_invalidos_responde_400_con_una_frase(abierto: TestClient) -> None:
    r = _agregar(abierto, {"tipo": "filtrar", "columna": "nada", "operador": "igual", "valor": 1})
    assert r.status_code == 400
    assert r.json() == {"detalle": "No existe la columna «nada» en el paso anterior."}
    r = _agregar(abierto, {"tipo": "filtrar", "columna": "id", "operador": "igual", "valor": "x"})
    assert r.status_code == 400 and "no sirve para la columna «id»" in r.json()["detalle"]
    assert abierto.get("/api/pasos").json()["pasos"] == []


def test_el_paso_sql_por_la_api(abierto: TestClient) -> None:
    r = _agregar(abierto, {"tipo": "sql", "consulta": "select id from anterior where id > 4"})
    assert r.status_code == 200
    assert r.json()["pasos"][0]["filas_despues"] == 2
    assert abierto.get("/api/dataset/filas", params={"paso": 1}).status_code == 200
    mala = _agregar(abierto, {"tipo": "sql", "consulta": "select * from read_csv('x.csv')"})
    assert mala.status_code == 400 and "LINE" not in mala.json()["detalle"]
    larga = _agregar(abierto, {"tipo": "sql", "consulta": "select " + "1" * 10_000})
    assert larga.status_code == 422


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"tipo": "no_existe"},
        {"tipo": "filtrar", "columna": "id"},
        {"tipo": "filtrar", "columna": "id", "operador": "como_sea"},
        {"tipo": "agrupar", "por": ["id"], "agregaciones": [{"funcion": "mediana"}]},
        {"tipo": "cambiar_tipo", "columna": "id", "nuevo_tipo": "texto; DROP TABLE datos"},
        {"tipo": "filtrar", "columna": "id", "operador": "igual", "valor": {"a": 1}},
        {"tipo": "filtrar", "columna": "id", "operador": "igual", "valor": [1]},
    ],
)
def test_un_cuerpo_que_no_cumple_el_contrato_responde_422_sin_repetir_el_valor(
    abierto: TestClient, cuerpo: dict[str, Any]
) -> None:
    r = _agregar(abierto, cuerpo)
    assert r.status_code == 422
    assert "DROP TABLE" not in r.text and "mediana" not in r.text
    assert abierto.get("/api/pasos").json()["pasos"] == []


def test_agrupar_sin_columnas_da_una_sola_fila_con_el_resumen(abierto: TestClient) -> None:
    r = _agregar(abierto, {"tipo": "agrupar", "agregaciones": [{"funcion": "conteo"}]})
    assert r.status_code == 200
    assert r.json()["pasos"][0]["filas_despues"] == 1
    filas = abierto.get("/api/dataset/filas").json()["filas"]
    assert filas == [{"conteo": 6}]


def test_un_paso_fuera_de_rango_responde_400_de_una_frase(abierto: TestClient) -> None:
    for ruta, extra in (
        ("/api/dataset/filas", {}),
        ("/api/dataset/perfil", {}),
        ("/api/dataset/grafico", {"tipo": "barras", "x": "region"}),
    ):
        r = abierto.get(ruta, params={**extra, "paso": 3})
        assert r.status_code == 400
        assert (
            r.json()["detalle"]
            == "No existe el paso 3: todavía no hay pasos, solo el origen (paso 0)."
        )
    _agregar(abierto, {"tipo": "filtrar", "columna": "id", "operador": "vacio"})
    r = abierto.get("/api/dataset/filas", params={"paso": 2})
    assert r.json()["detalle"] == "No existe el paso 2: el viaje tiene 1 paso."
    # Más del máximo, o negativo, lo rechaza el contrato.
    for paso in (MAX_PASOS + 1, -1):
        assert abierto.get("/api/dataset/filas", params={"paso": paso}).status_code == 422


def test_el_paso_51_responde_400(abierto: TestClient) -> None:
    cuerpo = {"tipo": "filtrar", "columna": "id", "operador": "mayor_igual", "valor": 1}
    for _ in range(MAX_PASOS):
        assert _agregar(abierto, cuerpo).status_code == 200
    r = _agregar(abierto, cuerpo)
    assert r.status_code == 400 and "máximo de 50 pasos" in r.json()["detalle"]
    assert len(abierto.get("/api/pasos").json()["pasos"]) == MAX_PASOS
    assert abierto.get("/api/dataset/filas").json()["total"] == 6


def test_los_errores_no_muestran_texto_de_duckdb_ni_rutas(
    abierto: TestClient, config: Config
) -> None:
    textos = []
    textos.append(
        _agregar(
            abierto,
            {
                "tipo": "unir",
                "archivo_id": "0/no_hay.csv",
                "columna_izquierda": "id",
                "columna_derecha": "id",
            },
        ).text
    )
    textos.append(
        _agregar(abierto, {"tipo": "renombrar", "columna": "id", "nuevo_nombre": "x\ny"}).text
    )
    for texto in textos:
        for prohibido in ("Error", "Binder", "Catalog", "Traceback", str(config.carpetas[0])):
            assert prohibido not in texto, texto


def test_abrir_otro_archivo_quita_los_pasos(abierto: TestClient, config: Config) -> None:
    _agregar(abierto, {"tipo": "filtrar", "columna": "id", "operador": "mayor", "valor": 3})
    escribir_csv({"a": [1, 2]}, config.carpetas[0] / "o.csv")
    assert abierto.post("/api/dataset", json={"archivo_id": "0/o.csv"}).status_code == 200
    assert abierto.get("/api/pasos").json()["pasos"] == []
    assert abierto.get("/api/dataset/filas").json()["total"] == 2


def test_las_rutas_de_pasos_exigen_token_y_origen(abierto: TestClient, config: Config) -> None:
    sin_token = {"Origin": config.origenes[0], "X-TDS-Token": "otro"}
    assert abierto.get("/api/pasos", headers=sin_token).status_code == 401
    assert abierto.delete("/api/pasos", headers=sin_token).status_code == 401
    origen_ajeno = {"Origin": "http://ejemplo.invalid", "X-TDS-Token": config.token}
    assert abierto.delete("/api/pasos/ultimo", headers=origen_ajeno).status_code == 403
    assert (
        abierto.post(
            "/api/pasos",
            json={"tipo": "filtrar", "columna": "id", "operador": "vacio"},
            headers=origen_ajeno,
        ).status_code
        == 403
    )

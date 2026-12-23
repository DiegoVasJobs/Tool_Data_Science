"""Excel: hojas, elección de hoja y detección de tipos propia."""

import copy
import dataclasses
import datetime
import zipfile
from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest

from app.conectores import excel
from app.config import Config, cargar_config
from app.errores import ArchivoInvalido, SinDataset
from app.esquemas import InfoDataset
from app.servicios.dataset import GestorDataset
from tests.datos import escribir_xlsx, hacer_config, tabla_ficticia, xlsx_con_filas


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def gestor(config: Config) -> Iterator[GestorDataset]:
    g = GestorDataset(config)
    yield g
    g.cerrar()


def _tipos(info: InfoDataset) -> dict[str, str]:
    return {c.nombre: c.tipo for c in info.columnas}


def test_hojas_en_orden(config: Config) -> None:
    ruta = escribir_xlsx(
        tabla_ficticia(5), config.carpetas[0] / "h.xlsx", "Zeta", ("Alfa", "Medio")
    )
    assert excel.hojas(ruta, config.max_excel_descomprimido) == ["Zeta", "Alfa", "Medio"]


def test_hojas_de_un_archivo_que_no_es_excel(config: Config) -> None:
    ruta = config.carpetas[0] / "no.xlsx"
    ruta.write_bytes(b"texto plano")
    with pytest.raises(ArchivoInvalido, match="no es un Excel válido") as error:
        excel.hojas(ruta, config.max_excel_descomprimido)
    assert str(ruta.parent) not in error.value.detalle


def test_por_defecto_abre_la_primera_hoja_y_se_puede_elegir_otra(
    gestor: GestorDataset, config: Config
) -> None:
    libro_ruta = xlsx_con_filas(config.carpetas[0] / "dos.xlsx", ["a"], [[1], [2]], "Primera")
    from openpyxl import load_workbook

    libro = load_workbook(libro_ruta)
    segunda = libro.create_sheet("Segunda")
    segunda.append(["x", "y"])
    segunda.append(["u", 10])
    segunda.append(["v", 20])
    segunda.append(["w", 30])
    libro.save(libro_ruta)

    primera = gestor.abrir(libro_ruta, None)
    assert primera.tabla == "Primera" and primera.filas == 2
    elegida = gestor.abrir(libro_ruta, "Segunda")
    assert elegida.tabla == "Segunda" and elegida.filas == 3
    assert [c.nombre for c in elegida.columnas] == ["x", "y"]


def test_hoja_inexistente(gestor: GestorDataset, config: Config) -> None:
    ruta = xlsx_con_filas(config.carpetas[0] / "a.xlsx", ["a"], [[1]])
    with pytest.raises(ArchivoInvalido, match="no tiene la hoja «Otra»") as error:
        gestor.abrir(ruta, "Otra")
    assert str(ruta.parent) not in error.value.detalle


def test_primera_fila_con_celdas_vacias_no_rompe_los_tipos(
    gestor: GestorDataset, config: Config
) -> None:
    """El fallo de `read_xlsx` visto en el spike: la primera fila de datos tiene celdas vacías."""
    ruta = xlsx_con_filas(
        config.carpetas[0] / "vacias.xlsx",
        ["entero", "decimal", "texto", "fecha", "logico"],
        [
            [None, None, None, None, None],
            [1, 1.5, "a", datetime.date(2024, 1, 5), True],
            [2, 2.25, "b", datetime.date(2024, 2, 6), False],
            [None, 3.0, None, None, True],
        ],
    )
    info = gestor.abrir(ruta, None)
    assert _tipos(info) == {
        "entero": "entero",
        "decimal": "decimal",
        "texto": "texto",
        "fecha": "fecha",
        "logico": "booleano",
    }
    filas = gestor.filas(0, 10, None, "asc").filas
    assert filas[0] == {k: None for k in _tipos(info)}
    assert filas[1] == {
        "entero": 1,
        "decimal": 1.5,
        "texto": "a",
        "fecha": "2024-01-05",
        "logico": True,
    }
    assert filas[3]["entero"] is None and filas[3]["fecha"] is None
    assert filas[3]["logico"] is True and filas[2]["logico"] is False


def test_fila_vacia_en_medio_no_corta_la_lectura(gestor: GestorDataset, config: Config) -> None:
    ruta = xlsx_con_filas(config.carpetas[0] / "hueco.xlsx", ["a"], [[1], [None], [3]])
    assert gestor.abrir(ruta, None).filas == 3


def test_numeros_guardados_como_texto(gestor: GestorDataset, config: Config) -> None:
    ruta = xlsx_con_filas(
        config.carpetas[0] / "textos.xlsx",
        ["enteros", "decimales", "mezcla", "ceros"],
        [["10", "1.5", "10", "007x"], [" 20 ", "2", "abc", "008"], ["30", None, "30", None]],
    )
    info = gestor.abrir(ruta, None)
    assert _tipos(info) == {
        "enteros": "entero",
        "decimales": "decimal",
        "mezcla": "texto",
        "ceros": "texto",
    }
    filas = gestor.filas(0, 10, None, "asc").filas
    assert [f["enteros"] for f in filas] == [10, 20, 30]
    assert [f["decimales"] for f in filas] == [1.5, 2.0, None]
    assert [f["mezcla"] for f in filas] == ["10", "abc", "30"]


def test_enteros_muy_grandes_pasan_a_decimal_sin_perder_filas(
    gestor: GestorDataset, config: Config
) -> None:
    ruta = xlsx_con_filas(
        config.carpetas[0] / "grandes.xlsx", ["n"], [["99999999999999999999"], ["5"]]
    )
    assert _tipos(gestor.abrir(ruta, None)) == {"n": "decimal"}


def test_fechas_con_y_sin_hora(gestor: GestorDataset, config: Config) -> None:
    ruta = xlsx_con_filas(
        config.carpetas[0] / "fechas.xlsx",
        ["dia", "momento", "texto_iso", "solo_numeros"],
        [
            [datetime.date(2024, 3, 1), datetime.datetime(2024, 3, 1, 10, 30), "2024-03-01", 45000],
            [datetime.date(2024, 3, 2), datetime.datetime(2024, 3, 2, 0, 0), "2024-03-02", 45001],
        ],
    )
    info = gestor.abrir(ruta, None)
    assert _tipos(info) == {
        "dia": "fecha",
        "momento": "fecha",
        "texto_iso": "fecha",
        "solo_numeros": "entero",
    }
    filas = gestor.filas(0, 10, None, "asc").filas
    assert [f["dia"] for f in filas] == ["2024-03-01", "2024-03-02"]
    assert filas[0]["momento"] == "2024-03-01T10:30:00"
    assert [f["texto_iso"] for f in filas] == ["2024-03-01", "2024-03-02"]
    assert [f["solo_numeros"] for f in filas] == [45000, 45001]


def test_fechas_cuando_la_primera_celda_esta_vacia(gestor: GestorDataset, config: Config) -> None:
    ruta = xlsx_con_filas(
        config.carpetas[0] / "fechas2.xlsx",
        ["dia"],
        [[None], [None], [datetime.date(2024, 5, 17)], [datetime.date(2024, 5, 18)]],
    )
    assert _tipos(gestor.abrir(ruta, None)) == {"dia": "fecha"}
    assert gestor.filas(0, 10, None, "asc").filas[-1] == {"dia": "2024-05-18"}


def test_booleanos_en_espanol(gestor: GestorDataset, config: Config) -> None:
    ruta = xlsx_con_filas(
        config.carpetas[0] / "logicos.xlsx",
        ["si_no", "verdad", "ingles", "mixto"],
        [
            ["Sí", "VERDADERO", "TRUE", "sí"],
            ["no", "falso", "false", "quizás"],
            ["SÍ", "Verdadero", None, "no"],
            [None, "Falso", "False", "no"],
        ],
    )
    info = gestor.abrir(ruta, None)
    assert _tipos(info) == {
        "si_no": "booleano",
        "verdad": "booleano",
        "ingles": "booleano",
        "mixto": "texto",
    }
    filas = gestor.filas(0, 10, None, "asc").filas
    assert [f["si_no"] for f in filas] == [True, False, True, None]
    assert [f["verdad"] for f in filas] == [True, False, True, False]
    assert [f["ingles"] for f in filas] == [True, False, None, False]


def test_una_columna_de_ceros_y_unos_sigue_siendo_entero(
    gestor: GestorDataset, config: Config
) -> None:
    ruta = xlsx_con_filas(config.carpetas[0] / "bin.xlsx", ["b"], [[0], [1], [1]])
    assert _tipos(gestor.abrir(ruta, None)) == {"b": "entero"}


def test_columna_totalmente_vacia_es_texto_con_nulos(gestor: GestorDataset, config: Config) -> None:
    ruta = xlsx_con_filas(config.carpetas[0] / "vacia.xlsx", ["a", "b"], [[1, None], [2, None]])
    info = gestor.abrir(ruta, None)
    assert _tipos(info) == {"a": "entero", "b": "texto"}
    assert gestor.perfil().columnas[1].nulos == 2


def test_nombres_de_columna_con_comillas(gestor: GestorDataset, config: Config) -> None:
    ruta = xlsx_con_filas(config.carpetas[0] / "n.xlsx", ['a "b"', "c;d"], [[1, "x"], [2, "y"]])
    info = gestor.abrir(ruta, None)
    assert [c.nombre for c in info.columnas] == ['a "b"', "c;d"]


def test_sin_la_extension_excel_el_mensaje_indica_como_prepararla(
    config: Config, tmp_path: Path
) -> None:
    ruta = xlsx_con_filas(config.carpetas[0] / "a.xlsx", ["a"], [[1]])
    con = duckdb.connect(
        ":memory:",
        config={
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
            "extension_directory": str(tmp_path / "sin_extensiones"),
        },
    )
    try:
        with pytest.raises(ArchivoInvalido, match=r"uv run python -m app\.preparar"):
            excel.cargar(con, ruta, None, config.max_excel_descomprimido)
    finally:
        con.close()


def test_excel_que_pasa_el_tope_descomprimido_se_rechaza_antes_de_abrir(config: Config) -> None:
    ruta = xlsx_con_filas(config.carpetas[0] / "grande.xlsx", ["a"], [[i] for i in range(500)])
    tope_bajo = dataclasses.replace(config, max_excel_descomprimido=1000)
    with pytest.raises(ArchivoInvalido, match="demasiado grande para abrirlo") as error:
        excel.hojas(ruta, tope_bajo.max_excel_descomprimido)
    assert str(ruta.parent) not in error.value.detalle
    g = GestorDataset(tope_bajo)
    try:
        with pytest.raises(ArchivoInvalido, match="demasiado grande para abrirlo"):
            g.abrir(ruta, None)
        with pytest.raises(SinDataset):
            g.info()
    finally:
        g.cerrar()


def test_excel_con_tamano_declarado_falso_se_rechaza_por_los_bytes_reales(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El zip declara tamaños pequeños, pero descomprime más que el tope: se corta al contar."""
    ruta = xlsx_con_filas(config.carpetas[0] / "mentira.xlsx", ["a"], [[i] for i in range(500)])
    tope = 1000
    original = zipfile.ZipFile.infolist

    def declarar_poco(self: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
        copias = [copy.copy(entrada) for entrada in original(self)]
        for entrada in copias:
            entrada.file_size = 1
        return copias

    # Control: con los tamaños declarados verdaderos, el tope bajo ya lo rechaza.
    with pytest.raises(ArchivoInvalido, match="demasiado grande para abrirlo"):
        excel.hojas(ruta, tope)
    # Con tamaños declarados falsos, la suma declarada pasa y solo cuentan los bytes reales.
    with monkeypatch.context() as parche:
        parche.setattr(zipfile.ZipFile, "infolist", declarar_poco)
        with pytest.raises(ArchivoInvalido, match="demasiado grande para abrirlo") as error:
            excel.hojas(ruta, tope)
        assert str(ruta.parent) not in error.value.detalle
        # Con un tope holgado, el mismo archivo con tamaños falsos sí se abre.
        assert excel.hojas(ruta, 10 * 1024**2) == ["datos"]


def test_xlsx_que_no_es_zip_es_archivo_invalido(config: Config) -> None:
    ruta = config.carpetas[0] / "falso.xlsx"
    ruta.write_bytes(b"esto no es un zip")
    with pytest.raises(ArchivoInvalido, match="no es un Excel válido"):
        excel.hojas(ruta, config.max_excel_descomprimido)


def test_tope_de_excel_por_variable_de_entorno(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TDS_MAX_EXCEL_DESCOMPRIMIDO", "12345")
    assert cargar_config(tmp_path / "d").max_excel_descomprimido == 12345
    for invalido in ("", "abc", "-5", "0"):
        monkeypatch.setenv("TDS_MAX_EXCEL_DESCOMPRIMIDO", invalido)
        assert cargar_config(tmp_path / "d").max_excel_descomprimido == 2 * 1024**3


# --- límites conscientes de la detección de tipos (_sondear); se fijan, no se cambian ---------


def test_limite_fecha_se_decide_con_la_primera_celda_no_vacia(
    gestor: GestorDataset, config: Config
) -> None:
    """Si la primera celda de la columna es un número y las siguientes fechas, queda entero."""
    fecha = datetime.date(2024, 1, 5)
    ruta = xlsx_con_filas(
        config.carpetas[0] / "mixta.xlsx",
        ["mixta", "solo_fechas"],
        [[45296, fecha], [fecha, fecha], [fecha, fecha]],
    )
    tipos = _tipos(gestor.abrir(ruta, None))
    assert tipos["solo_fechas"] == "fecha"
    assert tipos["mixta"] != "fecha"


def test_limite_solo_se_sondean_cuatro_filas_distintas(
    gestor: GestorDataset, config: Config
) -> None:
    """Las columnas de fechas cuya primera celda está en una quinta fila distinta no se
    sondean (_MAX_SONDEOS = 4) y quedan como números."""
    assert excel._MAX_SONDEOS == 4
    fecha = datetime.date(2024, 1, 5)
    # La columna `c<i>` empieza en la fila i: 5 filas de inicio distintas.
    filas = [[fecha if fila >= i else None for i in range(5)] for fila in range(5)]
    ruta = xlsx_con_filas(config.carpetas[0] / "cinco.xlsx", [f"c{i}" for i in range(5)], filas)
    tipos = _tipos(gestor.abrir(ruta, None))
    assert [tipos[f"c{i}"] for i in range(5)] == ["fecha"] * 4 + ["entero"]


def test_limite_columna_solo_con_no_y_si_es_booleana(gestor: GestorDataset, config: Config) -> None:
    ruta = xlsx_con_filas(
        config.carpetas[0] / "nosi.xlsx", ["respuesta"], [["no"], ["sí"], ["no"], [None]]
    )
    assert _tipos(gestor.abrir(ruta, None))["respuesta"] == "booleano"
    gestor.cerrar()
    solo_no = xlsx_con_filas(config.carpetas[0] / "solono.xlsx", ["respuesta"], [["no"], ["no"]])
    assert _tipos(gestor.abrir(solo_no, None))["respuesta"] == "booleano"

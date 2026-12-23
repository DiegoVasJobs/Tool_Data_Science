"""Formatos de archivo: TSV, JSON, JSON por líneas y Feather (datos ficticios creados aquí)."""

from collections.abc import Callable, Iterator
from pathlib import Path

import pyarrow
import pyarrow.feather
import pytest

from app.conectores import archivos, cargar
from app.config import Config
from app.errores import ArchivoInvalido, ParametroInvalido
from app.servicios.dataset import GestorDataset
from tests.datos import (
    Tabla,
    escribir_feather,
    escribir_json,
    escribir_jsonl,
    escribir_tsv,
    hacer_config,
    tabla_ficticia,
)

TIPOS_ESPERADOS = {
    "id": "entero",
    "lote": "entero",
    "monto": "decimal",
    "categoria": "texto",
    "texto": "texto",
    "fecha": "fecha",
    "activo": "booleano",
}


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def gestor(config: Config) -> Iterator[GestorDataset]:
    g = GestorDataset(config)
    yield g
    g.cerrar()


@pytest.mark.parametrize(
    ("extension", "escribir"),
    [
        (".tsv", escribir_tsv),
        (".json", escribir_json),
        (".jsonl", escribir_jsonl),
        (".ndjson", escribir_jsonl),
        (".feather", escribir_feather),
        (".arrow", escribir_feather),
    ],
)
def test_formato_nuevo_abre_con_tipos_correctos(
    config: Config,
    gestor: GestorDataset,
    extension: str,
    escribir: Callable[[Tabla, Path], Path],
) -> None:
    tabla = tabla_ficticia(50)
    ruta = escribir(tabla, config.carpetas[0] / f"datos{extension}")
    info = gestor.abrir(ruta, None)
    assert info.filas == 50
    assert info.tabla is None
    assert {c.nombre: c.tipo for c in info.columnas} == TIPOS_ESPERADOS
    # Los valores llegan completos: la suma de `id` es la de 1..50.
    assert gestor._con is not None
    assert gestor._con.execute("SELECT sum(id) FROM datos").fetchall()[0][0] == 1275


def test_tsv_no_confunde_comas_dentro_del_texto(config: Config, gestor: GestorDataset) -> None:
    ruta = config.carpetas[0] / "a.tsv"
    ruta.write_text("nombre\tvalor\nuno, dos\t1\ntres\t2\n", encoding="utf-8")
    info = gestor.abrir(ruta, None)
    assert [c.nombre for c in info.columnas] == ["nombre", "valor"]
    assert gestor._con is not None
    assert gestor._con.execute("SELECT nombre FROM datos ORDER BY valor").fetchall() == [
        ("uno, dos",),
        ("tres",),
    ]


def test_json_anidado_llega_como_texto_json(config: Config, gestor: GestorDataset) -> None:
    ruta = config.carpetas[0] / "anidado.json"
    ruta.write_text(
        '[{"id": 1, "dir": {"ciudad": "Lima", "cp": 15}, "etiquetas": ["a", "b"], "nulo": null},'
        ' {"id": 2, "dir": {"ciudad": "Cusco", "cp": 8}, "etiquetas": [], "nulo": null}]',
        encoding="utf-8",
    )
    info = gestor.abrir(ruta, None)
    assert {c.nombre: c.tipo for c in info.columnas} == {
        "id": "entero",
        "dir": "texto",
        "etiquetas": "texto",
        "nulo": "texto",
    }
    assert gestor._con is not None
    filas = gestor._con.execute(
        "SELECT dir, etiquetas, typeof(dir), nulo FROM datos ORDER BY id"
    ).fetchall()
    assert filas == [
        ('{"ciudad":"Lima","cp":15}', '["a","b"]', "VARCHAR", None),
        ('{"ciudad":"Cusco","cp":8}', "[]", "VARCHAR", None),
    ]


def test_jsonl_anidado_tambien_llega_como_texto(config: Config, gestor: GestorDataset) -> None:
    ruta = config.carpetas[0] / "anidado.jsonl"
    ruta.write_text('{"id": 1, "p": {"x": 1}}\n{"id": 2, "p": {"x": 2}}\n', encoding="utf-8")
    info = gestor.abrir(ruta, None)
    assert {c.nombre: c.tipo for c in info.columnas} == {"id": "entero", "p": "texto"}


def test_feather_anidado_llega_como_texto(config: Config, gestor: GestorDataset) -> None:
    ruta = config.carpetas[0] / "anidado.feather"
    pyarrow.feather.write_feather(
        pyarrow.table({"id": [1, 2], "lista": [[1, 2], [3]], "reg": [{"a": 1}, {"a": 2}]}),
        str(ruta),
    )
    info = gestor.abrir(ruta, None)
    assert {c.nombre: c.tipo for c in info.columnas} == {
        "id": "entero",
        "lista": "texto",
        "reg": "texto",
    }
    assert gestor._con is not None
    assert gestor._con.execute("SELECT lista FROM datos ORDER BY id").fetchall() == [
        ("[1,2]",),
        ("[3]",),
    ]


@pytest.mark.parametrize(
    ("nombre", "contenido", "causa"),
    [
        ("malo.json", b'[{"a": 1}, {"a": ', "el formato no es válido"),
        ("malo.jsonl", b'{"a": 1}\n{"a": \n', "el formato no es válido"),
        ("dañado.feather", b"esto no es un archivo feather", "no es un archivo Feather válido"),
        ("dañado.arrow", b"ARROW1\x00\x00basura", "no es un archivo Feather válido"),
    ],
)
def test_archivo_mal_formado_da_error_claro_sin_ruta(
    config: Config, gestor: GestorDataset, nombre: str, contenido: bytes, causa: str
) -> None:
    ruta = config.carpetas[0] / nombre
    ruta.write_bytes(contenido)
    with pytest.raises(ArchivoInvalido, match=causa) as error:
        gestor.abrir(ruta, None)
    assert error.value.estado == 422
    assert str(ruta.parent) not in error.value.detalle
    assert nombre in error.value.detalle


def test_json_vacio_da_error_claro(config: Config, gestor: GestorDataset) -> None:
    ruta = config.carpetas[0] / "vacio.json"
    ruta.write_text("[]", encoding="utf-8")
    with pytest.raises(ArchivoInvalido, match="no tiene (filas|columnas)") as error:
        gestor.abrir(ruta, None)
    assert error.value.estado == 422


def test_json_de_cero_bytes_da_error_claro(config: Config, gestor: GestorDataset) -> None:
    ruta = config.carpetas[0] / "cero.json"
    ruta.write_bytes(b"")
    with pytest.raises(ArchivoInvalido, match="vacío o no existe"):
        gestor.abrir(ruta, None)


@pytest.mark.parametrize("nombre", ["a.tsv", "a.json", "a.jsonl", "a.feather"])
def test_formato_sin_hojas_no_ofrece_tablas(config: Config, nombre: str) -> None:
    ruta = config.carpetas[0] / nombre
    ruta.write_text("x", encoding="utf-8")
    with pytest.raises(ParametroInvalido, match="no tiene hojas ni tablas"):
        cargar.tablas(ruta, config)


@pytest.mark.parametrize(
    ("nombre", "formato"),
    [
        ("a.tsv", "tsv"),
        ("a.json", "json"),
        ("a.jsonl", "jsonl"),
        ("a.ndjson", "jsonl"),
        ("a.feather", "feather"),
        ("a.arrow", "feather"),
        ("a.sqlite", "sqlite"),
        ("a.sqlite3", "sqlite"),
        ("a.db", "sqlite"),
        ("a.duckdb", "duckdb"),
    ],
)
def test_listar_ofrece_las_extensiones_nuevas_con_su_formato(
    config: Config, nombre: str, formato: str
) -> None:
    (config.carpetas[0] / nombre).write_bytes(b"x")
    assert [(a.nombre, a.formato) for a in archivos.listar(config)] == [(nombre, formato)]

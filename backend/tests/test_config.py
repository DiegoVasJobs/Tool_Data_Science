"""Configuración: carpetas cuyo nombre DuckDB interpretaría como patrón de archivos."""

import os
from pathlib import Path

import pytest

from app.config import cargar_config


@pytest.mark.parametrize("nombre", ["datos[2024]", "datos*", "dat?os"])
def test_carpeta_de_datos_con_comodines_se_rechaza(tmp_path: Path, nombre: str) -> None:
    # DuckDB expande * ? [ ] en las rutas de read_csv/read_parquet: con esos caracteres en la
    # carpeta, abrir fallaría o leería otros archivos. Se rechaza al arrancar, con un mensaje claro.
    carpeta = tmp_path / nombre
    with pytest.raises(ValueError, match="no puede usarse"):
        cargar_config(carpeta)


def test_carpeta_extra_con_comodines_se_ignora(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    buena = tmp_path / "extra_buena"
    mala = tmp_path / "extra[1]"
    buena.mkdir()
    mala.mkdir()
    monkeypatch.setenv("TDS_CARPETAS_EXTRA", f"{buena}{os.pathsep}{mala}")
    config = cargar_config(tmp_path / "datos")
    assert buena.resolve() in config.carpetas
    assert mala.resolve() not in config.carpetas


def test_carpeta_normal_se_acepta(tmp_path: Path) -> None:
    config = cargar_config(tmp_path / "datos")
    assert config.carpetas[0] == (tmp_path / "datos").resolve()


def test_los_tiempos_maximos_de_lectura_salen_del_entorno(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    por_defecto = cargar_config(tmp_path / "datos")
    assert (por_defecto.segundos_consulta, por_defecto.segundos_columnas) == (60, 15)
    monkeypatch.setenv("TDS_SEGUNDOS_CONSULTA", "7")
    monkeypatch.setenv("TDS_SEGUNDOS_COLUMNAS", "3")
    config = cargar_config(tmp_path / "datos")
    assert (config.segundos_consulta, config.segundos_columnas) == (7, 3)
    monkeypatch.setenv("TDS_SEGUNDOS_CONSULTA", "-1")
    monkeypatch.setenv("TDS_SEGUNDOS_COLUMNAS", "abc")
    config = cargar_config(tmp_path / "datos")
    assert (config.segundos_consulta, config.segundos_columnas) == (60, 15)


@pytest.mark.parametrize("variable", ["TDS_MEMORIA_DUCKDB", "TDS_MAX_TEMP_DUCKDB"])
@pytest.mark.parametrize("valor", ["", "mucho", "2", "GB", "-1GB", "2 PB", "2GB; DROP", "1.5.2GB"])
def test_los_limites_de_duckdb_invalidos_usan_el_valor_por_defecto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str, valor: str
) -> None:
    por_defecto = cargar_config(tmp_path / "datos")
    monkeypatch.setenv(variable, valor)
    config = cargar_config(tmp_path / "datos")
    assert config.memoria_duckdb == por_defecto.memoria_duckdb
    assert config.max_temp_duckdb == por_defecto.max_temp_duckdb


@pytest.mark.parametrize("valor", ["512MB", "4gb", "1.5GiB", " 8 tb ", "100KB"])
def test_los_limites_de_duckdb_validos_se_aceptan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, valor: str
) -> None:
    monkeypatch.setenv("TDS_MEMORIA_DUCKDB", valor)
    monkeypatch.setenv("TDS_MAX_TEMP_DUCKDB", valor)
    config = cargar_config(tmp_path / "datos")
    assert config.memoria_duckdb == valor.strip()
    assert config.max_temp_duckdb == valor.strip()

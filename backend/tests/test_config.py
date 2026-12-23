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

"""GestorDataset: abrir CSV, Parquet y Excel; filas, perfil y gráficos contra cálculos en numpy."""

import datetime
import math
import time
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pytest

from app.config import Config
from app.errores import ArchivoInvalido, ParametroInvalido, SinDataset
from app.esquemas import PerfilColumna
from app.servicios.dataset import GestorDataset
from tests.datos import (
    Tabla,
    escribir_csv,
    escribir_parquet,
    escribir_xlsx,
    hacer_config,
    tabla_ficticia,
)

FILAS = 2000
TIPOS = {
    "id": "entero",
    "lote": "entero",
    "monto": "decimal",
    "categoria": "texto",
    "texto": "texto",
    "fecha": "fecha",
    "activo": "booleano",
}
ESCRITORES: dict[str, Callable[[Tabla, Path], Path]] = {
    "csv": escribir_csv,
    "parquet": escribir_parquet,
    "xlsx": escribir_xlsx,
}


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def gestor(config: Config) -> Iterator[GestorDataset]:
    g = GestorDataset(config)
    yield g
    g.cerrar()


@pytest.fixture(scope="module")
def tabla() -> Tabla:
    return tabla_ficticia(FILAS)


@pytest.fixture
def abierto(gestor: GestorDataset, config: Config, tabla: Tabla) -> GestorDataset:
    gestor.abrir(escribir_csv(tabla, config.carpetas[0] / "datos.csv"), None)
    return gestor


# --- abrir ---------------------------------------------------------------------------------


@pytest.mark.parametrize("formato", ["csv", "parquet", "xlsx"])
def test_abre_cada_formato_con_los_mismos_tipos(
    gestor: GestorDataset, config: Config, tabla: Tabla, formato: str
) -> None:
    ruta = ESCRITORES[formato](tabla, config.carpetas[0] / f"datos.{formato}")
    info = gestor.abrir(ruta, None)
    assert info.nombre == f"datos.{formato}"
    assert info.filas == FILAS
    assert {c.nombre: c.tipo for c in info.columnas} == TIPOS
    assert info.tabla == ("datos" if formato == "xlsx" else None)
    assert gestor.info() == info


@pytest.mark.parametrize("formato", ["csv", "parquet", "xlsx"])
def test_los_valores_coinciden_en_cada_formato(
    gestor: GestorDataset, config: Config, tabla: Tabla, formato: str
) -> None:
    gestor.abrir(ESCRITORES[formato](tabla, config.carpetas[0] / f"datos.{formato}"), None)
    pagina = gestor.filas(0, 5, None, "asc")
    assert pagina.total == FILAS
    for i, fila in enumerate(pagina.filas):
        esperado = {
            k: (v.isoformat() if isinstance(v, datetime.date) else v)
            for k, v in ((k, tabla[k][i]) for k in tabla)
        }
        assert fila == pytest.approx(esperado)


def test_la_ruta_va_como_parametro_no_en_el_sql(gestor: GestorDataset, config: Config) -> None:
    """Un nombre de archivo con comillas y punto y coma se abre sin problema ni inyección."""
    ruta = escribir_csv({"a": [1, 2]}, config.carpetas[0] / "a'; DROP TABLE datos; --.csv")
    assert gestor.abrir(ruta, None).filas == 2


def test_sin_archivo_abierto_lanza_sin_dataset(gestor: GestorDataset) -> None:
    for llamada in (
        gestor.info,
        gestor.perfil,
        lambda: gestor.filas(0, 10, None, "asc"),
        lambda: gestor.grafico("barras", "a", None, "conteo"),
    ):
        with pytest.raises(SinDataset):
            llamada()


def test_abrir_otro_cierra_el_anterior(gestor: GestorDataset, config: Config) -> None:
    carpeta = config.carpetas[0]
    gestor.abrir(escribir_csv({"a": [1, 2, 3]}, carpeta / "uno.csv"), None)
    primera = gestor._con
    info = gestor.abrir(escribir_csv({"b": ["x", "y"]}, carpeta / "dos.csv"), None)
    assert [c.nombre for c in info.columnas] == ["b"]
    assert gestor.info().nombre == "dos.csv"
    with pytest.raises(Exception, match="(?i)closed|connection"):
        assert primera is not None
        primera.execute("SELECT 1")


def test_cerrar_deja_sin_dataset(abierto: GestorDataset) -> None:
    abierto.cerrar()
    with pytest.raises(SinDataset):
        abierto.info()


def test_si_falla_abrir_no_queda_un_archivo_a_medias(gestor: GestorDataset, config: Config) -> None:
    carpeta = config.carpetas[0]
    gestor.abrir(escribir_csv({"a": [1]}, carpeta / "bueno.csv"), None)
    malo = carpeta / "malo.parquet"
    malo.write_bytes(b"esto no es parquet")
    with pytest.raises(ArchivoInvalido):
        gestor.abrir(malo, None)
    with pytest.raises(SinDataset):
        gestor.info()


@pytest.mark.parametrize(
    ("nombre", "contenido", "frase"),
    [
        ("vacio.csv", b"", "vacío"),
        ("solo_encabezado.csv", b"a,b\n", "no tiene filas"),
        ("binario.csv", b"\x00\x01\xff\xfe\x80 basura\n\x00\xff", "formato no es válido"),
        ("falso.parquet", b"no es parquet", "formato no es válido"),
        ("falso.xlsx", b"no es excel", "no es un Excel válido"),
        ("notas.txt", b"hola", "no se puede abrir"),
    ],
)
def test_archivo_invalido_con_mensaje_claro_y_sin_ruta(
    gestor: GestorDataset, config: Config, nombre: str, contenido: bytes, frase: str
) -> None:
    ruta = config.carpetas[0] / nombre
    ruta.write_bytes(contenido)
    with pytest.raises(ArchivoInvalido) as error:
        gestor.abrir(ruta, None)
    mensaje = error.value.detalle
    assert mensaje.startswith("No se pudo leer el archivo")
    assert frase in mensaje
    assert nombre in mensaje
    assert str(ruta.parent) not in mensaje
    assert "pytest" not in mensaje


def test_archivo_inexistente_sin_ruta_en_el_mensaje(gestor: GestorDataset, config: Config) -> None:
    ruta = config.carpetas[0] / "no_existe.csv"
    with pytest.raises(ArchivoInvalido) as error:
        gestor.abrir(ruta, None)
    assert str(ruta.parent) not in error.value.detalle


# --- filas ---------------------------------------------------------------------------------


def _orden_esperado(valores: list[Any], desc: bool) -> list[Any]:
    """Valores ordenados con nulos al final y desempate por posición, como en el contrato."""
    indices = [i for i, v in enumerate(valores) if v is not None]
    indices.sort(key=lambda i: (valores[i], i), reverse=False)
    if desc:
        indices.sort(key=lambda i: (valores[i], -i), reverse=True)
    resto = [i for i, v in enumerate(valores) if v is None]
    return indices + resto


@pytest.mark.parametrize("columna", ["monto", "categoria", "fecha", "lote"])
@pytest.mark.parametrize("direccion", ["asc", "desc"])
def test_filas_ordena_con_nulos_al_final_y_desempate_estable(
    abierto: GestorDataset, tabla: Tabla, columna: str, direccion: str
) -> None:
    desc = direccion == "desc"
    esperado = _orden_esperado(tabla[columna], desc)
    pagina = abierto.filas(0, 500, columna, "desc" if desc else "asc")  # type: ignore[arg-type]
    ids = [f["id"] for f in pagina.filas]
    assert ids == [tabla["id"][i] for i in esperado[:500]]
    # Segunda página: continúa sin repetir ni saltar filas.
    segunda = abierto.filas(500, 500, columna, "desc" if desc else "asc")  # type: ignore[arg-type]
    assert [f["id"] for f in segunda.filas] == [tabla["id"][i] for i in esperado[500:1000]]


def test_los_nulos_van_al_final_en_ambas_direcciones(abierto: GestorDataset) -> None:
    for direccion in ("asc", "desc"):
        filas = abierto.filas(0, 500, "monto", direccion).filas  # type: ignore[arg-type]
        filas += abierto.filas(500, 500, "monto", direccion).filas  # type: ignore[arg-type]
        filas += abierto.filas(1000, 500, "monto", direccion).filas  # type: ignore[arg-type]
        filas += abierto.filas(1500, 500, "monto", direccion).filas  # type: ignore[arg-type]
        montos = [f["monto"] for f in filas]
        primer_nulo = montos.index(None)
        assert all(m is None for m in montos[primer_nulo:])
        assert primer_nulo == FILAS - FILAS // 20


def test_filas_sin_orden_sigue_el_orden_del_archivo(abierto: GestorDataset) -> None:
    assert [f["id"] for f in abierto.filas(10, 3, None, "asc").filas] == [11, 12, 13]


@pytest.mark.parametrize(
    "orden", ["no_existe", 'monto"', "monto; DROP TABLE datos", '"monto"', "monto --", "MONTO", ""]
)
def test_filas_rechaza_columna_inexistente_o_con_comillas(
    abierto: GestorDataset, orden: str
) -> None:
    with pytest.raises(ParametroInvalido, match="No existe la columna"):
        abierto.filas(0, 10, orden, "asc")
    assert abierto.filas(0, 1, None, "asc").total == FILAS  # la tabla sigue intacta


def test_filas_ordena_por_una_columna_con_comillas_y_espacios_en_el_nombre(
    gestor: GestorDataset, config: Config
) -> None:
    tabla_rara: Tabla = {'a "b"; c': [3, 1, 2], "otra col": ["x", "y", "z"]}
    gestor.abrir(escribir_csv(tabla_rara, config.carpetas[0] / "raro.csv"), None)
    pagina = gestor.filas(0, 10, 'a "b"; c', "asc")
    assert [f['a "b"; c'] for f in pagina.filas] == [1, 2, 3]


def test_filas_fechas_iso_y_decimales_no_finitos_como_none(
    gestor: GestorDataset, config: Config
) -> None:
    ruta = config.carpetas[0] / "raros.csv"
    ruta.write_text(
        "d,t,x\n2024-01-05,2024-01-05 10:30:00,1.5\n2024-01-06,2024-01-06 00:00:00,nan\n"
        "2024-01-07,2024-01-07 08:00:00,inf\n",
        encoding="utf-8",
    )
    info = gestor.abrir(ruta, None)
    assert [c.tipo for c in info.columnas] == ["fecha", "fecha", "decimal"]
    filas = gestor.filas(0, 10, None, "asc").filas
    assert [f["d"] for f in filas] == ["2024-01-05", "2024-01-06", "2024-01-07"]
    assert filas[0]["t"] == "2024-01-05T10:30:00"
    assert [f["x"] for f in filas] == [1.5, None, None]


# --- perfil --------------------------------------------------------------------------------


def _perfil_por_nombre(gestor: GestorDataset) -> dict[str, PerfilColumna]:
    return {c.nombre: c for c in gestor.perfil().columnas}


@pytest.mark.parametrize("columna", ["id", "lote", "monto"])
def test_perfil_numerico_coincide_con_numpy(
    abierto: GestorDataset, tabla: Tabla, columna: str
) -> None:
    valores = np.array([v for v in tabla[columna] if v is not None], dtype=float)
    p = _perfil_por_nombre(abierto)[columna]
    assert p.nulos == FILAS - len(valores)
    assert p.unicos == len(set(valores.tolist()))
    assert p.min == valores.min()
    assert p.max == valores.max()
    assert p.media == pytest.approx(valores.mean(), rel=1e-9)
    assert p.frecuentes is None
    esperado, bordes = np.histogram(valores, bins=30)
    assert p.histograma is not None
    assert p.histograma.bordes == pytest.approx(bordes.tolist(), rel=1e-12)
    assert p.histograma.conteos == esperado.tolist()


def test_el_histograma_de_enteros_en_los_bordes_coincide_con_numpy(abierto: GestorDataset) -> None:
    """`lote` va de 0 a 300 (múltiplo de 30): hay muchos valores justo en un borde."""
    p = _perfil_por_nombre(abierto)["lote"]
    assert p.histograma is not None
    assert p.histograma.bordes[1] == 10.0
    assert sum(p.histograma.conteos) == FILAS - p.nulos


@pytest.mark.parametrize("columna", ["categoria", "texto", "activo"])
def test_perfil_texto_y_booleano_coincide_con_cuenta_independiente(
    abierto: GestorDataset, tabla: Tabla, columna: str
) -> None:
    valores = [v for v in tabla[columna] if v is not None]
    p = _perfil_por_nombre(abierto)[columna]
    assert p.nulos == FILAS - len(valores)
    assert p.unicos == len(set(valores))
    assert p.min is None and p.max is None and p.media is None and p.histograma is None
    esperado = sorted(Counter(valores).items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    assert p.frecuentes is not None
    assert [(f.valor, f.conteo) for f in p.frecuentes] == esperado


def test_perfil_de_fechas(abierto: GestorDataset, tabla: Tabla) -> None:
    valores = [v for v in tabla["fecha"] if v is not None]
    p = _perfil_por_nombre(abierto)["fecha"]
    assert p.min == min(valores).isoformat()
    assert p.max == max(valores).isoformat()
    assert p.unicos == len(set(valores))
    assert p.media is None and p.histograma is None and p.frecuentes is None


def test_perfil_total_de_filas(abierto: GestorDataset) -> None:
    assert abierto.perfil().filas == FILAS


def test_perfil_con_columna_toda_nula_o_constante_no_divide_por_cero(
    gestor: GestorDataset, config: Config
) -> None:
    ruta = config.carpetas[0] / "casos.csv"
    ruta.write_text("constante,vacia\n7,\n7,\n7,\n", encoding="utf-8")
    gestor.abrir(ruta, None)
    perfil = _perfil_por_nombre(gestor)
    constante = perfil["constante"].histograma
    assert constante is not None
    esperado, bordes = np.histogram(np.array([7.0, 7.0, 7.0]), bins=30)
    assert constante.conteos == esperado.tolist()
    assert constante.bordes == pytest.approx(bordes.tolist())
    assert perfil["vacia"].nulos == 3
    assert perfil["vacia"].unicos == 0


def test_perfil_numerico_todo_nulo(gestor: GestorDataset, config: Config) -> None:
    tabla_nula: Tabla = {"id": [1, 2, 3], "monto": [None, None, None]}
    gestor.abrir(escribir_parquet(tabla_nula, config.carpetas[0] / "nulos.parquet"), None)
    p = _perfil_por_nombre(gestor)["monto"]
    assert p.nulos == 3 and p.min is None and p.max is None and p.media is None
    assert p.histograma is not None
    assert p.histograma.conteos == [0] * 30
    assert p.histograma.bordes[0] == 0.0 and p.histograma.bordes[-1] == 1.0


@pytest.mark.skipif(
    not (
        Path(__file__).resolve().parents[2] / "spikes/01-motor-datos/archivos/datos_1000000.csv"
    ).exists(),
    reason="falta el archivo de 1 millón de filas del spike (no se versiona)",
)
def test_perfil_de_un_millon_de_filas_tarda_menos_de_3_segundos(config: Config) -> None:
    ruta = Path(__file__).resolve().parents[2] / "spikes/01-motor-datos/archivos/datos_1000000.csv"
    gestor = GestorDataset(config)
    try:
        gestor.abrir(ruta, None)
        inicio = time.perf_counter()
        perfil = gestor.perfil()
        segundos = time.perf_counter() - inicio
    finally:
        gestor.cerrar()
    assert perfil.filas == 1_000_000
    assert segundos < 3, f"el perfil tardó {segundos:.2f} s"


# --- gráficos ------------------------------------------------------------------------------


def test_grafico_barras_conteo(abierto: GestorDataset, tabla: Tabla) -> None:
    g = abierto.grafico("barras", "categoria", None, "conteo")
    cuenta = Counter(v for v in tabla["categoria"] if v is not None)
    esperado = sorted(cuenta.items(), key=lambda kv: (-kv[1], kv[0]))
    assert [tuple(p) for p in g.puntos] == esperado
    assert g.y is None and not g.muestreado and g.nota is None


def test_grafico_barras_conteo_ignora_y(abierto: GestorDataset) -> None:
    g = abierto.grafico("barras", "categoria", "monto", "conteo")
    assert g.y is None


@pytest.mark.parametrize("agregacion", ["suma", "promedio"])
def test_grafico_barras_suma_y_promedio(
    abierto: GestorDataset, tabla: Tabla, agregacion: str
) -> None:
    g = abierto.grafico("barras", "categoria", "monto", agregacion)  # type: ignore[arg-type]
    grupos: dict[str, list[float]] = {}
    for c, m in zip(tabla["categoria"], tabla["monto"], strict=True):
        if c is not None:
            grupos.setdefault(c, [])
            if m is not None:
                grupos[c].append(m)
    funcion = sum if agregacion == "suma" else (lambda v: sum(v) / len(v))
    esperado = sorted(((c, funcion(v)) for c, v in grupos.items()), key=lambda kv: (-kv[1], kv[0]))
    assert [p[0] for p in g.puntos] == [e[0] for e in esperado]
    assert [p[1] for p in g.puntos] == pytest.approx([e[1] for e in esperado])


def test_grafico_barras_limita_a_50_categorias(gestor: GestorDataset, config: Config) -> None:
    filas = 3000
    categorias = [f"c{i % 80:03d}" for i in range(filas)]
    # Las primeras categorías aparecen más veces, para que el orden por valor sea claro.
    categorias[:400] = [f"c{i % 5:03d}" for i in range(400)]
    gestor.abrir(escribir_csv({"cat": categorias}, config.carpetas[0] / "cats.csv"), None)
    g = gestor.grafico("barras", "cat", None, "conteo")
    assert len(g.puntos) == 50
    assert g.muestreado is True
    assert g.nota == "Se muestran las 50 categorías con mayor valor."
    conteos = [int(p[1] or 0) for p in g.puntos]
    assert conteos == sorted(conteos, reverse=True)
    esperado = sorted(Counter(categorias).values(), reverse=True)[:50]
    assert conteos == esperado


def test_grafico_lineas_por_fecha_con_suma(abierto: GestorDataset, tabla: Tabla) -> None:
    g = abierto.grafico("lineas", "fecha", "monto", "suma")
    por_fecha: dict[str, float | None] = {}
    for f, m in zip(tabla["fecha"], tabla["monto"], strict=True):
        if f is not None:
            actual = por_fecha.get(f.isoformat())
            por_fecha[f.isoformat()] = actual if m is None else (actual or 0.0) + m
    fechas = [str(p[0]) for p in g.puntos]
    assert fechas == sorted(fechas)
    assert set(fechas) == set(por_fecha)
    for fecha, valor in g.puntos:
        esperado = por_fecha[str(fecha)]
        assert valor == (None if esperado is None else pytest.approx(esperado))
    assert g.nota is None and g.muestreado is False


def test_grafico_lineas_con_mas_de_2000_fechas_agrupa_por_mes(
    gestor: GestorDataset, config: Config
) -> None:
    inicio = datetime.date(2015, 1, 1)
    fechas = [inicio + datetime.timedelta(days=i) for i in range(3000)]
    gestor.abrir(
        escribir_csv({"dia": fechas, "v": [1] * 3000}, config.carpetas[0] / "dias.csv"), None
    )
    g = gestor.grafico("lineas", "dia", None, "conteo")
    meses = sorted({(f.year, f.month) for f in fechas})
    assert len(g.puntos) == len(meses) < 2000
    assert [p[0] for p in g.puntos] == [f"{a}-{m:02d}-01" for a, m in meses]
    assert sum(int(p[1] or 0) for p in g.puntos) == 3000
    assert g.nota is not None and "mes" in g.nota and "2000" in g.nota


def test_grafico_lineas_numerica_con_mas_de_2000_valores_agrupa_en_2000_tramos(
    gestor: GestorDataset, config: Config
) -> None:
    x = list(range(5000))
    gestor.abrir(escribir_csv({"x": x}, config.carpetas[0] / "xs.csv"), None)
    g = gestor.grafico("lineas", "x", None, "conteo")
    assert len(g.puntos) == 2000
    assert g.puntos[0][0] == 0.0
    assert sum(int(p[1] or 0) for p in g.puntos) == 5000
    posiciones = [float(p[0] or 0) for p in g.puntos]
    assert posiciones == sorted(posiciones)
    assert g.nota is not None and "2000 tramos" in g.nota


def test_grafico_lineas_numerica_hasta_2000_valores_no_agrupa(
    gestor: GestorDataset, config: Config
) -> None:
    gestor.abrir(
        escribir_csv({"x": [3, 1, 2, 2], "y": [10, 20, 30, 40]}, config.carpetas[0] / "p.csv"), None
    )
    g = gestor.grafico("lineas", "x", "y", "promedio")
    assert [tuple(p) for p in g.puntos] == [(1.0, 20.0), (2.0, 35.0), (3.0, 10.0)]
    assert g.nota is None


def test_grafico_dispersion_sin_recorte(abierto: GestorDataset, tabla: Tabla) -> None:
    g = abierto.grafico("dispersion", "id", "monto", "conteo")
    esperado = sorted(
        (float(i), m) for i, m in zip(tabla["id"], tabla["monto"], strict=True) if m is not None
    )
    assert [tuple(p) for p in g.puntos] == esperado
    assert g.muestreado is False and g.nota is None


def test_grafico_dispersion_con_mas_de_10000_filas_muestrea_con_semilla_fija(
    gestor: GestorDataset, config: Config
) -> None:
    filas = 12_000
    gestor.abrir(
        escribir_csv(
            {"a": list(range(filas)), "b": [i * 2 for i in range(filas)]},
            config.carpetas[0] / "puntos.csv",
        ),
        None,
    )
    g1 = gestor.grafico("dispersion", "a", "b", "conteo")
    g2 = gestor.grafico("dispersion", "a", "b", "conteo")
    assert len(g1.puntos) == 10_000
    assert g1.muestreado is True
    assert g1.nota is not None and "10.000" in g1.nota
    assert g1.puntos == g2.puntos
    assert all(
        float(p[1] or 0) == 2 * float(p[0] or 0) for p in g1.puntos
    )  # cada punto es un par real


def test_la_muestra_de_dispersion_se_toma_de_los_pares_sin_nulos(
    gestor: GestorDataset, config: Config
) -> None:
    filas = 24_000
    b: list[int | None] = [None if i % 2 else i for i in range(filas)]
    gestor.abrir(
        escribir_csv({"a": list(range(filas)), "b": b}, config.carpetas[0] / "mitad.csv"), None
    )
    g = gestor.grafico("dispersion", "a", "b", "conteo")
    assert len(g.puntos) == 10_000  # hay 12.000 pares completos; no se pierden por nulos


def test_grafico_histograma(abierto: GestorDataset, tabla: Tabla) -> None:
    g = abierto.grafico("histograma", "monto", None, "conteo")
    valores = np.array([v for v in tabla["monto"] if v is not None])
    esperado, bordes = np.histogram(valores, bins=30)
    assert len(g.puntos) == 30
    assert [p[0] for p in g.puntos] == pytest.approx(bordes[:-1].tolist())
    assert [p[1] for p in g.puntos] == esperado.tolist()
    assert g.y is None


@pytest.mark.parametrize(
    ("tipo", "x", "y", "agregacion", "frase"),
    [
        ("barras", "no_existe", None, "conteo", "no existe"),
        ("barras", "categoria", "no_existe", "suma", "no existe"),
        ("barras", "categoria", None, "suma", "elija también una columna numérica"),
        ("barras", "categoria", "texto", "promedio", "no es numérica"),
        ("lineas", "categoria", None, "conteo", "fecha o un número"),
        ("lineas", "fecha", "categoria", "suma", "no es numérica"),
        ("dispersion", "id", None, "conteo", "dos columnas numéricas"),
        ("dispersion", "id", "categoria", "conteo", "dos columnas numéricas"),
        ("dispersion", "categoria", "monto", "conteo", "dos columnas numéricas"),
        ("histograma", "categoria", None, "conteo", "columna numérica"),
        ("histograma", "fecha", None, "conteo", "columna numérica"),
    ],
)
def test_grafico_combinaciones_invalidas(
    abierto: GestorDataset, tipo: str, x: str, y: str | None, agregacion: str, frase: str
) -> None:
    with pytest.raises(ParametroInvalido, match=frase):
        abierto.grafico(tipo, x, y, agregacion)  # type: ignore[arg-type]


def test_los_valores_de_los_graficos_no_tienen_nan_ni_infinito(
    gestor: GestorDataset, config: Config
) -> None:
    ruta = config.carpetas[0] / "inf.csv"
    ruta.write_text("x,y\n1,2.5\n2,inf\n3,nan\n4,1.5\n", encoding="utf-8")
    gestor.abrir(ruta, None)
    g = gestor.grafico("dispersion", "x", "y", "conteo")
    assert [tuple(p) for p in g.puntos] == [(1.0, 2.5), (4.0, 1.5)]
    assert all(math.isfinite(float(v)) for p in g.puntos for v in p if v is not None)


def test_un_error_de_duckdb_en_el_origen_se_traduce_a_una_frase(abierto: GestorDataset) -> None:
    import duckdb

    with pytest.raises(ArchivoInvalido) as error, abierto._consulta(0) as (cursor, _, _, _):
        cursor.execute("SELECT CAST('abc' AS INTEGER)")
    assert "abc" not in error.value.detalle and "Conversion" not in error.value.detalle
    assert error.value.detalle == (
        "No se pudo leer el resultado de los datos abiertos. Pruebe abrir el archivo de nuevo."
    )
    assert error.value.estado == 422
    assert not isinstance(error.value, duckdb.Error)


def test_las_celdas_largas_se_recortan_sea_cual_sea_su_tipo(config: Config) -> None:
    """Listas, estructuras y binarios de un Parquet también; las cortas no cambian."""
    ruta = config.carpetas[0] / "largas.parquet"
    duckdb.execute(
        "COPY (SELECT repeat('a', n) AS t, [repeat('a', n)] AS lista, "
        "{'x': repeat('a', n)} AS e, encode(repeat('a', n)) AS b "
        f"FROM (VALUES (50000), (3)) v(n)) TO '{ruta.as_posix()}' (FORMAT parquet)"
    )
    g = GestorDataset(config)
    try:
        g.abrir(ruta, None)
        larga, corta = g.filas(0, 2, None, "asc").filas
    finally:
        g.cerrar()
    for valor in larga.values():
        assert isinstance(valor, str) and len(valor) < 10_100
        assert valor.count("texto recortado") == 1
    assert corta == {"t": "aaa", "lista": "['aaa']", "e": "{'x': 'aaa'}", "b": "b'aaa'"}

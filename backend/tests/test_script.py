"""Script de Python del viaje de los datos (Fase 5): se genera, se ejecuta y se compara.

Todos los datos son ficticios y se crean en `tmp_path`. El script se ejecuta con el mismo Python
de las pruebas, en un subproceso con tiempo máximo y en una carpeta vacía.
"""

import ast
import dataclasses
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import duckdb
import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.config import Config
from app.dominio import script as dominio_script
from app.errores import ParametroInvalido, SinDataset
from app.esquemas import (
    AgregacionPaso,
    Paso,
    PasoAgrupar,
    PasoCambiarTipo,
    PasoColumnaCalculada,
    PasoFiltrar,
    PasoLimpiarNulos,
    PasoRenombrar,
    PasoSQL,
    PasoUnir,
    ScriptPython,
)
from app.main import crear_app
from app.motor.conexion import normalizar
from app.servicios.dataset import GestorDataset
from tests import datos
from tests.datos import escribir_csv, hacer_config

TIEMPO_MAXIMO = 120  # segundos de un script


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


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


def ejecutar(
    script: ScriptPython,
    carpeta: Path,
    entorno: dict[str, str] | None = None,
    datos: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Ejecuta el script en `carpeta` (vacía); lo que escriba con rutas relativas queda ahí.

    `datos` es la carpeta permitida: se copia dentro de `carpeta` con su mismo nombre, porque el
    script lee sus archivos con rutas relativas a la carpeta que la contiene (S-2).
    """
    carpeta.mkdir(parents=True, exist_ok=True)
    if datos is not None:
        shutil.copytree(datos, carpeta / datos.name)
    codigo = carpeta.parent / f"{carpeta.name}_codigo" / script.nombre_archivo
    codigo.parent.mkdir(parents=True, exist_ok=True)
    codigo.write_text(script.contenido, encoding="utf-8")
    return subprocess.run(  # noqa: S603
        [sys.executable, "-I", "-X", "utf8", str(codigo)],
        cwd=carpeta,
        env={**os.environ, **(entorno or {})},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TIEMPO_MAXIMO,
        check=False,
    )


def _csv_de_salida(carpeta: Path) -> Path:
    salidas = list(carpeta.glob("*.csv"))
    assert len(salidas) == 1, salidas
    return salidas[0]


def _filas_csv(ruta: Path) -> list[tuple[Any, ...]]:
    con = duckdb.connect(":memory:")
    try:
        filas = con.execute("SELECT * FROM read_csv(?, auto_detect = true)", [str(ruta)]).fetchall()
    finally:
        con.close()
    return sorted((tuple(normalizar(v) for v in f) for f in filas), key=repr)


def _filas_herramienta(g: GestorDataset, paso: int) -> tuple[list[str], list[tuple[Any, ...]]]:
    pagina = g.filas(0, 500, None, "asc", paso)
    nombres = list(pagina.filas[0]) if pagina.filas else []
    filas = [tuple(f[n] for n in nombres) for f in pagina.filas]
    return nombres, sorted(filas, key=repr)


def comparar(g: GestorDataset, paso: int, carpeta: Path, **ejecucion: Any) -> None:
    """Ejecuta el script hasta `paso` y compara su CSV con las filas que muestra la herramienta."""
    resultado = ejecutar(g.script(paso), carpeta, datos=g.config.carpetas[0], **ejecucion)
    assert resultado.returncode == 0, resultado.stderr
    _, esperado = _filas_herramienta(g, paso)
    assert _filas_csv(_csv_de_salida(carpeta)) == esperado


# --- la cadena completa ----------------------------------------------------------------------


def _archivos_de_la_cadena(config: Config) -> Path:
    carpeta = config.carpetas[0]
    escribir_csv(
        {
            "id": [1, 2, 3, 4, 5, 6, 7, 8],
            "cliente": [10, 20, 10, 30, 20, 40, 10, None],
            "cantidad": [2, 5, 1, 4, 3, 2, 6, 1],
            "precio": [9.5, 4.0, 12.25, 7.0, 3.5, 20.0, 5.5, 8.0],
            "nota": ["ñandú", None, "café", "", "x", "y", None, "z"],
        },
        carpeta / "ventas.csv",
    )
    escribir_csv(
        {
            "id_cliente": [10, 20, 30],
            "pais": ["Chile", "Perú", "Chile"],
            "nota": ["a", "b", "c"],
        },
        carpeta / "clientes.csv",
    )
    return carpeta / "ventas.csv"


CADENA: list[Paso] = [
    PasoFiltrar(columna="precio", operador="mayor", valor=3.6),
    PasoLimpiarNulos(columnas=["nota"], accion="rellenar", valor="sin nota"),
    PasoRenombrar(columna="cantidad", nuevo_nombre="unidades"),
    PasoCambiarTipo(columna="unidades", nuevo_tipo="decimal"),
    PasoColumnaCalculada(
        nombre="total", izquierda="unidades", operador="multiplicacion", derecha_columna="precio"
    ),
    PasoUnir(
        archivo_id="0/clientes.csv",
        columna_izquierda="cliente",
        columna_derecha="id_cliente",
        tipo_union="izquierda",
    ),
    PasoAgrupar(
        por=["pais"],
        agregaciones=[
            AgregacionPaso(funcion="suma", columna="total"),
            AgregacionPaso(funcion="conteo"),
        ],
    ),
]


def test_el_script_de_una_cadena_de_pasos_da_lo_mismo_que_la_herramienta(
    config: Config, hacer_gestor: Callable[..., GestorDataset], tmp_path: Path
) -> None:
    g = hacer_gestor(config)
    g.abrir(_archivos_de_la_cadena(config), None)
    for paso in CADENA:
        g.agregar_paso(paso)
    for numero in range(len(CADENA) + 1):  # el origen y cada paso
        comparar(g, numero, tmp_path / f"salida_{numero}")
    # El último y el origen se distinguen: no es el mismo resultado.
    assert _filas_herramienta(g, 0) != _filas_herramienta(g, len(CADENA))


def test_el_script_es_legible_y_solo_necesita_duckdb(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    g = hacer_gestor(config)
    g.abrir(_archivos_de_la_cadena(config), None)
    for paso in CADENA[:3]:
        g.agregar_paso(paso)
    script = g.script(None)
    assert script.nombre_archivo == "viaje_ventas.py"
    texto = script.contenido
    modulos = {n.names[0].name for n in ast.walk(ast.parse(texto)) if isinstance(n, ast.Import)}
    assert modulos == {"duckdb", "sys"}
    assert "# Paso 1: Filtrar: precio mayor que 3,6" in texto
    assert "# Paso 3: Renombrar la columna cantidad como unidades" in texto
    assert texto.index("ARCHIVO = ") < texto.index("duckdb.connect")  # constantes al comienzo
    assert "SALIDA_CSV = " in texto
    # El mismo SQL que la herramienta, sin duplicarlo: la vista del paso 1.
    assert 'CREATE VIEW "paso_1" AS SELECT' in texto.replace("'\n    '", "")
    assert script.contenido == g.script(None).contenido  # determinista


def test_el_paso_del_script_se_elige_y_se_valida(
    config: Config, hacer_gestor: Callable[..., GestorDataset]
) -> None:
    g = hacer_gestor(config)
    with pytest.raises(SinDataset):
        g.script(None)
    g.abrir(_archivos_de_la_cadena(config), None)
    g.agregar_paso(CADENA[0])
    assert "paso_1" in g.script(None).contenido
    assert "paso_1" in g.script(1).contenido
    assert "paso_1" not in g.script(0).contenido
    with pytest.raises(ParametroInvalido) as error:
        g.script(2)
    assert "No existe el paso 2" in error.value.detalle


def test_el_script_de_un_paso_sql_da_lo_mismo_que_la_herramienta(
    config: Config, hacer_gestor: Callable[..., GestorDataset], tmp_path: Path
) -> None:
    g = hacer_gestor(config)
    g.abrir(_archivos_de_la_cadena(config), None)
    pasos: list[Paso] = [
        PasoFiltrar(columna="precio", operador="mayor", valor=3.6),
        PasoSQL(
            consulta=(
                '-- comentario inicial: "comillas" y \\ barras, año\n'
                'select id, coalesce(nota, \'sin «nota» \\ ñ\') as "col ""rara""", '
                'cantidad * precio as total, [id, cantidad] as lista, \'"""\' as comillas,\n'
                "  sum(cantidad) over (order by id) as suma\n"
                "from anterior order by total desc; "
            )
        ),
        PasoSQL(consulta="select count(*) as n, max(suma) m from paso_2 -- fin )"),
        PasoSQL(consulta="select *, (select count(*) from origen) filas from anterior"),
    ]
    for paso in pasos:
        g.agregar_paso(paso)
    for numero in range(2, len(pasos) + 1):
        comparar(g, numero, tmp_path / f"salida_{numero}")
    texto = g.script(None).contenido
    assert 'CREATE TABLE "paso_2" AS ' in texto.replace("'\n    '", "")
    assert "# Paso 2: Consulta SQL: -- comentario inicial" in texto
    assert (
        "# Contiene 3 consultas SQL escritas a mano (pasos 2, 3 y 4): revíselas antes de "
        "ejecutarlo." in texto
    )
    assert "'autoload_known_extensions': False" in texto
    uno = g.script(2).contenido
    assert "# Contiene 1 consulta SQL escrita a mano (paso 2): revísela antes" in uno
    sin_sql = g.script(1).contenido
    assert "consulta SQL" not in sin_sql and "autoload_known_extensions" not in sin_sql


# --- cada formato de origen ------------------------------------------------------------------


def _tabla(filas: int) -> datos.Tabla:
    """Tabla ficticia sin `lote`: en SQLite es texto y al leer el CSV de salida se vería como
    número (la comparación compara valores, no el texto del CSV)."""
    tabla = datos.tabla_ficticia(filas)
    del tabla["lote"]
    return tabla


ESCRITORES: dict[str, Callable[[Path], Path]] = {
    "csv": lambda r: datos.escribir_csv(_tabla(60), r / "d.csv"),
    "tsv": lambda r: datos.escribir_tsv(_tabla(60), r / "d.tsv"),
    "json": lambda r: datos.escribir_json(_tabla(60), r / "d.json"),
    "jsonl": lambda r: datos.escribir_jsonl(_tabla(60), r / "d.jsonl"),
    "parquet": lambda r: datos.escribir_parquet(_tabla(60), r / "d.parquet"),
    "feather": lambda r: datos.escribir_feather(_tabla(60), r / "d.feather"),
    "xlsx": lambda r: datos.escribir_xlsx(_tabla(60), r / "d.xlsx", hoja="Datos 1"),
    "sqlite": lambda r: datos.escribir_sqlite(_tabla(60), r / "d.sqlite"),
    "duckdb": lambda r: datos.escribir_duckdb(_tabla(60), r / "d.duckdb"),
}


@pytest.mark.parametrize("formato", list(ESCRITORES))
def test_el_script_de_cada_formato_de_origen_da_lo_mismo_que_la_herramienta(
    config: Config, hacer_gestor: Callable[..., GestorDataset], tmp_path: Path, formato: str
) -> None:
    ruta = ESCRITORES[formato](config.carpetas[0])
    g = hacer_gestor(config)
    g.abrir(ruta, None)
    g.agregar_paso(PasoFiltrar(columna="id", operador="mayor", valor=10))
    comparar(g, 0, tmp_path / "origen")
    comparar(g, 1, tmp_path / "filtrado")


def test_una_tabla_de_sqlite_o_una_hoja_elegida_se_repiten_en_el_script(
    config: Config, hacer_gestor: Callable[..., GestorDataset], tmp_path: Path
) -> None:
    carpeta = config.carpetas[0]
    base = datos.escribir_duckdb(_tabla(30), carpeta / "dos.duckdb", nombre="primera")
    con = duckdb.connect(str(base))
    try:
        con.execute("CREATE SCHEMA ventas")
        con.execute('CREATE TABLE ventas."mes 1" AS SELECT i AS id FROM range(7) t(i)')
    finally:
        con.close()
    g = hacer_gestor(config)
    g.abrir(base, "ventas.mes 1")
    assert g.info().filas == 7
    comparar(g, 0, tmp_path / "base")
    libro = datos.escribir_xlsx(_tabla(12), carpeta / "libro.xlsx", hoja="Uno")
    hoja_dos = openpyxl.load_workbook(libro)
    hoja_dos.create_sheet("Dos").append(["a", "b"])
    hoja_dos["Dos"].append([1, "x"])
    hoja_dos["Dos"].append([2, "y"])
    hoja_dos.save(libro)
    g.abrir(libro, "Dos")
    comparar(g, 0, tmp_path / "hoja")


def test_la_union_con_otros_formatos_y_tablas_se_repite_en_el_script(
    config: Config, hacer_gestor: Callable[..., GestorDataset], tmp_path: Path
) -> None:
    carpeta = config.carpetas[0]
    base = datos.escribir_csv({"fila": [1, 2, 3, 4], "id": [1, 2, 2, 9]}, carpeta / "base.csv")
    sqlite = datos.escribir_sqlite({"id": [1, 2], "monto": [5.5, 6.5]}, carpeta / "o.sqlite")
    duck = datos.escribir_duckdb({"id": [2, 9], "monto": [7.5, 8.5]}, carpeta / "o.duckdb")
    xlsx = datos.escribir_xlsx({"id": [1, 9], "monto": [1.5, 2.5]}, carpeta / "o.xlsx")
    for nombre, archivo in (("sqlite", sqlite), ("duckdb", duck), ("xlsx", xlsx)):
        g = hacer_gestor(config)
        g.abrir(base, None)
        g.agregar_paso(
            PasoUnir(archivo_id=f"0/{archivo.name}", columna_izquierda="id", columna_derecha="id")
        )
        assert g.viaje().pasos[0].filas_despues > 0
        comparar(g, 1, tmp_path / f"union_{nombre}")


def test_el_script_no_lleva_la_ruta_absoluta_del_equipo(
    config: Config, hacer_gestor: Callable[..., GestorDataset], tmp_path: Path
) -> None:
    g = hacer_gestor(config)
    g.abrir(_archivos_de_la_cadena(config), None)
    g.agregar_paso(CADENA[5])  # la unión con clientes.csv
    texto = g.script(None).contenido
    for absoluta in (str(tmp_path), tmp_path.as_posix(), repr(str(tmp_path))[1:-1]):
        assert absoluta not in texto
    assert "ARCHIVO = 'datos/ventas.csv'" in texto  # relativa a la carpeta que contiene `datos`
    assert "ARCHIVO_PASO_1 = 'datos/clientes.csv'" in texto
    assert "carpeta que contiene" in texto  # el encabezado explica desde dónde ejecutarlo
    comparar(g, 1, tmp_path / "relativa")  # y el script sigue ejecutándose


# --- origen: base de datos ---------------------------------------------------------------------


def test_el_script_de_una_base_lee_la_url_del_entorno_y_nunca_la_lleva_escrita(
    config: Config, tmp_path: Path
) -> None:
    ruta = datos.escribir_sqlite(
        {"id": [1, 2, 3], "monto": [1.5, 2.5, 3.5], "activo": [True, False, True]},
        tmp_path / "externa.sqlite",
    )
    info = _info_de_prueba(["id", "monto", "activo"])
    pasos = [_paso_filtrar(info, "id", "mayor", 1)]
    script = dominio_script.generar(info, dominio_script.FuenteBD("main", "datos", None), pasos, 1)
    assert "TDS_URL_BD" in script.contenido
    assert "contrasena" not in script.contenido.lower().replace("<contraseña>", "")
    sin_url = ejecutar(script, tmp_path / "sin_url")
    assert sin_url.returncode != 0 and "TDS_URL_BD" in sin_url.stderr
    con_url = ejecutar(script, tmp_path / "con_url", {"TDS_URL_BD": f"sqlite:///{ruta.as_posix()}"})
    assert con_url.returncode == 0, con_url.stderr
    assert _filas_csv(_csv_de_salida(tmp_path / "con_url")) == [
        (2, 2.5, False),
        (3, 3.5, True),
    ]
    # Con un límite de filas, solo se leen las primeras.
    limitado = dominio_script.generar(info, dominio_script.FuenteBD("main", "datos", 2), pasos, 0)
    r = ejecutar(limitado, tmp_path / "limite", {"TDS_URL_BD": f"sqlite:///{ruta.as_posix()}"})
    assert r.returncode == 0, r.stderr
    assert len(_filas_csv(_csv_de_salida(tmp_path / "limite"))) == 2


def _info_de_prueba(nombres: list[str]) -> Any:
    from app.esquemas import Columna, InfoDataset

    tipos = {"id": "entero", "monto": "decimal", "activo": "booleano"}
    columnas = [Columna(nombre=n, tipo=tipos.get(n, "texto")) for n in nombres]  # type: ignore[arg-type]
    return InfoDataset(nombre="externa", tabla="main.datos", filas=3, columnas=columnas)


def _paso_filtrar(info: Any, columna: str, operador: str, valor: Any) -> Any:
    from app.esquemas import InfoPaso

    paso = PasoFiltrar(columna=columna, operador=operador, valor=valor)  # type: ignore[arg-type]
    return dominio_script.PasoDeScript(
        info=InfoPaso(
            indice=1,
            paso=paso,
            descripcion="Filtrar",
            filas_antes=3,
            filas_despues=2,
            columnas=info.columnas,
            columnas_agregadas=[],
            columnas_quitadas=[],
        ),
        union=None,
        columnas_derecha=None,
    )


# --- nombres raros e inyección ---------------------------------------------------------------


def test_nombres_de_columna_y_de_archivo_con_comillas_barras_y_tildes(
    config: Config, hacer_gestor: Callable[..., GestorDataset], tmp_path: Path
) -> None:
    carpeta = config.carpetas[0]
    raros: dict[str, list[Any]] = {
        "id": [1, 2, 3],
        'nombre "raro"': ["a';--", 'b"c', "ñ\\n"],
        "pre'cio": [1.5, 2.5, 3.5],
        "año\\x": [2020, 2021, 2022],
        "col con ñ": ["x", "y", "z"],
    }
    ruta = escribir_csv(raros, carpeta / "datos ñ ; ' (raro) $x %y.csv")
    otro = escribir_csv({"id": [1, 2], "d'ato": ["uno", "dos"]}, carpeta / "otro ' ñ.csv")
    g = hacer_gestor(config)
    g.abrir(ruta, None)
    g.agregar_paso(PasoFiltrar(columna='nombre "raro"', operador="distinto", valor="a';--"))
    g.agregar_paso(
        PasoColumnaCalculada(
            nombre='total "x"', izquierda="pre'cio", operador="suma", derecha_columna="año\\x"
        )
    )
    g.agregar_paso(PasoRenombrar(columna="col con ñ", nuevo_nombre="nuevo'\"\\ñ"))
    g.agregar_paso(
        PasoUnir(archivo_id=f"0/{otro.name}", columna_izquierda="id", columna_derecha="id")
    )
    for numero in range(5):
        comparar(g, numero, tmp_path / f"raro_{numero}")


def test_un_nombre_de_archivo_no_puede_inyectar_codigo(
    config: Config, hacer_gestor: Callable[..., GestorDataset], tmp_path: Path
) -> None:
    carpeta = config.carpetas[0]
    # Caracteres válidos en un nombre de archivo de Windows y de Linux.
    malicioso = "x'; open('marca.txt', 'w').write('hola'); '.csv"
    ruta = escribir_csv({"id": [1, 2]}, carpeta / malicioso)
    g = hacer_gestor(config)
    g.abrir(ruta, None)
    salida = tmp_path / "salida"
    comparar(g, 0, salida)
    assert not (salida / "marca.txt").exists()
    assert not (tmp_path / "marca.txt").exists()


@pytest.mark.parametrize(
    "ruta",
    [
        '"; import os; os.system("echo hola") #',
        "'''; import os; os.system('x'); '''",
        'a\nimport os\nos.system("x")\n',
        "a\r\nimport os\r\n",
        "a\u2028import os",
        "\\'; import os #",
        'C:\\datos\\"x".csv',
        "a\x00b",
        "a\ud800b",
        "{ARCHIVO} %s {0} f'{__import__(\"os\")}'",
    ],
)
def test_la_ruta_y_los_nombres_se_escriben_como_literales_seguros(ruta: str) -> None:
    info = _info_de_prueba(["id", "monto", "activo"])
    paso = _paso_filtrar(info, "id", "mayor", 1)
    for formato in ("csv", "parquet", "json", "xlsx", "sqlite", "feather"):
        fuente = dominio_script.FuenteArchivo(ruta, formato, ruta)  # type: ignore[arg-type]
        script = dominio_script.generar(info, fuente, [paso], 1)
        _solo_las_sentencias_esperadas(script.contenido, ruta)
    union = dominio_script.PasoDeScript(
        info=paso.info.model_copy(
            update={"paso": PasoUnir(archivo_id="x", columna_izquierda="id", columna_derecha="id")}
        ),
        union=dominio_script.FuenteArchivo(ruta, "csv", None),
        columnas_derecha=info.columnas,
    )
    script = dominio_script.generar(
        info, dominio_script.FuenteArchivo(ruta, "csv", None), [union], 1
    )
    _solo_las_sentencias_esperadas(script.contenido, ruta)


def _solo_las_sentencias_esperadas(codigo: str, ruta: str) -> None:
    """El script es Python válido, la ruta es el texto exacto de una constante y ninguna sentencia
    contiene lo que había escrito en la ruta."""
    arbol = ast.parse(codigo.encode("utf-8", "surrogatepass").decode("utf-8", "replace"))
    constantes = {
        t.id: ast.literal_eval(n.value)
        for n in arbol.body
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
        for t in n.targets
        if isinstance(t, ast.Name)
    }
    if "\ud800" not in ruta:
        assert constantes["ARCHIVO"] == ruta
    llamadas = {ast.unparse(n.func) for n in ast.walk(arbol) if isinstance(n, ast.Call)}
    assert not any(("os." in f or f in ("open", "eval", "exec", "__import__")) for f in llamadas)
    importados = {a.name for n in ast.walk(arbol) if isinstance(n, ast.Import) for a in n.names}
    assert importados <= {"duckdb", "sys", "pyarrow", "pyarrow.feather", "sqlalchemy", "os"}
    assert "os.system" not in {
        ast.unparse(n.func) for n in ast.walk(arbol) if isinstance(n, ast.Call)
    }


def test_el_texto_de_los_comentarios_no_puede_salirse_del_comentario() -> None:
    info = _info_de_prueba(["id", "monto", "activo"])
    paso = _paso_filtrar(info, "id", "mayor", 1)
    maligno = paso.info.model_copy(
        update={"descripcion": "Filtrar\nimport os\r\nos.system('x')\u2028import sys\x0cimport re"}
    )
    script = dominio_script.generar(
        info,
        dominio_script.FuenteArchivo("a.csv", "csv", None),
        [dataclasses.replace(paso, info=maligno)],
        1,
    )
    importados = {
        a.name
        for n in ast.walk(ast.parse(script.contenido))
        if isinstance(n, ast.Import)
        for a in n.names
    }
    assert importados == {"duckdb", "sys"}
    assert all(
        not linea.lstrip().startswith(("import os", "os.system"))
        for linea in script.contenido.splitlines()
    )


@pytest.mark.parametrize(
    ("nombre", "esperado"),
    [
        ("ventas.csv", "viaje_ventas.py"),
        ("Ventas Año 2024.xlsx", "viaje_Ventas_Año_2024.py"),
        ("..\\..\\x/y;z.csv", "viaje_y_z.py"),
        ("", "viaje_datos.py"),
    ],
)
def test_nombre_del_archivo_del_script(nombre: str, esperado: str) -> None:
    info = _info_de_prueba(["id"]).model_copy(update={"nombre": nombre})
    script = dominio_script.generar(info, dominio_script.FuenteArchivo("a.csv", "csv", None), [], 0)
    assert script.nombre_archivo == esperado


# --- ruta de la API ------------------------------------------------------------------------------


@pytest.fixture
def cliente(config: Config) -> Iterator[TestClient]:
    base = f"http://127.0.0.1:{config.puerto}"
    cabeceras = {"X-TDS-Token": config.token, "Origin": config.origenes[0]}
    with TestClient(crear_app(config), base_url=base, headers=cabeceras) as c:
        yield c


def test_la_ruta_del_script(cliente: TestClient, config: Config, tmp_path: Path) -> None:
    r = cliente.get("/api/pasos/script")
    assert r.status_code == 409 and "No hay ningún archivo abierto" in r.json()["detalle"]
    _archivos_de_la_cadena(config)
    assert cliente.post("/api/dataset", json={"archivo_id": "0/ventas.csv"}).status_code == 200
    r = cliente.post(
        "/api/pasos", json={"tipo": "filtrar", "columna": "id", "operador": "mayor", "valor": 4}
    )
    assert r.status_code == 200
    r = cliente.get("/api/pasos/script")
    assert r.status_code == 200
    cuerpo = r.json()
    assert set(cuerpo) == {"nombre_archivo", "contenido"}
    assert cuerpo["nombre_archivo"] == "viaje_ventas.py"
    guion = ScriptPython(**cuerpo)
    resultado = ejecutar(guion, tmp_path / "api", datos=config.carpetas[0])
    assert resultado.returncode == 0, resultado.stderr
    assert len(_filas_csv(_csv_de_salida(tmp_path / "api"))) == 4
    r0 = cliente.get("/api/pasos/script", params={"paso": 0})
    assert "paso_1" not in r0.json()["contenido"]
    assert cliente.get("/api/pasos/script", params={"paso": 2}).status_code == 400
    assert cliente.get("/api/pasos/script", params={"paso": 51}).status_code == 422
    assert cliente.get("/api/pasos/script", params={"paso": -1}).status_code == 422


def test_el_script_exige_el_token(config: Config) -> None:
    with TestClient(crear_app(config), base_url=f"http://127.0.0.1:{config.puerto}") as c:
        assert c.get("/api/pasos/script").status_code == 401


# --- los dos cargadores de formato dicen lo mismo (O-4) ---------------------------------------


def test_los_lectores_y_las_extensiones_del_script_coinciden_con_los_del_cargador() -> None:
    from app.conectores import cargar

    assert dominio_script._LECTORES == dict(cargar._LECTORES)  # noqa: SLF001
    assert dominio_script._EXTENSIONES == frozenset(cargar.FORMATOS)  # noqa: SLF001

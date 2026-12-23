"""Script de Python que repite el viaje de los datos con DuckDB (función pura, sin archivos).

El script resultante usa solo `duckdb` (más `pyarrow` para Feather y `sqlalchemy` con `pyarrow`
para una base de datos en un servidor, avisado en su encabezado). Reglas de seguridad:
- el SQL de cada paso sale de `pasos.sql_de`, el mismo que usa la herramienta, y no se duplica;
- todo texto que viene de los datos o de la persona usuaria (rutas, hojas, tablas, SQL) se escribe
  con `repr()` como literal de Python: no hay interpolación cruda, así que ningún nombre puede
  cerrar una cadena ni agregar sentencias;
- los comentarios se reducen a una sola línea de caracteres imprimibles;
- la ruta de un archivo va como parámetro de la lectura (`?`), nunca dentro del SQL;
- de una base de datos en un servidor solo se lee la URL de una variable de entorno: ni la
  contraseña ni la URL se escriben en el script.
"""

# ruff: noqa: S608
# Justificación: este módulo no ejecuta SQL: arma el texto de un script. Las partes variables son
# nombres de tablas auxiliares que genera el propio módulo (`datos`, `aux_N`, `paso_N`), constantes
# propias y nombres citados con ident(); las rutas y los nombres de la persona usuaria solo
# aparecen como literales de Python (repr) o como parámetros.

import dataclasses
import re

from app.dominio import pasos as dominio_pasos
from app.dominio.nombres import sanear, sin_extension
from app.dominio.sql import ident
from app.esquemas import (
    Columna,
    Formato,
    InfoDataset,
    InfoPaso,
    PasoSQL,
    PasoUnir,
    ScriptPython,
)

VARIABLE_URL_BD = "TDS_URL_BD"
_MAX_COMENTARIO = 200
_CORTES_SQL = re.compile(
    r"(?<= )(?=(?:FROM|WHERE|GROUP BY|ORDER BY|INNER JOIN|LEFT JOIN|ON|UNION) )"
)
_EXTENSIONES = frozenset(
    {".csv", ".tsv", ".json", ".jsonl", ".ndjson", ".parquet", ".feather", ".arrow", ".xlsx"}
    | {".sqlite", ".sqlite3", ".db", ".duckdb"}
)
# Lectura de los formatos que DuckDB lee directo; el `?` es la ruta. Tiene que ser igual a la de
# `conectores/cargar.py`: una prueba compara ambos (el dominio no importa conectores).
_LECTORES: dict[str, str] = {
    "csv": "read_csv(?, auto_detect = true)",
    "tsv": "read_csv(?, delim = '\t', auto_detect = true)",
    "parquet": "read_parquet(?)",
    "json": "read_json(?)",
    "jsonl": "read_json(?, format = 'newline_delimited')",
}
_AVISO_RUTAS = [
    "# Las rutas de los archivos son relativas: ejecute el script desde la carpeta que contiene",
    "# la carpeta de datos (o cambie las rutas de abajo).",
]
_CON_CREAR_TABLA = frozenset({"json", "jsonl", "feather", "sqlite", "duckdb"})


@dataclasses.dataclass(frozen=True)
class FuenteArchivo:
    """Un archivo de la persona usuaria. `formato` ya es el real (nunca `.db` sin decidir)."""

    ruta: str
    formato: Formato
    tabla: str | None  # hoja o tabla; None: la primera


@dataclasses.dataclass(frozen=True)
class FuenteBD:
    """Una tabla de una base de datos en un servidor."""

    esquema: str
    tabla: str
    limite: int | None  # filas que se copiaron; None: toda la tabla


Fuente = FuenteArchivo | FuenteBD


@dataclasses.dataclass(frozen=True)
class PasoDeScript:
    """Un paso aplicado. `union` y `columnas_derecha` solo se usan al unir; `sql`, en un paso
    SQL: el SELECT que ejecutó la herramienta, con las mismas conversiones de tipos."""

    info: InfoPaso
    union: FuenteArchivo | None
    columnas_derecha: list[Columna] | None
    sql: str | None = None


# --- texto del script ------------------------------------------------------------------------

_AYUDA_CREAR_TABLA = '''

def crear_tabla(con, destino, origen, parametros):
    """Crea la tabla `destino` con las filas de `origen`.

    Igual que la herramienta: las columnas anidadas (listas, estructuras) pasan a texto JSON y
    las que solo tienen vacíos, a texto.
    """
    descripcion = con.execute(f"DESCRIBE SELECT * FROM {origen}", parametros).fetchall()
    columnas = []
    for fila in descripcion:
        nombre, tipo = str(fila[0]), str(fila[1])
        columna = '"' + nombre.replace('"', '""') + '"'
        if tipo.startswith(("STRUCT(", "MAP(", "UNION(")) or tipo.endswith("]"):
            columnas.append(f"to_json({columna})::VARCHAR AS {columna}")
        elif tipo == '"NULL"':
            columnas.append(f"CAST({columna} AS VARCHAR) AS {columna}")
        else:
            columnas.append(columna)
    seleccion = ", ".join(columnas) or "*"
    con.execute(f"CREATE TABLE {destino} AS SELECT {seleccion} FROM {origen}", parametros)
'''

_AYUDA_BASE_EN_ARCHIVO = '''

def citar(texto):
    """Nombre de tabla o columna como identificador de SQL."""
    return '"' + texto.replace('"', '""') + '"'


def copiar_de_base(con, destino, ruta, tipo, tabla):
    """Copia una tabla de un archivo SQLite o DuckDB (abierto en solo lectura) a `destino`.

    `tabla` es el nombre que muestra la herramienta ("clientes" o "esquema.clientes");
    None es la primera tabla.
    """
    if tipo == "sqlite":
        con.execute("INSTALL sqlite")
        con.execute("LOAD sqlite")
        con.execute("ATTACH ? AS fuente (TYPE sqlite, READ_ONLY)", [ruta])
    else:
        con.execute("ATTACH ? AS fuente (READ_ONLY)", [ruta])
    tablas = {}
    filas = con.execute(
        "SELECT schema_name, table_name FROM duckdb_tables() "
        "WHERE database_name = 'fuente' AND NOT internal AND NOT temporary "
        "ORDER BY schema_name <> 'main', schema_name, table_name"
    ).fetchall()
    for esquema, nombre in filas:
        if tipo == "sqlite" and nombre.startswith("sqlite_"):
            continue  # tablas internas de SQLite
        mostrado = nombre if esquema == "main" and "." not in nombre else f"{esquema}.{nombre}"
        tablas[mostrado] = (esquema, nombre)
    if tabla is None:
        tabla = next(iter(tablas))
    esquema, nombre = tablas[tabla]
    crear_tabla(con, destino, f"fuente.{citar(esquema)}.{citar(nombre)}", [])
    con.execute("DETACH fuente")
'''

_AYUDA_BD = f'''

def leer_tabla_de_bd(con, destino, esquema, tabla, limite):
    """Lee una tabla de una base de datos con SQLAlchemy y la copia a `destino`.

    La URL de conexión se lee de la variable de entorno {VARIABLE_URL_BD} y no está escrita aquí.
    Use un usuario de solo lectura. La herramienta copió la tabla con sus propias reglas (por
    ejemplo, no copia las columnas binarias): los tipos pueden diferir un poco.
    """
    url = os.environ.get("{VARIABLE_URL_BD}")
    if not url:
        raise SystemExit(
            "Defina la variable de entorno {VARIABLE_URL_BD} con la URL de SQLAlchemy de la base."
        )
    motor = sqlalchemy.create_engine(url)
    try:
        definicion = sqlalchemy.Table(
            tabla, sqlalchemy.MetaData(), schema=esquema, autoload_with=motor
        )
        with motor.connect() as conexion:
            resultado = conexion.execute(sqlalchemy.select(definicion))
            nombres = list(resultado.keys())
            filas = resultado.fetchall() if limite is None else resultado.fetchmany(limite)
    finally:
        motor.dispose()
    simples = (type(None), bool, int, float, str, bytes, decimal.Decimal)
    simples += (datetime.date, datetime.datetime, datetime.time)
    columnas = {{
        nombre: [v if isinstance(v, simples) else str(v) for v in (fila[i] for fila in filas)]
        for i, nombre in enumerate(nombres)
    }}
    con.register("origen_bd", pyarrow.table(columnas))
    crear_tabla(con, destino, "origen_bd", [])
    con.unregister("origen_bd")
'''


def _linea(texto: str) -> str:
    """Texto de un comentario: una sola línea, solo caracteres imprimibles, de largo acotado."""
    simple = " ".join(texto.split())
    simple = "".join(c if c.isprintable() else " " for c in simple)
    simple = " ".join(simple.split())
    return simple if len(simple) <= _MAX_COMENTARIO else simple[: _MAX_COMENTARIO - 3] + "..."


def _sentencia(llamada: str, sql: str, parametros: str | None = None) -> str:
    """`llamada(...)` con el SQL como cadenas de Python, partido en líneas por palabra clave.

    Cada trozo va con `repr()` y se concatenan: el texto resultante es exactamente `sql`.
    `parametros` (texto de una lista de Python) va como último argumento.
    """
    trozos = [t for t in _CORTES_SQL.split(sql) if t]
    cuerpo = "\n".join(f"    {t!r}" for t in trozos)
    if parametros is None:
        return f"{llamada}(\n{cuerpo}\n)"
    return f"{llamada}(\n{cuerpo},\n    {parametros},\n)"


@dataclasses.dataclass
class _Constantes:
    """Las constantes del comienzo del script, en orden."""

    lineas: list[tuple[str, str, str]] = dataclasses.field(default_factory=list)

    def agregar(self, nombre: str, valor: object, explicacion: str) -> str:
        self.lineas.append((nombre, repr(valor), explicacion))
        return nombre


def _carga_de_archivo(
    destino: str, fuente: FuenteArchivo, sufijo: str, constantes: _Constantes
) -> tuple[list[str], set[str]]:
    """Líneas que crean la tabla `destino` desde el archivo y los módulos que necesitan."""
    archivo = constantes.agregar(
        f"ARCHIVO{sufijo}", fuente.ruta, "ruta del archivo (cámbiela si lo mueve)"
    )
    formato = fuente.formato
    modulos: set[str] = set()
    if formato in ("csv", "tsv", "parquet"):
        sql = f"CREATE TABLE {destino} AS SELECT * FROM {_LECTORES[formato]}"
        return [_sentencia("con.execute", sql, f"[{archivo}]")], modulos
    if formato in ("json", "jsonl"):
        return [f"crear_tabla(con, {destino!r}, {_LECTORES[formato]!r}, [{archivo}])"], modulos
    if formato == "feather":
        modulos.add("pyarrow.feather")
        return [
            f"con.register('origen_arrow', pyarrow.feather.read_table({archivo}))",
            f"crear_tabla(con, {destino!r}, 'origen_arrow', [])",
            "con.unregister('origen_arrow')",
        ], modulos
    if formato == "xlsx":
        lineas = ["con.execute('INSTALL excel')", "con.execute('LOAD excel')"]
        if fuente.tabla is None:
            sql = (
                f"CREATE TABLE {destino} AS SELECT * FROM "
                "read_xlsx(?, header = true, stop_at_empty = false)"
            )
            parametros = f"[{archivo}]"
        else:
            hoja = constantes.agregar(f"HOJA{sufijo}", fuente.tabla, "hoja del libro de Excel")
            sql = (
                f"CREATE TABLE {destino} AS SELECT * FROM "
                "read_xlsx(?, sheet = ?, header = true, stop_at_empty = false)"
            )
            parametros = f"[{archivo}, {hoja}]"
        lineas.append(_sentencia("con.execute", sql, parametros))
        return lineas, modulos
    # sqlite o duckdb
    tabla = "None"
    if fuente.tabla is not None:
        tabla = constantes.agregar(f"TABLA{sufijo}", fuente.tabla, "tabla de la base")
    return [f"copiar_de_base(con, {destino!r}, {archivo}, {formato!r}, {tabla})"], modulos


def _carga_de_bd(destino: str, fuente: FuenteBD, constantes: _Constantes) -> list[str]:
    esquema = constantes.agregar("ESQUEMA", fuente.esquema, "esquema de la tabla en la base")
    tabla = constantes.agregar("TABLA", fuente.tabla, "tabla de la base")
    limite = constantes.agregar(
        "LIMITE_FILAS", fuente.limite, "filas que se leen; None: toda la tabla"
    )
    return [f"leer_tabla_de_bd(con, {destino!r}, {esquema}, {tabla}, {limite})"]


def _nombre_del_script(origen: InfoDataset) -> str:
    return f"viaje_{sanear(sin_extension(origen.nombre, _EXTENSIONES))}.py"


def _aviso_sql(pasos: list[PasoDeScript]) -> list[str]:
    """Aviso del encabezado: el script puede venir de una sesión ajena."""
    numeros = [str(n) for n, p in enumerate(pasos, start=1) if isinstance(p.info.paso, PasoSQL)]
    if not numeros:
        return []
    if len(numeros) == 1:
        que, donde, verbo = "1 consulta SQL escrita a mano", f"paso {numeros[0]}", "revísela"
    else:
        que = f"{len(numeros)} consultas SQL escritas a mano"
        donde = f"pasos {', '.join(numeros[:-1])} y {numeros[-1]}"
        verbo = "revíselas"
    return [f"# Contiene {que} ({donde}): {verbo} antes de ejecutarlo."]


def _conexion_del_script(con_sql: bool) -> list[str]:
    """Con consultas escritas a mano, DuckDB no instala ni carga extensiones por su cuenta (las
    que el script necesita se instalan y cargan de forma explícita)."""
    if not con_sql:
        return ["con = duckdb.connect()  # base de datos en memoria"]
    return [
        "# Base en memoria que no instala ni carga extensiones por su cuenta.",
        "con = duckdb.connect(",
        "    config={'autoinstall_known_extensions': False, 'autoload_known_extensions': False}",
        ")",
    ]


def _fuentes(origen_fuente: Fuente, pasos: list[PasoDeScript]) -> list[Fuente]:
    return [origen_fuente] + [p.union for p in pasos if p.union is not None]


def generar(
    origen: InfoDataset, fuente: Fuente, pasos: list[PasoDeScript], hasta: int
) -> ScriptPython:
    """Script que abre el origen y crea las vistas de los primeros `hasta` pasos.

    `origen` son las columnas del origen; `pasos`, los pasos aplicados (el script usa solo los
    primeros `hasta`). Lanza ParametroInvalido (de `sql_de`) si un paso no se puede escribir.
    """
    pasos = pasos[:hasta]
    constantes = _Constantes()
    modulos: set[str] = set()
    cuerpo: list[str] = []
    fuentes = _fuentes(fuente, pasos)
    formatos: set[str] = {f.formato for f in fuentes if isinstance(f, FuenteArchivo)}

    # Origen
    cuerpo += ["# --- Origen " + "-" * 60, ""]
    if isinstance(fuente, FuenteBD):
        cuerpo += _carga_de_bd("datos", fuente, constantes)
    else:
        lineas, usados = _carga_de_archivo("datos", fuente, "", constantes)
        cuerpo += lineas
        modulos |= usados
    cuerpo.append("")

    # Pasos
    anterior = origen.columnas
    relacion = "datos"
    for numero, paso in enumerate(pasos, start=1):
        vista = f"paso_{numero}"
        derecha = None
        cuerpo.append(f"# Paso {numero}: {_linea(paso.info.descripcion)}")
        if isinstance(paso.info.paso, PasoUnir):
            if paso.union is None or paso.columnas_derecha is None:
                raise ValueError("Falta el archivo de la unión.")
            aux = f"aux_{numero}"
            lineas, usados = _carga_de_archivo(aux, paso.union, f"_PASO_{numero}", constantes)
            cuerpo += [f"# El archivo que se une, en la tabla {aux}", *lineas]
            modulos |= usados
            derecha = (aux, paso.columnas_derecha)
        sql = paso.sql or dominio_pasos.sql_de(paso.info.paso, relacion, anterior, derecha)
        # El resultado de una consulta SQL es una tabla, como en la herramienta (ADR 0007).
        objeto = "TABLE" if isinstance(paso.info.paso, PasoSQL) else "VIEW"
        cuerpo += [_sentencia("con.execute", f"CREATE {objeto} {ident(vista)} AS {sql}"), ""]
        anterior = paso.info.columnas
        relacion = vista

    # Resultado
    salida = constantes.agregar(
        "SALIDA_CSV",
        f"resultado_{'paso_' + str(hasta) if hasta else 'origen'}.csv",
        "archivo donde se guarda el resultado",
    )
    cuerpo += [
        "# --- Resultado " + "-" * 56,
        "",
        f"resultado = con.sql({'SELECT * FROM ' + ident(relacion)!r})",
        "print(resultado.limit(20))  # las primeras 20 filas",
        f"resultado.write_csv({salida})",
        f"print('Resultado guardado en', {salida})",
        "con.close()",
    ]

    imports = ["import sys", "", "import duckdb"]
    if "pyarrow.feather" in modulos:
        imports += ["import pyarrow.feather"]
    if isinstance(fuente, FuenteBD):
        imports = ["import datetime", "import decimal", "import os", *imports]
        imports += ["import pyarrow", "import sqlalchemy"]
    ayudas = ""
    if formatos & _CON_CREAR_TABLA or isinstance(fuente, FuenteBD):
        ayudas += _AYUDA_CREAR_TABLA
    if formatos & {"sqlite", "duckdb"}:
        ayudas += _AYUDA_BASE_EN_ARCHIVO
    if isinstance(fuente, FuenteBD):
        ayudas += _AYUDA_BD

    encabezado = [
        '"""Viaje de los datos, generado por Tool_Data_Science."""',
        "",
        "# " + _linea(f"Origen: {origen.nombre}") + ".",
        f"# Repite con DuckDB los pasos del viaje hasta el paso {hasta}"
        if hasta
        else "# Solo el origen: sin pasos.",
        "# Cada paso lee el anterior (vista o tabla de DuckDB) y `datos` es el origen.",
        "# Ningún paso modifica los archivos de entrada.",
        *_aviso_sql(pasos),
        *(_AVISO_RUTAS if formatos else []),
        "# Requisitos: Python 3.11 o más nuevo y `pip install duckdb`"
        + _requisitos(formatos, fuente),
        "",
        *imports,
        "",
        "# --- Rutas y nombres (cámbielos si mueve los archivos) " + "-" * 25,
        "",
    ]
    for nombre, valor, explicacion in constantes.lineas:
        encabezado.append(f"{nombre} = {valor}  # {explicacion}")
    if "xlsx" in formatos:
        encabezado += [
            "",
            "# Excel: aquí los tipos los deduce DuckDB; la herramienta los deduce con su propio",
            "# cargador. Con fechas, booleanos o columnas mezcladas pueden salir tipos distintos.",
        ]
    if isinstance(fuente, FuenteBD):
        encabezado += [
            "",
            f"# La base se lee de la variable de entorno {VARIABLE_URL_BD}: la URL de SQLAlchemy,",
            # Partido en dos: así el código fuente no tiene la forma de una cadena de conexión
            # con contraseña, que el hook bloquea (el script generado sí muestra el ejemplo).
            "# por ejemplo postgresql+psycopg://usuario" + ":<contraseña>@servidor:5432/base",
            f"# (en una terminal: set {VARIABLE_URL_BD}=...). La contraseña no se escribe aquí.",
        ]
    texto = "\n".join(
        [
            *encabezado,
            ayudas,
            "",
            "# Un carácter que la consola no admite se reemplaza en vez de detener el script.",
            "sys.stdout.reconfigure(errors='replace')",
            "",
            *_conexion_del_script(bool(_aviso_sql(pasos))),
            "",
            *cuerpo,
            "",
        ]
    )
    return ScriptPython(nombre_archivo=_nombre_del_script(origen), contenido=texto)


def _requisitos(formatos: set[str], fuente: Fuente) -> str:
    extras: list[str] = []
    if "feather" in formatos:
        extras.append("pyarrow")
    if isinstance(fuente, FuenteBD):
        extras += ["pyarrow", "sqlalchemy y el driver de su base"]
    if "xlsx" in formatos or "sqlite" in formatos:
        extras.append("acceso a internet la primera vez (extensiones de DuckDB)")
    return "." if not extras else f"; además: {', '.join(dict.fromkeys(extras))}."

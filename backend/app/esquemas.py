"""Contrato de la API. Los tipos del frontend se generan de aquí (npm run tipos)."""

from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr

# Valor de una celda en JSON. Las fechas van como texto "YYYY-MM-DD".
Valor = str | int | float | bool | None
Formato = Literal["csv", "tsv", "json", "jsonl", "parquet", "feather", "xlsx", "sqlite", "duckdb"]
TipoColumna = Literal["entero", "decimal", "texto", "fecha", "booleano"]
TipoGrafico = Literal["barras", "lineas", "dispersion", "histograma"]
Agregacion = Literal["conteo", "suma", "promedio"]
Direccion = Literal["asc", "desc"]
MotorBD = Literal["postgresql", "mysql", "sqlserver"]  # mysql incluye MariaDB
ModoCarga = Literal["completa", "parte"]
# Cifrado de la conexión con un servidor que no es este equipo (en 127.0.0.1, localhost o ::1 los
# datos no pasan por la red y no se exige). verificado: TLS con el certificado comprobado;
# sin_verificar: TLS sin comprobar el certificado; sin_cifrado: sin exigir TLS.
Cifrado = Literal["verificado", "sin_verificar", "sin_cifrado"]
# Nombre de equipo o dirección IP, sin comas, barras ni espacios (ver ADR 0004).
PATRON_SERVIDOR = r"^[A-Za-z0-9:][A-Za-z0-9.\-:]*$"

MAX_CANTIDAD_FILAS = 500


class ErrorRespuesta(BaseModel):
    detalle: str


def respuestas_error(*codigos: int) -> dict[int | str, dict[str, Any]]:
    """Documenta en el OpenAPI que esos códigos responden con ErrorRespuesta."""
    return {c: {"model": ErrorRespuesta} for c in codigos}


class Archivo(BaseModel):
    id: str = Field(description='"<índice de carpeta>/<ruta relativa>", generado por el servidor')
    nombre: str
    carpeta: str = Field(description="Nombre de la carpeta permitida que lo contiene")
    formato: Formato
    tamano_bytes: int


class AbrirDataset(BaseModel):
    archivo_id: str = Field(min_length=1, max_length=1024)
    tabla: str | None = Field(
        default=None,
        max_length=256,
        description="Hoja de un Excel o tabla de SQLite o DuckDB (de /api/archivos/tablas); "
        "por defecto, la primera",
    )


class Columna(BaseModel):
    nombre: str
    tipo: TipoColumna


class InfoDataset(BaseModel):
    nombre: str
    tabla: str | None = Field(description="Hoja o tabla abierta; None si el formato no tiene")
    filas: int
    columnas: list[Columna]
    nota: str | None = Field(
        default=None,
        description="Aviso sobre lo cargado, por ejemplo que solo se copiaron las primeras filas",
    )


class PaginaFilas(BaseModel):
    total: int
    filas: list[dict[str, Valor]]


class Histograma(BaseModel):
    bordes: list[float] = Field(description="31 bordes de 30 tramos de igual ancho")
    conteos: list[int]


class Frecuente(BaseModel):
    valor: Valor
    conteo: int


class PerfilColumna(BaseModel):
    nombre: str
    tipo: TipoColumna
    nulos: int
    unicos: int
    unicos_aproximado: bool = Field(description="True si `unicos` es una estimación")
    min: Valor
    max: Valor
    media: float | None
    histograma: Histograma | None = Field(description="Solo en columnas numéricas")
    frecuentes: list[Frecuente] | None = Field(description="Solo en texto y booleano: los 10 más")
    frecuentes_aproximado: bool = Field(
        description="True si los 10 valores se eligieron con un método aproximado; "
        "sus conteos son exactos"
    )


class Perfil(BaseModel):
    filas: int
    columnas: list[PerfilColumna]


class Grafico(BaseModel):
    tipo: TipoGrafico
    x: str
    y: str | None
    agregacion: Agregacion
    puntos: list[tuple[Valor, Valor]] = Field(
        description="Pares [x, y]. En histograma: [inicio del tramo, conteo]"
    )
    muestreado: bool = Field(description="True si se muestran solo parte de los datos")
    nota: str | None = Field(description="Explica el recorte, por ejemplo las 50 más frecuentes")


# --- Bases de datos en servidores ---------------------------------------------------------------


class NuevaConexion(BaseModel):
    nombre: str = Field(min_length=1, max_length=100, description="Nombre para reconocerla")
    motor: MotorBD
    servidor: str = Field(min_length=1, max_length=253, pattern=PATRON_SERVIDOR)
    puerto: int = Field(ge=1, le=65535)
    base: str = Field(min_length=1, max_length=128)
    usuario: str = Field(min_length=1, max_length=128)
    cifrado: Cifrado = "verificado"
    contrasena: SecretStr | None = Field(
        default=None,
        max_length=1024,
        description="Se guarda solo en el almacén de credenciales de Windows; nunca se devuelve",
    )


class Conexion(BaseModel):
    """Conexión guardada. Nunca lleva la contraseña."""

    id: str
    nombre: str
    motor: MotorBD
    servidor: str
    puerto: int
    base: str
    usuario: str
    cifrado: Cifrado
    tiene_contrasena: bool


class TablaBD(BaseModel):
    esquema: str
    nombre: str


class Mensaje(BaseModel):
    mensaje: str
    aviso: str | None = Field(
        default=None,
        description="Advertencia para mostrar aparte, por ejemplo que el usuario puede escribir",
    )


class AbrirTablaBD(BaseModel):
    conexion_id: str = Field(min_length=1, max_length=64)
    esquema: str = Field(min_length=1, max_length=256)
    tabla: str = Field(min_length=1, max_length=256)
    modo: ModoCarga = Field(
        default="parte",
        description="completa: toda la tabla; parte: las primeras `filas` que entrega la base",
    )
    filas: int | None = Field(
        default=None,
        ge=1,
        le=1_000_000_000,
        description="Solo con modo parte; por defecto TDS_FILAS_BD (1.000.000)",
    )


# --- Pasos del viaje de los datos (Fase 4, ADR 0005) -------------------------------------------

MAX_PASOS = 50
OperadorFiltro = Literal[
    "igual",
    "distinto",
    "mayor",
    "mayor_igual",
    "menor",
    "menor_igual",
    "contiene",
    "vacio",
    "no_vacio",
]
OperadorCalculo = Literal["suma", "resta", "multiplicacion", "division"]
FuncionAgregada = Literal["conteo", "suma", "promedio", "minimo", "maximo"]
NombreColumna = Annotated[str, Field(min_length=1, max_length=256)]


class PasoFiltrar(BaseModel):
    tipo: Literal["filtrar"] = "filtrar"
    columna: NombreColumna
    operador: OperadorFiltro
    valor: Valor = Field(
        default=None,
        description="Con vacio y no_vacio no se usa. Las fechas van como texto AAAA-MM-DD",
    )


class PasoCambiarTipo(BaseModel):
    tipo: Literal["cambiar_tipo"] = "cambiar_tipo"
    columna: NombreColumna
    nuevo_tipo: TipoColumna


class PasoLimpiarNulos(BaseModel):
    tipo: Literal["limpiar_nulos"] = "limpiar_nulos"
    columnas: list[NombreColumna] = Field(
        default_factory=list, max_length=1000, description="Vacía: todas las columnas"
    )
    accion: Literal["eliminar_filas", "rellenar"]
    valor: Valor = Field(default=None, description="Solo con rellenar")


class PasoRenombrar(BaseModel):
    tipo: Literal["renombrar"] = "renombrar"
    columna: NombreColumna
    nuevo_nombre: NombreColumna


class PasoColumnaCalculada(BaseModel):
    tipo: Literal["columna_calculada"] = "columna_calculada"
    nombre: NombreColumna
    izquierda: NombreColumna
    operador: OperadorCalculo
    derecha_columna: NombreColumna | None = Field(
        default=None, description="Una columna o un número a la derecha, no los dos"
    )
    derecha_numero: float | None = None


class AgregacionPaso(BaseModel):
    funcion: FuncionAgregada
    columna: NombreColumna | None = Field(default=None, description="None solo con conteo")


class PasoAgrupar(BaseModel):
    tipo: Literal["agrupar"] = "agrupar"
    por: list[NombreColumna] = Field(
        default_factory=list,
        max_length=20,
        description="Columnas de grupo; vacía: un resumen de toda la tabla en una sola fila",
    )
    agregaciones: list[AgregacionPaso] = Field(min_length=1, max_length=20)


class PasoUnir(BaseModel):
    tipo: Literal["unir"] = "unir"
    archivo_id: str = Field(min_length=1, max_length=1024, description="De /api/archivos")
    tabla: str | None = Field(default=None, max_length=256, description="Hoja o tabla del archivo")
    columna_izquierda: NombreColumna
    columna_derecha: NombreColumna
    tipo_union: Literal["interna", "izquierda"] = "interna"


MAX_CONSULTA_SQL = 10_000  # caracteres de una consulta escrita a mano


class PasoSQL(BaseModel):
    """Consulta SELECT escrita a mano (Fase 7, ADR 0007). Lee `anterior` (el paso anterior),
    `origen` (lo que se abrió) y `paso_1`, `paso_2`... (los pasos previos). El servidor la valida
    antes de ejecutarla: solo lectura, solo esos nombres y solo funciones permitidas."""

    tipo: Literal["sql"] = "sql"
    consulta: str = Field(min_length=1, max_length=MAX_CONSULTA_SQL)


Paso = Annotated[
    PasoFiltrar
    | PasoCambiarTipo
    | PasoLimpiarNulos
    | PasoRenombrar
    | PasoColumnaCalculada
    | PasoAgrupar
    | PasoUnir
    | PasoSQL,
    Field(discriminator="tipo"),
]


class InfoPaso(BaseModel):
    indice: int = Field(description="1 para el primer paso; 0 es el origen")
    paso: Paso
    descripcion: str = Field(description="Qué hace el paso, en una frase en español")
    filas_antes: int
    filas_despues: int
    columnas: list[Columna] = Field(description="Columnas después del paso")
    columnas_agregadas: list[str]
    columnas_quitadas: list[str]
    nota: str | None = Field(
        default=None, description="Aviso, por ejemplo cuántos valores no se pudieron convertir"
    )


class Viaje(BaseModel):
    origen: InfoDataset
    pasos: list[InfoPaso]


# --- Exportar (Fase 5) -------------------------------------------------------------------------

FormatoExportacion = Literal["csv", "parquet", "xlsx"]
# Excel admite 1.048.576 filas por hoja, una de ellas para los encabezados.
MAX_FILAS_EXCEL = 1_048_575


class ScriptPython(BaseModel):
    """Script de Python que repite el viaje de los datos con DuckDB, fuera de la herramienta."""

    nombre_archivo: str = Field(
        description="Nombre sugerido para guardarlo, por ejemplo viaje_ventas.py"
    )
    contenido: str


# --- Sesiones guardadas (Fase 6, ADR 0006) -----------------------------------------------------

VERSION_SESION: Literal[1] = 1  # versión del formato del archivo de sesión
FORMATO_SESION: Literal["tool-data-science/sesion"] = "tool-data-science/sesion"
MAX_BYTES_SESION = 1_000_000  # tamaño máximo de un archivo de sesión importado
NombreSesion = Annotated[str, Field(min_length=1, max_length=80)]


class OrigenArchivo(AbrirDataset):
    """Pedido con que se abrió un archivo; `tabla` es la hoja o tabla que realmente se abrió."""

    model_config = ConfigDict(extra="forbid")
    tipo: Literal["archivo"] = "archivo"


class OrigenBD(AbrirTablaBD):
    """Pedido con que se abrió una tabla de una base en un servidor (sin contraseña ni URL)."""

    model_config = ConfigDict(extra="forbid")
    tipo: Literal["bd"] = "bd"


OrigenSesion = Annotated[OrigenArchivo | OrigenBD, Field(discriminator="tipo")]


class ContenidoSesion(BaseModel):
    """Lo que se guarda en `datos/.tds/sesiones/<id>.json` y lo que se exporta o importa: la
    receta (qué se abrió y qué pasos se aplicaron), nunca los datos."""

    model_config = ConfigDict(extra="forbid")
    formato: Literal["tool-data-science/sesion"] = FORMATO_SESION
    version: Literal[1] = VERSION_SESION
    nombre: NombreSesion
    creada: AwareDatetime
    actualizada: AwareDatetime
    origen: OrigenSesion
    pasos: list[Paso] = Field(default_factory=list, max_length=MAX_PASOS)
    importada: bool = Field(
        default=False,
        description="Vino de un archivo importado y todavía no se abrió: la interfaz pide "
        "confirmar antes de aplicar sus pasos",
    )


class Sesion(BaseModel):
    """Una sesión de la lista."""

    id: str = Field(description="Identificador generado por el servidor")
    nombre: str
    creada: AwareDatetime
    actualizada: AwareDatetime
    origen: str = Field(description="Qué se abre, en una frase: archivo y hoja, o conexión y tabla")
    pasos: int = Field(description="Cantidad de pasos del viaje")
    consultas_sql: int = Field(
        description="Cuántos de esos pasos son consultas SQL escritas a mano (ADR 0007)"
    )
    importada: bool = Field(description="Importada y todavía no abierta")


class GuardarSesion(BaseModel):
    nombre: NombreSesion


class RenombrarSesion(BaseModel):
    nombre: NombreSesion


class SesionAbierta(BaseModel):
    """Resultado de reabrir una sesión: lo abierto y cuántos pasos se pudieron aplicar."""

    info: InfoDataset = Field(description="El origen abierto (como al abrir un archivo o tabla)")
    aplicados: int = Field(description="Pasos que se aplicaron, en orden")
    total: int = Field(description="Pasos que tenía la sesión")
    origen: OrigenSesion = Field(description="Lo que se abrió, con la hoja o tabla real")
    aviso: str | None = Field(
        default=None,
        description="Si un paso no se pudo aplicar: cuál y por qué, en una frase",
    )

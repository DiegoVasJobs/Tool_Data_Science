"""Contrato de la API. Los tipos del frontend se generan de aquí (npm run tipos)."""

from typing import Any, Literal

from pydantic import BaseModel, Field, SecretStr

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

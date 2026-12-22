"""Contrato de la API. Los tipos del frontend se generan de aquí (npm run tipos)."""

from typing import Any, Literal

from pydantic import BaseModel, Field

# Valor de una celda en JSON. Las fechas van como texto "YYYY-MM-DD".
Valor = str | int | float | bool | None
Formato = Literal["csv", "xlsx", "parquet"]
TipoColumna = Literal["entero", "decimal", "texto", "fecha", "booleano"]
TipoGrafico = Literal["barras", "lineas", "dispersion", "histograma"]
Agregacion = Literal["conteo", "suma", "promedio"]
Direccion = Literal["asc", "desc"]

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
    archivo_id: str
    hoja: str | None = Field(default=None, description="Solo para Excel; por defecto, la primera")


class Columna(BaseModel):
    nombre: str
    tipo: TipoColumna


class InfoDataset(BaseModel):
    nombre: str
    hoja: str | None
    filas: int
    columnas: list[Columna]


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
    min: Valor
    max: Valor
    media: float | None
    histograma: Histograma | None = Field(description="Solo en columnas numéricas")
    frecuentes: list[Frecuente] | None = Field(description="Solo en texto y booleano: los 10 más")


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

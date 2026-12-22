# Backend

FastAPI + DuckDB. Python 3.11 con uv (`pyproject.toml` y `uv.lock` con versiones fijadas). Todos los comandos se ejecutan en esta carpeta.

## Correr

```bash
uv sync                           # instala las dependencias del lockfile
uv run python -m app.preparar     # instala la extensión de Excel de DuckDB (internet, una vez)
uv run python -m app              # http://127.0.0.1:8765; opciones: --puerto, --datos RUTA, --abrir
```

Sirve `../frontend/dist`: compile antes el frontend y reinicie el servidor después de cada `npm run build` (lee `index.html` al iniciar). Variables `TDS_CARPETAS_EXTRA`, `TDS_MEMORIA_DUCKDB`, `TDS_MAX_TEMP_DUCKDB` y `TDS_MAX_EXCEL_DESCOMPRIMIDO` (bytes descomprimidos máximos de un .xlsx, por defecto 2 GB = 2147483648; más que eso se rechaza antes de abrirlo): ver el [README raíz](../README.md) y `app/config.py`.

## Probar

```bash
uv run pytest                     # incluye una medición de 10 millones de filas que se salta si falta el parquet del spike 01
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
uv run python -c "import duckdb, python_calamine"   # comprueba que Smart App Control no bloquea las librerías nativas (HANDOFF E-002)
```

La prueba de junction de `tests/test_archivos.py` solo corre en Windows. Los datos de las pruebas son ficticios (ver `tests/datos.py`).

## Estructura (`app/`)

| Carpeta | Contenido |
|---|---|
| `esquemas.py` | Contrato de la API (modelos de Pydantic). Lo importan todas las capas; no importa ninguna |
| `api/` | Rutas (`/api/archivos`, `/api/dataset`). Sin lógica |
| `servicios/` | `dataset.py` (archivo abierto, uno a la vez), `perfil.py`, `grafico.py`. No conocen HTTP |
| `conectores/` | `archivos.py` (listado y resolución segura de rutas), `excel.py` (hojas y detección de tipos) |
| `motor/` | `conexion.py`: conexión de DuckDB con límites, bloqueo, tipos y valores de salida |
| `seguridad/` | `middleware.py`: `Host` completo (con puerto), token, `Origin`, cabeceras y CSP en todas las respuestas (también 400, 401, 403 y 500), `Cache-Control: no-store` en `/api/*` y 500 genérico para errores no controlados |
| `config.py`, `errores.py`, `main.py`, `__main__.py` | Configuración, errores con mensaje para la persona usuaria, armado de la app y arranque |
| `openapi.py` | `uv run python -m app.openapi` imprime el esquema OpenAPI (de ahí salen los tipos del frontend) |

## Decisiones

- Un archivo abierto a la vez; abrir otro cierra el anterior y su tabla.
- Al abrir, el archivo se copia a una tabla de DuckDB y después se bloquea la conexión (ADR 0002). Solo se arma SQL con nombres de columna validados y citados; los valores y rutas van como parámetros.
- Sin `/docs` ni `/openapi.json` en ejecución.
- En DuckDB 2.0, `max_temp_directory_size` se ignora dentro de `connect()`: se aplica con `SET`.
- Los segmentos de ruta con `*`, `?`, `[` o `]` no se ofrecen en la lista ni se pueden abrir (DuckDB los tomaría como patrón y abriría varios archivos).
- `perfil()` se calcula una vez por archivo abierto y se guarda; abrir otro o cerrar lo descarta.
- Medición (spike 01, parquet de 10 millones de filas): `filas(desde=9_000_000, cantidad=100, orden=None)` tarda unos 0,65 s con `ORDER BY rowid LIMIT OFFSET`; bajo el límite de 1 s, no se cambió la consulta.

## Excel: cómo se detectan los tipos

La hoja se lee como texto y el tipo de cada columna se decide con todos sus valores no vacíos. Excel guarda fechas y booleanos como números, así que las columnas numéricas se sondean con una lectura nativa (`_sondear`). Límites conscientes, fijados con pruebas en `tests/test_excel.py`:

- Fecha o booleano se decide mirando solo la **primera celda no vacía** de la columna. Si esa celda es un número común y las siguientes son fechas, la columna queda numérica.
- Se sondean como máximo `_MAX_SONDEOS` (4) filas distintas, para no encarecer la apertura. Las columnas cuya primera celda no vacía está en una quinta fila distinta no se sondean y quedan numéricas aunque sean fechas.
- Una columna con solo "no"/"sí"/"si" (en cualquier combinación, también solo "no") se toma como booleana.

## Limitaciones conocidas

- Los enteros mayores que 2^53 pierden precisión en los bordes del histograma (los bordes se calculan en coma flotante).

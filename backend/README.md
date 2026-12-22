# Backend

FastAPI + DuckDB. Python 3.11 con uv (`pyproject.toml` y `uv.lock` con versiones fijadas). Todos los comandos se ejecutan en esta carpeta.

## Correr

```bash
uv sync                           # instala las dependencias del lockfile
uv run python -m app.preparar     # instala la extensión de Excel de DuckDB (internet, una vez)
uv run python -m app              # http://127.0.0.1:8765; opciones: --puerto, --datos RUTA, --abrir
```

Sirve `../frontend/dist`: compile antes el frontend y reinicie el servidor después de cada `npm run build` (lee `index.html` al iniciar). Variables `TDS_CARPETAS_EXTRA`, `TDS_MEMORIA_DUCKDB` y `TDS_MAX_TEMP_DUCKDB`: ver el [README raíz](../README.md) y `app/config.py`.

## Probar

```bash
uv run pytest                     # 170 pruebas
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
uv run python -c "import duckdb, python_calamine"   # comprueba que Smart App Control no bloquea las librerías nativas (HANDOFF E-002)
```

La prueba de junction de `tests/test_archivos.py` solo corre en Windows. Los datos de las pruebas son ficticios (ver `tests/datos.py`).

## Estructura (`app/`)

| Carpeta | Contenido |
|---|---|
| `api/` | Rutas (`/api/archivos`, `/api/dataset`) y contrato en `esquemas.py`. Sin lógica |
| `servicios/` | `dataset.py` (archivo abierto, uno a la vez), `perfil.py`, `grafico.py`. No conocen HTTP |
| `conectores/` | `archivos.py` (listado y resolución segura de rutas), `excel.py` (hojas y detección de tipos) |
| `motor/` | `conexion.py`: conexión de DuckDB con límites, bloqueo, tipos y valores de salida |
| `seguridad/` | `middleware.py`: token, `Origin`, cabeceras y CSP. El `Host` lo valida `TrustedHostMiddleware` en `main.py` |
| `config.py`, `errores.py`, `main.py`, `__main__.py` | Configuración, errores con mensaje para la persona usuaria, armado de la app y arranque |
| `openapi.py` | `uv run python -m app.openapi` imprime el esquema OpenAPI (de ahí salen los tipos del frontend) |

## Decisiones

- Un archivo abierto a la vez; abrir otro cierra el anterior y su tabla.
- Al abrir, el archivo se copia a una tabla de DuckDB y después se bloquea la conexión (ADR 0002). Solo se arma SQL con nombres de columna validados y citados; los valores y rutas van como parámetros.
- Sin `/docs` ni `/openapi.json` en ejecución.
- En DuckDB 2.0, `max_temp_directory_size` se ignora dentro de `connect()`: se aplica con `SET`.

# Tool Data Science

Herramienta local de análisis de datos. Abre un archivo (CSV, TSV, JSON, Excel, Parquet, Feather, SQLite o DuckDB), muestra su tabla, el perfil de cada columna y gráficos. Corre en el navegador, con un servidor Python en la misma computadora.

**Nada sale de la computadora.** El servidor escucha solo en `127.0.0.1`. La interfaz no usa CDN, fuentes externas ni telemetría. Los archivos se abren por ruta desde carpetas permitidas, sin subirlos. Después de cargar un archivo, la conexión de DuckDB se bloquea: no puede leer ni escribir otros archivos ni cambiar su configuración. Las bases SQLite y DuckDB se abren en solo lectura (ver [Seguridad](#seguridad)). El repositorio solo contiene datos ficticios (`datos_ejemplo/`).

> Estado: versión simple (Fase 2) y más formatos de archivo (Fase 3a) terminados. Siguiente: bases de datos (Fase 3b). Ver [lo que viene](#lo-que-viene).

## Capturas

Todas con los datos ficticios de `datos_ejemplo/`.

| | |
|---|---|
| ![Tabla paginada de ventas en escritorio, con columnas ordenables y los números alineados a la derecha](docs/capturas/escritorio-tabla.png) | ![Perfil de columnas en escritorio: tipo, vacíos, valores distintos, fechas mínima y máxima, y los valores más frecuentes de las columnas de texto](docs/capturas/escritorio-perfil.png) |
| Tabla paginada y ordenable | Perfil de cada columna |
| ![Gráfico de barras en escritorio: cantidad de filas por región](docs/capturas/escritorio-barras.png) | ![Gráfico de líneas en escritorio: suma por fecha](docs/capturas/escritorio-lineas.png) |
| Gráfico de barras | Gráfico de líneas |
| ![Gráfico en celular con tema oscuro](docs/capturas/celular-oscuro-grafico.png) | ![Archivo Excel abierto en celular con tema oscuro](docs/capturas/celular-oscuro-excel.png) |
| Gráfico en celular, tema oscuro | Excel en celular, tema oscuro |
| ![Base SQLite abierta en escritorio: selector de tabla con «pedidos» elegida y sus 3000 filas](docs/capturas/escritorio-sqlite.png) | |
| SQLite con elección de tabla | |

## Qué hace hoy

- **Formatos:** un archivo abierto a la vez.

  | Formato | Extensiones | Notas |
  |---|---|---|
  | CSV y TSV | `.csv`, `.tsv` | Separador y tipos detectados por DuckDB; el TSV usa tabulación |
  | JSON | `.json`, `.jsonl`, `.ndjson` | Lista de objetos o un objeto por línea. Los campos anidados (objetos, listas) se muestran como texto JSON |
  | Parquet | `.parquet` | |
  | Feather / Arrow | `.feather`, `.arrow` | Los campos anidados se muestran como texto JSON |
  | Excel | `.xlsx` | Con selector de **hoja** |
  | SQLite | `.sqlite`, `.sqlite3`, `.db` | Con selector de **tabla**. Para `.db` se mira la cabecera del archivo para saber si es SQLite o DuckDB |
  | DuckDB | `.duckdb`, `.db` | Con selector de **tabla** |

  Una columna que solo tiene nulos se muestra como texto.
- **Tabla:** páginas de 100 filas (25 si el archivo tiene más de 100 columnas) y orden por columna, calculados en el servidor (los nulos van al final).
- **Perfil de columnas:** tipo, nulos, valores únicos, mínimo, máximo, media, histograma de 30 tramos (columnas numéricas) y los 10 valores más frecuentes (texto y booleanos). Se calcula aparte: la tabla y los gráficos se pueden usar mientras el perfil carga. **Con más de 1.000.000 de filas** los valores únicos son una estimación (`approx_count_distinct`) y los 10 más frecuentes de las columnas de texto se eligen con un método aproximado (los conteos de esos 10 son exactos); la interfaz lo indica en cada tarjeta. Los demás valores del perfil siguen siendo exactos.
- **Gráficos:** barras, líneas, dispersión e histograma, con ECharts. Los datos llegan ya agregados; si hay recorte o muestra (por ejemplo, 10 mil puntos en dispersión), la interfaz lo indica.
- **Interfaz:** en español, tema claro u oscuro según el sistema, usable desde 360 px de ancho.

### Lo que viene


| Fase | Contenido |
|---|---|
| 3a | Hecha: TSV, JSON, JSON por líneas, Feather, SQLite y archivos DuckDB; perfil sin bloqueos y aproximado con más de 1 millón de filas |
| 3b | Bases de datos (PostgreSQL, MySQL/MariaDB, SQL Server) en solo lectura, con credenciales en el almacén de Windows |
| 4 | Transformaciones registradas como pasos (filtrar, limpiar, unir, agrupar) y diagrama del flujo con filas conservadas y descartadas |
| 5 | Exportar el flujo como script de Python, exportar resultados y gráficos, versión 1.0 |

## Instalación y uso en Windows

Requisitos: Python 3.11, [uv](https://docs.astral.sh/uv/) y Node 24.

```bash
# Backend (carpeta backend/)
uv sync
uv run python -m app.preparar     # instala las extensiones de Excel y SQLite de DuckDB; necesita internet una vez

# Frontend (carpeta frontend/)
npm ci
npm run build
```

Copie sus archivos a la carpeta `datos/` en la raíz del repositorio (se crea al iniciar; está ignorada por git) o pruebe con los de `datos_ejemplo/`: `ventas.csv`, `ventas.parquet` y `ventas.feather` (mismas 5.000 filas), `inventario.xlsx`, `tienda.sqlite` (tablas `clientes` y `pedidos`) y `eventos.jsonl` (2.000 filas con un campo anidado). Luego, desde `backend/`:

```bash
uv run python -m app              # abre http://127.0.0.1:8765
```

Opciones de `python -m app`: `--puerto` (por defecto 8765), `--datos RUTA` (carpeta de datos en lugar de `datos/`) y `--abrir` (abre el navegador al iniciar).

El servidor lee `frontend/dist/index.html` al iniciar: después de cada `npm run build`, reinícielo.

### Variables de entorno

| Variable | Qué hace | Por defecto |
|---|---|---|
| `TDS_CARPETAS_EXTRA` | Carpetas adicionales desde las que se pueden abrir archivos, separadas por `;` en Windows. Solo se define aquí, nunca desde la interfaz | ninguna |
| `TDS_MEMORIA_DUCKDB` | Tope de memoria de DuckDB; al pasarlo, DuckDB usa disco | `2GB` |
| `TDS_MAX_TEMP_DUCKDB` | Tope del disco temporal de DuckDB (`datos/.tmp_duckdb`, se vacía al iniciar y al cerrar) | `20GB` |
| `TDS_MAX_EXCEL_DESCOMPRIMIDO` | Tamaño descomprimido máximo de un `.xlsx`, en bytes; uno más grande se rechaza antes de abrirlo | `2147483648` (2 GB) |

## Arquitectura

```mermaid
flowchart LR
    N["Navegador<br/>React + TypeScript + ECharts"] -- "HTTP solo a 127.0.0.1<br/>cabecera con token" --> M["Middlewares<br/>Host, Origin, token, CSP"]
    M --> A["api<br/>rutas FastAPI"]
    A --> S["servicios<br/>abrir, filas, perfil, gráfico"]
    S --> D["motor<br/>DuckDB con límites y bloqueo"]
    S --> C["conectores<br/>carpetas permitidas, formatos, Excel, SQLite y DuckDB"]
    C -. "lee por ruta" .-> F[("datos/")]
    D -. "tabla de trabajo" .-> F
```

- **Backend por capas** (`backend/app/`): `api` solo recibe, valida y responde; `servicios` no conoce HTTP; `conectores` lista y resuelve rutas y lee cada formato (`cargar.py`, `excel.py`, `base_archivo.py`); `motor` arma la conexión de DuckDB (límites, bloqueo, tipos). `seguridad` es un middleware ASGI propio.
- **Contrato único:** los modelos de `app/esquemas.py` generan el OpenAPI y de él salen los tipos del frontend (`npm run tipos`), así que ambos lados no pueden desalinearse sin que falle la verificación de tipos.
- **Frontend por responsabilidades** (`frontend/src/`): `api` (cliente tipado), `lib` (lógica pura con pruebas), `hooks` y `componentes`. No calcula estadísticas: las pide al servidor.
- **Un solo proceso:** FastAPI sirve el build del frontend. Node solo hace falta para compilar.

### Stack

| Capa | Tecnología |
|---|---|
| Backend | Python 3.11, FastAPI 0.168.4, uvicorn 0.58.0 |
| Motor de datos | DuckDB 2.0.0, python-calamine 0.11.0 (Excel), pyarrow 26.0.1 (Feather) |
| Frontend | React 19.3.1, TypeScript 5.9.3, Vite 8.4.5, TanStack Table 9.3.6, ECharts 6.1.0 |
| Pruebas | pytest 9.2.0, Vitest 5.1.2, Playwright 1.66.1 |
| Calidad | ruff 0.17.8, mypy 2.5.0, ESLint 10.17.0 |
| Entorno de Python | uv, con versiones fijadas en `uv.lock` |

### Por qué estas decisiones

- [ADR 0001: arquitectura y stack](docs/decisiones/0001-arquitectura-y-stack.md): navegador con servidor local, backend y frontend separados.
- [ADR 0002: DuckDB con tabla de trabajo](docs/decisiones/0002-motor-de-datos.md): pandas queda fuera.
- [ADR 0003: abrir archivos por ruta](docs/decisiones/0003-abrir-archivos.md): sin subida; protección contra páginas web abiertas en el mismo navegador.
- [Spike 01](spikes/01-motor-datos/README.md): se compararon pandas, pandas con pyarrow, Polars (lazy y en memoria) y DuckDB (vista y tabla) con 100 mil, 1 millón y 10 millones de filas y un tope de 2.000 MB. **Solo DuckDB con tabla de trabajo cumplió todos los criterios**: con 10 millones de filas en CSV calcula el perfil completo en 3,05 s (mediana de 3 repeticiones), mientras que pandas, con o sin pyarrow, superó el tope en las 12 repeticiones.

## Seguridad

Un servidor local sigue siendo un blanco: cualquier página abierta en el mismo navegador puede intentar hablarle. Controles y dónde se prueban (`backend/tests/`):

| Amenaza | Control | Prueba |
|---|---|---|
| Página ajena que llega al servidor por DNS rebinding | Se rechaza todo `Host` que no sea `127.0.0.1:<puerto>` o `localhost:<puerto>` (400) | `test_seguridad.py` |
| Página ajena que envía peticiones (CSRF) | Token aleatorio por arranque en la cabecera `X-TDS-Token` (401); `Origin` propio obligatorio en métodos que cambian estado (403); sin cabeceras CORS | `test_seguridad.py` |
| Scripts o recursos inyectados o externos | CSP sin `unsafe-inline` ni `unsafe-eval` (`connect-src 'self'`), `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy: no-referrer`, `Cross-Origin-Resource-Policy`, `Permissions-Policy`, en todas las respuestas, incluidos los errores 400 y 500; la página no tiene `<style>` ni atributos `style` en el HTML (los estilos que aplica React o ECharts por JavaScript sí los permite la CSP) | `test_seguridad.py` |
| Abrir archivos fuera de las carpetas permitidas | La interfaz solo envía ids generados por el servidor; se rechazan rutas absolutas, `..`, byte nulo, `:` (flujos NTFS) y nombres que terminan en punto o espacio; los enlaces simbólicos y junctions que salen de la carpeta se ignoran | `test_archivos.py` (la prueba de junction solo corre en Windows) |
| Leer o escribir archivos desde SQL, adjuntar bases, cambiar la configuración o cargar extensiones | `enable_external_access = false` y `lock_configuration = true` después de cargar; la ruta del archivo va como parámetro | `test_motor.py`, `test_dataset.py` |
| Inyección SQL por nombre de columna | El nombre se valida contra las columnas de la tabla y se cita como identificador | `test_dataset.py`, `test_excel.py` |
| Agotar memoria o disco con un archivo grande | `memory_limit` y `max_temp_directory_size` de DuckDB; tope de tamaño descomprimido para Excel (se cuentan los bytes realmente descomprimidos, no solo el tamaño declarado); perfil aproximado con más de 1.000.000 de filas; carpeta temporal vaciada al iniciar y al cerrar | `test_motor.py`, `test_excel.py`, `test_perfil.py` |
| Un archivo SQLite o DuckDB con vistas, macros o escritura que toquen otros archivos | Se adjunta en solo lectura a una conexión aparte y desechable, con `enable_external_access = false` antes de leer datos; solo se listan y abren las tablas base (nunca vistas ni macros) y los nombres de tabla salen de esa lista; a la conexión de trabajo solo llegan las filas, nunca se adjunta el archivo | `test_base_archivo.py` |
| Datos del usuario en la caché del navegador | `Cache-Control: no-store` en la página y en toda la API | `test_seguridad.py` |
| Rutas del equipo en mensajes de error | Los errores dicen qué pasó y qué hacer, sin la ruta | `test_dataset.py` |
| Datos reales o claves en el repositorio | `datos/` ignorada; hook local `.githooks/pre-commit`; gitleaks sobre todo el historial en el CI | job `secretos` del CI |

**Límites conocidos:**
- Si el equipo tiene varias cuentas de Windows, otra cuenta puede conectarse al puerto local y obtener el token de la página. La herramienta está pensada para una sola persona por equipo.
- El tope de tamaño de los Excel se comprueba primero con el tamaño declarado en el zip y después contando los bytes que realmente se descomprimen, y corta al pasar el tope.
- `.github/auditoria/pip-audit.txt` (dependencias de `pip-audit` con hashes) no lo actualiza Dependabot: se regenera a mano.
- La carpeta de datos no puede tener `*`, `?`, `[` ni `]` en su ruta (DuckDB los toma como patrón); el programa lo avisa al iniciar.

## Calidad

- **Pruebas:** 276 de backend (pytest, `backend/tests/`), 77 unitarias de frontend (Vitest, `frontend/tests/unit/`) y 66 E2E con Playwright (33 en celular de 360 px y 33 en escritorio de 1280 px, `frontend/tests/e2e/`). Cada prueba E2E exige 0 errores de consola, 0 violaciones de CSP y 0 peticiones a otros sitios; también se miden el salto de diseño (CLS menor de 0,02 en la carga) y la estabilidad del gráfico al actualizarse.
- **Verificaciones estáticas:** ruff (lint y formato) y mypy en el backend; ESLint y `tsc` en el frontend.
- **CI** (GitHub Actions, `.github/workflows/ci.yml`), 4 jobs: `backend` (instalación con `uv sync --locked`, lint, formato, tipos, pytest y `pip-audit`, instalado con hashes desde `.github/auditoria/pip-audit.txt`), `frontend` (lint, tipos, pruebas, build y `npm audit --audit-level=high`), `e2e` (Playwright con Chromium) y `secretos` (gitleaks sobre todo el historial). Las acciones están fijadas por SHA de commit y el binario de gitleaks se descarga y verifica con su SHA256.
- **Dependabot** semanal para Python, npm y GitHub Actions, hacia `dev`. DuckDB 2.0.1 está excluida porque Smart App Control de Windows bloquea su binario nativo.

## Estructura

```
backend/            FastAPI + DuckDB (app/ y tests/)
frontend/           React + TypeScript + Vite (src/ y tests/)
datos_ejemplo/      Datos ficticios para probar y para las capturas
datos/              Sus datos reales (ignorada por git; se crea al iniciar)
docs/decisiones/    ADR: decisiones de arquitectura
docs/capturas/      Capturas de este README
scripts/            Generador de los datos de ejemplo
spikes/             Pruebas de tecnología antes de decidir (01: motor de datos)
.github/            CI y Dependabot
```

Más detalle: [`backend/README.md`](backend/README.md) y [`frontend/README.md`](frontend/README.md).

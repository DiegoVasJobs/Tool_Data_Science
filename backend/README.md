# Backend

FastAPI + DuckDB. Python 3.11 con uv (`pyproject.toml` y `uv.lock` con versiones fijadas). Todos los comandos se ejecutan en esta carpeta.

## Correr

```bash
uv sync                           # instala las dependencias del lockfile
uv run python -m app.preparar     # instala las extensiones excel y sqlite de DuckDB (internet, una vez)
uv run python -m app              # http://127.0.0.1:8765; opciones: --puerto, --datos RUTA, --abrir
                                  # (es la única forma de arranque prevista: ignora PYTHON_KEYRING_BACKEND salvo con TDS_PERMITIR_KEYRING_PRUEBAS=1)
```

Sirve `../frontend/dist`: compile antes el frontend y reinicie el servidor después de cada `npm run build` (lee `index.html` al iniciar). Variables `TDS_CARPETAS_EXTRA`, `TDS_MEMORIA_DUCKDB`, `TDS_MAX_TEMP_DUCKDB` `TDS_MAX_EXCEL_DESCOMPRIMIDO` (bytes descomprimidos máximos de un .xlsx, por defecto 2 GB = 2147483648; más que eso se rechaza antes de abrirlo), `TDS_FILAS_BD` (filas de «Una parte» al abrir una tabla de una base en un servidor; 1000000) y `TDS_SEGUNDOS_CONSULTA_BD` (tiempo máximo de la consulta que copia la tabla; 3600): ver el [README raíz](../README.md) y `app/config.py`.

## Probar

```bash
uv run pytest                     # 687 pruebas (576 corren, 99 con marcador `bd` se saltan sin Docker y 12 por diseño); incluye una medición de 10 millones de filas que se salta si falta el parquet del spike 01
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
uv run python -c "import duckdb, python_calamine"   # comprueba que Smart App Control no bloquea las librerías nativas (HANDOFF E-002)
```

Pruebas de bases de datos en servidores: las unitarias (`test_bd.py`, `test_conexiones.py`, `test_api_conexiones.py`) usan SQLite a través de SQLAlchemy y un almacén de credenciales en memoria (`KeyringMemoria`, fixture automático de `tests/conftest.py`): nunca tocan el almacén de Windows. Las de integración (`tests/integracion_bd/`, marcador `bd`, 72 pruebas) usan PostgreSQL, MariaDB y SQL Server de `../docker/compose.bd-pruebas.yml` con datos ficticios y necesitan Docker; sin los contenedores se saltan. Se corren con:

```bash
uv run python ../scripts/bd_pruebas.py pruebas   # sube los contenedores, corre `pytest -m bd -v` y los baja
```

`bd_pruebas.py` genera la contraseña de las bases (`TDS_PRUEBA_CONTRASENA`) en memoria; si la variable ya está definida, la usa y no baja los contenedores (se baja con `... abajo`). La prueba de solo lectura de SQL Server se salta por diseño (ver ADR 0004). `tests/keyring_e2e.py` es el almacén en memoria del servidor de las pruebas E2E.

La prueba de junction de `tests/test_archivos.py` solo corre en Windows. Los datos de las pruebas son ficticios (ver `tests/datos.py`). Archivos principales de la Fase 3a: `test_formatos.py` (un formato por prueba, anidados y errores), `test_base_archivo.py` (SQLite y DuckDB: tablas, solo lectura y bloqueos) y `test_perfil.py` (perfil sin bloqueos y aproximado).

## Estructura (`app/`)

| Carpeta | Contenido |
|---|---|
| `esquemas.py` | Contrato de la API (modelos de Pydantic). Lo importan todas las capas; no importa ninguna |
| `api/` | Rutas (`/api/archivos`, incluida `/api/archivos/tablas`, `/api/dataset`, `POST /api/dataset/bd` y `/api/conexiones`: listar, crear, probar sin guardar, borrar y listar tablas). Sin lógica |
| `servicios/` | `dataset.py` (archivo o tabla de una base abierta, uno a la vez; cada consulta usa su propio cursor), `perfil.py` (por lotes de columnas), `grafico.py`, `conexiones.py` (`GestorConexiones`: conexiones guardadas en JSON sin contraseña, contraseña en keyring, prueba y lista de tablas, preparación de la carga). No conocen HTTP |
| `conectores/` | `archivos.py` (listado y resolución segura de rutas), `cargar.py` (extensión → formato y carga de cada formato en la tabla `datos`; hojas o tablas a elegir), `excel.py` (hojas, tope de tamaño y detección de tipos), `base_archivo.py` (SQLite y DuckDB en solo lectura; aplanado de columnas anidadas a texto JSON), `bd.py` (PostgreSQL, MySQL/MariaDB y SQL Server con SQLAlchemy: motor de solo lectura sin pool, lista de tablas y vistas sin esquemas del sistema, copia por lotes de 50.000 filas con Arrow a la tabla `datos`) |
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
- `perfil()` se calcula una vez por archivo abierto y se guarda; abrir otro o cerrar lo descarta. Se calcula con un cursor propio, sin el cerrojo de la conexión: la tabla y los gráficos no esperan. Abrir otro archivo o cerrar interrumpe los cursores en curso.
- Con más de 1.000.000 de filas (`UMBRAL_APROXIMADO` en `servicios/perfil.py`) los valores únicos usan `approx_count_distinct` y los 10 más frecuentes de las columnas de texto se eligen con `approx_top_k` (sus conteos se calculan exactos). La API lo indica con `unicos_aproximado` y `frecuentes_aproximado` en cada columna del perfil.
- Gráficos de barras por columnas con muchos valores distintos: se mantiene la nota «las 50 más frecuentes» (campo `nota` del gráfico); no hay aviso adicional de lentitud.
- Formatos: `cargar.py` decide por la extensión (`.csv`, `.tsv`, `.json`, `.jsonl`/`.ndjson`, `.parquet`, `.feather`/`.arrow`, `.xlsx`, `.sqlite`/`.sqlite3`, `.duckdb`, `.db`). Para `.db` se lee la cabecera del archivo (SQLite o DuckDB). Las columnas anidadas (STRUCT, LIST, MAP) pasan a texto JSON y una columna de solo nulos pasa a texto. Feather se lee con pyarrow y se registra en DuckDB.
- API: `GET /api/archivos/tablas?id=...` (antes `/hojas`) devuelve las hojas de un Excel o las tablas de un SQLite o DuckDB; `POST /api/dataset` recibe `tabla` (antes `hoja`) y `InfoDataset.tabla` es la hoja o tabla abierta (`null` si el formato no tiene).
- SQLite y DuckDB (`base_archivo.py`): el archivo se adjunta en solo lectura a una conexión desechable, se apaga `enable_external_access` antes de leer datos, se listan solo tablas base (con `duckdb_tables()`) y el nombre pedido debe estar en esa lista. A la conexión de trabajo solo llegan las filas por lotes de Arrow; el archivo nunca se adjunta a ella. SQLite requiere la extensión `sqlite` (`app.preparar`).
- Medición (spike 01, parquet de 10 millones de filas): `filas(desde=9_000_000, cantidad=100, orden=None)` tarda unos 0,65 s con `ORDER BY rowid LIMIT OFFSET`; bajo el límite de 1 s, no se cambió la consulta.

## Bases de datos en servidores (ADR 0004)

- Sin SQL libre: el nombre de esquema y tabla pedido se compara con la lista del inspector de SQLAlchemy y se cita con SQLAlchemy.
- Solo lectura: PostgreSQL con `default_transaction_read_only=on`; MySQL/MariaDB con `SET SESSION TRANSACTION READ ONLY`; SQL Server sin modo de sesión (solo `SELECT` propios y `ROLLBACK`; se recomienda `db_datareader`). Espera de conexión de 10 s y tiempo máximo de consulta de `TDS_SEGUNDOS_CONSULTA_BD`.
- Cada operación abre su conexión (`NullPool`) y se desecha el motor al terminar.
- Los errores del driver se reemplazan por una frase fija (`ConexionFallida`, 502): su texto puede traer servidor, usuario o parte de la contraseña.
- «Una parte de N filas» son las primeras N que entrega la base (`LIMIT` o `TOP`); se piden N + 1 para saber si hay más, y `InfoDataset.nota` lo informa. No se hace `count(*)`.
- Conexiones: `datos/.tds/conexiones.json` sin contraseña (escritura atómica); contraseña en keyring (servicio `tool-data-science`, cuenta = id de la conexión). La API devuelve `tiene_contrasena`, nunca la contraseña.
- Perfil por lotes de columnas (R-1): 300 columnas × 200 filas pasó de fallar por memoria a 0,39 s con 16 consultas. Usa `UNPIVOT` en tablas chicas y `UNION ALL` en grandes (umbral de 3.000.000 de celdas).

## Excel: cómo se detectan los tipos

La hoja se lee como texto y el tipo de cada columna se decide con todos sus valores no vacíos. Excel guarda fechas y booleanos como números, así que las columnas numéricas se sondean con una lectura nativa (`_sondear`). Límites conscientes, fijados con pruebas en `tests/test_excel.py`:

- Fecha o booleano se decide mirando solo la **primera celda no vacía** de la columna. Si esa celda es un número común y las siguientes son fechas, la columna queda numérica.
- Se sondean como máximo `_MAX_SONDEOS` (4) filas distintas, para no encarecer la apertura. Las columnas cuya primera celda no vacía está en una quinta fila distinta no se sondean y quedan numéricas aunque sean fechas.
- Una columna con solo "no"/"sí"/"si" (en cualquier combinación, también solo "no") se toma como booleana.

## Limitaciones conocidas

- Los enteros mayores que 2^53 pierden precisión en los bordes del histograma (los bordes se calculan en coma flotante).

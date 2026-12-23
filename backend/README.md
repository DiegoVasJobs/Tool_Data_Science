# Backend

FastAPI + DuckDB. Python 3.11 con uv (`pyproject.toml` y `uv.lock` con versiones fijadas). Todos los comandos se ejecutan en esta carpeta.

## Correr

```bash
uv sync                           # instala las dependencias del lockfile
uv run python -m app.preparar     # instala las extensiones excel y sqlite de DuckDB (internet, una vez)
uv run python -m app              # http://127.0.0.1:8765; opciones: --puerto, --datos RUTA, --abrir
                                  # (es la única forma de arranque prevista: ignora PYTHON_KEYRING_BACKEND salvo con TDS_PERMITIR_KEYRING_PRUEBAS=1)
```

Sirve `../frontend/dist`: compile antes el frontend y reinicie el servidor después de cada `npm run build` (lee `index.html` al iniciar). Variables `TDS_SEGUNDOS_EXPORTAR` (tiempo máximo de exportar los datos de un paso; 600 s), `TDS_SEGUNDOS_PASO`, `TDS_SEGUNDOS_CONSULTA`, `TDS_SEGUNDOS_COLUMNAS`, `TDS_MAX_FILAS_UNION`, `TDS_MAX_FILAS_ARCHIVO_UNION` (Fase 4, ver el README principal), `TDS_CARPETAS_EXTRA`, `TDS_MEMORIA_DUCKDB`, `TDS_MAX_TEMP_DUCKDB` `TDS_MAX_EXCEL_DESCOMPRIMIDO` (bytes descomprimidos máximos de un .xlsx, por defecto 2 GB = 2147483648; más que eso se rechaza antes de abrirlo), `TDS_FILAS_BD` (filas de «Una parte» al abrir una tabla de una base en un servidor; 1000000) y `TDS_SEGUNDOS_CONSULTA_BD` (tiempo máximo de la consulta que copia la tabla; 3600): ver el [README raíz](../README.md) y `app/config.py`.

## Probar

```bash
uv run pytest                     # 1672 pruebas recolectadas (1561 corren sin Docker en Windows y 111 se saltan: marcador `bd` y las que se saltan por diseño); incluye una medición de 10 millones de filas que se salta si falta el parquet del spike 01
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
uv run python -c "import duckdb, python_calamine"   # comprueba que Smart App Control no bloquea las librerías nativas (HANDOFF E-002)
```

Pruebas de bases de datos en servidores: las unitarias (`test_bd.py`, `test_conexiones.py`, `test_api_conexiones.py`) usan SQLite a través de SQLAlchemy y un almacén de credenciales en memoria (`KeyringMemoria`, fixture automático de `tests/conftest.py`): nunca tocan el almacén de Windows. Las de integración (`tests/integracion_bd/`, marcador `bd`, 99 recolectadas) usan PostgreSQL, MariaDB y SQL Server de `../docker/compose.bd-pruebas.yml` con datos ficticios y necesitan Docker; sin los contenedores se saltan. Se corren con:

```bash
uv run python ../scripts/bd_pruebas.py pruebas   # sube los contenedores, corre `pytest -m bd -v` y los baja
```

`bd_pruebas.py` genera la contraseña de las bases (`TDS_PRUEBA_CONTRASENA`) en memoria; si la variable ya está definida, la usa y no baja los contenedores (se baja con `... abajo`). La prueba de solo lectura de SQL Server se salta por diseño (ver ADR 0004). `tests/keyring_e2e.py` es el almacén en memoria del servidor de las pruebas E2E.

La prueba de junction de `tests/test_archivos.py` solo corre en Windows. Los datos de las pruebas son ficticios (ver `tests/datos.py`). Archivos principales de la Fase 3a: `test_formatos.py` (un formato por prueba, anidados y errores), `test_base_archivo.py` (SQLite y DuckDB: tablas, solo lectura y bloqueos) y `test_perfil.py` (perfil sin bloqueos y aproximado).

## Estructura (`app/`)

| Carpeta | Contenido |
|---|---|
| `esquemas.py` | Contrato de la API (modelos de Pydantic). Lo importan todas las capas; no importa ninguna |
| `api/` | Rutas (`/api/archivos`, incluida `/api/archivos/tablas`, `/api/dataset`, `POST /api/dataset/bd`, `/api/conexiones`: listar, crear, probar sin guardar, borrar y listar tablas, y `/api/pasos`: ver el viaje, agregar un paso, deshacer el último, quitar todos y `GET /api/pasos/script`, el script de Python; `GET /api/exportar?formato=csv|parquet|xlsx&paso=N`, la descarga de los datos de un paso). `filas`, `perfil` y `grafico` aceptan el parámetro `paso` (0 es el origen; por defecto el último). Sin lógica |
| `dominio/` | Funciones puras, sin DuckDB ni archivos (ADR 0005). `sql.py`: `ident` (cita un nombre de columna), `mostrar_numero` (escribe un número como la interfaz: coma decimal, puntos desde cinco cifras), `literal` (única forma de escribir un valor en el SQL de un paso: texto, entero, decimal, fecha ISO y booleano; rechaza NaN, infinito y texto largo) y `mostrar` (acorta un valor para un mensaje). `pasos.py`: `sql_de` (arma el `SELECT` de cada paso sobre la relación anterior, validando columnas y tipos) y `descripcion` (frase en español del paso). `script.py`: arma el texto del script de Python que repite el viaje (función pura, ver «Exportar»). `nombres.py`: `sanear` y `sin_extension`, nombres de archivo seguros a partir de texto libre |
| `servicios/` | `dataset.py` (archivo o tabla de una base abierta, uno a la vez; cada consulta usa su propio cursor), `perfil.py` (por lotes de columnas), `grafico.py`, `conexiones.py` (`GestorConexiones`: conexiones guardadas en JSON sin contraseña, contraseña en keyring, prueba y lista de tablas, preparación de la carga), `pasos.py` (describir y contar una vista, y cargar el archivo de una unión en la tabla `aux_N`). `exportar.py` (escritura de un paso a CSV, Parquet o Excel). Los pasos (agregar, deshacer, quitar), `exportar` y `script` se piden a `GestorDataset`. No conocen HTTP |
| `conectores/` | `archivos.py` (listado y resolución segura de rutas), `cargar.py` (extensión → formato y carga de cada formato en la tabla `datos`; hojas o tablas a elegir), `excel.py` (hojas, tope de tamaño y detección de tipos), `base_archivo.py` (SQLite y DuckDB en solo lectura; aplanado de columnas anidadas a texto JSON), `bd.py` (PostgreSQL, MySQL/MariaDB y SQL Server con SQLAlchemy: motor de solo lectura sin pool, lista de tablas y vistas sin esquemas del sistema, copia por lotes de 50.000 filas con Arrow a la tabla `datos`) |
| `motor/` | `conexion.py`: conexión de DuckDB con límites, bloqueo, tipos y valores de salida |
| `seguridad/` | `middleware.py`: `Host` completo (con puerto), token, `Origin`, cabeceras y CSP en todas las respuestas (también 400, 401, 403 y 500), `Cache-Control: no-store` en `/api/*` y 500 genérico para errores no controlados |
| `config.py`, `errores.py`, `main.py`, `__main__.py` | Configuración, errores con mensaje para la persona usuaria, armado de la app y arranque |
| `openapi.py` | `uv run python -m app.openapi` imprime el esquema OpenAPI (de ahí salen los tipos del frontend) |

## Decisiones

- Un archivo abierto a la vez; abrir otro cierra el anterior y su tabla.
- Al abrir, el archivo se copia a una tabla de DuckDB y después se bloquea la conexión (ADR 0002). Solo se arma SQL con nombres de columna validados y citados; los valores y rutas van como parámetros. En las vistas de los pasos (que no aceptan parámetros) los valores pasan por `literal()` de `app/dominio/sql.py` (ADR 0005).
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

## Pasos del viaje (ADR 0005)

- Cada paso es una vista `paso_N` de DuckDB sobre `datos` o sobre la vista anterior. No copia datos. `GestorDataset` guarda por paso su información (`InfoPaso`), su forma (filas y columnas) y el nombre de su vista; máximo `MAX_PASOS` = 50. Abrir otro archivo borra los pasos.
- Pasos: `filtrar`, `cambiar_tipo`, `limpiar_nulos`, `renombrar`, `columna_calculada`, `agrupar`, `unir` y `sql` (unión discriminada por `tipo` en `esquemas.py`). Solo `sql` lleva texto escrito por la persona usuaria (ver «Consultas SQL»).
- Los valores se escriben solo con `literal()`, porque una vista de DuckDB no acepta parámetros. Los nombres de columna se validan contra las columnas del paso anterior y se citan con `ident()`. `_RELACION` en `dominio/pasos.py` limita los nombres de relación a `datos`, `paso_N` y `aux_N`.
- Comportamientos fijados con pruebas (`test_pasos_dominio.py`, `test_pasos.py`, `test_api_pasos.py`):
  - «vacío» en texto es nulo, cadena vacía o solo espacios; en otros tipos, nulo. `distinto` incluye las filas vacías;
  - `cambiar_tipo` valida con una expresión regular antes de `TRY_CAST` (texto a entero y a decimal) y una nota del paso dice cuántos valores quedaron vacíos;
  - dividir por cero da vacío (`NULLIF(derecha, 0)`; DuckDB 2.0.0 daría `inf` o `NaN`); las operaciones entre enteros usan `HUGEINT`;
  - `agrupar` nombra las agregaciones `conteo`, `suma_<col>`, `promedio_<col>`, `minimo_<col>` y `maximo_<col>` (con `_2`, `_3` si se repite) y ordena por las columnas de grupo para paginar con orden estable;
  - al unir, una columna del otro archivo con un nombre repetido lleva el sufijo `_2`; la columna de unión del otro lado no se repite si se llama igual.
- Unir: el otro archivo se carga con una conexión propia (`abrir_conexion`) con una carpeta temporal hermana de la de trabajo (`<carpeta temporal>_union`), no con la conexión desechable de `base_archivo.py`, porque el semáforo de esa no es reentrante. Sus filas pasan por un lector de Arrow a la tabla `aux_N` de la conexión de trabajo, ya bloqueada. La carpeta se borra al terminar y al iniciar.
- Deshacer: se interrumpen solo las consultas del paso que se quita, se espera a que terminen y se borra su vista (y su tabla `aux_N`). El perfil de cada paso se calcula una vez y se guarda por número de paso.
- Si un paso falla al calcularse (por ejemplo, un desborde), el mensaje no incluye el texto de DuckDB.

## Consultas SQL (Fase 7, ADR 0007)

- Paso `{"tipo": "sql", "consulta": "..."}` (hasta 10.000 caracteres). Puede leer `anterior`, `origen` y `paso_1`…`paso_{n-1}`.
- `dominio/sql_libre.py` valida el árbol de `json_serialize_sql` con listas de lo permitido (tablas, tipos de nodo, funciones de `dominio/funciones_sql.py`). `servicios/pasos.py::crear_sql` comprueba que el texto final (`WITH anterior AS (…), origen AS (…) SELECT * FROM (<consulta>)`) contenga el mismo árbol. Guarda el resultado en `aux_N` y crea `paso_N` como vista sobre ella.
- La consulta se analiza, planifica y ejecuta en un proceso aparte (`motor/aislado.py` lanza `motor/proceso_sql.py`) con tope de memoria del sistema, que se mata al vencer el tiempo o al cancelar. Solo se copian las columnas que la consulta nombra (todas con `*` y casos parecidos). Las filas van y vuelven en archivos Arrow de `<carpeta temporal>_sql/`, que se borra al terminar y al iniciar.
- Topes: `TDS_MAX_FILAS_UNION` filas, 1.000 columnas y `TDS_SEGUNDOS_PASO`. Listas, estructuras, mapas, intervalos, binarios y otros tipos quedan como texto; `HUGEINT` (suma de enteros) pasa a `BIGINT`; una fecha con zona horaria pasa a fecha sin zona; una celda no puede pasar de 1.000.000 de caracteres.
- No se aceptan: funciones con punto (`columna.upper()`), listas de tamaño fijo (`INTEGER[3]`), parámetros, `SHOW`, `DESCRIBE`, `SUMMARIZE` ni `PIVOT` sin `IN`.
- Agregar una función a la lista exige revisarla: que no lea configuración ni catálogos, que no ejecute otra función por su nombre y que no reserve memoria según un número escrito. Pruebas: `test_sql_libre.py` y `test_paso_sql.py`; al actualizar DuckDB hay que volver a correrlas.

## Exportar (Fase 5)

- **Datos de un paso** (`api/exportar.py`, `servicios/exportar.py`): la conexión principal está bloqueada y no puede escribir. Las filas del paso salen por un lector de Arrow de un cursor de esa conexión (con tiempo máximo `TDS_SEGUNDOS_EXPORTAR`, y se corta al abrir, cerrar o deshacer) y las escribe una conexión aparte con `COPY ... TO`: su carpeta temporal está dentro de la carpeta única de la exportación (`<carpeta temporal>_exportar/exportar_<id>/`), solo puede acceder a esa carpeta (`allowed_directories`), no puede cambiar su configuración y usa la mitad de la memoria configurada. El texto del `COPY` lo arma el servidor con constantes y la ruta de salida como parámetro. La ruta envía el archivo con `FileResponse` y, al terminar de enviarlo, libera el cupo y borra la carpeta (`BackgroundTask`); la carpeta se vacía al arrancar.
- **Cancelar pedidos**: si el navegador aborta un pedido de `filas`, `perfil` o `grafico`, la ruta (`async`, con `api/cancelable.py`) avisa al servicio con un `threading.Event` y se interrumpe la consulta de DuckDB; responde `Cancelada` (409, «Se canceló la consulta.»), sin cursores ni hilos pendientes. Un perfil cancelado no se guarda; quien esperaba ese mismo perfil lo calcula él. Agregar un paso (`POST /api/pasos`) se cancela igual: el paso se corta y no queda.
- Una exportación a la vez (semáforo). Si está tomado, el pedido espera hasta `SEGUNDOS_ESPERA_CUPO` (2 s), por si la anterior está terminando de enviarse, y después responde `Ocupado` (429); solo un pedido espera a la vez y los demás reciben 429 enseguida. `terminar()` libera el cupo antes de borrar la carpeta. La ruta es `async` y usa `api/cancelable.py` (el mismo ayudante que `filas`, `perfil` y `grafico`): corre la escritura en un hilo y cada 0,25 s mira si el navegador cortó la petición (`request.is_disconnected()`); si cortó, activa un `threading.Event` que `Corte.vigilar` revisa, se interrumpe la escritura y se responde `Cancelada` (409), sin dejar archivos. Si se cancela la propia ruta (al cerrar el servidor), el archivo que el hilo entregue igual se borra y libera el cupo. Excel admite hasta 1.048.575 filas (`MAX_FILAS_EXCEL`); con más, el error pide usar CSV, Parquet o un filtro. Excel necesita la extensión `excel` (`app.preparar`). Nombre de descarga: `<archivo>[_<tabla>]_paso<N>.<formato>` saneado con `dominio/nombres.py`.
- **Script de Python** (`dominio/script.py`, `GET /api/pasos/script`): función pura que arma un `.py` con `duckdb`. El SQL de cada paso sale de `pasos.sql_de`, el mismo de la herramienta (en un paso SQL, el `SELECT` que se ejecutó, y el script crea una tabla en vez de una vista). Rutas, hojas, tablas y SQL se escriben con `repr()` como literales de Python; la ruta del archivo va como parámetro de la lectura. De una base en un servidor solo se lee la URL de la variable de entorno `TDS_URL_BD`: ni la contraseña ni la URL van en el script. `tests/test_script.py` ejecuta el script generado en un subproceso y compara su resultado con el de la herramienta.

## Sesiones guardadas (Fase 6, ADR 0006)

- `servicios/sesiones.py` (`GestorSesiones`): cada sesión es un `ContenidoSesion` (la receta: origen y pasos, nunca datos ni contraseñas) en `datos/.tds/sesiones/<id>.json`, con `id = secrets.token_hex(8)` y escritura atómica (temporal y reemplazo). Un candado serializa las escrituras y otro las reaperturas.
- `listar` ordena por `actualizada` (la más reciente primero) y omite sin error los archivos dañados o con nombre que no es un id hexadecimal. `origen` es una frase: `archivo, hoja` o `conexión: esquema.tabla`; si la conexión ya no existe lo dice.
- `abrir` pasa el `archivo_id` por `archivos.resolver` (carpetas permitidas) o la tabla por `GestorConexiones.preparar_carga`, y aplica los pasos con `GestorDataset.agregar_paso`. Si un paso falla, se detiene y `aviso` dice cuántos se aplicaron y por qué falló el siguiente. Un origen que no se puede abrir devuelve el error del resolvedor o de la conexión.
- `importar` guarda con id nuevo, `actualizada` = ahora y **`importada = true`** (aunque el archivo diga lo contrario); no comprueba rutas ni conexiones (se comprueban al abrir). La interfaz pide confirmar antes de abrir una importada; al abrirla se quita la marca. `exportar` entrega `<nombre saneado>.sesion.json` con `Content-Disposition` ASCII en `filename` y UTF-8 en `filename*`.
- **Reabrir es atómico:** después de abrir el origen, `GestorDataset.apertura()` da (generación, origen) y cada paso se agrega con `agregar_paso(paso, generacion=…)`, que lo rechaza (`MSG_OTRA_APERTURA`) si otra petición abrió otra cosa entretanto. Un error inesperado cierra lo abierto.
- **Topes:** `MAX_SESIONES` (500) y `MAX_BYTES_SESIONES` (50 MB entre todas); un archivo importado, `MAX_BYTES_SESION` (1 MB, en la ruta). `listar` recuerda lo leído y solo relee los archivos con otra fecha de cambio o tamaño. Al iniciar se borran los `*.tmp` de escrituras cortadas.

## Excel: cómo se detectan los tipos

La hoja se lee como texto y el tipo de cada columna se decide con todos sus valores no vacíos. Excel guarda fechas y booleanos como números, así que las columnas numéricas se sondean con una lectura nativa (`_sondear`). Límites conscientes, fijados con pruebas en `tests/test_excel.py`:

- Fecha o booleano se decide mirando solo la **primera celda no vacía** de la columna. Si esa celda es un número común y las siguientes son fechas, la columna queda numérica.
- Se sondean como máximo `_MAX_SONDEOS` (4) filas distintas, para no encarecer la apertura. Las columnas cuya primera celda no vacía está en una quinta fila distinta no se sondean y quedan numéricas aunque sean fechas.
- Una columna con solo "no"/"sí"/"si" (en cualquier combinación, también solo "no") se toma como booleana.

## Limitaciones conocidas

- Los enteros mayores que 2^53 pierden precisión en los bordes del histograma (los bordes se calculan en coma flotante).

# Tool Data Science

Herramienta local de análisis de datos para abrir un archivo o una tabla de una base de datos, ver su tabla, el perfil de cada columna y gráficos, y seguir **el viaje de los datos**: cada transformación es un paso de un diagrama que se puede revisar, deshacer, exportar y repetir como un script de Python. Es un proyecto de portafolio y la herramienta de uso diario de su autor.

**Todo corre en su equipo y nada sale de él.** El servidor escucha solo en `127.0.0.1`; la interfaz no usa CDN, fuentes externas ni telemetría; los archivos se abren por ruta, sin subirlos.

![Viaje de los datos en escritorio: botón para descargar los datos del paso, diagrama con el origen y tres pasos (filtrar, columna calculada y agrupar), lista de pasos, botón para descargar el script de Python y detalle del paso elegido con filas antes y después](docs/capturas/escritorio-viaje.png)

> Estado: [versión 1.0.0](https://github.com/DiegoVasJobs/Tool_Data_Science/releases/tag/v1.0.0) publicada en `main` (2026-12-23), con las fases 1 a 5 y la auditoría completa de seguridad, accesibilidad y rendimiento corregida. En `dev`, para la próxima versión: sesiones guardadas, consultas SQL escritas a mano, y cálculos que se cortan en el servidor al cancelarlos. Cómo está hecho cada archivo: [guía del proyecto](docs/guia/README.md). Ver [Estado del proyecto](#estado-del-proyecto).

## Qué se puede hacer

- [Abrir archivos](#formatos-de-archivo): CSV, TSV, JSON, Excel, Parquet, Feather, SQLite y DuckDB, por ruta desde carpetas permitidas.
- [Conectarse a bases en servidores](#bases-de-datos): PostgreSQL, MySQL o MariaDB y SQL Server, en solo lectura y con la contraseña en el almacén de credenciales de Windows.
- [Ver la tabla, el perfil y los gráficos](#tabla-perfil-y-gráficos): tabla paginada y ordenable en el servidor, perfil por columna, barras, líneas, dispersión e histograma.
- [Seguir el viaje de los datos](#el-viaje-de-los-datos): siete tipos de paso con formulario, diagrama del recorrido y gráfico de flujo (Sankey) de las filas que pasan por cada paso.
- [Escribir consultas SQL](#consultas-sql): un `SELECT` como un paso más, que lee el paso anterior, cualquier paso previo o los datos de origen.
- [Guardar y reabrir sesiones](#sesiones-guardadas): lo abierto y sus pasos quedan en una lista para retomarlos después; se pueden exportar e importar como archivo.
- [Exportar](#exportar): los datos de cualquier paso (CSV, Parquet o Excel), los gráficos (PNG o SVG) y el viaje como un script de Python que lo repite sin la herramienta.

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
| ![Base SQLite abierta en escritorio: selector de tabla con «pedidos» elegida y sus 3000 filas](docs/capturas/escritorio-sqlite.png) | ![Tabla de PostgreSQL abierta en escritorio: conexión guardada, lista de tablas, opción «Una parte: las primeras 1000 filas» y la nota de que la tabla tiene más filas](docs/capturas/escritorio-bases-datos.png) |
| SQLite con elección de tabla | PostgreSQL: las primeras 1000 filas de una tabla |
| ![Viaje de los datos en escritorio: diagrama con el origen y tres pasos (filtrar, columna calculada y agrupar), lista de pasos y detalle del paso elegido con filas antes y después](docs/capturas/escritorio-viaje.png) | |
| Viaje de los datos: cada transformación es un paso | |

## Funciones

Un archivo (o una tabla de una base) abierto a la vez.

### Formatos de archivo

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

**Bases de datos en servidores:** PostgreSQL, MySQL o MariaDB y SQL Server, en la sección «Bases de datos» de la interfaz. Ver [Bases de datos](#bases-de-datos).

### Tabla, perfil y gráficos

- **Tabla:** páginas de 100 filas (25 si el archivo tiene más de 100 columnas) y orden por columna, calculados en el servidor (los nulos van al final). Los textos de más de 10.000 caracteres se muestran recortados; las descargas los llevan completos.
- **Perfil de columnas:** tipo, nulos, valores únicos, mínimo, máximo, media, histograma de 30 tramos (columnas numéricas) y los 10 valores más frecuentes (texto y booleanos). Se calcula aparte: la tabla y los gráficos se pueden usar mientras el perfil carga. **Con más de 1.000.000 de filas** los valores únicos son una estimación (`approx_count_distinct`) y los 10 más frecuentes de las columnas de texto se eligen con un método aproximado (los conteos de esos 10 son exactos); la interfaz lo indica en cada tarjeta. Los demás valores del perfil siguen siendo exactos.
- **Gráficos:** barras, líneas, dispersión e histograma, con ECharts. Los datos llegan ya agregados; si hay recorte o muestra (por ejemplo, 10 mil puntos en dispersión), la interfaz lo indica.
- **Viaje de los datos (pestaña «Viaje»):** cada transformación es un paso. Ver [El viaje de los datos](#el-viaje-de-los-datos).
- **Exportar:** datos, gráficos y script de Python. Ver [Exportar](#exportar).
- **Interfaz:** en español, tema claro u oscuro según el sistema, usable desde 360 px de ancho.

## Probarlo en 5 minutos (Windows)

Requisitos: Python 3.11, [uv](https://docs.astral.sh/uv/) y Node 24. Los comandos están en [`backend/README.md`](backend/README.md) y [`frontend/README.md`](frontend/README.md).

```bash
# Backend (carpeta backend/)
uv sync
uv run python -m app.preparar     # instala las extensiones de Excel y SQLite de DuckDB; necesita internet una vez

# Frontend (carpeta frontend/)
npm ci
npm run build
```

Copie sus archivos a la carpeta `datos/` en la raíz del repositorio (se crea al iniciar; está ignorada por git). Para probar sin datos propios, use los ficticios de `datos_ejemplo/` (si faltan, se generan con `uv run python ../scripts/generar_ejemplos.py` desde `backend/`): `ventas.csv`, `ventas.parquet` y `ventas.feather` (mismas 5.000 filas), `inventario.xlsx`, `tienda.sqlite` (tablas `clientes` y `pedidos`) y `eventos.jsonl` (2.000 filas con un campo anidado). Para que la herramienta los liste, inicie el servidor con esa carpeta (desde `backend/`):

```bash
uv run python -m app --datos ../datos_ejemplo --abrir    # abre http://127.0.0.1:8765
```

Con `datos/` en lugar de `datos_ejemplo/`, basta `uv run python -m app`. Una prueba corta: abra `ventas.csv`, agregue en «Viaje» un filtro y una agrupación, y descargue el resultado y el script de Python.

Opciones de `python -m app`: `--puerto` (por defecto 8765), `--datos RUTA` (carpeta de datos en lugar de `datos/`) y `--abrir` (abre el navegador al iniciar).

El servidor lee `frontend/dist/index.html` al iniciar: después de cada `npm run build`, reinícielo.

### Bases de datos

Motores: PostgreSQL (driver psycopg 3), MySQL y MariaDB (PyMySQL) y SQL Server (pymssql, sin controlador ODBC). La conexión se arma con SQLAlchemy 2.1; no se escribe SQL: se elige un esquema y una tabla de la lista que entrega la base.

1. En la sección «Bases de datos» se agrega una conexión: nombre, motor, servidor, puerto, base, usuario y contraseña. «Probar» comprueba la conexión sin guardarla.
2. Se elige una tabla o vista de la conexión y se abre de una de dos formas:
   - **Toda la tabla:** copia todas las filas al motor interno (DuckDB). En una tabla muy grande puede tardar y usar disco temporal (tope `TDS_MAX_TEMP_DUCKDB`).
   - **Una parte de N filas:** copia **las primeras N filas que entrega la base** (no una muestra al azar, que obligaría a la base a leer la tabla entera). N vale 1.000.000 por defecto y se cambia en la pantalla. Si la tabla tiene más filas, la interfaz lo indica en una nota.
3. Después de la copia, la tabla, el perfil y los gráficos funcionan igual que con un archivo y ya no consultan a la base.

**Dónde se guarda la conexión:** nombre, motor, servidor, puerto, base y usuario van en `datos/.tds/conexiones.json` (local, ignorado por git). La **contraseña no va en ese archivo**: se guarda en el almacén de credenciales de Windows (keyring, servicio `tool-data-science`) y la API nunca la devuelve ni la escribe en logs ni en errores.

**Solo lectura por motor:**

| Motor | Cómo |
|---|---|
| PostgreSQL | `default_transaction_read_only=on` al conectar |
| MySQL y MariaDB | `SET SESSION TRANSACTION READ ONLY` al conectar |
| SQL Server | No tiene modo de solo lectura por sesión. La herramienta solo ejecuta los `SELECT` que arma y termina con `ROLLBACK`. **Recomendado:** conectarse con un usuario que solo tenga el rol `db_datareader` |

En todos los motores la conexión espera 10 s como máximo y la consulta tiene un tiempo máximo (`TDS_SEGUNDOS_CONSULTA_BD`).

**Pruebas de integración** (necesitan Docker; levantan PostgreSQL, MariaDB y SQL Server con datos ficticios y una contraseña generada al momento, que no se escribe en ningún archivo). Desde `backend/`:

```bash
uv run python ../scripts/bd_pruebas.py pruebas   # sube los contenedores, corre `pytest -m bd` y los baja
```

Sin Docker, esas pruebas se saltan. En el CI corren en el job `bases-datos`.

### El viaje de los datos

Cada transformación se agrega como un paso, en orden, a partir del archivo abierto (el **origen**). Los datos originales no cambian: cada paso es una vista de DuckDB sobre el paso anterior, así que no se copian los datos. Máximo 50 pasos por archivo. Abrir otro archivo quita los pasos.

| Paso | Qué hace |
|---|---|
| Filtrar filas | Deja las filas que cumplen una condición sobre una columna: igual, distinto, mayor, menor, contiene, está vacío o no está vacío |
| Cambiar el tipo de una columna | Convierte una columna a entero, decimal, texto, fecha o verdadero/falso. Lo que no se puede convertir queda vacío y el paso dice cuántos valores fueron |
| Limpiar valores vacíos | Quita las filas con vacíos en las columnas elegidas (o en todas) o los rellena con un valor |
| Renombrar una columna | Cambia el nombre de una columna; el nuevo nombre no puede repetir otro |
| Calcular una columna nueva | Suma, resta, multiplica o divide una columna numérica por otra columna o por un número. Dividir por cero deja el valor vacío |
| Agrupar y resumir | Agrupa por una o más columnas y calcula conteo, suma, promedio, mínimo o máximo |
| Unir con otro archivo | Agrega las columnas de otro archivo de la lista, uniendo por una columna de cada lado: solo las filas que coinciden, o todas las de este archivo |

En la pestaña «Viaje» hay:
- **Diagrama del recorrido** (React Flow): un cuadro por paso con sus filas y columnas y las filas que descartó. Se puede tocar un cuadro para elegir ese paso.
- **Lista de pasos**: lo mismo en una lista de botones, para teclado y lectores de pantalla (el diagrama no se anuncia).
- **Detalle del paso elegido**: filas antes y después, columnas agregadas y quitadas, y la lista de columnas con su tipo.
- **Gráfico de flujo (Sankey)** «Filas que pasan por cada paso», con la opción «Ver como tabla». Agrupar no cuenta como descarte: combina filas en grupos.
- **Agregar paso**, **Deshacer el último paso** y **Quitar todos los pasos** (con confirmación).

**Elegir qué paso se ve:** el paso elegido en la pestaña «Viaje» es el que muestran **Tabla**, **Perfil** y **Gráficos**, y encima de las pestañas dice «Mostrando: Paso N de M: …». Al agregar, deshacer o quitar pasos se vuelve a mostrar el último. Elegir «Origen» muestra el archivo tal como se abrió.

**Seguridad de los pasos:** salvo la [consulta SQL](#consultas-sql), que tiene su propia validación, cada paso es un formulario con campos cerrados. Las columnas se validan contra las del paso anterior y se citan como identificadores. Como una vista de DuckDB no acepta parámetros, los valores se escriben como literales con una sola función (`literal()`, en `backend/app/dominio/sql.py`) que tiene pruebas de inyección. Además, la conexión sigue bloqueada: aunque una inyección pasara, no puede leer ni escribir archivos. Ver [ADR 0005](docs/decisiones/0005-pasos-como-vistas.md).

### Consultas SQL

![Viaje en escritorio con un filtro y una consulta SQL que agrupa por región y calcula el puesto con una ventana: diagrama, lista de pasos y detalle con la consulta completa, filas antes y después y columnas](docs/capturas/escritorio-consulta-sql.png)

El tipo de paso **Consulta SQL** acepta un `SELECT` escrito a mano (hasta 10.000 caracteres), con el SQL de DuckDB: ventanas, `WITH`, uniones entre etapas del viaje, condiciones combinadas.

- **Qué puede leer:** `anterior` (el paso anterior), `origen` (los datos abiertos) y `paso_1`, `paso_2`… (los pasos previos). El formulario muestra las columnas disponibles y un ejemplo.
- **El resultado se guarda como una tabla:** el `ORDER BY` se conserva al pasar de página y la consulta corre una sola vez. Si tarda, se puede cancelar.
- **Se valida antes de ejecutar.** La consulta puede venir de una sesión importada, así que no se confía en ella: se revisa su árbol y solo se aceptan una sentencia de lectura, las tablas del viaje y las funciones de una lista revisada. No puede leer archivos, la red ni la configuración.
- **Se analiza y se ejecuta en un proceso aparte**, que recibe solo las columnas que la consulta usa, con tope de memoria puesto por el sistema operativo y tiempo máximo (`TDS_SEGUNDOS_PASO`). Si se pasa, se termina ese proceso y la herramienta sigue funcionando.
- **Los errores** dicen en una frase qué falló («No existe la columna «x»…»), junto al campo.

Ver [ADR 0007](docs/decisiones/0007-consultas-sql.md).

### Sesiones guardadas

![Sesión «Ventas por región» reabierta en escritorio: panel «Sesiones» con dos sesiones (de un CSV y de una hoja de Excel), botón «Guardar sesión» junto a «Descargar datos» y el viaje con sus dos pasos](docs/capturas/escritorio-sesiones.png)

- **Guardar sesión** (junto a «Descargar datos») guarda con un nombre **qué se abrió y qué pasos se aplicaron**. No guarda los datos ni contraseñas: es una receta. En un Excel o una base, guarda la hoja o tabla que realmente se abrió.
- El panel **Sesiones** las lista con su origen, cantidad de pasos y fecha, y permite **Abrir**, **Renombrar**, **Exportar** (archivo `.json`) y **Borrar** (con confirmación). **Importar sesión** agrega un archivo exportado, por ejemplo desde otra computadora.
- **Abrir** vuelve a abrir el archivo o la tabla y aplica los pasos en orden. Si el archivo cambió y un paso ya no se puede aplicar, se detiene ahí, conserva los anteriores y lo dice en una frase («Se aplicaron 2 de 3 pasos; el paso 3 (…) no se pudo aplicar: …»).
- Se guardan en `datos/.tds/sesiones/`, en la computadora, nunca en el repositorio. Hasta 500 sesiones.
- **Al importar** se valida todo: el archivo no puede tener más de 1 MB ni campos desconocidos, y al abrirlo la ruta tiene que estar dentro de las carpetas permitidas y la conexión tiene que existir. Ver [ADR 0006](docs/decisiones/0006-sesiones-guardadas.md).

### Exportar

| Qué | Cómo | Dónde se genera |
|---|---|---|
| **Datos de un paso** | Botón «Descargar datos» sobre las pestañas, con formato CSV, Parquet o Excel. Exporta el paso que se está mostrando (el origen si no hay pasos) | En el servidor local: una conexión de DuckDB aparte escribe un archivo temporal, el servidor lo envía como descarga y lo borra. Una exportación a la vez, hasta que el archivo se borra |
| **Gráficos** | «Descargar PNG» y «Descargar SVG» en cada gráfico y en el Sankey del viaje | En el navegador, con ECharts |
| **Script de Python** | «Descargar script de Python» en la pestaña «Viaje». Repite el viaje hasta el paso elegido | En el servidor, como texto |

- **CSV y hojas de cálculo:** un texto (o un nombre de columna) que empieza con `=`, `+`, `-`, `@`, tabulación o retorno de carro se exporta con un apóstrofo delante (`'=...`), para que Excel u otra hoja de cálculo no lo ejecute como fórmula si los datos vienen de otra persona. Los números no cambian; Parquet y Excel guardan el texto tal cual (Excel lo marca como texto).
- **Excel** admite hasta 1.048.575 filas por hoja; con más filas la herramienta lo dice y propone CSV, Parquet o un filtro. Necesita la extensión `excel` de DuckDB (`uv run python -m app.preparar`).
- **Tiempos y memoria medidos** (una máquina de desarrollo, datos ficticios de 8 columnas): con 1 millón de filas, CSV tarda unos 0,4 s, Parquet 0,2 s y Excel entre 6 y 20 s, porque el escritor de Excel de DuckDB es lento. Con más de 200.000 filas la interfaz avisa que Excel puede tardar. Mientras se prepara, la descarga se puede cancelar: el servidor detecta que el navegador cortó, interrumpe la escritura y libera el lugar de la exportación. Con 10 millones de filas, CSV tarda unos 4 s y Parquet 2 s, y el proceso usa entre 1,1 y 1,4 GB más de memoria mientras escribe (la conexión que escribe usa hasta la mitad de `TDS_MEMORIA_DUCKDB`). Conviene tener ese espacio libre o bajar `TDS_MEMORIA_DUCKDB`.
- **Límite de la conexión que escribe:** no puede leer ni escribir fuera de la carpeta temporal de esa exportación y no puede cambiar su configuración. El texto del `COPY` lo arma el servidor. La conexión principal sigue bloqueada. Tiempo máximo: `TDS_SEGUNDOS_EXPORTAR`.
- **El script de Python** usa `duckdb` y crea las mismas vistas, con el mismo SQL que genera la herramienta (no hay una segunda copia de esa lógica). Una prueba ejecuta el script generado y compara su resultado con el de la herramienta. Rutas y nombres van como literales de Python o parámetros, no dentro del SQL.
  - Un archivo se abre por una ruta relativa a la carpeta de datos (por ejemplo `datos/ventas.csv`), sin la ruta completa del equipo ni el nombre de usuario: el script se ejecuta desde la carpeta que contiene la carpeta de datos, o se cambia la constante del comienzo. Para Excel y SQLite, el script instala la extensión `excel` o `sqlite` de DuckDB con `INSTALL` (usa internet una vez).
  - Una tabla de una base en un servidor se lee con SQLAlchemy desde la URL de la variable de entorno `TDS_URL_BD`. **El script no contiene la contraseña ni la URL**; quien lo ejecute debe definir esa variable.
  - Feather y las bases en servidores piden `pyarrow`, y las bases en servidores también `sqlalchemy` (el encabezado del script lo avisa).

### Variables de entorno

| Variable | Qué hace | Por defecto |
|---|---|---|
| `TDS_CARPETAS_EXTRA` | Carpetas adicionales desde las que se pueden abrir archivos, separadas por `;` en Windows. Solo se define aquí, nunca desde la interfaz | ninguna |
| `TDS_MEMORIA_DUCKDB` | Tope de memoria de DuckDB; al pasarlo, DuckDB usa disco | `2GB` |
| `TDS_MAX_TEMP_DUCKDB` | Tope del disco temporal de DuckDB (`datos/.tmp_duckdb`, se vacía al iniciar y al cerrar) | `20GB` |
| `TDS_MAX_EXCEL_DESCOMPRIMIDO` | Tamaño descomprimido máximo de un `.xlsx`, en bytes; uno más grande se rechaza antes de abrirlo | `2147483648` (2 GB) |
| `TDS_FILAS_BD` | Filas que se copian al elegir «Una parte» de una tabla de una base de datos | `1000000` |
| `TDS_SEGUNDOS_CONSULTA_BD` | Tiempo máximo, en segundos, de la consulta que copia una tabla de una base de datos | `3600` |
| `TDS_SEGUNDOS_PASO` | Tiempo máximo, en segundos, para crear un paso del viaje (por ejemplo, una unión) | `60` |
| `TDS_SEGUNDOS_CONSULTA` | Tiempo máximo, en segundos, de una página, un perfil o un gráfico de un paso | `60` |
| `TDS_SEGUNDOS_COLUMNAS` | Tiempo máximo, en segundos, para leer las columnas de otro archivo al unir | `15` |
| `TDS_SEGUNDOS_EXPORTAR` | Tiempo máximo, en segundos, de exportar los datos de un paso a un archivo | `600` |
| `TDS_MAX_FILAS_UNION` | Filas máximas que puede dar una unión | `50000000` |
| `TDS_MAX_FILAS_ARCHIVO_UNION` | Filas máximas del archivo que se une | `10000000` |

## Arquitectura

```mermaid
flowchart LR
    N["Navegador<br/>React, TypeScript, ECharts, React Flow"]
    subgraph L["Su equipo: solo 127.0.0.1"]
        M["Seguridad<br/>Host, Origin, token y CSP"]
        A["api<br/>rutas FastAPI"]
        S["servicios<br/>abrir, filas, perfil, gráfico, pasos, exportar"]
        D["motor DuckDB<br/>tabla datos bloqueada, pasos como vistas"]
        C["conectores"]
    end
    F[("Archivos de datos/<br/>CSV, Excel, Parquet, SQLite")]
    B[("Bases en servidores<br/>PostgreSQL, MySQL, SQL Server")]
    N -->|"HTTP con cabecera de token"| M
    M --> A
    A --> S
    S --> D
    S --> C
    C -->|"carga por ruta"| D
    C -.->|"lee archivos"| F
    C -.->|"SQLAlchemy, solo lectura"| B
```

El navegador solo habla con el servidor local. Los conectores copian los datos a la tabla `datos` de DuckDB; después de cargarla, la conexión se bloquea (sin acceso a archivos ni cambios de configuración). Cada paso del viaje es una vista sobre la anterior. Las bases en servidores son la única conexión de red que hace la herramienta, y solo si usted la configura.

- **Backend por capas** (`backend/app/`): `api` solo recibe, valida y responde; `servicios` no conoce HTTP; `conectores` lista y resuelve rutas y lee cada formato (`cargar.py`, `excel.py`, `base_archivo.py`) y se conecta a bases en servidores (`bd.py`); `dominio` tiene funciones puras (SQL de los pasos, texto del script de Python, nombres de archivo seguros); `motor` arma la conexión de DuckDB (límites, bloqueo, tipos). `seguridad` es un middleware ASGI propio.
- **Contrato único:** los modelos de `app/esquemas.py` generan el OpenAPI y de él salen los tipos del frontend (`npm run tipos`), así que ambos lados no pueden desalinearse sin que falle la verificación de tipos.
- **Frontend por responsabilidades** (`frontend/src/`): `api` (cliente tipado), `lib` (lógica pura con pruebas), `hooks` y `componentes`. No calcula estadísticas: las pide al servidor.
- **Un solo proceso:** FastAPI sirve el build del frontend. Node solo hace falta para compilar.

### Stack

| Capa | Tecnología |
|---|---|
| Backend | Python 3.11, FastAPI 0.168.4, uvicorn 0.58.0 |
| Motor de datos | DuckDB 2.0.0, python-calamine 0.11.0 (Excel), pyarrow 26.0.1 (Feather) |
| Bases en servidores | SQLAlchemy 2.1.10, psycopg 3.3.10, PyMySQL 1.2.4, pymssql 2.4.8; credenciales con keyring 25.7.0 |
| Frontend | React 19.3.1, TypeScript 5.9.3, Vite 8.4.5, TanStack Table 9.3.6, ECharts 6.1.0, React Flow (`@xyflow/react`) 13.1.0 |
| Pruebas | pytest 9.2.0, Vitest 5.1.2, Playwright 1.66.1 |
| Calidad | ruff 0.17.8, mypy 2.5.0, ESLint 10.17.0 |
| Entorno de Python | uv, con versiones fijadas en `uv.lock` |

### Decisiones técnicas

- [ADR 0001: arquitectura y stack](docs/decisiones/0001-arquitectura-y-stack.md): navegador con servidor local, backend y frontend separados; se prefirió el navegador a Electron (más pesado). Si después se quiere una ventana propia, sirve el mismo frontend.
- [ADR 0002: DuckDB con tabla de trabajo](docs/decisiones/0002-motor-de-datos.md): pandas queda fuera porque supera el tope de memoria con archivos grandes (ver el spike).
- [ADR 0003: abrir archivos por ruta](docs/decisiones/0003-abrir-archivos.md): sin subida: abrir 1 GB por ruta tardó 0,4 s frente a 2,5 a 19 s subiéndolo, y la subida multipart deja una copia de los datos en `%TEMP%`; protección contra páginas web abiertas en el mismo navegador.
- [ADR 0004: bases de datos en servidores](docs/decisiones/0004-bases-de-datos.md): SQLAlchemy con un driver por motor, copia por lotes a DuckDB (no se carga la tabla entera en memoria), solo lectura por motor y contraseña en el almacén de Windows (nunca en archivos).
- [ADR 0005: pasos como vistas encadenadas](docs/decisiones/0005-pasos-como-vistas.md) (aceptada): cada transformación es una vista de DuckDB sobre la anterior: no copia datos, deshacer es borrar una vista.
- [ADR 0006: sesiones guardadas como recetas](docs/decisiones/0006-sesiones-guardadas.md): se guarda qué se abrió y qué pasos se aplicaron, no los datos; reabrir usa los mismos caminos y validaciones que la interfaz.
- [ADR 0007: consultas SQL escritas a mano](docs/decisiones/0007-consultas-sql.md): el árbol de la consulta se valida con listas de lo permitido y se ejecuta en un proceso aparte que se puede terminar, porque `memory_limit` y la interrupción de DuckDB no contienen todas las consultas.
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
| Inyección SQL en los pasos del viaje (valores y nombres) | Pasos como modelos cerrados; columnas validadas contra el paso anterior; valores solo con `literal()` (texto con comillas duplicadas, números finitos, fechas ISO, sin NaN ni infinito); conexión bloqueada | `test_pasos_dominio.py`, `test_pasos.py`, `test_api_pasos.py` |
| Consulta SQL escrita a mano (o traída por una sesión importada) que lee archivos o la configuración, agota la memoria o no termina | Validación del árbol con listas de lo permitido (tablas, funciones y tipos de nodo); se ejecuta el mismo texto que se validó; proceso aparte con tope de memoria del sistema y tiempo máximo, sin acceso a archivos externos y con la configuración bloqueada; errores sin el texto de DuckDB | `test_sql_libre.py`, `test_paso_sql.py`, `test_aislado.py` |
| Escribir en una base de datos o ejecutar SQL ajeno en ella | A la base solo llega el `SELECT` que arma la herramienta, con esquema y tabla tomados de la lista de la base. Conexión de solo lectura por motor (PostgreSQL y MySQL/MariaDB por sesión; SQL Server con `ROLLBACK` y usuario `db_datareader` recomendado) | `test_bd.py`, `test_api_conexiones.py`, `tests/integracion_bd/` |
| Contraseña de una base filtrada | Solo en el almacén de credenciales de Windows; la API devuelve `tiene_contrasena`, nunca la contraseña; los errores del driver se reemplazan por una frase fija | `test_conexiones.py`, `test_bd.py`, `test_api_conexiones.py` |
| Exportar escribiendo en otras rutas o ejecutando SQL ajeno | La conexión principal sigue bloqueada: los datos del paso pasan a una conexión aparte que solo accede a la carpeta temporal de esa exportación (`allowed_directories`), con la configuración bloqueada. El `COPY` lo arma el servidor con constantes; el nombre del archivo de descarga se sanea. El archivo temporal se borra al enviarlo y la carpeta se vacía al iniciar | `test_exportar.py` |
| Contraseñas o rutas en el script de Python exportado | El script no contiene contraseñas ni la URL de la base (la lee de la variable `TDS_URL_BD`); todo texto que viene de los datos o de la persona usuaria se escribe como literal de Python (`repr`), con la ruta como parámetro y no dentro del SQL | `test_script.py` |
| Datos del usuario en la caché del navegador | `Cache-Control: no-store` en la página y en toda la API | `test_seguridad.py` |
| Rutas del equipo en mensajes de error | Los errores dicen qué pasó y qué hacer, sin la ruta | `test_dataset.py` |
| Datos reales o claves en el repositorio | `datos/` ignorada; hook local `.githooks/pre-commit`; gitleaks sobre todo el historial en el CI | job `secretos` del CI |

**Límites conocidos:**
- Si el equipo tiene varias cuentas de Windows, otra cuenta puede conectarse al puerto local y obtener el token de la página. La herramienta está pensada para una sola persona por equipo.
- El tope de tamaño de los Excel se comprueba primero con el tamaño declarado en el zip y después contando los bytes que realmente se descomprimen, y corta al pasar el tope.
- `.github/auditoria/pip-audit.txt` (dependencias de `pip-audit` con hashes) no lo actualiza Dependabot: se regenera a mano.
- La carpeta de datos no puede tener `*`, `?`, `[` ni `]` en su ruta (DuckDB los toma como patrón); el programa lo avisa al iniciar.

## Calidad

- **Pruebas:**
  - Backend (pytest, `backend/tests/`): 1672 recolectadas. 1561 corren sin Docker en Windows y 111 se saltan: las del marcador `bd` (99 recolectadas) necesitan Docker y otras se saltan por diseño, por ejemplo IPv6 en SQL Server.
  - Integración con bases de datos: PostgreSQL, MariaDB y SQL Server en contenedores con datos ficticios (`uv run python ../scripts/bd_pruebas.py pruebas` desde `backend/`).
  - Frontend (Vitest, `frontend/tests/unit/`): 307.
  - E2E (Playwright, `frontend/tests/e2e/`): 194, que son 97 en celular de 360 px y 97 en escritorio de 1280 px. Las 12 de bases de datos (6 por tamaño) necesitan PostgreSQL en Docker: `uv run python ../scripts/bd_pruebas.py e2e` desde `backend/`. Cada prueba exige 0 errores de consola, 0 violaciones de CSP y 0 peticiones a otros sitios; también se miden el salto de diseño (CLS menor de 0,02 en la carga) y la estabilidad del gráfico al actualizarse y al cambiar de tipo. El CI también controla el peso de la página (`npm run presupuesto`: la entrada no puede pasar 150 KB en gzip).
  - Los datos de todas las pruebas son ficticios.
- **Verificaciones estáticas:** ruff (lint y formato) y mypy en el backend; ESLint y `tsc` en el frontend.
- **CI** (GitHub Actions, `.github/workflows/ci.yml`), 5 jobs: `backend` (instalación con `uv sync --locked`, lint, formato, tipos, pytest y `pip-audit`, instalado con hashes desde `.github/auditoria/pip-audit.txt`), `frontend` (lint, tipos, pruebas, build y `npm audit --audit-level=high`), `bases-datos` (pruebas `bd` con PostgreSQL, MariaDB y SQL Server en contenedores de Docker), `e2e` (Playwright con Chromium) y `secretos` (gitleaks sobre todo el historial). Las acciones están fijadas por SHA de commit y el binario de gitleaks se descarga y verifica con su SHA256.
- **Revisión local antes de cada commit:** el hook `.githooks/pre-commit` bloquea claves, datos reales, documentos e imágenes de datos y nombres reales; tiene sus propias pruebas (`backend/tests/test_hook.py`).
- **Revisión de cada PR** por cuatro revisores especializados (código, seguridad, accesibilidad y rendimiento, según lo que cambia). Los hallazgos se corrigen en la misma rama antes de unir; cada vuelta queda registrada en el registro de trabajo local.
- **Dependabot** semanal para Python, npm y GitHub Actions, hacia `dev`. DuckDB 2.0.1 está excluida porque Smart App Control de Windows bloquea su binario nativo.

## Estructura

```
backend/            FastAPI + DuckDB (app/ y tests/)
frontend/           React + TypeScript + Vite (src/ y tests/)
datos_ejemplo/      Datos ficticios para probar y para las capturas
datos/              Sus datos reales (ignorada por git; se crea al iniciar)
docs/decisiones/    ADR: decisiones de arquitectura
docs/capturas/      Capturas de este README
docker/             Contenedores de bases de datos para las pruebas de integración
scripts/            Generador de los datos de ejemplo y manejo de las bases de prueba (`bd_pruebas.py`)
spikes/             Pruebas de tecnología antes de decidir (01: motor de datos)
.github/            CI y Dependabot
```

## Estado del proyecto

Versión 1.0.0 publicada en `main` el 2026-12-23.

| Fase | Contenido | Estado |
|---|---|---|
| 1 | Spike del motor de datos (ADR 0002 y 0003) | Unida en `dev` |
| 2 | CSV, Excel y Parquet; tabla, perfil, gráficos; protección del servidor local | Unida en `dev` |
| 3a | TSV, JSON, Feather, SQLite y DuckDB; perfil aproximado con más de 1 millón de filas | Unida en `dev` |
| 3b | Bases en servidores (PostgreSQL, MySQL/MariaDB, SQL Server) en solo lectura | Unida en `dev` |
| 4 | Viaje de los datos: siete tipos de paso, diagrama y Sankey | Unida en `dev` |
| 5 | Exportar datos, gráficos y script de Python; este README; guía de cada archivo (`docs/guia/`) | Unida en `dev` |
| Final | Auditoría completa (seguridad, accesibilidad y rendimiento), con todo lo encontrado corregido | Hecha |
| v1.0.0 | PR #8 de `dev` a `main` y etiqueta `v1.0.0` | Publicada |
| Mejoras | Cortar en el servidor las consultas canceladas; aviso cuando un cálculo tarda; `httpx2` en las pruebas | Unidas en `dev` |
| 6 | Sesiones guardadas: guardar, reabrir, renombrar, exportar e importar | Unida en `dev` |
| 7 | Consultas SQL escritas a mano como un paso del viaje (ADR 0007) | Unida en `dev` |
| 8 | Uso desde el celular con Tailscale y dispositivos emparejados; subir archivos | Planificada |

Límites conocidos: un solo archivo abierto a la vez; Windows como sistema de uso (el almacén de credenciales es el de Windows); una persona por equipo (ver [Seguridad](#seguridad)). Idea que no está hecha: ventana propia. El plan y el registro de trabajo son archivos locales; el repositorio versiona los README, los ADR y la [guía del proyecto](docs/guia/README.md) (técnica y en lenguaje simple).

## Créditos y licencias

Dependencias principales (licencias leídas de los metadatos de las versiones instaladas):

| Paquete | Uso | Licencia |
|---|---|---|
| [DuckDB](https://duckdb.org) 2.0.0 | Motor de datos | MIT |
| [FastAPI](https://fastapi.tiangolo.com) 0.168.4, uvicorn 0.58.0, pydantic 2.14.4 | Servidor y contrato de la API | MIT, BSD-3-Clause y MIT |
| python-calamine 0.11.0 | Hojas de Excel | MIT |
| pyarrow 26.0.1 | Feather y paso de datos entre motores | Apache-2.0 |
| SQLAlchemy 2.1.10, PyMySQL 1.2.4, keyring 25.7.0 | Bases en servidores y credenciales | MIT |
| psycopg 3.3.10 y pymssql 2.4.8 | Drivers de PostgreSQL y SQL Server | LGPL |
| [React](https://react.dev) 19.3.1, [Vite](https://vite.dev) 8.4.5, TanStack Table 9.3.6 | Interfaz | MIT |
| TypeScript 5.9.3 | Lenguaje del frontend | Apache-2.0 |
| [Apache ECharts](https://echarts.apache.org) 6.1.0 | Gráficos | Apache-2.0 |
| [React Flow](https://reactflow.dev) (`@xyflow/react`) 13.1.0 | Diagrama del viaje | MIT |

El diagrama del viaje usa React Flow. La interfaz oculta su marca de atribución (`hideAttribution`), lo que la licencia MIT permite; esta tabla le da el crédito.

Más detalle: [`backend/README.md`](backend/README.md) y [`frontend/README.md`](frontend/README.md).

## Derechos de autor

© 2026 DiegoVasJobs. Todos los derechos reservados.

Este repositorio es público para que se pueda revisar como portafolio: cómo está construida la herramienta, sus pruebas y sus decisiones técnicas. **No tiene una licencia de código abierto.** Sin permiso escrito del autor no se puede copiar, modificar, distribuir, publicar como propio ni usar con fines comerciales todo o parte del código, la documentación o las capturas. Ver el código en GitHub, y hacer las copias que GitHub necesita para mostrarlo, está permitido por sus términos de uso.

Las dependencias mantienen sus propias licencias (ver [Créditos y licencias](#créditos-y-licencias)). Los datos de `datos_ejemplo/` y de las pruebas son ficticios.

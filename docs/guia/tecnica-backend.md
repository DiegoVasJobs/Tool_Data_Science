# Guía técnica del backend

Describe el backend (`backend/app/`) tal como está en la rama `feat/fase-5-exportar`: qué hace cada archivo, cada función y cada constante, cómo fluye una petición y por qué se eligió cada pieza. Todo lo escrito aquí se comprobó contra el código; los números de línea no se citan porque cambian: se cita el archivo y el nombre de la función.

Documentos relacionados: las reglas del proyecto y el registro de trabajo (archivos locales, no versionados), `backend/README.md` (cómo correr y probar) y los ADR de `docs/decisiones/`.

## Índice

1. [Visión general](#1-visión-general)
2. [Flujos de punta a punta](#2-flujos-de-punta-a-punta)
3. [Archivo por archivo](#3-archivo-por-archivo)
4. [Pruebas](#4-pruebas)
5. [Seguridad del backend](#5-seguridad-del-backend)

---

## 1. Visión general

### Qué hace

Servidor HTTP local (`127.0.0.1`, puerto 8765 por defecto) que:

- lista y abre archivos de datos (CSV, TSV, JSON, JSON por líneas, Parquet, Feather/Arrow, Excel, SQLite, DuckDB) desde carpetas permitidas, y tablas de bases de datos en servidores (PostgreSQL, MySQL/MariaDB, SQL Server);
- copia lo abierto a una tabla `datos` de DuckDB y responde páginas de filas, el perfil de columnas y datos para gráficos;
- aplica transformaciones como una cadena de vistas (`paso_1`, `paso_2`, ...), con deshacer;
- une el archivo abierto con otro archivo;
- exporta las filas de un paso a CSV, Parquet o Excel y genera un script de Python que repite el viaje;
- sirve el frontend compilado (`frontend/dist`) y exige token, `Host` y `Origin` propios en cada petición.

Un solo archivo (o tabla) está abierto a la vez. Abrir otro cierra el anterior y borra sus pasos.

### Stack

Versiones de `backend/pyproject.toml` (fijadas con `==`) y `backend/uv.lock`.

| Pieza | Versión | Para qué | Por qué |
|---|---|---|---|
| Python | 3.11 (`==3.11.*`) | Lenguaje | Versión de trabajo fijada; `uv` gestiona el entorno |
| FastAPI | 0.168.4 | API HTTP y validación del contrato | Separa backend y frontend y genera el OpenAPI de donde salen los tipos del frontend ([ADR 0001](../decisiones/0001-arquitectura-y-stack.md)) |
| Starlette | 1.11.2 (dependencia de FastAPI) | Middleware ASGI, `FileResponse`, `StaticFiles` | Lo usa `seguridad/middleware.py` directamente |
| Pydantic | 2.14.4 (dependencia de FastAPI) | Modelos del contrato en `esquemas.py` | Validación y `SecretStr` para la contraseña |
| uvicorn | 0.58.0 | Servidor ASGI | Lo lanza `__main__.py` |
| DuckDB | 2.0.0 | Único motor de datos | Es el único motor que cumplió los criterios de memoria y tiempo con 10 millones de filas ([ADR 0002](../decisiones/0002-motor-de-datos.md)). Fijado en 2.0.0 porque Smart App Control bloquea la 2.0.1 (E-002) |
| python-calamine | 0.11.0 | Leer los nombres de hojas de un `.xlsx` | Lectura rápida de la estructura del libro (`excel.hojas`) |
| pyarrow | 26.0.1 | Feather y lotes de Arrow | Feather se lee con pyarrow; los lotes de Arrow mueven filas entre conexiones sin que una conexión bloqueada pueda leer archivos (E-012). Se usa la 26.0.1 y no la 27.0.0 por tener un día de publicada |
| SQLAlchemy | 2.1.10 | Inspección y lectura de bases en servidores | Una sola forma de listar tablas, citar nombres y leer por partes en todos los motores ([ADR 0004](../decisiones/0004-bases-de-datos.md)) |
| psycopg (binary) | 3.3.10 | Driver de PostgreSQL | Trae libpq, sin instalar nada aparte |
| PyMySQL | 1.2.4 | Driver de MySQL y MariaDB | Python puro, sirve para los dos motores |
| pymssql | 2.4.8 | Driver de SQL Server | No necesita el controlador ODBC de Microsoft |
| keyring | 25.7.0 | Contraseñas de las conexiones | Usa el almacén de credenciales de Windows; la contraseña nunca va a un archivo |

Herramientas de desarrollo (grupo `dev`): pytest 9.2.0, httpx 0.29.0 (cliente de `TestClient`), ruff 0.17.8, mypy 2.5.0, numpy 2.4.6 (cálculos de referencia en pruebas) y openpyxl 3.1.5 (crear Excel de prueba). pandas no es dependencia ([ADR 0002](../decisiones/0002-motor-de-datos.md), punto 6).

Reglas de ruff (`pyproject.toml`): `E, F, W, I, B, UP, S, PTH`, línea de 100 caracteres, `S101` ignorada y las reglas `S` (seguridad) apagadas en `tests/`. Por eso los módulos que arman SQL llevan `# ruff: noqa: S608` con la justificación escrita arriba. mypy con `check_untyped_defs`.

### Arquitectura por capas

```
api/            Rutas FastAPI: reciben, validan y responden. Sin lógica.
  |
servicios/      Casos de uso: GestorDataset, GestorConexiones, perfil, gráfico, pasos, exportar.
  |             No conocen HTTP.
  +-- dominio/    Funciones puras: SQL de los pasos, literales, script, nombres. Sin DuckDB ni archivos.
  +-- motor/      Conexión de DuckDB con límites y bloqueo; Corte (interrupciones).
  +-- conectores/ Leer archivos y bases de datos. No conocen la interfaz.
seguridad/      Middleware ASGI, el más externo.
esquemas.py     Contrato (modelos Pydantic). Lo importan todas las capas; no importa ninguna.
errores.py      Errores con frase para la persona usuaria y su código HTTP.
config.py       Configuración local (carpetas, tiempos, topes).
```

Reglas que sostienen la estructura (de las reglas del proyecto y del código):

1. `api` no contiene lógica; `servicios` no conoce HTTP; `conectores` no conoce la interfaz. El frontend no calcula estadísticas.
2. **Nada sale de la computadora**: servidor solo en `127.0.0.1` (`config.HOST`); sin CORS; CSP con `connect-src 'self'`.
3. **SQL escrito a mano solo en el paso `sql`, y validado** (ADR 0007, ver 2.6b): los demás pasos son modelos cerrados (`esquemas.Paso`); los nombres de columna se validan contra la relación anterior y se citan con `ident()`; los valores pasan por `literal()`; las rutas y valores de lecturas van como parámetros preparados.
4. **Conexión bloqueada**: después de cargar, `bloquear()` apaga el acceso externo y congela la configuración. Ningún SQL posterior lee o escribe archivos.
5. **Errores sin datos internos**: las excepciones de DuckDB, de los drivers y de Pydantic no llegan a la respuesta; se traducen a frases fijas.
6. **Todo trabajo largo tiene tiempo máximo y se puede cortar** (`motor/corte.py`).

### Errores de la API

Todos los errores esperados heredan de `errores.ErrorUsuario` y llegan al cliente como JSON `{"detalle": "<frase>"}` (el manejador está en `main.py`).

| Clase | Código HTTP | Cuándo |
|---|---|---|
| `ErrorUsuario` (base) | 400 | Casos sueltos (almacén de credenciales no disponible, archivo de conexiones dañado) |
| `ParametroInvalido` | 400 | Parámetro, columna o valor que no sirve |
| `RutaNoPermitida` | 403 | Ruta fuera de las carpetas permitidas o con caracteres no permitidos |
| `ArchivoNoEncontrado` | 404 | El archivo o la conexión no existe |
| `SinDataset` | 409 | No hay archivo abierto, o el archivo cambió o se quitó un paso mientras se calculaba |
| `ArchivoInvalido` | 422 | El archivo no se pudo leer o el paso no se pudo calcular |
| `ConexionFallida` | 502 | La base en un servidor no respondió; el detalle nunca lleva datos de acceso |
| `Ocupado` | 429 | Demasiadas operaciones iguales a la vez |
| `Cancelada` | 409 | La persona cortó la operación (canceló o cerró la descarga) |

Además, `RequestValidationError` (422 de FastAPI) se responde con una frase fija (`main.mensaje_de_validacion`) y una excepción no controlada se responde 500 con frase genérica (`seguridad/middleware.py`).

---

## 2. Flujos de punta a punta

### 2.1 Arranque (`uv run python -m app`)

1. `app/__main__.py::main` lee `--puerto`, `--datos` y `--abrir` con `argparse`.
2. `aislar_keyring_de_pruebas()`: si `TDS_PERMITIR_KEYRING_PRUEBAS` no vale `1`, elimina `PYTHON_KEYRING_BACKEND` del entorno antes de que `keyring` elija almacén (hallazgo S-8). Así el servidor real no puede quedar con un almacén en memoria por una variable heredada.
3. `config.cargar_config(carpeta, puerto)`:
   - la carpeta de datos es `datos/` en la raíz del repositorio si no se indica otra; se rechaza (`ValueError`, que `main` convierte en `SystemExit` con la frase) si su ruta contiene `* ? [ ]`;
   - se crea la carpeta si no existe y se resuelve;
   - suma carpetas de `TDS_CARPETAS_EXTRA` (separadas por `os.pathsep`) que existan y no tengan comodines;
   - lee las variables `TDS_*` con `_entero_env` (o texto para memoria y disco);
   - el token es `secrets.token_urlsafe(32)`, distinto en cada arranque.
4. `main.crear_app(config)`:
   - crea `GestorDataset(config)`. Su constructor vacía las carpetas temporales que pudo dejar un proceso cortado: `vaciar_temporal`, `base_archivo.limpiar_desechable`, `servicios.pasos.limpiar_union` y `servicios.exportar.limpiar_exportar`;
   - crea `GestorConexiones(config)`;
   - registra los manejadores de `ErrorUsuario` y `RequestValidationError`;
   - incluye los routers `archivos`, `dataset`, `conexiones`, `pasos`, `exportar`;
   - lee `frontend/dist/index.html` una sola vez y reemplaza la marca `%TDS_TOKEN%` por el token (por eso hay que reiniciar después de cada `npm run build`, E-008). Si falta el build, `/` muestra la frase `SIN_INTERFAZ`;
   - monta `/assets` con `StaticFiles` si existe `dist/assets`;
   - agrega `ProteccionLocal` como último middleware (queda el más externo, E-010).
5. `uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port, log_level="warning"))` y `servidor.run()`. Con `--abrir`, un hilo espera a `servidor.started` (hasta 10 s) y abre el navegador.
6. Al apagar, el `lifespan` de la app llama a `gestor.cerrar()`: corta consultas, cierra DuckDB y vacía la carpeta temporal.

`/docs`, `/redoc` y `/openapi.json` están desactivados. El esquema OpenAPI se imprime con `uv run python -m app.openapi` (`npm run tipos` lo usa para generar los tipos del frontend).

### 2.2 Una petición

1. uvicorn entrega la petición ASGI a `ProteccionLocal.__call__`. Si no es `http`, la pasa tal cual.
2. `_rechazo(scope)` evalúa en este orden:
   - `Host` (en minúsculas, con puerto) debe estar en `config.hosts` (`127.0.0.1:<puerto>` o `localhost:<puerto>`); si no, 400;
   - si la ruta es `/api` o empieza con `/api/`, la cabecera `X-TDS-Token` debe igualar el token (`secrets.compare_digest`); si no, 401;
   - si el método no es GET, HEAD ni OPTIONS, `Origin` debe estar en `config.origenes`; si no, 403.
3. Cada respuesta que sale (incluidas 400, 401, 403 y 500) recibe las cabeceras de `CABECERAS_SEGURIDAD`; las de `/api/*` reciben `Cache-Control: no-store`; las de `/assets/*` con estado 200 reciben `public, max-age=31536000, immutable`.
4. Si pasa, FastAPI valida parámetros contra el contrato y llama a la función de la ruta (`api/*.py`).
5. La ruta toma el gestor de `request.app.state` (`gestor`, `conexiones`, `config`) y llama al servicio. No hay lógica en la ruta.
6. El servicio consulta DuckDB con un cursor propio (ver 2.5) y devuelve un modelo de `esquemas.py`.
7. FastAPI serializa con `response_model`. Si hubo `ErrorUsuario`, el manejador de `main.py` responde `{"detalle": ...}` con su código.
8. Si ocurre una excepción no controlada, `ProteccionLocal` registra solo el nombre del tipo de error en el logger `tds.seguridad`, y responde 500 con `ERROR_INESPERADO`. Si la respuesta ya había empezado, relanza.

### 2.3 Abrir un archivo (`POST /api/dataset`)

1. Cuerpo `AbrirDataset(archivo_id, tabla)`. `api/dataset.py::abrir` llama a `conectores.archivos.resolver(config, archivo_id)`: valida el id (`"<índice de carpeta>/<ruta relativa>"`), rechaza rutas absolutas, con byte nulo, con `* ? [ ]`, con `:`, que terminen en punto o espacio, ocultas o temporales (`.x`, `~$x`); resuelve con `Path.resolve()` y exige `is_relative_to(carpeta)`, que sea archivo y de extensión conocida.
2. `GestorDataset.abrir(ruta, tabla)` arma `FuenteArchivo(str(ruta), formato, tabla)` (para el script) y llama a `_abrir`.
3. `_abrir` entra en `_exclusivo_cortando_el_paso()` (toma `_lock_abrir`; mientras espera corta el paso que se esté creando). Luego:
   - `_cerrar()`: interrumpe y espera los cursores en curso (hasta 30 s), borra pasos y perfiles, cierra la conexión anterior y vacía la carpeta temporal;
   - `abrir_conexion(config)`: DuckDB en memoria, sin autodescarga de extensiones, con `memory_limit`, `temp_directory` y `max_temp_directory_size`;
   - `cargar.cargar(con, ruta, tabla, config)` crea la tabla `datos` según el formato (ver 3.8);
   - `DESCRIBE datos` y `count(*)` arman `InfoDataset`; sin columnas o sin filas se rechaza;
   - `bloquear(con)`: `enable_external_access = false` y `lock_configuration = true`;
   - si algo falla, cierra `con` y vacía la carpeta temporal.
4. Se guardan `_con`, `_info` y `_fuente` bajo `_estado` y se devuelve `InfoDataset`.

### 2.4 Abrir una tabla de una base en un servidor

Antes hay conexiones guardadas (`POST /api/conexiones`): `GestorConexiones.crear` genera un id (`secrets.token_hex(8)`), valida el cifrado, guarda la contraseña en keyring (servicio `tool-data-science`, cuenta = id) y escribe el JSON sin contraseña en `datos/.tds/conexiones.json`.

Para abrir una tabla (`POST /api/dataset/bd`, cuerpo `AbrirTablaBD`):

1. `GestorConexiones.preparar_carga(pedido)`:
   - `_buscar(conexion_id)` lee el JSON; 404 si no existe;
   - `_listar(conexion)` toma un cupo (semáforo de 4; `Ocupado` si no hay), arma el motor con `crear_motor` (lee la contraseña de keyring) y llama a `bd.listar_tablas`;
   - la tabla pedida debe estar en esa lista (`TablaBD(esquema, nombre)`); si no, `ParametroInvalido` y no se arma ningún SQL;
   - `limite` es `None` si `modo == "completa"`; si no, `pedido.filas` o `config.filas_bd`;
   - devuelve `CargaBD(nombre de la conexión, "esquema.tabla", cargar, FuenteBD)`, donde `cargar(con)` es un cierre que llama a `bd.copiar_tabla` y arma la nota.
2. `GestorDataset.abrir_bd(...)` llama a `_abrir` con esa función (mismo camino que 2.3: exclusivo, cerrar el anterior, `abrir_conexion`, cargar, describir, contar, bloquear). Si falla antes de cargar, la ruta llama a `carga.descartar()`, que desecha el motor de SQLAlchemy.
3. `bd.copiar_tabla` lee por partes de 50.000 filas (`FILAS_POR_LOTE`) con `stream_results=True`, convierte cada parte a un lote de Arrow con esquema fijo y lo agrega a `datos`. Omite columnas binarias, detecta nombres que solo se distinguen por mayúsculas (DuckDB los renombra) y, en SQL Server, averigua si el usuario puede escribir. Cualquier error del driver se traduce a una frase fija.
4. La nota (`InfoDataset.nota`) junta los avisos: "Se cargaron las primeras N filas; la tabla tiene más.", columnas binarias no copiadas, columnas renombradas y el aviso de escritura.

### 2.5 Pedir una página, el perfil o un gráfico

Todos pasan por `GestorDataset._consulta(paso, ...)`, un administrador de contexto que:

1. bajo `_estado`: verifica que haya archivo abierto, resuelve el paso con `_resolver` (`None` es el último, `0` es el origen; un número mayor que el total es `ParametroInvalido`; un paso que se está quitando responde 409 `MSG_QUITANDO`), crea un cursor con `self._con.cursor()` y lo registra en `_cursores[cursor] = paso`;
2. registra el cursor en un `Corte` y activa `corte.vigilar(config.segundos_consulta, 0.2)`: pasado el tiempo, interrumpe el cursor repitiendo el aviso;
3. entrega `(cursor, InfoDataset del paso, generación, relación)`;
4. al salir, comprueba que `_generacion` no cambió (si cambió, el archivo se cerró o se abrió otro: responde `SinDataset`), traduce interrupciones y errores de DuckDB a frases y quita el cursor de `_cursores`.

Luego, según la ruta:

Cancelación (P-1b): las rutas `GET /api/dataset/filas`, `/perfil` y `/grafico` son `async` y usan `api/cancelable.py::correr_cancelable`, el mismo mecanismo de la exportación (2.8): corre la función del servicio en un hilo con un `threading.Event` `cancelado` y cada `SEGUNDOS_REVISAR_CLIENTE` (0,25 s) mira `request.is_disconnected()`; si el navegador abortó el `fetch`, activa `cancelado`. `filas`, `perfil` y `grafico` lo pasan a `_consulta(..., cancelado=...)`, cuyo `Corte.vigilar` interrumpe la consulta de DuckDB repetidamente y `_consulta` lanza `Cancelada` («Se canceló la consulta.», 409). Un pedido cancelado no deja cursores en `_cursores` ni hilos `vigilante-corte`. Si la función termina justo al cortar el navegador, el resultado se descarta y se responde `Cancelada`. `POST /api/pasos` usa el mismo mecanismo: `agregar_paso(..., cancelado=...)` corta la creación (en un paso SQL, termina el proceso aparte), borra lo creado y el paso no queda («Se canceló: el paso no se agregó.»). `GET /api/pasos` espera (sin ocupar un hilo) a que el paso en curso termine o se corte, para que quien canceló sepa con certeza qué quedó.

- **Filas** (`GestorDataset.filas`): `SELECT * FROM <relación> <ORDER BY> LIMIT ? OFFSET ?`, con los textos muy largos recortados por `_columnas_recortadas` (10.000 caracteres por celda, menos si hay muchas columnas de texto; como mucho unos 20 millones por página). Sin orden elegido: `ORDER BY rowid` en `datos`; vacío en un paso sin unión; todas las columnas si hay una unión antes (E-027). Con `orden`, la columna se valida contra las columnas del paso, se ordena con `NULLS LAST` y se desempata con `rowid` o con todas las columnas. Los valores salen por `motor.conexion.normalizar`.
- **Perfil** (`GestorDataset.perfil`): se calcula una sola vez por paso y se guarda en `_perfiles[paso]`. Si dos pedidos llegan juntos, el segundo espera el `Future` del primero (`_esperar_perfil`, que revisa su propio `cancelado` cada 0,2 s). Un perfil que falló, venció o se canceló no se guarda y su `Future` se quita de `_perfiles_futuros`. Si se cancela el pedido que calculaba, quien esperaba su resultado no recibe esa `Cancelada`: vuelve a intentar y calcula el perfil él mismo; si se cancela el que espera, sale con `Cancelada` y el cálculo del primero sigue y se guarda. `servicios/perfil.py::perfilar` hace las consultas por lotes.
- **Gráfico** (`GestorDataset.grafico`): `servicios/grafico.py::graficar` valida columnas y combinaciones y arma los puntos ya agregados.

### 2.6 Agregar y deshacer un paso

**Agregar** (`POST /api/pasos`, cuerpo `Paso`; `GestorDataset.agregar_paso`):

1. Toma `_lock_abrir` directamente (no se corta a sí mismo). Copia `_con`, `_info` y los registros bajo `_estado`.
2. Rechaza si hay `MAX_PASOS` (50) pasos.
3. Calcula `n`, la vista `paso_n`, la relación anterior (`datos` o la vista anterior) y, si es unión, la tabla `aux_n`.
4. Crea un `Corte` (`_corte_del_paso`) y entra en `corte.vigilar(config.segundos_paso, 0.2)` (60 s por defecto).
5. `_crear_paso`:
   - si es unión: `archivos.resolver` y `servicios.pasos.copiar_archivo` (ver 2.7);
   - `dominio.pasos.sql_de(paso, relación_anterior, columnas_anteriores, derecha)` arma el `SELECT` (valida columnas y valores);
   - con un cursor del origen (registrado en el `Corte`, `limitar=False`): en una unión, `comprobar_union` cuenta con tope `max_filas_union`; luego `CREATE VIEW "paso_n" AS <sql>`, `describir` (columnas), `contar` (filas) y, en `cambiar_tipo`, `_nota_conversion` (cuántos valores quedaron vacíos);
   - arma `InfoPaso` (filas antes y después, columnas agregadas y quitadas, nota) y un `_Registro`.
6. Si falla: borra la vista y la tabla `aux_n` (`_borrar_relaciones`), `_traducir_fallo` convierte el error en una frase (cortado, tiempo agotado, memoria, disco o genérico) y se relanza.
7. Si termina bien, agrega el registro a `_pasos` y devuelve `Viaje`.

**Deshacer o quitar** (`DELETE /api/pasos/ultimo`, `DELETE /api/pasos`):

1. `_exclusivo_cortando_el_paso(MSG_PASO_CORTADO_AL_QUITAR)` toma el candado y corta el paso en creación mientras espera.
2. `_quitar_desde`: marca `_quitando = primero`, interrumpe solo los cursores de los pasos a quitar (`_cortar_cursores(primero)`, hasta 30 s). Mientras tanto los pedidos que usan esos pasos reciben 409.
3. Si alguna consulta no terminó, no se borra nada y responde 409 `MSG_QUITAR_FALLO`.
4. Si terminaron: se quitan los registros y los perfiles, y se borran las vistas (y tablas `aux_n`) en orden inverso.

### 2.6b Paso SQL (ADR 0007)

`_crear_paso` con `PasoSQL` llama a `servicios.pasos.crear_sql` (con el cursor registrado en el `Corte`). Los puntos 2 y 3 (salvo la validación) corren en el proceso aparte, `aislado.ProcesoSql`, que se lanza después del punto 1:

1. `duckdb.tokenize` y `sql_libre.limpiar` (corta desde el primer `;` de la tanda final de `;` y comentarios; rechaza caracteres de control y consultas vacías). Es lo único que se hace con el texto en el servidor.
2. `proceso_sql.analizar`: `extract_statements` (un solo `SELECT`) y el árbol de la consulta suelta y envuelta. No ejecuta nada, pero el analizador puede reservar gigabytes con un texto hostil: por eso va en el proceso aparte.
3. `json_serialize_sql` y `sql_libre.validar`: recorre todo el árbol sin recursión y devuelve las relaciones que se leen. Tablas: solo `anterior`, `origen`, `paso_k` o un `WITH` visible en ese punto. Tipos de nodo y clases de expresión: solo los conocidos. Funciones y operadores: solo los de `funciones_sql.py`; `lpad` y `rpad` con largo escrito como número de 0 a 10.000. Sin esquema ni catálogo, sin parámetros, sin `SHOW`. Las palabras sin paréntesis que DuckDB resuelve como función de sesión (`current_user`, `user`, `current_schema`…) se rechazan salvo que exista una columna con ese nombre.
4. `envolver` y `misma_consulta`: el árbol de la subconsulta del texto final tiene que ser el validado. Hasta aquí no se planifica nada.
5. `_exportar_entrada`: cada relación que se lee va a un archivo Arrow (con el orden con el que la ve la persona), solo con las columnas de `sql_libre.columnas_nombradas` (todas si la consulta puede leer alguna sin nombrarla); `datos` y la relación anterior, si no se leen, van vacías.
6. El hijo, con la conexión ya bloqueada desde el principio, crea las vistas con sus tipos, hace `DESCRIBE` y responde las columnas.
7. El principal arma el `SELECT` con `sql_del_resultado` (la misma función que usa el script) y el hijo lo ejecuta y escribe el resultado, contando filas y revisando el largo de las celdas.
8. `_cargar_resultado`: `CREATE TABLE aux_n` desde el archivo y `CREATE VIEW paso_n`. La carpeta se borra siempre.

Los errores de DuckDB se traducen con `sql_libre.traducir_error`, que solo cita nombres que están en la consulta. En el orden por defecto (tabla y exportación), un paso SQL anula el orden total que exige una unión anterior: su tabla ya tiene un orden fijo.

El coste de calcular lo acotan el proceso aparte (tope de memoria y muerte al vencer el tiempo) y los topes de filas, columnas, celda y disco. Si el hijo muere sin responder, la frase es «La consulta necesitó demasiada memoria o no se pudo completar…».

### 2.7 Unir con otro archivo

1. `PasoUnir(archivo_id, tabla, columna_izquierda, columna_derecha, tipo_union)`. Antes, el frontend puede leer las columnas del otro archivo sin abrirlo con `GET /api/archivos/columnas` (ver 3.8, `cargar.columnas`).
2. `_crear_paso` resuelve la ruta y llama a `servicios.pasos.copiar_archivo(config, con, ruta, paso, columnas_izquierda, "aux_n", construccion)`:
   - abre una conexión propia (`abrir_conexion` con carpeta temporal `<temporal>_union` y la mitad de la memoria); no usa la conexión desechable porque su semáforo no es reentrante (E-023);
   - la registra, junto con `con`, en el `Corte` del paso;
   - `cargar.cargar` crea `datos` en esa conexión (para SQLite o DuckDB usa además una conexión desechable con la mitad de la memoria);
   - valida las columnas de unión (`columnas_de_union`) antes de copiar y que el archivo no pase de `max_filas_archivo_union`;
   - las filas pasan por un lector de Arrow a `CREATE TABLE "aux_n"` en `con` (ya bloqueada: registrar un lector de Arrow funciona sin acceso a archivos);
   - cierra la conexión y borra la carpeta `_union`.
3. `sql_de` arma `SELECT i.*, d.* ... FROM <anterior> AS i INNER JOIN|LEFT JOIN "aux_n" AS d ON ...`.
4. `comprobar_union` cuenta hasta `max_filas_union + 1` filas; si pasa, `MSG_UNION_MULTIPLICA`.

### 2.8 Exportar (`GET /api/exportar?formato=...&paso=N`)

1. `api/exportar.py::exportar` (ruta `async`) llama a `api/cancelable.py::correr_cancelable(request, gestor.exportar, formato, paso, mensaje=..., descartar=ArchivoExportado.terminar)`. Esa función crea un `threading.Event` `cancelado`, corre `GestorDataset.exportar(formato, paso, cancelado=cancelado)` en un hilo (`run_in_threadpool`) y, cada `SEGUNDOS_REVISAR_CLIENTE` (0,25 s), mira `request.is_disconnected()`; si el navegador cortó, activa `cancelado`. Si la exportación terminó justo cuando el navegador cortó, llama a `descartar` (`terminar()`, en un hilo) y responde `Cancelada`. `asyncio.wait` no cancela el trabajo: si la propia ruta se cancela (por ejemplo, al cerrar el servidor), activa `cancelado` y `descartar` termina el archivo que el hilo entregue igual.
2. Valida (sin tomar nada) que haya archivo y que el paso exista. `servicio_exportar.tomar_cupo()` toma el semáforo de una sola exportación; si está tomado espera hasta `SEGUNDOS_ESPERA_CUPO` (2 s, por si la anterior está terminando de enviarse) y después lanza `Ocupado`. Solo un pedido espera a la vez (`_ESPERA`); los demás reciben `Ocupado` enseguida y no ocupan un hilo del servidor.
3. `reservar_salida` crea una carpeta única `<temporal>_exportar/exportar_<id>/` y borra las `exportar_*` de más de 15 minutos.
4. `abrir_escritor`: conexión aparte con carpeta temporal dentro de esa carpeta, mitad de la memoria, extensión `excel` si hace falta, `allowed_directories = [salida]`, `enable_external_access = false` y `lock_configuration = true`.
5. `_exportar` abre `_consulta(paso, escritor=escritor, cancelado=cancelado)` (el cursor y el escritor quedan en el mismo `Corte`, con `segundos_exportar`; `vigilar` también revisa `cancelado` y, si se activa, interrumpe y `_consulta` lanza `Cancelada`, «Se canceló la exportación.»), comprueba el tope de filas de Excel, arma un lector de Arrow del cursor y llama a `servicio_exportar.escribir`, que ejecuta `COPY (SELECT ... FROM lote) TO ? (<opciones>)` con la ruta como parámetro. En CSV, los textos que empiezan con `=`, `+`, `-`, `@`, tabulación o retorno de carro llevan un apóstrofo delante.
6. Devuelve `ArchivoExportado` y arma su temporizador (`vigilar`, 600 s). La ruta responde con `FileResponse` y `BackgroundTask(archivo.terminar)`: al terminar el envío libera el cupo y borra la carpeta.
7. Si falla en cualquier punto, borra la carpeta y libera el cupo.

### 2.9 Generar el script de Python (`GET /api/pasos/script?paso=N`)

1. `GestorDataset.script(paso)`: bajo `_estado` toma `_info`, `_fuente` y los registros hasta ese paso (sin fuente: `SinDataset`).
2. Fuera del candado: para cada unión resuelve la ruta y el formato real (`.db` según la cabecera, `_fuente_real`) y reduce la ruta a `<carpeta permitida>/<ruta dentro de ella>` (`_ruta_relativa`), sin usuario ni carpetas del equipo.
3. `dominio.script.generar(origen, fuente, pasos, hasta)` arma el texto: constantes de rutas, carga del origen, una vista por paso con el mismo `sql_de`, y la escritura del resultado a CSV. Devuelve `ScriptPython(nombre_archivo, contenido)`.
4. Las rutas, hojas, tablas y SQL se escriben con `repr()`; de una base en un servidor solo se lee la URL de `TDS_URL_BD`.

### 2.10 Cortar una consulta (Corte e interrupciones)

`DuckDBPyConnection.interrupt()` se ignora si la consulta todavía no empezó (E-025). Por eso:

- `motor/corte.py::Corte` guarda las conexiones de una tarea y expone `interrumpir()`, `cancelar(motivo)`, `comprobar()` y `vigilar(segundos, intervalo, cancelado=None)`. `vigilar` lanza un hilo que, al vencer el tiempo, marca `vencida = True` (o, si otro hilo activa `cancelado`, `cancelada = True`) y repite `interrumpir()` cada `intervalo` hasta que el bloque termina.
- `GestorDataset._exclusivo_cortando_el_paso()`: quien necesita `_lock_abrir` (abrir, cerrar, deshacer, quitar) intenta tomarlo con tiempo de espera de 0,2 s; si no lo logra, cancela el `Corte` del paso en creación y repite.
- `GestorDataset._cortar_cursores(desde)`: interrumpe cada 0,2 s los cursores que consultan el paso `desde` o uno posterior y espera hasta 30 s (`ESPERA_MAXIMA_CIERRE`) a que terminen. Al abrir o cerrar `desde = 0` (todos); al deshacer, solo los de los pasos que se quitan.
- Trabajo en Python que DuckDB no puede interrumpir (leer el zip de un Excel): `Corte.comprobar()` lanza `CorteSolicitado` entre bloques.
- Qué se informa: si el archivo cambió, `SinDataset` («El archivo se cerró o se abrió otro...»); si venció el tiempo, `ParametroInvalido` con los segundos; cualquier otro error conserva su propia frase (E-031).

### 2.11 Cerrar

`GestorDataset.cerrar()` (también desde el `lifespan`) entra en `_exclusivo_cortando_el_paso`, y `_cerrar()`: vacía los campos bajo `_estado`, incrementa `_generacion`, corta los cursores (espera hasta 30 s), cierra la conexión y vacía la carpeta temporal. Si alguna consulta no terminó a tiempo, no cierra a la fuerza: la conexión se libera cuando su último cursor se cierre.

---

## 3. Archivo por archivo

Orden: configuración y base, contrato, seguridad, motor, dominio, conectores, servicios, API.

### 3.1 `app/__init__.py`, `app/dominio/__init__.py` y paquetes vacíos

`app/__init__.py` solo tiene la descripción del paquete. `dominio/__init__.py` tiene una línea de docstring. Los demás `__init__.py` (`api`, `conectores`, `motor`, `seguridad`, `servicios`) están vacíos.

### 3.2 `app/config.py`

Configuración local. Las carpetas permitidas salen solo de este equipo, nunca de la interfaz.

**Constantes de módulo**

| Nombre | Valor | Para qué |
|---|---|---|
| `RAIZ_REPO` | tres niveles arriba de `config.py` | Raíz del repositorio; ahí están `datos/` y `frontend/dist` |
| `HOST` | `"127.0.0.1"` | Única dirección en la que escucha el servidor |
| `PUERTO` | `8765` | Puerto por defecto |
| `MAX_EXCEL_DESCOMPRIMIDO` | 2 GiB | Tope de bytes descomprimidos de un `.xlsx` |
| `FILAS_BD` | 1.000.000 | Filas de «Una parte» al abrir una tabla de una base |
| `SEGUNDOS_CONSULTA_BD` | 3600 | Tiempo máximo de la consulta que copia una tabla |
| `SEGUNDOS_PASO` | 60 | Tiempo máximo para crear un paso (y copiar el archivo de una unión) |
| `SEGUNDOS_CONSULTA` | 60 | Tiempo máximo de una consulta de lectura (filas, perfil, gráfico) |
| `SEGUNDOS_COLUMNAS` | 15 | Tiempo máximo de leer las columnas de un archivo sin abrirlo |
| `SEGUNDOS_EXPORTAR` | 600 | Tiempo máximo de exportar las filas de un paso |
| `MAX_FILAS_UNION` | 50.000.000 | Filas máximas del resultado de una unión |
| `MAX_FILAS_ARCHIVO_UNION` | 10.000.000 | Filas máximas del archivo que se une |

**Clase `Config`** (`@dataclass(frozen=True)`)

| Campo | Tipo y valor por defecto | Para qué |
|---|---|---|
| `carpetas` | `tuple[Path, ...]` | Carpetas desde las que se abren archivos, ya resueltas. La primera es `datos/`. El id de un archivo es `"<índice>/<ruta relativa>"` |
| `carpeta_temporal` | `Path` | Temporal de DuckDB (`datos/.tmp_duckdb`); de ella derivan `_desechable`, `_union` y `_exportar` |
| `dist` | `Path` | Build del frontend |
| `puerto` | `PUERTO` | Puerto del servidor |
| `token` | `secrets.token_urlsafe(32)` | Token por arranque, inyectado en `index.html` y exigido en `/api/*` |
| `memoria_duckdb` | `"2GB"` | `memory_limit` de DuckDB |
| `max_temp_duckdb` | `"20GB"` | `max_temp_directory_size` de DuckDB |
| `max_excel_descomprimido` | `MAX_EXCEL_DESCOMPRIMIDO` | Ver arriba |
| `filas_bd`, `segundos_consulta_bd` | `FILAS_BD`, `SEGUNDOS_CONSULTA_BD` | Bases en servidores |
| `segundos_paso`, `max_filas_union` | `SEGUNDOS_PASO`, `MAX_FILAS_UNION` | Pasos |
| `segundos_consulta`, `segundos_columnas`, `segundos_exportar` | constantes homónimas | Tiempos de lectura, columnas y exportación |
| `max_filas_archivo_union` | `MAX_FILAS_ARCHIVO_UNION` | Tope del archivo que se une |

Propiedades: `archivo_conexiones` (`carpetas[0]/.tds/conexiones.json`), `hosts` (`("127.0.0.1:<puerto>", "localhost:<puerto>")`) y `origenes` (`("http://127.0.0.1:<puerto>", "http://localhost:<puerto>")`).

**Funciones**

| Función | Recibe | Devuelve y hace |
|---|---|---|
| `_entero_env(nombre, defecto)` | nombre de variable, valor por defecto | Entero positivo de la variable; si falta, está vacía, no es ASCII decimal o es 0, devuelve `defecto` |
| `_tiene_comodines(ruta)` | `Path` | `True` si la ruta contiene `* ? [ ]` (DuckDB los toma como patrón y abriría varios archivos) |
| `cargar_config(carpeta_datos=None, puerto=PUERTO)` | carpeta opcional y puerto | `Config`. Lanza `ValueError` si la carpeta de datos tiene comodines; crea la carpeta; ignora las carpetas extra con comodines o inexistentes |

**Variables de entorno que lee `cargar_config`**

| Variable | Campo | Por defecto |
|---|---|---|
| `TDS_CARPETAS_EXTRA` | `carpetas` (se suman) | ninguna |
| `TDS_MEMORIA_DUCKDB` | `memoria_duckdb` | `2GB`. `_tamano_env` acepta un número con unidad (KB, MB, GB, TB, KiB, MiB, GiB, TiB); un valor inválido usa el de por defecto |
| `TDS_MAX_TEMP_DUCKDB` | `max_temp_duckdb` | `20GB` (ídem) |
| `TDS_MAX_EXCEL_DESCOMPRIMIDO` | `max_excel_descomprimido` | 2147483648 |
| `TDS_FILAS_BD` | `filas_bd` | 1000000 |
| `TDS_SEGUNDOS_CONSULTA_BD` | `segundos_consulta_bd` | 3600 |
| `TDS_SEGUNDOS_PASO` | `segundos_paso` | 60 |
| `TDS_SEGUNDOS_CONSULTA` | `segundos_consulta` | 60 |
| `TDS_SEGUNDOS_COLUMNAS` | `segundos_columnas` | 15 |
| `TDS_SEGUNDOS_EXPORTAR` | `segundos_exportar` | 600 |
| `TDS_MAX_FILAS_UNION` | `max_filas_union` | 50000000 |
| `TDS_MAX_FILAS_ARCHIVO_UNION` | `max_filas_archivo_union` | 10000000 |

Otras variables: `TDS_PERMITIR_KEYRING_PRUEBAS` y `PYTHON_KEYRING_BACKEND` (`__main__.py`), `TDS_URL_BD` (solo la lee el script generado, no el backend) y `TDS_PRUEBA_CONTRASENA` (solo pruebas de integración). `%TDS_TOKEN%` en `index.html` es una marca de texto, no una variable de entorno.

### 3.3 `app/errores.py`

Define las clases de la tabla de la sección 1. `ErrorUsuario(detalle)` guarda `detalle` y tiene `estado = 400`. `SinDataset` tiene un detalle por defecto («No hay ningún archivo abierto. Abra uno de la lista.»).

### 3.4 `app/esquemas.py`

Contrato de la API. Los tipos del frontend se generan de aquí (`npm run tipos`). No importa ninguna otra capa de la aplicación.

**Tipos y constantes**

| Nombre | Valor | Para qué |
|---|---|---|
| `Valor` | `str, int, float, bool o None` | Celda en JSON; las fechas van como texto `AAAA-MM-DD` |
| `Formato` | `csv, tsv, json, jsonl, parquet, feather, xlsx, sqlite, duckdb` | Formato de un archivo |
| `TipoColumna` | `entero, decimal, texto, fecha, booleano` | Tipos del contrato |
| `TipoGrafico` | `barras, lineas, dispersion, histograma` | |
| `Agregacion` | `conteo, suma, promedio` | Agregación de un gráfico |
| `Direccion` | `asc, desc` | Orden de filas |
| `MotorBD` | `postgresql, mysql, sqlserver` | `mysql` incluye MariaDB |
| `ModoCarga` | `completa, parte` | Cómo copiar una tabla de una base |
| `Cifrado` | `verificado, sin_verificar, sin_cifrado` | TLS (ADR 0004, punto 7) |
| `PATRON_SERVIDOR` | `^[A-Za-z0-9:][A-Za-z0-9.\-:]*$` | Nombre o IP del servidor, sin comas, barras ni espacios |
| `MAX_CANTIDAD_FILAS` | 500 | Máximo de filas por página |
| `MAX_PASOS` | 50 | Máximo de pasos por archivo |
| `OperadorFiltro` | `igual, distinto, mayor, mayor_igual, menor, menor_igual, contiene, vacio, no_vacio` | |
| `OperadorCalculo` | `suma, resta, multiplicacion, division` | |
| `FuncionAgregada` | `conteo, suma, promedio, minimo, maximo` | |
| `NombreColumna` | `str` de 1 a 256 caracteres | |
| `FormatoExportacion` | `csv, parquet, xlsx` | |
| `MAX_FILAS_EXCEL` | 1.048.575 | Filas de una hoja de Excel menos el encabezado |

**Modelos**

| Modelo | Campos principales | Uso |
|---|---|---|
| `ErrorRespuesta` | `detalle` | Forma de todo error |
| `respuestas_error(*codigos)` | función | Documenta en el OpenAPI qué códigos responden con `ErrorRespuesta` |
| `Archivo` | `id`, `nombre`, `carpeta`, `formato`, `tamano_bytes` | Elemento de la lista de archivos |
| `AbrirDataset` | `archivo_id`, `tabla` | Cuerpo de `POST /api/dataset` |
| `Columna` | `nombre`, `tipo` | |
| `InfoDataset` | `nombre`, `tabla`, `filas`, `columnas`, `nota` | Lo abierto (o la forma de un paso) |
| `PaginaFilas` | `total`, `filas` | Una página |
| `Histograma` | `bordes` (31), `conteos` (30) | |
| `Frecuente` | `valor`, `conteo` | |
| `PerfilColumna` | `nulos`, `unicos`, `unicos_aproximado`, `min`, `max`, `media`, `histograma`, `frecuentes`, `frecuentes_aproximado` | |
| `Perfil` | `filas`, `columnas` | |
| `Grafico` | `tipo`, `x`, `y`, `agregacion`, `puntos`, `muestreado`, `nota` | |
| `NuevaConexion` | `nombre`, `motor`, `servidor`, `puerto`, `base`, `usuario`, `cifrado`, `contrasena` (`SecretStr`, máx. 1024) | Cuerpo de crear y probar |
| `Conexion` | lo anterior sin contraseña, con `id` y `tiene_contrasena` | Nunca lleva la contraseña |
| `TablaBD` | `esquema`, `nombre` | |
| `Mensaje` | `mensaje`, `aviso` | |
| `AbrirTablaBD` | `conexion_id`, `esquema`, `tabla`, `modo` (`parte`), `filas` (1 a 1.000.000.000) | |
| `PasoFiltrar`, `PasoCambiarTipo`, `PasoLimpiarNulos`, `PasoRenombrar`, `PasoColumnaCalculada`, `PasoAgrupar`, `PasoUnir` | cada uno con `tipo` fijo (`Literal`) | Modelos cerrados de los pasos |
| `AgregacionPaso` | `funcion`, `columna` | Agregación de `PasoAgrupar` |
| `Paso` | unión discriminada por `tipo` | |
| `InfoPaso` | `indice`, `paso`, `descripcion`, `filas_antes`, `filas_despues`, `columnas`, `columnas_agregadas`, `columnas_quitadas`, `nota` | |
| `Viaje` | `origen`, `pasos` | |
| `ScriptPython` | `nombre_archivo`, `contenido` | |

Límites que valida Pydantic: `PasoLimpiarNulos.columnas` hasta 1000, `PasoAgrupar.por` hasta 20 y `agregaciones` de 1 a 20.

### 3.5 `app/main.py`

| Elemento | Qué es |
|---|---|
| `MARCA_TOKEN` | `"%TDS_TOKEN%"`: marca de `index.html` que se reemplaza por el token |
| `SIN_INTERFAZ` | HTML que se muestra si falta el build |
| `_NOMBRE_DE_CAMPO` | Regex `[a-z][a-z0-9_]{0,40}`: un nombre de campo del contrato |
| `_UBICACIONES` | `body, query, path, header, cookie`: no se toman como nombre de campo |
| `MSG_DATO_INVALIDO` | Frase genérica del 422 |
| `mensaje_de_validacion(error)` | Recibe `RequestValidationError`. Devuelve «Revise el dato «campo»: no es válido.» con el primer nombre de campo válido, o `MSG_DATO_INVALIDO`. Nunca usa el valor enviado: el `input` de los errores de FastAPI incluye el cuerpo completo (con la contraseña) |
| `crear_app(config)` | Arma y devuelve la aplicación (ver 2.1). Guarda `config`, `gestor` y `conexiones` en `app.state` |

Dentro de `crear_app`: `ciclo` (lifespan, cierra el gestor al apagar), `error_usuario` y `datos_invalidos` (manejadores) e `inicio` (`GET /`, con `Cache-Control: no-store` porque el token cambia en cada arranque).

### 3.6 `app/__main__.py` y `app/preparar.py` y `app/openapi.py`

**`__main__.py`**

| Elemento | Valor o función |
|---|---|
| `VARIABLE_KEYRING` | `"PYTHON_KEYRING_BACKEND"` |
| `VARIABLE_PERMITIR_KEYRING` | `"TDS_PERMITIR_KEYRING_PRUEBAS"` |
| `aislar_keyring_de_pruebas()` | Quita `PYTHON_KEYRING_BACKEND` del entorno salvo que `TDS_PERMITIR_KEYRING_PRUEBAS == "1"` (lo usan las pruebas E2E) |
| `_abrir_al_arrancar(servidor, puerto)` | Espera hasta 100 × 0,1 s a `servidor.started` y abre el navegador; sale si `should_exit` |
| `main()` | Ver 2.1 |

**`preparar.py`**: `EXTENSIONES = ("excel", "sqlite")`. `main()` abre una conexión sin autoinstalación, ejecuta `INSTALL` y `LOAD` de cada extensión y devuelve 0; si DuckDB falla, imprime una frase y devuelve 1. Es la única descarga del programa y es explícita; no activa `allow_unsigned_extensions`.

**`openapi.py`**: `main()` crea una `Config` temporal, arma la app y escribe el OpenAPI (versión `0.1.0`) a stdout en UTF-8.

### 3.7 `app/seguridad/middleware.py`

Middleware ASGI puro `ProteccionLocal(app, token, origenes, hosts)`, el más externo (ADR 0003, punto 6; E-010).

| Elemento | Valor o función |
|---|---|
| `CABECERA_TOKEN` | `"x-tds-token"` |
| `LOG` | logger `tds.seguridad` |
| `METODOS_SEGUROS` | `GET, HEAD, OPTIONS` (no exigen `Origin`) |
| `CABECERAS_SEGURIDAD` | CSP (`default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cross-Origin-Opener-Policy: same-origin`, `X-Frame-Options: DENY`, `Cross-Origin-Resource-Policy: same-origin`, `Permissions-Policy: camera=(), microphone=(), geolocation=()` |
| `SIN_TOKEN`, `HOST_NO_PERMITIDO`, `ERROR_INESPERADO`, `ORIGEN_NO_PERMITIDO` | Frases de 401, 400, 500 y 403 |

| Método | Qué hace |
|---|---|
| `__init__` | Guarda `hosts` y `origenes` como `frozenset` y el token en bytes |
| `__call__(scope, receive, send)` | Cierra todo WebSocket con el código 1008 (no hay ninguno en la app y así no pasan sin Host, token ni Origin); el resto que no sea `http` pasa sin cambios. Envuelve `send` para agregar las cabeceras a todo `http.response.start`; aplica `_rechazo`; captura excepciones: registra el tipo, y responde 500 si no había empezado la respuesta (si ya empezó, relanza) |
| `_rechazo(scope)` | Devuelve una `JSONResponse` de rechazo o `None` (orden: Host, token, Origin) |
| `_token_valido(scope)` | Compara la cabecera `x-tds-token` con `secrets.compare_digest` |

Nunca agrega cabeceras CORS: el navegador bloquea las lecturas desde otro origen.

### 3.8 `app/motor/conexion.py`

La conexión de DuckDB (ADR 0002, punto 5).

| Función | Recibe | Devuelve y hace |
|---|---|---|
| `vaciar_temporal(config)` | `Config` | Borra el contenido de `carpeta_temporal` (la carpeta queda). No toca una carpeta que sea a la vez carpeta permitida; no sigue enlaces simbólicos de carpetas |
| `_fraccion_de_memoria(con, fraccion)` | conexión y fracción | Lee `current_setting('memory_limit')`, lo interpreta con `_UNIDADES_BYTES` (`B, KiB, MiB, GiB, TiB`) y hace `SET memory_limit` a esa fracción en bytes. Si el formato es desconocido, deja el límite completo |
| `abrir_conexion(config, fraccion_memoria=1.0)` | `Config` y fracción | Conexión `:memory:` con `autoinstall_known_extensions` y `autoload_known_extensions` en `False` y `memory_limit`; luego `SET temp_directory` y `SET max_temp_directory_size` (en DuckDB 2.0 se ignora dentro de `connect()`); crea la carpeta temporal. Con `fraccion_memoria < 1` reduce la memoria |
| `bloquear(con)` | conexión | `SET enable_external_access = false` y `SET lock_configuration = true` |
| `tipo_contrato(tipo_sql)` | texto del tipo DuckDB | `TipoColumna`: `TIMESTAMP*` y `DATE` a fecha; `BOOLEAN` a booleano; `DOUBLE`, `FLOAT`, `REAL`, `DECIMAL*` a decimal; enteros con y sin signo (hasta `HUGEINT`/`UHUGEINT`) a entero; todo lo demás (incluidos `VARCHAR`, `TIME`, `UUID`, `BLOB`) a texto |
| `normalizar(valor)` | valor de una celda | Valor JSON: `None`, `bool`, `int` y `str` tal cual; fechas como ISO; `float` y `Decimal` como `float` si es finito (NaN e infinito pasan a `None`); otro tipo, `str(valor)` |
| `para_mostrar(valor)` | valor de una celda | Como `normalizar`, con los textos de más de `MAX_CARACTERES_VISTA` (10.000) recortados y `AVISO_RECORTE` al final (tabla, perfil y gráficos; también listas, estructuras y binarios) |

`_UNIDADES_BYTES` es el diccionario de unidades. Memoria y disco los fija `Config`; por eso las conexiones auxiliares usan fracciones (ver sección 5 y ADR 0005, N-6).

### 3.9 `app/motor/corte.py`

Corte de un trabajo largo desde otro hilo.

| Elemento | Qué es |
|---|---|
| `CorteSolicitado` | Excepción: el trabajo en Python (que DuckDB no puede interrumpir) debe terminar porque se pidió cortar o venció el tiempo |
| `Corte.__init__` | `_lock`, `_conexiones`, `cancelada` (se pidió cortar), `motivo` (frase para la persona usuaria) y `vencida` (pasó el tiempo) |
| `Corte.registrar(con)` | Administrador de contexto: agrega la conexión a la lista mientras dure el bloque |
| `Corte.interrumpir()` | Llama a `con.interrupt()` en cada conexión registrada, ignorando `duckdb.Error` |
| `Corte.cancelar(motivo=None)` | Con el candado, marca `cancelada` y guarda el motivo; después interrumpe |
| `Corte.comprobar()` | Lanza `CorteSolicitado` si `cancelada` o `vencida` |
| `Corte.vigilar(segundos, intervalo, cancelado=None)` | Administrador de contexto: hilo daemon `vigilante-corte` que espera `segundos` (con `cancelado`, revisándolo cada `intervalo`); si el bloque no terminó, marca `vencida` (o `cancelada` si se activó `cancelado`) y repite `interrumpir()` cada `intervalo` hasta que el bloque sale |

Lección: E-025 (un trabajo caro dentro de un candado no se puede cancelar; la interrupción se pierde si la consulta no empezó).

### 3.9b `app/motor/aislado.py` y `proceso_sql.py` (ADR 0007)

| Elemento | Qué hace |
|---|---|
| `ProcesoSql(carpeta, tope_memoria)` | Administrador de contexto: lanza el hijo con `python -I`, entorno mínimo y sin ventana; al salir lo mata y espera. `pedir(pedido, corte)` manda una línea JSON y espera la respuesta mirando el `Corte` |
| `_job_de_windows` | Job Object: tope de memoria, un solo proceso y muerte al cerrar el job |
| `_ejecutable_y_entorno` | En un entorno virtual de Windows llama al intérprete base (`__PYVENV_LAUNCHER__`), para limitar el proceso que trabaja |
| `memoria_del_hijo`, `bytes_de`, `MARGEN_PROCESO` | `memory_limit` del hijo (la mitad de lo configurado) y tope del proceso (+1 GiB en Windows, +3 GiB en Linux) |
| `SinAislamiento`, `ProcesoMuerto` | No se pudo poner el tope; el hijo terminó sin responder |
| `proceso_sql.py` | Script autónomo (solo biblioteca estándar, DuckDB y pyarrow). En Linux se pone `RLIMIT_DATA`. `analizar(con, consulta, envuelta)` devuelve sentencias y árboles; `ejecutar(pedido)`, el resto |

### 3.10 `app/dominio/nombres.py`

| Elemento | Hace |
|---|---|
| `MAX_NOMBRE = 80` | Largo máximo de un nombre saneado |
| `sanear(texto)` | Reemplaza todo lo que no sea letra (con tilde), número, guion o guion bajo por `_`, colapsa guiones bajos, corta a 80 y quita `_` de los extremos; si no queda nada, `"datos"` |
| `sin_extension(nombre, extensiones)` | Último componente de la ruta (separador `/` o `\`) sin su extensión si está en `extensiones` (comparada en minúsculas) |

### 3.11 `app/dominio/sql.py`

Escritura segura de SQL (ADR 0005, punto 3). Una vista de DuckDB no acepta parámetros, así que los valores se escriben como literales y solo aquí.

**Constantes**: `MAX_TEXTO = 10_000` (caracteres de un texto); `_MIN_ENTERO`/`_MAX_ENTERO` (rango de 64 bits); `_ENTERO`, `_DECIMAL`, `_FECHA` (regex con `[0-9]`, no `\d`, E-024); `_VERDADERO` (`true`, `verdadero`), `_FALSO` (`false`, `falso`); `_NOMBRES_DE_TIPO` (frases por tipo para los errores).

| Función | Recibe | Devuelve y hace |
|---|---|---|
| `ident(nombre)` | nombre ya validado contra la relación | Identificador entre comillas dobles, duplicando las internas |
| `mostrar_numero(numero)` | `int` o `float` | Texto en español: `2` (no `2.0`), `2,5`, `2500`, `10.000` (el separador de miles desde 5 cifras) |
| `mostrar(valor)` | cualquier valor | Texto en una línea, cortado a 40 caracteres con `...`, para mensajes |
| `_no_sirve(valor, tipo, columna)` | | `ParametroInvalido` «El valor «x» no sirve para la columna «c»: debe ser ...» |
| `_texto(valor, columna)` | `str` | `'...'` con comillas duplicadas. Rechaza más de 10.000 caracteres, byte nulo y texto no codificable en UTF-8 |
| `_entero(valor, columna)` | | Entero como texto. Acepta `int`, `float` entero finito y texto que sea un entero; rechaza `bool`, NaN, infinito y fuera de 64 bits |
| `_decimal(valor, columna)` | | `repr(float)`. Acepta `int`, `float` y texto numérico; rechaza `bool`, NaN e infinito |
| `_fecha(valor, columna)` | | `DATE 'AAAA-MM-DD'`. Solo texto con ese formato y fecha real (`date.fromisoformat`) |
| `_booleano(valor, columna)` | | `TRUE` o `FALSE`; acepta `bool` y los textos de `_VERDADERO`/`_FALSO` sin distinguir mayúsculas |
| `literal(valor, tipo_columna, columna=None)` | valor, tipo y nombre (solo para el mensaje) | Literal SQL del tipo de la columna. `None` es `NULL`. En texto acepta números (los convierte a texto) pero no `bool`. Lanza `ParametroInvalido` ante un valor o tipo incompatible |

`literal` es código de seguridad: todo tipo de valor nuevo pasa por aquí y por `test_pasos_dominio.py`.

### 3.12 `app/dominio/pasos.py`

Convierte cada paso en un `SELECT` sobre la relación anterior. Funciones puras. Los nombres de columna se comparan tal cual en `_buscar`; las columnas nuevas se comparan sin distinguir mayúsculas (`_clave` usa `casefold`), porque DuckDB no las distingue.

**Constantes**

| Nombre | Para qué |
|---|---|
| `_RELACION` | Regex `datos`, `paso_N` o `aux_N` (N de 1 a 3 cifras): únicas relaciones válidas como origen (`_origen`) |
| `_NUMERICOS` | `("entero", "decimal")` |
| `_SIMBOLO` / `_SIMBOLO_TEXTO` | Operador SQL (`+ - *`) y símbolo para las descripciones (`+ − × ÷`) |
| `_OPERADOR_SQL`, `_OPERADOR_TEXTO` | Operadores de filtro en SQL y en español |
| `_FUNCION_SQL`, `_FUNCION_TEXTO` | `count/sum/avg/min/max` y su nombre en español |
| `_PATRON_ENTERO_SQL`, `_PATRON_DECIMAL_SQL`, `_PATRON_FECHA_SQL` | Regex de DuckDB que validan el texto antes de `TRY_CAST` (E-005, E-024) |
| `_VERDADERO_SQL`, `_FALSO_SQL` | Listas de textos booleanos |
| `Derecha` | `tuple[str, list[Columna]]`: tabla `aux_N` de una unión y sus columnas |

**Funciones**

| Función | Qué hace |
|---|---|
| `_clave(nombre)` | `casefold` |
| `_buscar(columnas, nombre)` | La columna con ese nombre exacto, o `ParametroInvalido` «No existe la columna «x» en el paso anterior.» |
| `_numerica(columnas, nombre)` | Como `_buscar`, pero exige entero o decimal |
| `_nombre_nuevo(nombre, existentes, para)` | Rechaza nombres vacíos, con caracteres de control (código < 32) o repetidos |
| `_proyeccion(columnas, cambios)` | Lista de columnas citadas; `cambios` reemplaza la expresión de algunas manteniendo el nombre |
| `_origen(origen)` | Valida con `_RELACION`; `ValueError` si no (error de programación, no de la persona usuaria) |
| `_unica(base, usados)` | `base`, `base_2`, `base_3`... el primero no usado |
| `_como_texto(col)` | `CAST(col AS VARCHAR)` |
| `_escapar_like(texto)` | Escapa `\`, `%` y `_` para `ILIKE ... ESCAPE '\'` |
| `_vacio(c)` / `_no_vacio(c)` | «Vacío»: nulo, y en texto también cadena vacía o solo espacios. Lo usan el filtro y «limpiar vacíos» |
| `_con_valor(p)` | Exige que el paso traiga `valor` |
| `_valor_comparable(c, p)` | Literal del valor del filtro según el tipo de la columna. En una columna entera acepta un decimal (por ejemplo mayor que 1,5) |
| `_filtrar` | `SELECT * FROM <origen> WHERE <condición>`. `contiene` usa `ILIKE '%' \|\| literal \|\| '%'`; `distinto` usa `IS DISTINCT FROM` (incluye vacíos); booleano solo admite igual y distinto |
| `_expresion_tipo(c, nuevo)` | Expresión de conversión. Valida con regex antes de `TRY_CAST` (texto a entero, decimal y fecha). Fecha solo se convierte a texto; solo un texto se convierte a fecha; decimal a entero redondea; texto a booleano acepta `true/verdadero/false/falso`; número a booleano: 1 es verdadero y 0 es falso |
| `_cambiar_tipo` | `SELECT` con la columna reemplazada por la expresión |
| `sql_no_convertidos(paso, origen, columnas)` | `SELECT count(*)` de valores con contenido que quedan vacíos tras convertir (en texto, la cadena vacía no cuenta como contenido) |
| `_limpiar_nulos` | `eliminar_filas`: `WHERE` con `_no_vacio` de las columnas elegidas (todas si no se elige ninguna); `rellenar`: `CASE WHEN <vacío> THEN <literal> ELSE col END` |
| `_renombrar` | `SELECT` con `col AS nuevo`; valida que el nombre sea distinto y nuevo |
| `_columna_calculada` | Exige una columna o un número a la derecha, no ambos; `division` usa `a_doble / NULLIF(b_doble, 0)` (dividir por cero da vacío; un número igual a 0 se rechaza antes); suma, resta y multiplicación entre enteros se calculan en `HUGEINT` y vuelven con `TRY_CAST(... AS BIGINT)` (si no cabe, queda vacío); el resto, en `DOUBLE` |
| `_agrupar` | Nombres `conteo`, `suma_<col>`, `promedio_<col>`, `minimo_<col>`, `maximo_<col>` (con `_2`, `_3` si se repiten). Suma y promedio exigen columna numérica. Con columnas de grupo termina con `GROUP BY` por posición y `ORDER BY ... ASC NULLS LAST` (orden estable para paginar); sin ellas, una sola fila |
| `columnas_de_union(p, izquierda, derecha)` | Valida la unión y devuelve las columnas del otro lado que se agregan, `(columna, nombre final)`. Los tipos deben ser iguales o ambos numéricos. Una columna de unión con el mismo nombre en los dos lados no se repite; las demás repetidas llevan `_2`, `_3` |
| `_unir` | `SELECT i.cols, d.cols AS final FROM <origen> AS i INNER JOIN|LEFT JOIN <aux> AS d ON i.col = d.col` |
| `sql_de(paso, origen, columnas, derecha=None)` | API del módulo: despacha por tipo de paso. Lanza `ParametroInvalido`. Un paso `sql` solo se envuelve (`sql_libre.envolver`): se valida al agregarlo |
| `_valor_texto(valor)` | Valor para una descripción (`verdadero`, `«texto»`, número en español) |
| `descripcion(paso)` | Frase en español del paso (por ejemplo «Filtrar: edad mayor que 30») |

### 3.12b `app/dominio/sql_libre.py` y `funciones_sql.py` (ADR 0007)

Funciones puras sobre el texto y el árbol de una consulta escrita a mano.

| Elemento | Qué hace |
|---|---|
| `FUNCIONES`, `OPERADORES`, `VENTANA` (`funciones_sql.py`) | Lo único que se puede llamar, por grupos |
| `limpiar`, `nombres_permitidos`, `envolver` | Texto de la consulta y texto final |
| `comprobar_sentencias` | Un solo `SELECT`; frase propia para `PIVOT` sin `IN` |
| `validar(nodo, permitidos, columnas)` | Recorre el árbol con una pila; cada nodo lleva los `WITH` visibles |
| `misma_consulta` | Lo ejecutado contiene exactamente lo validado |
| `columnas_nombradas(nodo)` | Textos del árbol, entre los que están las columnas que puede leer; `None` si puede leer columnas que no nombra |
| `comprobar_caracteres` | Caracteres de control; va antes de separar en símbolos |
| `sql_del_resultado` | `SELECT` que guarda el resultado, con nombres sin repetir (`_1`, `_2`) y tipos que la herramienta maneja |
| `traducir_error` | Frase para un error de DuckDB |

### 3.13 `app/dominio/script.py`

Arma el texto del script de Python que repite el viaje. Función pura: no lee archivos.

**Constantes**

| Nombre | Valor y uso |
|---|---|
| `VARIABLE_URL_BD` | `"TDS_URL_BD"`: variable de entorno de la que el script lee la URL de la base |
| `_MAX_COMENTARIO` | 200 caracteres por comentario |
| `_CORTES_SQL` | Regex que parte el SQL en líneas antes de `FROM`, `WHERE`, `GROUP BY`, `ORDER BY`, `INNER JOIN`, `LEFT JOIN`, `ON`, `UNION` |
| `_EXTENSIONES` | Extensiones que se quitan del nombre del script |
| `_LECTORES` | Lecturas de CSV, TSV, Parquet, JSON y JSONL; una prueba exige que sean iguales a las de `conectores/cargar.py` (el dominio no importa conectores) |
| `_AVISO_RUTAS` | Comentario sobre las rutas relativas |
| `_CON_CREAR_TABLA` | Formatos que necesitan la ayuda `crear_tabla` |
| `_AYUDA_CREAR_TABLA`, `_AYUDA_BASE_EN_ARCHIVO`, `_AYUDA_BD` | Funciones de Python que se copian dentro del script cuando hacen falta (`crear_tabla`, `citar`/`copiar_de_base`, `leer_tabla_de_bd`) |

**Clases**

| Clase | Campos |
|---|---|
| `FuenteArchivo` | `ruta`, `formato` (ya el real), `tabla` |
| `FuenteBD` | `esquema`, `tabla`, `limite` (`None`: toda la tabla) |
| `Fuente` | `FuenteArchivo` o `FuenteBD` |
| `PasoDeScript` | `info` (`InfoPaso`), `union` (`FuenteArchivo` o `None`), `columnas_derecha`, `sql` (paso SQL: el `SELECT` ejecutado) |
| `_Constantes` | Acumula las constantes del encabezado: `agregar(nombre, valor, explicacion)` devuelve el nombre |

**Funciones**

| Función | Qué hace |
|---|---|
| `_linea(texto)` | Texto de un comentario: una línea, solo imprimibles, máximo 200 caracteres |
| `_sentencia(llamada, sql, parametros=None)` | `llamada(...)` con el SQL partido en cadenas con `repr()`; concatenadas dan exactamente el SQL |
| `_carga_de_archivo(destino, fuente, sufijo, constantes)` | Líneas que crean la tabla `destino` desde el archivo, y los módulos que necesitan. Según formato: lectura directa (CSV, TSV, Parquet), `crear_tabla` (JSON, JSONL), pyarrow (Feather), `read_xlsx` con `INSTALL excel` (Excel) o `copiar_de_base` (SQLite, DuckDB). La ruta va como parámetro |
| `_carga_de_bd(destino, fuente, constantes)` | Línea `leer_tabla_de_bd(...)` con `ESQUEMA`, `TABLA`, `LIMITE_FILAS` como constantes |
| `_nombre_del_script(origen)` | `viaje_<nombre saneado>.py` |
| `_fuentes(origen_fuente, pasos)` | Origen más los archivos de las uniones |
| `generar(origen, fuente, pasos, hasta)` | Arma el script: encabezado, constantes, ayudas, origen, un `CREATE VIEW` por paso con `pasos.sql_de` (el mismo SQL de la herramienta; un paso SQL es un `CREATE TABLE` con el `SELECT` que se ejecutó, campo `PasoDeScript.sql`) y la escritura del resultado en `resultado_paso_N.csv` (o `resultado_origen.csv`). Lanza `ParametroInvalido` si un paso no se puede escribir; `ValueError` si falta el archivo de una unión. Con pasos SQL, el encabezado avisa cuántos son y en qué pasos, y la conexión no instala ni carga extensiones sola |
| `_requisitos(formatos, fuente)` | Texto de requisitos extra (`pyarrow`, `sqlalchemy`, acceso a internet para las extensiones de DuckDB) |

Por qué existe la conexión del script a la base solo por variable de entorno: la URL puede llevar la contraseña y el script se comparte. La URL de ejemplo del encabezado se escribe partida para no activar el hook de pre-commit (E-001).

### 3.14 `app/conectores/archivos.py`

Listado y resolución segura de rutas (ADR 0003).

| Función | Recibe | Devuelve y hace |
|---|---|---|
| `_es_absoluta(ruta)` | texto | `True` si es absoluta en Windows (`C:\`, `\\servidor\`, `C:x`, `\`) o POSIX (`/etc`) |
| `_tiene_glob(texto)` | texto | `True` si tiene `* ? [ ]` (`_GLOB`) |
| `_es_oculto_o_temporal(nombre)` | texto | `True` si empieza con `.` o `~$` |
| `_dentro(ruta, raiz)` | rutas | `True` si la ruta con enlaces resueltos queda dentro de la raíz; `False` ante `OSError` o `RuntimeError` |
| `listar(config)` | `Config` | `list[Archivo]`. Recorre cada carpeta con `os.walk(followlinks=False)`, poda carpetas ocultas y enlaces que salen, omite archivos ocultos, de extensión desconocida, fuera de la raíz o con comodines. Ordena por ruta relativa dentro de cada carpeta |
| `resolver(config, archivo_id)` | `Config` e id | `Path` real. Lanza `ParametroInvalido` (id mal formado, carpeta inexistente, ruta vacía o absoluta, segmentos vacíos, extensión no abrible), `RutaNoPermitida` (comodines, `:`, termina en punto o espacio, oculto, o sale de la carpeta) o `ArchivoNoEncontrado`. Trata `\` como `/` |

### 3.15 `app/conectores/cargar.py`

Único punto que conoce todos los formatos. Crea la tabla `datos` sin bloquear la conexión (la bloquea quien llama).

**Constantes**: `INTERVALO_CORTE = 0.2`; `FORMATOS` (extensión a `Formato`: `.csv`, `.tsv`, `.json`, `.jsonl`, `.ndjson` a `jsonl`, `.parquet`, `.feather` y `.arrow` a `feather`, `.xlsx`, `.sqlite`, `.sqlite3` y `.db` a `sqlite`, `.duckdb`); `_LECTORES` (lecturas con `?` para la ruta: `read_csv(?, auto_detect = true)`, TSV con `delim = '\t'`, `read_parquet(?)`, `read_json(?)`, `read_json(?, format = 'newline_delimited')`).

| Función | Qué hace |
|---|---|
| `formato_de(ruta)` | Formato por extensión; `ParametroInvalido` si no se puede abrir. Para `.db`, el formato definitivo lo decide la cabecera (`base_archivo.tipo_de_base`) |
| `no_se_pudo(ruta, motivo)` | `ArchivoInvalido` «No se pudo leer el archivo «nombre»: motivo». Solo el nombre, nunca la ruta del equipo |
| `tablas(ruta, config)` | Hojas de un Excel (`excel.hojas`) o tablas de SQLite o DuckDB (`base_archivo.tablas`); otro formato, `ParametroInvalido` |
| `cargar(con, ruta, tabla, config, corte=None, fraccion_memoria=1.0)` | Crea `datos` y devuelve la hoja o tabla abierta (o `None`). Valida que exista y no esté vacío. CSV, TSV y Parquet: `CREATE TABLE datos AS SELECT * FROM <lector>` con la ruta como parámetro. JSON y JSONL: `base_archivo.crear_datos`. Feather: `_cargar_feather`. Excel: `excel.cargar`. SQLite y DuckDB: `base_archivo.cargar`. Re-lanza `duckdb.InterruptException`; traduce `duckdb.Error` y `OSError` a `ArchivoInvalido`. `corte` y `fraccion_memoria` son para uniones |
| `columnas(ruta, tabla, config)` | Columnas y tipos que tendría el archivo, sin abrirlo, con tiempo máximo `segundos_columnas`. Formatos directos solo ejecutan `DESCRIBE` sobre una conexión desechable; Excel, una muestra (`excel.columnas`); SQLite y DuckDB, `base_archivo.columnas`. Si vence, `ParametroInvalido` con los segundos; archivo ilegible, `ArchivoInvalido`; sin columnas, `ArchivoInvalido` |
| `_cargar_feather(con, ruta)` | Lee con `pyarrow.feather.read_table(memory_map=True)`, registra la tabla de Arrow y llama a `crear_datos` |

### 3.16 `app/conectores/base_archivo.py`

SQLite y DuckDB como archivo, en solo lectura. Orden de seguridad (E-012): `ATTACH` en solo lectura; `SET enable_external_access = false` antes de leer datos (un `.duckdb` puede traer vistas o macros que leen otros archivos); listar solo tablas base con `duckdb_tables()`; las filas pasan por lotes de Arrow a `datos`; el archivo nunca se adjunta a la conexión de trabajo.

**Constantes**

| Nombre | Valor | Para qué |
|---|---|---|
| `_MOTIVO_BASE_INVALIDA`, `_MSG_SIN_EXTENSION` | frases | Errores |
| `_CABECERA_SQLITE` | `b"SQLite format 3\x00"` | Reconocer SQLite |
| `_DESECHABLES` | `Semaphore(1)` | Una sola conexión desechable a la vez (no reentrante, E-023) |
| `ESPERA_DESECHABLE` | 10,0 s | Espera máxima por esa conexión antes de responder `Ocupado` |
| `MSG_DESECHABLE_OCUPADA` | frase | «Hay otra lectura en curso; intente de nuevo en un momento.» |

| Función | Qué hace |
|---|---|
| `_carpeta_desechable(config)` | `<carpeta temporal>_desechable` |
| `limpiar_desechable(config)` | Borra esa carpeta (no si es carpeta permitida) |
| `desechable(config, corte=None, fraccion_memoria=1.0)` | Administrador de contexto: toma el semáforo (10 s o `Ocupado`), abre una conexión con su propia carpeta temporal, la registra en `corte` si se da, y al salir la cierra y limpia la carpeta |
| `tipo_de_base(ruta, formato)` | Para `.db`, lee 16 bytes: SQLite si empieza con la cabecera, DuckDB si los bytes 8 a 12 son `DUCK`; si no, `ArchivoInvalido` |
| `_adjuntar(con, ruta, formato)` | `LOAD sqlite` (si hace falta), `ATTACH ? AS fuente (READ_ONLY)` con la ruta como parámetro y `SET enable_external_access = false` |
| `_listar(con, ruta, formato)` | Diccionario nombre mostrado a `(esquema, tabla)`; `main` primero; omite `sqlite_*` en SQLite; una tabla de `main` con punto en el nombre lleva el esquema para no confundirse |
| `tablas(ruta, formato, config)` | Nombres de tablas; `ArchivoInvalido` si no hay |
| `cargar(con, ruta, formato, tabla, config, corte, fraccion_memoria)` | Adjunta, lista, valida que la tabla pedida esté en la lista (`ParametroInvalido` si no), arma `SELECT * FROM fuente.<esquema>.<tabla>` con `ident` y pasa un lector de Arrow a `crear_datos` en `con`. Devuelve el nombre de la tabla |
| `columnas(ruta, formato, tabla, config, corte)` | `DESCRIBE` de la tabla pedida, sin copiar filas |
| `_es_anidado(tipo)` | `True` para `STRUCT(`, `MAP(`, `UNION(` y listas (`...[]`) |
| `crear_datos(con, origen, parametros)` | `DESCRIBE` de `origen`; las columnas anidadas pasan a texto JSON (`to_json(col)::VARCHAR`) y una columna de solo nulos (tipo `"NULL"`) pasa a texto; ejecuta `CREATE TABLE datos AS SELECT ...`. `origen` es un nombre de tabla o función de tabla armada con constantes |

### 3.17 `app/conectores/excel.py`

Excel con detección de tipos propia (E-006). `read_xlsx` infiere los tipos con la primera fila de datos y falla si esa fila tiene celdas vacías; por eso la hoja se lee como texto y el tipo se decide con todos los valores. Excel guarda fechas y booleanos como números, así que las columnas numéricas se sondean con una lectura nativa.

**Constantes**

| Nombre | Valor | Para qué |
|---|---|---|
| `_ENTERO`, `_DECIMAL` | regex de DuckDB | Contar valores que parecen entero o decimal |
| `_PALABRAS_BOOLEANAS` | `true, false, verdadero, falso, sí, si, no` | Columna booleana por texto |
| `_PALABRAS_VERDADERO` | `true, verdadero, sí, si` | Valores verdaderos |
| `_ORIGEN_FECHAS_EXCEL` | `1899-12-30` | Origen de los números de serie de Excel |
| `_MAX_SONDEOS` | 4 | Filas distintas que se sondean como máximo |
| `FILAS_MUESTRA` | 10.000 | Filas con las que `columnas` decide tipos sin abrir el archivo (E-030: `LIMIT` corta la lectura; `range` no) |
| `_BLOQUE` | 1 MiB | Tamaño de lectura al medir el zip |

| Función o clase | Qué hace |
|---|---|
| `_demasiado_grande(total, max)` | `ArchivoInvalido` con los MB |
| `_comprobar_tamano(ruta, max_descomprimido, corte=None)` | Suma el tamaño declarado en el zip y luego cuenta los bytes descomprimidos por bloques, cortando al pasar el tope (protege de zip bombs y de tamaños falsos). Con `corte`, llama a `corte.comprobar()` entre bloques. Un zip inválido da `ArchivoInvalido` |
| `hojas(ruta, max_descomprimido, corte=None)` | Nombres de hojas con python-calamine, después de `_comprobar_tamano` |
| `_Columna` | Conteos de una columna leída como texto: `n`, `enteros`, `decimales`, `fechas` (convierten a fecha), `marcas` (convierten a marca de tiempo), `booleanos` (palabras), `binarios` (`0` o `1`) y `primera_fila` |
| `_estadisticas(con, nombres)` | Una consulta sobre la tabla `crudo` con los conteos de cada columna |
| `_letra(indice)` | Letra de columna de Excel (0 es A, 26 es AA) |
| `_sondear(con, ruta, hoja, nombres, columnas)` | Para columnas numéricas, lee la primera fila no vacía con el tipo nativo de `read_xlsx` y decide si es `fecha` o `booleano` (comparando con el texto cargado); máximo `_MAX_SONDEOS` filas |
| `_texto(v)` | Texto con vacíos como nulo |
| `_expresion(nombre, c, marca)` | Expresión SQL del tipo final. Orden: sin valores es texto; todos decimales: booleano si `marca == "booleano"`, fecha o marca de tiempo si `marca == "fecha"` (suma sobre `1899-12-30`), entero si todos son enteros, decimal; todos convierten a fecha o marca: `DATE` o `TIMESTAMP`; todos son palabras booleanas: booleano; si no, texto |
| `_preparar(con, ruta, hoja, max, corte)` | Comprueba el archivo, elige la hoja (la primera por defecto; `ArchivoInvalido` si no existe) y ejecuta `LOAD excel` |
| `_hoja_danada(ruta, hoja)` | `ArchivoInvalido` de hoja vacía o dañada |
| `_expresiones(columnas, marcas)` | Lista de `expresión AS "col"` |
| `cargar(con, ruta, hoja, max, corte=None)` | Crea la tabla temporal `crudo` con `all_varchar = true`, calcula estadísticas, sondea y crea `datos`; borra `crudo`. Devuelve la hoja |
| `_marcas_nativas(con, ruta, hoja, columnas)` | Alternativa barata a `_sondear` para `columnas`: usa el tipo que DuckDB lee en la primera fila |
| `columnas(con, ruta, hoja, max, corte=None)` | Como `cargar`, pero con `LIMIT 10000` y solo devuelve `(nombre, tipo DuckDB)` de lo que tendría `datos` |

Límites conscientes (fijados con pruebas en `test_excel.py`): fecha o booleano se decide mirando solo la primera celda no vacía; se sondean como máximo 4 filas distintas; una columna con solo «no», «sí» o «si» es booleana.

### 3.18 `app/conectores/bd.py`

Bases en servidores (ADR 0004). Los errores del driver nunca salen tal cual (E-017).

**Constantes**

| Nombre | Valor | Para qué |
|---|---|---|
| `SEGUNDOS_CONEXION` | 10 | Espera máxima para conectar, en todos los motores |
| `FILAS_POR_LOTE` | 50.000 | Filas por parte al copiar (`yield_per` y `partitions`) |
| `_DRIVERS` | `postgresql+psycopg`, `mysql+pymysql`, `mssql+pymssql` | Driver de cada motor |
| `_SISTEMA_POSTGRESQL`, `_TEMPORALES_POSTGRESQL`, `_SISTEMA_SQLSERVER` | conjuntos y regex | Esquemas del sistema que no se listan (por motor, en minúsculas) |
| `MSG_NO_CONECTO`, `MSG_NO_LISTA`, `MSG_NO_LEYO`, `MSG_SQLSERVER_SIN_VERIFICAR`, `MSG_SQLSERVER_IPV6`, `MSG_SIN_CERTIFICADOS`, `AVISO_PUEDE_ESCRIBIR` | frases | Errores y aviso |
| `_TLS_POSTGRESQL` | `sin_verificar` a `sslmode=require`; `sin_cifrado` a `sslmode=prefer` | Modos de TLS de PostgreSQL |
| `_LOCK_CERTIFICADOS` | `Lock` | Un hilo escribe el PEM de certificados |
| `_PUEDE_ESCRIBIR_SQLSERVER` | consulta | `sysadmin`, `db_owner`, `db_datawriter` o permiso `INSERT`/`UPDATE`/`DELETE` |
| `_TIPO_ARROW`, `_CONVERSORES`, `_TIPOS_DIRECTOS` | diccionarios | Clase de columna (`int, float, bool, date, ts, str`) a tipo de Arrow, a conversor y a tipos de Python que Arrow toma sin convertir |

| Función | Qué hace |
|---|---|
| `mensaje_tiempo_agotado(segundos)` | Frase del tiempo máximo con la variable `TDS_SEGUNDOS_CONSULTA_BD` |
| `_es_tiempo_agotado(error)` | Reconoce por tipo y código del driver (psycopg `QueryCanceled`; PyMySQL 3024, 1969 o 2013 con «timed out»; pymssql 20003) que venció el tiempo. Nunca muestra el texto del driver. Importa los drivers aquí para no cargarlos si no se usan |
| `_sin_filtrar(mensaje, accion, mensaje_tiempo=None)` | Ejecuta `accion`; deja pasar `ErrorUsuario`; cualquier otra excepción se captura con una bandera y se lanza `ConexionFallida` con frase fija **fuera** del `except` (E-017: así `__context__` y `__cause__` quedan vacíos) |
| `es_local(servidor)` | `True` para `localhost` o una dirección de loopback (incluida IPv4 mapeada en IPv6) |
| `validar_cifrado(conexion)` | Rechaza SQL Server con `:` en el servidor (IPv6) y SQL Server `verificado` en un servidor remoto (FreeTDS no verifica el certificado). `ParametroInvalido` |
| `certificados_sistema(config)` | Exporta los certificados raíz del almacén de Windows (por `ssl.create_default_context().get_ca_certs`) a `datos/.tds/certificados_sistema.pem` con escritura atómica y devuelve su ruta; si Python no los lista, devuelve `"system"`. Es necesario porque libpq con `system` lee un archivo de OpenSSL que en Windows no existe (E-020) |
| `_tls_mysql(cifrado)` | `ssl_disabled=True` o un contexto propio de `ssl` (con `sin_verificar`, sin comprobar certificado ni nombre). Contexto propio porque PyMySQL con `ssl_verify_cert` y sin `ssl_ca` no comprueba el nombre (E-020) |
| `parametros_motor(conexion, contrasena, config)` | `(URL, connect_args)`. PostgreSQL: `connect_timeout`, `options` con `default_transaction_read_only=on` y `statement_timeout`. MySQL: `connect_timeout`, `read_timeout`, `init_command = SET SESSION TRANSACTION READ ONLY`. SQL Server: `login_timeout` y `timeout`. Cifrado solo si el servidor es remoto |
| `crear_motor(conexion, contrasena, config)` | `create_engine(..., poolclass=NullPool)`: cada operación abre su conexión y se desecha el motor |
| `_puede_escribir(conexion)` | Solo SQL Server; `False` ante cualquier error (es solo un aviso) |
| `probar(motor)` | `SELECT 1`, averigua escritura y hace rollback. Devuelve `True` si el usuario puede escribir |
| `_es_esquema_de_sistema`, `_esquemas(inspector)` | Filtro de esquemas. En MySQL el «esquema» es la base: solo la de la conexión |
| `listar_tablas(motor)` | `list[TablaBD]` ordenada: tablas y vistas (en PostgreSQL, también materializadas) |
| `ResultadoCopia` | `filas`, `hay_mas`, `binarias`, `renombradas`, `puede_escribir` |
| `_es_binario(tipo)`, `_clase(tipo)` | Clasifica el tipo de SQLAlchemy: `binario` (no se copia), `bool`, `int`, `float`, `ts`, `date` o `str` |
| `_a_texto`, `_a_fecha`, `_a_ts` | Conversores (`dict` y `list` a JSON; fecha con hora a fecha; con zona horaria a UTC sin zona) |
| `_a_arrow(filas, clases, nombres)` | Lote de filas a `pyarrow.Table` con esquema fijo; si todos los valores de una columna ya son del tipo de Python esperado, los entrega directo (la conversión valor por valor era ~30 % del tiempo) |
| `_a_arrow_o_none` | Igual, pero devuelve `None` si un valor no coincide con el tipo |
| `copiar_tabla(motor, esquema, tabla, limite, con, segundos_consulta=None)` | Ver 2.4. Crea `datos` vacía con el esquema fijo (existe aunque la tabla no tenga filas), toma `limite + 1` filas con `stream_results`, agrega cada parte con `INSERT INTO datos SELECT * FROM lote_bd`. Un valor que no coincide con su columna da `ArchivoInvalido`. Si falla a medias, `datos` queda incompleta y quien llama cierra `con` |
| `_ejecutar(con, sql, lote)` | Registra el lote como `lote_bd`, ejecuta y lo quita |

### 3.19 `app/servicios/formato.py`

`miles(n)`: entero con punto de miles desde 5 cifras (`2500`, `10.000`, `1.000.000`), igual que `Intl.NumberFormat('es')`.

### 3.20 `app/servicios/conexiones.py`

`GestorConexiones`: guarda, lista, prueba y borra conexiones; seguro entre hilos.

**Constantes y tipos**: `SERVICIO_KEYRING = "tool-data-science"`; `MAX_OPERACIONES_BD = 4` (pruebas y listados simultáneos); `MSG_SIN_ALMACEN`, `MSG_OCUPADO`, `MSG_ARCHIVO_DANADO`; `FabricaMotor` (tipo del creador de motores, reemplazable solo en pruebas); `Carga` (función que recibe la conexión de DuckDB y devuelve `(nombre de tabla, nota)`).

`CargaBD` (dataclass): `nombre` (de la conexión), `tabla` (`esquema.tabla`), `cargar`, `fuente` (`FuenteBD`) y `descartar` (desecha el motor si la carga no llegó a correr; se puede llamar más de una vez).

| Método | Qué hace |
|---|---|
| `__init__(config, crear_motor=bd.crear_motor)` | Crea `_lock` y `_cupo` (`BoundedSemaphore(4)`) |
| `_con_cupo()` | Toma un cupo sin esperar; `Ocupado` si no hay |
| `_leer()` | Lee el JSON; un archivo anterior sin `cifrado` se lee como `verificado`. Si está dañado, `ErrorUsuario(MSG_ARCHIVO_DANADO)` (lanzado fuera del `except`, S-4) |
| `_escribir(conexiones)` | Archivo temporal en la misma carpeta y `replace`; excluye `tiene_contrasena` |
| `_contrasena(id)` | Lee de keyring; `ErrorUsuario(MSG_SIN_ALMACEN)` si falla |
| `_con_contrasena(c)` | `tiene_contrasena` según keyring (si keyring falla, `False`) |
| `listar()` | Conexiones con `tiene_contrasena` |
| `crear(nueva)` | Ver 2.4. Si no se puede escribir el archivo, borra la contraseña recién guardada |
| `_guardar_contrasena`, `_borrar_contrasena` | Envoltorios de keyring |
| `borrar(id)` | `ArchivoNoEncontrado` si no existe; borra primero la contraseña y después el registro (así un corte deja una conexión sin contraseña, no un secreto huérfano) |
| `_buscar(id)` | La conexión o `ArchivoNoEncontrado` |
| `probar(nueva)` | Conexión con id `"prueba"`, con cupo; `bd.probar`; devuelve `Mensaje("Conexión correcta.", aviso)`; siempre `motor.dispose()` |
| `_motor(conexion)` | `crear_motor` con la contraseña de keyring |
| `_listar(conexion)` | Con cupo, motor y lista de tablas; si falla, desecha el motor |
| `tablas(id)` | Lista de tablas |
| `preparar_carga(pedido)` | Ver 2.4 |

### 3.21 `app/servicios/pasos.py`

Apoyo de los pasos (ADR 0005).

| Elemento | Qué hace |
|---|---|
| `MSG_UNION_MULTIPLICA` | «La unión multiplica las filas: revise las columnas de unión.» |
| `crear_sql(...)`, `_validar_sql`, `_exportar_entrada`, `_cargar_resultado`, `limpiar_sql`, `MAX_COLUMNAS_SQL` = 1000, `MAX_CARACTERES_CELDA` = 1.000.000 | Paso SQL (ver 2.6b) |
| `describir(cursor, relacion)` | `DESCRIBE` de una tabla o vista como `list[Columna]` |
| `contar(cursor, relacion)` | `SELECT count(*)` |
| `comprobar_union(cursor, sql, maximo)` | Cuenta con `LIMIT maximo + 1` sin calcular la unión entera; si pasa de `maximo`, `ParametroInvalido(MSG_UNION_MULTIPLICA)` |
| `_carpeta_union(config)`, `limpiar_union(config)` | `<carpeta temporal>_union` y su limpieza |
| `copiar_archivo(config, con, ruta, paso, columnas_izquierda, destino, construccion=None)` | Ver 2.7. Un `pyarrow.ArrowException` se traduce a `ArchivoInvalido`, salvo que el paso se haya cortado (llama a `construccion.comprobar()` primero) |

### 3.22 `app/servicios/dataset.py`

`GestorDataset`: archivo abierto (uno a la vez) sobre DuckDB. Es el módulo más grande; concentra la concurrencia.

**Constantes**

| Nombre | Valor | Para qué |
|---|---|---|
| `ESPERA_MAXIMA_CIERRE` | 30,0 s | Espera máxima a que terminen las consultas cortadas |
| `INTERVALO_INTERRUPCION` | 0,2 s | Cada cuánto se repite una interrupción |
| `MSG_PASO_CORTADO`, `MSG_PASO_CORTADO_AL_QUITAR`, `MSG_QUITANDO`, `MSG_QUITAR_FALLO`, `MSG_PASO_FALLO`, `MSG_SIN_MEMORIA`, `MSG_SIN_DISCO`, `MSG_CALCULO_FALLO` | frases | Mensajes de corte y de fallos |

**Funciones y clases auxiliares**: `_mensaje_de_fallo(error, generico)` (memoria, disco o frase genérica; nunca el texto de DuckDB); `_Registro` (dataclass congelada: `info`, `esquema`, `vista`, `aux`, `derecha`); `_Cortada(SinDataset)`; `_cortada(archivo_cambio=True)`.

**Estado del gestor**

| Atributo | Para qué |
|---|---|
| `_lock_abrir` | Candado exclusivo de abrir, cerrar y agregar o quitar pasos |
| `_estado` | `Condition` que protege los campos; secciones críticas muy cortas |
| `_con`, `_info`, `_fuente` | Conexión, información y origen de lo abierto |
| `_generacion` | Cambia en cada apertura o cierre; detecta consultas viejas |
| `_cursores` | Cursor (o escritor) en curso a número de paso que consulta |
| `_pasos` | Lista de `_Registro` |
| `_quitando` | Primer paso que se está quitando (o `None`) |
| `_corte_del_paso` | `Corte` del paso en creación |
| `_perfiles`, `_perfiles_futuros` | Perfil por número de paso y `Future` del que se está calculando |

**Métodos**

| Método | Qué hace |
|---|---|
| `__init__` | Vacía las cuatro carpetas temporales |
| `abrir(ruta, tabla)` | Ver 2.3 |
| `abrir_bd(nombre, tabla, cargar_bd, fuente=None)` | Ver 2.4 |
| `_exclusivo_cortando_el_paso(motivo)` | Toma `_lock_abrir` con espera de 0,2 s repetida y cancela el `Corte` del paso en creación |
| `_abrir(...)` | Cierra, abre, carga, valida, bloquea y guarda |
| `cerrar()`, `_cerrar()` | Ver 2.11 |
| `_cortar_cursores(desde)` | Ver 2.10; devuelve si terminaron |
| `_resolver(paso)` | `(indice, InfoDataset, relación)`; errores de paso inexistente y 409 de «se está quitando» |
| `_consulta(paso, registro, limitar, escritor, cancelado)` | Ver 2.5. Si se pasa `registro`, exige que siga siendo ese (evita entregar el resultado de un paso nuevo con el mismo número). Un `duckdb.Error` se traduce a `ArchivoInvalido` con una frase (`MSG_CALCULO_FALLO` en un paso, `MSG_ORIGEN_FALLO` en el origen), sin el texto de DuckDB. Con `cancelado` activado por otro hilo, lanza `Cancelada` |
| `info()` | `InfoDataset` o `SinDataset` |
| `filas(desde, cantidad, orden, direccion, paso, cancelado)` | Ver 2.5 |
| `_desempate(relacion, info)` | `rowid ASC` en `datos`; todas las columnas en una vista |
| `_orden_por_defecto(relacion, info)` | `ORDER BY` sin orden elegido (ver 2.5) |
| `_hay_union_hasta(relacion)` | `True` si el paso o uno anterior es una unión |
| `exportar(formato, paso)`, `_exportar(...)` | Ver 2.8 |
| `perfil(paso, cancelado)`, `_esperar_perfil`, `_calcular_perfil` | Ver 2.5 |
| `grafico(tipo, x, y, agregacion, paso, cancelado)` | Ver 2.5 |
| `viaje()`, `_viaje()` | `Viaje(origen, pasos)` |
| `apertura()` | (generación, origen) de lo abierto, leídos juntos |
| `receta()` | Origen y pasos de lo abierto, para guardar la sesión |
| `agregar_paso(paso, generacion=None, cancelado=None)` | Ver 2.6. Con `generacion`, rechaza el paso si lo abierto cambió (reabrir una sesión). Con `cancelado` activado antes de guardarlo, no deja nada y lanza `Cancelada` |
| `_traducir_fallo(error, construccion)` | Cortado: `SinDataset`; tiempo agotado solo si el error es una interrupción (E-031); `duckdb.Error`: `ParametroInvalido` con frase de memoria, disco o `MSG_PASO_FALLO` |
| `_crear_paso(...)` | Ver 2.6 |
| `_nota_conversion(cursor, paso, relacion, columnas)` | Nota «1 valor no se pudo convertir y quedó vacío.» o «N valores...» |
| `_borrar_relaciones(con, vista, aux)` | `DROP VIEW` y `DROP TABLE` ignorando errores |
| `script(paso)`, `_paso_de_script`, `_fuente_real`, `_ruta_relativa` | Ver 2.9 |
| `deshacer_paso()`, `quitar_pasos()`, `_quitar_desde(solo_ultimo)` | Ver 2.6 |

### 3.23 `app/servicios/perfil.py`

Perfil de columnas con unas pocas consultas por lotes (R-1: 300 columnas × 200 filas pasó de fallar por memoria a 0,39 s).

**Constantes**

| Nombre | Valor | Para qué |
|---|---|---|
| `TRAMOS` | 30 | Tramos de un histograma (31 bordes) |
| `TOP_FRECUENTES` | 10 | Valores más frecuentes por columna |
| `UMBRAL_APROXIMADO` | 1.000.000 | Con más filas, únicos y frecuentes de texto usan métodos aproximados (`approx_count_distinct`, `approx_top_k`); sus conteos se calculan exactos |
| `LOTE_AGREGADOS` | 100 | Columnas por consulta de agregados |
| `LOTE_DETALLE` | 50 | Columnas por consulta de únicos, histogramas y frecuentes |
| `CELDAS_UNPIVOT` | 3.000.000 | Hasta esas celdas (filas × columnas) se usa `UNPIVOT` en una consulta (unas 5 veces más rápido en tablas chicas); con más, una rama de `UNION ALL` por columna (reparte entre hilos; unas 5 veces más rápido en las grandes) |

| Función | Qué hace |
|---|---|
| `numerico(columna)` | Expresión SQL de la columna como `DOUBLE`; infinitos y NaN pasan a nulo. La usa también `grafico.py` |
| `bordes(minimo, maximo)` | 31 bordes de igual ancho (regla de `numpy.histogram`); sin datos, de 0 a 1; si todos son iguales, abre medio punto a cada lado |
| `_sql_histograma(expresion, p, rel)` | Consulta `(i, n)` con conteos por tramo; el índice se estima con aritmética y se corrige contra los bordes para que un valor justo en un borde caiga igual que en numpy. Usa los parámetros `$p`, `$p+1` y `$p+2` |
| `_parametros_histograma`, `_armar_histograma`, `histograma(con, expresion, minimo, maximo, relacion)` | Parámetros, armado del modelo y cálculo de un histograma |
| `_lotes(lista, tamano)` | Parte una lista en trozos |
| `_agregados(...)` | Total de filas y, por columna, nulos, únicos, mínimo, máximo y media (una consulta por lote de 100 columnas); los únicos van aparte |
| `_unicos(...)` | `UNPIVOT` agrupado por tipo de DuckDB (tablas chicas, no aproximado) o `UNION ALL` por lote |
| `_histogramas(...)` | Histograma de columnas numéricas con `UNPIVOT` o `UNION ALL` |
| `_frecuentes(...)` | 10 más frecuentes de columnas de texto y booleanas, agrupadas por tipo de DuckDB; ordenados por conteo descendente y valor |
| `perfilar(con, info, relacion="datos")` | Arma `Perfil`. `unicos_aproximado` es `filas > UMBRAL_APROXIMADO`; `frecuentes_aproximado` además exige tipo texto |

### 3.24 `app/servicios/grafico.py`

Datos ya agregados para gráficos.

**Constantes**: `MAX_CATEGORIAS = 50`; `MAX_PUNTOS_LINEA = 2000`; `MAX_PUNTOS_DISPERSION = 10_000`; `SEMILLA_MUESTRA = 42`; `_NUMERICOS`.

| Función | Qué hace |
|---|---|
| `_columna(info, nombre, rol)` | Busca la columna; `ParametroInvalido` si no existe |
| `_y_numerica(info, y, agregacion)` | Exige `y` numérica con suma o promedio |
| `_valor_agregado(agregacion, y)` | `count(*)`, `sum(y)` o `avg(y)` |
| `_puntos(filas)` | Normaliza a pares de `Valor` |
| `_barras` | Excluye nulos de x; ordena por valor descendente; pide `MAX_CATEGORIAS + 1` para saber si recortó y escribe la nota «Se muestran las 50 categorías con mayor valor.» |
| `_lineas` | x debe ser fecha o número. Si hay más de 2000 valores distintos: fechas se agrupan por mes; números, en 2000 tramos (con parámetros). Con la nota correspondiente |
| `_dispersion` | Pares no nulos; con más de 10.000, `USING SAMPLE reservoir(10000 ROWS) REPEATABLE (42)` aplicado después de filtrar (E-005) y nota |
| `_histograma` | Mínimo y máximo, y `perfil.histograma` |
| `graficar(con, info, tipo, x, y, agregacion, relacion="datos")` | Valida columnas y combinaciones (dispersión: dos numéricas; histograma: una numérica; con `conteo`, `y` se ignora) y llama al tipo pedido |

### 3.25 `app/servicios/exportar.py`

Escritura de un paso a CSV, Parquet o Excel (ver 2.8).

**Constantes**

| Nombre | Valor | Para qué |
|---|---|---|
| `MSG_OCUPADO`, `MSG_SIN_EXTENSION`, `MSG_FALLO` | frases | Errores |
| `TIPOS` | `csv` a `text/csv`, `parquet` a `application/vnd.apache.parquet`, `xlsx` a `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` | Tipo de contenido |
| `_OPCIONES` | `FORMAT csv, HEADER true`; `FORMAT parquet`; `FORMAT xlsx, HEADER true` | Opciones del `COPY` (constantes del módulo) |
| `_APOSTROFO`, `_INICIOS_PELIGROSOS`, `_CARACTERES_PELIGROSOS` | `'`, `=+-@`, tabulación, retorno | Neutralizar fórmulas en CSV |
| `_CUPO` | `Semaphore(1)` | Una exportación a la vez |
| `SEGUNDOS_ESPERA_CUPO` | 2,0 | Lo que espera un pedido el cupo antes de responder `Ocupado` |
| `SEGUNDOS_MAX_ENVIO` | 600,0 | Después de este tiempo se borra el archivo y se libera el cupo |
| `MINUTOS_RESTO` | 15 | Una carpeta `exportar_*` más vieja es resto de un proceso muerto |
| `_PREFIJO_SALIDA` | `"exportar_"` | Prefijo de la carpeta única |

| Elemento | Qué hace |
|---|---|
| `ArchivoExportado` | Dataclass: `ruta`, `carpeta`, `nombre`, `tipo`, y campos privados (`_candado`, `_terminado`, `_temporizador`). `vigilar()` arma un `Timer` que llama a `terminar`; `terminar()` es idempotente: cancela el temporizador, libera el cupo una sola vez y borra la carpeta |
| `mensaje_excel()` | Frase del tope de filas de Excel |
| `comprobar_filas(formato, filas)` | `ArchivoInvalido` si Excel y `filas > MAX_FILAS_EXCEL` |
| `tomar_cupo()` / `liberar_cupo()` | Toma esperando hasta `SEGUNDOS_ESPERA_CUPO`, con un solo pedido en espera (`_ESPERA`); si no, `Ocupado` / libera |
| `carpeta_exportar(config)`, `limpiar_exportar(config)` | `<carpeta temporal>_exportar` y su limpieza (no si es carpeta permitida) |
| `_borrar_viejas(carpeta)` | Borra `exportar_*` de más de 15 minutos |
| `reservar_salida(config)` | Crea la carpeta única con `tempfile.mkdtemp` |
| `borrar_salida(salida)` | `rmtree` ignorando errores |
| `abrir_escritor(config, salida, formato)` | Ver 2.8, paso 4. Si falla, cierra la conexión |
| `escribir(escritor, lector, formato, salida)` | Registra el lector como `lote`, arma `COPY (SELECT <selección> FROM lote) TO ? (<opciones>)` con la ruta como parámetro y devuelve `salida/datos.<formato>` |
| `_es_texto(tipo)` | `True` para string, large_string y diccionario de texto (ENUM) |
| `_seleccion_csv(esquema)` | Columnas del `SELECT` del CSV: nombres con `ident`; el encabezado que empieza con un carácter peligroso lleva `'`; encabezados repetidos se numeran (`_2`); en columnas de texto, `CASE WHEN left(col, 1) IN (...) THEN '''' \|\| col ELSE col END` |
| `nombre_descarga(nombre, tabla, paso, formato)` | `<archivo>[_<tabla>]_paso<N>.<formato>`, saneado |

### 3.25b `app/servicios/sesiones.py`

Sesiones guardadas (ADR 0006). `Config.carpeta_sesiones` = `<primera carpeta permitida>/.tds/sesiones`.

| Elemento | Qué hace |
|---|---|
| `MSG_NO_EXISTE`, `MSG_DANADA`, `SIN_CONEXION` | Frases de error y de la lista |
| `MAX_SESIONES` = 500, `MAX_BYTES_SESIONES` = 50 MB | Topes de cantidad y de espacio de todas las sesiones (`ParametroInvalido` con una frase) |
| `aviso_de_pasos(aplicados, total, descripcion, motivo)` | Frase del paso que no se pudo aplicar, con singular y plural |
| `_mismo_origen(abierto, guardado)` | Lo abierto corresponde al origen de la sesión |
| `_ID` | Expresión `[0-9a-f]{1,64}`: `_ruta` solo arma rutas con un id hexadecimal, así que un id no puede salir de la carpeta |
| `GestorSesiones(config, dataset, conexiones)` | Tiene `_lock` (escrituras y borrados), `_lock_abrir` (una reapertura a la vez) y `_resumenes` (lo leído, por id, con fecha de cambio y tamaño). Al crearse borra los `*.tmp` de escrituras cortadas |
| `_leer(ruta)` / `_leer_o_error(id)` | Validan el archivo con `ContenidoSesion`; el segundo lanza `ArchivoNoEncontrado` (no existe) o `ArchivoInvalido` (dañado, sin mostrar su contenido) |
| `_escribir(id, contenido)` | Escritura atómica con `tempfile.mkstemp` en la misma carpeta y `replace`; LF; limpia el temporal si falla |
| `_resumen(...)` | Arma `Sesion.origen` (archivo y hoja, o conexión y `esquema.tabla`) |
| `listar()` / `_leer_con_memoria(ruta)` | Recorre `*.json` con nombre hexadecimal, relee solo los que cambiaron, omite los dañados y ordena por `actualizada` descendente |
| `guardar(nombre)` | `GestorDataset.receta()` + id nuevo. Sin archivo abierto: `SinDataset` |
| `renombrar`, `borrar` | Reescriben o borran el archivo; inexistente: `ArchivoNoEncontrado` |
| `exportar(id)` | Contenido y `<nombre saneado>.sesion.json` |
| `importar(contenido)` | Guarda con id nuevo, `actualizada` = ahora (conserva `creada`) e `importada = true` |
| `abrir(id)` / `_abrir_origen` / `_con_aviso` / `_marcar_revisada` | Abre el origen, comprueba con `GestorDataset.apertura()` que lo abierto es ese origen y aplica los pasos con `agregar_paso(paso, generacion=…)` (atómico frente a otra apertura); un error inesperado cierra lo abierto; al terminar quita la marca `importada` |

### 3.26 `app/api/`

Las rutas no tienen lógica. Todas devuelven JSON salvo `exportar`. Cada módulo define `ERRORES` con `respuestas_error(...)` para documentar los códigos en el OpenAPI.

| Método y ruta | Función | Llama a |
|---|---|---|
| `GET /api/archivos` | `archivos.listar` | `conectores.archivos.listar` |
| `GET /api/archivos/tablas?id=` | `archivos.tablas` | `cargar.tablas(archivos.resolver(...))` |
| `GET /api/archivos/columnas?id=&tabla=` | `archivos.columnas` | `cargar.columnas` |
| `POST /api/dataset` | `dataset.abrir` | `archivos.resolver` y `GestorDataset.abrir` |
| `POST /api/dataset/bd` | `dataset.abrir_bd` | `GestorConexiones.preparar_carga` y `GestorDataset.abrir_bd` |
| `GET /api/dataset` | `dataset.actual` | `GestorDataset.info` |
| `GET /api/dataset/filas` (`desde`, `cantidad` 1 a 500, `orden`, `direccion`, `paso`) | `dataset.filas` | `GestorDataset.filas` |
| `GET /api/dataset/perfil` (`paso`) | `dataset.perfil` | `GestorDataset.perfil` |
| `GET /api/dataset/grafico` (`tipo`, `x`, `y`, `agregacion`, `paso`) | `dataset.grafico` | `GestorDataset.grafico` |
| `GET /api/conexiones` | `conexiones.listar` | `GestorConexiones.listar` |
| `POST /api/conexiones` (201) | `conexiones.crear` | `GestorConexiones.crear` |
| `POST /api/conexiones/probar` | `conexiones.probar` | `GestorConexiones.probar` |
| `DELETE /api/conexiones/{id}` (204) | `conexiones.borrar` | `GestorConexiones.borrar` |
| `GET /api/conexiones/{id}/tablas` | `conexiones.tablas` | `GestorConexiones.tablas` |
| `GET /api/pasos` | `pasos.viaje` | `GestorDataset.viaje` |
| `POST /api/pasos` | `pasos.agregar` (`async`) | `GestorDataset.agregar_paso` en un hilo (`correr_cancelable`), cancelado si el navegador corta |
| `DELETE /api/pasos/ultimo` | `pasos.deshacer` | `GestorDataset.deshacer_paso` |
| `DELETE /api/pasos` | `pasos.quitar_todos` | `GestorDataset.quitar_pasos` |
| `GET /api/pasos/script` (`paso`) | `pasos.script` | `GestorDataset.script` |
| `GET /api/exportar` (`formato`, `paso`) | `exportar.exportar` (`async`) | `GestorDataset.exportar` en un hilo (`correr_cancelable`), cancelado si el navegador corta; responde `FileResponse` con `BackgroundTask(archivo.terminar)` |
| `GET /api/sesiones`, `POST /api/sesiones` (201) | `sesiones.listar`, `sesiones.guardar` | `GestorSesiones.listar`, `guardar` |
| `PATCH /api/sesiones/{id}`, `DELETE /api/sesiones/{id}` (204) | `sesiones.renombrar`, `sesiones.borrar` | `GestorSesiones.renombrar`, `borrar` |
| `GET /api/sesiones/{id}/archivo` | `sesiones.exportar` | `GestorSesiones.exportar`; `Content-Disposition` con `<nombre>.sesion.json` |
| `POST /api/sesiones/importar` (201) | `sesiones.importar` (`async`) | Lee el cuerpo por partes con tope de 1 MB y valida con `ContenidoSesion`; llama a `GestorSesiones.importar` |
| `POST /api/sesiones/{id}/abrir` | `sesiones.abrir` | `GestorSesiones.abrir` |
| `GET /` y `/assets/*` | en `main.py` | `index.html` con el token y archivos estáticos |

Constantes de las rutas: `PASO` (parámetro `paso` con `ge=0` y `le=MAX_PASOS`) y `ID` (id de conexión de 1 a 64 caracteres) en `dataset.py` y `conexiones.py`; `TIPOS_DE_ARCHIVO` en `exportar.py` (documenta los tres tipos de contenido en el OpenAPI). Los helpers `_config`, `_gestor` leen de `request.app.state`.

---

## 4. Pruebas

Ubicación: `backend/tests/`. Cantidad recolectada el 2026-12-23: **1672 pruebas**. En Windows sin Docker, `uv run pytest` da 1561 que pasan y 111 que se saltan: las 99 con el marcador `bd` (necesitan las bases de Docker, `scripts/bd_pruebas.py pruebas`) y las que solo corren en otro sistema.

### Organización

- Las pruebas unitarias y de API usan datos ficticios creados en cada prueba (`datos.py`) dentro de `tmp_path`. Ninguna toca `datos/` real.
- Las pruebas de API usan `TestClient` con el token y `Origin` correctos; comparan resultados de DuckDB contra cálculos en Python puro o numpy.
- `integracion_bd/` usa PostgreSQL, MariaDB y SQL Server reales en contenedores (`docker/compose.bd-pruebas.yml`).

### Fixtures y ayudas compartidas

| Elemento | Dónde | Qué hace |
|---|---|---|
| `KeyringMemoria` y `keyring_memoria` (autouse) | `conftest.py` | Almacén de credenciales en un diccionario, instalado con `keyring.set_keyring` en cada prueba y restaurado al terminar: ninguna toca el almacén de Windows |
| `carpeta_datos`, `dist_falso`, `config_prueba`, `cliente` | `conftest.py` | Carpeta de datos y `dist` falso en `tmp_path`; `Config` con token `token-de-prueba-ficticio` y puerto 8765; `TestClient` con `Host` válido y sin token |
| `TOKEN_PRUEBA`, `PUERTO_PRUEBA`, `BASE_URL`, `ORIGEN_PROPIO` | `conftest.py` | Constantes |
| `hacer_config(base)` | `datos.py` | `Config` con carpeta de datos y temporal propias |
| `tabla_ficticia(filas, semilla)` | `datos.py` | Tabla con enteros, decimales, texto, fechas y booleanos, con nulos, y una columna `lote` cuyos valores caen justo en bordes del histograma |
| `escribir_csv`, `escribir_tsv`, `escribir_json`, `escribir_jsonl`, `escribir_parquet`, `escribir_feather`, `escribir_duckdb`, `escribir_sqlite`, `escribir_xlsx`, `xlsx_con_filas` | `datos.py` | Crean cada formato desde una tabla ficticia |
| `keyring_e2e.KeyringMemoria` | `tests/keyring_e2e.py` | Almacén en memoria del servidor de las pruebas E2E. Se activa con `PYTHON_KEYRING_BACKEND=tests.keyring_e2e.KeyringMemoria` y `TDS_PERMITIR_KEYRING_PRUEBAS=1` (los fija `frontend/playwright.config.ts`) |
| `entorno`, `config_bd`, `api`, `conexion_id` | `integracion_bd/conftest.py` | Un motor con datos sembrados (se salta si falta `TDS_PRUEBA_CONTRASENA`; falla si hay contraseña pero el puerto no responde, para que el CI no quede en verde sin probar nada); cliente con token y `Origin`; conexión creada y borrada |
| `pytest_collection_modifyitems` | `integracion_bd/conftest.py` | Agrega el marcador `bd` a todo lo de esa carpeta |
| `Destino`, `Entorno`, `DESTINOS`, `sembrar`, `generar_pedidos` | `integracion_bd/semillas.py` | Destinos por motor (puertos 55432, 53306 y 51433), datos ficticios y siembra idempotente. `Entorno.contrasena` lleva `repr=False` (E-015) |

El marcador `bd` está declarado en `pyproject.toml` (`markers`).

### Qué cubre cada archivo

| Archivo | Cubre |
|---|---|
| `test_api_columnas.py` | `GET /api/archivos/columnas`: columnas de un archivo sin abrirlo |
| `test_api_conexiones.py` | Rutas `/api/conexiones` y `/api/dataset/bd` por HTTP, con un motor de SQLite en lugar de los tres reales |
| `test_api_dataset.py` | Rutas `/api/dataset`: contrato, errores y que no se filtren rutas del equipo |
| `test_api_pasos.py` | Rutas `/api/pasos` y el parámetro `paso` |
| `test_archivos.py` | Listado y resolución segura de rutas (incluye junction de Windows, solo en Windows) |
| `test_arranque.py` | `aislar_keyring_de_pruebas` (S-8) |
| `test_base_archivo.py` | SQLite y DuckDB: tablas, tipos, solo lectura, bloqueo y el `ATTACH` con escritura (E-012) |
| `test_bd.py` | Conector de bases: parámetros por motor, solo lectura, tiempos, errores sin datos de acceso y copia a DuckDB (con SQLite vía SQLAlchemy) |
| `test_columnas_lectura.py` | Muestra de Excel, tiempo máximo y espera de la conexión desechable (N-1, N-6, N-7) |
| `test_concurrencia.py` | Caché del perfil, abrir y consultar desde varios hilos y falla al abrir |
| `test_conexiones.py` | `GestorConexiones`: guardado sin contraseña, keyring y archivo dañado |
| `test_config.py` | Carpetas con comodines |
| `test_dataset.py` | Abrir CSV, Parquet y Excel; filas, perfil y gráficos contra numpy |
| `test_dependencias.py` | Recordatorio automático: falla desde el 2026-12-30 si el `overrides` temporal de zustand sigue en `frontend/package.json` |
| `test_excel.py` | Hojas, elección de hoja y detección de tipos |
| `test_exportar.py` | Exportar a CSV, Parquet y Excel (Fase 5) |
| `test_formato.py` | `miles` |
| `test_formatos.py` | TSV, JSON, JSONL y Feather |
| `test_hook.py` | `.githooks/pre-commit` en un repositorio temporal (incluye tamaños que colgaban el hook, E-022) |
| `test_motor.py` | Seguridad de la conexión: después de cargar no se puede salir de la tabla |
| `test_pasos.py` | Cada paso sobre DuckDB contra un cálculo en Python puro |
| `test_pasos_dominio.py` | Funciones puras: literales seguros, SQL de cada paso y descripciones (incluye intentos de inyección) |
| `test_pasos_limites.py` | Tiempo máximo, uniones que multiplican filas, cortes y carreras |
| `test_perfil.py` | Perfil de archivos grandes: consultas en paralelo, corte al abrir otro archivo y aproximados |
| `test_rendimiento_filas.py` | Medición de `filas` en 10 millones de filas (se salta si falta el Parquet del spike 01) |
| `test_script.py` | El script generado se ejecuta en un subproceso y su resultado se compara con el de la herramienta; la ruta y los nombres como literales seguros; sin URL ni contraseña |
| `test_seguridad.py` | `Host`, token, `Origin`, cabeceras (incluso en 400, 401, 403, 404 y 500), sin CORS, caché |
| `integracion_bd/test_api_bd.py` | Conexiones y apertura de tablas contra bases reales |
| `integracion_bd/test_seguridad_bd.py` | Cifrado, avisos de escritura, tiempos y listados especiales |
| `integracion_bd/test_semillas.py` | Cada contenedor responde y tiene los datos ficticios |

### Cómo correrlas

Desde `backend/`:

```bash
uv sync
uv run python -m app.preparar        # extensiones excel y sqlite (internet, una vez)
uv run pytest                        # sin Docker: las 99 pruebas `bd` se saltan
uv run pytest -m "not bd"            # excluye las de bases reales
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
uv run python -c "import duckdb, python_calamine"   # E-002 (Smart App Control)
```

Con Docker (PostgreSQL, MariaDB y SQL Server):

```bash
uv run python ../scripts/bd_pruebas.py pruebas   # sube contenedores, corre `pytest -m bd -v` y los baja
```

Si la variable `TDS_PRUEBA_CONTRASENA` ya está definida, el script la usa y no baja los contenedores (se bajan con `... abajo`). La prueba de solo lectura de SQL Server se salta por diseño (ADR 0004). `test_rendimiento_filas.py` y la prueba de junction también pueden saltarse según el equipo.

---

## 5. Seguridad del backend

Resumen con referencias a los archivos.

| Amenaza o dato | Defensa | Dónde |
|---|---|---|
| Otra página web hace peticiones al backend (CSRF) | Token aleatorio por arranque en la cabecera `X-TDS-Token` (comparación con `compare_digest`); `Origin` propio en métodos que cambian estado; sin CORS | `seguridad/middleware.py`, `config.py` (`token`, `origenes`) |
| DNS rebinding | `Host` con puerto debe ser `127.0.0.1:<puerto>` o `localhost:<puerto>` (se comprueba primero, antes que el token) | `seguridad/middleware.py::_rechazo`, `Config.hosts` |
| XSS y carga de recursos externos | CSP con `default-src 'self'`, `connect-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`; más `nosniff`, `X-Frame-Options`, `Referrer-Policy`, `COOP`, `CORP`, `Permissions-Policy`; en todas las respuestas, incluso errores | `seguridad/middleware.py::CABECERAS_SEGURIDAD` |
| Datos en la caché del navegador | `Cache-Control: no-store` en `/api/*` y en `/` | `middleware.py`, `main.py::inicio` |
| Trazas y rutas en errores | 500 genérico; el log solo guarda el nombre del tipo de error; 422 con frase fija que nunca repite valores | `middleware.py`, `main.py::mensaje_de_validacion` |
| Leer o escribir archivos del equipo con SQL | `bloquear()` (`enable_external_access = false`, `lock_configuration = true`) después de cargar; el archivo de la persona nunca se adjunta a la conexión de trabajo (E-012); la conexión que escribe una exportación solo accede a su carpeta (`allowed_directories`) | `motor/conexion.py`, `conectores/base_archivo.py`, `servicios/exportar.py::abrir_escritor` |
| Autodescarga de extensiones | `autoinstall_known_extensions` y `autoload_known_extensions` en `False`; nunca `allow_unsigned_extensions`; la única descarga es `app.preparar` | `motor/conexion.py::abrir_conexion`, `preparar.py` |
| SQL libre e inyección | El paso `sql` se valida sobre su árbol con listas de lo permitido y se ejecuta en la conexión bloqueada (`dominio/sql_libre.py`); los demás pasos son modelos cerrados; `ident()` para nombres validados contra la relación; `literal()` como única forma de escribir un valor; `_origen` limita las relaciones a `datos`, `paso_N` y `aux_N`; rutas y valores de lecturas como parámetros; nombres de tablas de bases tomados de listas generadas (`duckdb_tables()`, inspector de SQLAlchemy) | `dominio/sql.py`, `dominio/pasos.py`, `conectores/*`, `servicios/conexiones.py::preparar_carga` |
| Rutas fuera de las carpetas permitidas | `resolver`: rechaza absolutas, byte nulo, comodines, `:`, nombres que terminan en punto o espacio, ocultos y temporales; `resolve()` con `is_relative_to`; el listado no sigue enlaces que salgan. Queda un riesgo menor sin cubrir (TOCTOU, ADR 0003) | `conectores/archivos.py` |
| Contraseñas de bases | Solo en keyring (servicio `tool-data-science`, cuenta = id); el JSON no las guarda; `SecretStr` en el contrato; la API devuelve `tiene_contrasena`; los errores del driver se reemplazan por frases fijas lanzadas fuera del `except` (E-017); el servidor real ignora `PYTHON_KEYRING_BACKEND` salvo `TDS_PERMITIR_KEYRING_PRUEBAS=1` (S-8) | `servicios/conexiones.py`, `conectores/bd.py::_sin_filtrar`, `__main__.py` |
| Escrituras en la base de origen | Solo lectura por motor (PostgreSQL `default_transaction_read_only`, MySQL `SET SESSION TRANSACTION READ ONLY`; SQL Server solo `SELECT` propios, `ROLLBACK` y aviso si el usuario puede escribir) | `conectores/bd.py::parametros_motor`, `_puede_escribir` |
| Conexión sin cifrar a un servidor remoto | `cifrado` por modo; `verificado` por defecto; SQL Server `verificado` remoto se rechaza; loopback no exige TLS; certificados de Windows exportados para libpq (E-020) | `conectores/bd.py` |
| Operaciones largas que dejan el programa colgado | Tiempos máximos en pasos, lecturas, columnas, exportación y consultas a bases; `Corte` con interrupción repetida; límites de filas de la unión y del archivo que se une; límite de pasos | `motor/corte.py`, `config.py`, `servicios/dataset.py` |
| Archivos temporales con datos reales | Carpetas temporales dentro de `datos/` que se vacían al arrancar, al cerrar y al terminar cada operación (`vaciar_temporal`, `limpiar_desechable`, `limpiar_union`, `limpiar_exportar`); `max_temp_directory_size` | `motor/conexion.py`, `servicios/*` |
| Zip bombs en Excel | Tamaño declarado y real descomprimido contra `max_excel_descomprimido` | `conectores/excel.py::_comprobar_tamano` |
| Fórmulas en el CSV exportado | Apóstrofo delante de textos y encabezados que empiezan con `=`, `+`, `-`, `@`, tabulación o retorno | `servicios/exportar.py::_seleccion_csv` |
| Datos y rutas en el script de Python | Rutas relativas a la carpeta permitida; todo texto como literal con `repr()`; de una base solo se lee `TDS_URL_BD`; comentarios de una sola línea | `servicios/dataset.py::_ruta_relativa`, `dominio/script.py` |
| Nombre de archivo de descarga | `sanear` deja letras, números, guion y guion bajo; máximo 80 caracteres | `dominio/nombres.py` |

---

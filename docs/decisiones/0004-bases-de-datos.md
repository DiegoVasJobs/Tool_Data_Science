# ADR 0004 — Conexión a bases de datos en servidores

- Fecha: 2026-12-22
- Estado: propuesta (se acepta con el PR de la Fase 3b)

## Contexto

La herramienta ya abre archivos de datos y bases en archivo (SQLite y DuckDB). Falta conectarse a bases que corren en un servidor, local o remoto: PostgreSQL, MySQL o MariaDB, y SQL Server.

Requisitos que vienen de las reglas del proyecto:
- nada sale de la computadora, salvo la conexión que la persona usuaria pide a su propia base;
- las conexiones son de solo lectura;
- la contraseña nunca se escribe en un archivo, en un log ni en una respuesta de la API;
- una tabla puede tener millones de filas: no se carga todo en memoria si no hace falta.

## Decisión

1. **Conexión con SQLAlchemy 2.1**, con un driver por motor:

   | Motor | Driver | Motivo |
   |---|---|---|
   | PostgreSQL | psycopg 3 (binario) | Driver actual de PostgreSQL; trae libpq, sin instalar nada aparte |
   | MySQL y MariaDB | PyMySQL | Escrito en Python, sin binarios; sirve para los dos motores |
   | SQL Server | pymssql | No necesita el controlador ODBC de Microsoft instalado |

   Los drivers son **dependencias normales**, no opcionales: es una herramienta personal y así no hay un paso de instalación más. Se comprobó que Smart App Control carga sus binarios (E-002).

2. **Sin SQL libre.** Se elige un esquema y una tabla de la lista que da el inspector de SQLAlchemy. El nombre pedido se compara con esa lista y se cita con SQLAlchemy al armar el `SELECT`.

3. **Copia por lotes al motor interno.** La consulta corre con `stream_results` y se lee en partes (`partitions`). Cada parte pasa a un lote de pyarrow con un esquema armado desde los tipos de las columnas y se agrega a la tabla `datos` de DuckDB. Después se llama a `bloquear()`. La tabla, el perfil y los gráficos funcionan igual que con un archivo.

4. **"Toda la tabla" o "Una parte de N filas".** La persona usuaria elige al abrir. N es 1.000.000 por defecto (`TDS_FILAS_BD`) y se puede cambiar en la pantalla. La parte son **las primeras N filas que entrega la base** (`LIMIT` o `TOP`), y la interfaz lo dice así. Una muestra al azar obligaría a la base a leer la tabla entera. `InfoDataset.nota` informa lo cargado, por ejemplo "Se cargaron las primeras 1.000.000 filas; la tabla tiene más." Para saberlo se piden N + 1 filas, sin `count(*)`, que en tablas grandes es lento.

5. **Solo lectura en cada motor:**
   - PostgreSQL: `default_transaction_read_only=on` al conectar;
   - MySQL y MariaDB: `SET SESSION TRANSACTION READ ONLY` al conectar;
   - SQL Server no tiene un modo de sesión de solo lectura. La herramienta solo ejecuta los `SELECT` que arma ella y termina con `ROLLBACK`. El README recomienda un usuario con permiso de solo lectura (`db_datareader`).
   - En todos los motores: 10 s de espera máxima para conectar y un tiempo máximo de consulta configurable (`TDS_SEGUNDOS_CONSULTA_BD`).

6. **Credenciales.** Las conexiones se guardan **sin contraseña** en `datos/.tds/conexiones.json`, con nombre, motor, servidor, puerto, base y usuario. Ese archivo es local, está ignorado por git y lo bloquea el hook. La contraseña va solo al almacén de credenciales de Windows con `keyring` (servicio `tool-data-science`, cuenta = id de la conexión). La API nunca la devuelve, solo `tiene_contrasena`. Los errores no muestran la URL de conexión ni la contraseña.

7. **Pruebas.** Las pruebas unitarias usan SQLite a través de SQLAlchemy y un keyring en memoria. Las de integración usan contenedores de Docker con datos ficticios y contraseñas generadas al momento, marcadas con `bd`. En el CI corren en un job propio.

## Motivo

- SQLAlchemy da una sola forma de listar tablas, citar nombres y leer por partes en todos los motores. Escribir eso a mano por motor sería más código y más errores.
- Copiar a DuckDB reutiliza todo lo que ya existe (paginación, perfil, gráficos y bloqueo de la conexión) y deja de cargar a la base de origen después de abrir.
- El almacén de credenciales de Windows cifra la contraseña con la cuenta de la persona usuaria; un archivo no la protege.

## Alternativas descartadas

- **Extensiones `postgres` y `mysql` de DuckDB:** no cubren SQL Server, y se descargan de internet en tiempo de ejecución si no están instaladas.
- **Consultar la base en vivo en cada página o gráfico:** cada acción cargaría a la base de origen, y el perfil y los gráficos necesitarían SQL distinto por motor.
- **pyodbc para SQL Server:** necesita instalar el controlador ODBC de Microsoft aparte.
- **Contraseña en un archivo cifrado propio:** habría que guardar la clave de cifrado en algún lado; el almacén del sistema ya resuelve eso.
- **SQL libre escrito por la persona usuaria:** abre la puerta a consultas que escriben en la base. Queda para más adelante, si hace falta, con su propio análisis.

## Consecuencias

- Tres drivers más y sus dependencias. Dependabot los vigila.
- En SQL Server la solo lectura depende de los permisos del usuario de la base; hay que decirlo en el README y en la pantalla de conexión.
- Copiar toda una tabla muy grande puede tardar y ocupar disco en la carpeta temporal de DuckDB, que ya tiene un tope (`TDS_MAX_TEMP_DUCKDB`).
- Las pruebas de integración necesitan Docker. Sin Docker se saltan con un aviso.

# ADR 0004 — Conexión a bases de datos en servidores

- Fecha: 2026-12-22
- Estado: aceptada (2026-12-23, con el PR de la Fase 3b). Sigue vigente: el SQL escrito a mano del [ADR 0007](0007-consultas-sql.md) lee solo los datos ya copiados, nunca la base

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
   - En todos los motores: 10 s de espera máxima para conectar y un tiempo máximo de consulta configurable (`TDS_SEGUNDOS_CONSULTA_BD`). Si la copia de una tabla lo supera, el error lo dice con los segundos y cómo cambiarlo (se reconoce por el tipo de error de cada driver, sin mostrar su texto). La copia no se puede cancelar desde la interfaz.
   - **Aviso en SQL Server.** Al probar la conexión y al abrir una tabla se consulta si el usuario puede escribir (`sysadmin`, `db_owner`, `db_datawriter` o permiso `INSERT`, `UPDATE` o `DELETE` en la base). Si puede, `Mensaje.aviso` y `InfoDataset.nota` dicen: "Este usuario puede modificar la base. La herramienta solo lee, pero conviene usar un usuario con permiso solo de lectura (db_datareader)." No bloquea nada.

6. **Credenciales.** Las conexiones se guardan **sin contraseña** en `datos/.tds/conexiones.json`, con nombre, motor, servidor, puerto, base y usuario. Ese archivo es local, está ignorado por git y lo bloquea el hook. La contraseña va solo al almacén de credenciales de Windows con `keyring` (servicio `tool-data-science`, cuenta = id de la conexión). La API nunca la devuelve, solo `tiene_contrasena`. Los errores no muestran la URL de conexión ni la contraseña.

7. **Cifrado de la conexión (TLS).** El destino lo elige la persona usuaria: la herramienta se conecta a donde ella diga, y eso no es una salida de datos no pedida. `servidor` solo admite un nombre o una dirección IP (sin coma, barra ni espacios), para que no se pueda armar un destino distinto del escrito. Si el servidor es este equipo (`127.0.0.1` o cualquier dirección de loopback, `localhost` o `::1`), los datos no pasan por la red: no se exige TLS y se ignora `cifrado`. Si esa dirección es un túnel o un reenvío de puertos hacia otro equipo, el tramo del túnel no lo cifra esta herramienta; la interfaz lo advierte. En SQL Server no se aceptan direcciones IPv6, porque pymssql arma `servidor:puerto`. Con un servidor remoto, `cifrado` decide:

   | Modo | PostgreSQL (libpq 16 o posterior) | MySQL y MariaDB (PyMySQL) | SQL Server (FreeTDS) |
   |---|---|---|---|
   | `verificado` (por defecto) | `sslmode=verify-full` con `sslrootcert` = los certificados raíz del almacén de Windows exportados a `datos/.tds/certificados_sistema.pem` (libpq con `system` lee el archivo de OpenSSL, que en Windows no existe); en sistemas que no listan sus certificados, `system` | TLS con certificado y nombre del servidor verificados con los certificados del sistema | **Se rechaza** con una frase: FreeTDS no verifica el certificado desde esta herramienta y no se promete lo que no ocurre |
   | `sin_verificar` | `sslmode=require` | TLS sin verificar | `encryption=require` |
   | `sin_cifrado` | `sslmode=prefer` | sin TLS | `encryption=request` (cifra si el servidor lo ofrece, sin exigirlo) |

   La libpq de psycopg-binary 3.3.10 es la 18.0.4 (se comprueba en una prueba que es 16 o posterior). El modo verificado de MySQL usa un contexto propio de `ssl`, porque con `ssl_verify_cert` y sin `ssl_ca` PyMySQL no comprueba el nombre del servidor.

8. **Límite de operaciones simultáneas.** Las pruebas de conexión y el listado de tablas abren una conexión cada uno y pueden esperar hasta el tiempo máximo. Un semáforo permite 4 a la vez; la quinta recibe (429) "Hay otras conexiones en prueba; espere un momento."

9. **Memoria al copiar.** Medido con SQL Server (pymssql) y una tabla ficticia de 300.000 y de 600.000 filas, leyendo por lotes de 50.000: el pico de memoria del proceso por la lectura es el mismo con las dos tablas (unos 47 MB sobre la base de 85 MB), así que pymssql no carga la tabla entera. La copia completa a DuckDB de 300.000 filas subió el pico unos 106 MB, que incluyen la propia tabla de DuckDB.

10. **Pruebas.** Las pruebas unitarias usan SQLite a través de SQLAlchemy y un keyring en memoria. Las de integración usan contenedores de Docker con datos ficticios y contraseñas generadas al momento, marcadas con `bd`. En el CI corren en un job propio.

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
- En un servidor remoto de SQL Server no hay modo verificado: solo cifrado sin verificar el certificado, o sin cifrar.
- `sslrootcert=system` usa los certificados que OpenSSL encuentra en el sistema; en Windows, si la libpq no los encuentra, el modo verificado de PostgreSQL falla con "No se pudo conectar" y hay que elegir "sin verificar". No se pudo comprobar contra un servidor remoto real.
- Las pruebas de integración necesitan Docker. Sin Docker se saltan con un aviso.

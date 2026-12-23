# ADR 0007 — Consultas SQL escritas a mano como un paso del viaje

- Fecha: 2026-12-23
- Estado: aceptada (2026-12-23, con el PR de la Fase 7). Modifica los ADR 0002, 0004, 0005 y 0006 en lo que dicen de «sin SQL libre»

## Contexto

Los siete tipos de paso (ADR 0005) son formularios cerrados. Hay transformaciones que no cubren: ventanas, condiciones combinadas, comparar dos etapas del viaje. Se quiere escribir un `SELECT` como un paso más, que lea el paso anterior, los pasos previos y el origen.

Esto cambia una regla de los ADR 0004 y 0005 («sin SQL escrito por la persona usuaria»). Condiciones:
- la consulta solo puede leer los datos ya abiertos: ni archivos, ni red, ni la configuración del servidor;
- puede venir de un archivo ajeno (una sesión importada, ADR 0006), así que no es de confianza;
- no puede dejar el servidor ocupado sin fin;
- el resto del viaje (tabla, perfil, gráficos, exportar, script, sesiones) funciona igual.

## Lo que se comprobó en DuckDB 2.0.0

- `json_serialize_sql(texto)` devuelve el árbol de la consulta sin ejecutarla y solo acepta `SELECT` (`COPY`, `ATTACH`, `SET`, `EXPLAIN` y varias sentencias dan error). `SHOW`, `DESCRIBE` y `SUMMARIZE` pasan como `SELECT` con un nodo `SHOW_REF`.
- `SELECT * FROM 'archivo.csv'` aparece como una tabla llamada `archivo.csv`; los catálogos internos (`duckdb_views`, `sqlite_master`, `pg_catalog`) se leen como tablas comunes.
- Una subconsulta puede usar los `WITH` de afuera y tener los suyos.
- Regenerar el texto desde el árbol (`json_deserialize_sql`) funciona, pero reescribe lo que la persona escribió.
- `CREATE TABLE … AS SELECT * FROM (<consulta con ORDER BY>) LIMIT n` conserva el orden (2 millones de filas, 0 inversiones).
- **Hay funciones que no se pueden interrumpir** mientras arman un solo valor enorme: `range` y `generate_series` como listas, `list_resize`, `repeat`, `lpad` con largos enormes, `levenshtein` con textos largos y otras siguieron más de 20 s después de pedir el corte. `FROM range(…)` como tabla sí se corta.
- Una consulta con cientos de subconsultas anidadas supera el límite de recursión de Python al leer el árbol.
- Las palabras sin paréntesis `current_user`, `user`, `session_user`, `current_role`, `current_schema` y `current_catalog` aparecen en el árbol como columnas y DuckDB las resuelve como funciones de la sesión: se rechazan salvo que exista una columna con ese nombre.
- `columna.upper()` aparece como una función con esquema `columna`: se rechaza.
- `approx_top_k` con un `k` grande y varios grupos no se puede interrumpir; `list_aggregate` ejecuta una agregación por su nombre; `from_json` y `CAST` a listas de tamaño fijo (`INTEGER[100000]`) reservan memoria según un número escrito. Ninguno se permite.
- Leer una fecha con zona horaria desde Python exige `pytz`, que no es dependencia: el resultado se guarda sin zona.
- **`memory_limit` no limita todo lo que reserva una consulta.** Consultas cortas y permitidas pasan de 3 GB en 1 o 2 segundos: `list_reduce` que duplica un texto, `flatten` de listas generadas con `lambda` y tres `replace` anidados.
- **Planificar puede ser exponencial y no se corta**, ni siquiera en el `DESCRIBE`: alias que se reutilizan (`a0 + a0 AS a1, a1 + a1 AS a2, …`) y `WITH … NOT MATERIALIZED` encadenados.
- **Analizar el texto tampoco es gratis:** con miles de paréntesis abiertos, `extract_statements` tarda decenas de segundos y reserva varios GB (4.000 paréntesis: 16 s y 3,1 GB), sin soltar el intérprete de Python ni poder cortarse. Separar el texto en símbolos (`tokenize`) sí es lineal.
- **Copiar todas las columnas es caro en una tabla ancha:** con 1 millón de filas y 300 columnas, una consulta que usa 2 tardaba 34 s y el servidor llegaba a 4,4 GB.
- Medido con el proceso aparte (Windows, 12 hilos): una consulta chica tarda 0,35 s en total; con 10 millones de filas y 8 columnas, agrupar tarda 1,3 a 1,5 s, y una ventana que devuelve todas las filas, entre 9 y 15 s (el proceso principal sube unos 920 MiB al exportar y cargar).
- Arrow no conserva `HUGEINT`, `BIT`, `TIME WITH TIME ZONE` ni `BIGNUM`: viajan como texto y se convierten al llegar.
- `LIMIT` sobre el resultado obliga a DuckDB a acumular las filas (con 10 millones, de 3 a 11 s): el tope de filas se aplica contando mientras se escribe.
- En Linux el tope de memoria (`RLIMIT_DATA`) cuenta lo reservado, no lo usado: con 8 hilos, DuckDB reserva más de 1,7 GB usando 0,6 GB.

## Decisión

1. **Paso nuevo** `PasoSQL {tipo: "sql", consulta}`, de hasta 10.000 caracteres. Nombres que puede leer, sin distinguir mayúsculas: `anterior` (el paso anterior), `origen` (lo que se abrió) y `paso_1` … `paso_{n-1}`.
2. **Se valida el árbol, con listas de lo permitido.** Todo lo que no está permitido se rechaza con una frase:
   - una sola sentencia, de lectura; sin parámetros (`?`, `$1`), sin `SHOW`, `DESCRIBE` ni `SUMMARIZE`;
   - cada tabla es uno de los nombres permitidos, sin esquema ni catálogo, o un `WITH` visible en ese punto de la consulta (se respeta el alcance: un `WITH` interno no autoriza ese nombre afuera). Un `WITH` no puede llamarse como un nombre permitido ni como un catálogo interno;
   - funciones de tabla: solo `range`, `generate_series` y `unnest`;
   - **las demás funciones, solo las de una lista revisada** (`app/dominio/funciones_sql.py`): agregación, ventanas, texto, números, fechas, condicionales, listas y estructuras. Quedan fuera las que leen la configuración, la sesión o los catálogos, las internas y las que arman valores enormes o se arman a partir de un número escrito. `lpad` y `rpad` exigen un largo escrito como número, de hasta 10.000. Una función nueva de una versión futura de DuckDB queda fuera hasta revisarla.
   - tipos de nodo del árbol que no se conocen: rechazados.
3. **Se ejecuta el texto de la persona, no uno regenerado**, dentro de `WITH anterior AS (…), origen AS (…) SELECT * FROM (<consulta>)`. Antes se comprueba que el árbol de la subconsulta de ese texto final sea igual al árbol validado: lo que se valida es lo que se ejecuta.
4. **El resultado se guarda como tabla** (`aux_N`, como el archivo de una unión) y `paso_N` es una vista sobre ella. A diferencia de los otros pasos (ADR 0005), así se conserva el `ORDER BY`, `random()` o una muestra no cambian al pasar de página, y la consulta corre una sola vez, con el tiempo máximo de los pasos. Topes: `TDS_MAX_FILAS_UNION` filas y 1.000 columnas. Los tipos que la herramienta no maneja (listas, estructuras, intervalos) se guardan como texto.
5. **La consulta se planifica y se ejecuta en un proceso aparte que se puede matar** (`app/motor/aislado.py` y `proceso_sql.py`). También se analiza ahí (`extract_statements`, `json_serialize_sql`), antes de entregarle datos. El proceso principal solo separa el texto en símbolos (`tokenize`) y valida el árbol que recibe.
   - Recibe en archivos Arrow solo las relaciones que la consulta lee; las que la envoltura nombra sin leerlas van vacías. De cada una, solo las columnas que la consulta nombra; todas si puede leer columnas sin nombrarlas (`*`, `COLUMNS`, `#1`, `NATURAL JOIN`, `PIVOT`, alias por posición o la fila entera). Escribe el resultado en otro archivo Arrow, que el proceso principal carga en `aux_N`.
   - Tope de memoria del sistema: en Windows un Job Object (memoria, sin procesos hijos y muerte al cerrar el servidor); en Linux `setrlimit`. `memory_limit` es la mitad de lo configurado; el tope del proceso suma 1 GiB en Windows y 3 GiB en Linux. Si el tope no se puede poner (o el sistema no es Windows ni Linux), no se ejecuta.
   - Al vencer el tiempo o al cancelar se mata el proceso.
   - Un árbol de más de 8 millones de caracteres se rechaza (una consulta común de 10.000 caracteres da menos de 3 millones).
   - Una celda de más de 1.000.000 de caracteres se rechaza. Además, la tabla, el perfil y los gráficos muestran como máximo 10.000 caracteres por celda (menos si hay muchas columnas de texto) y lo avisan con «(texto recortado)»; el dato y las descargas siguen completos.
6. **Segunda barrera:** en los dos procesos la conexión está bloqueada (`enable_external_access=false`, `lock_configuration=true`). Aunque la validación fallara, no puede leer ni escribir archivos.
7. **Errores en una frase.** Sintaxis, columna, tabla, función, tipos, `GROUP BY` y conversión se traducen, nombrando solo lo que la persona escribió. El resto da un mensaje general. Nunca sale el texto de DuckDB.
8. **Script y sesiones:** el script crea `paso_N` como tabla con la misma consulta; si trae consultas SQL, lo avisa en el encabezado y abre DuckDB sin instalar ni cargar extensiones solas. Una sesión guarda el paso como cualquier otro y, al reabrirla, la consulta pasa por la misma validación. La confirmación de una sesión importada dice cuántas consultas SQL trae.

## Alternativas descartadas

- **Prohibir funciones peligrosas una por una:** se probó y siempre queda alguna; además, una versión nueva de DuckDB agrega funciones sin revisar.
- **Ejecutar en el proceso del servidor, confiando en la lista y en la interrupción** (la primera versión): la auditoría encontró consultas permitidas que reservan gigabytes o que no responden al corte, y no se pueden prohibir sin quitar SQL común (alias, `WITH`, `replace`).
- **El proceso aparte se había descartado** porque obliga a copiar los datos en cada consulta. Cambió al medirlo: copiar solo las relaciones leídas cuesta décimas de segundo (0,4 s de ida y 0,5 s de vuelta con 10 millones de filas y 8 columnas) y, en una tabla ancha, solo se copian las columnas usadas (500.000 filas × 300 columnas, usando 2: 0,46 s en total).
- **Confiar solo en la conexión bloqueada:** impide leer archivos, pero no leer la configuración ni los catálogos, ni colgar el servidor.

## Consecuencias

- Una función útil que falte da un error claro y se agrega a la lista después de revisarla.
- Un paso SQL ocupa memoria o disco temporal (los otros pasos son vistas).
- Cada paso SQL cuesta unos 0,35 s más (arrancar el proceso) y usa disco temporal para las copias.
- **Riesgo que queda:** `SELECT *` sobre una tabla ancha y grande copia todo y puede tardar o pasar el tiempo máximo. Mientras dura el paso, el equipo puede tener hasta el tope del proceso hijo más la memoria del servidor. La conversión final y la carga del resultado ocurren en el servidor, con su `memory_limit`.
- Al actualizar DuckDB hay que volver a correr las pruebas de escape y revisar la forma del árbol.
- Si el servidor se cierra de golpe durante una consulta, las copias quedan sin cifrar en `<carpeta temporal>_sql/`, dentro de la carpeta de datos, hasta el siguiente arranque, que las borra. Es el mismo caso que el disco temporal de DuckDB.
- Dos instancias de la herramienta sobre la misma carpeta de datos se borran las carpetas temporales entre sí: se usa una sola a la vez.

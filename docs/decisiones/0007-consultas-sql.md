# ADR 0007 — Consultas SQL escritas a mano como un paso del viaje

- Fecha: 2026-12-23
- Estado: propuesta (Fase 7)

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

## Decisión

1. **Paso nuevo** `PasoSQL {tipo: "sql", consulta}`, de hasta 10.000 caracteres. Nombres que puede leer, sin distinguir mayúsculas: `anterior` (el paso anterior), `origen` (lo que se abrió) y `paso_1` … `paso_{n-1}`.
2. **Se valida el árbol, con listas de lo permitido.** Todo lo que no está permitido se rechaza con una frase:
   - una sola sentencia, de lectura; sin parámetros (`?`, `$1`), sin `SHOW`, `DESCRIBE` ni `SUMMARIZE`;
   - cada tabla es uno de los nombres permitidos, sin esquema ni catálogo, o un `WITH` visible en ese punto de la consulta (se respeta el alcance: un `WITH` interno no autoriza ese nombre afuera). Un `WITH` no puede llamarse como un nombre permitido ni como un catálogo interno;
   - funciones de tabla: solo `range`, `generate_series` y `unnest`;
   - **las demás funciones, solo las de una lista revisada** (`app/dominio/funciones_sql.py`): agregación, ventanas, texto, números, fechas, condicionales, listas y estructuras. Quedan fuera las que leen la configuración, la sesión o los catálogos, las internas y las que arman valores enormes o tardan sin poder cortarse. `lpad` y `rpad` exigen un largo escrito como número, de hasta 10.000. Una función nueva de una versión futura de DuckDB queda fuera hasta revisarla.
   - tipos de nodo del árbol que no se conocen: rechazados.
3. **Se ejecuta el texto de la persona, no uno regenerado**, dentro de `WITH anterior AS (…), origen AS (…) SELECT * FROM (<consulta>)`. Antes se comprueba que el árbol de la subconsulta de ese texto final sea igual al árbol validado: lo que se valida es lo que se ejecuta.
4. **El resultado se guarda como tabla** (`aux_N`, como el archivo de una unión) y `paso_N` es una vista sobre ella. A diferencia de los otros pasos (ADR 0005), así se conserva el `ORDER BY`, `random()` o una muestra no cambian al pasar de página, y la consulta corre una sola vez, con el tiempo máximo de los pasos. Topes: `TDS_MAX_FILAS_UNION` filas y 1.000 columnas. Los tipos que la herramienta no maneja (listas, estructuras, intervalos) se guardan como texto.
5. **Segunda barrera:** la conexión sigue bloqueada (`enable_external_access=false`, `lock_configuration=true`). Aunque la validación fallara, no puede leer ni escribir archivos.
6. **Errores en una frase.** Sintaxis, columna, tabla, función, tipos, `GROUP BY` y conversión se traducen, nombrando solo lo que la persona escribió. El resto da un mensaje general. Nunca sale el texto de DuckDB.
7. **Script y sesiones:** el script crea `paso_N` como tabla con la misma consulta. Una sesión guarda el paso como cualquier otro y, al reabrirla, la consulta pasa por la misma validación. La confirmación de una sesión importada dice cuántas consultas SQL trae.

## Alternativas descartadas

- **Prohibir funciones peligrosas una por una:** se probó y siempre queda alguna; además, una versión nueva de DuckDB agrega funciones sin revisar.
- **Ejecutar en un proceso aparte que se pueda matar:** cortaría cualquier función, pero obliga a copiar los datos abiertos (hasta gigabytes) en cada consulta.
- **Confiar solo en la conexión bloqueada:** impide leer archivos, pero no leer la configuración ni los catálogos, ni colgar el servidor.

## Consecuencias

- Una función útil que falte da un error claro y se agrega a la lista después de revisarla.
- Un paso SQL ocupa memoria o disco temporal (los otros pasos son vistas).
- **Riesgo que queda:** textos que crecen al concatenarse muchas veces pueden tardar decenas de segundos en cortarse (el máximo de un texto en DuckDB es 4 GB). El daño es que la herramienta quede ocupada; se resuelve reiniciándola. No hay pérdida de datos.
- Al actualizar DuckDB hay que volver a correr las pruebas de escape y revisar la forma del árbol.

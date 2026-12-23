# ADR 0002 — Motor de datos: DuckDB con tabla de trabajo

- Fecha: 2026-12-22
- Estado: aceptada (2026-12-22, con el PR del spike 01)
- Reemplaza: la parte "pandas + DuckDB, a confirmar" del ADR 0001

## Contexto

La herramienta tiene que abrir archivos de tamaño desconocido, desde miles hasta millones de filas, en el equipo de desarrollo: un portátil con procesador Intel Core i5-12450HX (8 núcleos, 12 hilos), 15,7 GB de RAM y Windows 11 con Smart App Control, que suele tener unos 2 GB de memoria disponibles. El ADR 0001 dejaba el motor a confirmar con una medición. El [spike 01](../../spikes/01-motor-datos/README.md) comparó 6 variantes de pandas, Polars y DuckDB con criterios fijados antes de medir.

## Decisión

1. **DuckDB es el único motor de datos del backend.**
2. **Al abrir un archivo, se copia a una tabla de DuckDB** (`CREATE TABLE ... AS SELECT * FROM read_csv/read_parquet/read_xlsx`) y todas las operaciones son SQL sobre esa tabla. El costo de abrir se paga una vez; después, una página de 100 filas tarda 0,01 s con 1 millón de filas y 0,05 s con 10 millones.
3. **Memoria acotada:** cada conexión se abre con `memory_limit`, configurable, y `temp_directory` dentro de `datos/`, para que DuckDB pase a disco en vez de agotar la memoria del equipo. Ese tope cubre la memoria de trabajo de DuckDB, no todo el proceso: en el spike, con `memory_limit` de 1500 MB, el proceso llegó como máximo a 1616 MB con 10 millones de filas.
4. **Sin descargas en tiempo de uso:** la conexión se abre con `autoinstall_known_extensions = false` y `autoload_known_extensions = false`. La extensión `excel` se instala una vez en la preparación del entorno (documentada) y se carga explícitamente. Nunca se activa `allow_unsigned_extensions`.
5. **Requisitos de seguridad de la conexión** (auditoría del PR del spike; se implementan y prueban en la Fase 2):
   - **Bloquear la conexión** después de cargar el archivo y la extensión: `SET enable_external_access = false` y `SET lock_configuration = true`. Así ningún SQL posterior puede leer o escribir archivos fuera de las carpetas permitidas (`read_csv` de otra ruta, `COPY ... TO`, `ATTACH`) ni cambiar la configuración. Una prueba debe intentar leer un archivo fuera de la carpeta y fallar.
   - **Sin SQL libre:** los pasos del viaje de los datos se generan con nombres de columna validados contra la tabla y con los valores como parámetros. La persona usuaria no escribe SQL libre. *(Modificado por el [ADR 0007](0007-consultas-sql.md): el paso «Consulta SQL» sí lo permite, con validación y en un proceso aparte.)*
   - **La ruta como parámetro:** la ruta del archivo se pasa a `read_csv` / `read_parquet` / `read_xlsx` como parámetro preparado, no interpolada en el texto del SQL.
   - **Disco temporal limitado y limpio:** `max_temp_directory_size` acota cuánto puede crecer la carpeta temporal de DuckDB, y esa carpeta se vacía al arrancar y al cerrar, porque DuckDB deja archivos si el proceso se corta.
6. **pandas no entra como dependencia** mientras no haga falta. Si la exportación del flujo como script (Fase 5) se hace en pandas, se agrega en esa fase.

## Motivo

- **Es el único que cumplió todos los criterios:**
  - con 1 millón de filas: perfil en 0,26–0,40 s y página en 0,01 s;
  - con 10 millones: completa todas las operaciones, con el proceso por debajo de 1,7 GB;
  - abre Excel de 1 millón de filas en 3,4 s, contra 5,5–7 s con calamine y 55 s con openpyxl, con unos 115 MB de memoria contra 850 MB o más.
- **pandas no entra en el límite:** con o sin pyarrow, el perfil de 10 millones de filas superó los 2 GB en las 12 repeticiones, aun con el mismo algoritmo que los demás motores. Fue por poco (2002 a 2120 MB al momento del corte), pero pandas no tiene forma de limitar su memoria, así que depende de cuánta quede libre en el equipo.
- **Polars lazy queda descartado:** fue el más rápido en el perfil, pero con 10 millones de filas en CSV llegó a 1956–2102 MB y superó el límite en 1 de 3 repeticiones. En la documentación de Polars 2.2 consultada no hay un tope de memoria total equivalente al `memory_limit` de DuckDB: solo el tamaño de bloque del motor streaming y la cantidad de hilos.
- **El SQL sirve para las fases siguientes:** las transformaciones del viaje de los datos se pueden registrar como pasos SQL, las fuentes de bases de datos llegan como tablas, y el flujo se puede reproducir.

## Alternativas descartadas

- **pandas como motor principal** (la propuesta original del proyecto): no escala a 10 millones de filas en este equipo y es el más lento con Excel.
- **Polars lazy:** competitivo, pero sin control de memoria. Además, `pl.read_excel` necesita otra dependencia (`fastexcel`).
- **DuckDB sobre una vista del archivo**, sin copiarlo: relee el archivo en cada operación. Con Excel es inviable: el perfil tarda 19,9 s y cada página 3,3 s.

## Consecuencias

- **Detección de tipos propia:** el backend necesita su propia capa de detección de tipos al importar, sobre todo para Excel, porque `read_xlsx` infiere los tipos con la primera fila y falla si esa celda está vacía.
- **Archivos más grandes que la memoria:** la tabla de trabajo vive en memoria y pasa a disco al superar el tope. Si se necesita que sobreviva al cierre, se puede usar una base `.duckdb` en `datos/`; se decide en la Fase 2.
- **Riesgo de bloqueo de Windows (E-002):** Smart App Control bloqueó DuckDB 2.0.1. Las actualizaciones de DuckDB, incluidas las de Dependabot, se aceptan solo después de comprobar que la librería carga en este equipo. Al configurar Dependabot (Fase 2), la 2.0.1 se ignora de forma explícita hasta resolverlo. `pip-audit` no encontró vulnerabilidades conocidas en la 2.0.0.
- **La API de DuckDB 2.0 cambió** respecto de la 1.x: consultar la documentación actual antes de escribir código.
- **Portafolio:** el README del spike documenta la comparación con números medidos. Sirve para explicar en una entrevista por qué no se eligió pandas.

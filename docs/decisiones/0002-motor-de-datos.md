# ADR 0002 — Motor de datos: DuckDB con tabla de trabajo

- Fecha: 2026-12-22
- Estado: propuesta (pendiente de aprobación de Diego en el PR del spike 01)
- Reemplaza: la parte "pandas + DuckDB, a confirmar" del ADR 0001

## Contexto

La herramienta tiene que abrir archivos de tamaño desconocido, desde miles hasta millones de filas, en el portátil de Diego. Ese equipo tiene 15,7 GB de RAM, pero suele tener unos 2 GB disponibles. El ADR 0001 dejaba el motor a confirmar con una medición. El [spike 01](../../spikes/01-motor-datos/README.md) comparó 6 variantes de pandas, Polars y DuckDB con criterios fijados antes de medir.

## Decisión

1. **DuckDB es el único motor de datos del backend.**
2. **Al abrir un archivo, se copia a una tabla de DuckDB** (`CREATE TABLE ... AS SELECT * FROM read_csv/read_parquet/read_xlsx`) y todas las operaciones son SQL sobre esa tabla. El costo de abrir se paga una vez; después, una página de 100 filas tarda 0,01 s con 1 millón de filas y 0,05 s con 10 millones.
3. **Memoria acotada:** cada conexión se abre con `memory_limit`, configurable, y `temp_directory` dentro de `datos/`, para que DuckDB pase a disco en vez de agotar la memoria del equipo. En el spike, el proceso nunca pasó de unos 1,6 GB con un tope de 1,3 GiB.
4. **Sin descargas en tiempo de uso:** la conexión se abre con `autoinstall_known_extensions = false` y `autoload_known_extensions = false`. La extensión `excel` se instala una vez en la preparación del entorno (documentada) y se carga explícitamente.
5. **pandas no entra como dependencia** mientras no haga falta. Si la exportación del flujo como script (Fase 5) se hace en pandas, se agrega en esa fase.

## Motivo

- **Es el único que cumplió todos los criterios:**
  - con 1 millón de filas: perfil en 0,26–0,40 s y página en 0,01 s;
  - con 10 millones: completa todas las operaciones con memoria predecible;
  - lee Excel de 1 millón de filas en 3,4 s, contra 5,5 s de calamine y 56 s de openpyxl, con 115 MB de memoria contra 850 MB o más.
- **pandas no sirve como motor:** pandas, con o sin pyarrow, no completó el perfil de 10 millones de filas con 2 GB.
- **Polars lazy queda descartado:** fue el más rápido en el perfil, pero no tiene un tope de memoria configurable y llegó al límite (1964–2102 MB) con 10 millones.
- **El SQL sirve para las fases siguientes:** las transformaciones del viaje de los datos se pueden registrar como pasos SQL, las fuentes de bases de datos llegan como tablas, y el flujo se puede reproducir.

## Alternativas descartadas

- **pandas como motor principal** (la propuesta original de Diego): no escala a 10 millones de filas en este equipo y es el más lento con Excel.
- **Polars lazy:** competitivo, pero sin control de memoria. Además, `pl.read_excel` necesita otra dependencia (`fastexcel`).
- **DuckDB sobre una vista del archivo**, sin copiarlo: relee el archivo en cada operación. Con Excel es inviable: el perfil tarda 19,9 s y cada página 3,3 s.

## Consecuencias

- **Detección de tipos propia:** el backend necesita su propia capa de detección de tipos al importar, sobre todo para Excel, porque `read_xlsx` infiere los tipos con la primera fila y falla si esa celda está vacía.
- **Archivos más grandes que la memoria:** la tabla de trabajo vive en memoria y pasa a disco al superar el tope. Si se necesita que sobreviva al cierre, se puede usar una base `.duckdb` en `datos/`; se decide en la Fase 2.
- **Riesgo de bloqueo de Windows (E-002):** Smart App Control bloqueó DuckDB 2.0.1. Las actualizaciones de DuckDB, incluidas las de Dependabot, se aceptan solo después de comprobar que la librería carga en este equipo.
- **La API de DuckDB 2.0 cambió** respecto de la 1.x: consultar la documentación actual antes de escribir código.
- **Portafolio:** el README del spike documenta la comparación con números medidos. Sirve para explicar en una entrevista por qué no se eligió pandas.

# ADR 0005 — Transformaciones como vistas encadenadas de DuckDB

- Fecha: 2026-12-23
- Estado: propuesta (se acepta con el PR de la Fase 4)

## Contexto

La Fase 4 agrega transformaciones (filtrar, cambiar tipo, limpiar nulos, renombrar, columna calculada, agrupar y unir) y el "viaje visual de los datos": un diagrama donde cada transformación es un paso, y al tocar un paso se ven sus filas y columnas antes y después, su tabla, su perfil y sus gráficos.

Condiciones:
- el archivo o la tabla abierta ya está en la tabla `datos` de DuckDB, con la conexión bloqueada (`enable_external_access=false` y `lock_configuration=true`);
- los datos pueden tener millones de filas;
- la interfaz no debe permitir SQL libre (ADR 0004 y reglas del proyecto);
- deshacer un paso tiene que ser inmediato.

## Decisión

1. **Cada paso es una vista de DuckDB sobre la anterior**: `paso_1` lee de `datos`, `paso_2` de `paso_1`, y así. No se copian datos. La tabla, el perfil y los gráficos consultan la vista del paso elegido (`paso` en la API; 0 es el origen, por defecto el último). Deshacer es borrar la última vista. Abrir otro archivo o tabla borra todos los pasos.
2. **Los pasos son modelos cerrados** (unión discriminada por `tipo` en `app/esquemas.py`), con columnas validadas contra las columnas del paso anterior. Nunca hay SQL escrito por la persona usuaria.
3. **Valores como literales con una sola función probada.** Comprobado en DuckDB 2.0.0: una vista no acepta parámetros (`Binder Error: Unexpected prepared parameter`). Los valores de los pasos (por ejemplo, el número de un filtro) se escriben como literales SQL con una única función `literal()`: texto con las comillas simples duplicadas, números validados (sin NaN ni infinito), fechas validadas como ISO y booleanos `TRUE` o `FALSE`. Los nombres de columna siguen con `ident()`. Las pruebas incluyen intentos de inyección en valores y nombres.
4. **Unir con otro archivo**: el archivo se carga en una conexión desechable (como SQLite y DuckDB en el ADR 0002 y la Fase 3a), pasa por un lector de Arrow a una tabla `aux_N` de la conexión principal, y la vista del paso la une. Comprobado en DuckDB 2.0.0 con la conexión bloqueada: registrar un lector de Arrow y crear una tabla con él funciona; leer o escribir archivos sigue bloqueado.
   Como quedó implementado (`app/servicios/pasos.py`, `copiar_archivo`): la unión no usa la conexión desechable de `base_archivo._desechable`, porque su semáforo no es reentrante. Abre una conexión propia con `abrir_conexion` y una carpeta temporal hermana de la de trabajo (nombre de la carpeta temporal más `_union`), carga el archivo con `cargar.cargar`, valida las columnas de unión antes de copiar y borra la carpeta al terminar y al iniciar.
   Detalles de comportamiento del SQL que no estaban en la propuesta original (`app/dominio/pasos.py`):
   - la división usa `NULLIF(derecha, 0)`: DuckDB 2.0.0 devuelve `inf` o `NaN` al dividir por cero y aquí el resultado queda vacío (un divisor número igual a 0 se rechaza antes);
   - `cambiar_tipo` valida el texto con una expresión regular antes de `TRY_CAST` al convertir texto a entero o a decimal (E-005: `'1.5'` daría 2 y `'nan'` daría NaN); lo que no cumple el patrón queda vacío y el paso informa cuántos valores quedaron así;
   - la suma, la resta y la multiplicación entre enteros se calculan como `HUGEINT` para no desbordar `BIGINT`;
   - `agrupar` termina con `ORDER BY` de las columnas de grupo, para que la paginación sea estable;
   - un máximo de `MAX_PASOS` = 50 pasos por archivo.
5. **Diagrama con React Flow** (`@xyflow/react` 13.1.0, licencia MIT), cargado aparte como ECharts. Una lista ordenada de pasos ofrece lo mismo para teclado y lectores de pantalla. El Sankey de filas conservadas y descartadas usa ECharts, que ya es dependencia.

## Motivo

- Las vistas no ocupan memoria ni disco y DuckDB las optimiza juntas: un filtro sobre 10 millones de filas se resuelve al consultar.
- Copiar cada paso a una tabla (lo que sí admite parámetros) duplicaría los datos por cada paso; con 10 millones de filas y 5 pasos serían 5 copias.
- Defensa en profundidad: aunque una inyección pasara la validación, la conexión bloqueada no puede leer ni escribir archivos ni cambiar su configuración.

## Alternativas descartadas

- **Tablas temporales por paso con parámetros:** evita los literales, pero multiplica memoria y disco.
- **Subconsultas anidadas en cada consulta con parámetros acumulados:** el perfil y los gráficos ya numeran sus propios parámetros; mezclar las dos numeraciones es frágil.
- **pandas o Polars para transformar:** el motor es DuckDB (ADR 0002); traer los datos a Python anula la ventaja con archivos grandes.
- **Editor de SQL libre:** queda en "Ideas para después" del PLAN, con su propio análisis.

## Consecuencias

- Una cadena larga de pasos se recalcula en cada consulta. Con pasos caros (agrupar sobre millones de filas) la tabla y el perfil pueden tardar más; el perfil sigue calculándose una vez por paso.
- `literal()` es código de seguridad: cualquier tipo de valor nuevo pasa por ella y por sus pruebas.
- El script de Python reproducible de la Fase 5 puede generarse desde la misma lista de pasos.

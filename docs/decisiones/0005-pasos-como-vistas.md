# ADR 0005 — Transformaciones como vistas encadenadas de DuckDB

- Fecha: 2026-12-23
- Estado: aceptada (2026-12-23, con el PR de la Fase 4). El [ADR 0007](0007-consultas-sql.md) agrega un paso con SQL escrito a mano y modifica el punto 2

## Contexto

La Fase 4 agrega transformaciones (filtrar, cambiar tipo, limpiar nulos, renombrar, columna calculada, agrupar y unir) y el "viaje visual de los datos": un diagrama donde cada transformación es un paso, y al tocar un paso se ven sus filas y columnas antes y después, su tabla, su perfil y sus gráficos.

Condiciones:
- el archivo o la tabla abierta ya está en la tabla `datos` de DuckDB, con la conexión bloqueada (`enable_external_access=false` y `lock_configuration=true`);
- los datos pueden tener millones de filas;
- la interfaz no debe permitir SQL libre (ADR 0004 y reglas del proyecto);
- deshacer un paso tiene que ser inmediato.

## Decisión

1. **Cada paso es una vista de DuckDB sobre la anterior**: `paso_1` lee de `datos`, `paso_2` de `paso_1`, y así. No se copian datos. La tabla, el perfil y los gráficos consultan la vista del paso elegido (`paso` en la API; 0 es el origen, por defecto el último). Deshacer es borrar la última vista. Abrir otro archivo o tabla borra todos los pasos.
2. **Los pasos son modelos cerrados** (unión discriminada por `tipo` en `app/esquemas.py`), con columnas validadas contra las columnas del paso anterior. Nunca hay SQL escrito por la persona usuaria. *(Desde el ADR 0007, la única excepción es el paso `sql`.)*
3. **Valores como literales con una sola función probada.** Comprobado en DuckDB 2.0.0: una vista no acepta parámetros (`Binder Error: Unexpected prepared parameter`). Los valores de los pasos (por ejemplo, el número de un filtro) se escriben como literales SQL con una única función `literal()`: texto con las comillas simples duplicadas, números validados (sin NaN ni infinito), fechas validadas como ISO y booleanos `TRUE` o `FALSE`. Los nombres de columna siguen con `ident()`. Las pruebas incluyen intentos de inyección en valores y nombres.
4. **Unir con otro archivo**: el archivo se carga en una conexión desechable (como SQLite y DuckDB en el ADR 0002 y la Fase 3a), pasa por un lector de Arrow a una tabla `aux_N` de la conexión principal, y la vista del paso la une. Comprobado en DuckDB 2.0.0 con la conexión bloqueada: registrar un lector de Arrow y crear una tabla con él funciona; leer o escribir archivos sigue bloqueado.
   Como quedó implementado (`app/servicios/pasos.py`, `copiar_archivo`): la unión no usa la conexión desechable de `base_archivo._desechable`, porque su semáforo no es reentrante. Abre una conexión propia con `abrir_conexion` y una carpeta temporal hermana de la de trabajo (nombre de la carpeta temporal más `_union`), carga el archivo con `cargar.cargar`, valida las columnas de unión antes de copiar y borra la carpeta al terminar y al iniciar.
   Detalles de comportamiento del SQL que no estaban en la propuesta original (`app/dominio/pasos.py`):
   - la división usa `NULLIF(derecha, 0)`: DuckDB 2.0.0 devuelve `inf` o `NaN` al dividir por cero y aquí el resultado queda vacío (un divisor número igual a 0 se rechaza antes);
   - `cambiar_tipo` valida el texto con una expresión regular antes de `TRY_CAST` al convertir texto a entero o a decimal (E-005: `'1.5'` daría 2 y `'nan'` daría NaN); lo que no cumple el patrón queda vacío y el paso informa cuántos valores quedaron así;
   - la suma, la resta y la multiplicación entre enteros se calculan como `HUGEINT` para no desbordar `BIGINT`;
   - `agrupar` termina con `ORDER BY` de las columnas de grupo, para que la paginación sea estable; sin columnas de grupo da un resumen de toda la tabla en una sola fila (sin `GROUP BY`; con 0 filas de entrada la fila lleva conteo 0);
   - texto a fecha solo acepta `AAAA-MM-DD` (regex antes de `TRY_CAST`): DuckDB aceptaría `'infinity'`, `'epoch'` o `'2024-1-5'`; lo demás queda vacío y cuenta en la nota;
   - «vacío» es lo mismo en el filtro y en «limpiar vacíos» (`_vacio`): nulo y, en texto, cadena vacía o solo espacios;
   - `literal()` acepta el rango exacto de un entero de 64 bits (de -2^63 a 2^63-1);
   - el resultado de una suma, resta o multiplicación entre enteros se calcula en `HUGEINT` y se convierte a `BIGINT` con `TRY_CAST`: si no cabe queda vacío. Un `HUGEINT` en la vista rompería los pasos siguientes (cambiar tipo, filtrar, gráficos) y el contrato dice «entero»;
   - sin orden elegido, una página de un paso que es una unión (o viene después de una) se ordena por todas las columnas: un hash join en paralelo no devuelve las filas siempre en el mismo orden y dos lecturas de la misma página no coincidirían. Medido con DuckDB 2.0.0 y una unión que produce 21 millones de filas desde 3 millones: la primera página tarda 0,09 s y una página a la mitad, 2,7 s (con 1 millón de filas, 0,03 s y 0,43 s); un `ORDER BY` dentro de la vista de la unión salió algo más rápido (1,65 s) y también fue estable con un filtro encima, pero deja un orden en la definición de la vista que el perfil y los gráficos no necesitan; se eligió el desempate al leer la página, que está en un solo lugar. Cifras medidas por `auditor-rendimiento` con DuckDB 2.0.0 (P-1): con 1 millón de filas, 0,12 s a la mitad; con 3 millones, 0,35 a 0,39 s; con 21 millones, 4,3 s a la mitad y 8,4 s en la última página. Un `ORDER BY` de solo dos enteros mejora entre un 10 % y un 25 %, no lo suficiente para cambiar la decisión. **Decisión: se mantiene el desempate por todas las columnas**; lo que evita esperas sin fin es el tiempo máximo de las consultas de lectura (siguiente punto);
   - crear un paso tiene un tiempo máximo (`TDS_SEGUNDOS_PASO`, 60 s) que interrumpe las conexiones del paso, y la unión se rechaza si su resultado pasa de `TDS_MAX_FILAS_UNION` (50 millones) filas, contadas con un tope, antes de crear la vista: «La unión multiplica las filas: revise las columnas de unión.». El archivo que se une no puede pasar de `TDS_MAX_FILAS_ARCHIVO_UNION` (10 millones). Abrir o cerrar un archivo interrumpe el paso que se está creando en vez de esperar a que termine;
   - **tiempo máximo de lectura (N-5)**: filas, perfil y gráfico de cualquier paso se interrumpen a los `TDS_SEGUNDOS_CONSULTA` (60) segundos, con la misma interrupción repetida de `Corte` (`app/motor/corte.py`) (E-025), y responden «La consulta tardó más de N segundos y se canceló…» (400). Un perfil que venció no queda guardado. Crear un paso tiene su propio tiempo (`TDS_SEGUNDOS_PASO`) y no usa este;
   - deshacer o quitar pasos corta sus consultas y espera hasta 30 s. Mientras espera, los pasos siguen en la lista y los pedidos que los usan reciben 409 «Se está quitando un paso» (no 422 «no existe el paso»). Si alguna consulta no terminó, no se borra nada, los pasos quedan como estaban y se responde 409. Deshacer y quitar también cortan un paso que se esté creando (como abrir y cerrar), que responde 409;
   - un paso que falla por otra causa (memoria, disco, datos) conserva su frase aunque el tiempo ya hubiera vencido: «tiempo agotado» solo se informa si el error es la interrupción;
   - **leer las columnas de un archivo sin abrirlo** (`GET /api/archivos/columnas`, N-1): un Excel se describe con sus primeras 10.000 filas (`LIMIT`, que DuckDB recorre en orden y corta; el parámetro `range` no corta). Medido con un Excel ficticio de 28 MB y 400.000 filas: de 7,6 s (y 6,5 s de bloqueo de otra lectura) a 0,9 s. Los tipos de la vista previa pueden diferir de los de abrir el archivo completo en dos casos: un valor de otro tipo después de la muestra, y una fecha o booleano de Excel cuya primera celda está vacía (se informa como número). La unión no depende de ello: valida los tipos reales al copiar el archivo. La lectura tiene un tiempo máximo (`TDS_SEGUNDOS_COLUMNAS`, 15 s), que incluye la lectura del zip de `_comprobar_tamano` (N-7), y la espera de la conexión desechable es de 10 s: pasado ese tiempo responde 429 «Hay otra lectura en curso; intente de nuevo en un momento.»;
   - un máximo de `MAX_PASOS` = 50 pasos por archivo.
5. **Diagrama con React Flow** (`@xyflow/react` 13.1.0, licencia MIT), cargado aparte como ECharts. Una lista ordenada de pasos ofrece lo mismo para teclado y lectores de pantalla. El Sankey de filas conservadas y descartadas usa ECharts, que ya es dependencia.

   **Memoria y disco de una unión (N-6; medido por configuración, no por pico real).** Con `M` = `TDS_MEMORIA_DUCKDB` (2 GB por defecto): la conexión de trabajo usa `M`; la conexión que lee el archivo a unir usa `M/2`; y si el archivo es SQLite o DuckDB, la conexión desechable que lo adjunta también usa `M/2` (antes usaba `M`). Máximo al mismo tiempo: `2 M` (4 GB) con una unión de SQLite o DuckDB y `1,5 M` (3 GB) con los demás formatos. Si en ese momento otro pedido lee las columnas de un CSV o Excel con la conexión desechable (`M`), el máximo es `2,5 M` (5 GB). El disco temporal tiene tres carpetas (trabajo, `_union` y `_desechable`) y cada conexión puede usar hasta `TDS_MAX_TEMP_DUCKDB` (20 GB): hasta 3 × 20 GB = 60 GB en el peor caso. La conexión desechable de una unión queda registrada en el corte del paso (N-7): cancelar el paso o vencer su tiempo también la interrumpe.

## Motivo

- Las vistas no ocupan memoria ni disco y DuckDB las optimiza juntas: un filtro sobre 10 millones de filas se resuelve al consultar.
- Copiar cada paso a una tabla (lo que sí admite parámetros) duplicaría los datos por cada paso; con 10 millones de filas y 5 pasos serían 5 copias.
- Defensa en profundidad: aunque una inyección pasara la validación, la conexión bloqueada no puede leer ni escribir archivos ni cambiar su configuración.

## Alternativas descartadas

- **Tablas temporales por paso con parámetros:** evita los literales, pero multiplica memoria y disco.
- **Subconsultas anidadas en cada consulta con parámetros acumulados:** el perfil y los gráficos ya numeran sus propios parámetros; mezclar las dos numeraciones es frágil.
- **pandas o Polars para transformar:** el motor es DuckDB (ADR 0002); traer los datos a Python anula la ventaja con archivos grandes.
- **Editor de SQL libre:** quedó para después, con su propio análisis; se resolvió en el ADR 0007.

## Consecuencias

- Una cadena larga de pasos se recalcula en cada consulta. Con pasos caros (agrupar sobre millones de filas) la tabla y el perfil pueden tardar más; el perfil sigue calculándose una vez por paso.
- `literal()` es código de seguridad: cualquier tipo de valor nuevo pasa por ella y por sus pruebas.
- El script de Python reproducible de la Fase 5 puede generarse desde la misma lista de pasos.
- La carpeta temporal de las uniones (`..._union`) y el límite de memoria de su conexión no se comparten con la conexión de trabajo; abrir o cerrar un archivo la vacía.
- El `overrides` de `zustand` 5.1.0 en `frontend/package.json` es temporal: se quita cuando la 5.1.1 tenga más de 7 días de publicada (el 2026-12-29; **desde el 2026-12-30**), o antes si hay un aviso de seguridad. Dependabot no actualiza los `overrides`; `backend/tests/test_dependencias.py` falla desde esa fecha si el `overrides` sigue, para que no dependa de la memoria (N-8).

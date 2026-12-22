# Spike 01 — Motor de datos y forma de abrir archivos

**Pregunta:** ¿qué motor de datos debe usar la herramienta para que funcione igual con 100 mil y con 10 millones de filas en un portátil normal? ¿Conviene abrir los archivos subiéndolos desde el navegador o leyéndolos por ruta?

**Respuesta corta:** DuckDB, cargando el archivo en una tabla de DuckDB al abrirlo y con un tope de memoria fijo. Archivos abiertos por ruta desde carpetas permitidas, sin subirlos. Ver [ADR 0002](../../docs/decisiones/0002-motor-de-datos.md) y [ADR 0003](../../docs/decisiones/0003-abrir-archivos.md).

## Equipo y versiones

| | |
|---|---|
| Procesador | Intel Core i5-12450HX (8 núcleos, 12 hilos) |
| Memoria | 15,7 GB en total, **unos 2,3 GB disponibles** durante la medición (otros programas abiertos) |
| Sistema | Windows 11, Smart App Control activo |
| Python | 3.11.9 con `uv` |
| Librerías | pandas 3.1.2, pyarrow 27.0.0, Polars 2.2.0, DuckDB 2.0.0, openpyxl 3.1.5, python-calamine 0.11.0 |

DuckDB 2.0.1 no se pudo usar: Smart App Control bloquea su librería nativa. La 2.0.0 sí carga.

## Método

- **Datos ficticios** generados por [`generar.py`](generar.py) con una semilla fija. Tienen 6 columnas (entero, decimal, 2 de texto, fecha y booleano) con exactamente un 5 % de nulos por columna. Tamaños: 100 mil, 1 millón y 10 millones de filas, en CSV y Parquet. Excel solo hasta 1 millón, porque Excel admite como máximo 1.048.576 filas por hoja. El archivo más grande, el CSV de 10 millones, pesa 523 MB.
- **6 variantes de motor** con la misma interfaz ([`motores/`](motores)):

  | Variante | Qué hace al abrir | Cómo opera |
  |---|---|---|
  | `pandas_c` | Carga el archivo en un DataFrame (lector C; openpyxl para Excel) | En memoria |
  | `pandas_arrow` | Igual, con pyarrow y tipos Arrow (calamine para Excel) | En memoria |
  | `polars_lazy` | Solo prepara la lectura (`scan_*`) | Relee el archivo en cada operación, con el motor streaming |
  | `polars_memoria` | Carga en un DataFrame de Polars | En memoria |
  | `duckdb_archivo` | Crea una vista sobre el archivo | Relee el archivo en cada operación (SQL) |
  | `duckdb_tabla` | Copia el archivo a una tabla de DuckDB | SQL sobre la tabla; DuckDB pasa a disco si supera su tope |

- **5 operaciones** que la herramienta va a necesitar:
  - **filas:** contar filas;
  - **perfil:** tipo, nulos, únicos, mín/máx, media, histograma de 30 tramos y 10 valores más frecuentes de cada columna;
  - **página:** 100 filas ordenadas por monto;
  - **agrupar:** suma por categoría;
  - **muestra:** 10 mil filas al azar.
- **Corrección antes que velocidad:** [`tests/test_coinciden.py`](tests/test_coinciden.py) comprueba que las 6 variantes dan exactamente el mismo perfil, las mismas páginas y las mismas sumas en los 3 formatos (18 combinaciones).
- **Cada caso en un proceso nuevo** ([`medir.py`](medir.py)): se mide el tiempo de abrir, el tiempo de la operación y la memoria pico real del proceso (`peak_wset`). Un vigilante corta el caso si pasa de **2.000 MB**, el límite fijado por la memoria disponible del equipo. DuckDB se configuró con un tope de 1,3 GiB (`memory_limit`) para que pase a disco antes de que lo corten.
- **3 repeticiones** por caso, 720 casos en total, en 38 minutos. Las tablas muestran la mediana. La mayor diferencia entre repeticiones fue de 1,42 veces, en una operación de 0,4 s.

Criterios fijados **antes** de medir:
- **Con 1 millón de filas:** perfil en menos de 3 s, página en menos de 300 ms (con el archivo ya abierto) y memoria pico por debajo de 2 GB.
- **Con 10 millones:** completar todas las operaciones.

## Resultados

### Abrir el archivo (segundos)

| Motor | CSV 1 M | Parquet 1 M | Excel 1 M | CSV 10 M | Parquet 10 M |
|---|---|---|---|---|---|
| pandas_c | 0,78 | 0,21 | 55,91 | 6,45 | 1,44 |
| pandas_arrow | 0,06 | 0,09 | 6,99 | 0,43 | 0,24 |
| polars_lazy | 0,00 | 0,00 | 5,62 | 0,00 | 0,00 |
| polars_memoria | 0,05 | 0,04 | 5,54 | 0,33 | 0,12 |
| duckdb_archivo | 0,10 | 0,03 | 0,09 | 0,08 | 0,03 |
| duckdb_tabla | 0,19 | 0,16 | 3,42 | 0,73 | 0,30 |

Las variantes "lazy" y "archivo" casi no hacen nada al abrir: pagan la lectura en cada operación.

### Perfil de columnas, solo la operación (segundos / memoria pico del proceso)

| Motor | CSV 1 M | Parquet 1 M | Excel 1 M | CSV 10 M | Parquet 10 M |
|---|---|---|---|---|---|
| pandas_c | 1,87 s / 375 MB | 1,81 s / 397 MB | 1,66 s / 919 MB | **no completó** | **no completó** |
| pandas_arrow | 1,70 s / 404 MB | 1,60 s / 378 MB | 1,44 s / 1021 MB | **no completó** | **no completó** |
| polars_lazy | 0,23 s / 441 MB | 0,19 s / 373 MB | 0,10 s / 852 MB | 2,24 s / 1964 MB | 1,21 s / 1784 MB |
| polars_memoria | 0,42 s / 429 MB | 0,35 s / 388 MB | 0,29 s / 851 MB | **no completó** | **no completó** |
| duckdb_archivo | 0,97 s / 287 MB | 0,92 s / 235 MB | 19,89 s / 219 MB | 4,81 s / 1467 MB | 2,67 s / 1533 MB |
| duckdb_tabla | 0,40 s / 302 MB | 0,26 s / 299 MB | 0,28 s / 303 MB | 3,05 s / 1561 MB | 2,81 s / 1616 MB |

"No completó" significa que el proceso superó los 2.000 MB y el vigilante lo cortó, en las 3 repeticiones.

### Página de 100 filas ordenada, solo la operación (segundos / memoria pico)

| Motor | CSV 1 M | Parquet 1 M | Excel 1 M | CSV 10 M | Parquet 10 M |
|---|---|---|---|---|---|
| pandas_c | 0,26 s / 273 MB | 0,23 s / 279 MB | 0,40 s / 781 MB | 3,14 s / 1762 MB | 3,20 s / 1780 MB |
| pandas_arrow | 0,42 s / 331 MB | 0,41 s / 275 MB | 0,31 s / 1021 MB | **no completó** | 4,75 s / 2064 MB |
| polars_lazy | 0,05 s / 201 MB | 0,04 s / 159 MB | 0,01 s / 851 MB | 0,38 s / 830 MB | 0,11 s / 792 MB |
| polars_memoria | 0,08 s / 310 MB | 0,09 s / 258 MB | 0,07 s / 851 MB | **no completó** | **no completó** |
| duckdb_archivo | 0,14 s / 119 MB | 0,08 s / 87 MB | 3,28 s / 64 MB | 0,61 s / 320 MB | 0,16 s / 298 MB |
| duckdb_tabla | **0,01 s** / 167 MB | **0,01 s** / 142 MB | **0,01 s** / 117 MB | **0,05 s** / 671 MB | **0,05 s** / 779 MB |

Las tablas completas de las 5 operaciones, con abrir + operación, salen con `uv run medir.py --resumen resultados/resultados.json`.

### Evaluación con los criterios

| Motor | Perfil 1 M < 3 s | Página 1 M < 300 ms | Memoria 1 M < 2 GB | Completa 10 M | Resultado |
|---|---|---|---|---|---|
| pandas_c | ✅ | ❌ en Excel (0,40 s) | ✅ | ❌ | Descartado |
| pandas_arrow | ✅ | ❌ (0,31–0,42 s) | ✅ | ❌ | Descartado |
| polars_lazy | ✅ | ✅ | ✅ | ✅, pero en el límite: 1964 MB de mediana y una repetición de 2102 MB | Candidato |
| polars_memoria | ✅ | ✅ | ✅ | ❌ | Descartado |
| duckdb_archivo | ❌ en Excel (19,9 s) | ❌ en Excel (3,28 s) | ✅ | ✅ | Descartado para Excel |
| duckdb_tabla | ✅ | ✅ (0,01 s) | ✅ | ✅, con memoria acotada por su tope | **Elegido** |

### Subir el archivo o abrirlo por ruta (1 GB, mediana de 3, equipo en reposo)

| Modo | Tiempo visto por el cliente | Memoria pico del servidor |
|---|---|---|
| Subida multipart (`UploadFile`, como un formulario del navegador) | 12,28 s | 52 MB |
| Subida en bruto (`request.stream()`) | 2,48 s | 51 MB |
| Abrir por ruta | 0,42 s | 51 MB |

- **La subida multipart guarda una copia:** Starlette, la base de FastAPI, copia en la carpeta temporal del sistema (`%TEMP%`) todo archivo de más de 1 MiB antes de que corra el código del endpoint (`SpooledTemporaryFile`, `starlette/formparsers.py`). Es una copia de los datos fuera del control de la herramienta. La copia se borró al terminar: el conteo de `%TEMP%` fue el mismo antes y después.
- **La cifra de "abrir por ruta" es optimista:** el archivo estaba en la caché del sistema porque se había escrito poco antes. Una lectura en frío desde disco no se midió.
- **La conclusión no depende de esa cifra:** subir siempre implica leer el archivo y además copiarlo. Abrir por ruta solo lo lee.

## Conclusiones

1. **pandas no sirve como motor** con 10 millones de filas en este equipo: el perfil supera los 2 GB. Además es el más lento con Excel (56 s para abrir 1 millón de filas con openpyxl).
2. **Polars lazy es el más rápido para el perfil**, pero no tiene un tope de memoria configurable. Con 10 millones de filas en CSV llegó a 1964–2102 MB, justo en el límite.
3. **DuckDB con tabla cumple todos los criterios:**
   - página en 0,01 s y perfil en 0,26–0,40 s con 1 millón de filas;
   - abre Excel de 1 millón de filas en 3,4 s, contra 5,5–7 s con calamine, y con unos 115 MB de memoria contra 850 MB o más;
   - respeta su tope de memoria (`memory_limit`) y pasa a disco cuando hace falta, así que la memoria es predecible en un equipo con otros programas abiertos.
4. **Abrir por ruta** evita la copia en `%TEMP%` y es entre 6 y 30 veces más rápido que subir.

## Limitaciones de esta medición

- **Memoria disponible baja:** unos 2,3 GB. Con más memoria libre, pandas y Polars en memoria podrían completar los casos de 10 millones; el límite refleja el uso real con otros programas abiertos.
- **Perfil sin optimizar:** se calcula igual en todos los motores para que sean comparables (30 conteos por histograma). Con funciones propias de cada motor sería más rápido; los tiempos son un techo.
- **Excel en DuckDB:** `read_xlsx` infiere el tipo de cada columna con la primera fila. Si esa celda está vacía, falla. El spike lo resuelve leyendo las celdas vacías como texto (`empty_as_varchar`) y convirtiendo los tipos a mano. En la herramienta, la detección de tipos tiene que ser propia.
- **Excel en Polars:** `pl.read_excel` necesita la librería `fastexcel`, que no se instaló. El spike lee la hoja directamente con python-calamine.
- **Archivos sintéticos:** no tienen problemas reales como codificaciones distintas, separadores raros o encabezados en otra fila.

## Cómo reproducirlo

```bash
cd spikes/01-motor-datos
uv sync
uv run python -c "import duckdb; c = duckdb.connect(); c.execute('INSTALL excel')"   # una sola vez, descarga la extensión
uv run generar.py --filas 1000000 --formatos csv,parquet,xlsx --salida archivos/
uv run generar.py --filas 10000000 --formatos csv,parquet --salida archivos/
uv run pytest
MEDIR_DUCKDB_MEMORIA=1500MB uv run medir.py --todo --repeticiones 3 --limite-mb 2000 --salida resultados/resultados.json
uv run medir.py --resumen resultados/resultados.json
uv run python -m subida.medir_subida
```

Los archivos generados (`archivos/`) y los resultados crudos (`resultados/*.json`) no se versionan.

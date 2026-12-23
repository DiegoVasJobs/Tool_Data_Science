# Spike 01 — Motor de datos y forma de abrir archivos

**Pregunta:** ¿qué motor de datos debe usar la herramienta para que funcione igual con 100 mil y con 10 millones de filas en un portátil normal? ¿Conviene abrir los archivos subiéndolos desde el navegador o leyéndolos por ruta?

**Respuesta corta:** DuckDB, cargando el archivo en una tabla de DuckDB al abrirlo, con un tope de memoria fijo. Archivos abiertos por ruta desde carpetas permitidas, sin subirlos. Ver [ADR 0002](../../docs/decisiones/0002-motor-de-datos.md) y [ADR 0003](../../docs/decisiones/0003-abrir-archivos.md).

## Equipo y versiones

| | |
|---|---|
| Procesador | Intel Core i5-12450HX (8 núcleos, 12 hilos) |
| Memoria | 15,7 GB en total. Durante la medición principal había **unos 2,3 GB disponibles**, aun después de cerrar programas: la máquina virtual de WSL (1,5 GB) y la memoria comprimida de Windows (2,6 GB) seguían ocupadas. La segunda medición del perfil de pandas se hizo con 5,7 GB disponibles. |
| Sistema | Windows 11, Smart App Control activo |
| Python | 3.11.9 con `uv`. Versiones exactas en [`uv.lock`](uv.lock) |
| Librerías | pandas 3.1.2, pyarrow 27.0.0, Polars 2.2.0, DuckDB 2.0.0, openpyxl 3.1.5, python-calamine 0.11.0 |

DuckDB 2.0.1 no se pudo usar: Smart App Control bloquea su librería nativa. La 2.0.0 sí carga.

## Método

- **Datos ficticios** generados por [`generar.py`](generar.py) con semilla fija. Tienen 6 columnas (entero, decimal, 2 de texto, fecha y booleano) con exactamente un 5 % de nulos por columna.
  - CSV y Parquet: 100 mil, 1 millón y 10 millones de filas.
  - Excel: 100 mil y 1 millón, porque Excel admite como máximo 1.048.576 filas por hoja.
  - El archivo más grande es el CSV de 10 millones de filas, de 523 MB.
- **6 variantes de motor** con la misma interfaz ([`motores/`](motores)):

  | Variante | Qué hace al abrir | Cómo opera |
  |---|---|---|
  | `pandas_c` | Carga el archivo en un DataFrame (lector C; openpyxl para Excel) | En memoria |
  | `pandas_arrow` | Igual, con pyarrow y tipos Arrow (calamine para Excel) | En memoria |
  | `polars_lazy` | Solo prepara la lectura (`scan_*`) | Relee el archivo en cada operación con el motor streaming. Excepciones: Excel se carga entero al abrir, y `muestra` calcula el archivo entero antes de muestrear |
  | `polars_memoria` | Carga en un DataFrame de Polars | En memoria |
  | `duckdb_archivo` | Crea una vista sobre el archivo | Relee el archivo en cada operación (SQL) |
  | `duckdb_tabla` | Copia el archivo a una tabla de DuckDB | SQL sobre la tabla; DuckDB pasa a disco si supera su tope |

- **5 operaciones** que la herramienta va a necesitar:
  - **filas:** contar filas;
  - **perfil:** tipo, nulos, únicos, mín/máx, media, histograma de 30 tramos y 10 valores más frecuentes;
  - **página:** 100 filas ordenadas por monto;
  - **agrupar:** suma por categoría;
  - **muestra:** 10 mil filas al azar.
- **El perfil usa el mismo algoritmo en todos los motores.** El histograma son 30 conteos "valor ≥ borde" sobre los mismos bordes. La primera versión de pandas ordenaba la columna entera; se corrigió y se volvió a medir.
- **Corrección antes que velocidad:** [`tests/test_coinciden.py`](tests/test_coinciden.py) comprueba dos cosas:
  - que las 6 variantes dan exactamente el mismo perfil, las mismas páginas y las mismas sumas en los 3 formatos (18 combinaciones);
  - que la referencia coincide con un cálculo independiente con numpy (mín, máx, media e histograma).
- **Cada caso en un proceso nuevo** ([`medir.py`](medir.py)):
  - se mide por separado el tiempo de abrir y el de la operación;
  - se mide la memoria pico real del intérprete (`peak_wset`). En Windows, el `python.exe` del entorno virtual es un lanzador; [`tests/test_medir.py`](tests/test_medir.py) comprueba que se mide el intérprete real.
- **Límite de 2.000 MB por caso,** fijado por la memoria disponible del equipo. Un caso cuenta como completo solo si **terminó y su pico no pasó 2.000 MB**. Un vigilante corta el proceso si lo ve pasar el límite. Como muestrea cada 0,2 s, el pico que informa el proceso también se compara con el límite.
- **DuckDB con `memory_limit` de 1500 MB** (`MEDIR_DUCKDB_MEMORIA=1500MB`; DuckDB lo muestra como 1,3 GiB), para que pase a disco antes de que lo corten. Ese tope cubre la memoria de trabajo de DuckDB, no todo el proceso: el pico del proceso llegó a 1616 MB. Las filas medidas con la versión actual de `medir.py` registran el tope y el límite (`duckdb_memoria`, `limite_mb`). La medición principal se hizo antes de agregar esos campos, con los valores del comando de la sección "Cómo reproducirlo".
- **3 repeticiones por caso** y se muestra la mediana. La medición principal fueron 720 casos en 38 minutos. Después se repitió el perfil de pandas: 16 casos (2 variantes × 8 combinaciones de formato y tamaño), 48 repeticiones. La mayor diferencia entre repeticiones fue de 1,42 veces, en una operación de 0,4 s.
- **Resultados crudos versionados:** [`resultados/resultados.json`](resultados/resultados.json) y [`resultados/subida.json`](resultados/subida.json). Todas las tablas salen de `uv run medir.py --resumen resultados/resultados.json --limite-mb 2000` ([`resultados/resumen.txt`](resultados/resumen.txt)).

Criterios fijados **antes** de medir:
- **Con 1 millón de filas:** perfil en menos de 3 s, página en menos de 300 ms (con el archivo ya abierto) y memoria pico por debajo de 2 GB.
- **Con 10 millones:** completar todas las operaciones.

## Resultados

"No completó" significa que el proceso superó los 2.000 MB en las 3 repeticiones. "(2/3 completas)" significa que superó el límite en una de ellas.

### Abrir el archivo (segundos)

| Motor | CSV 1 M | Parquet 1 M | Excel 1 M | CSV 10 M | Parquet 10 M |
|---|---|---|---|---|---|
| pandas_c | 0,77 | 0,21 | 54,86 | 6,45 | 1,44 |
| pandas_arrow | 0,06 | 0,09 | 6,99 | 0,43 | 0,24 |
| polars_lazy | 0,00 | 0,00 | 5,62 | 0,00 | 0,00 |
| polars_memoria | 0,05 | 0,04 | 5,54 | 0,33 | 0,12 |
| duckdb_archivo | 0,10 | 0,03 | 0,09 | 0,08 | 0,03 |
| duckdb_tabla | 0,19 | 0,16 | 3,42 | 0,73 | 0,30 |

Las variantes "lazy" y "archivo" casi no hacen nada al abrir: pagan la lectura en cada operación.

### Perfil de columnas, solo la operación (segundos / memoria pico del proceso)

| Motor | CSV 1 M | Parquet 1 M | Excel 1 M | CSV 10 M | Parquet 10 M |
|---|---|---|---|---|---|
| pandas_c | 1,58 s / 422 MB | 1,59 s / 397 MB | 1,55 s / 919 MB | **no completó** | **no completó** |
| pandas_arrow | 1,56 s / 420 MB | 1,53 s / 382 MB | 1,51 s / 1021 MB | **no completó** | **no completó** |
| polars_lazy | 0,23 s / 441 MB | 0,19 s / 373 MB | 0,10 s / 852 MB | 2,19 s / 1956 MB **(2/3 completas)** | 1,21 s / 1784 MB |
| polars_memoria | 0,42 s / 429 MB | 0,35 s / 388 MB | 0,29 s / 851 MB | **no completó** | **no completó** |
| duckdb_archivo | 0,97 s / 287 MB | 0,92 s / 235 MB | 19,89 s / 219 MB | 4,81 s / 1467 MB | 2,67 s / 1533 MB |
| duckdb_tabla | 0,40 s / 302 MB | 0,26 s / 299 MB | 0,28 s / 303 MB | 3,05 s / 1561 MB | 2,81 s / 1616 MB |

Las filas de pandas son la segunda medición, ya con el histograma corregido. Con 10 millones no completó ninguna de las 12 repeticiones (2 variantes × 2 formatos × 3).

### Página de 100 filas ordenada, solo la operación (segundos / memoria pico)

| Motor | CSV 1 M | Parquet 1 M | Excel 1 M | CSV 10 M | Parquet 10 M |
|---|---|---|---|---|---|
| pandas_c | 0,26 s / 273 MB | 0,23 s / 279 MB | 0,40 s / 781 MB | 3,14 s / 1762 MB | 3,20 s / 1780 MB |
| pandas_arrow | 0,42 s / 331 MB | 0,41 s / 275 MB | 0,31 s / 1021 MB | **no completó** | **no completó** (pico de 2014 a 2096 MB) |
| polars_lazy | 0,05 s / 201 MB | 0,04 s / 159 MB | 0,01 s / 851 MB | 0,38 s / 830 MB | 0,11 s / 792 MB |
| polars_memoria | 0,08 s / 310 MB | 0,09 s / 258 MB | 0,07 s / 851 MB | **no completó** | **no completó** |
| duckdb_archivo | 0,14 s / 119 MB | 0,08 s / 87 MB | 3,28 s / 64 MB | 0,61 s / 320 MB | 0,16 s / 298 MB |
| duckdb_tabla | 0,01 s / 167 MB | 0,01 s / 142 MB | 0,01 s / 117 MB | 0,05 s / 671 MB | 0,05 s / 779 MB |

`polars_memoria` y pandas ordenan la tabla entera para sacar una página. DuckDB y Polars lazy optimizan `ORDER BY ... LIMIT` para quedarse solo con las primeras filas: buena parte de los 0,01 s de `duckdb_tabla` viene de esa optimización.

Las tablas de las 5 operaciones, con abrir y con abrir + operación, están en [`resultados/resumen.txt`](resultados/resumen.txt).

### Evaluación con los criterios

| Motor | Perfil 1 M < 3 s | Página 1 M < 300 ms | Memoria 1 M < 2 GB | Completa 10 M | Resultado |
|---|---|---|---|---|---|
| pandas_c | ✅ | ❌ en Excel (0,40 s) | ✅ | ❌ perfil | Descartado |
| pandas_arrow | ✅ | ❌ (0,31–0,42 s) | ✅ | ❌ perfil y página | Descartado |
| polars_lazy | ✅ | ✅ | ✅ | ❌ perfil del CSV en 1 de 3 repeticiones (2102 MB) | En el límite |
| polars_memoria | ✅ | ✅ | ✅ | ❌ perfil y página | Descartado |
| duckdb_archivo | ❌ en Excel (19,9 s) | ❌ en Excel (3,28 s) | ✅ | ✅ | Descartado para Excel |
| duckdb_tabla | ✅ | ✅ (0,01 s) | ✅ | ✅ (pico máximo 1616 MB) | **Elegido** |

### Subir el archivo o abrirlo por ruta (1 GB)

Los datos de la tabla son los de la corrida versionada en [`resultados/subida.json`](resultados/subida.json), con la mediana de 3. El rango es el de las tres corridas que se hicieron:

| Modo | Tiempo visto por el cliente | Rango en 3 corridas | Memoria pico del servidor |
|---|---|---|---|
| Subida multipart (`UploadFile`, como un formulario del navegador) | 17,12 s | 12,3–19,3 s | 53 MB |
| Subida en bruto (`request.stream()`) | 7,13 s | 2,5–10,4 s | 51 MB |
| Abrir por ruta | 0,39 s | 0,39–0,42 s | 51 MB |

- **La subida multipart deja una copia temporal:** Starlette, la base de FastAPI, copia en la carpeta temporal del sistema (`%TEMP%`) todo archivo de más de 1 MiB antes de que corra el código del endpoint (`SpooledTemporaryFile` en `starlette/formparsers.py`). Es una copia de los datos fuera del control de la herramienta. [`subida/medir_subida.py`](subida/medir_subida.py) cuenta las entradas nuevas de `%TEMP%` después de medir: hubo 0, así que la copia se borra al terminar la petición.
- **La subida varía mucho entre corridas,** porque depende de la escritura en disco. Abrir por ruta es estable.
- **La cifra de "abrir por ruta" es optimista:** el archivo estaba en la caché del sistema. Una lectura en frío desde disco no se midió.
- **La conclusión no depende de esa cifra:** subir siempre implica leer el archivo y además copiarlo. Abrir por ruta solo lo lee.
- **El archivo de prueba son bytes aleatorios,** no un CSV. Para medir copias y transporte da igual.

## Conclusiones

1. **pandas no entra en 2 GB** con 10 millones de filas. Con el mismo algoritmo que los demás motores, el perfil superó el límite en las 12 repeticiones, por poco: el vigilante lo cortó con 2002 a 2120 MB. El pico real se desconoce porque el proceso se cortó. Necesita algo más de 2 GB y no tiene forma de limitar su memoria, así que en este equipo, con otros programas abiertos, no es confiable. Además es el más lento para abrir Excel: 55 s para 1 millón de filas con openpyxl.
2. **Polars lazy es el más rápido en el perfil, pero queda en el límite.** Con 10 millones de filas en CSV llegó a 1956–2102 MB y superó el límite en 1 de 3 repeticiones. En la documentación de Polars 2.2 consultada hay opciones para el tamaño de bloque del motor streaming (`Config.set_streaming_chunk_size`) y para la cantidad de hilos (`POLARS_MAX_THREADS`), pero no un tope de memoria total como el `memory_limit` de DuckDB.
3. **DuckDB con tabla cumple todos los criterios:**
   - página en 0,01 s y perfil en 0,26–0,40 s con 1 millón de filas;
   - abre Excel de 1 millón de filas en 3,4 s, contra 5,5–7 s con calamine, y con unos 115 MB de memoria contra 850 MB o más;
   - con 10 millones, el proceso quedó por debajo de 1,7 GB con un tope de 1500 MB.
4. **Abrir por ruta** evita la copia en `%TEMP%`. Con 1 GB tarda 0,4 s, contra 2,5–10 s de la subida en bruto y 12–19 s de la multipart.

## Limitaciones de esta medición

- **Memoria disponible baja:** unos 2,3 GB, aun después de cerrar programas. Con más memoria libre, pandas y Polars en memoria podrían completar los casos de 10 millones. El límite de 2.000 MB refleja la memoria que de verdad quedaba disponible en este equipo.
- **Configuración asimétrica:** DuckDB se configuró con un tope de memoria y pandas y Polars no, porque no ofrecen uno equivalente (ver la conclusión 2). En parte, "DuckDB cumple y Polars queda en el límite" se debe a esa diferencia, y es justamente la propiedad que interesa para la herramienta.
- **Perfil sin optimizar:** el mismo algoritmo en todos los motores, para que sean comparables. Con funciones propias de cada motor sería más rápido. Los tiempos son un techo.
- **Excel en DuckDB:** `read_xlsx` infiere el tipo de cada columna con la primera fila y falla si esa celda está vacía. El spike lo resuelve leyendo las celdas vacías como texto (`empty_as_varchar`) y convirtiendo los tipos a mano. La herramienta necesita su propia detección de tipos.
- **Excel en Polars:** `pl.read_excel` necesita la librería `fastexcel`, que no se instaló. El spike lee la hoja directamente con python-calamine.
- **Valor atípico sin explicar:** `muestra` con Excel de 1 millón en `duckdb_tabla` tarda 5,0 s en total, contra unos 3,4 s en las otras operaciones del mismo archivo.
- **Orden de ejecución:** `pandas_c` corre primero con cada archivo, así que su primera repetición lo lee en frío. La mediana de 3 lo suaviza.
- **`muestra` solo cuenta filas:** la prueba comprueba que devuelve 100 filas, no su contenido.
- **Archivos sintéticos:** no tienen problemas reales como codificaciones distintas, separadores raros o encabezados en otra fila.
- **`medir.py` no reanuda una medición cortada.** `--reemplazar` permite volver a medir algunos casos sin perder el resto.

## Cómo reproducirlo

```bash
cd spikes/01-motor-datos
uv sync
uv run python -c "import duckdb; c = duckdb.connect(); c.execute('INSTALL excel')"   # una sola vez, descarga la extensión
uv run generar.py --filas 1000000 --formatos csv,parquet,xlsx --salida archivos/
uv run generar.py --filas 10000000 --formatos csv,parquet --salida archivos/
uv run pytest
MEDIR_DUCKDB_MEMORIA=1500MB uv run medir.py --todo --repeticiones 3 --limite-mb 2000 --salida resultados/resultados.json
uv run medir.py --resumen resultados/resultados.json --limite-mb 2000
uv run python -m subida.medir_subida
```

Los archivos generados (`archivos/`) no se versionan.

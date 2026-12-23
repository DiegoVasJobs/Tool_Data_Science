# Guía simple de Tool Data Science

Esta guía explica cómo está hecha la herramienta, sin suponer que la persona que lee sabe programar. Cada palabra técnica se explica la primera vez que aparece. Al final hay un glosario en orden alfabético.

Las guías técnicas tienen más detalle y usan los términos sin explicarlos: `tecnica-backend.md`, `tecnica-frontend.md` y `tecnica-infraestructura.md`. El índice está en `README.md`.

## Índice

1. [Qué es la herramienta y qué problema resuelve](#1-qué-es-la-herramienta-y-qué-problema-resuelve)
2. [Las dos partes y por qué todo queda en la computadora](#2-las-dos-partes-y-por-qué-todo-queda-en-la-computadora)
3. [Qué pasa paso a paso en cada acción](#3-qué-pasa-paso-a-paso-en-cada-acción)
4. [Recorrido por cada archivo](#4-recorrido-por-cada-archivo)
5. [Seguridad y privacidad](#5-seguridad-y-privacidad)
6. [Cómo se comprueba que todo funciona](#6-cómo-se-comprueba-que-todo-funciona)
7. [Glosario](#7-glosario)

---

## 1. Qué es la herramienta y qué problema resuelve

Tool Data Science es un programa que se instala en una computadora y se usa desde el navegador (Chrome, Edge u otro). Sirve para mirar y trabajar con datos.

Un **dato** es una pieza de información, por ejemplo «venta de 3 unidades en la región Norte». Los datos suelen estar guardados en archivos o en bases de datos. Una **tabla** es un conjunto de datos ordenado en **filas** (cada fila es un registro, por ejemplo una venta) y **columnas** (cada columna es una característica, por ejemplo la fecha o la región).

El problema que resuelve: abrir un archivo de datos de cualquier tipo y entender rápido qué contiene, sin escribir código. La herramienta permite:

- Abrir archivos (CSV, Excel, JSON, Parquet, Feather, SQLite y DuckDB) y tablas de bases de datos que están en servidores (PostgreSQL, MySQL o MariaDB y SQL Server).
- Ver los datos en una tabla con orden y páginas.
- Ver el **perfil** de cada columna: cuántos datos faltan, cuántos valores distintos hay, el mínimo, el máximo, el promedio y los valores más repetidos.
- Ver **gráficos**: barras, líneas, dispersión e histograma.
- Transformar los datos con **pasos**: filtrar filas, cambiar el tipo de una columna, limpiar vacíos, renombrar, calcular una columna nueva, agrupar, unir con otro archivo y escribir una consulta SQL. Cada paso se agrega a una lista llamada **viaje de los datos**, que se ve como un diagrama.
- Descargar el resultado de cualquier paso (CSV, Parquet o Excel), descargar un script de Python que repite el viaje, y descargar los gráficos como imagen.

Para quién es: una sola persona, que la usa en su propia computadora. Tiene dos usos: herramienta personal de uso diario y muestra de trabajo (portafolio) para empresas de análisis de datos.

Términos de formato que aparecen en esta guía:

- **CSV**: archivo de texto donde cada línea es una fila y los valores se separan con comas. **TSV** es lo mismo pero separado con tabulaciones.
- **JSON**: archivo de texto que guarda datos con nombres, por ejemplo `{"edad": 30}`. **JSON por líneas**: un JSON por cada línea.
- **Parquet** y **Feather**: formatos binarios (no se pueden leer como texto) que guardan tablas de forma compacta y rápida.
- **Excel (.xlsx)**: libro de hojas de cálculo.
- **SQLite** y **DuckDB**: bases de datos que viven dentro de un solo archivo.
- **Base de datos**: programa que guarda tablas y responde preguntas sobre ellas. **Servidor de base de datos**: una base de datos que corre en otra computadora o en un programa aparte, y a la que hay que conectarse con un usuario y una contraseña.

---

## 2. Las dos partes y por qué todo queda en la computadora

### Las dos partes

La herramienta tiene dos partes que se comunican entre sí:

1. **El frontend** (carpeta `frontend/`): es la página que se ve en el navegador. Muestra botones, tablas y gráficos, y recoge lo que la persona hace (por ejemplo, un clic en «Abrir»). No calcula nada sobre los datos. Está escrito en **TypeScript** (una variante de JavaScript, el lenguaje de los navegadores) con la librería **React**, que sirve para armar pantallas con piezas reutilizables llamadas **componentes**.
2. **El backend** (carpeta `backend/`): es un programa que corre en la computadora y hace todo el trabajo con los datos: leer archivos, contar, ordenar, calcular perfiles y armar descargas. Está escrito en **Python** con **FastAPI**, una librería que permite recibir pedidos del navegador y responderlos. Un programa que responde pedidos se llama **servidor**.

Cuando la persona hace algo en la página, el frontend envía un **pedido** al backend por una **API**. Una API es la lista de pedidos que el backend entiende, cada uno con su dirección (por ejemplo `/api/dataset/filas` para pedir filas). El backend responde con datos en formato JSON.

### Por qué están separadas

- El frontend solo se ocupa de mostrar. El backend solo se ocupa de calcular. Cada parte se puede cambiar o probar sin tocar la otra.
- Los cálculos pesados (contar millones de filas) no se pueden hacer en el navegador sin volverlo lento. Los hace el backend con un motor especializado.
- Entre las dos partes hay un **contrato**: una descripción exacta de qué pedidos existen y qué forma tienen las respuestas. El backend genera esa descripción y de ella se generan automáticamente los tipos del frontend (`npm run tipos`). Así, si el backend cambia una respuesta, el frontend lo detecta al compilar y no en uso.

El motor de datos es **DuckDB**: una base de datos pensada para analizar tablas grandes que corre dentro del propio programa. Se eligió porque fue el único de seis motores probados que cumplió todos los criterios de velocidad y memoria con 10 millones de filas (esa prueba está en `spikes/01-motor-datos/`).

### Por qué todo queda en la computadora

- El servidor escucha solo en la dirección `127.0.0.1`, que significa «esta misma computadora». Ninguna otra computadora de la red puede conectarse.
- No se usa ningún servicio externo: ni fuentes de letra de internet, ni analítica, ni redes de distribución de contenido. La página lleva una regla de seguridad (CSP, ver sección 5) que prohíbe pedir cosas a otros sitios.
- Los datos reales, que pueden ser privados, se guardan en la carpeta `datos/`, que el repositorio de código ignora. El repositorio es público (cualquiera puede verlo), así que nunca debe contener datos reales.
- Las contraseñas de bases de datos se guardan en el almacén de credenciales de Windows, no en archivos.

Una prueba automática comprueba que la página no hace ninguna petición fuera de la computadora.

---

## 3. Qué pasa paso a paso en cada acción

Una **petición** es un pedido del navegador al servidor. En todas las acciones siguientes, el navegador envía una petición, el servidor la revisa, trabaja y responde, y la página muestra el resultado.

### 3.1 Al iniciar el programa

1. La persona ejecuta `uv run python -m app` (`uv` es la herramienta que prepara el entorno de Python).
2. El programa lee la configuración: la carpeta de datos (por defecto `datos/`), el puerto (8765) y los límites de tiempo y memoria.
3. Crea un **token**: un texto largo al azar, distinto en cada arranque, que funciona como contraseña de la sesión. Solo la página que el propio servidor entrega lo conoce.
4. Lee el archivo `index.html` del frontend ya compilado y escribe el token dentro.
5. Arranca el servidor en `127.0.0.1:8765`. Con la opción `--abrir`, abre el navegador.

Por eso, después de compilar el frontend de nuevo (`npm run build`) hay que reiniciar el servidor: lee el `index.html` una sola vez, al arrancar.

### 3.2 Antes de cada petición: la revisión de seguridad

Cada petición pasa primero por una revisión que hace el archivo `seguridad/middleware.py`:

1. **Dirección**: el pedido debe venir dirigido a `127.0.0.1:<puerto>` o `localhost:<puerto>`. Si no, se rechaza.
2. **Token**: si el pedido es de la API, debe traer el token en la cabecera `X-TDS-Token`. Si falta o no coincide, se rechaza con el error 401.
3. **Origen**: si el pedido puede cambiar algo (no es solo una lectura), debe venir de la propia página del servidor. Si viene de otra página web, se rechaza.
4. A toda respuesta se le agregan cabeceras de seguridad (reglas que el navegador debe respetar).

Una **cabecera** es información adicional que acompaña a un pedido o a una respuesta, además del contenido principal.

### 3.3 Abrir un archivo

1. En el panel lateral aparece la lista de archivos de la carpeta de datos (`GET /api/archivos`). El servidor recorre la carpeta y solo lista archivos de formatos conocidos.
2. La persona hace clic en un archivo. Si es Excel, SQLite o DuckDB, aparece un selector para elegir la hoja o la tabla.
3. El frontend envía `POST /api/dataset` con el identificador del archivo. El servidor **no acepta rutas escritas por la persona**: el identificador se resuelve contra las carpetas permitidas, y se rechazan rutas absolutas, ocultas o que salgan de la carpeta.
4. El servidor cierra el archivo abierto antes (solo hay uno a la vez), crea una conexión nueva de DuckDB con límites de memoria, y **copia el contenido a una tabla llamada `datos`**. La copia depende del formato: CSV, TSV y Parquet los lee DuckDB directo; JSON y Feather pasan por pasos propios; Excel tiene detección de tipos propia porque DuckDB falla si la primera fila tiene celdas vacías; SQLite y DuckDB se leen en modo solo lectura.
5. Cuando termina de copiar, el servidor **bloquea la conexión**: apaga el acceso a archivos y congela la configuración. Desde ese momento, ninguna consulta puede leer ni escribir archivos del equipo.
6. Responde con el nombre, las columnas (con su tipo) y la cantidad de filas.
7. La página muestra el título, el resumen («N filas · M columnas») y las cuatro pestañas. El foco del teclado pasa al título y un anuncio para lectores de pantalla dice que se abrió el archivo.

### 3.4 Mirar la tabla

1. La pestaña Tabla pide `GET /api/dataset/filas` con la página, la cantidad (100 por página; 25 si hay más de 100 columnas), la columna de orden y la dirección.
2. El servidor ejecuta una consulta que ordena y toma ese trozo (`LIMIT` y `OFFSET`: cuántas filas traer y cuántas saltar). Nunca se envía la tabla completa.
3. El frontend muestra solo ese trozo. Al hacer clic en un encabezado, pide la misma página ordenada por esa columna: el orden lo hace el servidor, no el navegador.
4. Los botones «Anterior» y «Siguiente» piden otra página. Mientras llega la respuesta se siguen mostrando los datos anteriores, para que la tabla no parpadee.

Una **consulta** es una pregunta que se le hace a una base de datos, escrita en un lenguaje llamado **SQL** (por ejemplo «dame las 100 primeras filas ordenadas por fecha»).

### 3.5 Mirar el perfil

1. La pestaña Perfil pide `GET /api/dataset/perfil`.
2. El servidor calcula, para cada columna: cuántos valores faltan, cuántos son distintos, el mínimo, el máximo, el promedio, un **histograma** (cuántos valores caen en cada tramo, 30 tramos) y los 10 valores más frecuentes. Agrupa varias columnas por consulta para ser rápido.
3. Con más de un millón de filas, los valores distintos y los frecuentes de las columnas de texto son **aproximados** (se calculan con métodos que ahorran memoria), y la pantalla lo indica con «≈» y la palabra «aproximado».
4. El perfil de cada paso se calcula una sola vez y se guarda; si dos pedidos llegan a la vez, el segundo espera al primero.

### 3.6 Mirar gráficos

1. En la pestaña Gráficos la persona elige el tipo (barras, líneas, dispersión o histograma), la columna X, la columna Y y la agregación (contar, sumar o promediar). El frontend impide combinaciones inválidas (por ejemplo, dispersión necesita dos columnas numéricas).
2. El frontend envía `GET /api/dataset/grafico`.
3. El servidor devuelve los puntos **ya agregados**: nunca miles de filas. Barras: las 50 categorías mayores. Líneas: hasta 2.000 puntos (si hay más, agrupa por mes o por tramos). Dispersión: hasta 10.000 puntos, con una muestra al azar repetible si hay más. La respuesta indica si es una muestra.
4. El navegador dibuja el gráfico con **ECharts**, una librería de gráficos. Se carga solo cuando se necesita, para que la pantalla inicial sea liviana.
5. Hay un botón «Ver como tabla» con los mismos valores, para quien no puede ver el gráfico, y botones para descargar el gráfico como imagen PNG o SVG. Esas imágenes se generan en el navegador, sin pedir nada al servidor.

### 3.7 Agregar pasos al viaje

Un **paso** es una transformación de la tabla. Tipos: filtrar, cambiar tipo, limpiar vacíos, renombrar, columna calculada, agrupar, unir y consulta SQL.

1. En la pestaña Viaje, «Agregar paso» muestra un formulario. La persona elige el tipo y completa los campos.
2. El frontend valida el formulario (`armarPaso`): por ejemplo, convierte «3,5» en el número 3.5 y rechaza una fecha inexistente. Si algo está mal, muestra una frase y lleva el foco al campo.
3. Si está bien, envía `POST /api/pasos` con el paso como datos estructurados. Los tipos con formulario son modelos cerrados con campos fijos. La excepción es «Consulta SQL»: la persona escribe un `SELECT` que lee el paso anterior (`anterior`), lo que se abrió (`origen`) o un paso ya agregado (`paso_1`…), y el servidor lo revisa antes de ejecutarlo. La pantalla ofrece la lista de columnas y un ejemplo.
4. El servidor convierte el paso en una consulta SQL (en `dominio/pasos.py`), comprobando que cada columna exista en el paso anterior y escribiendo los valores con una función segura (ver sección 5).
5. El servidor crea una **vista** con ese SQL (en una consulta SQL, guarda primero el resultado en una tabla y crea la vista sobre ella, para que el orden no cambie al pasar de página). Una vista es una consulta guardada con nombre que se comporta como una tabla pero no copia datos. Los pasos forman una cadena: `paso_1` se calcula sobre `datos`, `paso_2` sobre `paso_1`, y así. Como son vistas, agregar un paso es rápido y deshacerlo es borrar la vista.
6. El servidor cuenta las filas resultantes y responde con el viaje completo: filas antes y después de cada paso, columnas agregadas y quitadas, y una nota (por ejemplo, cuántos valores no se pudieron convertir y quedaron vacíos).
7. Hay un máximo de 50 pasos y un tiempo máximo de 60 segundos por paso.
8. «Deshacer» borra el último paso. «Quitar todos» borra todos y pide confirmación.
9. Al elegir un paso en la lista o en el diagrama, las pestañas Tabla, Perfil y Gráficos muestran los datos **de ese paso**.

El diagrama del viaje se dibuja con **React Flow** (una librería para dibujar diagramas de cajas y flechas). Solo muestra: no se arrastra ni se conecta. Hay además un gráfico de flujo de filas (Sankey) que muestra cuántas filas se conservan y cuántas se descartan en cada paso.

### 3.8 Unir con otro archivo

1. Se elige el paso «Unir». El formulario pide el otro archivo, su hoja o tabla, la columna de este lado, la columna del otro lado y el tipo de unión (interna: solo filas que coinciden; izquierda: todas las filas de este lado).
2. El frontend pide al servidor las columnas del otro archivo sin abrirlo (`GET /api/archivos/columnas`). Si no se pueden leer, el campo pasa a texto libre y el servidor valida el nombre.
3. Al enviar el paso, el servidor abre el otro archivo en una conexión aparte, comprueba que las columnas de unión existan y tengan tipos compatibles, y copia sus filas a una tabla auxiliar (`aux_N`). El archivo a unir puede tener hasta 10 millones de filas.
4. La vista del paso une la tabla anterior con la auxiliar.
5. Si el resultado tendría más de 50 millones de filas (por ejemplo, porque la columna de unión tiene muchos repetidos), se rechaza con una frase: «La unión multiplica las filas: revise las columnas de unión.».

### 3.9 Conectarse a una base de datos

1. En «Bases de datos» la persona crea una conexión: nombre, motor, servidor, puerto, base, usuario, tipo de cifrado y contraseña.
2. «Probar» envía `POST /api/conexiones/probar`: el servidor se conecta y responde si funcionó, sin guardar nada.
3. «Guardar» envía `POST /api/conexiones`. El servidor guarda la contraseña en el almacén de credenciales de Windows (con la librería `keyring`) y el resto de los datos en un archivo `datos/.tds/conexiones.json`. **La contraseña no va a ese archivo y nunca se devuelve al navegador**: la API solo informa «tiene contraseña: sí o no».
4. Al elegir una conexión, el servidor lista las tablas y vistas (`GET /api/conexiones/<id>/tablas`).
5. Al elegir una tabla se decide: «Toda la tabla» o «Una parte» (las primeras N filas, por defecto un millón). El frontend envía `POST /api/dataset/bd`.
6. El servidor comprueba que la tabla pedida esté en la lista que la propia base entregó (no acepta nombres inventados), se conecta en modo solo lectura y copia la tabla por partes de 50.000 filas a la tabla `datos` de DuckDB. Omite las columnas binarias y avisa si lo hizo.
7. De ahí en adelante, la tabla se trata igual que un archivo abierto.

El **cifrado** protege la comunicación con el servidor para que nadie la lea en el camino. Hay tres modos: cifrada y comprobada (recomendada con servidores remotos), cifrada sin comprobar y sin cifrar. El almacén de credenciales de Windows es el lugar donde el sistema guarda contraseñas de forma protegida.

### 3.10 Descargar algo

Hay tres descargas:

1. **Datos de un paso** (CSV, Parquet o Excel): el frontend envía `GET /api/exportar?formato=...&paso=N` con el token. El servidor crea una carpeta temporal única, escribe el archivo con una conexión aparte que solo puede escribir en esa carpeta, lo envía y **borra la carpeta al terminar el envío**. Solo se permite una exportación a la vez. En CSV, los textos que empiezan con `=`, `+`, `-` o `@` llevan un apóstrofo delante, para que Excel no los trate como fórmulas. En Excel hay un máximo de 1.048.575 filas.
2. **Script de Python**: el servidor genera un texto con código Python que repite el viaje (abre el origen, crea cada paso con el mismo SQL y guarda el resultado en CSV). El frontend lo guarda como archivo `.py`. Las rutas del script son relativas a la carpeta de datos y no incluyen el nombre de usuario de la computadora. Para bases de datos, el script lee la dirección de conexión de una variable de entorno, no la escribe.
3. **Gráfico en imagen**: se genera en el navegador.

El frontend usa `fetch` (la forma de hacer pedidos desde la página) y guarda el resultado con un enlace temporal, porque un enlace común de descarga no llevaría el token y el servidor lo rechazaría.

### 3.11 Cuando algo se tarda o falla

- Toda operación larga tiene un **tiempo máximo** (60 segundos para consultas y pasos, 10 minutos para exportar, 1 hora para copiar una tabla de una base de datos). Al vencer, el servidor interrumpe la operación y responde con una frase.
- Si la persona abre otro archivo mientras algo se calcula, el servidor corta el cálculo anterior.
- Los errores que ve la persona son frases que dicen qué pasó y qué hacer. Nunca incluyen rutas del equipo, contraseñas ni texto interno de las librerías.

---

## 4. Recorrido por cada archivo

Para cada archivo: qué hace y por qué existe, y sus funciones y variables importantes. Una **función** es un bloque de código con nombre que hace una tarea. Una **variable** o **constante** es un nombre que guarda un valor; una constante no cambia durante la ejecución. Una **clase** es un modelo que agrupa datos y funciones relacionadas.

### 4.1 Backend: configuración, errores y arranque (`backend/app/`)

**`__init__.py`**: marca la carpeta como paquete de Python. Solo tiene una descripción. Los demás `__init__.py` (en `api`, `conectores`, `motor`, `seguridad`, `servicios` y `dominio`) cumplen la misma tarea y están vacíos o con una línea.

**`__main__.py`**: es lo que se ejecuta con `python -m app`. Arranca el servidor.
- `main()`: lee las opciones de la línea de comandos (`--puerto`, `--datos`, `--abrir`), crea la configuración y la aplicación, y arranca el servidor en `127.0.0.1`.
- `aislar_keyring_de_pruebas()`: quita una variable de entorno que podría hacer que las contraseñas se guarden en memoria en vez del almacén de Windows. Solo la deja si una variable de pruebas lo permite. Existe para que el servidor real no pueda quedar mal configurado por herencia.
- `_abrir_al_arrancar()`: espera hasta 10 segundos a que el servidor esté listo y abre el navegador.

**`config.py`**: guarda todos los valores de configuración en un solo lugar y los límites que protegen el programa.
- `HOST` = `127.0.0.1`: la única dirección en la que escucha el servidor.
- `PUERTO` = 8765: el puerto por defecto (un puerto es un número que distingue programas que usan la red en la misma computadora).
- `FILAS_BD` = 1.000.000: filas que se copian al elegir «Una parte» de una tabla de base de datos.
- `SEGUNDOS_PASO`, `SEGUNDOS_CONSULTA`, `SEGUNDOS_COLUMNAS`, `SEGUNDOS_EXPORTAR`, `SEGUNDOS_CONSULTA_BD`: tiempos máximos (60, 60, 15, 600 y 3600 segundos).
- `MAX_FILAS_UNION` = 50.000.000 y `MAX_FILAS_ARCHIVO_UNION` = 10.000.000: topes para que una unión no consuma toda la memoria.
- `MAX_EXCEL_DESCOMPRIMIDO` = 2 GiB: tope de tamaño de un Excel una vez descomprimido (un .xlsx es un archivo comprimido y uno malicioso podría ocupar mucho más de lo que parece).
- `Config`: clase con todos esos valores más la lista de carpetas permitidas, la carpeta temporal, el token, la memoria máxima de DuckDB (`2GB`) y el disco temporal máximo (`20GB`). Sus propiedades `hosts` y `origenes` dan las direcciones aceptadas.
- `_entero_env()`: lee un número desde una variable de entorno (un valor de configuración fuera del código); si falta o es inválido, usa el valor por defecto.
- `_tiene_comodines()`: detecta `* ? [ ]` en una ruta. DuckDB los toma como patrones y podría abrir varios archivos.
- `cargar_config()`: arma la `Config`. Crea la carpeta de datos si no existe y genera el token con `secrets.token_urlsafe(32)`.

**`errores.py`**: define los errores que el programa espera y la frase que ve la persona.
- `ErrorUsuario`: error base (código 400). Guarda `detalle`, la frase para mostrar.
- `ParametroInvalido` (400): un dato, columna o valor que no sirve.
- `RutaNoPermitida` (403): ruta fuera de las carpetas permitidas.
- `ArchivoNoEncontrado` (404): el archivo o la conexión no existe.
- `SinDataset` (409): no hay archivo abierto, o cambió mientras se calculaba.
- `ArchivoInvalido` (422): el archivo no se pudo leer o el paso no se pudo calcular.
- `ConexionFallida` (502): la base de datos no respondió.
- `Ocupado` (429): demasiadas operaciones iguales a la vez.
- `Cancelada` (409): la persona cortó la operación, por ejemplo canceló una descarga o cambió de vista mientras se cargaban filas, perfil o gráfico. El servidor corta entonces la consulta en curso en vez de terminarla.

**`esquemas.py`**: el contrato de la API. Define con la librería **Pydantic** la forma exacta de cada pedido y cada respuesta. Todo el resto del programa lo importa, y de aquí salen los tipos del frontend.
- Tipos de valores permitidos: `Formato` (los formatos de archivo), `TipoColumna` (entero, decimal, texto, fecha, booleano), `TipoGrafico`, `Agregacion`, `MotorBD`, `ModoCarga`, `Cifrado`, `OperadorFiltro`, `OperadorCalculo`, `FuncionAgregada`, `FormatoExportacion`.
- `MAX_CANTIDAD_FILAS` = 500: máximo de filas por página.
- `MAX_PASOS` = 50: máximo de pasos por archivo, para que el programa no se vuelva lento.
- `MAX_FILAS_EXCEL` = 1.048.575: máximo de filas de una hoja de Excel.
- `PATRON_SERVIDOR`: regla para el nombre del servidor de base de datos (sin comas, barras ni espacios).
- Modelos de datos: `Archivo` (un elemento de la lista), `Columna`, `InfoDataset` (lo que está abierto), `PaginaFilas`, `Perfil` y `PerfilColumna`, `Histograma`, `Frecuente`, `Grafico`, `NuevaConexion` (lleva la contraseña como `SecretStr`, un texto que no se imprime por accidente) y `Conexion` (la misma sin contraseña), `TablaBD`, `AbrirDataset`, `AbrirTablaBD`.
- Modelos de pasos: `PasoFiltrar`, `PasoCambiarTipo`, `PasoLimpiarNulos`, `PasoRenombrar`, `PasoColumnaCalculada`, `PasoAgrupar`, `PasoUnir`, `PasoSQL`. `Paso` es «uno de estos ocho», distinguido por el campo `tipo`.
- `InfoPaso` (el resultado de un paso: filas antes y después, columnas agregadas y quitadas, nota), `Viaje` (origen más pasos), `ScriptPython`, `ErrorRespuesta` y `Mensaje`.
- `respuestas_error()`: documenta qué errores puede dar cada ruta.

**`main.py`**: arma la aplicación completa.
- `crear_app()`: crea el gestor del archivo abierto y el de conexiones, registra las rutas, convierte los errores en respuestas con frase, lee `index.html` una vez, escribe el token en él, sirve los archivos del frontend y agrega la revisión de seguridad.
- `MARCA_TOKEN` = `%TDS_TOKEN%`: el texto de `index.html` que se reemplaza por el token.
- `SIN_INTERFAZ`: la página que se muestra si falta compilar el frontend.
- `mensaje_de_validacion()`: cuando un pedido tiene un dato inválido, arma la frase «Revise el dato «campo»: no es válido.». Nunca repite el valor enviado, porque podría ser una contraseña.

**`openapi.py`**: imprime la descripción de la API (formato OpenAPI). `npm run tipos` la usa para generar los tipos del frontend.

**`preparar.py`**: `main()` instala las extensiones `excel` y `sqlite` de DuckDB. Es la única descarga que hace el programa, es explícita, y se ejecuta una vez (`uv run python -m app.preparar`). `EXTENSIONES` es la lista de extensiones.

### 4.2 Backend: seguridad (`backend/app/seguridad/`)

**`middleware.py`**: un **middleware** es una capa que revisa cada pedido antes de que llegue a las rutas. La clase `ProteccionLocal` hace la revisión de la sección 3.2 y agrega las cabeceras de seguridad.
- `CABECERA_TOKEN` = `x-tds-token`: nombre de la cabecera del token.
- `METODOS_SEGUROS`: `GET`, `HEAD` y `OPTIONS`, que solo leen y no exigen origen.
- `CABECERAS_SEGURIDAD`: el conjunto de reglas de seguridad enviadas al navegador (CSP y otras, ver sección 5).
- `SIN_TOKEN`, `HOST_NO_PERMITIDO`, `ORIGEN_NO_PERMITIDO`, `ERROR_INESPERADO`: las frases de los rechazos 401, 400, 403 y 500.
- `__call__()`: recibe cada pedido, lo revisa, agrega cabeceras a la respuesta y, si ocurre un error no previsto, registra solo el tipo de error y responde con una frase genérica.
- `_rechazo()`: decide si rechazar, en el orden dirección, token, origen.
- `_token_valido()`: compara el token recibido con el real usando `compare_digest`, una comparación que tarda lo mismo aunque difiera la primera letra o la última (así no se puede adivinar el token por el tiempo de respuesta).

### 4.3 Backend: motor de datos (`backend/app/motor/`)

**`conexion.py`**: crea y protege la conexión de DuckDB.
- `abrir_conexion()`: crea una conexión en memoria, sin descarga automática de extensiones, con límite de memoria y de disco temporal.
- `bloquear()`: apaga el acceso a archivos y congela la configuración de la conexión. Se llama después de cargar los datos.
- `vaciar_temporal()`: borra los archivos temporales de DuckDB (nunca si esa carpeta es una carpeta de datos permitida).
- `_fraccion_de_memoria()`: reduce el límite de memoria a una fracción, para conexiones auxiliares.
- `tipo_contrato()`: traduce el tipo de DuckDB (por ejemplo `BIGINT`) al tipo simple de la API (por ejemplo `entero`).
- `normalizar()`: convierte el valor de una celda a algo que JSON pueda llevar: fechas como texto `AAAA-MM-DD`, números infinitos o NaN como vacío.
- `para_mostrar()`: lo mismo, y además recorta los textos de más de 10.000 caracteres para no mandar páginas enormes al navegador. El dato guardado no cambia.
- `_UNIDADES_BYTES`: tabla de unidades (B, KiB, MiB, GiB, TiB) para interpretar el límite de memoria.

**`corte.py`**: permite cortar un trabajo largo desde otro hilo (un hilo es una línea de ejecución que corre en paralelo a otras).
- `Corte`: guarda las conexiones de una tarea. `interrumpir()` pide a DuckDB que corte la consulta. `cancelar(motivo)` marca la tarea como cancelada. `comprobar()` lanza `CorteSolicitado` si se pidió cortar. `vigilar(segundos, intervalo, cancelado)` arranca un hilo que, al vencer el tiempo o cuando llega el aviso `cancelado` (la persona canceló la descarga), repite la interrupción hasta que la tarea termina. Se repite porque DuckDB ignora una interrupción si la consulta aún no empezó.
- `CorteSolicitado`: el error que avisa «hay que terminar este trabajo».

**`aislado.py`** y **`proceso_sql.py`**: ejecutan una consulta SQL escrita a mano en un programa aparte.
- Ese programa lee primero el texto de la consulta y le devuelve su estructura al programa principal, que decide si está permitida.
- Si lo está, el programa principal le pasa copias de las tablas que la consulta lee (solo las columnas que usa) y recibe el resultado.
- Ese programa aparte tiene un máximo de memoria puesto por el sistema operativo. Si la consulta pide más o tarda demasiado, se cierra ese programa y la herramienta sigue funcionando.

### 4.4 Backend: reglas puras (`backend/app/dominio/`)

Son funciones **puras**: dan el mismo resultado con los mismos datos y no tocan archivos ni bases de datos. Por eso son fáciles de probar.

**`nombres.py`**: nombres de archivo seguros.
- `sanear()`: reemplaza todo lo que no sea letra, número, guion o guion bajo por `_` y corta a 80 caracteres.
- `MAX_NOMBRE` = 80: el largo máximo.
- `sin_extension()`: quita la extensión (`.csv`) de un nombre.

**`sql.py`**: escribe SQL de forma segura.
- `ident()`: convierte un nombre de columna en un identificador seguro entre comillas dobles, para que un nombre raro no pueda alterar la consulta.
- `literal()`: convierte un valor que escribió la persona en un valor SQL seguro según el tipo de la columna (texto entre comillas con las comillas internas duplicadas, número validado, fecha validada, etc.), para que nadie pueda colar una orden dañina. Si el valor no sirve, lanza un error con una frase.
- `_texto()`, `_entero()`, `_decimal()`, `_fecha()`, `_booleano()`: las funciones que `literal()` usa para cada tipo.
- `MAX_TEXTO` = 10.000: máximo de caracteres de un texto.
- `mostrar()` y `mostrar_numero()`: preparan valores para mensajes (texto corto de una línea; números con coma decimal y punto de miles).

**`sql_libre.py`** y **`funciones_sql.py`**: revisan una consulta escrita a mano antes de ejecutarla.
- `validar()`: recorre la consulta ya separada en partes y rechaza todo lo que no está en la lista de lo permitido: otras tablas, archivos, funciones que leen la configuración o que pueden dejar el programa ocupado.
- `FUNCIONES`: la lista de funciones permitidas.
- `traducir_error()`: convierte un error de DuckDB en una frase.

**`pasos.py`**: convierte cada paso en una consulta `SELECT` sobre la tabla anterior.
- `sql_de()`: la función principal. Recibe un paso y devuelve su SQL.
- `_filtrar`, `_cambiar_tipo`, `_limpiar_nulos`, `_renombrar`, `_columna_calculada`, `_agrupar`, `_unir`: una función por tipo de paso.
- `columnas_de_union()`: valida una unión y dice qué columnas del otro archivo se agregan y con qué nombre final.
- `sql_no_convertidos()`: consulta que cuenta los valores que quedan vacíos al cambiar de tipo.
- `descripcion()`: la frase del paso en español, por ejemplo «Filtrar: edad mayor que 30».
- `_buscar()` y `_numerica()`: comprueban que la columna exista (y sea numérica cuando hace falta).
- `_nombre_nuevo()`: rechaza nombres vacíos, con caracteres de control o repetidos.
- `_vacio()` y `_no_vacio()`: definen «vacío» como nulo, y en texto también cadena vacía o solo espacios.
- `_expresion_tipo()`: arma la conversión de un tipo a otro, validando el texto antes de convertirlo.
- `_RELACION`: regla que solo permite `datos`, `paso_N` y `aux_N` como origen de una consulta, así un nombre inventado no entra.
- `_OPERADOR_SQL`, `_FUNCION_SQL`: traducen operadores (igual, mayor, contiene) y funciones (conteo, suma, promedio) a SQL.
- `Derecha`: el par «tabla auxiliar y sus columnas» de una unión.

**`script.py`**: arma el texto del script de Python.
- `generar()`: arma el script completo: encabezado, rutas, carga del origen, una vista por paso y escritura del resultado.
- `FuenteArchivo` y `FuenteBD`: describen de dónde sale el origen (un archivo o una tabla de base de datos).
- `PasoDeScript`: un paso más lo que necesita para escribirse.
- `VARIABLE_URL_BD` = `TDS_URL_BD`: nombre de la variable de entorno de la que el script lee la dirección de la base, para no escribirla en el archivo.
- `_carga_de_archivo()` y `_carga_de_bd()`: escriben las líneas que cargan el origen según su formato.
- `_sentencia()`: escribe una consulta partida en líneas legibles.
- `_linea()`: deja un comentario en una sola línea y de máximo 200 caracteres.
- `_nombre_del_script()`: da el nombre `viaje_<nombre>.py`.
- `_requisitos()`: escribe qué librerías extra necesita el script.

### 4.5 Backend: conectores (`backend/app/conectores/`)

Los conectores leen fuentes de datos. No conocen la interfaz.

**`archivos.py`**: lista archivos y resuelve rutas de forma segura.
- `listar()`: recorre las carpetas permitidas sin seguir enlaces que salgan y omite archivos ocultos, de formato desconocido o con comodines.
- `resolver()`: convierte un identificador en una ruta real, rechazando rutas absolutas, ocultas, con `:`, con comodines o que salgan de la carpeta.
- `_es_absoluta()`, `_tiene_glob()`, `_es_oculto_o_temporal()`, `_dentro()`: las comprobaciones que usa `resolver()`.

**`cargar.py`**: el único lugar que conoce todos los formatos y crea la tabla `datos`.
- `cargar()`: crea `datos` según el formato.
- `formato_de()`: decide el formato por la extensión.
- `tablas()`: lista las hojas o tablas de un Excel, SQLite o DuckDB.
- `columnas()`: lee las columnas de un archivo sin abrirlo, con tiempo máximo.
- `no_se_pudo()`: arma el error «No se pudo leer el archivo «nombre»», sin la ruta del equipo.
- `FORMATOS`: tabla de extensión a formato.
- `INTERVALO_CORTE` = 0,2: cada cuántos segundos se repite una interrupción.
- `_cargar_feather()`: lee Feather con la librería `pyarrow`.

**`base_archivo.py`**: SQLite y DuckDB como archivo, siempre en solo lectura.
- `cargar()`: adjunta la base, valida que la tabla pedida exista en su lista, y copia las filas.
- `tablas()` y `columnas()`: lista tablas y lee columnas.
- `tipo_de_base()`: para archivos `.db`, lee los primeros bytes para saber si es SQLite o DuckDB.
- `desechable()`: entrega una conexión temporal de un solo uso; solo una a la vez.
- `crear_datos()`: crea la tabla `datos` desde un origen y convierte las columnas anidadas (listas, estructuras) a texto JSON, porque la tabla de la interfaz solo muestra valores simples.
- `limpiar_desechable()`: borra la carpeta temporal de esas conexiones.
- `_adjuntar()`, `_listar()`, `_es_anidado()`: ayudas internas.
- `ESPERA_DESECHABLE` = 10 s: cuánto espera por la conexión temporal antes de responder «Hay otra lectura en curso».

**`excel.py`**: lee Excel con detección de tipos propia.
- `cargar()`: lee la hoja como texto, decide el tipo de cada columna mirando **todos** los valores, y crea `datos`. DuckDB decidiría mirando solo la primera fila y fallaría si tuviera celdas vacías.
- `hojas()`: lista los nombres de las hojas.
- `columnas()`: decide los tipos con una muestra de 10.000 filas, para responder rápido.
- `_comprobar_tamano()`: suma el tamaño descomprimido del archivo y lo corta si pasa el tope (protege contra archivos comprimidos diseñados para ocupar muchísimo).
- `FILAS_MUESTRA` = 10.000: filas de la muestra de `columnas()`.
- `_ORIGEN_FECHAS_EXCEL` = 1899-12-30: la fecha desde la que Excel cuenta los números que representan fechas.
- `_PALABRAS_BOOLEANAS`: las palabras que se aceptan como sí/no (`true`, `false`, `verdadero`, `falso`, `sí`, `si`, `no`).
- `_Columna`, `_estadisticas()`, `_sondear()`, `_expresion()`: cuentan cuántos valores de cada columna parecen enteros, decimales, fechas o booleanos, y de eso eligen el tipo.

**`bd.py`**: conecta con PostgreSQL, MySQL o MariaDB y SQL Server usando **SQLAlchemy**, una librería que da una sola forma de trabajar con distintos motores.
- `crear_motor()`: arma la conexión. Cada operación abre su conexión y la descarta.
- `parametros_motor()`: define las opciones de cada motor: tiempos, solo lectura y cifrado.
- `listar_tablas()`: devuelve las tablas y vistas, sin los esquemas del sistema.
- `probar()`: ejecuta una consulta mínima y averigua si el usuario podría escribir.
- `copiar_tabla()`: copia la tabla a DuckDB por partes de `FILAS_POR_LOTE` = 50.000 filas.
- `validar_cifrado()`: rechaza combinaciones inseguras, por ejemplo SQL Server con «cifrada y comprobada» en un servidor remoto, porque el controlador no verifica el certificado.
- `certificados_sistema()`: exporta los certificados de confianza de Windows para que PostgreSQL pueda verificar el servidor.
- `es_local()`: dice si el servidor es esta misma computadora.
- `_sin_filtrar()`: cualquier error de una base se reemplaza por una frase fija, para que nunca salgan contraseñas ni datos de conexión.
- `_es_tiempo_agotado()`: reconoce, por el código del error, que venció el tiempo.
- `SEGUNDOS_CONEXION` = 10: espera máxima para conectar.
- `_DRIVERS`: el controlador de cada motor.
- `_a_arrow()`: convierte un lote de filas a **Arrow**, un formato de tabla en memoria que DuckDB lee muy rápido.
- `ResultadoCopia`: resumen de la copia (filas, si hay más, columnas binarias omitidas, nombres renombrados, si el usuario puede escribir).

### 4.6 Backend: servicios (`backend/app/servicios/`)

Los servicios hacen el trabajo. No conocen HTTP.

**`dataset.py`**: el archivo grande y central. La clase `GestorDataset` administra el archivo abierto (uno a la vez), sus pasos y todas las consultas.
- `abrir()` y `abrir_bd()`: abren un archivo o una tabla de base de datos (sección 3.3).
- `cerrar()`: cierra todo, corta las consultas en curso y borra los temporales.
- `filas()`: devuelve una página de filas.
- `perfil()`: devuelve el perfil, calculándolo una sola vez por paso.
- `grafico()`: devuelve los datos de un gráfico.
- `agregar_paso()`, `deshacer_paso()`, `quitar_pasos()`, `viaje()`: manejan los pasos.
- `exportar()`: prepara una descarga de datos (sección 3.10).
- `script()`: arma el script de Python.
- `info()`: devuelve lo que está abierto.
- `_consulta()`: la forma común de hacer cualquier lectura: crea un cursor propio, lo vigila con tiempo máximo y comprueba al final que el archivo siga siendo el mismo. Un **cursor** es un canal para hacer una consulta sin molestar a otras.
- `_exclusivo_cortando_el_paso()`: toma el candado de abrir y cerrar; mientras espera, corta el paso que se esté creando, para no quedar bloqueado.
- `_cortar_cursores()`: interrumpe las consultas que usan ciertos pasos y espera hasta 30 segundos a que terminen.
- `_crear_paso()`: crea la vista de un paso, cuenta filas y arma el resultado.
- `_traducir_fallo()`: convierte un fallo en una frase (cortado, tiempo agotado, sin memoria, sin disco).
- `_nota_conversion()`: arma «N valores no se pudieron convertir y quedaron vacíos».
- `_ruta_relativa()`: reduce una ruta a «carpeta permitida / ruta dentro de ella» para el script.
- Estado interno: `_con` (la conexión), `_info`, `_fuente` (de dónde salió), `_pasos` (lista de registros de pasos), `_generacion` (un número que cambia cada vez que se abre o cierra algo, para detectar consultas viejas), `_cursores`, `_quitando`, `_corte_del_paso`, `_perfiles`.
- `ESPERA_MAXIMA_CIERRE` = 30 s e `INTERVALO_INTERRUPCION` = 0,2 s: espera máxima y frecuencia de la interrupción.
- Candados: `_lock_abrir` (solo una operación que cambia el archivo a la vez) y `_estado` (protege las variables compartidas entre hilos).

**`perfil.py`**: calcula el perfil con pocas consultas grandes.
- `perfilar()`: arma el perfil completo.
- `histograma()` y `bordes()`: calculan los 31 bordes de 30 tramos de igual ancho y cuentan los valores de cada tramo.
- `numerico()`: expresión que toma una columna como número y descarta infinitos y NaN.
- `TRAMOS` = 30, `TOP_FRECUENTES` = 10: tramos del histograma y cantidad de valores frecuentes.
- `UMBRAL_APROXIMADO` = 1.000.000: filas a partir de las cuales se usan cálculos aproximados.
- `LOTE_AGREGADOS` = 100 y `LOTE_DETALLE` = 50: columnas por consulta.
- `CELDAS_UNPIVOT` = 3.000.000: con tablas más chicas se usa un método, con las más grandes otro, porque cada uno es más rápido en su caso.
- `_agregados()`, `_unicos()`, `_histogramas()`, `_frecuentes()`, `_lotes()`: calculan cada parte del perfil por tandas de columnas.

**`grafico.py`**: prepara los datos agregados de los gráficos.
- `graficar()`: valida columnas y combinación, y pide el tipo correspondiente.
- `_barras()`, `_lineas()`, `_dispersion()`, `_histograma()`: una función por tipo de gráfico.
- `MAX_CATEGORIAS` = 50, `MAX_PUNTOS_LINEA` = 2.000, `MAX_PUNTOS_DISPERSION` = 10.000: límites para que el gráfico siga siendo legible y rápido.
- `SEMILLA_MUESTRA` = 42: número fijo para que la muestra al azar sea la misma cada vez.
- `_columna()`, `_y_numerica()`, `_valor_agregado()`, `_puntos()`: ayudas de validación y de armado.

**`pasos.py`**: ayudas para crear pasos.
- `describir()`: lee las columnas y tipos de una vista.
- `contar()`: cuenta las filas.
- `comprobar_union()`: cuenta con un tope para detectar a tiempo que una unión multiplica las filas.
- `copiar_archivo()`: copia las filas del otro archivo a la tabla auxiliar en una conexión aparte.
- `limpiar_union()`: borra su carpeta temporal.
- `MSG_UNION_MULTIPLICA`: la frase de la unión que multiplica filas.

**`conexiones.py`**: `GestorConexiones` guarda, lista, prueba y borra conexiones a bases de datos.
- `crear()`: genera un identificador al azar, guarda la contraseña en el almacén de Windows y el resto en `conexiones.json`.
- `listar()`, `borrar()`, `probar()`, `tablas()`.
- `preparar_carga()`: comprueba que la tabla pedida exista en la lista de la base y devuelve la función que la copia.
- `SERVICIO_KEYRING` = `tool-data-science`: el nombre bajo el cual se guardan las contraseñas.
- `MAX_OPERACIONES_BD` = 4: pruebas y listados simultáneos permitidos.
- `_con_cupo()`: toma uno de esos 4 lugares o responde «ocupado».
- `_leer()` y `_escribir()`: leen y escriben el archivo de conexiones (se escribe en un temporal y se reemplaza, para no dejarlo a medias).
- `_contrasena()`, `_guardar_contrasena()`, `_borrar_contrasena()`: usan el almacén de Windows.
- `CargaBD`: lo necesario para abrir una tabla: nombre, tabla, función de copia y origen.

**`exportar.py`**: escribe datos a CSV, Parquet o Excel.
- `tomar_cupo()` y `liberar_cupo()`: permiten una sola exportación a la vez. Si hay otra, el pedido espera hasta 2 segundos (`SEGUNDOS_ESPERA_CUPO`), por si la anterior está terminando, y después responde «ocupado». Solo un pedido puede esperar; los demás reciben «ocupado» de inmediato.
- `reservar_salida()` y `borrar_salida()`: crean y borran la carpeta temporal de la descarga.
- `abrir_escritor()`: abre una conexión que solo puede escribir en esa carpeta.
- `escribir()`: escribe el archivo.
- `ArchivoExportado`: lleva la ruta y un temporizador de 600 segundos. Al terminar el envío o al vencer el tiempo, libera el cupo y borra la carpeta.
- `comprobar_filas()`: rechaza Excel si hay más de 1.048.575 filas.
- `nombre_descarga()`: arma `<archivo>_paso<N>.<formato>`.
- `_seleccion_csv()`: agrega el apóstrofo a textos y encabezados peligrosos y numera encabezados repetidos.
- `TIPOS`: el tipo de contenido de cada formato.
- `SEGUNDOS_MAX_ENVIO` = 600 y `MINUTOS_RESTO` = 15: tiempo máximo de la descarga, y antigüedad desde la cual una carpeta de exportación se considera sobrante de una ejecución cortada.

**`sesiones.py`**: guarda y reabre «sesiones». Una sesión es una receta: qué archivo o tabla se abrió y la lista de pasos, sin los datos ni las contraseñas. Cada una es un archivo `.json` en `datos/.tds/sesiones/`, con un nombre al azar.
- `guardar()`, `listar()`, `renombrar()` y `borrar()`: lo que dicen. Si un archivo de la carpeta está dañado, la lista lo omite.
- `exportar()` e `importar()`: sacan y meten la receta como archivo, para llevarla a otra computadora. Al importar no se comprueba nada del origen: se comprueba al abrir.
- `abrir()`: vuelve a abrir el archivo (solo dentro de las carpetas permitidas) o la tabla de la base, y repite los pasos en orden. Si un paso ya no funciona (por ejemplo, el archivo cambió), se detiene y avisa cuántos pasos se aplicaron y por qué falló el siguiente.

**`formato.py`**: `miles()` escribe un entero con punto de miles desde 5 cifras (`10.000`), igual que la interfaz.

### 4.7 Backend: rutas (`backend/app/api/`)

Cada archivo define rutas. Una **ruta** es una dirección de la API con la función que la atiende. No tienen lógica: reciben el pedido, lo validan, llaman a un servicio y devuelven la respuesta.

- **`archivos.py`**: `listar` (`GET /api/archivos`), `tablas` (`GET /api/archivos/tablas`), `columnas` (`GET /api/archivos/columnas`).
- **`dataset.py`**: `abrir` (`POST /api/dataset`), `abrir_bd` (`POST /api/dataset/bd`), `actual`, `filas`, `perfil` y `grafico`. Define `PASO`, el parámetro que elige de qué paso se piden los datos (de 0 a 50).
- **`cancelable.py`**: `correr_cancelable` corre una función del servicio en un hilo y, si el navegador cancela el pedido, avisa al servicio para que corte la consulta de DuckDB. Lo usan `filas`, `perfil`, `grafico` y `exportar`.
- **`conexiones.py`**: `listar`, `crear`, `probar`, `borrar` y `tablas`. Define `ID`, el identificador de conexión (de 1 a 64 caracteres).
- **`pasos.py`**: `viaje`, `agregar`, `deshacer`, `quitar_todos` y `script`.
- **`exportar.py`**: `exportar` responde con el archivo y, al terminar el envío, borra la carpeta temporal. `TIPOS_DE_ARCHIVO` documenta los tres tipos de contenido.

### 4.8 Frontend: arranque, estado y cliente

**`index.html`** (en `frontend/`): la página base. Contiene la marca del token y el espacio donde React dibuja todo.

**`src/main.tsx`**: punto de entrada. Agrega el icono de la página y dibuja `App` dentro del espacio de `index.html`.

**`src/App.tsx`**: componente raíz y dueño del estado de «qué está abierto».
- `abrir()` y `abrirBD()`: abren un archivo o una tabla de base de datos.
- `abrirOrigen()`: el flujo común de apertura: avisa «Abriendo…», espera la respuesta, guarda lo abierto o muestra el error.
- `elegirPaso()`: guarda qué paso se está mirando.
- `saltarAlContenido()`: lleva el foco al contenido desde el enlace «Ir al contenido».
- Variables de estado: `abierto` (lo abierto, con un `numero` que sube en cada apertura), `apertura` (libre, abriendo o error), `eleccion` (paso elegido), `archivos` y `conexiones` (las listas), `archivosPlegado` y `basesPlegado` (paneles plegados en celular).
- `indicePaso`: el paso que se muestra; si no se eligió ninguno, el último.
- `TITULO_BASE`: el título de la pestaña del navegador.
- `listasCargadas`: verdadero cuando las dos listas ya respondieron; la pantalla espera a eso para no mover elementos al cargar.

**`src/index.css`**: todos los estilos (colores, tamaños, posiciones). Usa variables para el tema claro y el oscuro.
- `--fondo`, `--superficie`, `--texto`, `--texto-secundario`, `--borde`: los colores base.
- `--acento`: el color de botones y del contorno de foco.
- `--error` y `--error-fondo`: colores de los errores.
- `--grafico-*`: colores de los gráficos.
- `--espacio-1` a `--espacio-5` (4 a 24 píxeles) y `--radio` (8 px): espaciado y esquinas.

**`src/assets/favicon.svg`**: el icono de la pestaña.

**`src/api/cliente.ts`**: la única parte del frontend que habla con el servidor.
- `api`: un objeto con una función por pedido (`archivos`, `abrir`, `filas`, `perfil`, `grafico`, `viaje`, `agregarPaso`, `exportar`, etc.).
- `leerToken()`: lee el token desde la página. Si la marca no fue reemplazada (modo desarrollo), devuelve vacío.
- `pedirRespuesta()`: agrega el token a cada pedido y convierte los fallos en un `ErrorApi`.
- `ErrorApi`: error con la frase (`detalle`) y el código (`estado`).
- `MENSAJE_SESION_VENCIDA` y `MENSAJE_SIN_CONEXION`: las frases de los errores 401 y de corte de red.
- `armarRuta()`: agrega los parámetros a la dirección, omitiendo los vacíos.
- `pedirArchivo()`: pide un archivo y devuelve el contenido y su nombre.

**`src/api/tipos.ts`**: nombres cortos para los tipos del contrato.

**`src/api/esquema.ts`** y **`src/api/openapi.json`**: generados automáticamente desde el backend con `npm run tipos`. No se editan a mano.

### 4.9 Frontend: hooks (`frontend/src/hooks/`)

Un **hook** es una función de React que da a un componente una capacidad con memoria (estado) o que reacciona a cambios.

- **`useCarga.ts`**: `useCarga(clave, cargar)` hace un pedido cuando cambia la clave y devuelve `datos`, `cargando`, `error` y `recargar`. Cancela el pedido anterior si la clave cambia, para que una respuesta vieja no pise a una nueva, y conserva los datos anteriores mientras llega lo nuevo.
- **`useViaje.ts`**: maneja la lista de pasos del archivo abierto. Devuelve el viaje, y las acciones `agregar`, `deshacer` y `quitarTodos`. Si se abre otro archivo mientras una acción está en curso, descarta esa respuesta.
- **`useDescarga.ts`**: maneja una descarga: evita lanzar dos a la vez, anuncia «Preparando la descarga…», guarda el archivo y muestra el error si falla. `cancelar()` corta la descarga cuando la persona pulsa «Cancelar»: no se guarda nada, no se muestra como error y se anuncia «Se canceló la descarga.». También cancela el pedido si el componente desaparece. `MENSAJE_DESCARGA_FALLIDA` es la frase de error por defecto.
- **`useAnunciar.ts`**: `AnunciosContexto` reparte la función `anunciar` a todos los componentes. `useAnunciar()` la entrega y `useAnunciarCuando(texto)` anuncia cuando el texto cambia.
- **`usePaleta.ts`**: lee los colores de los gráficos desde el CSS y los vuelve a leer si el sistema cambia entre tema claro y oscuro.
- **`useAnchoVentana.ts`**: devuelve el ancho de la ventana; los gráficos lo usan para ajustar sus etiquetas en pantallas angostas.

### 4.10 Frontend: lógica sin pantalla (`frontend/src/lib/`)

Son funciones puras, sin React, con sus propias pruebas.

**`formato.ts`**: formato de números y fechas en español.
- `formatearEntero()`, `formatearDecimal()`, `formatearNumero()`: números con coma decimal; el punto de miles aparece desde 5 cifras.
- `textoFilas()` y `textoColumnas()`: «1 fila», «3 filas».
- `formatearPorcentaje()`: porcentaje con un decimal.
- `formatearTamano()`: bytes a KB, MB, GB.
- `fechaIsoALocal()` y `formatearFecha()`: convierten una fecha `AAAA-MM-DD` a la fecha local sin desfase de zona horaria.
- `formatearCompacto()`: números para ejes de gráficos («10 mil», «2,5 M»).
- `formatearCelda()`: texto de una celda según su tipo; un valor vacío da `null`, para dibujarlo como «—».
- `formatearUnicos()`: agrega «≈» si el número es aproximado.
- `etiquetaTabla()`: dice si el formato tiene «Hoja» o «Tabla».
- `ETIQUETA_TIPO`: el nombre en español de cada tipo de columna.

**`paleta.ts`**: colores de los gráficos.
- `Paleta`: el conjunto de colores.
- `PALETA_CLARA` y `PALETA_OSCURA`: los valores de cada tema, iguales a los de `index.css` (una prueba lo comprueba).
- `leerPaleta()`: lee los colores actuales desde el CSS.

**`graficos.ts`**: qué combinaciones de gráfico son válidas.
- `columnasX()` y `columnasY()`: qué columnas se pueden usar según el tipo.
- `agregacionesPermitidas()`: qué agregaciones aplican.
- `explicarFalta()`: la frase de lo que falta para poder dibujar.
- `normalizarControles()`: corrige una combinación para que siempre sea válida.
- `esValido()`: dice si la combinación es válida.
- `usaYOpcional()`: dice si el tipo admite no elegir columna Y (barras y líneas, que entonces cuentan filas).
- `Controles`: los cuatro valores elegidos (tipo, X, Y, agregación).

**`opcionesGrafico.ts`**: arma las opciones que ECharts necesita para dibujar.
- `construirOpciones()`: opciones según el tipo de gráfico.
- `construirOpcionesMini()`: las del mini histograma del perfil.
- `tituloGrafico()`, `etiquetaY()`, `descripcionGrafico()`: el título, el nombre del eje vertical y la descripción para lectores de pantalla.
- `esAnchoEstrecho()`: dice si la ventana mide menos de 500 píxeles.
- `GROSOR_MAX_BARRA` = 24, `GROSOR_LINEA` = 2, `TAMANO_PUNTO` = 10, `RADIO_BARRA` = 4: tamaños de barras, líneas y puntos.
- `ANCHO_ESTRECHO` = 500: ancho bajo el cual las etiquetas de las barras se inclinan.

**`conexion.ts`**: reglas de las conexiones a bases de datos.
- `MOTORES` y `NOMBRE_MOTOR`: los tres motores y sus nombres.
- `puertoPorDefecto()`: 5432, 3306 o 1433.
- `puertoAlCambiarMotor()`: cambia el puerto al cambiar de motor, salvo que la persona ya haya escrito uno.
- `esServidorLocal()`: dice si el servidor es esta computadora (misma regla que el backend).
- `opcionesCifrado()` y `cifradoPosible()`: qué modos de cifrado se ofrecen según el motor y el servidor.
- `validarServidor()`, `validarPuerto()`, `validarFilas()`: validan lo escrito y devuelven una frase si algo está mal.
- `descripcionConexion()`: texto de una línea que describe la conexión.
- `filtrarTablas()` y `etiquetaTablaBD()`: buscador de tablas y su nombre `esquema.tabla`.
- `cuerpoAbrirBD()`: arma el pedido de abrir una tabla.
- `FILAS_POR_DEFECTO` = 1.000.000 y `FILAS_MAXIMO` = 1.000.000.000: las filas por defecto y el máximo que acepta el servidor.
- `SERVIDOR_POR_DEFECTO` = `127.0.0.1`.

**`anuncios.ts`**: los mensajes para lectores de pantalla. Guarda el texto de la región viva (una zona oculta de la página que el lector lee en voz alta cuando cambia) fuera de React, para que anunciar algo no obligue a redibujar toda la página.
- `anunciar()`: escribe el mensaje después de esperar 400 ms (`RETARDO_ANUNCIO_MS`); si llegan varios seguidos, solo se lee el último. Un aviso de menor importancia (como «está tardando») se marca `siLibre` y no reemplaza un mensaje que todavía no se leyó.
- `escribirAnuncio()`: escribe el mensaje de inmediato. Si es igual al anterior, vacía la zona y lo vuelve a escribir 100 ms después (`REPETICION_ANUNCIO_MS`), porque si el texto no cambia el lector no lo repite.
- `suscribirAnuncios()` y `leerAnuncio()`: permiten que `RegionViva` se entere de cada mensaje nuevo.
- `reiniciarAnuncios()`: borra lo pendiente y vacía la zona.

**`descarga.ts`**: guardar archivos desde el navegador.
- `guardarArchivo()`: crea un enlace temporal, lo «hace clic» y lo retira.
- `nombreDeContentDisposition()`: lee el nombre del archivo desde la cabecera de la respuesta.
- `limpiarNombre()`: cambia por `_` los caracteres que Windows no permite en nombres.
- `nombreDescarga()`: arma `<archivo>_<sufijo>.<extensión>`.
- `ErrorDescarga`: error con frase lista para mostrar.
- `RETRASO_REVOCAR_MS` = 10.000: tiempo que el enlace temporal sigue activo, porque algunos navegadores leen el archivo mientras descargan.
- `ExportadorGrafico`: lo que un gráfico debe saber hacer para exportarse: entregar un PNG o un SVG. Los dos se entregan como **promesa** (un resultado que llega un momento después), para no congelar la página mientras se arma la imagen. El PNG llega como **Blob** (un bloque de datos binarios en el navegador).

**`viaje.ts`**: datos derivados del viaje, para el diagrama y el gráfico de flujo.
- `construirDiagrama()`: arma los nodos (cajas) y arcos (flechas).
- `datosSankey()` y `opcionesSankey()`: preparan el gráfico de flujo de filas.
- `descartadas()`: filas que un paso quitó (nunca negativo; una agrupación no cuenta como descarte).
- `cambioDeFilas()` y `queSucedio()`: frases como «3 filas descartadas».
- `encabezadoPaso()`: «Origen» o «Paso 2 de 3: …».
- `formaDelPaso()`: filas y columnas tras un paso.
- `filasFlujo()`: filas de la tabla alternativa del Sankey.
- `altoDiagrama()`: alto necesario para que todos los nodos se vean completos.
- `etiquetaCorta()` y `descripcionSankey()`: etiquetas breves y descripción para lectores de pantalla.
- `ALTO_NODO` = 92, `SEPARACION_NODOS` = 40, `MARGEN_DIAGRAMA` = 24: medidas del diagrama en píxeles.
- `OPACIDAD_ENLACES` = 0,8 y `OPACIDAD_DESCARTADAS` = 0,85: transparencia de los enlaces del Sankey, elegida para que se distingan del fondo.

**`pasos.ts`**: el formulario de «Agregar paso».
- `armarPaso()`: valida el formulario y devuelve el paso listo para enviar o una frase de error con el campo que debe recibir el foco.
- `borradorInicial()`: valores iniciales del formulario para cada tipo.
- `convertirValor()`: convierte lo escrito al tipo de la columna (números con coma o punto, booleanos «sí»/«no», fechas `AAAA-MM-DD` válidas).
- `ayudaValor()`: la frase que explica cómo escribir un valor de cada tipo.
- `operadoresFiltro()`: qué condiciones tienen sentido para cada tipo de columna.
- `necesitaValor()`: dice si la condición necesita un valor (las de vacío no).
- `tipoDestinoPorDefecto()`: elige un tipo de destino distinto del actual.
- `esNumerica()`: dice si un tipo es entero o decimal.
- `Borrador`: todos los campos posibles del formulario.
- `CAMPOS_PASO`: los identificadores de los campos, para llevar el foco a ellos.
- `ErrorFormulario`: el campo con error y su frase.
- `TIPOS_PASO` y `ETIQUETA_*`: los siete tipos y los textos de los selectores.

### 4.11 Frontend: componentes (`frontend/src/componentes/`)

Un **componente** es una pieza de pantalla. Los datos que recibe se llaman **props**.

- **`Estado.tsx`**: tres piezas de estado. `Cargando` muestra «Cargando…» con una rueda decorativa. `MensajeError` muestra el error y el botón «Intentar de nuevo» (no si es error 401, porque recargar no ayuda). `Vacio` muestra un texto cuando no hay datos. `AvisoTardanza` aparece solo si una carga pasa de 1 segundo y explica que puede llevar unos segundos.
- **`PanelArchivos.tsx`**: la lista de archivos del lateral. Cada archivo es un botón que muestra carpeta, formato y tamaño. `SelectorHoja` pide las hojas o tablas de un archivo y las ofrece antes de abrir. `FORMATO` traduce la extensión a un nombre legible.
- **`PanelSesiones.tsx`**: la sección «Sesiones»: lista de sesiones guardadas con «Abrir», «Renombrar», «Exportar» y «Borrar» (con confirmación), y el botón «Importar sesión». Una sesión importada lleva la etiqueta «Importada» y pide confirmar antes de abrirse (hasta la primera vez que se abre). Los errores se ven junto a la sesión afectada y los mensajes de estado se quitan solos a los 8 segundos. Lleva el foco al lugar correcto después de cada acción.
- **`GuardarSesion.tsx`**: el botón «Guardar sesión» que pide un nombre y guarda lo abierto con sus pasos.
- **`lib/sesiones.ts`**: funciones simples: valida el nombre, comprueba que el archivo importado no pase de 1 MB y arma los textos de la lista.
- **`PanelBasesDatos.tsx`**: la sección «Bases de datos»: lista de conexiones, botón «Nueva conexión», confirmación de borrado y aviso del resultado. Lleva el foco al lugar correcto después de cada acción.
- **`FormularioConexion.tsx`**: formulario para crear una conexión. Guarda la contraseña solo en memoria mientras el formulario está abierto y la borra al guardar o cancelar. `validar()` revisa todos los campos, `probar()` y `guardar()` envían al servidor.
- **`TablasConexion.tsx`**: lista de tablas de una conexión con buscador, y opciones «Toda la tabla» o «Una parte». `MAXIMO_VISIBLES` = 300 es el máximo de tablas dibujadas a la vez, para que la lista no se vuelva lenta. `RETARDO_CONTEO_MS` = 400 es la espera antes de actualizar el conteo anunciado.
- **`Pestanas.tsx`**: las cuatro pestañas (Tabla, Perfil, Gráficos, Viaje) con navegación por teclado (flechas, Inicio y Fin). Un panel se crea al visitarlo por primera vez y luego queda oculto sin perder su estado. `PanelDelPaso` evita que un panel oculto haga pedidos al cambiar de paso. `PESTANAS` es la lista; `SILENCIO` es el anunciador vacío de los paneles ocultos.
- **`TablaDatos.tsx`**: la tabla de filas, con orden por encabezado y botones de página. Usa **TanStack Table**, una librería de tablas. `FILAS_POR_PAGINA_NORMAL` = 100, `COLUMNAS_TABLA_ANCHA` = 100 y `FILAS_POR_PAGINA_ANCHA` = 25 definen las páginas.
- **`PerfilVista.tsx`**: una tarjeta por columna con vacíos, distintos, mínimo, máximo, promedio, mini histograma y valores frecuentes. `TarjetaColumna` y `Frecuentes` son sus partes. Dibuja las primeras 50 tarjetas (`LOTE_TARJETAS`); con más columnas aparece «Mostrar 50 columnas más (quedan N)», porque dibujar cientos de tarjetas de una vez congelaba la página. Al pulsarlo, el foco pasa a la primera tarjeta nueva y un anuncio dice cuántas columnas se ven.
- **`MiniHistograma.tsx`**: el histograma pequeño de cada tarjeta del perfil. Es decorativo: el texto de la tarjeta ya tiene los números.
- **`GraficosVista.tsx`**: los selectores de gráfico, el gráfico y la tabla alternativa. `MAX_FILAS_TABLA` = 500: máximo de filas de la tabla alternativa. `EXPLICACION_TIPO`: una frase por tipo de gráfico. `ResultadoGrafico` dibuja el gráfico y `TablaPuntos` la tabla. `CampoReservado` es un selector invisible que ocupa el lugar de uno que no aplica al tipo elegido (por ejemplo, el eje vertical en un histograma), para que el gráfico no salte de lugar al cambiar de tipo.
- **`LienzoEcharts.tsx`**: el envoltorio de ECharts. Crea el gráfico, lo ajusta al tamaño del contenedor, desactiva la animación si el sistema lo pide y ofrece exportar PNG y SVG. Solo registra las piezas de ECharts que se usan, para que pese menos.
- **`BotonesImagen.tsx`**: los botones «Descargar PNG» y «Descargar SVG».
- **`DescargarDatos.tsx`**: el selector de formato (CSV, Parquet, Excel) y el botón «Descargar datos». `FORMATOS` es la lista de formatos. Si se elige Excel y el paso tiene más de 200.000 filas (`FILAS_EXCEL_LENTO`), avisa que puede tardar varios segundos y que CSV o Parquet son más rápidos. Mientras prepara el archivo muestra «Cancelar».
- **`ViajeVista.tsx`**: la pestaña Viaje: botones de agregar, deshacer y quitar todos, descarga del script, lista de pasos, detalle del paso elegido, diagrama y Sankey. Maneja el foco y los anuncios después de cada acción. `ItemPaso` y `DetallePaso` son sus partes.
- **`FormularioPaso.tsx`**: el formulario de un paso. `Campo` dibuja una etiqueta, un control, una ayuda y un error. `CamposUnir` pide el otro archivo, su hoja o tabla y sus columnas, en cadena.
- **`SankeyFilas.tsx`**: el gráfico de flujo de filas y su tabla alternativa.
- **`RegionViva.tsx`**: la zona oculta que leen los lectores de pantalla. Muestra el texto de `anuncios.ts` y es lo único que se redibuja al anunciar.
- **`DiagramaViaje.tsx`**: el diagrama de cajas y flechas con React Flow. `NodoDelPaso` es una caja; `AjusteAlTamano` reajusta la vista si cambia el tamaño. El diagrama está oculto para lectores de pantalla porque la lista de pasos dice lo mismo.

### 4.12 Frontend: configuración (`frontend/`)

- **`package.json`** y **`package-lock.json`**: lista de las librerías con sus versiones exactas y los comandos (`npm run build`, `npm test`, etc.). El `lock` registra la versión exacta de cada una para que todos instalen lo mismo.
- **`vite.config.ts`**: configura **Vite**, la herramienta que compila el frontend a archivos fijos. También configura el tamaño máximo de cada trozo de código y qué pruebas corre Vitest.
- **`tsconfig.json`**, **`tsconfig.app.json`**, **`tsconfig.node.json`**, **`tsconfig.e2e.json`**: reglas estrictas para TypeScript. El último hace que también se revisen los tipos de las pruebas de punta a punta.
- **`scripts/presupuesto.mjs`** (`npm run presupuesto`): mide cuánto pesa, comprimido, lo que el navegador descarga al abrir la página y la parte de los gráficos. Falla si pasa los límites (150 KB y 70 KB), para que la página no se vuelva lenta sin que nadie lo note. El CI lo corre en cada PR.
- **`eslint.config.js`**: reglas del **lint** (revisión automática de estilo y errores comunes del código).
- **`playwright.config.ts`**: configura las pruebas de punta a punta (ver sección 6).

### 4.13 Pruebas

Una **prueba automática** es código que usa el programa y comprueba que el resultado sea el esperado.

**Backend (`backend/tests/`)**, con **pytest**. Las pruebas crean sus propios datos ficticios.
- `conftest.py`: ayudas comunes. Instala un almacén de contraseñas en memoria para que ninguna prueba toque el de Windows, y crea la configuración y el cliente de prueba.
- `datos.py`: crea archivos ficticios en cada formato (`escribir_csv`, `escribir_parquet`, `escribir_xlsx`, etc.).
- `keyring_e2e.py`: almacén de contraseñas en memoria para el servidor de las pruebas de punta a punta.
- `test_archivos.py`, `test_config.py`, `test_arranque.py`, `test_seguridad.py`, `test_motor.py`, `test_hook.py`: rutas seguras, configuración, arranque, revisión de seguridad, bloqueo de la conexión y el hook de pre-commit.
- `test_dataset.py`, `test_formatos.py`, `test_excel.py`, `test_base_archivo.py`, `test_formato.py`, `test_perfil.py`, `test_concurrencia.py`: abrir cada formato y comparar filas, perfil y gráficos con cálculos independientes; lecturas desde varios hilos.
- `test_pasos.py`, `test_pasos_dominio.py`, `test_pasos_limites.py`, `test_script.py`, `test_exportar.py`: cada paso contra un cálculo en Python puro, intentos de inyección, tiempos y uniones que multiplican filas, el script generado (se ejecuta y se compara) y las exportaciones.
- `test_bd.py`, `test_conexiones.py`, `test_api_*.py`: conexiones a bases de datos con un motor SQLite de reemplazo, y las rutas de la API de punta a punta.
- `test_columnas_lectura.py`, `test_rendimiento_filas.py`, `test_dependencias.py`: lectura de columnas, medición de velocidad con 10 millones de filas (se salta si no están los datos del spike) y un recordatorio automático que falla desde el 2026-12-30 si sigue una versión de librería fijada de forma temporal.
- `integracion_bd/`: pruebas contra PostgreSQL, MariaDB y SQL Server reales en contenedores. `conftest.py` prepara el entorno, `semillas.py` carga datos ficticios, y `test_api_bd.py`, `test_seguridad_bd.py` y `test_semillas.py` son las pruebas.

**Frontend, unitarias (`frontend/tests/unit/`)**, con **Vitest** (ejecuta pruebas de TypeScript) y jsdom (simula un navegador): `cliente.test.ts`, `conexion.test.ts`, `formato.test.ts`, `graficos.test.ts`, `opcionesGrafico.test.ts`, `useCarga.test.ts`, `viaje.test.ts`, `viajeVista.test.tsx`, `basesDatos.test.tsx` y `descarga.test.tsx`. Cada una prueba el módulo de su nombre.

**Frontend, de punta a punta (`frontend/tests/e2e/`)**, con **Playwright**. Controla un navegador real contra el servidor real.
- `ayudas.ts`: vigila cada prueba. Exige 0 errores de consola, 0 violaciones de CSP y 0 pedidos a otros orígenes, y guarda una captura al terminar.
- `global-setup.ts` y `global-teardown.ts`: preparan PostgreSQL de pruebas antes y borran la carpeta temporal después.
- Pruebas por tema: `csv.spec.ts`, `excel-y-errores.spec.ts`, `formatos.spec.ts`, `graficos.spec.ts`, `viaje.spec.ts`, `exportar.spec.ts`, `bases-datos.spec.ts`, `accesibilidad.spec.ts`, `rendimiento.spec.ts`, `seguridad.spec.ts`, `teclado.spec.ts` y `diseno.spec.ts`.
- `fixtures/`: archivos ficticios chicos (`ventas_mini.csv`, `libro_dos_hojas.xlsx`, `mal_formado.csv`, `mini.json`, `mini.sqlite`, `mini.feather` y `ancho_300.csv`).

### 4.14 Infraestructura y scripts

**`.githooks/pre-commit`**: revisión que corre sola antes de cada commit. Un **commit** es un punto guardado del historial del código. El hook bloquea el commit si el índice (lo que se va a guardar) contiene datos reales, claves, archivos de datos o imágenes fuera de las carpetas permitidas, o nombres reales de una lista local privada. Dice qué archivo falló y por qué, pero nunca imprime el contenido. Se activa una vez por copia del repositorio con `git config core.hooksPath .githooks`.

**`.gitignore`**: lista de lo que Git no sube: `datos/`, `privado/`, archivos de datos, claves, builds, capturas y la mayoría de los `.md`.

**`.gitattributes`**: obliga a que los archivos de texto usen el mismo fin de línea, y marca los binarios para que Git no los modifique.

**`.gitleaksignore`**: excepción de una contraseña inventada, usada para probar que el servidor rechaza contraseñas incorrectas.

**`.github/workflows/ci.yml`**: el **CI** (integración continua): un servicio de GitHub que ejecuta todas las revisiones en un servidor limpio con cada push y cada PR. Tiene cinco jobs (tareas):
- `backend`: instala, revisa estilo y tipos, corre las pruebas y audita las dependencias.
- `bases-datos`: levanta PostgreSQL, MariaDB y SQL Server en contenedores y corre las pruebas de integración.
- `frontend`: instala, revisa estilo y tipos, corre las pruebas, compila y audita.
- `e2e`: compila, levanta PostgreSQL y corre las pruebas de punta a punta.
- `secretos`: busca claves y contraseñas en todo el historial con la herramienta gitleaks (descargada con comprobación de huella SHA256).

**`.github/dependabot.yml`**: pide a GitHub que proponga cada semana actualizaciones de dependencias (Python, npm, GitHub Actions y las imágenes de Docker). Espera 7 días desde la publicación de cada versión antes de proponerla.

**`.github/pull_request_template.md`**: la plantilla del PR. Un **PR** (pull request) es el pedido de unir una rama de trabajo con la rama principal de pruebas (`dev`) para revisarlo.

**`.github/auditoria/pip-audit.in` y `pip-audit.txt`**: la herramienta que audita las dependencias de Python, fijada con huellas para que no sea un eslabón sin verificar.

**`docker/compose.bd-pruebas.yml`**: define los tres contenedores de bases de datos de prueba (PostgreSQL, MariaDB y SQL Server). Un **contenedor** es un programa empaquetado que corre aislado en la computadora. Las contraseñas vienen de una variable de entorno; el archivo no tiene ninguna.

**`scripts/bd_pruebas.py`**: sube y baja esos contenedores y corre las pruebas.
- `arriba`, `abajo`, `pruebas`, `e2e`: los cuatro modos.
- `generar_contrasena()`: genera una contraseña al azar con mayúscula, minúscula, número y símbolo (SQL Server lo exige). Nunca se imprime ni se guarda en un archivo.

**`scripts/generar_ejemplos.py`**: genera los datos ficticios de `datos_ejemplo/` con una semilla fija, para que cada vez salgan iguales. Genera dos veces y compara las huellas.

**`datos_ejemplo/`**: archivos ficticios (`ventas.csv`, `ventas.parquet`, `ventas.feather`, `inventario.xlsx`, `tienda.sqlite`, `eventos.jsonl`) para probar y para el README.

**`spikes/01-motor-datos/`**: un **spike** es una investigación corta antes de decidir. Este midió seis motores de datos con hasta 10 millones de filas y concluyó que DuckDB era el único que cumplía los criterios. Tiene su propio README con resultados.

**`docs/decisiones/`**: los ADR (registros de decisiones técnicas importantes, con el contexto y las alternativas que se descartaron). **`docs/capturas/`**: capturas de pantalla con datos ficticios para el README.

---

## 5. Seguridad y privacidad

Qué se protege y cómo, sin jerga:

- **Los datos no salen de la computadora.** El servidor solo escucha en `127.0.0.1`. La página no pide nada a otros sitios.
- **Una página web ajena no puede usar la herramienta.** Para eso hay tres defensas: el token (la página propia lo conoce y una ajena no), la revisión de a qué dirección va el pedido, y la revisión de desde qué página viene el pedido. El servidor además no permite que otras páginas lean sus respuestas.
- **La CSP** (*Content Security Policy*, política de seguridad de contenido) es una regla que el servidor le envía al navegador: «esta página solo puede cargar scripts, estilos e imágenes de este mismo servidor, y solo puede hacer pedidos a este mismo servidor». Bloquea la mayoría de los ataques en los que alguien intenta meter código ajeno en la página.
- **El único SQL escrito a mano es el paso «Consulta SQL», y se revisa antes de ejecutarlo:** solo lectura, solo las tablas del viaje y solo funciones permitidas, con la conexión sin acceso a archivos. Los demás pasos son formularios con campos fijos. Los nombres de columna se comprueban contra la tabla real. Los valores pasan por `literal()`. Una prueba intenta colar órdenes dañinas y comprueba que fallen.
- **Los archivos del equipo quedan protegidos.** Solo se abren archivos de carpetas permitidas. Después de cargar un archivo, la conexión se bloquea y ninguna consulta puede leer ni escribir otros archivos. Los archivos SQLite y DuckDB se abren en modo solo lectura.
- **Las contraseñas de bases de datos** van al almacén de credenciales de Windows. No están en archivos, no se envían al navegador y no aparecen en errores ni en registros. Los errores de las bases de datos se reemplazan por frases fijas.
- **Las bases de datos no se modifican.** Las conexiones se abren en solo lectura.
- **Archivos hechos para dañar.** Un Excel comprimido de forma maliciosa se detecta por su tamaño descomprimido. Las exportaciones CSV neutralizan fórmulas. Las rutas y los nombres siempre se limpian.
- **Límites de tiempo, memoria y tamaño** impiden que una operación deje el programa colgado.
- **Archivos temporales.** Se borran al arrancar, al cerrar y al terminar cada operación.
- **El repositorio es público**, por eso hay tres barreras contra subir datos reales: el `.gitignore`, el hook de pre-commit y el escaneo de secretos del CI.
- **Auditorías.** Antes de unir cambios que tocan bases de datos, cabeceras, dependencias o secretos, un revisor especializado de seguridad revisa el código, y todos los hallazgos se corrigen.

---

## 6. Cómo se comprueba que todo funciona

En orden, de lo más cercano al código a lo más lejano:

1. **Lint.** Un programa revisa el estilo y errores comunes sin ejecutar el código. Backend: `ruff`. Frontend: `ESLint`.
2. **Verificación de tipos.** Comprueba que cada valor se use como el tipo que dice ser (por ejemplo, que no se sume un número con un texto). Backend: `mypy`. Frontend: `tsc` (TypeScript).
3. **Pruebas unitarias.** Prueban funciones sueltas con datos ficticios. Backend: pytest. Frontend: Vitest.
4. **Pruebas de punta a punta (E2E).** Playwright abre un navegador, recorre la herramienta como lo haría una persona y comprueba el resultado. Cada prueba corre en dos tamaños de pantalla (celular de 360 px y escritorio de 1280 px) y falla si hay un error en la consola, una violación de CSP o un pedido a otro origen.
5. **Pruebas con bases de datos reales.** Contenedores con PostgreSQL, MariaDB y SQL Server, con datos ficticios.
6. **Build.** Se compila el frontend para comprobar que no haya errores.
7. **Hook de pre-commit.** Revisa que no se guarden datos reales ni claves.
8. **CI.** Repite lo anterior en un servidor limpio de GitHub con cada push y cada PR, más la auditoría de dependencias y el escaneo de secretos de todo el historial. Si algo falla, el PR no se une.
9. **Revisores especializados** (cada PR): uno de código siempre; uno de seguridad si se tocan superficies sensibles; uno de accesibilidad y uno de rendimiento si se toca la interfaz.
10. **Revisión visual.** Las capturas de las pruebas E2E en 360 px y 1280 px se miran a mano después de cada fase.

Cantidades de pruebas en esta rama: backend, 1.672 recolectadas (1.561 pasan en Windows sin Docker; 111 se saltan: las 99 que necesitan las bases de datos de Docker y algunas que solo corren en otro sistema); frontend, 307 unitarias; E2E, 97 pruebas en 2 tamaños.

Las pruebas de accesibilidad comprueban cosas como: que todo se pueda usar solo con el teclado, que el foco sea visible, que un lector de pantalla anuncie los cambios y que los colores tengan contraste suficiente.

---

## 7. Glosario

- **API**: lista de pedidos que el backend entiende, cada uno con su dirección.
- **Arrow**: formato de tabla en memoria que permite mover filas entre componentes sin copiarlas una por una.
- **Backend**: la parte del programa que corre en la computadora y hace el trabajo con los datos.
- **Base de datos**: programa que guarda tablas y responde consultas sobre ellas.
- **Blob**: bloque de datos binarios dentro del navegador.
- **Build** (compilar): convertir el código del frontend en los archivos finales que sirve el servidor.
- **Cabecera**: información adicional que acompaña a un pedido o a una respuesta.
- **CI** (integración continua): servicio de GitHub que ejecuta las revisiones automáticas en un servidor limpio.
- **Cifrado**: protección que impide que alguien lea la comunicación con un servidor en el camino.
- **Columna**: una característica de la tabla, por ejemplo «fecha».
- **Commit**: punto guardado del historial del código.
- **Componente**: pieza de pantalla de React.
- **Consulta**: pregunta que se le hace a una base de datos, escrita en SQL.
- **Contenedor**: programa empaquetado que corre aislado (Docker).
- **Contrato**: descripción exacta de los pedidos y respuestas entre frontend y backend.
- **CSP**: regla que el servidor envía al navegador para limitar de dónde puede cargar la página sus recursos.
- **CSV**: archivo de texto con valores separados por comas.
- **Cursor**: canal para hacer una consulta sin interferir con otras.
- **Dependabot**: servicio de GitHub que propone actualizar las librerías.
- **DuckDB**: motor de base de datos para análisis que corre dentro del programa.
- **E2E** (de punta a punta): prueba que maneja un navegador real contra el programa real.
- **ECharts**: librería que dibuja los gráficos.
- **Fila**: un registro de la tabla, por ejemplo una venta.
- **FastAPI**: librería de Python que recibe y responde pedidos.
- **Frontend**: la parte que se ve en el navegador.
- **Función**: bloque de código con nombre que hace una tarea.
- **Hilo**: línea de ejecución que corre en paralelo a otras.
- **Histograma**: gráfico que muestra cuántos valores caen en cada tramo.
- **Hook** (de React): función que da memoria o reacciones a un componente.
- **Hook** (de Git): revisión que corre sola antes de cada commit.
- **JSON**: formato de texto que guarda datos con nombres.
- **Lint**: revisión automática de estilo y errores comunes del código.
- **Middleware**: capa que revisa cada pedido antes de que llegue a las rutas.
- **Origen** (de un pedido): la página web desde la que se envía el pedido.
- **Paso**: una transformación de la tabla (filtrar, agrupar, etc.).
- **Perfil**: resumen de cada columna (vacíos, distintos, mínimo, máximo, promedio y frecuentes).
- **Petición**: pedido del navegador al servidor.
- **Playwright**: herramienta que controla un navegador para hacer pruebas.
- **PR** (pull request): pedido de unir una rama de trabajo con la rama de pruebas para revisarlo.
- **Prueba automática**: código que usa el programa y comprueba el resultado.
- **Puerto**: número que distingue programas que usan la red en una misma computadora.
- **Pydantic**: librería que valida la forma de los datos.
- **Python**: lenguaje de programación del backend.
- **React**: librería para armar pantallas con componentes.
- **Ruta**: dirección de la API con la función que la atiende.
- **Servidor**: programa que responde lo que pide la página.
- **SQL**: lenguaje para hacer consultas a una base de datos.
- **Spike**: investigación corta antes de decidir una tecnología.
- **Tabla**: datos ordenados en filas y columnas.
- **Token**: texto largo al azar, distinto en cada arranque, que la página debe enviar para que el servidor acepte sus pedidos.
- **TypeScript**: lenguaje del frontend; es JavaScript con tipos.
- **Variable**: nombre que guarda un valor. **Constante**: variable cuyo valor no cambia.
- **Variable de entorno**: valor de configuración que se define fuera del código.
- **Viaje de los datos**: la lista de pasos aplicados a un archivo, mostrada como diagrama.
- **Vista**: consulta guardada con nombre que se comporta como una tabla sin copiar datos.
- **Vite**: herramienta que compila el frontend.
- **Vitest**: herramienta que ejecuta las pruebas unitarias del frontend.

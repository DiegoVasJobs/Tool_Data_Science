# Guía técnica del frontend

Describe el frontend (`frontend/`) tal como está en la rama `feat/fase-5-exportar`: qué hace cada archivo de `frontend/src/`, cada componente, hook, función y constante, cómo fluye una acción en la interfaz y por qué se eligió cada pieza. Todo lo escrito aquí se comprobó contra el código; los números de línea no se citan porque cambian: se cita el archivo y el nombre de la función. La infraestructura (hook, CI, Docker, scripts) está en `docs/guia/tecnica-infraestructura.md` y el servidor en `docs/guia/tecnica-backend.md`.

Documentos relacionados: las reglas del proyecto y el registro de trabajo (archivos locales, no versionados), `frontend/README.md` (cómo correr y probar) y los ADR de `docs/decisiones/`.

## Índice

1. [Visión general](#1-visión-general)
2. [Flujos de punta a punta](#2-flujos-de-punta-a-punta)
3. [Archivo por archivo](#3-archivo-por-archivo)
4. [Estilos](#4-estilos)
5. [Pruebas](#5-pruebas)

---

## 1. Visión general

### Qué es

Una sola pantalla sin router. Tiene tres zonas:

- encabezado con el nombre de la herramienta;
- panel lateral con dos secciones: «Archivos» (lista de la carpeta de datos) y «Bases de datos» (conexiones guardadas, formulario y tablas) y «Sesiones» (sesiones guardadas: abrir, renombrar, exportar, borrar e importar);
- contenido principal: el archivo o tabla abierto, con el selector de pasos, el botón de descarga de datos y cuatro pestañas (Tabla, Perfil, Gráficos, Viaje).

El frontend **no calcula estadísticas ni transforma datos**: pide al servidor páginas de filas, perfiles, datos de gráficos y pasos, y solo los muestra. Lo único que calcula es presentación (formato de números, opciones de ECharts, nodos del diagrama, validación de formularios).

### Stack

Versiones exactas de `frontend/package.json` (sin `^` ni `~`; el lockfile es `package-lock.json`).

| Pieza | Versión | Para qué | Por qué |
|---|---|---|---|
| React / react-dom | 19.3.1 | Interfaz | Hooks y componentes funcionales; sin librería de estado: el estado vive en `App` y en cada componente ([ADR 0001](../decisiones/0001-arquitectura-y-stack.md)) |
| TypeScript | 5.9.3 | Tipos | No se usa la 6: `openapi-typescript` y `typescript-eslint` no la soportan (las reglas del proyecto) |
| Vite | 8.4.5 | Build y servidor de desarrollo | Compila a archivos fijos en `dist/` que sirve FastAPI: un solo proceso en `127.0.0.1`; Node solo hace falta para compilar |
| @vitejs/plugin-react | 6.4.0 | JSX en Vite | |
| Apache ECharts | 6.1.0 | Gráficos (barras, líneas, dispersión, histograma, Sankey) | Se importa por módulos (`echarts/core`) y se carga bajo demanda; funciona sin CDN y exporta PNG y SVG |
| @xyflow/react (React Flow) | 13.1.0 | Diagrama del viaje | Licencia MIT; solo muestra (no se arrastra ni se conecta) ([ADR 0005](../decisiones/0005-pasos-como-vistas.md), punto 5) |
| @tanstack/react-table | 9.3.6 | Tabla | Con `manualSorting`: el orden lo hace el servidor. No se usa TanStack Virtual: nunca hay más de 500 filas en pantalla |
| openapi-typescript | 7.13.0 | Genera `esquema.ts` desde el OpenAPI del backend | El contrato entre capas no se desincroniza a mano |
| Vitest | 5.1.2 + jsdom 31.3.0 + @testing-library/react 16.3.3 | Pruebas unitarias y de componentes | |
| Playwright | @playwright/test 1.66.1 | Pruebas E2E | Contra el build servido por el backend real |
| ESLint | 10.17.0 (+ typescript-eslint 8.77.0, eslint-plugin-react-hooks 7.1.1, eslint-plugin-react-refresh 0.5.8, globals 17.15.1, @eslint/js 10.0.1) | Lint | |

`overrides` en `package.json`: `zustand` (dependencia de `@xyflow/react`) fijado en `5.1.0`. La 5.1.1 tenía un día de publicada al hacer la Fase 4 y el proyecto no adopta versiones de menos de 7 días (cooldown de Dependabot). Una prueba del backend (`backend/tests/test_dependencias.py`) falla desde el 2026-12-30 si el `overrides` sigue: ver la guía de infraestructura.

Sin librerías de estado ni de estilos: hooks de React y CSS propio con variables (`index.css`).

### Cómo se sirve

1. `npm run build` ejecuta `tsc -b && vite build` y deja `frontend/dist/`.
2. Al arrancar, el backend lee `dist/index.html` una sola vez y reemplaza la marca `%TDS_TOKEN%` de `<meta name="tds-token" content="%TDS_TOKEN%">` por el token de la sesión (distinto en cada arranque). Por eso hay que **reiniciar el backend después de cada build** (E-008): los nombres de `dist/assets/` llevan hash y cambian en cada compilación.
3. El backend sirve `/` (el `index.html` con token) y `/assets/` (JS, CSS y el icono). No sirve nada más al navegador.
4. `api/cliente.ts::leerToken` lee el `<meta>` y `pedirRespuesta` manda el token en la cabecera `X-TDS-Token` de cada petición. Con el servidor de desarrollo de Vite (`npm run dev`) la marca no se reemplaza: `leerToken` detecta que empieza con `%` y devuelve vacío.
5. La CSP del servidor (`default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; ...`, ver guía del backend, 3.7) condiciona el código: no hay estilos ni scripts en línea, ECharts usa `renderMode: 'richText'` en los tooltips, y `connect-src` no permite URL `data:` (por eso `blobDeDataUrl` convierte el PNG sin `fetch`).

`vite.config.ts` además:

- `build.chunkSizeWarningLimit: 500` (kB): avisa si un trozo pasa de 500 kB.
- `rolldownOptions.onLog`: silencia **solo** el aviso `MODULE_LEVEL_DIRECTIVE` del archivo `react-compiler-runtime` (dependencia de `@xyflow/react`; trae la directiva `"use no memo"` que solo entiende el React Compiler, que el proyecto no usa). Cualquier otro aviso sigue apareciendo.
- `output.codeSplitting.groups`: separa `zrender` (el motor de dibujo de ECharts) en su propio trozo para que ningún trozo pase de 500 kB.
- `test.include: ['tests/unit/**/*.test.{ts,tsx}']`: Vitest solo corre las unitarias; las E2E las corre Playwright.

Trozos de carga diferida (`React.lazy` con `import()`): `LienzoEcharts` (ECharts + `zrender`) y `DiagramaViaje` (React Flow y su CSS). La pantalla de entrada no paga su peso; `GraficosVista` y `ViajeVista` los **precargan** al montarse (`cargarLienzo()` y `cargarDiagrama()` en un `useEffect`) para que el trozo viaje en paralelo con la petición de datos. Una prueba E2E (`rendimiento.spec.ts`) comprueba que el trozo de ECharts se pide antes de que llegue la respuesta del gráfico.

### Configuración de TypeScript y lint

| Archivo | Qué hace |
|---|---|
| `tsconfig.json` | Solo referencia a los tres de abajo (`files: []`) |
| `tsconfig.app.json` | `target ES2022`, `module ESNext`, `moduleResolution bundler`, `jsx react-jsx`, `strict`, `noUnusedLocals`, `noUnusedParameters`, `erasableSyntaxOnly`, `verbatimModuleSyntax`, `noUncheckedSideEffectImports`. `include`: `src` y `tests/unit` |
| `tsconfig.node.json` | `target ES2023`; `include`: solo `vite.config.ts` |
| `tsconfig.e2e.json` | `target ES2023`, tipos de Node, `lib` con `DOM` y `DOM.Iterable`; `include`: `tests/e2e` y `playwright.config.ts`. Así `npm run typecheck` también revisa las pruebas E2E |
| `eslint.config.js` | Config plana: `@eslint/js` recomendado, `typescript-eslint` recomendado, `react-hooks` recomendado y `react-refresh` para Vite. Aplica a `**/*.{ts,tsx}` (incluye `tests/`); ignora `dist` |
| `index.html` | `lang="es"`, `viewport`, la marca del token y `<div id="root">`; carga `/src/main.tsx` como módulo |

### Estructura de carpetas

```
frontend/
  index.html               Página base; el backend reemplaza %TDS_TOKEN%
  package.json, package-lock.json, vite.config.ts, tsconfig*.json, eslint.config.js
  playwright.config.ts     E2E (puerto 8797, 1 worker, 2 proyectos de tamaño)
  src/
    main.tsx, App.tsx      Arranque y estado raíz
    index.css              Todos los estilos (variables de tema, claro y oscuro)
    assets/favicon.svg     Icono
    api/                   cliente.ts, tipos.ts, esquema.ts y openapi.json (generados)
    lib/                   Lógica pura (sin React) con pruebas
    hooks/                 Hooks de React
    componentes/           Vistas
  tests/
    unit/                  Vitest (16 archivos, 307 pruebas)
    e2e/                   Playwright (14 archivos, 97 pruebas × 2 tamaños) + ayudas, global-setup y global-teardown
    fixtures/              Datos ficticios para E2E (los genera scripts/generar_ejemplos.py)
  dist/, node_modules/, playwright-report/, test-results/   Generados e ignorados por git
```

Dirección de las dependencias entre capas:

```
componentes  -->  hooks  -->  api/cliente  -->  lib/descarga (solo nombreDeContentDisposition)
     |              |
     +----> lib/* (puras; importan solo tipos de api/tipos y otras lib)
```

`lib/` nunca importa React ni componentes. `api/cliente.ts` importa `lib/descarga.ts`, que a su vez no importa el cliente.

---

## 2. Flujos de punta a punta

### 2.1 Arranque

1. El navegador pide `/`. El backend responde `index.html` con el token en el `<meta>` y las cabeceras de seguridad.
2. `main.tsx` importa `index.css`, crea un `<link rel="icon" type="image/svg+xml">` con la ruta del `favicon.svg` empaquetado y lo agrega a `<head>` (el servidor solo sirve `/assets`, y `index.html` no lleva el enlace), y monta `<App />` dentro de `<StrictMode>`.
3. `App` ejecuta dos `useCarga`: `archivos` (`GET /api/archivos`) y `conexiones` (`GET /api/conexiones`).
4. `App` calcula `listasCargadas`: verdadero cuando **las tres** listas (archivos, conexiones y sesiones) ya respondieron (con datos o con error). Solo entonces dibuja `PanelBasesDatos`, `PanelSesiones` y el texto inicial «Abra un archivo o una tabla de una base de datos…». Motivo (E-016): si cada lista pintara lo suyo al llegar, la segunda empujaba lo ya dibujado y el desplazamiento de diseño (CLS) llegaba a 0,04–0,05 de forma intermitente; el límite es 0,02.
5. `PanelArchivos` se dibuja desde el inicio: muestra «Cargando archivos…», luego la lista, el mensaje de lista vacía o el error con «Intentar de nuevo».
6. La región viva (`<div role="status" aria-live="polite" className="solo-lectores">`) está montada desde el principio, porque los lectores de pantalla solo anuncian cambios en regiones que ya existían.

### 2.2 Abrir un archivo o una tabla

Archivos (`PanelArchivos` -> `App.abrir`):

1. Clic en un archivo. Si su formato tiene hojas o tablas (`etiquetaTabla(formato) !== null`: Excel, SQLite, DuckDB), el clic solo despliega `SelectorHoja` (que pide `GET /api/archivos/tablas`, anuncia «Hojas listas: N» o «Tablas listas: N» y tiene el botón «Abrir»). Si no, abre directamente.
2. `App.abrir(archivo, tabla?)` llama a `abrirOrigen(nombre, 'Abriendo archivo…', origen, pedir)`.

Tablas de una base (`TablasConexion` -> `App.abrirBD`): igual, con `api.abrirBD(cuerpoAbrirBD(...))` y el texto «Abriendo tabla… Las tablas grandes pueden tardar.».

`abrirOrigen` (función común de `App`):

1. `setApertura({estado: 'abriendo', ...})` y anuncio inmediato `Abriendo <nombre>…` con `escribirAnuncio` de `lib/anuncios.ts` (sin esperar los 400 ms).
2. Espera `pedir()`. Con éxito: `setAbierto(previo => ({numero: previo.numero + 1, origen, info}))`, `apertura` vuelve a `libre`, anuncia `Se abrió <nombre> (hoja|tabla X): N filas. <nota>` y pliega los dos paneles del lateral (en celular).
3. Con error: `setAbierto(null)` (el servidor ya cerró el archivo anterior, así que sus vistas no responderían), vacía la región viva (el error visible tiene `role="alert"` y se anuncia solo) y `apertura = {estado: 'error', error}`. Un error que no es `ErrorApi` se convierte en el mensaje de «sin conexión».
4. `numero` aumenta en cada apertura, aunque se abra el mismo archivo. Los componentes que dependen de la apertura llevan `key={abierto.numero}` (`DescargarDatos`, `GuardarSesion`, `Pestanas`): se desmontan y vuelven a crear, y con eso cancelan sus peticiones pendientes y reinician su estado.
5. Un efecto lleva el foco al `<h2>` del archivo (`titulo.current?.focus()`) cuando cambia `numeroAbierto`. Motivo (E-011): el botón pulsado queda deshabilitado/plegado y, si el foco se quedara ahí, el teclado volvería al inicio de la página.
6. Otro efecto actualiza `document.title` a `<nombre> — Tool Data Science`.

Mientras `abriendo` es verdadero, los paneles no aceptan otra apertura (`aria-disabled`, y los manejadores ignoran el clic) y las pestañas no se dibujan (`{!abriendo && ...}`), y `section[aria-busy='true']` reserva `min-height: 70vh` (CSS) para que lo de abajo no salte.

### 2.3 Paso elegido, pestañas y `PanelDelPaso`

Estado en `App`: `eleccion = {numero, indice} | null`. `indicePaso` se deriva así: si hay `eleccion` de la apertura actual y su `indice <= totalPasos`, ese; si no, `totalPasos` (el último paso, que es el origen si no hay pasos). Se envía `paso = indicePaso` solo cuando el viaje ya cargó (`viaje !== null`); sin viaje, `paso` es `undefined` y el servidor usa el último.

`useViaje(numeroAbierto, () => setEleccion(null))`: tras agregar, deshacer o quitar pasos, `alCambiar` borra la elección **en el mismo cambio de estado** que guarda el viaje nuevo (un solo render), y entonces se vuelve a mostrar el último paso.

`infoPaso` (con `useMemo`): `{...infoOrigen, filas, columnas}` con la forma del paso mostrado, que calcula `lib/viaje.ts::formaDelPaso`. Se usa para el resumen («N filas · M columnas») y se pasa a `Pestanas`.

`Pestanas` (patrón WAI-ARIA de pestañas con activación inmediata):

- `PESTANAS`: `tabla`, `perfil`, `graficos`, `viaje`. Cada botón tiene `role="tab"`, `aria-selected`, `aria-controls` y `tabIndex` 0 solo en la activa (las demás -1).
- Teclado: flecha derecha e izquierda circulares, Inicio y Fin (`alTeclear`); mueven el foco y activan.
- `visitadas`: un panel solo se crea la primera vez que se visita. Los paneles ocultos siguen montados (`hidden`), así conservan página y orden.
- `PanelDelPaso({activo, info, paso, children})`: guarda en su estado el `{info, paso}` con el que se cargó y **solo lo actualiza cuando el panel está activo** (`if (activo && (visto.paso !== paso || ...)) setVisto(...)`, durante el render). Un panel oculto no cambia de paso: no repite peticiones ni pierde su página y orden. Cuando se vuelve a mostrar, toma el paso actual y se remonta (`key={s ?? 0}` en el hijo). La prueba unitaria «las pestañas ocultas no piden al cambiar de paso» (P-2) lo comprueba.
- El panel de `perfil` tiene `tabIndex=0`: sin contenido enfocable propio, entra en el orden de Tab (guía WAI-ARIA).
- Cada panel envuelve su contenido en un `AnunciosContexto.Provider` con `anunciar` si está activo o `SILENCIO` si no: un panel oculto que termina de cargar no pisa el anuncio de la pestaña visible.
- `ViajeVista` recibe `viaje` (tipo `PropsViaje`) con `info` del origen y el paso elegido; no usa `PanelDelPaso` porque muestra el viaje completo.

### 2.4 Tabla con orden y páginas

`TablaDatos({info, paso})`:

1. `filasPorPagina` = 100, o 25 si `info.columnas.length > 100` (con 300 columnas × 100 filas el dibujo tardaba unos 280 ms).
2. Estado: `pagina` (desde 0), `orden` (TanStack `SortingState`), `cambiada` (para anunciar solo después de una acción de la persona).
3. `useCarga` con clave `filas:<paso>:<pagina>:<columna>:<direccion>`: cualquier cambio de página, orden o paso pide `GET /api/dataset/filas?desde&cantidad&orden&direccion&paso`. Mientras llega la respuesta se conservan los datos anteriores (la tabla no parpadea) y el texto dice «· Cargando…».
4. La tabla de TanStack (`useTable` con `rowSortingFeature`, `manualSorting: true`, `enableMultiSort: false`, `sortDescFirst: false`) solo muestra la página recibida. El clic en un encabezado alterna ascendente -> descendente -> sin orden; `onSortingChange` guarda el orden, vuelve a la página 0 y marca `cambiada`.
5. Celdas: `formatearCelda(valor, tipo)`; un valor vacío se dibuja como «—» visible y la palabra «vacío» solo para lectores (`Celda`). Las columnas numéricas llevan la clase `num` (alineadas a la derecha).
6. Accesibilidad: el contenedor es `role="region"` con `tabIndex=0` y etiqueta «Tabla de datos, con desplazamiento» (permite desplazar con teclado); cada `<th>` lleva `aria-sort`; los botones «Anterior» y «Siguiente» usan `aria-disabled` y no `disabled` (E-011) y se describen con `ayuda-pagina` («Ya está en la primera página.» / «Ya está en la última página.» / «Hay una sola página.»).
7. Anuncio: `useAnunciarCuando(...)` solo si `cambiada`: «Tabla actualizada, ordenada por X de mayor a menor: filas A–B de N». La primera carga ya se anunció al abrir el archivo.

### 2.5 Perfil

`PerfilVista({paso})`: `useCarga('perfil:<paso>')` -> `GET /api/dataset/perfil`. Anuncia «Perfil listo». Dibuja una lista de tarjetas (`TarjetaColumna`) con vacíos y porcentaje, valores distintos (con `≈` y «(aproximado)» si `unicos_aproximado`), mínimo y máximo (numéricas y fechas), promedio (numéricas), el mini histograma (`MiniHistograma`) y los valores más frecuentes (`Frecuentes`, con una nota si `frecuentes_aproximado`). El perfil se calcula aparte de la tabla: tabla y gráficos se usan mientras el perfil carga. Se dibujan las primeras `LOTE_TARJETAS` (50) tarjetas y un botón «Mostrar 50 columnas más (quedan N)» agrega otras 50, lleva el foco al título de la primera nueva y anuncia «Se muestran N de M columnas.»: con cientos de columnas, dibujarlas todas bloqueaba la página (665 ms con 300 columnas; 301 ms con el lote). La cantidad vuelve a 50 al cambiar de archivo o de paso, porque la vista se vuelve a montar.

### 2.6 Gráficos

`GraficosVista({info, paso})`:

1. Estado `controles` = `{tipo, x, y, agregacion}`, inicializado con barras, la primera columna de texto o booleana como X y conteo; pasa por `normalizarControles` para que sea siempre válido. `comoTabla` alterna gráfico y tabla.
2. Cada cambio de un selector llama `cambiar(cambio)`, que normaliza (por ejemplo, al elegir una Y de otro tipo la agregación pasa de conteo a suma).
3. `explicarFalta(tipo, columnas)` da la frase cuando el tipo no se puede dibujar (por ejemplo, dispersión con menos de dos columnas numéricas); entonces solo se muestra esa frase y no se pide nada.
4. Si es válido, `useCarga` con clave `<paso>:<JSON de controles>` pide `GET /api/dataset/grafico`. Anuncia «Gráfico listo: <título> (<tipo>)».
5. `ResultadoGrafico` construye las opciones con `useMemo(() => construirOpciones(grafico, paleta, tipoX, ancho))`: dependen de la respuesta, la paleta (modo claro u oscuro) y el ancho de ventana (`useAnchoVentana`: bajo 500 px las etiquetas de las barras van inclinadas y todas visibles).
6. `LienzoEcharts` (cargado con `lazy` dentro de `Suspense`) crea la instancia de ECharts, la ajusta al tamaño del contenedor con `ResizeObserver` y le aplica las opciones con `setOption(..., {notMerge: true})`. Con `prefers-reduced-motion: reduce` se desactiva la animación.
7. El lienzo es `role="img"` con `aria-label` = `descripcionGrafico(grafico)`; el botón «Ver como tabla» muestra `TablaPuntos` con los mismos valores (hasta `MAX_FILAS_TABLA` = 500) y anuncia «Se muestra la tabla» o «Se muestra el gráfico».
8. Los cuatro lugares de selectores existen siempre: los que no aplican al tipo (eje vertical en histograma, cálculo en dispersión e histograma) son un `CampoReservado` (`visibility: hidden`, `aria-hidden`, `inert`) del mismo alto, así el gráfico no se mueve al cambiar de tipo. Bajo 640 px los selectores van apilados y el hueco no ocupa lugar (`display: none`), para no dejar un espacio vacío grande; ahí el gráfico se mueve justo después de la elección, que no cuenta como salto inesperado. Una prueba E2E mide la posición de la figura en los cuatro tipos en escritorio y comprueba en celular que los huecos no ocupan lugar.
9. Mientras se actualiza un gráfico ya dibujado, el aviso «Actualizando el gráfico…» se superpone (`.figura-actualizando`, posición absoluta) y no desplaza el lienzo. Una prueba E2E lo verifica.
10. Si la carga pasa de 1 segundo, `AvisoTardanza` (`componentes/Estado.tsx`) muestra «Está tardando más de lo normal…». Se monta junto con «Preparando el gráfico…» (primera carga), dentro de `.figura-actualizando` (actualización) y en el Perfil; al terminar o cancelar la carga se desmonta y su temporizador se borra. Se anuncia una vez en la región viva (cortés), que no pisa «Gráfico listo» porque `anunciar` solo dice el último texto. Pruebas: `avisoTardanza.test.tsx` y una E2E en `graficos.spec.ts` que retiene la respuesta del gráfico.
10. Exportar: `BotonesImagen` recibe una referencia al `ExportadorGrafico` que entrega `LienzoEcharts` (`useImperativeHandle`). PNG: `instancia.renderToCanvas({pixelRatio: 2, backgroundColor})` y `canvas.toBlob('image/png')`, que codifica sin bloquear la página (`getRenderedCanvas` está marcado obsoleto en ECharts 6). SVG: una instancia aparte de ECharts en modo SVG sin DOM (`echarts.init(null, null, {renderer: 'svg', ssr: true, width, height})`) con las mismas opciones, `animation: false` y el fondo; se obtiene `renderToSVGString()` y se destruye. El fondo es `paleta.superficie` del modo actual. El nombre del archivo es `<archivo sin extensión>_<tipo>.<png|svg>` (`nombreDescarga`).

### 2.7 Viaje (pasos, diagrama y Sankey)

`ViajeVista` recibe de `App` el estado del viaje y las acciones (`PropsViaje`).

Agregar un paso:

1. «Agregar paso» muestra `FormularioPaso` con las columnas del **último** paso (`columnasUltimo`) y la frase «después del origen» o «después del paso N». Si ya está abierto, el botón lleva el foco a su encabezado.
2. `FormularioPaso` guarda un `Borrador` (`lib/pasos.ts`) con los campos de todos los tipos. Al cambiar «Qué quiere hacer» se reinicia el borrador (`borradorInicial(columnas, tipo)`) y se anuncia «Campos para: <etiqueta>» sin mover el foco.
3. Al enviar, `armarPaso(borrador, columnas)` valida y devuelve `{paso}` o `{error: {campo, mensaje}}`. Con error, el foco va al campo (el mensaje se lee por `aria-describedby`); si el campo no está en pantalla, se muestra como alerta aparte (`errorSinCampo`); si el foco ya estaba en ese campo, se anuncia el mensaje (enfocarlo de nuevo no diría nada).
4. Sin error, `alGuardar(paso)` (= `ViajeVista.agregar` -> `App` -> `useViaje.agregar` -> `api.agregarPaso` = `POST /api/pasos`). El servidor responde el viaje completo. Si el servidor rechaza el paso (por ejemplo, una unión con una columna que no existe), la frase del servidor se muestra en el formulario, que sigue abierto. En la consulta SQL, un rechazo (400 o 422) se muestra junto al campo «Consulta» (`aria-invalid`), recibe el foco y conserva lo escrito. Al enviar cualquier paso se anuncia «Agregando el paso…». «Cancelar» mientras se guarda muestra y anuncia «Cancelando el paso…», aborta el `POST /api/pasos`, vuelve a pedir el viaje y anuncia «Se canceló: no se agregó el paso.» o, si alcanzó a terminar, «El paso N ya se había agregado.»; el foco queda en «Agregar paso». Abrir otro archivo a mitad también aborta.
5. Antes de llamar, `ViajeVista` deja un `pendiente = {foco: 'ultimo', anuncio: 'agregado'}` (un `useRef`). Cuando llega el viaje nuevo cambia `total` y un efecto ejecuta el pendiente: mueve el foco al botón del último paso de la lista y anuncia «Paso N agregado: <descripción>. M filas.». Si falla, el pendiente se borra.
6. Deshacer (`DELETE /api/pasos/ultimo`): foco en el mismo botón mientras queden pasos y en el origen si no queda ninguno; anuncia «Se quitó el paso N+1. Se muestra el paso N: …» o «… Se muestra el origen.».
7. Quitar todos (`DELETE /api/pasos`): pide confirmación (`role="group"`, foco en «Cancelar», Escape cancela y devuelve el foco a «Quitar todos los pasos»); anuncia «Se quitaron todos los pasos. Se muestra el origen.».

`FormularioPaso` para unir: `CamposUnir` pide la lista de archivos (`GET /api/archivos`), la lista de hojas o tablas si el formato las tiene y las columnas del otro archivo (`GET /api/archivos/columnas`) en cadena; si no se pueden leer, el campo se convierte en texto libre con el error visible y el servidor valida el nombre.

Diagrama (`DiagramaViaje`, cargado bajo demanda):

- `lib/viaje.ts::construirDiagrama(viaje, elegido)` arma `nodos` (un nodo `paso-0` para el origen y uno por paso) y `arcos`. Posición vertical: `y = i × (ALTO_NODO + SEPARACION_NODOS)`.
- React Flow solo muestra: nada se arrastra, selecciona ni conecta; zoom fijo en 1 (`minZoom = maxZoom = 1`) para que el texto de los nodos mida siempre 12 px; el alto del contenedor es `altoDiagrama(nodos)` para que todos los nodos se vean a tamaño real y la página se desplace si hay muchos.
- Tocar un nodo elige el paso (`alElegir(i)`). El diagrama es `aria-hidden="true"` y sus nodos no son enfocables: los lectores de pantalla y el teclado usan la lista de pasos, que dice lo mismo (botones con `aria-pressed`).
- `AjusteAlTamano` vuelve a ajustar la vista cuando cambia el ancho del contenedor (`ResizeObserver`) o la cantidad de pasos (esperando a `useNodesInitialized`).

Lista de pasos y detalle: `ItemPaso` por cada paso, y `DetallePaso` del paso elegido (filas antes y después con el cambio, columnas agregadas y quitadas, la nota del servidor y la lista de columnas con su tipo).

Sankey (`SankeyFilas`, solo si hay al menos un paso): `datosSankey(viaje)` -> `opcionesSankey(datos, paleta, estrecho)` -> `LienzoEcharts`. Filas conservadas en el color de la serie; descartadas en gris oscuro y en un nodo aparte («Descartadas en el paso N»). Agrupar y la consulta SQL no cuentan como descarte (arman un resultado a partir de las filas que entran). «Ver como tabla» muestra `filasFlujo(viaje)`: paso, filas antes, filas después, descartadas y «qué pasó». El gráfico también se descarga en PNG y SVG (`BotonesImagen` con tipo `filas_por_paso`).

### 2.8 Descargas

Tres tipos, con el mismo mecanismo (`hooks/useDescarga.ts` + `lib/descarga.ts::guardarArchivo`):

| Qué | Dónde está el botón | Origen del archivo |
|---|---|---|
| Datos del paso mostrado (CSV, Parquet o Excel) | `DescargarDatos`, sobre las pestañas | `api.exportar(formato, paso, nombreAlterno, senal)` = `GET /api/exportar?formato&paso`; el servidor arma el archivo |
| Script de Python del viaje | `ViajeVista` («Descargar script de Python») | `api.script(elegido, senal)` = `GET /api/pasos/script?paso`; el contenido llega como JSON `{nombre_archivo, contenido}` y se guarda como `text/x-python` |
| Gráfico en PNG o SVG | `BotonesImagen` (Gráficos y Sankey) | En el navegador, sin pedir nada al servidor |

Por qué `fetch` + `Blob` y no un enlace directo: un `<a href="/api/exportar...">` no llevaría la cabecera `X-TDS-Token`. Por eso la petición la hace `fetch` (con el token), el resultado es un `Blob` y se guarda con un enlace `blob:` y el atributo `download`.

Pasos de `useDescarga().descargar(preparar)`:

1. Ignora la llamada si ya hay una en curso (`enCurso` es un `useRef`: la protección no depende de que el botón se haya redibujado).
2. Crea un `AbortController`, pone `ocupado = true`, borra el error y anuncia «Preparando la descarga…».
3. `preparar(senal)` devuelve `{blob, nombre}`. Si `senal.aborted`, no guarda nada.
4. `guardarArchivo(blob, nombre)` crea la URL `blob:`, un `<a hidden download>`, hace clic, lo quita y programa `URL.revokeObjectURL` a los `RETRASO_REVOCAR_MS` (10 000 ms): algunos navegadores leen el `Blob` mientras descargan.
5. Anuncia «Se descargó <nombre>.».
6. En un error, si no fue cancelación, muestra `ErrorApi` (el del servidor), o `ErrorDescarga` con su mensaje, o el genérico «No se pudo descargar. Intente de nuevo.»; vacía la región viva (el error tiene `role="alert"`).
7. Cancelación: `cancelar()` (botón «Cancelar» de `DescargarDatos`, junto a «Preparando la descarga…») y el **desmontaje** del componente (por ejemplo, al abrir otro archivo) llaman `abort()`: la petición se corta y no se guarda ni se muestra nada. `cancelar()` además libera el estado ocupado y anuncia «Se canceló la descarga.»; si enseguida empieza otra descarga, el final de la cancelada no la pisa (`control.current === actual`). El servidor detecta el corte, interrumpe la escritura y libera su cupo (guía del backend, 2.8).

El nombre del archivo es el de la cabecera `Content-Disposition` del servidor (`nombreDeContentDisposition`, con `filename*=UTF-8''...` primero) o el nombre alterno `<archivo>_datos.<ext>` / `<archivo>_paso_N.<ext>`; el script limpia el nombre del servidor con `limpiarNombre` antes de guardarlo.

### 2.9 Anuncios de la región viva

Hay **una sola** región viva en toda la aplicación: el `<div role="status" aria-live="polite" class="solo-lectores">` de `RegionViva`, que `App` monta desde el inicio. Los demás `role="status"` (aviso de borrado de conexiones, conteo de tablas, resultados del formulario de conexión) son regiones locales con su propio texto.

- `AnunciosContexto` (`hooks/useAnunciar.ts`) entrega la función `anunciar(texto)`. Sin proveedor (en una prueba aislada) no hace nada.
- `useAnunciar()` devuelve esa función; `useAnunciarCuando(texto | null)` la llama cuando `texto` pasa a tener valor o cambia (con `null` no hace nada).
- El texto vive en un almacén mínimo fuera de React (`lib/anuncios.ts`); `RegionViva` lo lee con `useSyncExternalStore`, así que anunciar repinta solo la región y no `App` entero.
- `anunciar(texto)` espera `RETARDO_ANUNCIO_MS` (400 ms) y entonces llama `escribirAnuncio`. Si llegan varios anuncios seguidos (por ejemplo, al recorrer opciones con el teclado) solo se anuncia el último (`clearTimeout` del temporizador anterior).
- `escribirAnuncio(texto)` escribe de inmediato (la usan los anuncios de apertura). Si el texto es igual al último escrito, el DOM no cambiaría y no se volvería a leer: se vacía la región y se vuelve a escribir tras `REPETICION_ANUNCIO_MS` (100 ms).
- `reiniciarAnuncios()` cancela lo pendiente y vacía la región; `RegionViva` lo llama al desmontarse.

### 2.10 Errores

- `api/cliente.ts::ErrorApi` (`detalle`, `estado`): es el único tipo de error que llega a la interfaz. `pedirRespuesta` convierte: 401 -> «La sesión venció: recargue la página.»; cuerpo JSON con `detalle` de texto no vacío -> esa frase (la que escribió el servidor); otro cuerpo -> «Ocurrió un error inesperado. Intente de nuevo.»; fallo de red -> «No se pudo conectar con el programa. Compruebe que sigue abierto e intente de nuevo.» (estado 0). Una petición cancelada (`AbortError`) **no** se convierte: se relanza tal cual y `useCarga` la descarta.
- `MensajeError({error, alReintentar})` (`componentes/Estado.tsx`): `role="alert"`, «Error: <detalle>» y, si hay `alReintentar` y el estado no es 401, el botón «Intentar de nuevo» (recargar no sirve con la sesión vencida).
- Las vistas muestran el error del servidor tal cual: el backend escribe frases para la persona usuaria sin datos internos.

---

## 3. Archivo por archivo

### 3.1 `src/main.tsx`

Punto de entrada. Importa `index.css`, `App` y la ruta del icono (`./assets/favicon.svg`, que Vite empaqueta con hash). Agrega el `<link rel="icon">` al `<head>` y renderiza `<App />` en `StrictMode` dentro de `#root`. `StrictMode` ejecuta dos veces los efectos en desarrollo: por eso los efectos con `AbortController` limpian lo que crean.

### 3.2 `src/App.tsx`

Componente raíz (`export default App`). Es el único dueño del estado de «qué está abierto».

**Constantes**

| Nombre | Valor | Para qué |
|---|---|---|
| `TITULO_BASE` | `'Tool Data Science'` | Título de la pestaña del navegador y sufijo cuando hay un archivo abierto |

**Tipos**

| Tipo | Significado |
|---|---|
| `Origen` | `{tipo: 'archivo', archivoId, formato}` o `{tipo: 'bd', conexionId}` |
| `Abierto` | `{numero, origen, info}`: `numero` cambia en cada apertura; `info` es el `InfoDataset` del servidor |
| `Apertura` | `{estado: 'libre'}`, `{estado: 'abriendo', nombre, texto}` o `{estado: 'error', error}` |

**Estado y valores derivados**

| Nombre | Qué es |
|---|---|
| `archivos`, `conexiones` | Resultados de `useCarga` (listas del servidor) |
| `abierto`, `apertura` | Lo abierto y el estado de la apertura |
| `archivosPlegado`, `basesPlegado` | Si cada panel del lateral está plegado en celular; al abrir algo se pliegan los dos |
| `titulo` | `ref` al `<h2>` del archivo (recibe el foco al abrir) |
| `numeroAbierto` | `abierto?.numero` |
| `eleccion` | Paso elegido `{numero, indice}` o `null` |
| `viajeActual`, `viaje`, `totalPasos` | Resultado de `useViaje`, el viaje y la cantidad de pasos |
| `indicePaso` | Paso mostrado (ver 2.3) |
| `paso` | `undefined` sin viaje cargado; si no, `indicePaso` |
| `infoOrigen`, `infoPaso` | Forma del origen y forma del paso mostrado (filas y columnas) |
| `idTitulo` | `useId` del `<h2>` del archivo (lo usa `aria-labelledby` de la sección) |
| `listasCargadas` | Las dos listas respondieron (datos o error) |

**Funciones**

| Función | Qué hace |
|---|---|
| `elegirPaso(indice)` | `useCallback` estable: guarda `{numero: numeroAbierto, indice}`. Debe ser estable para que el diagrama no rehaga sus nodos en cada render de `App` |
| `abrirOrigen(nombre, texto, origen, pedir)` | Flujo común de apertura (2.2) |
| `abrir(archivo, tabla?)` | Abre un archivo con `api.abrir({archivo_id, tabla})` |
| `abrirBD(conexion, tabla, modo, filas?)` | Abre una tabla con `api.abrirBD(cuerpoAbrirBD(...))`; el nombre mostrado es `esquema.tabla` |
| `saltarAlContenido(evento)` | El enlace «Ir al contenido» hace `preventDefault` y enfoca `#contenido` (un ancla sola no siempre mueve el foco) |

**Qué dibuja**: `AnunciosContexto.Provider` con `anunciar` (de `lib/anuncios.ts`); el enlace «Ir al contenido»; `RegionViva`; el encabezado («Todo se procesa en este equipo»); el `<aside>` con `PanelArchivos`, `PanelBasesDatos` y `PanelSesiones`; `<main id="contenido" tabIndex={-1} aria-label="Contenido">` con el error de apertura, el aviso de carga, el texto vacío y, si hay algo abierto, la sección con `<h2>`, el resumen, «Mostrando: …» (si hay pasos), la nota del archivo, el aviso de la sesión reabierta (si hay), `DescargarDatos` con `GuardarSesion` (`.barra-datos`) y `Pestanas`.

### 3.3 `src/api/cliente.ts`

Cliente tipado de la API local. Importa `nombreDeContentDisposition` de `lib/descarga.ts` y los tipos de `api/tipos.ts`.

| Exportación | Qué es |
|---|---|
| `MENSAJE_SESION_VENCIDA` | «La sesión venció: recargue la página.» (401) |
| `MENSAJE_SIN_CONEXION` | «No se pudo conectar con el programa. Compruebe que sigue abierto e intente de nuevo.» |
| `ErrorApi` | `Error` con `detalle` y `estado`; `name = 'ErrorApi'` |
| `leerToken(documento = document)` | Lee `meta[name="tds-token"]`; `''` si falta o empieza con `%` (marca sin reemplazar) |
| `api` | Objeto con una función por endpoint (tabla abajo) |

Internas (no exportadas):

| Función | Qué hace |
|---|---|
| `MENSAJE_GENERICO` | «Ocurrió un error inesperado. Intente de nuevo.» |
| `armarRuta(ruta, consulta)` | Arma la query con `URLSearchParams`; omite `undefined` y `null` |
| `detalleDeError(respuesta)` | 401 -> mensaje de sesión; JSON con `detalle` -> esa frase; si no, el genérico |
| `pedirRespuesta(ruta, opciones)` | Pone `X-TDS-Token`; con `cuerpo` usa `POST` y `Content-Type: application/json`; con `metodo: 'DELETE'` usa DELETE; relanza `AbortError`; otro fallo de red -> `ErrorApi(MENSAJE_SIN_CONEXION, 0)`; respuesta no `ok` -> `ErrorApi(detalle, estado)` |
| `pedir<T>(ruta, opciones)` | Llama a `pedirRespuesta` y devuelve el JSON; con 204 devuelve `undefined` (borrar una conexión) |
| `pedirArchivo(ruta, consulta, nombreAlterno, senal)` | Devuelve `{blob, nombre}`; el nombre sale de `Content-Disposition` o es el alterno |

Endpoints de `api`:

| Función | Método y ruta |
|---|---|
| `archivos(senal?)` | `GET /api/archivos` |
| `tablas(id, senal?)` | `GET /api/archivos/tablas?id` (hojas o tablas de un archivo) |
| `columnas(id, tabla?, senal?)` | `GET /api/archivos/columnas?id&tabla` (columnas sin abrir) |
| `abrir(cuerpo)` | `POST /api/dataset` |
| `conexiones(senal?)` | `GET /api/conexiones` |
| `crearConexion(cuerpo)` | `POST /api/conexiones` |
| `probarConexion(cuerpo)` | `POST /api/conexiones/probar` |
| `borrarConexion(id)` | `DELETE /api/conexiones/{id}` (el id va con `encodeURIComponent`) |
| `tablasBD(id, senal?)` | `GET /api/conexiones/{id}/tablas` |
| `abrirBD(cuerpo)` | `POST /api/dataset/bd` |
| `filas(p, senal?)` | `GET /api/dataset/filas?desde&cantidad&orden&direccion&paso` |
| `perfil(paso?, senal?)` | `GET /api/dataset/perfil?paso` |
| `grafico(p, senal?)` | `GET /api/dataset/grafico?tipo&x&y&agregacion&paso` |
| `viaje(senal?)` | `GET /api/pasos` |
| `agregarPaso(cuerpo)` | `POST /api/pasos` |
| `deshacerPaso()` | `DELETE /api/pasos/ultimo` |
| `quitarPasos()` | `DELETE /api/pasos` |
| `script(paso?, senal?)` | `GET /api/pasos/script?paso` |
| `exportar(formato, paso, nombreAlterno, senal?)` | `GET /api/exportar?formato&paso` (archivo) |

Las funciones que cambian el estado del servidor (abrir, crear, agregar, deshacer, quitar) **no reciben señal**: una vez enviadas no se cancelan desde la interfaz.

### 3.4 `src/api/tipos.ts`, `esquema.ts` y `openapi.json`

- `esquema.ts` y `openapi.json` son **generados** por `npm run tipos` (el backend escribe su OpenAPI con `python -m app.openapi` y `openapi-typescript` lo convierte). No se editan a mano; se regeneran cada vez que cambia `backend/app/esquemas.py`.
- `tipos.ts` solo da nombres cortos a los tipos generados: `Archivo`, `Conexion`, `NuevaConexion`, `Mensaje`, `TablaBD`, `Motor`, `Columna`, `InfoArchivo` (= `InfoDataset`), `PaginaFilas`, `Perfil`, `PerfilColumna`, `Grafico`, `Frecuente`, `Histograma`, `Viaje`, `InfoPaso`, `Paso` (= `InfoPaso['paso']`, unión discriminada por `tipo`), `TipoPaso`, `AgregacionPaso`, `TipoColumna`, `TipoGrafico`, `Agregacion`, `Valor`, `Fila`, `ScriptPython`. Dos tipos están escritos a mano: `Direccion = 'asc' | 'desc'` y `FormatoExportacion = 'csv' | 'parquet' | 'xlsx'`.

### 3.5 `src/hooks/`

**`useCarga.ts`** — `useCarga<T>(clave: string | null, cargar: (senal) => Promise<T>)`

Carga datos cuando cambia `clave`. `null` = no cargar. Devuelve `{datos, cargando, error, recargar}`.

- `claveCompleta = clave + '#' + intento`: `recargar()` suma 1 a `intento` y repite la petición.
- `cargarRef` guarda la última función `cargar` (un efecto sin dependencias la actualiza en cada render) para que el efecto principal dependa solo de la clave y no repita la petición porque `cargar` sea una función nueva.
- El efecto crea un `AbortController`; su limpieza lo aborta (cambio de clave o desmontaje). Una respuesta que llega con la señal ya abortada se descarta: **una respuesta vieja nunca pisa a la nueva**.
- Mientras llega la respuesta de una clave nueva se conservan los datos anteriores (`resultado` no se borra), para que la pantalla no parpadee. `cargando` es verdadero cuando el resultado guardado no corresponde a la clave actual.
- Con error, el resultado guarda `datos: null`: los datos anteriores pertenecerían a otra configuración. Un error que no es `ErrorApi` se convierte en el de «sin conexión».
- `error` solo se devuelve si el resultado corresponde a la clave actual (`alDia`).

**`useViaje.ts`** — `useViaje(numero: number | undefined, alCambiar?: () => void)`

Los pasos del archivo abierto. `numero` es el de la apertura (`Abierto.numero`).

- Carga con `useCarga(numero === undefined ? null : 'viaje:' + numero, api.viaje)`.
- `reciente` guarda `{numero, viaje}` devuelto por la última acción (agregar, deshacer, quitar). `viaje` devuelto = `reciente.viaje` si es de esta apertura; si no, `null` mientras carga, y si no los datos de la carga. Así, al abrir otro archivo no se muestran pasos del anterior.
- `vigente` (`useRef`) guarda el `numero` actual. `ejecutar(accion)`: si la respuesta llega cuando `vigente.current !== numero` (se abrió otro archivo mientras tanto, lección S-5 de la auditoría), no la usa y pide el viaje de la apertura actual (`carga.recargar()`).
- `ejecutar` devuelve `ErrorApi | null` (no lanza): el llamador decide dónde mostrar el error.
- `alCambiar` se llama justo después de `setReciente`, en el mismo lote de estado: un solo render.
- `agregar` se puede cortar: `cancelarAgregar()` aborta el `POST` (devuelve si había alguno) y al cambiar `numero` se aborta solo. Tras cortar pide el viaje y devuelve `Cancelado` (`{cancelado, agregado, total, error}`); `alCambiar` solo se llama si cambió la cantidad de pasos.
- Devuelve `{viaje, error, cargando, recargar, ocupado, agregar, cancelarAgregar, deshacer, quitarTodos}`.

**`useDescarga.ts`** — `useDescarga(): Descarga`

Ver 2.8. Exporta `MENSAJE_DESCARGA_FALLIDA` («No se pudo descargar. Intente de nuevo.») y la interfaz `Descarga {ocupado, error, descargar, cancelar}`. `descargar(preparar)` y `cancelar()` son estables (`useCallback` con `anunciar`). Al desmontar aborta el pedido en curso.

**`useAnunciar.ts`**

`Anunciar` (tipo), `AnunciosContexto` (`createContext` con función vacía), `useAnunciar()` y `useAnunciarCuando(texto)` (ver 2.9).

**`usePaleta.ts`** — `usePaleta(): Paleta`

Lee la paleta de las variables CSS (`leerPaleta(document.documentElement)`) al montar y la vuelve a leer cuando cambia `prefers-color-scheme: dark` (escucha `change` en el `matchMedia`). Así los gráficos siguen al tema del sistema.

**`useAnchoVentana.ts`** — `useAnchoVentana(): number`

`useSyncExternalStore` sobre el evento `resize`; devuelve `window.innerWidth`. Lo usan los gráficos para decidir el modo «estrecho» (< 500 px).

### 3.6 `src/lib/` (lógica pura)

**`lib/anuncios.ts`** — texto de la región viva, fuera de React (2.9). Constantes `RETARDO_ANUNCIO_MS` = 400 (espera antes de anunciar el fin de una carga; agrupa cambios seguidos) y `REPETICION_ANUNCIO_MS` = 100 (pausa entre vaciar la región y repetir un texto igual). Funciones: `suscribirAnuncios(oyente)` y `leerAnuncio()` (para `useSyncExternalStore`), `escribirAnuncio(texto)` (ya; un texto igual al anterior se vacía y se repite), `anunciar(texto, opciones?)` (con espera; es lo que reciben las vistas por contexto; con `{siLibre: true}` no reemplaza un anuncio pendiente: lo usa el aviso de tardanza para no tapar la respuesta a lo que la persona acaba de hacer) y `reiniciarAnuncios()`. Tipo `OpcionesAnuncio`.

**`lib/formato.ts`** — formato en español (`Intl` con idioma `es`).

| Exportación | Qué hace |
|---|---|
| `formatearEntero(n)` | Sin decimales. Con `Intl` «es», los números de 4 cifras no llevan separador de miles («1234»); desde 5 cifras sí («12.345») |
| `textoFilas(n)`, `textoColumnas(n)` | «1 fila» / «3 filas», «1 columna» / «3 columnas» |
| `formatearDecimal(n)` | Hasta 4 decimales |
| `formatearNumero(n)` | Entero sin decimales o decimal con hasta 4 |
| `formatearPorcentaje(parte, total)` | Con un decimal; 0 % si el total es 0 |
| `formatearTamano(bytes)` | B, KB, MB, GB, TB (base 1024; un decimal desde KB) |
| `fechaIsoALocal(iso)` | `AAAA-MM-DD` -> `Date` local (sin el desfase de zona horaria de `new Date('2025-01-01')`); `null` si no es válida |
| `formatearFecha(iso)` | Fecha corta en español; devuelve el texto original si no es válida |
| `formatearCompacto(n)` | Para ejes: hasta 9.999 con 2 decimales como máximo; desde 10.000 «10 mil»; desde 1.000.000 «2,5 M» |
| `formatearCelda(valor, tipo)` | Texto de una celda: `null` si está vacía; booleano «Sí»/«No»; número entero o decimal; fecha formateada; texto tal cual |
| `ETIQUETA_TIPO` | `entero` «Número entero», `decimal` «Número decimal», `texto` «Texto», `fecha` «Fecha», `booleano` «Sí/No» |
| `formatearFechaMs(ms)` | Fecha desde milisegundos (ejes de tiempo) |
| `etiquetaTabla(formato)` | `'Hoja'` (xlsx), `'Tabla'` (sqlite, duckdb) o `null` |
| `formatearUnicos(n, aproximado)` | Con prefijo «≈ » si es aproximado |

**`lib/paleta.ts`** — colores de los gráficos.

| Exportación | Qué es |
|---|---|
| `Paleta` | `{serie, superficie, texto, textoSecundario, cuadricula, base, descartadas}` |
| `PALETA_CLARA`, `PALETA_OSCURA` | Los mismos valores que las variables `--grafico-*` de `index.css` (modo claro y oscuro). Existen como valor por defecto y como referencia para las pruebas |
| `VARIABLES_CSS` | Nombre de la variable CSS de cada color |
| `leerPaleta(elemento)` | Lee las variables con `getComputedStyle`; si una falta, usa el valor de `PALETA_CLARA` |

Una prueba (`opcionesGrafico.test.ts`, «paleta y index.css») comprueba que las constantes coinciden con `index.css`. `descartadas` (gris `#767676` / `#8a8a8a`) cumple contraste mínimo 3:1 contra la superficie.

**`lib/graficos.ts`** — qué combinaciones de gráfico son válidas.

| Exportación | Qué hace |
|---|---|
| `Controles` | `{tipo, x, y, agregacion}`; `y = ''` significa contar filas |
| `ETIQUETA_GRAFICO`, `ETIQUETA_AGREGACION`, `TIPOS_GRAFICO` | Textos y orden de los selectores |
| `columnasX(tipo, columnas)` | Barras: cualquiera. Líneas: numéricas o fecha. Dispersión e histograma: numéricas |
| `columnasY(tipo, columnas)` | Numéricas; vacío para histograma |
| `usaYOpcional(tipo)` | Barras y líneas |
| `agregacionesPermitidas(tipo, y)` | Sin `y`: solo `conteo`; con `y`: `suma` y `promedio`; vacío si el tipo no usa agregación |
| `explicarFalta(tipo, columnas)` | La frase de qué falta (líneas sin fechas ni números, histograma sin números, dispersión con menos de 2 numéricas), o `null` |
| `normalizarControles(c, columnas)` | Deja una combinación válida: corrige X si no es posible (en líneas prefiere una fecha), quita la Y igual a X en dispersión, fuerza Y en dispersión, vacía Y donde no se usa y ajusta la agregación |
| `esValido(c, columnas)` | `true` si no falta nada y normalizar no cambia nada |

**`lib/opcionesGrafico.ts`** — arma las opciones de ECharts. Reglas de diseño del proyecto: una sola serie y sin leyenda; barras de 24 px como máximo con punta redondeada de 4 px; líneas de 2 px; puntos de 8 px o más con un anillo del color de la superficie; cuadrícula sólida de 1 px; el texto nunca usa el color de la serie.

| Constante | Valor | Para qué |
|---|---|---|
| `GROSOR_MAX_BARRA` | 24 | `barMaxWidth` de las barras (px) |
| `GROSOR_LINEA` | 2 | Ancho de las líneas |
| `TAMANO_PUNTO` | 10 | `symbolSize` de la dispersión |
| `RADIO_BARRA` | 4 | Radio de las esquinas superiores de las barras |
| `ANCHO_ESTRECHO` | 500 | Por debajo de este ancho de ventana (px), las barras muestran todas las etiquetas inclinadas 45° |
| `FUENTE` | `system-ui, ...` | Fuente de ejes y tooltips (sin fuentes externas) |
| `REJILLA` | `grid` con `outerBoundsMode: 'same'`, `outerBoundsContain: 'all'` | Que ninguna etiqueta quede fuera del lienzo |

| Función | Qué hace |
|---|---|
| `etiquetaY(g)` | Nombre del eje vertical: «Cantidad de filas», la columna Y (dispersión) o «Suma de X»/«Promedio de X» |
| `tituloGrafico(g)` | «Distribución de X» (histograma), «Y según X» (dispersión), «<etiqueta Y> por X» |
| `descripcionGrafico(g)` | Texto del `aria-label` del lienzo: título, tipo, cantidad de puntos y la indicación de «Ver como tabla» |
| `esAnchoEstrecho(ancho)` | `ancho < ANCHO_ESTRECHO` |
| `construirOpciones(g, paleta, tipoX, ancho?)` | Opciones según el tipo. Barras y histograma comparten `barras()` (el histograma pega las barras y las separa 2 px con el color de la superficie; en barras con más de 8 categorías se inclinan 30°). Líneas: eje de tiempo si X es fecha (datos `[ms, y]`), `showSymbol` solo con 40 puntos o menos. Dispersión: puntos con anillo. Todos los tooltips usan `renderMode: 'richText'` (la CSP bloquearía el estilo en línea del modo HTML) |
| `construirOpcionesMini(h, paleta)` | Mini histograma del perfil: sin ejes, tooltip ni animación; los números están en texto en la tarjeta |
| `tooltipBase`, `ejeBase`, `ejeY`, `ejeTexto`, `barras`, `marca`, `textoX`, `textoNumero`, `aNumero` | Ayudas internas |

**`lib/conexion.ts`** — lógica pura de las conexiones a bases de datos.

| Exportación | Qué hace |
|---|---|
| `MOTORES`, `NOMBRE_MOTOR` | `postgresql`, `mysql`, `sqlserver` y sus nombres («PostgreSQL», «MySQL o MariaDB», «SQL Server») |
| `SERVIDOR_POR_DEFECTO` | `'127.0.0.1'` |
| `FILAS_POR_DEFECTO` | 1 000 000 (las filas de «Una parte») |
| `FILAS_MAXIMO` | 1 000 000 000 (el máximo que acepta el backend) |
| `Cifrado`, `OPCIONES_CIFRADO` | `verificado` «Cifrada y comprobada», `sin_verificar` «Cifrada sin comprobar», `sin_cifrado` «Sin cifrar» |
| `esServidorLocal(servidor)` | Misma regla que `es_local` del backend: `localhost` (con punto final opcional), 127.0.0.0/8, `::1` y `::ffff:127.x.x.x`. Internas: `octetos` (IPv4) y `gruposIPv6` (analiza `::` y la IPv4 final) |
| `opcionesCifrado(motor, servidor)` | En este equipo, las tres sin «recomendada». Remoto: «verificado» con «(recomendada)»; en SQL Server remoto no se ofrece «verificado» (FreeTDS cifra pero no comprueba el certificado) |
| `cifradoPosible(motor, servidor, elegido)` | El elegido si está entre las opciones; si no, `sin_verificar` |
| `validarServidor(texto, motor?)` | Mensaje o `undefined`. Patrón `[A-Za-z0-9:][A-Za-z0-9.\-:]*`; rechaza vacío y caracteres no permitidos; en SQL Server rechaza `:` (IPv6 sería ambiguo con `servidor:puerto` en pymssql) |
| `puertoPorDefecto(motor)` | 5432, 3306 o 1433 como texto |
| `puertoAlCambiarMotor(motorNuevo, puertoActual, puertoEscrito)` | El del motor nuevo, salvo que la persona ya haya escrito un puerto |
| `descripcionConexion(c)` | «<Motor> · servidor:puerto/base · cifrada/sin cifrar...» |
| `validarFilas(texto)` | Entero de 1 a `FILAS_MAXIMO`; explica en una frase si es vacío, menor que 1, decimal, con letras o demasiado grande |
| `validarPuerto(texto)` | Entero de 1 a 65535 |
| `etiquetaTablaBD(t)` | `esquema.nombre` |
| `filtrarTablas(tablas, texto)` | Filtro sin distinguir mayúsculas sobre `esquema.nombre` |
| `ModoCarga`, `cuerpoAbrirBD(id, tabla, modo, filas?)` | Cuerpo de `POST /api/dataset/bd`; en modo `completa` no envía `filas` |

**`lib/descarga.ts`** — guardar archivos desde el navegador (todo local, sin peticiones externas).

| Exportación | Qué hace |
|---|---|
| `nombreDeContentDisposition(cabecera)` | `filename*=UTF-8''...` (decodificado) tiene prioridad; si no, `filename` simple con o sin comillas; `null` si falta. Pasa por `limpiarNombre` |
| `limpiarNombre(nombre)` | Cambia `\ / : * ? " < > |` y caracteres de control por `_`; vacío -> `'descarga'` |
| `nombreDescarga(archivo, sufijo, extension)` | `<archivo sin extensión>_<sufijo>.<extensión>` (`ventas.csv` + `barras` + `png` -> `ventas_barras.png`) |
| `ErrorDescarga` | Error con un mensaje listo para mostrar |
| `RETRASO_REVOCAR_MS` | 10 000: tiempo que el enlace `blob:` sigue vivo tras el clic |
| `guardarArchivo(blob, nombre)` | Ver 2.8 |
| `ExportadorGrafico` | Interfaz `{png(fondo): Promise<Blob>, svg(fondo): Promise<string>}` que implementa `LienzoEcharts` |

**`lib/viaje.ts`** — datos derivados del viaje. Sin React.

| Constante | Valor | Para qué |
|---|---|---|
| `ALTO_NODO` | 92 | Alto fijo de un nodo del diagrama (px); coincide con `.nodo-paso` en CSS |
| `SEPARACION_NODOS` | 40 | Espacio vertical entre nodos |
| `MARGEN_DIAGRAMA` | 24 | Espacio libre arriba y abajo |
| `OPACIDAD_ENLACES` | 0.8 | Opacidad de los enlaces del Sankey (azul y gris superan 3:1 contra el fondo, WCAG 1.4.11) |
| `OPACIDAD_DESCARTADAS` | 0.85 | Opacidad de los enlaces de filas descartadas |
| `PASOS_CON_ETIQUETA_LARGA` | 3 (interna) | Con más de 3 pasos el Sankey usa etiquetas cortas aunque la pantalla sea ancha, porque los nombres completos se pisan |
| `FUENTE` | system-ui | Igual que en `opcionesGrafico.ts` |

| Función | Qué hace |
|---|---|
| `altoDiagrama(nodos)` | `nodos × ALTO_NODO + (nodos-1) × SEPARACION_NODOS + 2 × MARGEN_DIAGRAMA` |
| `descartadas(p)` | Filas que el paso quitó: 0 en una agrupación (que las combina en grupos) y en una consulta SQL; nunca negativo (una unión puede sumar filas) |
| `cambioDeFilas(p)` | Frase corta: «3 filas descartadas», «10 filas combinadas en 2 grupos» o `null` |
| `encabezadoPaso(viaje, indice)` | «Origen» o «Paso 2 de 3: <descripción>» |
| `formaDelPaso(viaje, info, indice)` | Filas y columnas tras ese paso (0 = origen) |
| `construirDiagrama(viaje, elegido)` | Nodos (`paso-0` y `paso-N`) y arcos; cada nodo trae `titulo`, `detalle`, `descartadas` y `elegido`; el título empieza por «Paso N:» para que el corte con «…» no lo oculte (U-2). Los nodos son `draggable/selectable/connectable/focusable: false` |
| `queSucedio(p)` | «Se combinaron en N grupos», «La unión repite filas que coinciden», «Se descartaron N filas», «La consulta devolvió N filas» o «Las filas no cambian» |
| `filasFlujo(viaje)` | Una fila por paso para la tabla alternativa del Sankey |
| `datosSankey(viaje)` | Nodos y enlaces: cada etapa pasa a la siguiente las filas conservadas (`min(antes, después)`; en agrupar y en la consulta SQL, todas) y manda las descartadas a un nodo «Descartadas en el paso N». No crea enlaces de valor 0 |
| `etiquetaCorta(nombre)` | «Paso 2: Filtrar…» -> «Paso 2»; «Descartadas en el paso 2» -> «Descartadas 2» |
| `descripcionSankey(viaje)` | `aria-label` del lienzo |
| `opcionesSankey(datos, paleta, estrecho)` | Opciones de ECharts: etiquetas con halo del color del fondo (`textBorderWidth: 3`) para llegar a 4,5:1 en modo oscuro; `right` 88 px (estrecho) o 160 px; ancho de etiqueta 80 o 150 px; las descartadas también se distinguen por su nombre (el color no es la única señal) |

**`lib/pasos.ts`** — formulario «Agregar paso» sin React.

| Exportación | Qué hace |
|---|---|
| `TIPOS_PASO`, `ETIQUETA_PASO` | Los ocho tipos: filtrar, cambiar_tipo, limpiar_nulos, renombrar, columna_calculada, agrupar, unir, sql, con su etiqueta |
| `ETIQUETA_OPERADOR_FILTRO`, `ETIQUETA_OPERADOR_CALCULO`, `ETIQUETA_FUNCION`, `ETIQUETA_UNION` | Textos de los selectores (operadores de filtro, operaciones de cálculo, funciones de agrupación, tipo de unión) |
| `TIPOS_DESTINO`, `esNumerica(tipo)` | Tipos de destino de «cambiar tipo» y si un tipo es numérico |
| `operadoresFiltro(tipo)` | Operadores con sentido por tipo: texto sin comparaciones de orden pero con «contiene»; booleano solo igual, distinto y vacíos; el resto sin «contiene» |
| `necesitaValor(operador)` | `false` para `vacio` y `no_vacio` |
| `Borrador` | Estado del formulario con los campos de todos los tipos (`tipo`, `columna`, `operador`, `valor`, `nuevoTipo`, `columnasNulos`, `accion`, `nuevoNombre`, `nombre`, `izquierda`, `operadorCalculo`, `derechaModo`, `derechaColumna`, `derechaNumero`, `por`, `agregaciones`, `archivoId`, `tabla`, `columnaIzquierda`, `columnaDerecha`, `tipoUnion`, `consulta`) |
| `tipoDestinoPorDefecto(actual)` | Primer tipo de destino distinto del actual (cambiar al mismo tipo no sirve) |
| `borradorInicial(columnas, tipo = 'filtrar')` | Borrador con valores por defecto: primera columna, primera numérica para los cálculos, conteo para agrupar |
| `convertirValor(texto, tipo)` | Texto -> valor del tipo o `null` si no sirve. Números con coma o punto (los enteros rechazan decimales); booleanos `sí/si/verdadero/true` y `no/falso/false`; fechas solo `AAAA-MM-DD` y válidas (rechaza 2025-02-31) |
| `ayudaValor(tipo)` | Frase que explica cómo escribir un valor de ese tipo |
| `ErrorFormulario` | `{campo, mensaje}`; `campo` es el id del elemento que recibirá el foco |
| `CAMPOS_PASO` | Ids de los campos (`paso-columna`, `paso-valor`, `paso-nuevo-nombre`, ...); el formulario y las pruebas los usan |
| `armarPaso(b, columnas)` | `{paso}` con el cuerpo que espera el servidor, o `{error}` con una frase. Reglas: «contiene» siempre compara texto aunque la columna sea numérica; rellenar vacíos acepta número si todas las columnas elegidas son numéricas y Sí/No si todas son booleanas, si no texto; renombrar rechaza un nombre existente; columna calculada rechaza nombre repetido y división entre cero; agrupar permite cero columnas de grupo (resume toda la tabla) pero exige al menos un cálculo y columna en todos menos en el conteo; unir exige archivo, columna propia y columna del otro archivo, y envía `tabla` solo si hay |
| `citar(nombre)` | Nombre de columna como se escribe en SQL: entre comillas dobles (duplicando las internas) si no es un identificador simple o es una palabra reservada de DuckDB |
| `ejemploSQL(columnas)` | Cuenta filas por la primera columna de texto; sin columnas de texto, las primeras 100 filas |
| `nombresCortos(pasos)` | Los mismos nombres sin explicación, para la ayuda corta |
| `MAX_CONSULTA` | 10 000 caracteres |
| `nombresConsulta(pasos)` | Frase con los nombres que puede leer una consulta (`anterior`, `origen`, `paso_1`…) |
| internas | `tipoDe`, `tiposObjetivo`, `valorRelleno`, `RESERVADAS` |

### 3.7 `src/componentes/`

**`RegionViva.tsx`** — la región viva permanente (`role="status"`, `aria-live="polite"`, `.solo-lectores`); lee el texto de `lib/anuncios.ts` con `useSyncExternalStore` y llama `reiniciarAnuncios` al desmontarse.

**`Estado.tsx`** — `Cargando({texto})` (párrafo con rueda decorativa; **no** es región viva: nace con su texto y los lectores no lo anunciarían, por eso la carga se anuncia en la región viva de `App`), `MensajeError({error, alReintentar?})` (2.10), `Vacio({children})` y `AvisoTardanza()` (aviso que aparece a 1 segundo de estar montado; ver 2.6).

**`PanelArchivos.tsx`** — lista de archivos. Props: `archivos`, `cargando`, `error`, `abriendo`, `abiertoId`, `abiertaHoja`, `plegado`, `alActualizar`, `alAbrir(archivo, hoja?)`, `alPlegar`. Constante `FORMATO` (etiqueta legible por extensión: CSV, TSV, JSON, JSON por líneas, Parquet, Feather, Excel, SQLite, DuckDB). Estado: `elegido` (id del archivo con selector desplegado). Cada archivo es un botón con `aria-current` si está abierto y `aria-expanded` si tiene hojas o tablas; muestra «carpeta · formato · tamaño» y «· Abierto · Hoja X». «Actualizar» y los botones de la lista usan `aria-disabled` (E-011). «Ocultar lista» / «Mostrar lista» solo en celular (`.solo-celular`). Subcomponente `SelectorHoja({archivo, abriendo, abiertaHoja, alAbrir})`: `useCarga('hojas:<id>')`, estado `hoja` (por defecto la primera) y `useAnunciarCuando` con «Hojas listas: N» o «Tablas listas: N».

**`PanelBasesDatos.tsx`** — sección «Bases de datos». Props: `conexiones` (resultado de `useCarga`, cargado por `App`), `abriendo`, `abiertaConexionId`, `plegado`, `alAbrir`, `alPlegar`. Estado: `formulario` (abierto), `conTablas` (id con tablas desplegadas), `aBorrar` (id con confirmación), `errorBorrar`, `borrando`, `aviso` (texto de la región `role="status"`, siempre presente aunque vacía). Referencias: `botonNueva`, `botonCancelarBorrado`, `botonBorrar` (por id), `tituloFormulario` y `focoPendiente` (a dónde llevar el foco tras el siguiente dibujo: `'nueva'`, `'formulario'` o el id de la conexión; un efecto sin dependencias lo aplica en cuanto el botón existe). Flujos: borrar pide confirmación («¿Borrar la conexión «X»? También se elimina su contraseña guardada. Las bases de datos no se modifican.») con el foco en «Cancelar» y Escape para cancelar; al borrar con éxito avisa «Se borró la conexión X.», recarga la lista y lleva el foco a «Nueva conexión» (o al encabezado del formulario si estaba abierto); al guardar una conexión avisa «Se guardó la conexión X.».

**`FormularioConexion.tsx`** — formulario de conexión nueva. Props: `alGuardar(conexion)`, `alCancelar`, `refTitulo?`. Estado: `nombre`, `motor`, `servidor`, `puerto`, `puertoEscrito` (si la persona ya escribió el puerto), `base`, `usuario`, `cifrado`, `contrasena`, `errores`, `ocupado` (`'probando'` / `'guardando'` / `null`), `resultado` (`ok` con aviso opcional, `error` o `null`). `activo` (`useRef`) evita actualizar el estado después de desmontar. `cifradoEfectivo = cifradoPosible(...)` (si el motor o el servidor cambian y la opción ya no es posible, se usa la cifrada que queda). `validar()` valida todos los campos, muestra los errores y lleva el foco al primero. `probar()` -> `POST /api/conexiones/probar` (nada se guarda); `guardar()` -> `POST /api/conexiones`. **La contraseña vive solo en el estado local**: se vacía al guardar y al cancelar, y el formulario se desmonta al cerrarse; nunca se devuelve ni se muestra. La función interna `campo(...)` dibuja un campo con etiqueta, ayuda y error asociados por `aria-describedby`, y al escribir borra el resultado de la última prueba y el error de ese campo. Regiones permanentes `role="status"` para las notas de cifrado y el resultado (E-021: por eso las pruebas buscan la región de la aplicación con `.aplicacion > [role="status"]`). Un efecto lleva el resultado a la vista (`scrollIntoView({block: 'nearest'})`) porque en el panel lateral con desplazamiento quedaba bajo los botones.

**`TablasConexion.tsx`** — tablas de una conexión. Props: `conexion`, `abriendo`, `alAbrir`. Constantes: `MAXIMO_VISIBLES` = 300 (tablas dibujadas a la vez; con más, la búsqueda las acota) y `RETARDO_CONTEO_MS` = 400 (espera antes de actualizar el texto del conteo). `ConteoTablas({texto, id})`: región `role="status"` siempre presente cuyo texto cambia con retardo para no anunciar cada tecla. Estado: `busqueda`, `elegida`, `modo` (`completa` / `parte`), `textoFilas` (por defecto `FILAS_POR_DEFECTO`), `errorFilas`. `useCarga('tablasbd:<id>')`; `filtradas` con `useMemo` (solo cuando cambian lista o búsqueda). Al elegir una tabla, el foco pasa a la leyenda de las opciones («Qué cargar de esquema.tabla»), sin recorrer las demás. Opciones: «Toda la tabla» o «Una parte: las primeras N filas» (aviso: son las primeras filas que entrega la base, no una muestra al azar); escribir en el campo de filas cambia el modo a «parte». `abrir()` valida con `validarFilas` y enfoca el campo si hay error. «Elegir otra tabla» lleva el foco al buscador (volver con Tab recorrería hasta 300 tablas).

**`Pestanas.tsx`** — 2.3. Constantes `SILENCIO` (anunciador vacío) y `PESTANAS`. `PanelDelPaso` interno.

**`TablaDatos.tsx`** — 2.4. Constantes `FILAS_POR_PAGINA_NORMAL` = 100, `COLUMNAS_TABLA_ANCHA` = 100, `FILAS_POR_PAGINA_ANCHA` = 25, `NUMERICOS` (`entero`, `decimal`), `funciones` (`tableFeatures({rowSortingFeature})`). Subcomponente `Celda`.

**`PerfilVista.tsx`** — 2.5. Constante `LOTE_TARJETAS` = 50. Subcomponentes `TarjetaColumna({columna, filas})` y `Frecuentes({columna})` (barra proporcional al conteo mayor; `aria-hidden` porque el número está en texto).

**`MiniHistograma.tsx`** — `MiniHistograma({histograma})`: `usePaleta`, `construirOpcionesMini` y `LienzoEcharts` cargado con `lazy` dentro de `Suspense` con un marcador del mismo tamaño (`.mini-histograma`, `aria-hidden`: decorativo, sin `etiqueta`).

**`GraficosVista.tsx`** — 2.6. Constantes: `cargarLienzo` (función de precarga), `MAX_FILAS_TABLA` = 500 y `EXPLICACION_TIPO` (una frase por tipo de gráfico). Las cuatro frases de explicación se dibujan apiladas en el mismo lugar (`.nota-apilada`, solo la activa visible) para que la más larga fije el alto y el gráfico no se mueva al cambiar de tipo. Subcomponentes `CampoReservado` (2.6, punto 8), `ResultadoGrafico` y `TablaPuntos`. Los id de los selectores salen de `useId`.

**`LienzoEcharts.tsx`** — envoltorio de ECharts (export `default`, para `lazy`). Registra con `echarts.use([...])` solo `BarChart`, `LineChart`, `SankeyChart`, `ScatterChart`, `GridComponent`, `TooltipComponent`, `CanvasRenderer` y `SVGRenderer` (el dibujante SVG no se carga aparte: `echarts/renderers` es la única entrada que permite el `exports` de ECharts 6.1.0 y trae los dos). Props: `opciones`, `etiqueta?` (sin etiqueta el lienzo es decorativo: `aria-hidden`), `className?`, `exportador?`. Un efecto crea la instancia y un `ResizeObserver` que llama `resize()` solo si el contenedor mide más de 0 (con la pestaña oculta mide 0); la limpieza desconecta el observador y destruye la instancia. Otro efecto aplica `setOption({animation: !reducir, ...opciones}, {notMerge: true})`. `useImperativeHandle` implementa `png` y `svg` (2.6).

**`PanelSesiones.tsx`** — sección «Sesiones». Props: `sesiones` (resultado de `useCarga`, cargado por `App`), `abriendo`, `plegado`, `alAbrir`, `alPlegar`. Cada sesión muestra nombre, origen, pasos (`textoPasos`) y fecha (`fechaSesion`), con «Abrir», «Renombrar», «Exportar» y «Borrar» (el nombre de la sesión va en un texto solo para lectores). «Abrir» queda `aria-disabled` mientras se abre otra cosa y se enlaza con `aria-describedby` al motivo («Espere: se está abriendo otra cosa.»). «Renombrar» abre un formulario en línea (foco en el campo; Escape cancela; nombre vacío da un error asociado al campo) y devuelve el foco a «Renombrar». «Borrar» pide confirmación con el foco en «Cancelar»; al borrar el foco va a «Importar sesión». «Exportar» usa `useDescarga` con `api.exportarSesion`. «Importar sesión» es un botón que abre un `<input type="file" hidden>`: rechaza más de 1 MB (`errorTamanoSesion`) sin enviar, lee con `File.text()`, comprueba que sea JSON y envía el contenido; los errores del servidor se muestran con su frase. Los avisos van en una región `role="status"` siempre presente.

**`GuardarSesion.tsx`** — «Guardar sesión» (junto a «Descargar datos», con `key={abierto.numero}`). Props: `nombreSugerido` (nombre del archivo abierto) y `alGuardar` (recarga la lista). El botón abre un formulario en línea con foco en el campo; al guardar muestra «Se guardó la sesión «X».» y devuelve el foco al botón; Escape cancela.

**`lib/sesiones.ts`** — lógica pura: `Origen`, `MAX_BYTES_SESION` (1 000 000), `validarNombreSesion`, `errorTamanoSesion`, `textoPasos`, `textoConsultasSQL` (la confirmación de una sesión importada dice cuántas consultas SQL trae), `fechaSesion`, `resumenPasosAplicados` y `origenDeSesion` (receta del servidor a `Abierto.origen`).

**`BotonesImagen.tsx`** — «Descargar PNG» y «Descargar SVG». Props: `exportador` (ref), `nombreBase`, `tipo`. Si el gráfico aún no está listo lanza `ErrorDescarga('El gráfico todavía no está listo. Espere un momento e intente de nuevo.')`. Los botones usan `aria-disabled={ocupado}`.

**`DescargarDatos.tsx`** — formato (selector CSV, Parquet, Excel; por defecto CSV) y «Descargar datos». Props: `paso`, `nombreArchivo` y `filas` (del paso mostrado). Constantes `FORMATOS`, `FILAS_EXCEL_LENTO` (200 000) y `NOTA_EXCEL`. El nombre alterno usa el sufijo `paso_N` o `datos` (sin paso). Con Excel y más de `FILAS_EXCEL_LENTO` filas muestra la nota «Excel con muchas filas puede tardar varios segundos. CSV o Parquet son más rápidos.», enlazada al botón con `aria-describedby`; con Excel elegido el espacio de la nota queda reservado (`.nota-descarga`: dos líneas en celular, una desde 640 px). Mientras prepara muestra «Preparando la descarga…» con «Cancelar» (el foco vuelve a «Descargar datos»), y el error si falla. Si la descarga termina sola con el foco en «Cancelar» (que desaparece), un efecto devuelve el foco a «Descargar datos» en vez de dejarlo en el cuerpo de la página.

**`ViajeVista.tsx`** — 2.7. Constante `cargarDiagrama` (precarga). Props: ver `PropsViaje`. Estado: `formulario`, `confirmando`, `errorAccion`; referencias de botones y `pendiente` (`{foco: 'ultimo' | 'origen' | null, anuncio: 'agregado' | 'quitado' | 'todos'}`). `useDescarga` propio para el script. Funciones: `agregar`, `deshacer`, `quitarTodos`, `descargarScript`, `cancelarConfirmacion`, `elegir(indice)` (ignora el paso ya elegido, lo elige y anuncia «Se muestra el paso N: …» u «Origen»). El efecto con `[total]` ejecuta el `pendiente` y lleva un `eslint-disable` de `exhaustive-deps` justificado: solo cambia `total` cuando llega el viaje actualizado y `pasos`/`anunciar` son los de ese mismo render. Subcomponentes `ItemPaso` y `DetallePaso` (en un paso SQL muestra la consulta completa en un `<pre>` enfocable, `role="region"`, «Consulta SQL del paso N»). Si los pasos no se pueden cargar muestra el error con «Intentar de nuevo» y las demás pestañas siguen funcionando.

**`FormularioPaso.tsx`** — formulario de un paso. Props: `columnas`, `posicion`, `alGuardar(paso) => Promise<ErrorApi | null>`, `alCancelar`. Estado: `b` (`Borrador`), `error` (`ErrorFormulario`), `errorApi`, `guardando`, `errorSinCampo`. Al montarse enfoca el encabezado. `Campo({id, etiqueta, ayuda?, error?, opcional?, children})` dibuja etiqueta, control, ayuda y error, y marca `aria-required` en el control salvo que sea opcional. `marca(campo)` y `mensaje(campo)` asocian el error al campo (`aria-invalid`, `aria-describedby`). `CamposUnir` (2.7) usa tres `useCarga` encadenados y varios efectos: elige por defecto la primera hoja o tabla, anuncia «Columnas del otro archivo listas: N.» y elige por defecto la columna del otro archivo que se llama igual a la elegida. Los campos por tipo: filtrar (columna, condición, valor con ayuda según el tipo), cambiar tipo (columna y nuevo tipo; avisa que los valores que no se puedan convertir quedan vacíos), limpiar vacíos (casillas de columnas, acción y valor de relleno), renombrar, columna calculada (nombre, primera columna, operación, «Con» columna o número) y agrupar (casillas «Agrupar por», cálculos con «Agregar otro cálculo» y «Quitar cálculo N»). Consulta SQL (`CamposSQL`): `<textarea>` monoespaciado de 6 líneas, sin corrector y sin `maxlength` (más de 10.000 caracteres es un error del campo, no un recorte); Ctrl+Enter envía; la ayuda corta está asociada al campo y el error va antes que ella; la lista de columnas es enfocable solo si se desplaza; `<details>` «Ayuda, columnas y ejemplo» con las columnas de `anterior`, un ejemplo y «Usar este ejemplo» (`aria-disabled` si el campo no está vacío). Recibe además `pasosPrevios`.

**`SankeyFilas.tsx`** — 2.7. Estado `comoTabla`; `useMemo` de las opciones; `flujo = filasFlujo(viaje)`; la tabla alternativa usa `<th scope="row">` para el paso (B-6).

**`DiagramaViaje.tsx`** — 2.7. Export `default` (para `lazy`). Constantes: `tiposDeNodo = {paso: NodoDelPaso}` y `opcionesAjuste = {padding: 0.1, minZoom: 1, maxZoom: 1}` (ambas fuera del componente para que React Flow no las vea como nuevas en cada render). `NodoDelPaso({data})`: `div.nodo-paso` con título, detalle, filas descartadas y «Mostrando este paso» si es el elegido; el elegido se distingue también por un borde más grueso (no solo por color). Los `Handle` son invisibles. `AjusteAlTamano`: ver 2.7. Props de React Flow importantes: `nodesFocusable={false}`, `edgesFocusable={false}`, `elementsSelectable={false}`, `disableKeyboardA11y`, `panOnDrag={false}`, `zoomOnScroll/Pinch/DoubleClick={false}`, `preventScrolling={false}` (para que la rueda desplace la página), `proOptions={{hideAttribution: true}}` (permitido por la licencia MIT; el crédito está en el README raíz).

---

## 4. Estilos

Un solo archivo, `src/index.css` (unas 1.390 líneas), sin preprocesador ni módulos CSS. Se importa en `main.tsx`.

### Organización

| Sección (comentario del archivo) | Contenido |
|---|---|
| Variables en `:root` y `@media (prefers-color-scheme: dark)` | Tema claro y oscuro |
| Reinicio y base | `box-sizing: border-box`, márgenes de títulos y párrafos en 0, fuente del sistema, `:focus-visible` |
| `.enlace-saltar`, `.principal:focus`, `.solo-lectores` | Accesibilidad global |
| Estructura | `.aplicacion`, `.encabezado`, `.cuerpo`, `.lateral`, `.principal` |
| Botones y controles | `.boton`, `.boton-secundario`, `select`, `label` |
| Panel de archivos | `.panel*`, `.lista-archivos`, `.archivo*`, `.selector-hoja` |
| Sesiones | `.barra-datos`, `.guardar-sesion`, `.formulario-sesion` (el panel reutiliza `.panel-cuerpo-bd`, `.lista-conexiones`, `.conexion` y `.confirmacion`) |
| Bases de datos | `.panel-cuerpo-bd`, `.lista-conexiones`, `.conexion`, `.confirmacion`, `.formulario-conexion`, `.error-campo`, `.advertencia`, `.resultado-*`, `.tablas-conexion`, `.lista-tablas`, `.tabla-bd*`, `.opciones-carga`, `.opcion*`, `.entrada-filas` |
| Estados | `.estado*`, `.rueda` (animación de carga), `.estado-error`, `.estado-vacio` |
| Archivo abierto | `.titulo-abierto`, `.hoja`, `.resumen`, `.nota-abierta`, `.pestanas`, `.pestana`, `.panel-pestana` |
| Tabla | `.tabla-contenedor`, `.tabla`, `.orden`, `.orden-flecha`, `.celda-vacia`, `.paginacion*` |
| Perfil | `.rejilla-perfil`, `.tarjeta*`, `.etiqueta`, `.datos`, `.mini-histograma`, `.subtitulo`, `.frecuente*`, `.barra*` |
| Gráficos | `.controles-grafico`, `.campo`, `.figura-*`, `.nota`, `.nota-apilada`, `.lienzo-grafico`, `.tabla-puntos` |
| Viaje de los datos | `.viaje*`, `.paso-mostrado`, `.formulario-paso`, `.lista-casillas`, `.fila-agregacion`, `.lista-pasos`, `.item-paso*`, `.detalle-descripcion`, `.lista-columnas*`, `.campo-consulta`, `.bloque-consulta`, `.ayuda-consulta*`, `.detalle-consulta` |
| Diagrama | `.diagrama-viaje`, `.nodo-paso*`, `.lienzo-sankey` (sobrescribe variables de React Flow: `--xy-edge-stroke-default`, `--xy-background-color-default`, `--xy-node-border-radius-default`) |
| Descargas | `.descarga-datos*`, `.acciones-figura`, `.acciones-imagen` |

### Variables de tema

Definidas en `:root` (claro) y redefinidas dentro de `@media (prefers-color-scheme: dark)` (oscuro): el modo oscuro es una paleta elegida aparte, no una inversión. `color-scheme: light dark` hace que controles nativos sigan el tema.

| Variable | Claro | Oscuro | Uso |
|---|---|---|---|
| `--fondo` | `#f9f9f9` | `#0b0b0b` | Fondo de la página |
| `--superficie` | `#ffffff` | `#191919` | Paneles, tarjetas, nodos |
| `--texto` | `#191919` | `#efefef` | Texto |
| `--texto-secundario` | `#5c5c5c` | `#a3a3a3` | Notas, detalles |
| `--borde` | `#dcdcdc` | `#303030` | Bordes de paneles |
| `--borde-control` | `#767676` | `#8a8a8a` | Borde de botones de archivo y nodos; contraste mínimo 3:1 contra la superficie y el fondo |
| `--acento` | `#1a5fb4` | `#338ced` | Botones, foco, enlaces. Es distinto del azul de las series de los gráficos para cumplir 4,5:1 sobre el fondo |
| `--acento-texto` | `#ffffff` | `#0b0b0b` | Texto sobre el acento |
| `--acento-suave` | `#e8f1fc` | `#0e2033` | Fondo del botón secundario al pasar el puntero. En oscuro `#0e2033` porque con `#12263b` el texto de acento daba 4,48:1 y con `#0e2033` da 4,80:1 |
| `--error`, `--error-fondo` | `#b3261e`, `#fdecea` | `#ff8a80`, `#3a1613` | Errores |
| `--grafico-serie` | `#257de0` | `#338ced` | Color de la serie (lo lee `paleta.ts`) |
| `--grafico-superficie`, `--grafico-texto`, `--grafico-texto-secundario`, `--grafico-cuadricula`, `--grafico-base`, `--grafico-descartadas` | ver `paleta.ts` | ver `paleta.ts` | Resto de la paleta de gráficos |
| `--espacio-1` a `--espacio-5` | 4, 8, 12, 16 y 24 px | igual | Espaciado |
| `--radio` | 8 px | igual | Esquinas |
| `--fuente` | `system-ui, -apple-system, 'Segoe UI', sans-serif` | igual | Sin fuentes externas |

### Reglas importantes

- **Contenedores con desplazamiento (E-007 y E-021).** En 360 px la página se desplazaba en horizontal porque el texto oculto con `position: absolute` (clase `.solo-lectores`) dentro de un contenedor con `overflow: auto` sin `position: relative` se posicionaba respecto de otro ancestro y ensanchaba la página. Regla: todo contenedor con desplazamiento que tenga hijos con `position: absolute` lleva `position: relative` (`.tabla-contenedor`, `.lista-tablas`, `.acciones-conexion .boton`, `.tablas-conexion`, `.figura-cuerpo`, `.diagrama-viaje` y `.lienzo-sankey` lo declaran). Segunda causa (E-021): una cuadrícula con campos y un `select` con opciones largas ensanchó la página a 463 px; regla: las cuadrículas llevan `grid-template-columns: minmax(0, 1fr)` (`.viaje`, `.viaje-cuerpo`, `.descarga-datos-controles`, `.formulario-conexion`). Se comprueba con `scrollWidth <= innerWidth` a 360 px en E2E.
- **Tamaño táctil.** `.boton` y `select` miden `min-height: 44px` en celular y 36 px desde 1024 px de ancho; `.opcion` y `.opcion-interna` (casillas y opciones de radio) miden 44 px en celular y 24 px en escritorio (el mínimo de WCAG 2.5.8 es 24 px); los radios miden 24 × 24 px.
- **Botones deshabilitados.** Los botones usan `aria-disabled="true"` (no `disabled`, E-011) y la regla `.boton[aria-disabled='true']` los muestra con opacidad 0,5, cursor `not-allowed` y **borde punteado del color del texto** (la marca no depende del color); el relleno se reduce 1 px para que el botón no cambie de tamaño.
- **Foco.** `:focus-visible` dibuja un contorno de 3 px con `--acento` y 2 px de separación. En los contenedores con desplazamiento que recortarían el contorno (`.pestana`, `.orden`, `.lista-archivos` y `.lista-tablas`) el contorno va hacia dentro (`outline-offset: -3px`). El enlace «Ir al contenido» está fuera de pantalla (`top: -200px`) y baja al recibir el foco. `.principal:focus` no dibuja contorno: el contenido recibe el foco solo desde ese enlace.
- **Contraste alto de Windows.** `@media (forced-colors: active)`: la pestaña elegida se subraya (`Highlight`, 3 px), porque los colores de borde se reemplazan.
- **A 320 px** (`@media (max-width: 359px)`): las pestañas se parten en filas y reducen su relleno para que la barra no se desplace.
- **Reducción de movimiento.** `@media (prefers-reduced-motion: reduce)` detiene la rueda de carga; ECharts se configura con la misma preferencia en JS.
- **Estabilidad visual (CLS).** El cuerpo del panel de archivos reserva `min-height: 16rem` en celular y su lista tiene `max-height: 16rem` con desplazamiento interno; `.principal section[aria-busy='true']` reserva `min-height: 70vh` mientras se abre otro archivo; las explicaciones de los tipos de gráfico ocupan el mismo lugar (`.nota-apilada`); el aviso de actualización del gráfico se superpone (`.figura-actualizando`).
- **Diagrama.** `.nodo-paso` mide 240 × 92 px y 12 px de letra (coincide con `ALTO_NODO` de `lib/viaje.ts`); el título se corta a 2 líneas (`-webkit-line-clamp`) y el detalle a 1 con puntos suspensivos. El nodo elegido cambia el borde y compensa el relleno para no mover el contenido.
- **Distribución en escritorio** (`@media (min-width: 1024px)`): el lateral de 320 px es `position: sticky` con `max-height` y desplazamiento propio; `.viaje-cuerpo` pasa a dos columnas; `.solo-celular` se oculta; el panel plegado se muestra siempre.

---

## 5. Pruebas

### Cantidades (verificadas)

| Tipo | Comando | Resultado |
|---|---|---|
| Unitarias y de componentes | `npm test` (en `frontend/`) | 16 archivos, **307 pruebas** pasan |
| E2E | `npm run e2e` | **97 pruebas** en 14 archivos, cada una en 2 proyectos (celular 360 × 740 y escritorio 1280 × 800) = 194 ejecuciones. Las 6 pruebas de `bases-datos.spec.ts` se saltan si no hay PostgreSQL de pruebas (en el CI nunca se saltan) |


### Pruebas unitarias (`tests/unit/`)

Corren con Vitest 5.1.2; las que necesitan DOM declaran `// @vitest-environment jsdom` en la primera línea. `fetch` se reemplaza con `vi.stubGlobal` en cada prueba.

| Archivo | Qué cubre |
|---|---|
| `cliente.test.ts` | `leerToken` (token del `<meta>`; vacío si falta o la marca no se reemplazó); `api`: token en la cabecera, consulta sin valores vacíos, `POST` con JSON, `encodeURIComponent` del id, `ErrorApi` con el detalle del servidor, 401 -> sesión vencida, mensaje genérico, fallo de red -> sin conexión, `AbortError` no se convierte; conexiones: `DELETE` con 204 sin cuerpo, listar, crear, probar y `abrirBD` |
| `conexion.test.ts` | Puertos por defecto y al cambiar de motor (sin pisar uno escrito), `validarPuerto`, `validarFilas` (mínimo, decimales, texto, máximo 1.000.000.000), filtro de tablas, `cuerpoAbrirBD` (sin `filas` en modo completa), `descripcionConexion`, `esServidorLocal` (igual que el backend), `validarServidor`, opciones y elección de cifrado por motor y servidor, SQL Server sin IPv6 |
| `formato.test.ts` | Números con punto de miles desde 5 cifras y coma decimal, porcentaje, tamaños, fechas locales sin desfase, formato compacto, `formatearCelda` por tipo, `etiquetaTabla`, `formatearUnicos` |
| `graficos.test.ts` | Columnas posibles por tipo de gráfico, agregaciones, `explicarFalta`, `normalizarControles` (casos de cambio de tipo, de Y y de agregación) y `esValido` |
| `opcionesGrafico.test.ts` | Para modo claro y oscuro: grosor de barra, punta, líneas, puntos con anillo, histograma pegado con separación de 2 px, cuadrícula; tooltip sin HTML y sin el color de la serie; ejes compactos; eje de tiempo en líneas; tooltips; títulos y descripciones; mini histograma; coincidencia de `PALETA_CLARA` y `PALETA_OSCURA` con `index.css`; etiquetas de barras inclinadas bajo 500 px |
| `useCarga.test.ts` | Datos al llegar, la respuesta vieja no pisa a la nueva, cancela al cambiar la clave, clave `null` no carga, `recargar`, tras un error no quedan los datos de la clave anterior, error ajeno a la API -> sin conexión |
| `viaje.test.ts` | Diagrama (un nodo por paso más el origen, textos, paso elegido, sin pasos); encabezados y forma del paso; filas descartadas nunca negativas; Sankey (enlaces, sin valor 0, tabla alternativa, paleta); contraste 3:1 de nodo y enlace de descartadas; alto del diagrama (M-2); títulos de nodos (U-2); `armarPaso` por tipo de paso (conversión de valores, validaciones, agrupar sin columnas de grupo, unir); agrupar no descarta filas; frases de «qué pasó» (M-3); etiquetas cortas con más de 3 pasos; destino distinto del tipo actual; API de pasos (GET, POST, DELETE, columnas, `paso` en filas, perfil y gráfico) |
| `consultaSQL.test.tsx` | Consulta SQL: cuerpo y validación, nombres citados, ejemplo, nombres legibles según los pasos, filas sin descarte, campo y ayuda, Ctrl+Enter, error del servidor junto al campo, «Usar este ejemplo» |
| `viajeVista.test.tsx` | Componente `ViajeVista` y `App` con `fetch` simulado: sin pasos; agregar un paso (envío, lista, foco, pestañas piden ese paso); elegir origen o paso; deshacer; quitar todos con confirmación (foco en Cancelar, Escape); un valor inválido muestra una frase y no envía; error del servidor con el formulario abierto; pasos sin cargar; formularios de agrupar y unir; accesibilidad (obligatorios, un error se lee una sola vez, anuncios, foco); pestañas ocultas no piden al cambiar de paso (P-2); tabla del Sankey con `th scope="row"`; si no se leen las columnas del otro archivo vuelve el campo de texto (U-1); `useViaje` con respuesta de una apertura anterior (S-5); descarga del script con el nombre del servidor y limpieza del nombre |
| `basesDatos.test.tsx` | `FormularioConexion` (puerto por motor, campo de contraseña, validación, probar con éxito y con error, guardar sin dejar la contraseña, selector y notas de cifrado, advertencia sin cifrar, regiones de estado, cancelar vacía la contraseña); `TablasConexion` (foco, búsqueda, conteo con retardo, modos de carga, error); `PanelBasesDatos` (lista vacía, motor legible sin contraseña, aviso, borrar con confirmación y foco, Escape); `App` (cada botón pliega solo su panel) |
| `anuncios.test.tsx` | `anunciar` espera el retardo y solo dice el último texto; repetir el mismo texto vacía la región y lo vuelve a escribir; `RegionViva` muestra el texto y se vacía al desmontar |
| `perfilVista.test.tsx` | Con más de 50 columnas dibuja 50 tarjetas y el botón agrega otras 50 llevando el foco a la primera nueva; al mostrar más anuncia cuántas se ven; sin más de 50 columnas no hay botón |
| `sesiones.test.ts`, `panelSesiones.test.tsx` | `lib/sesiones.ts` (nombre, tamaño, textos, fecha, origen); `PanelSesiones` (lista, vacío, error, abrir, abrir una importada con confirmación y etiqueta, renombrar con foco y con error del servidor en el campo, borrar con confirmación y error en la tarjeta, mensajes que se vacían a los 8 s, exportar, importar válido, demasiado grande, no JSON y rechazo del servidor); `GuardarSesion` (guardar, nombre vacío, error); `App` (abrir una sesión con y sin aviso) |
| `descarga.test.tsx` | `nombreDeContentDisposition`, `nombreDescarga`, `limpiarNombre`; `api.exportar` (formato, paso, nombre del servidor o alterno, error); `DescargarDatos`; `guardarArchivo` (libera el enlace pasados 10 s, no antes); cancelación al desmontar y con «Cancelar» (no es error, anuncia y libera; una descarga nueva no la pisa; si termina sola con el foco en «Cancelar», el foco vuelve a «Descargar datos»), nota de Excel con muchas filas, no guarda si termina después de cancelar, errores desconocidos y `ErrorDescarga` |

### Pruebas E2E (`tests/e2e/`)

Contra el build servido por el backend real, con las mismas cabeceras y CSP que el uso real.

**`playwright.config.ts`**

- Backend de pruebas: `uv run --locked python -m app --puerto 8797 --datos <carpeta temporal>` (con `cwd: ../backend`). `reuseExistingServer` solo fuera del CI.
- La carpeta temporal de datos se crea **en `playwright.config.ts`** (`mkdtempSync`) copiando `tests/fixtures/` y se guarda en `TDS_E2E_DATOS` para los workers; `global-teardown.ts` la borra y comprueba que ya no existe. Motivo (E-009): el `webServer` arranca antes que `globalSetup`.
- El servidor recibe `PYTHON_KEYRING_BACKEND=tests.keyring_e2e.KeyringMemoria` y `TDS_PERMITIR_KEYRING_PRUEBAS=1`: un almacén de credenciales en memoria solo para ese servidor (el servidor real ignora esa variable sin la otra).
- `workers: 1`, `fullyParallel: false`: el backend guarda **un solo** archivo abierto a la vez.
- Navegador: el Chromium de Playwright; si no está instalado, el Chrome del sistema (`channel: 'chrome'`). `E2E_CANAL=chrome` o `chromium` fuerza uno.
- `reducedMotion: 'reduce'` (capturas completas y estables), `locale: 'es'`, `trace: 'retain-on-failure'`, `retries: 1` en CI, `forbidOnly` en CI, `timeout` 30 s, `expect.timeout` 10 s.
- Proyectos: `celular` (360 × 740, `hasTouch`, sin `isMobile`, que cambiaría el viewport meta) y `escritorio` (Desktop Chrome, 1280 × 800).

**`ayudas.ts`** — la fixture `test` reemplaza a la de Playwright y **vigila cada página**:

- Registra los mensajes de consola de tipo `error` y los `pageerror`.
- Registra toda petición cuyo origen no sea `http://127.0.0.1:8797` (se ignoran `data:` y `blob:`).
- Inyecta con `addInitScript` un oyente de `securitypolicyviolation` que acumula las violaciones de CSP en `window.__violacionesCsp`.
- Al terminar cada prueba toma una captura de página completa en `tests/e2e/capturas/` (carpeta ignorada por git) y exige **0 errores de consola, 0 violaciones de CSP y 0 peticiones a otros orígenes**. `vigilancia.permitirConsola(patron)` acepta un error de consola concreto y justificado (por ejemplo, el 502 de una contraseña incorrecta).
- Ayudas: `irAlInicio(page)`, `abrirArchivo(page, nombre)`, `sinDesplazamientoHorizontal(page)` (`scrollWidth <= innerWidth`), `capturar(page, testInfo, sufijo?)`, `leerVentas()` (lee `ventas_mini.csv` para comparar con lo que muestra la interfaz) y `ORIGEN`.

**`global-setup.ts`** — prepara PostgreSQL para `bases-datos.spec.ts`. Si falta `TDS_PRUEBA_CONTRASENA` o el puerto 55432 no responde, no hace nada y esas pruebas se saltan (con el motivo en `TDS_E2E_BD_MOTIVO`). Si todo está, siembra los datos ficticios con las semillas de las pruebas del backend (`tests.integracion_bd.semillas`) y marca `TDS_E2E_BD=1`. **En el CI no se saltan nunca**: si falta algo, lanza un error (un CI en verde siempre corrió esas pruebas).

| Archivo | Qué cubre (pruebas) |
|---|---|
| `csv.spec.ts` (8) | Lista de archivos; abrir `ventas_mini.csv` (nombre, 200 filas, columnas, filas); orden ascendente y descendente; paginación con «Siguiente» y «Anterior»; el foco no cae en el documento en la última ni en la primera página; foco en el título y anuncio al abrir; perfil: una tarjeta por columna con vacíos que coinciden con el archivo; el perfil no desplaza la página de 1280 a 320 px |
| `excel-y-errores.spec.ts` (3) | Elegir la hoja «Regiones» de un Excel; un CSV sin filas de datos muestra el mensaje del servidor; un archivo que falla después de abrir otro bueno no deja las vistas del anterior |
| `formatos.spec.ts` (5) | JSON con columna anidada como texto; SQLite (elegir tabla); Feather; `ancho_300.csv` (páginas de 25 filas, sin desplazamiento horizontal); abrir otro archivo mientras carga el perfil no deja errores |
| `graficos.spec.ts` (4) | Barras (región contra cantidad de filas) y su tabla equivalente; líneas (fecha contra suma) y su tabla; cambiar entre los cuatro tipos no mueve la figura y los huecos reservados no se ven; dispersión sin dos columnas numéricas muestra un aviso, no un error |
| `viaje.spec.ts` (14) | Origen sin pasos y diagrama sin elementos enfocables; filtrar; filtrar + columna calculada + agrupar con tabla, perfil y gráficos del último paso; elegir un paso; deshacer; quitar todos con confirmación; unir con la hoja «Regiones»; valor inválido; si no se pueden leer las columnas del otro archivo; Sankey «Ver como tabla»; lista de pasos con el teclado; diagrama sin texto encogido (zoom 1, letra de 12 px o más); anuncio al elegir un paso con Perfil visitado (M-1); 3 pasos sin desplazamiento horizontal. Un `afterEach` quita los pasos en el servidor (viven mientras el archivo siga abierto) |
| `exportar.spec.ts` (6) | Descargas reales: CSV (nombre y contenido iguales al archivo de origen), Parquet (firma `PAR1`) y Excel (firma `PK`), CSV de un paso filtrado, script de Python, gráfico PNG (firma PNG) y SVG, diagrama del viaje en SVG |
| `bases-datos.spec.ts` (6) | Con PostgreSQL real en contenedor (datos ficticios): crear una conexión desde el formulario sin mostrar la contraseña, ver tablas (con vista y tabla rara) y buscar, abrir «una parte de 1000 filas» (con la nota de recorte y el perfil), abrir toda la tabla (2.500 filas), contraseña incorrecta (error de una frase sin la contraseña; permite el 502 en consola), borrar con confirmación. `afterEach` borra las conexiones creadas |
| `accesibilidad.spec.ts` (15) | Enlace «Ir al contenido»; anillo de foco del primer archivo; avisos de orden, de gráfico, de vista (tabla/gráfico), repetición de un aviso igual, de hojas y de apertura con la hoja; resultado de «Probar» a la vista; barra de pestañas a 320 px; panel de Perfil en el orden de Tab; botones deshabilitados con borde punteado y texto de ayuda; pestaña elegida subrayada en contraste alto; explicación de los selectores de tipo de gráfico y de cifrado |
| `rendimiento.spec.ts` (5) | CLS de la carga inicial menor de 0,02 (con `PerformanceObserver` de `layout-shift`); el lienzo no se mueve al cambiar de tipo de gráfico; el trozo de ECharts se pide antes de la respuesta del gráfico; la región viva anuncia el fin de las cargas; al recorrer opciones seguidas solo se anuncia la última |
| `seguridad.spec.ts` (7) | Solo con el cliente HTTP (sin navegador): CSP estricta (sin `unsafe-inline` ni `unsafe-eval`), `nosniff`, `Referrer-Policy`, `X-Frame-Options`, `Cache-Control: no-store` y sin CORS; lo mismo en `/assets/`; sin token 401; token incorrecto 401; `Host` no local 400; `POST` con `Origin` ajeno 403 y, como control, el mismo `POST` con el `Origin` del servidor se acepta |
| `teclado.spec.ts` (1) | Con solo el teclado: abrir un archivo, cambiar de pestaña y ordenar una columna, con el foco visible en cada paso (`:focus-visible` y contorno o sombra) |
| `diseno.spec.ts` (1) | Ninguna vista de `ventas_mini.csv` (tabla, perfil, gráfico de barras, su tabla equivalente, líneas, dispersión e histograma) desplaza la página en horizontal |

### Cómo correrlas

```bash
# Desde frontend/ (en Git Bash, con cd "D:/ruta/del/proyecto/frontend" (no /d/...): E-019)
npm ci
npm test                       # unitarias
npm run lint && npm run typecheck
npm run build                  # necesario para el E2E
npm run presupuesto            # peso en gzip: falla si la entrada pasa 150 KB o zrender 70 KB (también en el CI)
# reiniciar el backend si hay uno corriendo (E-008); Playwright levanta el suyo en 8797 si no hay otro
npm run e2e                    # sin Docker: las 6 pruebas de bases-datos.spec.ts se saltan
```

Con PostgreSQL real (Docker y el script de la raíz, desde `backend/`):

```bash
uv run python ../scripts/bd_pruebas.py e2e
```

`scripts/bd_pruebas.py e2e` comprueba que exista `frontend/dist/index.html`, genera una contraseña al azar si `TDS_PRUEBA_CONTRASENA` no está definida, levanta **solo** PostgreSQL (`docker compose ... up -d --wait ... postgres`), corre `npm run e2e` con la variable en el entorno y baja los contenedores al terminar (salvo que la variable ya viniera definida). `E2E_CANAL=chrome` fuerza el Chrome del sistema si falta el Chromium de Playwright. Ver la guía de infraestructura.

Revisión visual: se revisan a mano las capturas de `tests/e2e/capturas/` (360 y 1280 px) después de cada fase con interfaz.

---


### Sesiones importadas y avisos (correcciones de revisión de la Fase 6)

- `Sesion.importada` (del servidor): `PanelSesiones` muestra la etiqueta «Importada» y, al pulsar «Abrir», una confirmación en línea (`role="group"`, foco en «Cancelar», Escape devuelve el foco a «Abrir»). `App.abrirSesion` recarga la lista tras abrir, porque el servidor quita la marca.
- Errores de renombrar y borrar: `errorSesion` (por id) se muestra en la tarjeta; al renombrar se pasa a `CampoNombre` (`aria-invalid`, `aria-describedby`) y el foco vuelve al campo. Los errores al abrir los muestra `App` en el área principal.
- Mensajes de estado de `PanelSesiones`: se vacían al empezar otra acción y a los `MS_AVISO_VISIBLE` (8 s); el `role="status"` queda siempre montado.
- El aviso de pasos no aplicados bajo el título usa `.advertencia` con el prefijo «Aviso:».

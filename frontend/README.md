# Frontend

React 19 + TypeScript 5.9 + Vite 8. Una sola pantalla, sin router: lista de archivos, archivo abierto y cuatro pestañas (Tabla, Perfil, Gráficos, Viaje). Todos los comandos se ejecutan en esta carpeta.

## Correr y probar

```bash
npm ci
npm run build       # tsc -b y vite build; deja frontend/dist, que sirve el backend
npm run presupuesto # después del build: mide el gzip de la entrada (máx. 150 KB) y de zrender (máx. 70 KB); falla si se pasan
npm run dev         # servidor de Vite solo para desarrollo de la interfaz
npm run lint
npm run typecheck   # app, pruebas unitarias, vite.config.ts y las pruebas E2E (tsconfig.e2e.json)
npm test            # 307 pruebas unitarias (Vitest)
npm run tipos       # regenera src/api/openapi.json y src/api/esquema.ts desde el contrato del backend
npm run e2e         # Playwright; ver tests/e2e/ y los comentarios de playwright.config.ts
```

- `npm run tipos` necesita el backend instalado (`uv sync` en `../backend`). Ejecútelo cada vez que cambie `backend/app/esquemas.py`; no edite `esquema.ts` ni `openapi.json` a mano.
- El backend lee `dist/index.html` al iniciar: reinícielo después de cada `npm run build` (HANDOFF E-008).
- Las pruebas E2E corren contra el build servido por el backend real, para tener las mismas cabeceras y la misma CSP que el uso real.

## Estructura (`src/`)

| Carpeta | Contenido |
|---|---|
| `api/` | `cliente.ts` (llamadas al backend con el token del `<meta name="tds-token">`; errores como `ErrorApi`), `tipos.ts` (nombres cortos), `esquema.ts` y `openapi.json` (generados) |
| `lib/` | Lógica pura con pruebas en `tests/unit/`: `conexion.ts` (valores por defecto, validación de puerto y de filas, filtro y etiqueta de tablas de una base), `formato.ts` (números, fechas, tamaños, etiqueta Hoja o Tabla según el formato, valores únicos aproximados), `graficos.ts` (combinaciones válidas según el tipo de columna), `opcionesGrafico.ts` (opciones de ECharts), `paleta.ts` (colores de los gráficos), `viaje.ts` (nodos y arcos del diagrama, filas descartadas, datos del Sankey, textos del paso elegido), `pasos.ts` (borrador del formulario «Agregar paso», validación en una frase, armado del cuerpo que espera el servidor y, para la consulta SQL, ejemplo con las columnas reales y nombres citados), `anuncios.ts` (almacén del texto de la región viva, leído con `useSyncExternalStore`: anunciar no repinta `App`), `descarga.ts` (nombre de archivo desde `Content-Disposition`, nombres de descarga, guardado con un enlace `blob:` y la interfaz `ExportadorGrafico`) |
| `hooks/` | `useCarga` (cargar datos con estados de carga y error, descartando respuestas viejas), `usePaleta` (colores según modo claro u oscuro), `useAnchoVentana` (etiquetas del eje inclinadas en pantallas angostas), `useViaje` (pasos del archivo abierto: agregar, deshacer y quitar todos; pide el viaje de nuevo al abrir otro archivo), `useDescarga` (estado, anuncios y guardado de una descarga; ignora pedidos mientras hay una en curso), `useAnunciar` (entrega la función `anunciar` para los lectores de pantalla; el texto, los 400 ms de espera para anunciar solo el último y la repetición del mismo texto viven en `lib/anuncios.ts`), `useDescarga` también ofrece `cancelar` |
| `componentes/` | `PanelArchivos`, `Pestanas`, `TablaDatos`, `PerfilVista`, `GraficosVista`, `PanelBasesDatos` (sección «Bases de datos»: conexiones guardadas, formulario, borrar y plegar), `FormularioConexion` (motor, servidor, puerto, base, usuario y contraseña; «Probar» sin guardar), `TablasConexion` (tablas y vistas de una conexión con filtro y modo «Toda la tabla» o «Una parte de N filas»), `ViajeVista` (pestaña «Viaje»: acciones, lista de pasos, detalle del paso elegido y Sankey), `DiagramaViaje` (diagrama con React Flow, cargado bajo demanda), `FormularioPaso` (un formulario por tipo de paso), `SankeyFilas` (gráfico de flujo de ECharts o tabla equivalente), `PanelSesiones` (sección «Sesiones»: lista, abrir, renombrar en línea, exportar, borrar con confirmación e importar un archivo `.json`), `GuardarSesion` («Guardar sesión» junto a «Descargar datos»: pide el nombre y guarda lo abierto con sus pasos), `CampoNombre` (campo de texto con etiqueta y error), `RegionViva` (región viva permanente), `DescargarDatos` (formato CSV, Parquet o Excel, botón «Descargar datos» del paso mostrado, botón «Cancelar» mientras se prepara y nota fija si Excel tiene más de 200.000 filas), `BotonesImagen` («Descargar PNG» y «Descargar SVG» del gráfico visible), `MiniHistograma`, `LienzoEcharts` (entrega un `ExportadorGrafico`), `Estado` (`Cargando`, `MensajeError`, `Vacio` y `AvisoTardanza`: aviso «Está tardando más de lo normal» a 1 segundo de carga, en Gráficos y Perfil) |
| `index.css` | Estilos y variables de color (claro y oscuro, según el sistema) |

Los datos de prueba están en `tests/fixtures/` (ficticios; los genera `../scripts/generar_ejemplos.py`): CSV, Excel, `mini.json`, `mini.sqlite`, `mini.feather` y `ancho_300.csv` (300 columnas).

## Decisiones

- **Bases de datos:** `App` carga la lista de archivos y la de conexiones y muestra el panel de bases y el texto inicial cuando llegaron las dos; si no, el orden de llegada movía el panel (CLS de 0,04 a 0,05, límite 0,02). La contraseña solo se envía al guardar o probar y nunca se muestra. `Abierto.origen` distingue si lo abierto es un archivo o una base de datos.

- **Viaje de los datos:** `App` guarda el paso elegido (0 es el origen) y lo manda a Tabla, Perfil y Gráficos como `paso`; esas vistas se remontan (`key`) al cambiarlo. Tras agregar, deshacer o quitar pasos se vuelve a mostrar el último. Sin el viaje cargado no se envía `paso` y el servidor usa el último.
- **Diagrama:** React Flow 13.1.0 (MIT) solo muestra: nada se arrastra ni se conecta. Tocar un nodo elige el paso. Está oculto para los lectores de pantalla (`aria-hidden`) y no entra en el orden de Tab: la lista de pasos (botones con `aria-pressed`) dice lo mismo y se usa con teclado. Se carga bajo demanda y oculta su marca de atribución con `proOptions.hideAttribution` (permitido por la licencia MIT; el crédito está en el README raíz).
- **Dependencias del diagrama:** `zustand` (de `@xyflow/react`) se fija en 5.1.0 con `overrides` en `package.json`, porque la 5.1.1 tenía un día de publicada. `vite.config.ts` calla solo el aviso de empaquetado por la directiva `"use no memo"` de `react-compiler-runtime` (dependencia de `@xyflow/react`).
- **Consulta SQL:** `<textarea>` propio, sin editor externo. Tab mueve el foco, Enter agrega línea y Ctrl+Enter envía. La ayuda (nombres que puede leer) va asociada con `aria-describedby`; «Ayuda, columnas y ejemplo» es un `<details>` y «Usar este ejemplo» solo copia si el campo está vacío. Un rechazo del servidor (400 o 422) se muestra junto al campo y le da el foco; los demás errores van como alerta. En el detalle del paso la consulta completa va en un `<pre>` con desplazamiento, enfocable y con nombre. La consulta se muestra siempre como texto. Un paso SQL no cuenta como filas descartadas: no se puede saber si filtró o resumió.
- **Cancelar un paso:** «Cancelar» mientras se guarda corta la petición (`useViaje.cancelarAgregar`) y vuelve a pedir el viaje, porque el paso pudo alcanzar a terminar.
- **Sankey:** filas que entran, siguen y se descartan por paso, con ECharts; «Ver como tabla» da lo mismo en una tabla. Agrupar y la consulta SQL no cuentan como descarte.
- **Sesiones:** una sesión es una receta (qué se abrió y sus pasos), no los datos. Al abrirla, `App` pide primero su receta (`api.contenidoSesion`) para saber si el origen es un archivo o una base y guardar el `Abierto.origen` real; después pide `api.abrirSesion`. Si el servidor devuelve `aviso` (un paso no se pudo aplicar), se muestra bajo el título y se anuncia. Al importar, el cliente comprueba que el archivo pese 1 MB o menos antes de leerlo (`lib/sesiones.ts`, mismo tope que el servidor) y envía su contenido como JSON, sin subida multiparte.
- **Exportar:** los datos y el script los prepara el servidor y la interfaz los pide con `fetch` (el token va en la cabecera), por lo que se guardan desde un `Blob` con un enlace `blob:` y `download`; un enlace directo no llevaría el token. Los gráficos se exportan en el navegador: PNG con `renderToCanvas` (doble resolución) y `canvas.toBlob`, asíncrono, sin pasar por base64 y SVG con una instancia aparte de ECharts en modo SVG (`renderToSVGString`), con el fondo de la superficie actual. «Descargar script de Python» está en la pestaña «Viaje» (`ViajeVista`).
- **Cancelar la descarga:** «Cancelar» aborta el `fetch` con el `AbortController` de `useDescarga`; no cuenta como error, se anuncia «Se canceló la descarga.» y el foco vuelve al botón de descarga. El servidor cancela la exportación cuando el navegador corta `GET /api/exportar`.
- **Perfil con muchas columnas:** `PerfilVista` dibuja 50 tarjetas y un botón «Mostrar 50 columnas más (quedan N)»; el foco pasa al título de la primera tarjeta nueva. Con 300 columnas dibujar todo bloqueaba la página más de 600 ms.
- **Gráficos:** los selectores que no aplican al tipo elegido se reemplazan por un hueco oculto del mismo alto (`CampoReservado`), para que la figura no cambie de posición al cambiar de tipo.
- **SVG:** `echarts/renderers` es el único punto de entrada de los dibujantes que permite el `exports` de ECharts 6.1.0 y trae canvas y SVG juntos, por eso el dibujante SVG no se carga aparte.
- **Presupuesto de peso:** `scripts/presupuesto.mjs` (Node puro) lee `dist/index.html`, suma el gzip de lo que carga la entrada (JS y CSS) y el del trozo `zrender`; el CI lo corre después del build.
- **Identificadores:** los `id` de ayudas, títulos y selectores de los componentes salen de `useId`. Quedan literales `contenido` (destino del enlace «Ir al contenido») y los `paso-*` de `FormularioPaso`, que `lib/pasos.ts` usa para llevar el foco al campo con error.
- **Sin librerías de estado ni de estilos**: hooks de React y CSS propio con variables.
- **Orden y páginas en el servidor**: la tabla (TanStack Table con `manualSorting`) muestra solo la página recibida: 100 filas, o 25 si el archivo tiene más de 100 columnas (con 300 columnas × 100 filas el dibujo tardaba unos 280 ms). No hay virtualización porque nunca hay más de 500 filas en pantalla.
- **Hoja o tabla**: el selector del panel de archivos aparece para Excel (hoja), SQLite y DuckDB (tabla) y llama a `/api/archivos/tablas`.
- **Perfil aproximado**: si `unicos_aproximado` es verdadero, el valor único se muestra con `≈` (y «aproximado» para lectores de pantalla); si `frecuentes_aproximado` es verdadero, la tarjeta dice que los valores se eligieron de forma aproximada y que los conteos son exactos.
- **ECharts por módulos** (`echarts/core`) y cargado bajo demanda; `vite.config.ts` separa `zrender` para que ningún trozo pase de 500 kB.
- **Colores de los gráficos**: viven en `index.css` (`--grafico-*`); `paleta.ts` los lee con `getComputedStyle` y se vuelven a leer cuando cambia el modo. Una prueba comprueba que `PALETA_CLARA` y `PALETA_OSCURA` coinciden con `index.css`.
- **Acento de la interfaz `#1a5fb4`**, distinto del azul de la serie de los gráficos, para cumplir contraste 4,5:1 sobre el fondo.
- **Tooltips con `renderMode: 'richText'`**: ECharts dibuja el texto en el lienzo. El modo HTML inyecta `style` en la página y la CSP (`style-src 'self'`) lo bloquearía.
- **Icono**: `main.tsx` agrega el enlace al icono, porque el backend solo sirve `/assets` y `index.html` no se modifica.
- **Contenedores con desplazamiento**: todo contenedor con `overflow: auto` que tenga hijos con `position: absolute` lleva `position: relative`; si no, en 360 px la página se desplaza en horizontal (HANDOFF E-007).

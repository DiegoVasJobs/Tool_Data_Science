# Frontend

React 19 + TypeScript 5.9 + Vite 8. Una sola pantalla, sin router: lista de archivos, archivo abierto y cuatro pestañas (Tabla, Perfil, Gráficos, Viaje). Todos los comandos se ejecutan en esta carpeta.

## Correr y probar

```bash
npm ci
npm run build       # tsc -b y vite build; deja frontend/dist, que sirve el backend
npm run dev         # servidor de Vite solo para desarrollo de la interfaz
npm run lint
npm run typecheck
npm test            # 222 pruebas unitarias (Vitest)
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
| `lib/` | Lógica pura con pruebas en `tests/unit/`: `conexion.ts` (valores por defecto, validación de puerto y de filas, filtro y etiqueta de tablas de una base), `formato.ts` (números, fechas, tamaños, etiqueta Hoja o Tabla según el formato, valores únicos aproximados), `graficos.ts` (combinaciones válidas según el tipo de columna), `opcionesGrafico.ts` (opciones de ECharts), `paleta.ts` (colores de los gráficos), `viaje.ts` (nodos y arcos del diagrama, filas descartadas, datos del Sankey, textos del paso elegido), `pasos.ts` (borrador del formulario «Agregar paso», validación en una frase y armado del cuerpo que espera el servidor), `descarga.ts` (nombre de archivo desde `Content-Disposition`, nombres de descarga, URL `data:` a `Blob`, guardado con un enlace `blob:` y la interfaz `ExportadorGrafico`) |
| `hooks/` | `useCarga` (cargar datos con estados de carga y error, descartando respuestas viejas), `usePaleta` (colores según modo claro u oscuro), `useAnchoVentana` (etiquetas del eje inclinadas en pantallas angostas), `useViaje` (pasos del archivo abierto: agregar, deshacer y quitar todos; pide el viaje de nuevo al abrir otro archivo), `useDescarga` (estado, anuncios y guardado de una descarga; ignora pedidos mientras hay una en curso), `useAnunciar` (anuncios para lectores de pantalla en una sola región viva, con 400 ms de espera para anunciar solo el último) |
| `componentes/` | `PanelArchivos`, `Pestanas`, `TablaDatos`, `PerfilVista`, `GraficosVista`, `PanelBasesDatos` (sección «Bases de datos»: conexiones guardadas, formulario, borrar y plegar), `FormularioConexion` (motor, servidor, puerto, base, usuario y contraseña; «Probar» sin guardar), `TablasConexion` (tablas y vistas de una conexión con filtro y modo «Toda la tabla» o «Una parte de N filas»), `ViajeVista` (pestaña «Viaje»: acciones, lista de pasos, detalle del paso elegido y Sankey), `DiagramaViaje` (diagrama con React Flow, cargado bajo demanda), `FormularioPaso` (un formulario por tipo de paso), `SankeyFilas` (gráfico de flujo de ECharts o tabla equivalente), `DescargarDatos` (formato CSV, Parquet o Excel y botón «Descargar datos» del paso mostrado), `BotonesImagen` («Descargar PNG» y «Descargar SVG» del gráfico visible), `MiniHistograma`, `LienzoEcharts` (entrega un `ExportadorGrafico`), `Estado` |
| `index.css` | Estilos y variables de color (claro y oscuro, según el sistema) |

Los datos de prueba están en `tests/fixtures/` (ficticios; los genera `../scripts/generar_ejemplos.py`): CSV, Excel, `mini.json`, `mini.sqlite`, `mini.feather` y `ancho_300.csv` (300 columnas).

## Decisiones

- **Bases de datos:** `App` carga la lista de archivos y la de conexiones y muestra el panel de bases y el texto inicial cuando llegaron las dos; si no, el orden de llegada movía el panel (CLS de 0,04 a 0,05, límite 0,02). La contraseña solo se envía al guardar o probar y nunca se muestra. El estado `Abierto` distingue origen archivo o base de datos.

- **Viaje de los datos:** `App` guarda el paso elegido (0 es el origen) y lo manda a Tabla, Perfil y Gráficos como `paso`; esas vistas se remontan (`key`) al cambiarlo. Tras agregar, deshacer o quitar pasos se vuelve a mostrar el último. Sin el viaje cargado no se envía `paso` y el servidor usa el último.
- **Diagrama:** React Flow 13.1.0 (MIT) solo muestra: nada se arrastra ni se conecta. Tocar un nodo elige el paso. Está oculto para los lectores de pantalla (`aria-hidden`) y no entra en el orden de Tab: la lista de pasos (botones con `aria-pressed`) dice lo mismo y se usa con teclado. Se carga bajo demanda y oculta su marca de atribución con `proOptions.hideAttribution` (permitido por la licencia MIT; el crédito está en el README raíz).
- **Dependencias del diagrama:** `zustand` (de `@xyflow/react`) se fija en 5.1.0 con `overrides` en `package.json`, porque la 5.1.1 tenía un día de publicada. `vite.config.ts` calla solo el aviso de empaquetado por la directiva `"use no memo"` de `react-compiler-runtime` (dependencia de `@xyflow/react`).
- **Sankey:** filas que entran, siguen y se descartan por paso, con ECharts; «Ver como tabla» da lo mismo en una tabla. Agrupar no cuenta como descarte.
- **Exportar:** los datos y el script los prepara el servidor y la interfaz los pide con `fetch` (el token va en la cabecera), por lo que se guardan desde un `Blob` con un enlace `blob:` y `download`; un enlace directo no llevaría el token. Los gráficos se exportan en el navegador: PNG con `getDataURL` (doble resolución) y SVG con una instancia aparte de ECharts en modo SVG (`renderToSVGString`), con el fondo de la superficie actual. El PNG se convierte a `Blob` sin `fetch` porque la CSP no permite URL `data:` en `connect-src`. «Descargar script de Python» está en la pestaña «Viaje» (`ViajeVista`).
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

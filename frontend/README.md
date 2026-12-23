# Frontend

React 19 + TypeScript 5.9 + Vite 8. Una sola pantalla, sin router: lista de archivos, archivo abierto y tres pestañas (Tabla, Perfil, Gráficos). Todos los comandos se ejecutan en esta carpeta.

## Correr y probar

```bash
npm ci
npm run build       # tsc -b y vite build; deja frontend/dist, que sirve el backend
npm run dev         # servidor de Vite solo para desarrollo de la interfaz
npm run lint
npm run typecheck
npm test            # 77 pruebas unitarias (Vitest)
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
| `lib/` | Lógica pura con pruebas en `tests/unit/`: `formato.ts` (números, fechas, tamaños, etiqueta Hoja o Tabla según el formato, valores únicos aproximados), `graficos.ts` (combinaciones válidas según el tipo de columna), `opcionesGrafico.ts` (opciones de ECharts), `paleta.ts` (colores de los gráficos) |
| `hooks/` | `useCarga` (cargar datos con estados de carga y error, descartando respuestas viejas), `usePaleta` (colores según modo claro u oscuro), `useAnchoVentana` (etiquetas del eje inclinadas en pantallas angostas), `useAnunciar` (anuncios para lectores de pantalla en una sola región viva, con 400 ms de espera para anunciar solo el último) |
| `componentes/` | `PanelArchivos`, `Pestanas`, `TablaDatos`, `PerfilVista`, `GraficosVista`, `MiniHistograma`, `LienzoEcharts`, `Estado` |
| `index.css` | Estilos y variables de color (claro y oscuro, según el sistema) |

Los datos de prueba están en `tests/fixtures/` (ficticios; los genera `../scripts/generar_ejemplos.py`): CSV, Excel, `mini.json`, `mini.sqlite`, `mini.feather` y `ancho_300.csv` (300 columnas).

## Decisiones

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

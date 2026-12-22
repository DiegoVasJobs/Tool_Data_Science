# Interfaz (frontend/src)

Una sola pantalla, sin router: lista de archivos, archivo abierto y tres pestañas (Tabla, Perfil, Gráficos).

| Carpeta | Contenido |
|---|---|
| `api/` | `cliente.ts` (llamadas al backend con el token del `<meta name="tds-token">`; errores como `ErrorApi`), `tipos.ts` (nombres cortos), `esquema.ts` y `openapi.json` (generados con `npm run tipos`, no se editan) |
| `lib/` | Lógica pura con pruebas en `tests/unit/`: `formato.ts` (números, fechas, tamaños), `graficos.ts` (combinaciones válidas según el tipo de columna), `opcionesGrafico.ts` (opciones de ECharts), `paleta.ts` (colores de los gráficos) |
| `hooks/` | `useCarga` (cargar datos con estados de carga y error), `usePaleta` (colores según modo claro u oscuro) |
| `componentes/` | `PanelArchivos`, `Pestanas`, `TablaDatos`, `PerfilVista`, `GraficosVista`, `MiniHistograma`, `LienzoEcharts`, `Estado` |
| `index.css` | Estilos y variables de color (claro y oscuro) |

## Decisiones

- **Sin librerías de estado ni de estilos**: hooks de React y CSS propio con variables.
- **Orden y páginas en el servidor**: la tabla (TanStack Table con `manualSorting`) muestra solo la página de 100 filas recibida.
- **ECharts por módulos** (`echarts/core`) y cargado bajo demanda; `vite.config.ts` separa `zrender` para que ningún trozo pase de 500 kB.
- **Colores de los gráficos**: viven en `index.css` (`--grafico-*`); `paleta.ts` los lee con `getComputedStyle` y se vuelven a leer cuando cambia el modo. Una prueba comprueba que `PALETA_CLARA` y `PALETA_OSCURA` coinciden con `index.css`.
- **Tooltip en `richText`**: ECharts dibuja el texto en el lienzo y no inserta HTML ni `style` en la página (CSP estricta).
- **Icono**: `main.tsx` agrega el enlace al icono, porque el backend solo sirve `/assets` y `index.html` no se modifica.
- **Pruebas manuales**: el backend lee `frontend/dist/index.html` al iniciar; hay que reiniciarlo después de cada `npm run build`.

# Tool Data Science

Herramienta local de análisis de datos. Abre archivos y bases de datos de cualquier tipo, muestra tablas, perfiles de columnas y gráficos. También muestra el **viaje visual de los datos**: cada transformación aparece como un paso en un diagrama, con lo que cambió en cada uno.

Todo corre en tu computadora: el servidor escucha solo en `127.0.0.1` y la interfaz no hace peticiones a ningún otro sitio.

> Estado: en construcción. Ver [hoja de ruta](#hoja-de-ruta).

## Qué hace (objetivo)

- Abre CSV, Excel, Parquet, JSON, SQLite, DuckDB y bases de datos (PostgreSQL, MySQL, SQL Server).
- Perfil de cada columna: tipo, nulos, valores únicos, rango y distribución.
- Gráficos interactivos.
- Transformaciones (filtrar, limpiar, unir, agrupar) registradas como pasos.
- Diagrama del flujo de transformaciones, con filas conservadas y descartadas en cada paso.
- Exporta el flujo como script de Python reproducible.

## Arquitectura

```
Navegador (React + TypeScript + ECharts + React Flow)
        │  HTTP solo a 127.0.0.1
        ▼
FastAPI ── api ─▶ servicios ─▶ motor (pandas + DuckDB)
                       │
                       └─▶ conectores (archivos y bases de datos)
```

## Hoja de ruta

- [x] Estructura del proyecto
- [ ] Prueba de rendimiento del motor de datos
- [ ] Versión simple: CSV y Excel, tabla, perfil y gráficos
- [ ] Más formatos y bases de datos
- [ ] Transformaciones y viaje visual de los datos
- [ ] Exportar y versión 1.0

## Privacidad

Los datos que abres nunca salen de tu computadora. El repositorio solo contiene datos ficticios de ejemplo.

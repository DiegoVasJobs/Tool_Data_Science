# ADR 0001 — Arquitectura y stack

- Fecha: 2026-12-22
- Estado: aceptada (el motor de datos queda a confirmar en la Fase 1)

## Contexto

El equipo de desarrollo quiere una herramienta de análisis de datos que:
- abra cualquier tipo de archivo de datos y cualquier base de datos;
- muestre tablas, gráficos y el viaje visual de los datos;
- corra solo en local: ningún dato sale de la computadora;
- se use desde el navegador;
- sirva como portafolio para empresas de análisis de datos y como herramienta propia.

El equipo de desarrollo propuso Python con FastAPI y pandas, con backend y frontend separados.

## Decisión

- **Backend**: FastAPI con capas `api → servicios → dominio / motor / conectores`.
- **Motor**: pandas para transformar; DuckDB para archivos grandes y consultas SQL (DuckDB consulta DataFrames de pandas por su nombre).
- **Frontend**: React + TypeScript + Vite. El build se compila a archivos fijos que sirve el mismo FastAPI: un solo proceso en `127.0.0.1`. Node solo hace falta para compilar.
- **Gráficos**: Apache ECharts (canvas para grandes volúmenes, modo `large`, Sankey nativo, todo empaquetado sin CDN).
- **Viaje de los datos**: React Flow.
- **Tablas**: TanStack Table + TanStack Virtual. *Nota (2026-12-22, Fase 2): TanStack Virtual no se usa; la tabla pide al servidor páginas de 100 filas, así que no hace falta virtualizar.*
- **Bases de datos**: SQLAlchemy; drivers como dependencias opcionales.

## Alternativas descartadas

- **Streamlit / Dash**: mezclan interfaz y lógica; no permiten la separación backend/frontend que pide el proyecto y que se valora en un portafolio; menos control de la interfaz.
- **Electron**: pesado, y se prefiere el navegador. Si después se quiere ventana propia: pywebview o Tauri sobre el mismo frontend.
- **Plotly.js**: válido, pero más pesado que ECharts y sin la misma facilidad para Sankey + gráficos grandes en el mismo paquete.

## Consecuencias

- Hay dos ecosistemas (Python y Node) que mantener, con sus propias auditorías de dependencias.
- Los tipos del frontend se generan del OpenAPI de FastAPI para que el contrato entre capas no se desincronice.
- La privacidad se puede verificar con pruebas (CSP, 0 peticiones externas), lo que también es una buena demostración en el portafolio.

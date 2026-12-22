# ADR 0003 — Abrir archivos por ruta desde carpetas permitidas

- Fecha: 2026-12-22
- Estado: propuesta (pendiente de aprobación de Diego en el PR del spike 01)

## Contexto

La interfaz corre en el navegador y el backend en `127.0.0.1`. El navegador no entrega la ruta de un archivo elegido por la persona usuaria, así que hay dos caminos:
1. **subir** el archivo al backend;
2. que el **backend lea el archivo directamente** de una carpeta del disco y la interfaz muestre los archivos de esa carpeta.

El [spike 01](../../spikes/01-motor-datos/README.md) midió los dos caminos con un archivo de 1 GB.

## Decisión

1. **La herramienta abre archivos por ruta** dentro de una lista de **carpetas permitidas**. Por defecto es solo `datos/`; Diego puede agregar otras en la configuración local (por ejemplo, Descargas).
2. La interfaz pide al backend la **lista de archivos** de esas carpetas. Nunca envía una ruta escrita a mano fuera de ellas.
3. **Reglas de seguridad** de cada ruta, probadas en el spike (`tests/test_subida.py`):
   - rechazar rutas vacías, absolutas o con byte nulo;
   - resolver la ruta con `Path.resolve()`, que sigue enlaces simbólicos y junctions, y exigir `is_relative_to(carpeta_permitida)`;
   - devolver 404 si no es un archivo.
4. **No hay subida en la Fase 2.** Si más adelante se quiere arrastrar y soltar archivos, se hará con subida en bruto (`request.stream()`) directo a `datos/`, con límite de tamaño, y no con multipart.
5. Requisito para el servidor local, que sale del mismo spike: **validar `Host` y `Origin` y exigir un token por sesión**. Así una página web abierta en el mismo navegador no puede hacer peticiones al backend en `127.0.0.1` (CSRF o DNS rebinding).

## Motivo

- **Abrir por ruta es mucho más rápido.** Con 1 GB, en reposo: 0,42 s por ruta, 2,48 s con subida en bruto y 12,28 s con subida multipart.
- **La subida multipart hace una copia que no controlamos.** Starlette guarda en `%TEMP%` todo archivo de más de 1 MiB antes de que corra el código del endpoint. Es una copia de datos reales fuera de `datos/`, que puede quedar en el disco si el proceso se corta. Eso va contra la regla "nada sale de la carpeta de datos".
- **Abrir por ruta no duplica el uso de disco** ni el tiempo para archivos grandes.

## Alternativas descartadas

- **Subida multipart**, el formulario estándar del navegador: es la más lenta y copia los datos en `%TEMP%`.
- **Subida en bruto como camino principal:** no deja copia en `%TEMP%`, pero igual duplica el archivo en disco y es 6 veces más lenta que abrir por ruta.
- **Aceptar cualquier ruta del disco:** abre la puerta a leer archivos del sistema si otra página logra hablar con el backend.

## Consecuencias

- La persona usuaria tiene que poner sus archivos en `datos/` o en una carpeta permitida. La interfaz debe explicarlo con una frase clara cuando la lista esté vacía.
- **Hace falta un endpoint que liste los archivos** de las carpetas permitidas, sin seguir enlaces que salgan de ellas.
- **Queda un riesgo menor sin cubrir (TOCTOU):** entre la comprobación de la ruta y su apertura, un enlace podría cambiar. En una herramienta local de una sola persona usuaria, el impacto es bajo; se documenta y se revisa en la auditoría de la Fase 2.
- **Las conexiones a bases de datos (Fase 3) no dependen de esta decisión.**

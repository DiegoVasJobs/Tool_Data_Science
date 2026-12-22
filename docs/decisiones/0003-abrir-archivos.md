# ADR 0003 — Abrir archivos por ruta desde carpetas permitidas

- Fecha: 2026-12-22
- Estado: propuesta (pendiente de aprobación en el PR del spike 01)

## Contexto

La interfaz corre en el navegador y el backend en `127.0.0.1`. El navegador no entrega la ruta de un archivo elegido por la persona usuaria, así que hay dos caminos:
1. **subir** el archivo al backend;
2. que el **backend lea el archivo directamente** de una carpeta del disco y la interfaz muestre los archivos de esa carpeta.

El [spike 01](../../spikes/01-motor-datos/README.md) midió los dos caminos con un archivo de 1 GB.

## Decisión

1. **La herramienta abre archivos por ruta** dentro de una lista de **carpetas permitidas**. Por defecto es solo `datos/`; la persona usuaria puede agregar otras en la configuración local (por ejemplo, Descargas).
2. La interfaz pide al backend la **lista de archivos** de esas carpetas. Nunca envía una ruta escrita a mano fuera de ellas.
3. **Reglas de seguridad** de cada ruta, **probadas en el spike** (`tests/test_subida.py`):
   - rechazar rutas vacías, absolutas o con byte nulo;
   - resolver la ruta con `Path.resolve()`, que sigue enlaces simbólicos y junctions, y exigir `is_relative_to(carpeta_permitida)`;
   - devolver 404 si no es un archivo.
4. **Reglas de ruta que faltan, para la Fase 2** (auditoría del PR del spike):
   - rechazar de forma explícita nombres con `:` (flujos alternativos de NTFS) y nombres que terminan en punto o espacio. Windows los normaliza: `a.txt.` abre `a.txt`;
   - agregar una prueba con un junction de Windows (`mklink /J`) que apunte fuera de la carpeta;
   - la interfaz no envía texto libre: el endpoint de listado devuelve rutas relativas generadas por el servidor, sin seguir enlaces que salgan de la carpeta, y solo esas se aceptan al abrir.
5. **No hay subida en la Fase 2.** Si más adelante se quiere arrastrar y soltar archivos, se hará con subida en bruto (`request.stream()`) directo a `datos/`, con límite de tamaño (`max_body_size`) y el token del punto 6, y no con multipart.
6. **Protección del servidor local, requisito de la Fase 2.** El spike **no la implementa ni la prueba**: la auditoría comprobó que el servidor del spike responde a `Host: evil.com`. Objetivo: que una página web abierta en el mismo navegador no pueda hacer peticiones al backend en `127.0.0.1` (CSRF o DNS rebinding). Medidas:
   - rechazar toda petición cuyo `Host` no sea `127.0.0.1:<puerto>` o `localhost:<puerto>`. Esto defiende contra DNS rebinding sin depender del token;
   - validar `Origin` contra el origen de la propia interfaz;
   - no enviar cabeceras CORS (`Access-Control-Allow-Origin`);
   - exigir un token aleatorio por sesión en una cabecera, no en una cookie. El servidor lo entrega solo a su propia interfaz;
   - las carpetas permitidas adicionales se definen solo en la configuración local, nunca desde la interfaz web;
   - todo con pruebas que fallen por la causa correcta.

## Motivo

- **Abrir por ruta es mucho más rápido.** Con 1 GB, en tres corridas: 0,39–0,42 s por ruta, 2,5–10,4 s con subida en bruto y 12,3–19,3 s con subida multipart. La cifra por ruta tiene el archivo en la caché del sistema; una lectura en frío no se midió.
- **La subida multipart hace una copia que no controlamos.** Starlette guarda en `%TEMP%` todo archivo de más de 1 MiB antes de que corra el código del endpoint. Es una copia de datos reales fuera de `datos/`, que puede quedar en el disco si el proceso se corta. Eso va contra la regla "nada sale de la carpeta de datos".
- **Abrir por ruta no duplica el uso de disco** ni el tiempo para archivos grandes.

## Alternativas descartadas

- **Subida multipart**, el formulario estándar del navegador: es la más lenta y copia los datos en `%TEMP%`.
- **Subida en bruto como camino principal:** no deja copia en `%TEMP%`, pero igual duplica el archivo en disco y fue entre 6 y 25 veces más lenta que abrir por ruta.
- **Aceptar cualquier ruta del disco:** abre la puerta a leer archivos del sistema si otra página logra hablar con el backend.

## Consecuencias

- La persona usuaria tiene que poner sus archivos en `datos/` o en una carpeta permitida. La interfaz debe explicarlo con una frase clara cuando la lista esté vacía.
- **Hace falta un endpoint que liste los archivos** de las carpetas permitidas, sin seguir enlaces que salgan de ellas.
- **Queda un riesgo menor sin cubrir (TOCTOU):** entre la comprobación de la ruta y su apertura, un enlace podría cambiar. En una herramienta local de una sola persona usuaria, el impacto es bajo; se documenta y se revisa en la auditoría de la Fase 2.
- **Las conexiones a bases de datos (Fase 3) no dependen de esta decisión.**

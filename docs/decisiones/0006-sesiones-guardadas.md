# ADR 0006 — Sesiones guardadas como recetas

- Fecha: 2026-12-23
- Estado: propuesta (Fase 6)

## Contexto

Lo abierto y los pasos del viaje viven en la memoria del servidor (ADR 0005). Al cerrar el servidor o abrir otro archivo se pierden, y la persona usuaria tiene que repetir el trabajo. Se quiere guardar una sesión, verla en una lista, reabrirla, renombrarla, borrarla y llevarla a otra computadora como archivo.

Condiciones:
- los datos reales nunca salen de la computadora ni van al repositorio;
- las contraseñas de las bases de datos viven solo en el almacén de credenciales (ADR 0004);
- un archivo que alguien importa no es de confianza: puede estar dañado o hecho a mano para salir de las carpetas permitidas;
- el archivo original puede cambiar entre que se guarda la sesión y se reabre.

## Decisión

1. **Una sesión es una receta, no datos.** Guarda la versión del formato, el nombre, las fechas, el pedido con que se abrió el origen y la lista de pasos:
   - archivo: `{tipo: "archivo", archivo_id, tabla}`, con la hoja o tabla que realmente se abrió (no «la primera»), para que reabrir sea reproducible;
   - base de datos: `{tipo: "bd", conexion_id, esquema, tabla, modo, filas}`, sin contraseña ni URL;
   - pasos: los mismos modelos `Paso` del contrato (ADR 0005), así una sesión nunca guarda SQL ni rutas armadas fuera de los pasos.
2. **Dónde:** `datos/.tds/sesiones/<id>.json`, con escritura atómica (archivo temporal y reemplazo), como las conexiones guardadas. `datos/` y `.tds/` están ignorados por git y bloqueados por la revisión local.
3. **Reabrir** usa los mismos caminos que la interfaz:
   - el `archivo_id` pasa por el resolvedor de rutas permitidas (ADR 0003);
   - la conexión tiene que existir y su contraseña sale del almacén;
   - los pasos se agregan uno por uno con `GestorDataset.agregar_paso`, con sus validaciones y tiempos máximos;
   - si un paso falla, se detiene ahí, conserva los anteriores y lo informa en una frase («Se aplicaron 3 de 5 pasos; el paso 4 … no se pudo aplicar: …»).
4. **Exportar e importar:** el archivo es el mismo JSON. Al importar se valida con Pydantic, sin campos desconocidos en la sesión y su origen, con una versión conocida y con 1 MB como máximo. Las rutas y conexiones se comprueban recién al reabrir, como si se pidieran desde la interfaz. La interfaz lee el archivo con `File.text()` y lo envía como JSON, sin subida multiparte.
5. **Compatibilidad:** el campo `version` (hoy 1) permite cambiar el formato más adelante. Un cambio que las versiones anteriores no puedan leer es un cambio de versión mayor de la herramienta (SemVer).

## Alternativas descartadas

- **Guardar también los datos** (por ejemplo, un Parquet por paso): ocupa disco, duplica datos reales y deja de reflejar los cambios del archivo original.
- **Guardar en el navegador** (`localStorage`): se pierde al limpiar el navegador, no sirve para otra computadora y no lo puede validar el servidor.

## Consecuencias

- Reabrir puede tardar lo mismo que abrir y aplicar los pasos a mano.
- Si el archivo o la tabla cambió de columnas, la sesión se reabre hasta el último paso que funciona.
- El `archivo_id` incluye el número de la carpeta permitida (`0/…`); si cambia el orden de `TDS_CARPETAS_EXTRA`, una sesión puede apuntar a otra carpeta. Se informa con el error del resolvedor si el archivo no existe.

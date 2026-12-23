"""Proceso aparte que analiza, planifica y ejecuta una consulta SQL (ADR 0007).

Lo lanza `motor/aislado.py` con `python -I`: solo importa la biblioteca estándar, DuckDB y pyarrow,
nada de la aplicación. Si la consulta pide demasiada memoria o no termina, muere este proceso y no
el servidor. Habla por líneas de JSON:

1. recibe los topes y el texto de la consulta; responde el tipo de cada sentencia y su árbol, que
   valida el proceso principal (aquí todavía no se planifica nada);
2. recibe las entradas (archivos Arrow); responde las columnas del resultado;
3. recibe el SELECT que guarda el resultado; lo escribe en un archivo Arrow y responde las filas.

Un fallo responde `{"error": <clase>, "mensaje": <texto>}` y termina. El texto de DuckDB solo
llega hasta el proceso principal, que lo traduce.
"""

import json
import os
import sys
from typing import Any

MAX_NOMBRE = 300  # el proceso principal corta los nombres a 256
MAX_TIPO = 1000
FILAS_POR_LOTE = 10_000
BYTES_POR_LOTE = 64 * 1024**2
MAX_ARBOLES = 8 * 1024**2  # caracteres; con consultas comunes de 10.000 son menos de 3 millones


class Rechazo(Exception):
    """Un tope propio de este proceso; su texto es el nombre del tope."""


def responder(datos: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(datos) + "\n")
    sys.stdout.flush()


def leer() -> dict[str, Any]:
    pedido: dict[str, Any] = json.loads(sys.stdin.readline())
    return pedido


def limitar_en_linux(tope: int) -> None:
    """En Linux el tope de memoria lo pone este proceso (en Windows, el Job Object del padre) y se
    pide morir si muere el padre."""
    if not sys.platform.startswith("linux"):
        return
    import ctypes
    import resource
    import signal

    resource.setrlimit(resource.RLIMIT_DATA, (tope, tope))
    ctypes.CDLL(None).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG


def analizar(con: Any, consulta: str, envuelta: str) -> dict[str, Any]:
    """Tipo de cada sentencia de `consulta` y, si es un solo SELECT, el árbol (en JSON) de
    `consulta` y de `envuelta`. Solo lee el texto: no planifica ni ejecuta la consulta.

    Se hace en este proceso porque el analizador de DuckDB puede reservar gigabytes y no se puede
    interrumpir (por ejemplo, con miles de paréntesis abiertos).
    """
    sentencias = [s.type.name for s in con.extract_statements(consulta)]
    arboles = []
    if sentencias == ["SELECT"]:
        for texto in (consulta, envuelta):
            fila = con.execute("SELECT json_serialize_sql(?::VARCHAR)", [texto]).fetchall()[0]
            arboles.append(str(fila[0]))
        if sum(map(len, arboles)) > MAX_ARBOLES:
            raise Rechazo("ArbolEnorme")
    return {"sentencias": sentencias, "arboles": arboles}


def ejecutar(pedido: dict[str, Any]) -> None:
    import duckdb
    import pyarrow
    import pyarrow.compute

    con = duckdb.connect(
        ":memory:",
        config={
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
            "python_enable_replacements": False,
            "memory_limit": f"{int(pedido['memoria'])}B",
            "threads": min(os.cpu_count() or 1, 8),
        },
    )
    con.execute("SET enable_progress_bar = false")  # escribiría en la salida del protocolo
    con.execute("SET temp_directory = ?", [pedido["temporal"]])
    con.execute("SET max_temp_directory_size = ?", [pedido["max_temporal"]])
    con.execute("SET TimeZone = ?", [pedido["zona"]])
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")

    envuelta = pedido["envuelta"]
    responder(analizar(con, pedido["consulta"], envuelta))

    for numero, relacion in enumerate(leer()["relaciones"]):
        tabla = pyarrow.ipc.open_file(pyarrow.memory_map(relacion["archivo"])).read_all()
        con.register(f"_entrada_{numero}", tabla)
        con.execute(
            f'CREATE TEMP VIEW "{relacion["nombre"]}" AS '  # noqa: S608
            f"SELECT {relacion['seleccion']} FROM _entrada_{numero}"
        )
    filas = con.execute(f"DESCRIBE SELECT * FROM (\n{envuelta}\n)").fetchall()  # noqa: S608
    columnas = []
    if len(filas) <= pedido["max_columnas"]:
        for fila in filas:
            tipo = str(fila[1])
            if len(tipo) > MAX_TIPO:  # solo importan el comienzo y el final
                tipo = tipo[:100] + tipo[-1]
            columnas.append([str(fila[0])[:MAX_NOMBRE], tipo])
    responder({"cantidad": len(filas), "columnas": columnas})

    orden = leer()
    relacion_final = con.sql(orden["sql"])
    tipos = [str(t) for t in relacion_final.types]
    lector = relacion_final.to_arrow_reader(FILAS_POR_LOTE)
    total = 0
    with (
        pyarrow.OSFile(orden["salida"], "wb") as archivo,
        pyarrow.ipc.new_stream(archivo, lector.schema) as escritor,
    ):
        for lote in lector:
            for columna in lote.columns:
                texto = pyarrow.types.is_string(columna.type) or pyarrow.types.is_large_string(
                    columna.type
                )
                # Si toda la columna del lote ocupa menos que el tope, ninguna celda lo pasa.
                if texto and columna.nbytes > pedido["max_celda"]:
                    largo = pyarrow.compute.max(pyarrow.compute.utf8_length(columna)).as_py()
                    if largo is not None and largo > pedido["max_celda"]:
                        raise Rechazo("CeldaEnorme")
            total += lote.num_rows
            if total > pedido["max_filas"]:
                # Se deja de leer aquí: un LIMIT en el SQL obliga a DuckDB a acumular las filas.
                break
            # Se parte en trozos: el proceso principal no lee un lote gigante de una vez.
            trozos = lote.nbytes // BYTES_POR_LOTE + 1
            paso = max(lote.num_rows // trozos, 1)
            for desde in range(0, lote.num_rows, paso):
                escritor.write_batch(lote.slice(desde, paso))
            if archivo.tell() > pedido["max_salida"]:
                raise Rechazo("SalidaEnorme")
    responder({"filas": total, "tipos": tipos})


def main() -> None:
    try:
        pedido = leer()
        limitar_en_linux(int(pedido["tope_proceso"]))
        ejecutar(pedido)
    except Rechazo as error:
        responder({"error": str(error), "mensaje": ""})
    except MemoryError:
        responder({"error": "OutOfMemoryException", "mensaje": ""})
    except BaseException as error:
        texto = str(error)[:4000]
        clase = type(error).__name__
        if "Out of Memory" in texto[:200] or "bad_alloc" in texto[:200]:
            clase = "OutOfMemoryException"
        responder({"error": clase, "mensaje": texto})


if __name__ == "__main__":
    main()

"""Preparación del entorno: instala la extensión `excel` de DuckDB (una vez, con internet).

Es la única descarga del programa y es explícita: `uv run python -m app.preparar`.
No se activa `allow_unsigned_extensions`: solo se instala la extensión oficial firmada.
"""

import sys

import duckdb


def main() -> int:
    con = duckdb.connect(
        ":memory:",
        config={"autoinstall_known_extensions": False, "autoload_known_extensions": False},
    )
    try:
        con.execute("INSTALL excel")
        con.execute("LOAD excel")
    except duckdb.Error:
        print(
            "No se pudo instalar la extensión de Excel. Revise la conexión a internet y "
            "vuelva a ejecutar `uv run python -m app.preparar`."
        )
        return 1
    finally:
        con.close()
    print("Listo: la extensión de Excel está instalada y carga correctamente.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

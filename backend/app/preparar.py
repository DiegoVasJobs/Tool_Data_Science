"""Preparación: instala las extensiones `excel` y `sqlite` de DuckDB (una vez, con internet).

Es la única descarga del programa y es explícita: `uv run python -m app.preparar`.
No se activa `allow_unsigned_extensions`: solo se instalan extensiones oficiales firmadas.
"""

import sys

import duckdb

# Nombres fijos de este módulo (no vienen de la persona usuaria).
EXTENSIONES = ("excel", "sqlite")


def main() -> int:
    con = duckdb.connect(
        ":memory:",
        config={"autoinstall_known_extensions": False, "autoload_known_extensions": False},
    )
    try:
        for extension in EXTENSIONES:
            con.execute(f"INSTALL {extension}")
            con.execute(f"LOAD {extension}")
    except duckdb.Error:
        print(
            "No se pudieron instalar las extensiones de DuckDB. Revise la conexión a internet y "
            "vuelva a ejecutar `uv run python -m app.preparar`."
        )
        return 1
    finally:
        con.close()
    print("Listo: las extensiones de Excel y SQLite están instaladas y cargan correctamente.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""GestorSesiones: guardar, listar, reabrir, exportar e importar recetas de sesión (ADR 0006).

Todos los datos son ficticios y se crean en `tmp_path`. El almacén de credenciales es el de
memoria de `conftest.py`.
"""

import copy
import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError

from app.config import Config
from app.errores import (
    ArchivoInvalido,
    ArchivoNoEncontrado,
    ErrorUsuario,
    ParametroInvalido,
    RutaNoPermitida,
    SinDataset,
)
from app.esquemas import (
    MAX_PASOS,
    AgregacionPaso,
    ContenidoSesion,
    NuevaConexion,
    OrigenArchivo,
    Paso,
    PasoAgrupar,
    PasoColumnaCalculada,
    PasoFiltrar,
    PasoSQL,
    PasoUnir,
)
from app.servicios import sesiones as modulo_sesiones
from app.servicios.conexiones import GestorConexiones
from app.servicios.dataset import GestorDataset
from app.servicios.sesiones import MSG_DANADA, MSG_NO_EXISTE, GestorSesiones
from tests.datos import escribir_csv, hacer_config
from tests.test_bd import motor_sqlite, sqlite_con

CLAVE = "clave-ficticia-Qw7#"
VENTAS: dict[str, list[Any]] = {
    "id": [1, 2, 3, 4, 5, 6],
    "region": ["Norte", "Sur", "Norte", "Este", "Sur", "Norte"],
    "monto": [5.0, 20.0, 30.0, 40.0, 12.5, 50.0],
    "cantidad": [1, 2, 3, 4, 5, 6],
}
REGIONES: dict[str, list[Any]] = {
    "nombre_region": ["Norte", "Sur", "Este"],
    "zona": ["A", "B", "C"],
}
PASOS_BASE: list[Paso] = [
    PasoFiltrar(columna="monto", operador="mayor", valor=10),
    PasoColumnaCalculada(
        nombre="total", izquierda="monto", operador="multiplicacion", derecha_columna="cantidad"
    ),
    PasoAgrupar(
        por=["region"],
        agregaciones=[AgregacionPaso(funcion="suma", columna="total")],
    ),
]


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return hacer_config(tmp_path)


@pytest.fixture
def dataset(config: Config) -> Iterator[GestorDataset]:
    gestor = GestorDataset(config)
    yield gestor
    gestor.cerrar()


@pytest.fixture
def conexiones(config: Config) -> GestorConexiones:
    return GestorConexiones(config)


@pytest.fixture
def sesiones(
    config: Config, dataset: GestorDataset, conexiones: GestorConexiones
) -> GestorSesiones:
    return GestorSesiones(config, dataset, conexiones)


def abrir_ventas(config: Config, dataset: GestorDataset, nombre: str = "ventas.csv") -> None:
    ruta = escribir_csv(VENTAS, config.carpetas[0] / nombre)
    dataset.abrir(ruta, None, OrigenArchivo(archivo_id=f"0/{nombre}"))


def filas_por_paso(dataset: GestorDataset) -> list[list[dict[str, Any]]]:
    cantidad = len(dataset.viaje().pasos)
    return [dataset.filas(0, 100, None, "asc", paso=k).filas for k in range(cantidad + 1)]


def archivos_de_sesion(config: Config) -> list[Path]:
    return sorted(config.carpeta_sesiones.glob("*.json"))


# --- ida y vuelta -----------------------------------------------------------------------------


def test_ida_y_vuelta_de_un_archivo_con_tres_pasos(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    abrir_ventas(config, dataset)
    for paso in PASOS_BASE:
        dataset.agregar_paso(paso)
    antes = filas_por_paso(dataset)
    guardada = sesiones.guardar("Ventas por región")
    assert guardada.pasos == 3 and guardada.origen == "ventas.csv"
    dataset.cerrar()
    with pytest.raises(SinDataset):
        dataset.info()

    abierta = sesiones.abrir(guardada.id)

    assert (abierta.aplicados, abierta.total, abierta.aviso) == (3, 3, None)
    assert abierta.info.nombre == "ventas.csv" and abierta.info.filas == 6
    assert filas_por_paso(dataset) == antes
    assert [p.paso for p in dataset.viaje().pasos] == PASOS_BASE


def test_ida_y_vuelta_con_una_union(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    escribir_csv(REGIONES, config.carpetas[0] / "regiones.csv")
    abrir_ventas(config, dataset)
    dataset.agregar_paso(
        PasoUnir(
            archivo_id="0/regiones.csv", columna_izquierda="region", columna_derecha="nombre_region"
        )
    )
    antes = filas_por_paso(dataset)
    guardada = sesiones.guardar("Con zonas")
    dataset.cerrar()

    abierta = sesiones.abrir(guardada.id)

    assert (abierta.aplicados, abierta.total, abierta.aviso) == (1, 1, None)
    assert filas_por_paso(dataset) == antes
    assert "zona" in [c.nombre for c in dataset.viaje().pasos[0].columnas]


def test_un_paso_que_falla_porque_el_archivo_cambio_conserva_los_anteriores(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    abrir_ventas(config, dataset)
    for paso in PASOS_BASE:
        dataset.agregar_paso(paso)
    guardada = sesiones.guardar("Se va a romper")
    dataset.cerrar()
    # El archivo cambia: ya no tiene la columna `cantidad` que usa el paso 2.
    sin_cantidad = {k: v for k, v in VENTAS.items() if k != "cantidad"}
    escribir_csv(sin_cantidad, config.carpetas[0] / "ventas.csv")

    abierta = sesiones.abrir(guardada.id)

    assert (abierta.aplicados, abierta.total) == (1, 3)
    assert abierta.aviso is not None
    assert abierta.aviso.startswith(
        "Se aplicó 1 de 3 pasos; el paso 2 (Columna nueva total = monto × cantidad) "
        "no se pudo aplicar: "
    )
    assert abierta.aviso.endswith(".") and not abierta.aviso.endswith("..")
    assert len(dataset.viaje().pasos) == 1  # el paso 1 quedó aplicado


def test_el_origen_guardado_lleva_la_hoja_que_realmente_se_abrio(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    from tests.datos import escribir_xlsx

    ruta = escribir_xlsx(VENTAS, config.carpetas[0] / "libro.xlsx", hoja="Hoja principal")
    dataset.abrir(ruta, None, OrigenArchivo(archivo_id="0/libro.xlsx"))

    guardada = sesiones.guardar("Excel")

    assert guardada.origen == "libro.xlsx, Hoja principal"
    assert sesiones.exportar(guardada.id)[0].origen == OrigenArchivo(
        archivo_id="0/libro.xlsx", tabla="Hoja principal"
    )


# --- bases de datos ---------------------------------------------------------------------------


def preparar_bd(
    config: Config, conexiones: GestorConexiones, tmp_path: Path, contrasena: str | None = CLAVE
) -> str:
    ruta = tmp_path / "origen.sqlite"
    sqlite_con(
        ruta,
        ["CREATE TABLE pedidos (id INTEGER, monto REAL, region TEXT)"],
        [("INSERT INTO pedidos VALUES (?,?,?)", (i, i * 10.0, "Norte")) for i in range(1, 8)],
    )
    conexiones.crear_motor = lambda *_: motor_sqlite(ruta)
    conexion = conexiones.crear(
        NuevaConexion(
            nombre="Ventas locales",
            motor="postgresql",
            servidor="127.0.0.1",
            puerto=5432,
            base="ventas",
            usuario="lector_ficticio",
            contrasena=SecretStr(contrasena) if contrasena else None,
        )
    )
    return conexion.id


def abrir_pedidos(dataset: GestorDataset, conexiones: GestorConexiones, conexion_id: str) -> None:
    from app.esquemas import AbrirTablaBD, OrigenBD

    pedido = AbrirTablaBD(
        conexion_id=conexion_id, esquema="main", tabla="pedidos", modo="parte", filas=5
    )
    carga = conexiones.preparar_carga(pedido)
    dataset.abrir_bd(
        carga.nombre,
        carga.tabla,
        carga.cargar,
        carga.fuente,
        OrigenBD(**pedido.model_dump()),
    )


def test_ida_y_vuelta_de_una_tabla_de_base_de_datos_sin_contrasena_en_el_archivo(
    config: Config,
    dataset: GestorDataset,
    sesiones: GestorSesiones,
    conexiones: GestorConexiones,
    tmp_path: Path,
) -> None:
    conexion_id = preparar_bd(config, conexiones, tmp_path)
    abrir_pedidos(dataset, conexiones, conexion_id)
    dataset.agregar_paso(PasoFiltrar(columna="monto", operador="mayor", valor=15))
    antes = filas_por_paso(dataset)
    guardada = sesiones.guardar("Pedidos")
    assert guardada.origen == "Ventas locales: main.pedidos"
    dataset.cerrar()

    abierta = sesiones.abrir(guardada.id)

    assert (abierta.aplicados, abierta.total, abierta.aviso is None) == (1, 1, True)
    assert abierta.info.filas == 5  # el límite «una parte» de 5 filas se conserva
    assert filas_por_paso(dataset) == antes
    # El archivo no tiene contraseña, ni URL, ni datos del servidor.
    texto = archivos_de_sesion(config)[0].read_text(encoding="utf-8")
    for prohibido in (CLAVE, "contrasena", "127.0.0.1", "lector_ficticio", "postgresql", "://"):
        assert prohibido not in texto
    assert json.loads(texto)["origen"] == {
        "tipo": "bd",
        "conexion_id": conexion_id,
        "esquema": "main",
        "tabla": "pedidos",
        "modo": "parte",
        "filas": 5,
    }


def test_una_conexion_que_ya_no_existe_se_dice_en_la_lista_y_al_abrir(
    config: Config,
    dataset: GestorDataset,
    sesiones: GestorSesiones,
    conexiones: GestorConexiones,
    tmp_path: Path,
) -> None:
    conexion_id = preparar_bd(config, conexiones, tmp_path)
    abrir_pedidos(dataset, conexiones, conexion_id)
    guardada = sesiones.guardar("Pedidos")
    dataset.cerrar()
    conexiones.borrar(conexion_id)

    lista = sesiones.listar()
    assert lista[0].origen == "una conexión que ya no existe (main.pedidos)"
    with pytest.raises(ArchivoNoEncontrado, match="No existe esa conexión"):
        sesiones.abrir(guardada.id)
    with pytest.raises(SinDataset):
        dataset.info()


def test_una_tabla_que_ya_no_esta_en_la_base_sube_el_error_de_la_conexion(
    config: Config,
    dataset: GestorDataset,
    sesiones: GestorSesiones,
    conexiones: GestorConexiones,
    tmp_path: Path,
) -> None:
    conexion_id = preparar_bd(config, conexiones, tmp_path)
    abrir_pedidos(dataset, conexiones, conexion_id)
    guardada = sesiones.guardar("Pedidos")
    dataset.cerrar()
    contenido = sesiones.exportar(guardada.id)[0].model_dump(mode="json")
    contenido["origen"]["tabla"] = "borrada"
    otra = sesiones.importar(ContenidoSesion.model_validate(contenido))

    with pytest.raises(ParametroInvalido, match="no tiene la tabla «borrada»"):
        sesiones.abrir(otra.id)


# --- guardar, listar, renombrar y borrar ------------------------------------------------------


def test_guardar_sin_nada_abierto_da_el_error_de_sin_dataset(sesiones: GestorSesiones) -> None:
    with pytest.raises(SinDataset):
        sesiones.guardar("Nada")


def test_el_archivo_escrito_es_exactamente_el_contenido_de_la_sesion(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    abrir_ventas(config, dataset)
    dataset.agregar_paso(PASOS_BASE[0])
    guardada = sesiones.guardar("Año 2024 ñandú")

    archivos = archivos_de_sesion(config)
    assert [a.stem for a in archivos] == [guardada.id]
    assert len(guardada.id) == 16 and int(guardada.id, 16) >= 0
    en_disco = json.loads(archivos[0].read_text(encoding="utf-8"))
    leido = ContenidoSesion.model_validate(en_disco)
    assert en_disco == leido.model_dump(mode="json")
    assert set(en_disco) == {
        "formato",
        "version",
        "nombre",
        "creada",
        "actualizada",
        "origen",
        "pasos",
        "importada",
    }
    assert en_disco["importada"] is False
    assert en_disco["nombre"] == "Año 2024 ñandú" and en_disco["version"] == 1
    assert b"\r\n" not in archivos[0].read_bytes()
    assert list(config.carpeta_sesiones.glob("*.tmp")) == []


def test_nombres_repetidos_se_permiten_y_cada_uno_tiene_su_id(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    abrir_ventas(config, dataset)
    a = sesiones.guardar("Igual")
    b = sesiones.guardar("Igual")
    assert a.id != b.id and len(sesiones.listar()) == 2


def test_listar_sin_carpeta_da_lista_vacia_y_no_crea_nada(
    config: Config, sesiones: GestorSesiones
) -> None:
    assert sesiones.listar() == []
    assert not config.carpeta_sesiones.exists()


def test_listar_ordena_de_la_mas_reciente_a_la_mas_antigua_y_renombrar_la_sube(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    abrir_ventas(config, dataset)
    primera = sesiones.guardar("Primera")
    segunda = sesiones.guardar("Segunda")
    assert [s.id for s in sesiones.listar()] == [segunda.id, primera.id]

    sesiones.renombrar(primera.id, "Primera, renombrada")

    assert [s.nombre for s in sesiones.listar()] == ["Primera, renombrada", "Segunda"]


def test_un_archivo_danado_en_la_carpeta_se_omite_sin_mostrar_su_contenido(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    abrir_ventas(config, dataset)
    buena = sesiones.guardar("Buena")
    carpeta = config.carpeta_sesiones
    (carpeta / "aaaa.json").write_bytes(b"{ esto no es json: SECRETO")
    (carpeta / "bbbb.json").write_bytes(json.dumps({"nombre": "SECRETO"}).encode())
    (carpeta / "cccc.json").write_bytes(b"\xff\xfe\x00 SECRETO")
    (carpeta / "notas.json").write_bytes(b"{}")  # el nombre no es un id: se ignora
    (carpeta / "dddd.json.tmp").write_bytes(b"{}")

    lista = sesiones.listar()

    assert [s.id for s in lista] == [buena.id]
    assert "SECRETO" not in repr(lista)


def test_abrir_o_exportar_un_archivo_danado_da_una_frase_sin_su_contenido(
    config: Config, sesiones: GestorSesiones
) -> None:
    config.carpeta_sesiones.mkdir(parents=True)
    (config.carpeta_sesiones / "abcd.json").write_bytes(b"{ SECRETO")
    for accion in (sesiones.abrir, sesiones.exportar, lambda i: sesiones.renombrar(i, "x")):
        with pytest.raises(ArchivoInvalido) as error:
            accion("abcd")
        assert error.value.detalle == MSG_DANADA and "SECRETO" not in error.value.detalle


def test_renombrar_cambia_el_nombre_y_la_fecha_y_conserva_el_resto(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    abrir_ventas(config, dataset)
    dataset.agregar_paso(PASOS_BASE[0])
    guardada = sesiones.guardar("Antes")

    nueva = sesiones.renombrar(guardada.id, "Después")

    assert nueva.id == guardada.id and nueva.nombre == "Después"
    assert nueva.creada == guardada.creada and nueva.actualizada >= guardada.actualizada
    assert (nueva.origen, nueva.pasos) == (guardada.origen, guardada.pasos)
    assert sesiones.exportar(guardada.id)[0].nombre == "Después"


def test_borrar_quita_el_archivo_y_borrar_otra_vez_da_404(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    abrir_ventas(config, dataset)
    guardada = sesiones.guardar("Para borrar")
    sesiones.borrar(guardada.id)
    assert archivos_de_sesion(config) == []
    with pytest.raises(ArchivoNoEncontrado, match=MSG_NO_EXISTE):
        sesiones.borrar(guardada.id)


@pytest.mark.parametrize("sesion_id", ["ffff", "../conexiones", "..\\x", "a/b", "ZZ", ""])
def test_un_id_inexistente_o_que_no_es_hexadecimal_da_404_sin_tocar_el_disco(
    config: Config, sesiones: GestorSesiones, sesion_id: str
) -> None:
    (config.carpetas[0] / ".tds").mkdir()
    (config.carpetas[0] / ".tds" / "conexiones.json").write_bytes(b"[]")
    for accion in (
        sesiones.abrir,
        sesiones.borrar,
        sesiones.exportar,
        lambda i: sesiones.renombrar(i, "x"),
    ):
        with pytest.raises(ArchivoNoEncontrado):
            accion(sesion_id)
    assert (config.carpetas[0] / ".tds" / "conexiones.json").exists()


def test_guardar_en_paralelo_no_pierde_ni_mezcla_sesiones(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    abrir_ventas(config, dataset)
    ids: list[str] = []
    errores: list[BaseException] = []

    def guardar(n: int) -> None:
        try:
            ids.append(sesiones.guardar(f"Sesión {n}").id)
        except BaseException as error:  # noqa: BLE001
            errores.append(error)

    hilos = [threading.Thread(target=guardar, args=(n,)) for n in range(12)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    assert errores == [] and len(set(ids)) == 12
    assert len(sesiones.listar()) == 12 and list(config.carpeta_sesiones.glob("*.tmp")) == []


# --- exportar e importar ----------------------------------------------------------------------


def test_ida_y_vuelta_con_un_paso_sql(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    abrir_ventas(config, dataset)
    dataset.agregar_paso(PasoSQL(consulta="select region, monto from anterior order by monto"))
    dataset.agregar_paso(PasoFiltrar(columna="monto", operador="mayor", valor=10))
    antes = filas_por_paso(dataset)
    guardada = sesiones.guardar("Con SQL")
    assert guardada.consultas_sql == 1
    dataset.cerrar()

    abierta = sesiones.abrir(guardada.id)

    assert (abierta.aplicados, abierta.total, abierta.aviso) == (2, 2, None)
    assert filas_por_paso(dataset) == antes


@pytest.mark.parametrize(
    "consulta",
    [
        "copy anterior to 'robado.csv'",
        "select * from read_text('ventas.csv')",
        "select 1; drop table datos",
        "select getenv('PATH')",
    ],
)
def test_una_sesion_importada_con_sql_malicioso_no_ejecuta_nada(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones, consulta: str
) -> None:
    abrir_ventas(config, dataset)
    dataset.agregar_paso(PasoFiltrar(columna="monto", operador="mayor", valor=10))
    contenido, _ = sesiones.exportar(sesiones.guardar("Base").id)
    ajena = contenido.model_copy(
        update={"pasos": [*contenido.pasos, PasoSQL(consulta=consulta), PASOS_BASE[0]]}
    )
    importada = sesiones.importar(ajena)
    assert importada.consultas_sql == 1
    dataset.cerrar()
    antes = sorted(p.name for p in config.carpetas[0].iterdir())

    abierta = sesiones.abrir(importada.id)

    assert (abierta.aplicados, abierta.total) == (1, 3)
    assert abierta.aviso is not None and "Consulta SQL" in abierta.aviso
    assert len(dataset.viaje().pasos) == 1 and len(filas_por_paso(dataset)[0]) == 6
    assert sorted(p.name for p in config.carpetas[0].iterdir()) == antes


def test_exportar_e_importar_dan_el_mismo_contenido_con_otro_id(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    abrir_ventas(config, dataset)
    for paso in PASOS_BASE:
        dataset.agregar_paso(paso)
    guardada = sesiones.guardar("Para llevar")
    contenido, nombre_archivo = sesiones.exportar(guardada.id)
    assert nombre_archivo == "Para_llevar.sesion.json"

    # Va y vuelve como texto, igual que por la API.
    texto = json.dumps(contenido.model_dump(mode="json"))
    importada = sesiones.importar(ContenidoSesion.model_validate_json(texto))

    assert importada.id != guardada.id and len(sesiones.listar()) == 2
    copia, _ = sesiones.exportar(importada.id)
    # Igual salvo la fecha y la marca de importada (un archivo ajeno se abre con confirmación).
    assert copia.model_dump() == contenido.model_dump() | {
        "actualizada": copia.actualizada,
        "importada": True,
    }
    assert copia.creada == contenido.creada and copia.actualizada >= contenido.actualizada
    assert (importada.nombre, importada.pasos) == ("Para llevar", 3)


def test_importar_pone_la_fecha_de_ahora_y_conserva_la_de_creacion(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    contenido = ContenidoSesion.model_validate(
        {
            "nombre": "Vieja",
            "creada": "2020-01-02T03:04:05+00:00",
            "actualizada": "2020-01-03T03:04:05+00:00",
            "origen": {"tipo": "archivo", "archivo_id": "0/ventas.csv"},
            "pasos": [],
        }
    )
    importada = sesiones.importar(contenido)
    assert importada.creada.year == 2020 and importada.actualizada.year >= 2026


def test_importar_no_comprueba_rutas_ni_conexiones_hasta_abrir(
    config: Config, sesiones: GestorSesiones
) -> None:
    contenido = ContenidoSesion.model_validate(
        {
            "nombre": "Sin archivo",
            "creada": "2026-01-01T00:00:00+00:00",
            "actualizada": "2026-01-01T00:00:00+00:00",
            "origen": {"tipo": "archivo", "archivo_id": "0/no_existe.csv"},
            "pasos": [],
        }
    )
    importada = sesiones.importar(contenido)
    assert importada.origen == "no_existe.csv"
    with pytest.raises(ArchivoNoEncontrado, match="No se encontró el archivo"):
        sesiones.abrir(importada.id)


def test_el_nombre_de_archivo_exportado_es_seguro(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    abrir_ventas(config, dataset)
    peligroso = sesiones.guardar('../../x\\y: "a"\r\nContent-Type: z')
    _, nombre = sesiones.exportar(peligroso.id)
    assert nombre.endswith(".sesion.json")
    base = nombre.removesuffix(".sesion.json")
    assert base.replace("_", "").replace("-", "").isalnum() and ".." not in nombre
    vacio = sesiones.guardar("***")
    assert sesiones.exportar(vacio.id)[1] == "datos.sesion.json"


# --- seguridad: lo que llega en un archivo importado ------------------------------------------


@pytest.mark.parametrize(
    "archivo_id",
    [
        "0/../fuera.csv",
        "0/sub/../../fuera.csv",
        "0/..\\fuera.csv",
        "0/C:/Windows/x.csv",
        "0/D:\\datos\\x.csv",
        "0//etc/x.csv",
        "0/\\\\servidor\\recurso\\x.csv",
        "0/\\Windows\\x.csv",
        "/etc/x.csv",
        "C:\\x.csv",
        "\\\\servidor\\recurso\\x.csv",
        "1/ventas.csv",
        "../ventas.csv",
        "0/.tds/conexiones.json",
        "0/ventas.csv\x00.txt",
    ],
)
def test_una_ruta_fuera_de_las_carpetas_permitidas_no_se_abre(
    config: Config,
    dataset: GestorDataset,
    sesiones: GestorSesiones,
    archivo_id: str,
) -> None:
    escribir_csv(VENTAS, config.carpetas[0].parent / "fuera.csv")  # existe, pero fuera
    escribir_csv(VENTAS, config.carpetas[0] / "ventas.csv")
    importada = sesiones.importar(
        ContenidoSesion(
            nombre="Maliciosa",
            creada="2026-01-01T00:00:00+00:00",  # type: ignore[arg-type]
            actualizada="2026-01-01T00:00:00+00:00",  # type: ignore[arg-type]
            origen=OrigenArchivo(archivo_id=archivo_id),
            pasos=[],
        )
    )

    with pytest.raises((RutaNoPermitida, ParametroInvalido)):
        sesiones.abrir(importada.id)

    with pytest.raises(SinDataset):
        dataset.info()  # no se abrió nada


def test_una_union_con_una_ruta_fuera_de_las_carpetas_permitidas_falla_en_ese_paso(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    escribir_csv(VENTAS, config.carpetas[0] / "ventas.csv")
    escribir_csv(REGIONES, config.carpetas[0].parent / "fuera.csv")
    importada = sesiones.importar(
        ContenidoSesion(
            nombre="Unión maliciosa",
            creada="2026-01-01T00:00:00+00:00",  # type: ignore[arg-type]
            actualizada="2026-01-01T00:00:00+00:00",  # type: ignore[arg-type]
            origen=OrigenArchivo(archivo_id="0/ventas.csv"),
            pasos=[
                PasoUnir(
                    archivo_id="0/../fuera.csv",
                    columna_izquierda="region",
                    columna_derecha="nombre_region",
                )
            ],
        )
    )

    abierta = sesiones.abrir(importada.id)

    assert (abierta.aplicados, abierta.total) == (0, 1)
    assert abierta.aviso is not None and abierta.aviso.startswith(
        "No se pudo aplicar el único paso (Unir con fuera.csv"
    )
    assert "no está permitida" in abierta.aviso
    assert dataset.viaje().pasos == []


def base_valida() -> dict[str, Any]:
    return {
        "nombre": "Válida",
        "creada": "2026-01-01T00:00:00+00:00",
        "actualizada": "2026-01-01T00:00:00+00:00",
        "origen": {"tipo": "archivo", "archivo_id": "0/ventas.csv", "tabla": None},
        "pasos": [],
    }


def con(**cambios: Any) -> dict[str, Any]:
    datos = copy.deepcopy(base_valida())
    datos.update(cambios)
    return datos


@pytest.mark.parametrize(
    ("causa", "datos"),
    [
        ("campo extra en la sesión", con(extra=1)),
        (
            "campo extra en el origen de archivo",
            con(origen={"tipo": "archivo", "archivo_id": "0/a.csv", "ruta": "C:/x"}),
        ),
        (
            "campo extra en el origen de base",
            con(
                origen={
                    "tipo": "bd",
                    "conexion_id": "ab",
                    "esquema": "s",
                    "tabla": "t",
                    # Ficticia y partida en dos para que la revisión local no la tome por real.
                    "url": "postgresql://u:" + "p@h/b",
                }
            ),
        ),
        ("versión desconocida", con(version=2)),
        ("formato desconocido", con(formato="otra/cosa")),
        ("origen de otro tipo", con(origen={"tipo": "sql", "consulta": "select 1"})),
        ("nombre vacío", con(nombre="")),
        ("nombre de 81 caracteres", con(nombre="x" * 81)),
        ("fecha sin zona horaria", con(creada="2026-01-01T00:00:00")),
        ("paso desconocido", con(pasos=[{"tipo": "inventado", "consulta": "drop table datos"}])),
        (
            "más pasos que el máximo",
            con(pasos=[{"tipo": "filtrar", "columna": "a", "operador": "vacio"}] * (MAX_PASOS + 1)),
        ),
    ],
)
def test_el_contenido_de_una_sesion_rechaza_lo_que_no_es_la_receta(
    causa: str, datos: dict[str, Any]
) -> None:
    with pytest.raises(ValidationError):
        ContenidoSesion.model_validate(datos)


def test_el_contenido_valido_de_prueba_si_se_acepta_y_80_caracteres_es_el_limite() -> None:
    assert ContenidoSesion.model_validate(con(nombre="x" * 80)).nombre == "x" * 80
    pasos = [{"tipo": "filtrar", "columna": "a", "operador": "vacio"}] * MAX_PASOS
    assert len(ContenidoSesion.model_validate(con(pasos=pasos)).pasos) == MAX_PASOS


def test_un_archivo_en_disco_con_campos_de_mas_cuenta_como_danado(
    config: Config, sesiones: GestorSesiones
) -> None:
    config.carpeta_sesiones.mkdir(parents=True)
    (config.carpeta_sesiones / "abcd.json").write_bytes(json.dumps(con(extra=1)).encode("utf-8"))
    assert sesiones.listar() == []
    with pytest.raises(ArchivoInvalido):
        sesiones.abrir("abcd")


def test_un_error_de_usuario_al_abrir_el_origen_sube_sin_cambios(
    config: Config, sesiones: GestorSesiones
) -> None:
    importada = sesiones.importar(ContenidoSesion.model_validate(con()))
    with pytest.raises(ErrorUsuario) as error:
        sesiones.abrir(importada.id)
    assert error.value.detalle == "No se encontró el archivo. Actualice la lista."


# --- ajustes de la revisión (texto del aviso, origen en la respuesta, tope) ---------------------


@pytest.mark.parametrize(
    ("aplicados", "total", "esperado"),
    [
        (0, 1, "No se pudo aplicar el único paso (Filtrar x): no existe."),
        (
            0,
            3,
            "No se aplicó ninguno de los 3 pasos; el paso 1 (Filtrar x) "
            "no se pudo aplicar: no existe.",
        ),
        (1, 3, "Se aplicó 1 de 3 pasos; el paso 2 (Filtrar x) no se pudo aplicar: no existe."),
        (2, 3, "Se aplicaron 2 de 3 pasos; el paso 3 (Filtrar x) no se pudo aplicar: no existe."),
    ],
)
def test_el_aviso_concuerda_en_singular_y_plural(aplicados: int, total: int, esperado: str) -> None:
    assert modulo_sesiones.aviso_de_pasos(aplicados, total, "Filtrar x", "no existe.") == esperado


def test_abrir_devuelve_el_origen_real_con_la_hoja_que_se_abrio(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    abrir_ventas(config, dataset)
    guardada = sesiones.guardar("Con origen")
    dataset.cerrar()

    abierta = sesiones.abrir(guardada.id)

    assert abierta.origen == OrigenArchivo(archivo_id="0/ventas.csv", tabla=None)


def test_hay_un_tope_de_sesiones_guardadas(
    config: Config,
    dataset: GestorDataset,
    sesiones: GestorSesiones,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(modulo_sesiones, "MAX_SESIONES", 2)
    abrir_ventas(config, dataset)
    sesiones.guardar("Una")
    contenido, _ = sesiones.exportar(sesiones.guardar("Dos").id)
    for intento in (lambda: sesiones.guardar("Tres"), lambda: sesiones.importar(contenido)):
        with pytest.raises(ParametroInvalido) as error:
            intento()
        assert "máximo" in error.value.detalle and "Borre" in error.value.detalle
    assert len(archivos_de_sesion(config)) == 2


# --- reabrir de forma atómica (revisión de código, R-1) ----------------------------------------


def test_agregar_un_paso_con_una_generacion_vieja_no_lo_aplica(
    config: Config, dataset: GestorDataset
) -> None:
    abrir_ventas(config, dataset)
    generacion, _ = dataset.apertura()
    abrir_ventas(config, dataset, "otra.csv")  # alguien abre otra cosa

    with pytest.raises(SinDataset, match="se abrió otra cosa"):
        dataset.agregar_paso(PASOS_BASE[0], generacion=generacion)
    assert dataset.viaje().pasos == []


def test_si_se_abre_otra_cosa_mientras_se_reabre_los_pasos_no_se_aplican_a_ella(
    config: Config,
    dataset: GestorDataset,
    sesiones: GestorSesiones,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    abrir_ventas(config, dataset)
    for paso in PASOS_BASE:
        dataset.agregar_paso(paso)
    guardada = sesiones.guardar("Interrumpida")
    dataset.cerrar()
    escribir_csv(VENTAS, config.carpetas[0] / "intrusa.csv")
    agregar = dataset.agregar_paso
    llamadas = 0

    def con_intrusa(paso: Paso, generacion: int | None = None) -> object:
        nonlocal llamadas
        llamadas += 1
        if llamadas == 2:  # entre el paso 1 y el 2, otra petición abre otro archivo
            dataset.abrir(
                config.carpetas[0] / "intrusa.csv",
                None,
                OrigenArchivo(archivo_id="0/intrusa.csv"),
            )
        return agregar(paso, generacion=generacion)

    monkeypatch.setattr(dataset, "agregar_paso", con_intrusa)

    with pytest.raises(SinDataset, match="se abrió otra cosa"):
        sesiones.abrir(guardada.id)
    monkeypatch.undo()
    # El archivo intruso quedó abierto sin los pasos de la sesión.
    assert dataset.receta() == (OrigenArchivo(archivo_id="0/intrusa.csv"), [])


def test_un_error_inesperado_al_reabrir_cierra_lo_abierto(
    config: Config,
    dataset: GestorDataset,
    sesiones: GestorSesiones,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    abrir_ventas(config, dataset)
    dataset.agregar_paso(PASOS_BASE[0])
    guardada = sesiones.guardar("Con error inesperado")
    dataset.cerrar()

    def falla(paso: Paso, generacion: int | None = None) -> object:
        raise RuntimeError("fallo inesperado")

    monkeypatch.setattr(dataset, "agregar_paso", falla)

    with pytest.raises(RuntimeError):
        sesiones.abrir(guardada.id)
    with pytest.raises(SinDataset):
        dataset.info()  # no queda un archivo abierto a medias


# --- auditoría de seguridad de la Fase 6 (M-2, B-1, I-2) -----------------------------------------


def test_importar_marca_la_sesion_como_importada_y_abrirla_la_quita(
    config: Config, dataset: GestorDataset, sesiones: GestorSesiones
) -> None:
    abrir_ventas(config, dataset)
    guardada = sesiones.guardar("Propia")
    assert guardada.importada is False
    contenido, _ = sesiones.exportar(guardada.id)
    # Un archivo ajeno no puede presentarse como ya revisado.
    importada = sesiones.importar(contenido.model_copy(update={"importada": False}))
    assert importada.importada is True
    dataset.cerrar()

    sesiones.abrir(importada.id)

    assert {s.id: s.importada for s in sesiones.listar()}[importada.id] is False


def test_listar_no_vuelve_a_leer_las_sesiones_que_no_cambiaron(
    config: Config,
    dataset: GestorDataset,
    sesiones: GestorSesiones,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    abrir_ventas(config, dataset)
    primera = sesiones.guardar("Una")
    sesiones.guardar("Dos")
    leer = GestorSesiones._leer
    lecturas: list[Path] = []

    def contar(ruta: Path) -> ContenidoSesion:
        lecturas.append(ruta)
        return leer(ruta)

    monkeypatch.setattr(GestorSesiones, "_leer", staticmethod(contar))
    sesiones.listar()
    sesiones.listar()
    sesiones.renombrar(primera.id, "Una renombrada")
    lecturas.clear()

    nombres = [s.nombre for s in sesiones.listar()]

    assert "Una renombrada" in nombres
    assert [r.stem for r in lecturas] == [primera.id]  # solo la que cambió


def test_hay_un_tope_de_espacio_para_todas_las_sesiones(
    config: Config,
    dataset: GestorDataset,
    sesiones: GestorSesiones,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    abrir_ventas(config, dataset)
    contenido, _ = sesiones.exportar(sesiones.guardar("Una").id)
    tamano = len(contenido.model_dump_json(indent=2).encode())
    monkeypatch.setattr(modulo_sesiones, "MAX_BYTES_SESIONES", tamano + 10)

    with pytest.raises(ParametroInvalido) as error:
        sesiones.importar(contenido)
    assert "espacio" in error.value.detalle and "Borre" in error.value.detalle
    assert len(archivos_de_sesion(config)) == 1


def test_al_iniciar_se_borran_los_temporales_que_quedaron(
    config: Config, dataset: GestorDataset, conexiones: GestorConexiones
) -> None:
    config.carpeta_sesiones.mkdir(parents=True)
    resto = config.carpeta_sesiones / "abc123.tmp"
    resto.write_text("a medias", encoding="utf-8")

    GestorSesiones(config, dataset, conexiones)

    assert not resto.exists()

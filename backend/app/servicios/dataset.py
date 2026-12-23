"""Archivo abierto (uno a la vez) sobre DuckDB: abrir, filas, perfil, gráficos y pasos del viaje."""

# ruff: noqa: S608
# Justificación: el SQL solo incluye el nombre de columna de `orden`, validado contra las columnas
# de la tabla y citado con ident(); los números van como parámetros.

import contextlib
import dataclasses
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeoutError
from pathlib import Path

import duckdb
import pyarrow

from app.conectores import archivos, base_archivo, cargar
from app.config import Config
from app.dominio import pasos as dominio_pasos
from app.dominio import script as dominio_script
from app.dominio.sql import ident
from app.errores import ArchivoInvalido, Cancelada, ParametroInvalido, SinDataset
from app.esquemas import (
    MAX_PASOS,
    Agregacion,
    Columna,
    Direccion,
    FormatoExportacion,
    Grafico,
    InfoDataset,
    InfoPaso,
    OrigenArchivo,
    OrigenBD,
    PaginaFilas,
    Paso,
    PasoCambiarTipo,
    PasoSQL,
    PasoUnir,
    Perfil,
    ScriptPython,
    TipoGrafico,
    Viaje,
)
from app.motor.conexion import (
    AVISO_RECORTE,
    MAX_CARACTERES_VISTA,
    abrir_conexion,
    bloquear,
    para_mostrar,
    tipo_contrato,
    vaciar_temporal,
)
from app.motor.corte import Corte, CorteSolicitado
from app.servicios import exportar as servicio_exportar
from app.servicios import pasos as servicio_pasos
from app.servicios.formato import miles
from app.servicios.grafico import graficar
from app.servicios.perfil import perfilar

ESPERA_MAXIMA_CIERRE = 30.0  # segundos que se espera a que las consultas cortadas terminen
# Cada cuánto se repite la interrupción: un cursor registrado puede no haber empezado todavía su
# consulta cuando llega la primera, y en ese caso DuckDB la ignora.
INTERVALO_INTERRUPCION = 0.2
MSG_EXPORTACION_CANCELADA = "Se canceló la exportación."
MSG_OTRA_APERTURA = (
    "Mientras se reabría la sesión se abrió otra cosa, así que sus pasos no se aplicaron. "
    "Vuelva a abrir la sesión."
)
# Texto que se manda en una página de la tabla: con muchas celdas enormes serían cientos de MB.
MAX_CARACTERES_PAGINA = 20_000_000
MIN_CARACTERES_VISTA = 200
MSG_CONSULTA_CANCELADA = "Se canceló la consulta."
MSG_PASO_CANCELADO = "Se canceló: el paso no se agregó."
MSG_PASO_CORTADO = (
    "El archivo se cerró o se abrió otro mientras se creaba el paso. Vuelva a intentarlo."
)
MSG_PASO_CORTADO_AL_QUITAR = (
    "Se quitaron pasos mientras se creaba este. El paso en creación se canceló: "
    "vuelva a intentarlo."
)
MSG_QUITANDO = "Se está quitando un paso. Vuelva a intentarlo en un momento."
MSG_QUITAR_FALLO = (
    "Una consulta sigue en curso y no se pudo quitar el paso. Vuelva a intentarlo en un momento."
)
MSG_PASO_FALLO = "No se pudo aplicar el paso con estos datos. Revise las columnas y los valores."
MSG_SIN_MEMORIA = (
    "No alcanzó la memoria para este paso con estos datos. Pruebe con menos columnas o filas, "
    "o suba TDS_MEMORIA_DUCKDB."
)
MSG_SIN_DISCO = (
    "No se pudo leer o escribir en el disco mientras se calculaba el paso. "
    "Revise el espacio libre y que los archivos no estén en uso."
)
MSG_CALCULO_FALLO = (
    "No se pudo calcular el resultado de este paso con los datos actuales. "
    "Pruebe quitar el paso o cambiar sus valores."
)
MSG_ORIGEN_FALLO = (
    "No se pudo leer el resultado de los datos abiertos. Pruebe abrir el archivo de nuevo."
)


def _mensaje_de_fallo(error: duckdb.Error, generico: str) -> str:
    """Frase para la persona usuaria según la causa (memoria o disco); nunca el texto de DuckDB."""
    if isinstance(error, duckdb.OutOfMemoryException):
        return MSG_SIN_MEMORIA
    if isinstance(error, duckdb.IOException):
        return MSG_SIN_DISCO
    return generico


@dataclasses.dataclass(frozen=True)
class _Registro:
    """Un paso aplicado: lo que se informa y lo que hace falta para consultarlo."""

    info: InfoPaso
    esquema: InfoDataset  # filas y columnas después del paso (lo que ven filas, perfil y gráfico)
    vista: str  # `paso_N`
    aux: str | None  # `aux_N`: el archivo que se unió o el resultado de una consulta SQL
    derecha: list[Columna] | None  # columnas del archivo que se unió
    sql: str | None = None  # SELECT que creó el resultado de una consulta SQL


class _Cortada(SinDataset):
    """La consulta o el paso se interrumpió porque cambió el archivo o se quitó un paso."""


def _columnas_recortadas(cursor: duckdb.DuckDBPyConnection, relacion: str, cantidad: int) -> str:
    """Las columnas de una página de `cantidad` filas, con los textos muy largos recortados. Solo
    cambia lo que se muestra: exportar y los pasos usan el texto completo. Las columnas que no son
    VARCHAR (listas, binarios) las recorta `para_mostrar`, para no cambiar cómo se escriben."""
    columnas = [
        (ident(str(f[0])), f[1] == "VARCHAR")
        for f in cursor.execute(f"DESCRIBE {ident(relacion)}").fetchall()
    ]
    textos = sum(es_texto for _, es_texto in columnas)
    tope = MAX_CARACTERES_PAGINA // max(textos * cantidad, 1)
    tope = min(max(tope, MIN_CARACTERES_VISTA), MAX_CARACTERES_VISTA)
    return ", ".join(
        f"CASE WHEN length({c}) > {tope} THEN left({c}, {tope}) || '{AVISO_RECORTE}' "
        f"ELSE {c} END AS {c}"
        if es_texto
        else c
        for c, es_texto in columnas
    )


class GestorDataset:
    """Mantiene el archivo abierto. Abrir otro cierra el anterior. Seguro entre hilos.

    Concurrencia: abrir, cerrar y agregar o quitar pasos son exclusivos (`_lock_abrir`). Cada
    consulta usa su propio cursor y no bloquea a las demás. Al abrir o cerrar, se interrumpen los
    cursores en curso, se espera a que terminen y recién entonces se cierra la conexión; las
    consultas cortadas responden `SinDataset`. Al deshacer un paso se interrumpen solo las
    consultas de ese paso y se borra su vista cuando terminan. `_estado` protege los campos y es
    una sección crítica muy corta.
    """

    def __init__(self, config: Config) -> None:
        self.config = config
        self._lock_abrir = threading.Lock()
        self._estado = threading.Condition()
        self._con: duckdb.DuckDBPyConnection | None = None
        self._info: InfoDataset | None = None
        # De dónde salieron los datos abiertos (para el script de Python del viaje).
        self._fuente: dominio_script.Fuente | None = None
        # Pedido con que se abrió el origen (para guardar la sesión, ADR 0006). None si se abrió
        # sin pedido (por ejemplo, desde las pruebas del servicio).
        self._origen: OrigenArchivo | OrigenBD | None = None
        self._generacion = 0  # cambia en cada apertura o cierre
        # Cada cursor en curso y el paso (0 = origen) que consulta.
        self._cursores: dict[duckdb.DuckDBPyConnection, int] = {}
        self._pasos: list[_Registro] = []
        # Mientras se espera a que terminen las consultas de los pasos que se van a quitar, los
        # pasos siguen en `_pasos` y este es el primero que se quita: los pedidos que los usan
        # reciben 409 («se está quitando») en vez de «no existe el paso».
        self._quitando: int | None = None
        # Paso que se está creando (agregar_paso lo tiene todo el tiempo), para que abrir y cerrar
        # puedan interrumpirlo sin esperar a que termine.
        self._corte_del_paso: Corte | None = None
        # El perfil de un paso no cambia mientras el paso exista: se calcula una vez (una sola
        # vez aunque lleguen varios pedidos juntos: los demás esperan el mismo resultado).
        # Se guarda por número de paso y se descarta al quitarlo.
        self._perfiles: dict[int, Perfil] = {}
        self._perfiles_futuros: dict[int, Future[Perfil]] = {}
        vaciar_temporal(config)
        base_archivo.limpiar_desechable(config)
        servicio_pasos.limpiar_union(config)
        servicio_pasos.limpiar_sql(config)
        servicio_exportar.limpiar_exportar(config)

    # --- abrir y cerrar ---------------------------------------------------------------------

    def abrir(
        self, ruta: Path, tabla: str | None, origen: OrigenArchivo | None = None
    ) -> InfoDataset:
        """Abre un archivo. `origen` es el pedido de la API (`archivo_id`), para guardar la sesión;
        se guarda con la hoja o tabla que realmente se abrió, no «la primera»."""

        def cargar_archivo(con: duckdb.DuckDBPyConnection) -> tuple[str | None, str | None]:
            return cargar.cargar(con, ruta, tabla, self.config), None

        formato = cargar.FORMATOS.get(ruta.suffix.lower())
        fuente = dominio_script.FuenteArchivo(str(ruta), formato, tabla) if formato else None

        def completar(info: InfoDataset) -> OrigenArchivo | None:
            if origen is None:
                return None
            return origen.model_copy(update={"tabla": info.tabla})

        return self._abrir(
            ruta.name, cargar_archivo, lambda m: cargar.no_se_pudo(ruta, m), fuente, completar
        )

    def abrir_bd(
        self,
        nombre: str,
        tabla: str,
        cargar_bd: Callable[[duckdb.DuckDBPyConnection], tuple[str | None, str | None]],
        fuente: dominio_script.FuenteBD | None = None,
        origen: OrigenBD | None = None,
    ) -> InfoDataset:
        """Abre una tabla de una base de datos. `cargar_bd(con)` crea `datos` y devuelve
        (nombre de la tabla, nota). `nombre` es el de la conexión y `tabla`, el que va en los
        mensajes de error. `fuente` es de dónde se leyó, para el script del viaje; `origen`, el
        pedido de la API, para guardar la sesión."""

        def sin_datos(motivo: str) -> ArchivoInvalido:
            return ArchivoInvalido(f"No se pudo leer la tabla «{tabla}»: {motivo}")

        return self._abrir(nombre, cargar_bd, sin_datos, fuente, lambda _info: origen)

    @contextlib.contextmanager
    def _exclusivo_cortando_el_paso(self, motivo: str = MSG_PASO_CORTADO) -> Iterator[None]:
        """`_lock_abrir` para abrir, cerrar, deshacer y quitar: mientras espera, corta el paso que
        se esté creando (un paso caro mantiene el candado hasta terminar). `motivo` es lo que
        verá quien pidió ese paso."""
        while not self._lock_abrir.acquire(timeout=INTERVALO_INTERRUPCION):
            with self._estado:
                construccion = self._corte_del_paso
            if construccion is not None:
                construccion.cancelar(motivo)
        try:
            yield
        finally:
            self._lock_abrir.release()

    def _abrir(
        self,
        nombre: str,
        cargar_datos: Callable[[duckdb.DuckDBPyConnection], tuple[str | None, str | None]],
        no_se_pudo: Callable[[str], ArchivoInvalido],
        fuente: dominio_script.Fuente | None = None,
        origen: Callable[[InfoDataset], OrigenArchivo | OrigenBD | None] = lambda _info: None,
    ) -> InfoDataset:
        with self._exclusivo_cortando_el_paso():
            self._cerrar()
            con = abrir_conexion(self.config)
            try:
                nombre_tabla, nota = cargar_datos(con)
                columnas = [
                    Columna(nombre=str(f[0]), tipo=tipo_contrato(str(f[1])))
                    for f in con.execute("DESCRIBE datos").fetchall()
                ]
                filas = int(con.execute("SELECT count(*) FROM datos").fetchall()[0][0])
                if not columnas:
                    raise no_se_pudo("no tiene columnas.")
                if filas == 0:
                    raise no_se_pudo("no tiene filas de datos.")
                bloquear(con)
            except BaseException:
                con.close()
                vaciar_temporal(self.config)
                raise
            info = InfoDataset(
                nombre=nombre, tabla=nombre_tabla, filas=filas, columnas=columnas, nota=nota
            )
            with self._estado:
                self._con, self._info, self._fuente = con, info, fuente
                self._origen = origen(info)
            return info

    def cerrar(self) -> None:
        """Cierra la conexión y vacía la carpeta temporal de DuckDB."""
        with self._exclusivo_cortando_el_paso():
            self._cerrar()

    def _cerrar(self) -> None:
        """Corta las consultas en curso, espera a que terminen y cierra. Requiere `_lock_abrir`."""
        with self._estado:
            con = self._con
            self._con = None
            self._info = None
            self._fuente = None
            self._origen = None
            self._pasos = []
            self._quitando = None
            self._perfiles.clear()
            self._perfiles_futuros.clear()
            self._generacion += 1
            terminaron = self._cortar_cursores(0)
        # Si alguna consulta no terminó a tiempo no se cierra a la fuerza ni se vacía la carpeta
        # temporal que todavía usa: la conexión se libera cuando su último cursor se cierre.
        if not terminaron:
            return
        if con is not None:
            con.close()
        vaciar_temporal(self.config)

    def _cortar_cursores(self, desde: int) -> bool:
        """Interrumpe los cursores que consultan el paso `desde` o uno posterior y espera a que
        terminen (hasta ESPERA_MAXIMA_CIERRE). Requiere `_estado` tomado. True si terminaron."""

        def quedan() -> bool:
            return any(paso >= desde for paso in self._cursores.values())

        limite = time.monotonic() + ESPERA_MAXIMA_CIERRE
        terminaron = not quedan()
        while not terminaron:
            for cursor, paso in list(self._cursores.items()):
                if paso >= desde:
                    with contextlib.suppress(duckdb.Error):
                        cursor.interrupt()
            restante = limite - time.monotonic()
            if restante <= 0:
                break
            terminaron = self._estado.wait_for(
                lambda: not quedan(), timeout=min(INTERVALO_INTERRUPCION, restante)
            )
        return terminaron

    # --- consultas --------------------------------------------------------------------------

    def _resolver(self, paso: int | None) -> tuple[int, InfoDataset, str]:
        """(número de paso, columnas y filas, relación) del paso pedido; None es el último.
        Requiere `_estado` tomado y un archivo abierto."""
        total = len(self._pasos)
        indice = total if paso is None else paso
        if indice > total:
            raise ParametroInvalido(
                f"No existe el paso {indice}: "
                + (
                    f"el viaje tiene {total} paso{'s' if total != 1 else ''}."
                    if total
                    else "todavía no hay pasos, solo el origen (paso 0)."
                )
            )
        if self._quitando is not None and indice >= self._quitando:
            raise SinDataset(MSG_QUITANDO)
        if indice == 0:
            assert self._info is not None
            return 0, self._info, "datos"
        registro = self._pasos[indice - 1]
        return indice, registro.esquema, registro.vista

    @contextlib.contextmanager
    def _consulta(
        self,
        paso: int | None = None,
        registro: _Registro | None = None,
        limitar: bool = True,
        escritor: duckdb.DuckDBPyConnection | None = None,
        cancelado: threading.Event | None = None,
    ) -> Iterator[tuple[duckdb.DuckDBPyConnection, InfoDataset, int, str]]:
        """Cursor propio del paso pedido (None: el último), registrado para poder interrumpirlo.

        Con `limitar`, la consulta se interrumpe a los `segundos_consulta` y responde un error de
        una frase (los pasos al crearse tienen su propio tiempo máximo y no lo usan).

        Entrega (cursor, columnas y filas del paso, generación, nombre de la relación). Si se pasa
        `registro`, el paso pedido tiene que seguir siendo ese: si se quitó y se agregó otro con el
        mismo número, no se entrega el resultado del paso nuevo como si fuera el viejo.

        `escritor` es la conexión que exporta las filas del cursor (`exportar`): se interrumpe junto
        con el cursor y tiene su propio tiempo máximo (`segundos_exportar`). Si otro hilo activa
        `cancelado` (la persona canceló el pedido o la descarga), se interrumpe y responde
        `Cancelada`.
        """
        with self._estado:
            if self._con is None or self._info is None:
                raise SinDataset()
            indice, info, relacion = self._resolver(paso)
            if registro is not None and (
                indice == 0 or indice > len(self._pasos) or self._pasos[indice - 1] is not registro
            ):
                raise _cortada(False)
            cursor = self._con.cursor()
            generacion = self._generacion
            self._cursores[cursor] = indice
            if escritor is not None:
                self._cursores[escritor] = indice
        corte = Corte()
        segundos = (
            self.config.segundos_consulta if escritor is None else self.config.segundos_exportar
        )
        try:
            with contextlib.ExitStack() as pila:
                if limitar:
                    pila.enter_context(corte.registrar(cursor))
                    if escritor is not None:
                        pila.enter_context(corte.registrar(escritor))
                    pila.enter_context(corte.vigilar(segundos, INTERVALO_INTERRUPCION, cancelado))
                yield cursor, info, generacion, relacion
            with self._estado:
                cambio = self._generacion != generacion
            if cambio:
                # Terminó después de que se cerró o se abrió otro archivo: no se entrega.
                raise _cortada()
        except duckdb.InterruptException:
            with self._estado:
                archivo_cambio = self._generacion != generacion
            if corte.cancelada and not corte.vencida and not archivo_cambio:
                raise Cancelada(
                    MSG_CONSULTA_CANCELADA if escritor is None else MSG_EXPORTACION_CANCELADA
                ) from None
            if corte.vencida and not archivo_cambio:
                que = "La consulta" if escritor is None else "La exportación"
                raise ParametroInvalido(
                    f"{que} tardó más de {segundos} segundo{'s' if segundos != 1 else ''} "
                    "y se canceló. Pruebe con un paso anterior o con menos filas."
                ) from None
            raise _cortada(archivo_cambio) from None
        except duckdb.Error as error:
            # Un paso (o el origen) puede fallar al calcularse, por ejemplo por un desborde: se
            # informa en una frase, sin el texto de DuckDB.
            generico = MSG_ORIGEN_FALLO if indice == 0 else MSG_CALCULO_FALLO
            raise ArchivoInvalido(_mensaje_de_fallo(error, generico)) from None
        finally:
            with self._estado:
                self._cursores.pop(cursor, None)
                if escritor is not None:
                    self._cursores.pop(escritor, None)
                self._estado.notify_all()
            cursor.close()

    def info(self) -> InfoDataset:
        with self._estado:
            if self._info is None:
                raise SinDataset()
            return self._info

    def filas(
        self,
        desde: int,
        cantidad: int,
        orden: str | None,
        direccion: Direccion,
        paso: int | None = None,
        cancelado: threading.Event | None = None,
    ) -> PaginaFilas:
        with self._consulta(paso, cancelado=cancelado) as (cursor, info, _, relacion):
            # Al ordenar por una columna, las demás columnas desempatan para que dos páginas nunca
            # repitan ni salteen filas.
            desempate = self._desempate(relacion, info)
            if orden is None:
                clausula = self._orden_por_defecto(relacion, info)
            else:
                if orden not in {c.nombre for c in info.columnas}:
                    raise ParametroInvalido(
                        f"No existe la columna «{orden}» en el archivo abierto."
                    )
                sentido = "DESC" if direccion == "desc" else "ASC"
                # Nulos al final en ambas direcciones.
                clausula = f"ORDER BY {ident(orden)} {sentido} NULLS LAST, {desempate}"
            resultado = cursor.execute(
                f"SELECT {_columnas_recortadas(cursor, relacion, cantidad)} FROM "
                f"(SELECT * FROM {ident(relacion)} {clausula} LIMIT ? OFFSET ?)",
                [cantidad, desde],
            )
            nombres = [str(d[0]) for d in resultado.description]
            filas = [
                {n: para_mostrar(v) for n, v in zip(nombres, fila, strict=True)}
                for fila in resultado.fetchall()
            ]
            return PaginaFilas(total=info.filas, filas=filas)

    @staticmethod
    def _desempate(relacion: str, info: InfoDataset) -> str:
        """`datos` tiene rowid; una vista no: sus filas se desempatan por todas las columnas."""
        if relacion == "datos":
            return "rowid ASC"
        return ", ".join(f"{ident(c.nombre)} ASC NULLS LAST" for c in info.columnas)

    def _orden_por_defecto(self, relacion: str, info: InfoDataset) -> str:
        """Cláusula ORDER BY de las filas sin orden elegido (tabla, exportación): el orden de la
        tabla; las agrupaciones llevan su propio ORDER BY y con una unión se ordena por todas las
        columnas (ver `_union_sin_orden`)."""
        if relacion == "datos":
            return "ORDER BY rowid ASC"
        if self._union_sin_orden(relacion):
            # Un hash join en paralelo devuelve las filas en un orden distinto cada vez: sin un
            # orden total, dos lecturas de la misma página no coincidirían.
            return f"ORDER BY {self._desempate(relacion, info)}"
        return ""

    def _orden_para_consulta(self, relacion: str) -> str:
        """ORDER BY con el que una consulta SQL recibe las filas: el que ve la persona. `datos` ya
        se recorre en su orden."""
        if relacion == "datos":
            return ""
        with self._estado:
            esquema = self._pasos[int(relacion.removeprefix("paso_")) - 1].esquema
        return self._orden_por_defecto(relacion, esquema)

    def _union_sin_orden(self, relacion: str) -> bool:
        """True si las filas de `relacion` (`paso_N`) vienen de una unión sin un paso SQL después:
        el paso SQL guarda una tabla, que ya tiene un orden estable (el de su ORDER BY)."""
        hasta = int(relacion.removeprefix("paso_"))
        with self._estado:
            for registro in reversed(self._pasos[:hasta]):
                if isinstance(registro.info.paso, PasoSQL):
                    return False
                if isinstance(registro.info.paso, PasoUnir):
                    return True
        return False

    def exportar(
        self,
        formato: FormatoExportacion,
        paso: int | None = None,
        cancelado: threading.Event | None = None,
    ) -> servicio_exportar.ArchivoExportado:
        """Escribe las filas del paso en un archivo temporal.

        Si otro hilo activa `cancelado` mientras se escribe, se corta y lanza `Cancelada`.

        Una exportación a la vez (`Ocupado`). El cupo sigue tomado después de devolver el archivo:
        quien lo envía llama a `terminar()` (borra la carpeta y libera el cupo); si no lo hace, un
        temporizador lo hace. Si falla, no queda ningún archivo y el cupo se libera.
        """
        # Antes de tomar el cupo o abrir nada: sin archivo o con un paso que no existe, falla aquí.
        with self._estado:
            if self._con is None or self._info is None:
                raise SinDataset()
            self._resolver(paso)
        servicio_exportar.tomar_cupo()
        try:
            salida = servicio_exportar.reservar_salida(self.config)
            try:
                escritor = servicio_exportar.abrir_escritor(self.config, salida, formato)
                try:
                    archivo = self._exportar(escritor, salida, formato, paso, cancelado)
                finally:
                    escritor.close()
            except BaseException:
                servicio_exportar.borrar_salida(salida)
                raise
        except BaseException:
            servicio_exportar.liberar_cupo()
            raise
        archivo.vigilar()
        return archivo

    def _exportar(
        self,
        escritor: duckdb.DuckDBPyConnection,
        salida: Path,
        formato: FormatoExportacion,
        paso: int | None,
        cancelado: threading.Event | None,
    ) -> servicio_exportar.ArchivoExportado:
        with self._consulta(paso, escritor=escritor, cancelado=cancelado) as (
            cursor,
            info,
            _,
            relacion,
        ):
            servicio_exportar.comprobar_filas(formato, info.filas)
            orden = self._orden_por_defecto(relacion, info)
            lector = cursor.sql(f"SELECT * FROM {ident(relacion)} {orden}").to_arrow_reader()
            try:
                ruta = servicio_exportar.escribir(escritor, lector, formato, salida)
            except duckdb.InterruptException:
                raise
            except (duckdb.Error, pyarrow.ArrowException) as error:
                mensaje = servicio_exportar.MSG_FALLO
                if isinstance(error, duckdb.Error):
                    mensaje = _mensaje_de_fallo(error, mensaje)
                raise ArchivoInvalido(mensaje) from None
            indice = int(relacion.removeprefix("paso_")) if relacion != "datos" else 0
            nombre = servicio_exportar.nombre_descarga(info.nombre, info.tabla, indice, formato)
            return servicio_exportar.ArchivoExportado(
                ruta=ruta,
                carpeta=salida,
                nombre=nombre,
                tipo=servicio_exportar.TIPOS[formato],
            )

    def perfil(self, paso: int | None = None, cancelado: threading.Event | None = None) -> Perfil:
        """Perfil de las columnas del paso, calculado una sola vez (queda en caché).

        Si `cancelado` se activa, el pedido corta su consulta y responde `Cancelada`; un perfil
        cortado no se guarda. Un pedido que esperaba el resultado de otro, cuyo dueño se canceló,
        no recibe esa cancelación: calcula el perfil él mismo.
        """
        while True:
            with self._estado:
                if self._info is None:
                    raise SinDataset()
                indice = self._resolver(paso)[0]
                registro = self._pasos[indice - 1] if indice > 0 else None
                perfil = self._perfiles.get(indice)
                if perfil is not None:
                    return perfil
                futuro = self._perfiles_futuros.get(indice)
                if futuro is None:
                    futuro = self._perfiles_futuros[indice] = Future()
                    calcular = True
                else:
                    calcular = False
            if calcular:
                return self._calcular_perfil(indice, registro, futuro, cancelado)
            try:
                return self._esperar_perfil(futuro, cancelado)
            except Cancelada:
                if cancelado is not None and cancelado.is_set():
                    raise
                # Se canceló el pedido que calculaba: el perfil no se guardó; se vuelve a intentar.

    @staticmethod
    def _esperar_perfil(futuro: "Future[Perfil]", cancelado: threading.Event | None) -> Perfil:
        """Espera el perfil que calcula otro pedido; con `cancelado` activo sale con `Cancelada`."""
        while True:
            if cancelado is not None and cancelado.is_set():
                raise Cancelada(MSG_CONSULTA_CANCELADA)
            try:
                return futuro.result(timeout=INTERVALO_INTERRUPCION)
            except FutureTimeoutError:
                # En Python 3.11 es el mismo `TimeoutError` que puede lanzar el cálculo: si el
                # futuro ya terminó, ese error es el resultado y se entrega (no se reintenta).
                if futuro.done():
                    raise
                continue

    def _calcular_perfil(
        self,
        indice: int,
        registro: _Registro | None,
        futuro: "Future[Perfil]",
        cancelado: threading.Event | None,
    ) -> Perfil:
        try:
            with self._consulta(indice, registro, cancelado=cancelado) as (
                cursor,
                info,
                generacion,
                relacion,
            ):
                perfil = perfilar(cursor, info, relacion)
        except BaseException as error:
            with self._estado:
                if self._perfiles_futuros.get(indice) is futuro:
                    del self._perfiles_futuros[indice]
            futuro.set_exception(error)
            raise
        with self._estado:
            # Si el paso se quitó mientras se calculaba, su futuro ya no está: no se guarda.
            if self._generacion == generacion and self._perfiles_futuros.get(indice) is futuro:
                self._perfiles[indice] = perfil
                del self._perfiles_futuros[indice]
        futuro.set_result(perfil)
        return perfil

    def grafico(
        self,
        tipo: TipoGrafico,
        x: str,
        y: str | None,
        agregacion: Agregacion,
        paso: int | None = None,
        cancelado: threading.Event | None = None,
    ) -> Grafico:
        with self._consulta(paso, cancelado=cancelado) as (cursor, info, _, relacion):
            return graficar(cursor, info, tipo, x, y, agregacion, relacion)

    # --- pasos del viaje --------------------------------------------------------------------

    def viaje(self) -> Viaje:
        """El origen y cada paso."""
        with self._estado:
            return self._viaje()

    def agregando_paso(self) -> bool:
        """True mientras se crea un paso, hasta que queda guardado o se descarta."""
        return self._corte_del_paso is not None

    def _viaje(self) -> Viaje:
        """Requiere `_estado` tomado."""
        if self._info is None:
            raise SinDataset()
        return Viaje(origen=self._info, pasos=[r.info for r in self._pasos])

    def receta(self) -> tuple[OrigenArchivo | OrigenBD, list[Paso]]:
        """Lo abierto y los pasos aplicados, para guardar la sesión (ADR 0006)."""
        with self._estado:
            if self._info is None:
                raise SinDataset()
            if self._origen is None:
                raise SinDataset(
                    "No se puede guardar esta sesión: vuelva a abrir el archivo o la tabla."
                )
            return self._origen, [r.info.paso for r in self._pasos]

    def apertura(self) -> tuple[int, OrigenArchivo | OrigenBD | None]:
        """(generación, origen) de lo abierto, leídos juntos: la generación cambia en cada
        apertura o cierre y permite comprobar que lo abierto sigue siendo lo mismo."""
        with self._estado:
            return self._generacion, self._origen

    def agregar_paso(
        self,
        paso: Paso,
        generacion: int | None = None,
        cancelado: threading.Event | None = None,
    ) -> Viaje:
        """Agrega un paso al final: crea la vista `paso_N` sobre la anterior y la valida.

        Con `generacion` (de `apertura()`), solo lo agrega si lo abierto sigue siendo eso: así
        reabrir una sesión no aplica sus pasos a otra cosa que se abrió entretanto. Si `cancelado`
        se activa antes de guardarlo, el paso se corta y no queda.
        """
        with self._lock_abrir:
            with self._estado:
                con, origen = self._con, self._info
                registros = list(self._pasos)
                otra = generacion is not None and generacion != self._generacion
            if otra:
                raise SinDataset(MSG_OTRA_APERTURA)
            if con is None or origen is None:
                raise SinDataset()
            if len(registros) >= MAX_PASOS:
                raise ParametroInvalido(
                    f"Se alcanzó el máximo de {MAX_PASOS} pasos. Quite alguno para agregar otro."
                )
            n = len(registros) + 1
            anterior = registros[-1].esquema if registros else origen
            relacion_anterior = registros[-1].vista if registros else "datos"
            vista = f"paso_{n}"
            aux = f"aux_{n}" if isinstance(paso, PasoUnir | PasoSQL) else None
            construccion = Corte()
            with self._estado:
                self._corte_del_paso = construccion
            try:
                with construccion.vigilar(
                    self.config.segundos_paso, INTERVALO_INTERRUPCION, cancelado
                ):
                    registro = self._crear_paso(
                        con, paso, n, anterior, relacion_anterior, vista, aux, construccion
                    )
                if cancelado is not None and cancelado.is_set():
                    raise Cancelada(MSG_PASO_CANCELADO)
            except BaseException as error:
                self._borrar_relaciones(con, vista, aux)
                if cancelado is not None and cancelado.is_set():
                    raise Cancelada(MSG_PASO_CANCELADO) from None
                self._traducir_fallo(error, construccion)
                raise
            else:
                with self._estado:
                    self._pasos.append(registro)
                    return self._viaje()
            finally:
                with self._estado:
                    self._corte_del_paso = None

    def _traducir_fallo(self, error: BaseException, construccion: Corte) -> None:
        """Convierte lo que salió mal al crear un paso en un error de una frase. Si no hay nada
        que traducir, no lanza nada y quien llama relanza el original.

        Un paso cortado por abrir, cerrar o quitar se informa como cortado. El tiempo agotado solo
        se informa si el error es la interrupción: cualquier otro error (memoria, disco, datos)
        conserva su propia frase aunque el tiempo ya hubiera vencido.
        """
        if construccion.cancelada:
            raise SinDataset(construccion.motivo or MSG_PASO_CORTADO) from None
        interrumpido = isinstance(error, duckdb.InterruptException | CorteSolicitado | _Cortada)
        if construccion.vencida and interrumpido:
            segundos = self.config.segundos_paso
            plural = "s" if segundos != 1 else ""
            raise ParametroInvalido(
                f"El paso tardó más de {segundos} segundo{plural} y se canceló. "
                "Revise las columnas y los valores, o pruebe con menos filas."
            ) from None
        if isinstance(error, duckdb.Error):
            raise ParametroInvalido(_mensaje_de_fallo(error, MSG_PASO_FALLO)) from None

    def _crear_paso(
        self,
        con: duckdb.DuckDBPyConnection,
        paso: Paso,
        n: int,
        anterior: InfoDataset,
        relacion_anterior: str,
        vista: str,
        aux: str | None,
        construccion: Corte,
    ) -> _Registro:
        derecha = None
        sql = None
        if isinstance(paso, PasoUnir):
            assert aux is not None
            ruta = archivos.resolver(self.config, paso.archivo_id)
            columnas_derecha = servicio_pasos.copiar_archivo(
                self.config, con, ruta, paso, anterior.columnas, aux, construccion
            )
            derecha = (aux, columnas_derecha)
        if not isinstance(paso, PasoSQL):
            sql = dominio_pasos.sql_de(paso, relacion_anterior, anterior.columnas, derecha)
        # Columnas de todo lo que puede leer una consulta SQL: el origen y los pasos anteriores.
        with self._estado:
            assert self._info is not None
            esquemas = [self._info, *(r.esquema for r in self._pasos)]
        leibles = frozenset(c.nombre for e in esquemas for c in e.columnas)
        with (
            self._consulta(0, limitar=False) as (cursor, _, _, _),
            construccion.registrar(cursor),
        ):
            if isinstance(paso, PasoSQL):
                assert aux is not None
                sql = servicio_pasos.crear_sql(
                    self.config,
                    cursor,
                    paso,
                    n,
                    relacion_anterior,
                    leibles,
                    aux,
                    vista,
                    self._orden_para_consulta,
                    construccion,
                )
            else:
                assert sql is not None
                if isinstance(paso, PasoUnir):
                    servicio_pasos.comprobar_union(cursor, sql, self.config.max_filas_union)
                cursor.execute(f"CREATE VIEW {ident(vista)} AS {sql}")
            columnas = servicio_pasos.describir(cursor, vista)
            filas = servicio_pasos.contar(cursor, vista)
            nota = None
            if isinstance(paso, PasoCambiarTipo):
                nota = self._nota_conversion(cursor, paso, relacion_anterior, anterior.columnas)
        if nota is None and filas == 0:
            nota = "Este paso no deja ninguna fila."
        antes = {c.nombre for c in anterior.columnas}
        despues = {c.nombre for c in columnas}
        info = InfoPaso(
            indice=n,
            paso=paso,
            descripcion=dominio_pasos.descripcion(paso),
            filas_antes=anterior.filas,
            filas_despues=filas,
            columnas=columnas,
            columnas_agregadas=[c.nombre for c in columnas if c.nombre not in antes],
            columnas_quitadas=[c.nombre for c in anterior.columnas if c.nombre not in despues],
            nota=nota,
        )
        esquema = InfoDataset(
            nombre=anterior.nombre, tabla=anterior.tabla, filas=filas, columnas=columnas, nota=None
        )
        return _Registro(
            info=info,
            esquema=esquema,
            vista=vista,
            aux=aux,
            derecha=derecha[1] if derecha is not None else None,
            sql=sql if isinstance(paso, PasoSQL) else None,
        )

    @staticmethod
    def _nota_conversion(
        cursor: duckdb.DuckDBPyConnection,
        paso: PasoCambiarTipo,
        relacion: str,
        columnas: list[Columna],
    ) -> str | None:
        sql = dominio_pasos.sql_no_convertidos(paso, relacion, columnas)
        perdidos = int(cursor.execute(sql).fetchall()[0][0])
        if perdidos == 0:
            return None
        if perdidos == 1:
            return "1 valor no se pudo convertir y quedó vacío."
        return f"{miles(perdidos)} valores no se pudieron convertir y quedaron vacíos."

    @staticmethod
    def _borrar_relaciones(con: duckdb.DuckDBPyConnection, vista: str, aux: str | None) -> None:
        with contextlib.suppress(duckdb.Error):
            con.execute(f"DROP VIEW IF EXISTS {ident(vista)}")
        if aux is not None:
            with contextlib.suppress(duckdb.Error):
                con.execute(f"DROP TABLE IF EXISTS {ident(aux)}")

    def script(self, paso: int | None = None) -> ScriptPython:
        """Script de Python con DuckDB que repite el viaje hasta el paso elegido (None: el último).

        Usa el mismo SQL que creó cada vista (`dominio.pasos.sql_de`). No consulta los datos.
        """
        with self._estado:
            if self._info is None or self._fuente is None:
                raise SinDataset()
            hasta = self._resolver(paso)[0]
            origen, fuente, registros = self._info, self._fuente, self._pasos[:hasta]
        # Fuera del candado: decidir si un `.db` es SQLite o DuckDB lee el archivo.
        pasos = [self._paso_de_script(r) for r in registros]
        if isinstance(fuente, dominio_script.FuenteArchivo):
            fuente = self._ruta_relativa(self._fuente_real(fuente))
        return dominio_script.generar(origen, fuente, pasos, hasta)

    def _paso_de_script(self, registro: _Registro) -> dominio_script.PasoDeScript:
        union = None
        if isinstance(registro.info.paso, PasoUnir):
            ruta = archivos.resolver(self.config, registro.info.paso.archivo_id)
            formato = cargar.formato_de(ruta)
            union = self._ruta_relativa(
                self._fuente_real(
                    dominio_script.FuenteArchivo(str(ruta), formato, registro.info.paso.tabla)
                )
            )
        return dominio_script.PasoDeScript(
            info=registro.info, union=union, columnas_derecha=registro.derecha, sql=registro.sql
        )

    @staticmethod
    def _fuente_real(fuente: dominio_script.FuenteArchivo) -> dominio_script.FuenteArchivo:
        """Un `.db` es SQLite o DuckDB según su cabecera."""
        if fuente.formato in ("sqlite", "duckdb"):
            real = base_archivo.tipo_de_base(Path(fuente.ruta), fuente.formato)
            return dataclasses.replace(fuente, formato=real)
        return fuente

    def _ruta_relativa(self, fuente: dominio_script.FuenteArchivo) -> dominio_script.FuenteArchivo:
        """La ruta del archivo para el script: `<carpeta permitida>/<ruta dentro de ella>`.

        No lleva el usuario ni las carpetas del equipo. Fuera de las carpetas permitidas, solo el
        nombre del archivo (ejecutar el script desde la carpeta que lo contiene).
        """
        ruta = Path(fuente.ruta)
        for carpeta in self.config.carpetas:
            raiz = carpeta.resolve()
            if ruta.is_relative_to(raiz):
                # Una carpeta en la raíz de una unidad («D:\\») no tiene nombre: se usa «datos».
                relativa = f"{raiz.name or 'datos'}/{ruta.relative_to(raiz).as_posix()}"
                return dataclasses.replace(fuente, ruta=relativa)
        return dataclasses.replace(fuente, ruta=ruta.name)

    def deshacer_paso(self) -> Viaje:
        """Quita el último paso: corta sus consultas en curso y borra su vista."""
        with self._exclusivo_cortando_el_paso(MSG_PASO_CORTADO_AL_QUITAR):
            return self._quitar_desde(solo_ultimo=True)

    def quitar_pasos(self) -> Viaje:
        """Quita todos los pasos; queda el origen."""
        with self._exclusivo_cortando_el_paso(MSG_PASO_CORTADO_AL_QUITAR):
            return self._quitar_desde(solo_ultimo=False)

    def _quitar_desde(self, solo_ultimo: bool) -> Viaje:
        """Requiere `_lock_abrir`. Quita el último paso, o todos."""
        with self._estado:
            if self._con is None or self._info is None:
                raise SinDataset()
            if not self._pasos:
                if solo_ultimo:
                    raise ParametroInvalido("No hay pasos que deshacer.")
                return self._viaje()
            primero = len(self._pasos) if solo_ultimo else 1
            quitados = self._pasos[primero - 1 :]
            con = self._con
            # Los pasos siguen en `_pasos` mientras las consultas en curso se cortan: los pedidos
            # que los usan reciben 409 (`_quitando`). Si alguna no terminó a tiempo, no se borra
            # nada y se avisa. Si terminaron, recién entonces salen los pasos y se borran sus
            # vistas.
            self._quitando = primero
            terminaron = self._cortar_cursores(primero)
            self._quitando = None
            if not terminaron:
                raise SinDataset(MSG_QUITAR_FALLO)
            del self._pasos[primero - 1 :]
            for indice in range(primero, primero + len(quitados)):
                self._perfiles.pop(indice, None)
                self._perfiles_futuros.pop(indice, None)
        for registro in reversed(quitados):
            self._borrar_relaciones(con, registro.vista, registro.aux)
        with self._estado:
            return self._viaje()


def _cortada(archivo_cambio: bool = True) -> SinDataset:
    if archivo_cambio:
        return _Cortada(
            "El archivo se cerró o se abrió otro mientras se calculaba. Vuelva a intentarlo."
        )
    return _Cortada("Se quitó un paso mientras se calculaba. Vuelva a intentarlo.")

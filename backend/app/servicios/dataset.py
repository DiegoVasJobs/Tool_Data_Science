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
from pathlib import Path

import duckdb

from app.conectores import archivos, base_archivo, cargar
from app.config import Config
from app.dominio import pasos as dominio_pasos
from app.errores import ArchivoInvalido, ParametroInvalido, SinDataset
from app.esquemas import (
    MAX_PASOS,
    Agregacion,
    Columna,
    Direccion,
    Grafico,
    InfoDataset,
    InfoPaso,
    PaginaFilas,
    Paso,
    PasoCambiarTipo,
    PasoUnir,
    Perfil,
    TipoGrafico,
    Viaje,
)
from app.motor.conexion import (
    abrir_conexion,
    bloquear,
    ident,
    normalizar,
    tipo_contrato,
    vaciar_temporal,
)
from app.servicios import pasos as servicio_pasos
from app.servicios.formato import miles
from app.servicios.grafico import graficar
from app.servicios.perfil import perfilar

ESPERA_MAXIMA_CIERRE = 30.0  # segundos que se espera a que las consultas cortadas terminen
# Cada cuánto se repite la interrupción: un cursor registrado puede no haber empezado todavía su
# consulta cuando llega la primera, y en ese caso DuckDB la ignora.
INTERVALO_INTERRUPCION = 0.2
MSG_PASO_FALLO = "No se pudo aplicar el paso con estos datos. Revise las columnas y los valores."
MSG_CALCULO_FALLO = (
    "No se pudo calcular el resultado de este paso con los datos actuales. "
    "Pruebe quitar el paso o cambiar sus valores."
)


@dataclasses.dataclass(frozen=True)
class _Registro:
    """Un paso aplicado: lo que se informa y lo que hace falta para consultarlo."""

    info: InfoPaso
    esquema: InfoDataset  # filas y columnas después del paso (lo que ven filas, perfil y gráfico)
    vista: str  # `paso_N`
    aux: str | None  # `aux_N`: tabla con el archivo que se unió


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
        self._generacion = 0  # cambia en cada apertura o cierre
        # Cada cursor en curso y el paso (0 = origen) que consulta.
        self._cursores: dict[duckdb.DuckDBPyConnection, int] = {}
        self._pasos: list[_Registro] = []
        # El perfil de un paso no cambia mientras el paso exista: se calcula una vez (una sola
        # vez aunque lleguen varios pedidos juntos: los demás esperan el mismo resultado).
        # Se guarda por número de paso y se descarta al quitarlo.
        self._perfiles: dict[int, Perfil] = {}
        self._perfiles_futuros: dict[int, Future[Perfil]] = {}
        vaciar_temporal(config)
        base_archivo.limpiar_desechable(config)
        servicio_pasos.limpiar_union(config)

    # --- abrir y cerrar ---------------------------------------------------------------------

    def abrir(self, ruta: Path, tabla: str | None) -> InfoDataset:
        def cargar_archivo(con: duckdb.DuckDBPyConnection) -> tuple[str | None, str | None]:
            return cargar.cargar(con, ruta, tabla, self.config), None

        return self._abrir(ruta.name, cargar_archivo, lambda m: cargar.no_se_pudo(ruta, m))

    def abrir_bd(
        self,
        nombre: str,
        tabla: str,
        cargar_bd: Callable[[duckdb.DuckDBPyConnection], tuple[str | None, str | None]],
    ) -> InfoDataset:
        """Abre una tabla de una base de datos. `cargar_bd(con)` crea `datos` y devuelve
        (nombre de la tabla, nota). `nombre` es el de la conexión y `tabla`, el que va en los
        mensajes de error."""

        def sin_datos(motivo: str) -> ArchivoInvalido:
            return ArchivoInvalido(f"No se pudo leer la tabla «{tabla}»: {motivo}")

        return self._abrir(nombre, cargar_bd, sin_datos)

    def _abrir(
        self,
        nombre: str,
        cargar_datos: Callable[[duckdb.DuckDBPyConnection], tuple[str | None, str | None]],
        no_se_pudo: Callable[[str], ArchivoInvalido],
    ) -> InfoDataset:
        with self._lock_abrir:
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
                self._con, self._info = con, info
            return info

    def cerrar(self) -> None:
        """Cierra la conexión y vacía la carpeta temporal de DuckDB."""
        with self._lock_abrir:
            self._cerrar()

    def _cerrar(self) -> None:
        """Corta las consultas en curso, espera a que terminen y cierra. Requiere `_lock_abrir`."""
        with self._estado:
            con = self._con
            self._con = None
            self._info = None
            self._pasos = []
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
        if indice == 0:
            assert self._info is not None
            return 0, self._info, "datos"
        registro = self._pasos[indice - 1]
        return indice, registro.esquema, registro.vista

    @contextlib.contextmanager
    def _consulta(
        self, paso: int | None = None
    ) -> Iterator[tuple[duckdb.DuckDBPyConnection, InfoDataset, int, str]]:
        """Cursor propio del paso pedido (None: el último), registrado para poder interrumpirlo.

        Entrega (cursor, columnas y filas del paso, generación, nombre de la relación).
        """
        with self._estado:
            if self._con is None or self._info is None:
                raise SinDataset()
            indice, info, relacion = self._resolver(paso)
            cursor = self._con.cursor()
            generacion = self._generacion
            self._cursores[cursor] = indice
        try:
            yield cursor, info, generacion, relacion
            with self._estado:
                cambio = self._generacion != generacion
            if cambio:
                # Terminó después de que se cerró o se abrió otro archivo: no se entrega.
                raise _cortada()
        except duckdb.InterruptException:
            with self._estado:
                archivo_cambio = self._generacion != generacion
            raise _cortada(archivo_cambio) from None
        except duckdb.Error:
            if indice == 0:
                raise
            # Un paso puede fallar al calcularse (por ejemplo, un desborde): sin texto de DuckDB.
            raise ArchivoInvalido(MSG_CALCULO_FALLO) from None
        finally:
            with self._estado:
                self._cursores.pop(cursor, None)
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
    ) -> PaginaFilas:
        with self._consulta(paso) as (cursor, info, _, relacion):
            # `datos` tiene rowid; una vista no: sus filas salen en el orden de la tabla (las
            # agrupaciones llevan su propio ORDER BY) y, al ordenar por una columna, las demás
            # columnas desempatan para que dos páginas nunca repitan ni salteen filas.
            if relacion == "datos":
                desempate = "rowid ASC"
            else:
                desempate = ", ".join(f"{ident(c.nombre)} ASC NULLS LAST" for c in info.columnas)
            if orden is None:
                clausula = "ORDER BY rowid ASC" if relacion == "datos" else ""
            else:
                if orden not in {c.nombre for c in info.columnas}:
                    raise ParametroInvalido(
                        f"No existe la columna «{orden}» en el archivo abierto."
                    )
                sentido = "DESC" if direccion == "desc" else "ASC"
                # Nulos al final en ambas direcciones.
                clausula = f"ORDER BY {ident(orden)} {sentido} NULLS LAST, {desempate}"
            resultado = cursor.execute(
                f"SELECT * FROM {ident(relacion)} {clausula} LIMIT ? OFFSET ?",
                [cantidad, desde],
            )
            nombres = [str(d[0]) for d in resultado.description]
            filas = [
                {n: normalizar(v) for n, v in zip(nombres, fila, strict=True)}
                for fila in resultado.fetchall()
            ]
            return PaginaFilas(total=info.filas, filas=filas)

    def perfil(self, paso: int | None = None) -> Perfil:
        with self._estado:
            if self._info is None:
                raise SinDataset()
            indice = self._resolver(paso)[0]
            perfil = self._perfiles.get(indice)
            if perfil is not None:
                return perfil
            futuro = self._perfiles_futuros.get(indice)
            if futuro is None:
                futuro = self._perfiles_futuros[indice] = Future()
                calcular = True
            else:
                calcular = False
        if not calcular:
            return futuro.result()
        try:
            with self._consulta(indice) as (cursor, info, generacion, relacion):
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
    ) -> Grafico:
        with self._consulta(paso) as (cursor, info, _, relacion):
            return graficar(cursor, info, tipo, x, y, agregacion, relacion)

    # --- pasos del viaje --------------------------------------------------------------------

    def viaje(self) -> Viaje:
        """El origen y cada paso."""
        with self._estado:
            return self._viaje()

    def _viaje(self) -> Viaje:
        """Requiere `_estado` tomado."""
        if self._info is None:
            raise SinDataset()
        return Viaje(origen=self._info, pasos=[r.info for r in self._pasos])

    def agregar_paso(self, paso: Paso) -> Viaje:
        """Agrega un paso al final: crea la vista `paso_N` sobre la anterior y la valida."""
        with self._lock_abrir:
            with self._estado:
                con, origen = self._con, self._info
                registros = list(self._pasos)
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
            aux = f"aux_{n}" if isinstance(paso, PasoUnir) else None
            try:
                registro = self._crear_paso(con, paso, n, anterior, relacion_anterior, vista, aux)
            except BaseException as error:
                self._borrar_relaciones(con, vista, aux)
                if isinstance(error, duckdb.Error):
                    raise ParametroInvalido(MSG_PASO_FALLO) from None
                raise
            with self._estado:
                self._pasos.append(registro)
                return self._viaje()

    def _crear_paso(
        self,
        con: duckdb.DuckDBPyConnection,
        paso: Paso,
        n: int,
        anterior: InfoDataset,
        relacion_anterior: str,
        vista: str,
        aux: str | None,
    ) -> _Registro:
        derecha = None
        if isinstance(paso, PasoUnir):
            assert aux is not None
            ruta = archivos.resolver(self.config, paso.archivo_id)
            columnas_derecha = servicio_pasos.copiar_archivo(
                self.config, con, ruta, paso, anterior.columnas, aux
            )
            derecha = (aux, columnas_derecha)
        sql = dominio_pasos.sql_de(paso, relacion_anterior, anterior.columnas, derecha)
        with self._consulta(0) as (cursor, _, _, _):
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
        return _Registro(info=info, esquema=esquema, vista=vista, aux=aux)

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

    def deshacer_paso(self) -> Viaje:
        """Quita el último paso: corta sus consultas en curso y borra su vista."""
        with self._lock_abrir:
            return self._quitar_desde(solo_ultimo=True)

    def quitar_pasos(self) -> Viaje:
        """Quita todos los pasos; queda el origen."""
        with self._lock_abrir:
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
            del self._pasos[primero - 1 :]
            for indice in range(primero, primero + len(quitados)):
                self._perfiles.pop(indice, None)
                self._perfiles_futuros.pop(indice, None)
            con = self._con
            # Los pedidos nuevos ya no ven estos pasos. Los que están en curso se cortan y
            # responden 409; la vista se borra recién cuando terminaron.
            self._cortar_cursores(primero)
        for registro in reversed(quitados):
            self._borrar_relaciones(con, registro.vista, registro.aux)
        with self._estado:
            return self._viaje()


def _cortada(archivo_cambio: bool = True) -> SinDataset:
    if archivo_cambio:
        return SinDataset(
            "El archivo se cerró o se abrió otro mientras se calculaba. Vuelva a intentarlo."
        )
    return SinDataset("Se quitó un paso mientras se calculaba. Vuelva a intentarlo.")

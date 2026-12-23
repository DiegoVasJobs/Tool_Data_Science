import { useCallback, useEffect, useId, useMemo, useRef, useState, type MouseEvent } from 'react'
import { api, ErrorApi, MENSAJE_SIN_CONEXION } from './api/cliente.ts'
import type { Archivo, Conexion, InfoArchivo, Paso, Sesion, TablaBD } from './api/tipos.ts'
import { DescargarDatos } from './componentes/DescargarDatos.tsx'
import { Cargando, MensajeError, Vacio } from './componentes/Estado.tsx'
import { PanelArchivos } from './componentes/PanelArchivos.tsx'
import { GuardarSesion } from './componentes/GuardarSesion.tsx'
import { PanelBasesDatos } from './componentes/PanelBasesDatos.tsx'
import { PanelSesiones } from './componentes/PanelSesiones.tsx'
import { Pestanas } from './componentes/Pestanas.tsx'
import { RegionViva } from './componentes/RegionViva.tsx'
import { AnunciosContexto } from './hooks/useAnunciar.ts'
import { useCarga } from './hooks/useCarga.ts'
import { useViaje } from './hooks/useViaje.ts'
import { anunciar, escribirAnuncio } from './lib/anuncios.ts'
import { cuerpoAbrirBD, type ModoCarga } from './lib/conexion.ts'
import { etiquetaTabla, formatearEntero } from './lib/formato.ts'
import { origenDeSesion, resumenPasosAplicados, type Origen } from './lib/sesiones.ts'
import { encabezadoPaso, formaDelPaso } from './lib/viaje.ts'

interface Abierto {
  /** Cambia con cada apertura, para reiniciar las vistas aunque se abra el mismo archivo. */
  numero: number
  origen: Origen
  info: InfoArchivo
  /** Aviso al reabrir una sesión: un paso no se pudo aplicar. */
  aviso: string | null
}

/** Lo que devuelve cada forma de abrir: lo abierto, su origen real y, con sesiones, el aviso de pasos. */
interface Resultado {
  info: InfoArchivo
  origen: Origen
  aviso?: string | null
  /** Frase de pasos aplicados que se agrega al anuncio. */
  pasos?: string | null
}

const TITULO_BASE = 'Tool Data Science'

type Apertura =
  | { estado: 'libre' }
  | { estado: 'abriendo'; nombre: string; texto: string }
  | { estado: 'error'; error: ErrorApi }

function App() {
  const archivos = useCarga('archivos', (senal) => api.archivos(senal))
  const conexiones = useCarga('conexiones', (senal) => api.conexiones(senal))
  const sesiones = useCarga('sesiones', (senal) => api.sesiones(senal))
  const [abierto, setAbierto] = useState<Abierto | null>(null)
  const [apertura, setApertura] = useState<Apertura>({ estado: 'libre' })
  // En celular cada panel se pliega por separado; al abrir algo se pliegan los dos.
  const [archivosPlegado, setArchivosPlegado] = useState(false)
  const [basesPlegado, setBasesPlegado] = useState(false)
  const [sesionesPlegado, setSesionesPlegado] = useState(false)
  const titulo = useRef<HTMLHeadingElement>(null)
  const idTitulo = useId()
  const numeroAbierto = abierto?.numero

  // Paso elegido de los pasos del archivo abierto. Sin elección (o tras agregar, deshacer o quitar
  // pasos) se muestra el último; con el archivo recién abierto no hay pasos y se muestra el origen.
  const [eleccion, setEleccion] = useState<{ numero: number; indice: number } | null>(null)
  // Tras agregar, deshacer o quitar pasos se vuelve a mostrar el último, en el mismo cambio que guarda el viaje.
  const viajeActual = useViaje(numeroAbierto, () => setEleccion(null))
  const viaje = viajeActual.viaje
  const totalPasos = viaje?.pasos.length ?? 0
  const indicePaso =
    eleccion !== null && eleccion.numero === numeroAbierto && eleccion.indice <= totalPasos ? eleccion.indice : totalPasos
  // Sin los pasos cargados no se envía `paso`: el servidor usa el último, que es el origen.
  const paso = viaje === null ? undefined : indicePaso
  const infoOrigen = abierto?.info
  const infoPaso = useMemo(() => {
    if (!infoOrigen) return null
    const forma = formaDelPaso(viaje, infoOrigen, indicePaso)
    return { ...infoOrigen, filas: forma.filas, columnas: forma.columnas }
  }, [viaje, infoOrigen, indicePaso])

  // Estable entre renders: el diagrama no rehace sus nodos cada vez que App se vuelve a dibujar.
  const elegirPaso = useCallback(
    (indice: number) => {
      if (numeroAbierto !== undefined) setEleccion({ numero: numeroAbierto, indice })
    },
    [numeroAbierto],
  )

  // Al terminar de abrir, el foco pasa al encabezado del archivo (el botón pulsado ya no es el contexto).
  useEffect(() => {
    if (numeroAbierto !== undefined) titulo.current?.focus()
  }, [numeroAbierto])

  const nombreAbierto = abierto?.info.nombre
  useEffect(() => {
    document.title = nombreAbierto ? `${nombreAbierto} — ${TITULO_BASE}` : TITULO_BASE
  }, [nombreAbierto])

  /** Flujo común de apertura: estado "abriendo", anuncio, y al terminar panel plegado y foco en el encabezado. */
  async function abrirOrigen(nombre: string, texto: string, pedir: () => Promise<Resultado>) {
    setApertura({ estado: 'abriendo', nombre, texto })
    escribirAnuncio(`Abriendo ${nombre}…`)
    try {
      const { info, origen, aviso = null, pasos = null } = await pedir()
      setAbierto((previo) => ({ numero: (previo?.numero ?? 0) + 1, origen, info, aviso }))
      setApertura({ estado: 'libre' })
      const tipoTabla = origen.tipo === 'bd' ? 'tabla' : (etiquetaTabla(origen.formato) ?? 'hoja').toLowerCase()
      const detalle = info.tabla !== null ? ` (${tipoTabla} ${info.tabla})` : ''
      escribirAnuncio(
        `Se abrió ${info.nombre}${detalle}: ${formatearEntero(info.filas)} filas${info.nota ? `. ${info.nota}` : ''}${pasos ? `. ${pasos}` : ''}${aviso ? `. ${aviso}` : ''}`,
      )
      setArchivosPlegado(true)
      setBasesPlegado(true)
      setSesionesPlegado(true)
    } catch (e) {
      // El servidor cierra el archivo anterior antes de abrir el nuevo: sus vistas ya no responderían.
      setAbierto(null)
      // El error visible tiene role="alert" y se anuncia solo; aquí se vacía la región viva.
      escribirAnuncio('')
      setApertura({ estado: 'error', error: e instanceof ErrorApi ? e : new ErrorApi(MENSAJE_SIN_CONEXION, 0) })
    }
  }

  function abrir(archivo: Archivo, tabla?: string) {
    void abrirOrigen(
      archivo.nombre,
      'Abriendo archivo…',
      async () => ({
        info: await api.abrir({ archivo_id: archivo.id, tabla }),
        origen: { tipo: 'archivo', archivoId: archivo.id, formato: archivo.formato },
      }),
    )
  }

  function abrirBD(conexion: Conexion, tabla: TablaBD, modo: ModoCarga, filas?: number) {
    void abrirOrigen(
      `${tabla.esquema}.${tabla.nombre}`,
      'Abriendo tabla… Las tablas grandes pueden tardar.',
      async () => ({
        info: await api.abrirBD(cuerpoAbrirBD(conexion.id, tabla, modo, filas)),
        origen: { tipo: 'bd', conexionId: conexion.id },
      }),
    )
  }

  function abrirSesion(sesion: Sesion) {
    void abrirOrigen(sesion.nombre, 'Abriendo sesión… Se vuelven a aplicar sus pasos y puede tardar.', async () => {
      // La respuesta trae el origen real (archivo o base): el resto de la pantalla lo necesita.
      const abierta = await api.abrirSesion(sesion.id)
      // El servidor quita la marca «importada» al abrirla por primera vez.
      sesiones.recargar()
      return {
        info: abierta.info,
        origen: origenDeSesion(abierta.origen, archivos.datos ?? []),
        aviso: abierta.aviso,
        // Con aviso, el aviso ya dice cuántos pasos se aplicaron.
        pasos: abierta.aviso ? null : resumenPasosAplicados(abierta.aplicados, abierta.total),
      }
    })
  }

  // El enlace «Ir al contenido» mueve el foco al contenido principal (un ancla sola no siempre lo hace).
  function saltarAlContenido(evento: MouseEvent<HTMLAnchorElement>) {
    evento.preventDefault()
    document.getElementById('contenido')?.focus()
  }

  const abriendo = apertura.estado === 'abriendo'
  // El panel de bases y el texto inicial se muestran cuando llegaron las dos listas: si aparecieran
  // antes, la lista que llega después los movería de lugar (CLS).
  const listasCargadas =
    (archivos.datos !== null || archivos.error !== null) &&
    (conexiones.datos !== null || conexiones.error !== null) &&
    (sesiones.datos !== null || sesiones.error !== null)

  return (
    <AnunciosContexto.Provider value={anunciar}>
      <div className="aplicacion">
        <a className="enlace-saltar" href="#contenido" onClick={saltarAlContenido}>
          Ir al contenido
        </a>
        <RegionViva />
        <header className="encabezado">
          <h1>Tool Data Science</h1>
          <p>Todo se procesa en este equipo</p>
        </header>
        <div className="cuerpo">
          <aside className="lateral">
            <PanelArchivos
              archivos={archivos.datos}
              cargando={archivos.cargando}
              error={archivos.error}
              abriendo={abriendo}
              abiertoId={abierto?.origen.tipo === 'archivo' ? abierto.origen.archivoId : null}
              abiertaHoja={abierto?.origen.tipo === 'archivo' ? abierto.info.tabla : null}
              plegado={archivosPlegado}
              alActualizar={archivos.recargar}
              alAbrir={abrir}
              alPlegar={() => setArchivosPlegado((v) => !v)}
            />
            {listasCargadas && (
              <PanelBasesDatos
                conexiones={conexiones}
                abriendo={abriendo}
                abiertaConexionId={abierto?.origen.tipo === 'bd' ? abierto.origen.conexionId : null}
                plegado={basesPlegado}
                alAbrir={abrirBD}
                alPlegar={() => setBasesPlegado((v) => !v)}
              />
            )}
            {listasCargadas && (
              <PanelSesiones
                sesiones={sesiones}
                abriendo={abriendo}
                plegado={sesionesPlegado}
                alAbrir={abrirSesion}
                alPlegar={() => setSesionesPlegado((v) => !v)}
              />
            )}
          </aside>
          <main className="principal" id="contenido" tabIndex={-1} aria-label="Contenido">
            {apertura.estado === 'error' && <MensajeError error={apertura.error} />}
            {abriendo && <Cargando texto={apertura.texto} />}
            {listasCargadas && abierto === null && !abriendo && apertura.estado !== 'error' && (
              <Vacio>Abra un archivo o una tabla de una base de datos para ver su contenido.</Vacio>
            )}
            {abierto !== null && (
              <section aria-labelledby={idTitulo} aria-busy={abriendo}>
                <h2 id={idTitulo} ref={titulo} tabIndex={-1} className="titulo-abierto">
                  {abierto.info.nombre}
                  {abierto.info.tabla !== null && (
                    <span className="hoja">
                      {' '}
                      · {abierto.origen.tipo === 'bd' ? 'Tabla' : (etiquetaTabla(abierto.origen.formato) ?? 'Hoja')} {abierto.info.tabla}
                    </span>
                  )}
                </h2>
                <p className="resumen">
                  {formatearEntero(infoPaso?.filas ?? abierto.info.filas)} filas ·{' '}
                  {formatearEntero(infoPaso?.columnas.length ?? abierto.info.columnas.length)} columnas
                </p>
                {totalPasos > 0 && <p className="paso-mostrado">Mostrando: {encabezadoPaso(viaje, indicePaso)}</p>}
                {abierto.info.nota && <p className="nota-abierta">{abierto.info.nota}</p>}
                {abierto.aviso && (
                  <p className="advertencia">
                    <strong>Aviso:</strong> {abierto.aviso}
                  </p>
                )}
                {/* Al abrir otro archivo, el servidor cierra este: sus vistas se desmontan y cancelan sus pedidos. */}
                {!abriendo && (
                  <>
                    <div className="barra-datos">
                      <DescargarDatos
                        key={abierto.numero}
                        paso={paso}
                        nombreArchivo={abierto.info.nombre}
                        filas={infoPaso?.filas ?? abierto.info.filas}
                      />
                      <GuardarSesion key={abierto.numero} nombreSugerido={abierto.info.nombre} alGuardar={sesiones.recargar} />
                    </div>
                    <Pestanas
                      key={abierto.numero}
                      info={infoPaso ?? abierto.info}
                      paso={paso}
                      viaje={{
                        info: abierto.info,
                        viaje,
                        error: viajeActual.error,
                        alReintentar: viajeActual.recargar,
                        ocupado: viajeActual.ocupado,
                        elegido: indicePaso,
                        alElegir: elegirPaso,
                        alAgregar: (nuevo: Paso) => viajeActual.agregar(nuevo),
                        alCancelarAgregar: viajeActual.cancelarAgregar,
                        alDeshacer: viajeActual.deshacer,
                        alQuitarTodos: viajeActual.quitarTodos,
                      }}
                    />
                  </>
                )}
              </section>
            )}
          </main>
        </div>
      </div>
    </AnunciosContexto.Provider>
  )
}

export default App

import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from 'react'
import { api, ErrorApi, MENSAJE_SIN_CONEXION } from './api/cliente.ts'
import type { Archivo, Conexion, InfoArchivo, Paso, TablaBD } from './api/tipos.ts'
import { DescargarDatos } from './componentes/DescargarDatos.tsx'
import { Cargando, MensajeError, Vacio } from './componentes/Estado.tsx'
import { PanelArchivos } from './componentes/PanelArchivos.tsx'
import { PanelBasesDatos } from './componentes/PanelBasesDatos.tsx'
import { Pestanas } from './componentes/Pestanas.tsx'
import { AnunciosContexto } from './hooks/useAnunciar.ts'
import { useCarga } from './hooks/useCarga.ts'
import { useViaje } from './hooks/useViaje.ts'
import { cuerpoAbrirBD, type ModoCarga } from './lib/conexion.ts'
import { etiquetaTabla, formatearEntero } from './lib/formato.ts'
import { encabezadoPaso, formaDelPaso } from './lib/viaje.ts'

/** Espera antes de anunciar el fin de una carga de las vistas; agrupa cambios seguidos. */
const RETARDO_ANUNCIO_MS = 400
/** Pausa entre vaciar la región viva y repetir el mismo texto, para que se vuelva a anunciar. */
const REPETICION_ANUNCIO_MS = 100

/** De dónde viene lo abierto: un archivo de la carpeta de datos o una tabla de una base en un servidor. */
type Origen = { tipo: 'archivo'; archivoId: string; formato: Archivo['formato'] } | { tipo: 'bd'; conexionId: string }

interface Abierto {
  /** Cambia con cada apertura, para reiniciar las vistas aunque se abra el mismo archivo. */
  numero: number
  origen: Origen
  info: InfoArchivo
}

const TITULO_BASE = 'Tool Data Science'

type Apertura =
  | { estado: 'libre' }
  | { estado: 'abriendo'; nombre: string; texto: string }
  | { estado: 'error'; error: ErrorApi }

function App() {
  const archivos = useCarga('archivos', (senal) => api.archivos(senal))
  const conexiones = useCarga('conexiones', (senal) => api.conexiones(senal))
  const [abierto, setAbierto] = useState<Abierto | null>(null)
  const [apertura, setApertura] = useState<Apertura>({ estado: 'libre' })
  // En celular cada panel se pliega por separado; al abrir algo se pliegan los dos.
  const [archivosPlegado, setArchivosPlegado] = useState(false)
  const [basesPlegado, setBasesPlegado] = useState(false)
  // Región viva permanente: está montada desde el inicio, así que los lectores anuncian los cambios de su texto.
  const [anuncio, setAnuncio] = useState('')
  const titulo = useRef<HTMLHeadingElement>(null)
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

  // Los anuncios de las vistas esperan un momento: si llegan varios seguidos (por ejemplo, al
  // recorrer una lista de opciones con el teclado), solo se anuncia el último.
  const temporizador = useRef<number | undefined>(undefined)
  // Último texto escrito en la región: un texto igual al anterior no cambia el DOM y no se vuelve a leer.
  const ultimoAnuncio = useRef('')
  const escribirAnuncio = useCallback((texto: string) => {
    window.clearTimeout(temporizador.current)
    if (texto !== '' && texto === ultimoAnuncio.current) {
      // Se vacía la región y el mismo texto se escribe en el ciclo siguiente.
      setAnuncio('')
      temporizador.current = window.setTimeout(() => setAnuncio(texto), REPETICION_ANUNCIO_MS)
    } else {
      setAnuncio(texto)
    }
    ultimoAnuncio.current = texto
  }, [])
  const anunciar = useCallback(
    (texto: string) => {
      window.clearTimeout(temporizador.current)
      temporizador.current = window.setTimeout(() => escribirAnuncio(texto), RETARDO_ANUNCIO_MS)
    },
    [escribirAnuncio],
  )
  useEffect(() => () => window.clearTimeout(temporizador.current), [])

  // Al terminar de abrir, el foco pasa al encabezado del archivo (el botón pulsado ya no es el contexto).
  useEffect(() => {
    if (numeroAbierto !== undefined) titulo.current?.focus()
  }, [numeroAbierto])

  const nombreAbierto = abierto?.info.nombre
  useEffect(() => {
    document.title = nombreAbierto ? `${nombreAbierto} — ${TITULO_BASE}` : TITULO_BASE
  }, [nombreAbierto])

  /** Flujo común de apertura: estado "abriendo", anuncio, y al terminar panel plegado y foco en el encabezado. */
  async function abrirOrigen(nombre: string, texto: string, origen: Origen, pedir: () => Promise<InfoArchivo>) {
    setApertura({ estado: 'abriendo', nombre, texto })
    escribirAnuncio(`Abriendo ${nombre}…`)
    try {
      const info = await pedir()
      setAbierto((previo) => ({ numero: (previo?.numero ?? 0) + 1, origen, info }))
      setApertura({ estado: 'libre' })
      const tipoTabla = origen.tipo === 'bd' ? 'tabla' : (etiquetaTabla(origen.formato) ?? 'hoja').toLowerCase()
      const detalle = info.tabla !== null ? ` (${tipoTabla} ${info.tabla})` : ''
      escribirAnuncio(
        `Se abrió ${info.nombre}${detalle}: ${formatearEntero(info.filas)} filas${info.nota ? `. ${info.nota}` : ''}`,
      )
      setArchivosPlegado(true)
      setBasesPlegado(true)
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
      { tipo: 'archivo', archivoId: archivo.id, formato: archivo.formato },
      () => api.abrir({ archivo_id: archivo.id, tabla }),
    )
  }

  function abrirBD(conexion: Conexion, tabla: TablaBD, modo: ModoCarga, filas?: number) {
    void abrirOrigen(
      `${tabla.esquema}.${tabla.nombre}`,
      'Abriendo tabla… Las tablas grandes pueden tardar.',
      { tipo: 'bd', conexionId: conexion.id },
      () => api.abrirBD(cuerpoAbrirBD(conexion.id, tabla, modo, filas)),
    )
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
    (archivos.datos !== null || archivos.error !== null) && (conexiones.datos !== null || conexiones.error !== null)

  return (
    <AnunciosContexto.Provider value={anunciar}>
      <div className="aplicacion">
        <a className="enlace-saltar" href="#contenido" onClick={saltarAlContenido}>
          Ir al contenido
        </a>
        <div role="status" aria-live="polite" className="solo-lectores">
          {anuncio}
        </div>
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
          </aside>
          <main className="principal" id="contenido" tabIndex={-1} aria-label="Contenido">
            {apertura.estado === 'error' && <MensajeError error={apertura.error} />}
            {abriendo && <Cargando texto={apertura.texto} />}
            {listasCargadas && abierto === null && !abriendo && apertura.estado !== 'error' && (
              <Vacio>Abra un archivo o una tabla de una base de datos para ver su contenido.</Vacio>
            )}
            {abierto !== null && (
              <section aria-labelledby="titulo-abierto" aria-busy={abriendo}>
                <h2 id="titulo-abierto" ref={titulo} tabIndex={-1} className="titulo-abierto">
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
                {/* Al abrir otro archivo, el servidor cierra este: sus vistas se desmontan y cancelan sus pedidos. */}
                {!abriendo && (
                  <>
                    <DescargarDatos key={abierto.numero} paso={paso} nombreArchivo={abierto.info.nombre} />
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

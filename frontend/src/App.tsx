import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ErrorApi, MENSAJE_SIN_CONEXION } from './api/cliente.ts'
import type { Archivo, InfoArchivo } from './api/tipos.ts'
import { Cargando, MensajeError, Vacio } from './componentes/Estado.tsx'
import { PanelArchivos } from './componentes/PanelArchivos.tsx'
import { Pestanas } from './componentes/Pestanas.tsx'
import { AnunciosContexto } from './hooks/useAnunciar.ts'
import { useCarga } from './hooks/useCarga.ts'
import { etiquetaTabla, formatearEntero } from './lib/formato.ts'

/** Espera antes de anunciar el fin de una carga de las vistas; agrupa cambios seguidos. */
const RETARDO_ANUNCIO_MS = 400

interface Abierto {
  /** Cambia con cada apertura, para reiniciar las vistas aunque se abra el mismo archivo. */
  numero: number
  archivoId: string
  formato: Archivo['formato']
  info: InfoArchivo
}

const TITULO_BASE = 'Tool Data Science'

type Apertura = { estado: 'libre' } | { estado: 'abriendo'; nombre: string } | { estado: 'error'; error: ErrorApi }

function App() {
  const archivos = useCarga('archivos', (senal) => api.archivos(senal))
  const [abierto, setAbierto] = useState<Abierto | null>(null)
  const [apertura, setApertura] = useState<Apertura>({ estado: 'libre' })
  const [plegado, setPlegado] = useState(false)
  // Región viva permanente: está montada desde el inicio, así que los lectores anuncian los cambios de su texto.
  const [anuncio, setAnuncio] = useState('')
  const titulo = useRef<HTMLHeadingElement>(null)
  const numeroAbierto = abierto?.numero

  // Los anuncios de las vistas esperan un momento: si llegan varios seguidos (por ejemplo, al
  // recorrer una lista de opciones con el teclado), solo se anuncia el último.
  const temporizador = useRef<number | undefined>(undefined)
  const anunciar = useCallback((texto: string) => {
    window.clearTimeout(temporizador.current)
    temporizador.current = window.setTimeout(() => setAnuncio(texto), RETARDO_ANUNCIO_MS)
  }, [])
  useEffect(() => () => window.clearTimeout(temporizador.current), [])

  // Al terminar de abrir, el foco pasa al encabezado del archivo (el botón pulsado ya no es el contexto).
  useEffect(() => {
    if (numeroAbierto !== undefined) titulo.current?.focus()
  }, [numeroAbierto])

  const nombreAbierto = abierto?.info.nombre
  useEffect(() => {
    document.title = nombreAbierto ? `${nombreAbierto} — ${TITULO_BASE}` : TITULO_BASE
  }, [nombreAbierto])

  async function abrir(archivo: Archivo, tabla?: string) {
    setApertura({ estado: 'abriendo', nombre: archivo.nombre })
    window.clearTimeout(temporizador.current)
    setAnuncio(`Abriendo ${archivo.nombre}…`)
    try {
      const info = await api.abrir({ archivo_id: archivo.id, tabla })
      setAbierto((previo) => ({ numero: (previo?.numero ?? 0) + 1, archivoId: archivo.id, formato: archivo.formato, info }))
      setApertura({ estado: 'libre' })
      setAnuncio(`Se abrió ${info.nombre}: ${formatearEntero(info.filas)} filas`)
      setPlegado(true)
    } catch (e) {
      // El servidor cierra el archivo anterior antes de abrir el nuevo: sus vistas ya no responderían.
      setAbierto(null)
      // El error visible tiene role="alert" y se anuncia solo; aquí se vacía la región viva.
      setAnuncio('')
      setApertura({ estado: 'error', error: e instanceof ErrorApi ? e : new ErrorApi(MENSAJE_SIN_CONEXION, 0) })
    }
  }

  const abriendo = apertura.estado === 'abriendo'

  return (
    <div className="aplicacion">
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
            abiertoId={abierto?.archivoId ?? null}
            abiertaHoja={abierto?.info.tabla ?? null}
            plegado={plegado}
            alActualizar={archivos.recargar}
            alAbrir={(archivo, tabla) => void abrir(archivo, tabla)}
            alPlegar={() => setPlegado((v) => !v)}
          />
        </aside>
        <main className="principal" id="contenido" aria-label="Contenido">
          {apertura.estado === 'error' && <MensajeError error={apertura.error} />}
          {abriendo && <Cargando texto="Abriendo archivo…" />}
          {abierto === null && !abriendo && apertura.estado !== 'error' && (
            <Vacio>Abra un archivo de la lista para ver su contenido.</Vacio>
          )}
          {abierto !== null && (
            <section aria-labelledby="titulo-abierto" aria-busy={abriendo}>
              <h2 id="titulo-abierto" ref={titulo} tabIndex={-1} className="titulo-abierto">
                {abierto.info.nombre}
                {abierto.info.tabla !== null && <span className="hoja"> · {etiquetaTabla(abierto.formato) ?? 'Hoja'} {abierto.info.tabla}</span>}
              </h2>
              <p className="resumen">
                {formatearEntero(abierto.info.filas)} filas · {formatearEntero(abierto.info.columnas.length)} columnas
              </p>
              {/* Al abrir otro archivo, el servidor cierra este: sus vistas se desmontan y cancelan sus pedidos. */}
              {!abriendo && (
                <AnunciosContexto.Provider value={anunciar}>
                  <Pestanas key={abierto.numero} info={abierto.info} />
                </AnunciosContexto.Provider>
              )}
            </section>
          )}
        </main>
      </div>
    </div>
  )
}

export default App

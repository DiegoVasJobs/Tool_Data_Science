import { useState } from 'react'
import { api, ErrorApi, MENSAJE_SIN_CONEXION } from './api/cliente.ts'
import type { Archivo, InfoArchivo } from './api/tipos.ts'
import { Cargando, MensajeError, Vacio } from './componentes/Estado.tsx'
import { PanelArchivos } from './componentes/PanelArchivos.tsx'
import { Pestanas } from './componentes/Pestanas.tsx'
import { useCarga } from './hooks/useCarga.ts'
import { formatearEntero } from './lib/formato.ts'

interface Abierto {
  /** Cambia con cada apertura, para reiniciar las vistas aunque se abra el mismo archivo. */
  numero: number
  archivoId: string
  info: InfoArchivo
}

type Apertura = { estado: 'libre' } | { estado: 'abriendo'; nombre: string } | { estado: 'error'; error: ErrorApi }

function App() {
  const archivos = useCarga('archivos', (senal) => api.archivos(senal))
  const [abierto, setAbierto] = useState<Abierto | null>(null)
  const [apertura, setApertura] = useState<Apertura>({ estado: 'libre' })
  const [plegado, setPlegado] = useState(false)

  async function abrir(archivo: Archivo, hoja?: string) {
    setApertura({ estado: 'abriendo', nombre: archivo.nombre })
    try {
      const info = await api.abrir({ archivo_id: archivo.id, hoja })
      setAbierto((previo) => ({ numero: (previo?.numero ?? 0) + 1, archivoId: archivo.id, info }))
      setApertura({ estado: 'libre' })
      setPlegado(true)
    } catch (e) {
      setApertura({ estado: 'error', error: e instanceof ErrorApi ? e : new ErrorApi(MENSAJE_SIN_CONEXION, 0) })
    }
  }

  const abriendo = apertura.estado === 'abriendo'

  return (
    <div className="aplicacion">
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
            plegado={plegado}
            alActualizar={archivos.recargar}
            alAbrir={(archivo, hoja) => void abrir(archivo, hoja)}
            alPlegar={() => setPlegado((v) => !v)}
          />
        </aside>
        <main className="principal" id="contenido" aria-label="Archivo abierto">
          {apertura.estado === 'error' && <MensajeError error={apertura.error} />}
          {abriendo && <Cargando texto="Abriendo archivo…" />}
          {abierto === null && !abriendo && apertura.estado !== 'error' && (
            <Vacio>Abra un archivo de la lista para ver su contenido.</Vacio>
          )}
          {abierto !== null && (
            <section aria-labelledby="titulo-abierto" aria-busy={abriendo}>
              <h2 id="titulo-abierto" className="titulo-abierto">
                {abierto.info.nombre}
                {abierto.info.hoja !== null && <span className="hoja"> · Hoja {abierto.info.hoja}</span>}
              </h2>
              <p className="resumen">
                {formatearEntero(abierto.info.filas)} filas · {formatearEntero(abierto.info.columnas.length)} columnas
              </p>
              <Pestanas key={abierto.numero} info={abierto.info} />
            </section>
          )}
        </main>
      </div>
    </div>
  )
}

export default App

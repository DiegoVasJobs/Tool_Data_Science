import { lazy, Suspense, useEffect, useId, useMemo, useRef, useState } from 'react'
import { api, type ErrorApi } from '../api/cliente.ts'
import type { InfoArchivo, InfoPaso, Paso, Viaje } from '../api/tipos.ts'
import { useAnunciar } from '../hooks/useAnunciar.ts'
import { useDescarga } from '../hooks/useDescarga.ts'
import type { Cancelado } from '../hooks/useViaje.ts'
import { limpiarNombre } from '../lib/descarga.ts'
import { ETIQUETA_TIPO, formatearEntero, textoColumnas, textoFilas } from '../lib/formato.ts'
import { cambioDeFilas, construirDiagrama, formaDelPaso } from '../lib/viaje.ts'
import { Cargando, MensajeError, Vacio } from './Estado.tsx'
import { FormularioPaso } from './FormularioPaso.tsx'
import { SankeyFilas } from './SankeyFilas.tsx'

const cargarDiagrama = () => import('./DiagramaViaje.tsx')
const DiagramaViaje = lazy(cargarDiagrama)

export interface PropsViaje {
  /** El archivo tal como se abrió (el origen). */
  info: InfoArchivo
  viaje: Viaje | null
  error: ErrorApi | null
  alReintentar: () => void
  ocupado: boolean
  /** Paso que muestran las demás pestañas (0 = origen). */
  elegido: number
  alElegir: (indice: number) => void
  alAgregar: (paso: Paso) => Promise<ErrorApi | Cancelado | null>
  /** Corta el paso que se está agregando; dice si había alguno. */
  alCancelarAgregar: () => boolean
  alDeshacer: () => Promise<ErrorApi | null>
  alQuitarTodos: () => Promise<ErrorApi | null>
}

/** Qué hacer cuando llega el viaje actualizado: dónde dejar el foco (null = donde está) y qué anunciar. */
interface Pendiente {
  foco: 'ultimo' | 'origen' | null
  anuncio: 'agregado' | 'quitado' | 'todos'
}

export function ViajeVista({ info, viaje, error, alReintentar, ocupado, elegido, alElegir, alAgregar, alCancelarAgregar, alDeshacer, alQuitarTodos }: PropsViaje) {
  const idSinPasos = useId()
  const idConfirmar = useId()
  const idTituloDetalle = useId()
  const anunciar = useAnunciar()
  const descargaScript = useDescarga()
  const [formulario, setFormulario] = useState(false)
  const [confirmando, setConfirmando] = useState(false)
  const [errorAccion, setErrorAccion] = useState<ErrorApi | null>(null)
  const [cancelando, setCancelando] = useState(false)
  const botonesPaso = useRef<(HTMLButtonElement | null)[]>([])
  const botonAgregar = useRef<HTMLButtonElement>(null)
  const botonCancelar = useRef<HTMLButtonElement>(null)
  const botonQuitar = useRef<HTMLButtonElement>(null)
  // Pide mover el foco a un paso de la lista cuando llegue el viaje actualizado.
  const pendiente = useRef<Pendiente | null>(null)

  // Se descarga en paralelo con la petición de los pasos.
  useEffect(() => {
    void cargarDiagrama()
  }, [])

  const pasos = viaje?.pasos ?? []
  const total = pasos.length

  // Cuando llega el viaje actualizado: foco y anuncio con el contexto del paso que ahora se muestra.
  useEffect(() => {
    const accion = pendiente.current
    if (accion === null) return
    pendiente.current = null
    if (accion.foco !== null) botonesPaso.current[accion.foco === 'ultimo' ? total : 0]?.focus()
    const ultimoPaso = pasos[total - 1]
    const mostrado = ultimoPaso ? `Se muestra el paso ${total}: ${ultimoPaso.descripcion}.` : 'Se muestra el origen.'
    if (accion.anuncio === 'agregado' && ultimoPaso) {
      anunciar(`Paso ${total} agregado: ${ultimoPaso.descripcion}. ${textoFilas(ultimoPaso.filas_despues)}.`)
    } else if (accion.anuncio === 'quitado') {
      anunciar(`Se quitó el paso ${total + 1}. ${mostrado}`)
    } else if (accion.anuncio === 'todos') {
      anunciar(`Se quitaron todos los pasos. ${mostrado}`)
    }
    // Solo cambia el total cuando llega el viaje actualizado; `pasos` y `anunciar` son los de ese mismo render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [total])

  useEffect(() => {
    if (confirmando) botonCancelar.current?.focus()
  }, [confirmando])

  const diagrama = useMemo(() => (viaje ? construirDiagrama(viaje, elegido) : null), [viaje, elegido])

  async function agregar(paso: Paso): Promise<ErrorApi | null> {
    pendiente.current = { foco: 'ultimo', anuncio: 'agregado' }
    const fallo = await alAgregar(paso)
    setCancelando(false)
    if (fallo && 'cancelado' in fallo) {
      // El formulario ya se cerró al cancelar: aquí solo se dice cómo quedó.
      if (fallo.error) setErrorAccion(fallo.error)
      else anunciar(fallo.agregado ? `El paso ${fallo.total} ya se había agregado.` : 'Se canceló: no se agregó el paso.')
      return null
    }
    if (fallo) {
      pendiente.current = null
      return fallo
    }
    setFormulario(false)
    setErrorAccion(null)
    return null
  }

  async function deshacer() {
    if (total === 0 || ocupado) return
    // Mientras queden pasos el foco se queda en el botón (se puede seguir deshaciendo); si no, pasa al origen.
    pendiente.current = { foco: total > 1 ? null : 'origen', anuncio: 'quitado' }
    const fallo = await alDeshacer()
    if (fallo) {
      pendiente.current = null
      setErrorAccion(fallo)
      return
    }
    setErrorAccion(null)
  }

  async function quitarTodos() {
    if (ocupado) return
    pendiente.current = { foco: 'origen', anuncio: 'todos' }
    const fallo = await alQuitarTodos()
    setConfirmando(false)
    if (fallo) {
      pendiente.current = null
      setErrorAccion(fallo)
      botonQuitar.current?.focus()
      return
    }
    setErrorAccion(null)
  }

  function descargarScript() {
    if (descargaScript.ocupado) return Promise.resolve()
    return descargaScript.descargar(async (senal) => {
      const { nombre_archivo, contenido } = await api.script(elegido, senal)
      return { blob: new Blob([contenido], { type: 'text/x-python' }), nombre: limpiarNombre(nombre_archivo) }
    })
  }

  function cancelarConfirmacion() {
    setConfirmando(false)
    botonQuitar.current?.focus()
  }

  function elegir(indice: number) {
    if (indice === elegido) return
    alElegir(indice)
    const nuevo = indice > 0 ? pasos[indice - 1] : undefined
    anunciar(nuevo ? `Se muestra el paso ${indice}: ${nuevo.descripcion}` : 'Se muestra el origen')
  }

  if (error && viaje === null) return <MensajeError error={error} alReintentar={alReintentar} />
  if (viaje === null || diagrama === null) return <Cargando texto="Cargando los pasos…" />

  const ultimo = pasos[total - 1]
  const columnasUltimo = ultimo ? ultimo.columnas : viaje.origen.columnas
  const seleccionado: InfoPaso | undefined = elegido > 0 ? pasos[elegido - 1] : undefined
  const forma = formaDelPaso(viaje, info, elegido)

  return (
    <div className="viaje">
      <div className="viaje-acciones">
        <button
          type="button"
          className="boton"
          ref={botonAgregar}
          aria-expanded={formulario}
          aria-disabled={ocupado}
          onClick={() => {
            if (ocupado) return
            // Con el formulario ya abierto, el foco va a su encabezado en vez de no hacer nada.
            if (formulario) document.querySelector<HTMLElement>('.formulario-paso h3')?.focus()
            else setFormulario(true)
          }}
        >
          Agregar paso
        </button>
        <button
          type="button"
          className="boton boton-secundario"
          aria-disabled={total === 0 || ocupado}
          aria-describedby={total === 0 ? idSinPasos : undefined}
          onClick={() => void deshacer()}
        >
          Deshacer el último paso
        </button>
        <button
          type="button"
          className="boton boton-secundario"
          ref={botonQuitar}
          aria-disabled={total === 0 || ocupado}
          aria-describedby={total === 0 ? idSinPasos : undefined}
          onClick={() => {
            if (total > 0 && !ocupado) setConfirmando(true)
          }}
        >
          Quitar todos los pasos
        </button>
        <button
          type="button"
          className="boton boton-secundario"
          aria-disabled={descargaScript.ocupado}
          onClick={() => void descargarScript()}
        >
          Descargar script de Python
        </button>
      </div>
      <span id={idSinPasos} className="solo-lectores">
        No hay pasos agregados.
      </span>
      {descargaScript.ocupado && <Cargando texto="Preparando la descarga…" />}
      {descargaScript.error && <MensajeError error={descargaScript.error} />}

      {confirmando && (
        <div
          className="confirmacion"
          role="group"
          aria-labelledby={idConfirmar}
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              e.stopPropagation()
              cancelarConfirmacion()
            }
          }}
        >
          <p id={idConfirmar}>
            ¿Quitar los {total} pasos? Los datos originales no cambian y puede volver a agregar los pasos.
          </p>
          <div className="acciones-conexion">
            <button type="button" className="boton" aria-disabled={ocupado} onClick={() => void quitarTodos()}>
              Sí, quitar todos
            </button>
            <button type="button" className="boton boton-secundario" ref={botonCancelar} onClick={cancelarConfirmacion}>
              Cancelar
            </button>
          </div>
        </div>
      )}

      {cancelando && <Cargando texto="Cancelando el paso…" />}
      {errorAccion && <MensajeError error={errorAccion} />}

      {formulario && (
        <FormularioPaso
          columnas={columnasUltimo}
          pasosPrevios={total}
          posicion={total === 0 ? 'después del origen' : `después del paso ${total}`}
          alGuardar={agregar}
          alCancelar={() => {
            // Al cortar un envío, el foco no debe irse después al paso nuevo.
            if (alCancelarAgregar()) {
              pendiente.current = null
              setCancelando(true)
              anunciar('Cancelando el paso…')
            }
            setFormulario(false)
            botonAgregar.current?.focus()
          }}
        />
      )}

      {total === 0 && <Vacio>Todavía no hay pasos. Agregue uno para filtrar, limpiar, calcular, agrupar o unir los datos.</Vacio>}

      <div className="viaje-cuerpo">
        <div className="viaje-columna">
          <h3 className="viaje-titulo">Recorrido de los datos</h3>
          <Suspense fallback={<Cargando texto="Preparando el diagrama…" />}>
            <DiagramaViaje nodos={diagrama.nodos} arcos={diagrama.arcos} alElegir={alElegir} />
          </Suspense>
          <ol className="lista-pasos" aria-label="Pasos del viaje; elija uno para verlo en las demás pestañas">
            <ItemPaso
              refBoton={(el) => {
                botonesPaso.current[0] = el
              }}
              titulo="Origen"
              detalle={`${info.nombre} · ${textoFilas(viaje.origen.filas)} · ${textoColumnas(viaje.origen.columnas.length)}`}
              elegido={elegido === 0}
              alElegir={() => elegir(0)}
            />
            {pasos.map((p) => {
              const cambio = cambioDeFilas(p)
              return (
                <ItemPaso
                  key={p.indice}
                  refBoton={(el) => {
                    botonesPaso.current[p.indice] = el
                  }}
                  titulo={`Paso ${p.indice}: ${p.descripcion}`}
                  detalle={`${textoFilas(p.filas_despues)} · ${textoColumnas(p.columnas.length)}${cambio ? ` · ${cambio}` : ''}`}
                  elegido={elegido === p.indice}
                  alElegir={() => elegir(p.indice)}
                />
              )
            })}
          </ol>
        </div>

        <section className="viaje-columna" aria-labelledby={idTituloDetalle}>
          <h3 id={idTituloDetalle} className="viaje-titulo">
            {seleccionado ? `Paso ${seleccionado.indice}` : 'Origen'}
          </h3>
          <DetallePaso paso={seleccionado} forma={forma} />
        </section>
      </div>

      {total > 0 && <SankeyFilas viaje={viaje} nombreArchivo={info.nombre} />}
    </div>
  )
}

function ItemPaso({
  titulo,
  detalle,
  elegido,
  alElegir,
  refBoton,
}: {
  titulo: string
  detalle: string
  elegido: boolean
  alElegir: () => void
  refBoton: (el: HTMLButtonElement | null) => void
}) {
  return (
    <li>
      <button type="button" className="item-paso" ref={refBoton} aria-pressed={elegido} onClick={alElegir}>
        <span className="item-paso-titulo">{titulo}</span>
        <span className="item-paso-detalle">{detalle}</span>
        {elegido && <span className="item-paso-marca">Mostrando este paso</span>}
      </button>
    </li>
  )
}

function DetallePaso({ paso, forma }: { paso: InfoPaso | undefined; forma: ReturnType<typeof formaDelPaso> }) {
  const cambio = paso ? cambioDeFilas(paso) : null
  return (
    <div>
      {paso && <p className="detalle-descripcion">{paso.descripcion}</p>}
      {paso?.paso.tipo === 'sql' && (
        <pre className="bloque-consulta detalle-consulta" tabIndex={0} role="region" aria-label={`Consulta SQL del paso ${paso.indice}`}>
          {paso.paso.consulta}
        </pre>
      )}
      <dl className="datos">
        {paso ? (
          <>
            <div>
              <dt>Filas antes</dt>
              <dd>{formatearEntero(paso.filas_antes)}</dd>
            </div>
            <div>
              <dt>Filas después</dt>
              <dd>
                {formatearEntero(paso.filas_despues)}
                {cambio && ` (${cambio})`}
              </dd>
            </div>
            <div>
              <dt>Columnas agregadas</dt>
              <dd>{paso.columnas_agregadas.length > 0 ? paso.columnas_agregadas.join(', ') : 'Ninguna'}</dd>
            </div>
            <div>
              <dt>Columnas quitadas</dt>
              <dd>{paso.columnas_quitadas.length > 0 ? paso.columnas_quitadas.join(', ') : 'Ninguna'}</dd>
            </div>
          </>
        ) : (
          <div>
            <dt>Filas</dt>
            <dd>{formatearEntero(forma.filas)}</dd>
          </div>
        )}
      </dl>
      {paso?.nota && <p className="nota-abierta">{paso.nota}</p>}
      <h4 className="subtitulo">Columnas ({formatearEntero(forma.columnas.length)})</h4>
      <ul className="lista-columnas">
        {forma.columnas.map((c) => (
          <li key={c.nombre}>
            <span className="lista-columnas-nombre">{c.nombre}</span>
            <span className="etiqueta">{ETIQUETA_TIPO[c.tipo]}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ErrorApi } from '../api/cliente.ts'
import type { InfoArchivo, InfoPaso, Paso, Viaje } from '../api/tipos.ts'
import { useAnunciar } from '../hooks/useAnunciar.ts'
import { ETIQUETA_TIPO, formatearEntero } from '../lib/formato.ts'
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
  alAgregar: (paso: Paso) => Promise<ErrorApi | null>
  alDeshacer: () => Promise<ErrorApi | null>
  alQuitarTodos: () => Promise<ErrorApi | null>
}

const textoFilas = (n: number) => `${formatearEntero(n)} ${n === 1 ? 'fila' : 'filas'}`
const textoColumnas = (n: number) => `${formatearEntero(n)} ${n === 1 ? 'columna' : 'columnas'}`

export function ViajeVista({ info, viaje, error, alReintentar, ocupado, elegido, alElegir, alAgregar, alDeshacer, alQuitarTodos }: PropsViaje) {
  const anunciar = useAnunciar()
  const [formulario, setFormulario] = useState(false)
  const [confirmando, setConfirmando] = useState(false)
  const [errorAccion, setErrorAccion] = useState<ErrorApi | null>(null)
  const botonesPaso = useRef<(HTMLButtonElement | null)[]>([])
  const botonAgregar = useRef<HTMLButtonElement>(null)
  const botonCancelar = useRef<HTMLButtonElement>(null)
  const botonQuitar = useRef<HTMLButtonElement>(null)
  // Pide mover el foco a un paso de la lista cuando llegue el viaje actualizado.
  const enfocarCuando = useRef<'ultimo' | 'origen' | null>(null)

  // Se descarga en paralelo con la petición de los pasos.
  useEffect(() => {
    void cargarDiagrama()
  }, [])

  const pasos = viaje?.pasos ?? []
  const total = pasos.length

  useEffect(() => {
    if (enfocarCuando.current === null) return
    botonesPaso.current[enfocarCuando.current === 'ultimo' ? total : 0]?.focus()
    enfocarCuando.current = null
  }, [total])

  useEffect(() => {
    if (confirmando) botonCancelar.current?.focus()
  }, [confirmando])

  const diagrama = useMemo(() => (viaje ? construirDiagrama(viaje, elegido) : null), [viaje, elegido])
  const elegirDesdeDiagrama = useCallback((indice: number) => alElegir(indice), [alElegir])

  async function agregar(paso: Paso): Promise<ErrorApi | null> {
    enfocarCuando.current = 'ultimo'
    const fallo = await alAgregar(paso)
    if (fallo) {
      enfocarCuando.current = null
      return fallo
    }
    setFormulario(false)
    setErrorAccion(null)
    anunciar(`Paso ${total + 1} agregado`)
    return null
  }

  async function deshacer() {
    if (total === 0 || ocupado) return
    enfocarCuando.current = total > 1 ? 'ultimo' : 'origen'
    const fallo = await alDeshacer()
    if (fallo) {
      enfocarCuando.current = null
      setErrorAccion(fallo)
      return
    }
    setErrorAccion(null)
    anunciar(`Se quitó el paso ${total}`)
  }

  async function quitarTodos() {
    if (ocupado) return
    enfocarCuando.current = 'origen'
    const fallo = await alQuitarTodos()
    setConfirmando(false)
    if (fallo) {
      enfocarCuando.current = null
      setErrorAccion(fallo)
      botonQuitar.current?.focus()
      return
    }
    setErrorAccion(null)
    anunciar('Se quitaron todos los pasos')
  }

  function cancelarConfirmacion() {
    setConfirmando(false)
    botonQuitar.current?.focus()
  }

  function elegir(indice: number) {
    if (indice === elegido) return
    alElegir(indice)
    anunciar(indice === 0 ? 'Se muestra el origen' : `Se muestra el paso ${indice}`)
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
            if (!ocupado) setFormulario(true)
          }}
        >
          Agregar paso
        </button>
        <button type="button" className="boton boton-secundario" aria-disabled={total === 0 || ocupado} onClick={() => void deshacer()}>
          Deshacer el último paso
        </button>
        <button
          type="button"
          className="boton boton-secundario"
          ref={botonQuitar}
          aria-disabled={total === 0 || ocupado}
          onClick={() => {
            if (total > 0 && !ocupado) setConfirmando(true)
          }}
        >
          Quitar todos los pasos
        </button>
      </div>

      {confirmando && (
        <div
          className="confirmacion"
          role="group"
          aria-labelledby="confirmar-quitar-pasos"
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              e.stopPropagation()
              cancelarConfirmacion()
            }
          }}
        >
          <p id="confirmar-quitar-pasos">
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

      {errorAccion && <MensajeError error={errorAccion} />}

      {formulario && (
        <FormularioPaso
          columnas={columnasUltimo}
          posicion={total === 0 ? 'después del origen' : `después del paso ${total}`}
          alGuardar={agregar}
          alCancelar={() => {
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
            <DiagramaViaje nodos={diagrama.nodos} arcos={diagrama.arcos} alElegir={elegirDesdeDiagrama} />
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

        <section className="viaje-columna" aria-labelledby="titulo-detalle-paso">
          <h3 id="titulo-detalle-paso" className="viaje-titulo">
            {seleccionado ? `Paso ${seleccionado.indice}` : 'Origen'}
          </h3>
          <DetallePaso paso={seleccionado} forma={forma} />
        </section>
      </div>

      {total > 0 && <SankeyFilas viaje={viaje} />}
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

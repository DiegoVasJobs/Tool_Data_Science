import { useEffect, useId, useRef, useState } from 'react'
import { api, ErrorApi, MENSAJE_SIN_CONEXION } from '../api/cliente.ts'
import type { Conexion, TablaBD } from '../api/tipos.ts'
import type { useCarga } from '../hooks/useCarga.ts'
import { descripcionConexion, type ModoCarga } from '../lib/conexion.ts'
import { Cargando, MensajeError, Vacio } from './Estado.tsx'
import { FormularioConexion } from './FormularioConexion.tsx'
import { TablasConexion } from './TablasConexion.tsx'

interface Props {
  /** Lista de conexiones; la carga App para mostrar el panel recién cuando llega (sin saltos de diseño). */
  conexiones: ReturnType<typeof useCarga<Conexion[]>>
  abriendo: boolean
  /** Id de la conexión cuya tabla está abierta ahora. */
  abiertaConexionId: string | null
  plegado: boolean
  alAbrir: (conexion: Conexion, tabla: TablaBD, modo: ModoCarga, filas?: number) => void
  alPlegar: () => void
}

export function PanelBasesDatos({ conexiones, abriendo, abiertaConexionId, plegado, alAbrir, alPlegar }: Props) {
  const [formulario, setFormulario] = useState(false)
  const [conTablas, setConTablas] = useState<string | null>(null)
  const [aBorrar, setABorrar] = useState<string | null>(null)
  const [errorBorrar, setErrorBorrar] = useState<ErrorApi | null>(null)
  const [borrando, setBorrando] = useState(false)
  const [aviso, setAviso] = useState('')
  const botonNueva = useRef<HTMLButtonElement>(null)
  const botonCancelarBorrado = useRef<HTMLButtonElement>(null)
  const botonBorrar = useRef<Record<string, HTMLButtonElement | null>>({})
  const tituloFormulario = useRef<HTMLHeadingElement>(null)
  // Foco pendiente tras un cambio de pantalla: "nueva", "formulario" (su encabezado) o el id de la conexión cuyo botón "Borrar" lo recibe.
  // Se aplica después del siguiente dibujo, cuando el botón ya existe.
  const focoPendiente = useRef<string | null>(null)

  useEffect(() => {
    const destino = focoPendiente.current
    if (destino === null) return
    const boton =
      destino === 'nueva' ? botonNueva.current : destino === 'formulario' ? tituloFormulario.current : botonBorrar.current[destino]
    if (boton) {
      boton.focus()
      focoPendiente.current = null
    }
  })

  // Al pedir confirmación el foco pasa a "Cancelar" (la opción segura).
  useEffect(() => {
    if (aBorrar !== null) botonCancelarBorrado.current?.focus()
  }, [aBorrar])

  function cancelarBorrado(id: string) {
    focoPendiente.current = id
    setABorrar(null)
  }

  async function borrar(conexion: Conexion) {
    if (borrando) return
    setBorrando(true)
    setErrorBorrar(null)
    try {
      await api.borrarConexion(conexion.id)
      setABorrar(null)
      if (conTablas === conexion.id) setConTablas(null)
      setAviso(`Se borró la conexión ${conexion.nombre}.`)
      conexiones.recargar()
      // Con el formulario abierto no existe "Nueva conexión": el foco va al encabezado del formulario.
      focoPendiente.current = formulario ? 'formulario' : 'nueva'
    } catch (e) {
      setErrorBorrar(e instanceof ErrorApi ? e : new ErrorApi(MENSAJE_SIN_CONEXION, 0))
      focoPendiente.current = conexion.id
      setABorrar(null)
    } finally {
      setBorrando(false)
    }
  }

  const lista = conexiones.datos
  const idTitulo = useId()
  const idCuerpo = useId()

  return (
    <section className="panel" aria-labelledby={idTitulo}>
      <div className="panel-cabecera">
        <h2 id={idTitulo}>Bases de datos</h2>
        <button
          type="button"
          className="boton boton-secundario solo-celular"
          aria-expanded={!plegado}
          aria-controls={idCuerpo}
          onClick={alPlegar}
        >
          {plegado ? 'Mostrar bases' : 'Ocultar bases'}
        </button>
      </div>
      <div id={idCuerpo} className="panel-cuerpo panel-cuerpo-bd" data-plegado={plegado}>
        <div role="status" className="aviso-panel">
          {aviso}
        </div>
        {conexiones.cargando && lista === null && <Cargando texto="Cargando conexiones…" />}
        {conexiones.error && <MensajeError error={conexiones.error} alReintentar={conexiones.recargar} />}
        {errorBorrar && <MensajeError error={errorBorrar} />}
        {lista !== null && lista.length === 0 && !formulario && (
          <Vacio>No hay conexiones guardadas. Pulse Nueva conexión para conectarse a PostgreSQL, MySQL, MariaDB o SQL Server.</Vacio>
        )}
        {lista !== null && lista.length > 0 && (
          <ul className="lista-conexiones">
            {lista.map((c) => (
              <li key={c.id} className="conexion">
                <p className="archivo-nombre">{c.nombre}</p>
                <p className="archivo-meta">
                  {descripcionConexion(c)}
                  {c.id === abiertaConexionId && ' · Abierta'}
                </p>
                <div className="acciones-conexion">
                  <button
                    type="button"
                    className="boton boton-secundario"
                    aria-expanded={conTablas === c.id}
                    onClick={() => setConTablas((actual) => (actual === c.id ? null : c.id))}
                  >
                    Ver tablas <span className="solo-lectores">de {c.nombre}</span>
                  </button>
                  <button
                    type="button"
                    className="boton boton-secundario"
                    ref={(el) => {
                      botonBorrar.current[c.id] = el
                    }}
                    onClick={() => {
                      setErrorBorrar(null)
                      setAviso('')
                      setABorrar(c.id)
                    }}
                  >
                    Borrar <span className="solo-lectores">{c.nombre}</span>
                  </button>
                </div>
                {aBorrar === c.id && (
                  <div
                    className="confirmacion"
                    role="group"
                    aria-labelledby={`confirmar-${c.id}`}
                    onKeyDown={(e) => {
                      if (e.key === 'Escape') {
                        e.stopPropagation()
                        cancelarBorrado(c.id)
                      }
                    }}
                  >
                    <p id={`confirmar-${c.id}`}>
                      ¿Borrar la conexión «{c.nombre}»? También se elimina su contraseña guardada. Las bases de datos no se modifican.
                    </p>
                    <div className="acciones-conexion">
                      <button type="button" className="boton" aria-disabled={borrando} onClick={() => void borrar(c)}>
                        Sí, borrar
                      </button>
                      <button
                        type="button"
                        className="boton boton-secundario"
                        ref={botonCancelarBorrado}
                        onClick={() => cancelarBorrado(c.id)}
                      >
                        Cancelar
                      </button>
                    </div>
                  </div>
                )}
                {conTablas === c.id && <TablasConexion conexion={c} abriendo={abriendo} alAbrir={alAbrir} />}
              </li>
            ))}
          </ul>
        )}
        {formulario ? (
          <FormularioConexion
            refTitulo={tituloFormulario}
            alGuardar={(c) => {
              setFormulario(false)
              setAviso(`Se guardó la conexión ${c.nombre}.`)
              conexiones.recargar()
              focoPendiente.current = 'nueva'
            }}
            alCancelar={() => {
              setFormulario(false)
              focoPendiente.current = 'nueva'
            }}
          />
        ) : (
          <button
            type="button"
            className="boton boton-secundario"
            ref={botonNueva}
            onClick={() => {
              setAviso('')
              focoPendiente.current = null
              setFormulario(true)
            }}
          >
            Nueva conexión
          </button>
        )}
      </div>
    </section>
  )
}

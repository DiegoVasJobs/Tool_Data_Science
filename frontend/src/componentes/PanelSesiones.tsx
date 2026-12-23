import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { api, ErrorApi, MENSAJE_SIN_CONEXION } from '../api/cliente.ts'
import type { Sesion } from '../api/tipos.ts'
import type { useCarga } from '../hooks/useCarga.ts'
import { useDescarga } from '../hooks/useDescarga.ts'
import { limpiarNombre } from '../lib/descarga.ts'
import {
  errorTamanoSesion,
  fechaSesion,
  MENSAJE_SESION_ILEGIBLE,
  textoConsultasSQL,
  textoPasos,
  validarNombreSesion,
} from '../lib/sesiones.ts'
import { CampoNombre } from './CampoNombre.tsx'
import { Cargando, MensajeError, Vacio } from './Estado.tsx'

interface Props {
  /** Lista de sesiones; la carga App para mostrar el panel recién cuando llega (sin saltos de diseño). */
  sesiones: ReturnType<typeof useCarga<Sesion[]>>
  /** Se está abriendo algo: no se puede abrir otra sesión hasta que termine. */
  abriendo: boolean
  plegado: boolean
  alAbrir: (sesion: Sesion) => void
  alPlegar: () => void
}

type Edicion = { tipo: 'renombrar' | 'borrar' | 'abrir'; id: string }

/** Los mensajes de estado se quitan solos a los 8 segundos. */
export const MS_AVISO_VISIBLE = 8000

function frasePasos(cantidad: number): string {
  if (cantidad === 0) return 'no se aplicará ningún paso'
  return cantidad === 1 ? 'se aplicará 1 paso' : `se aplicarán ${cantidad} pasos`
}

const comoErrorApi = (e: unknown) => (e instanceof ErrorApi ? e : new ErrorApi(MENSAJE_SIN_CONEXION, 0))

export function PanelSesiones({ sesiones, abriendo, plegado, alAbrir, alPlegar }: Props) {
  const [edicion, setEdicion] = useState<Edicion | null>(null)
  const [nombre, setNombre] = useState('')
  const [errorNombre, setErrorNombre] = useState('')
  const [ocupado, setOcupado] = useState(false)
  const [errorPanel, setErrorPanel] = useState<ErrorApi | null>(null)
  // Error de una acción sobre una sesión (renombrar, borrar): se ve junto a su tarjeta.
  const [errorSesion, setErrorSesion] = useState<{ id: string; error: ErrorApi } | null>(null)
  const [aviso, setAviso] = useState('')
  const exportacion = useDescarga()
  const campoNombre = useRef<HTMLInputElement>(null)
  const botonCancelar = useRef<HTMLButtonElement>(null)
  const botonImportar = useRef<HTMLButtonElement>(null)
  const entradaArchivo = useRef<HTMLInputElement>(null)
  const botones = useRef<Record<string, HTMLButtonElement | null>>({})
  // Foco pendiente tras un cambio de pantalla: "importar" o la clave de un botón de una sesión
  // (`renombrar:<id>`, `borrar:<id>`). Se aplica después del siguiente dibujo, cuando el botón ya existe.
  const focoPendiente = useRef<string | null>(null)

  useEffect(() => {
    const destino = focoPendiente.current
    if (destino === null) return
    const boton = destino === 'importar' ? botonImportar.current : botones.current[destino]
    if (boton) {
      boton.focus()
      focoPendiente.current = null
    }
  })

  // Al empezar a renombrar, el foco pasa al campo; al pedir confirmación, a «Cancelar» (la opción segura).
  useEffect(() => {
    if (edicion?.tipo === 'renombrar') campoNombre.current?.focus()
    if (edicion?.tipo === 'borrar' || edicion?.tipo === 'abrir') botonCancelar.current?.focus()
  }, [edicion])

  // El mensaje de estado se quita a los 8 s; el temporizador se limpia al cambiar el mensaje y al desmontar.
  useEffect(() => {
    if (aviso === '') return
    const id = setTimeout(() => setAviso(''), MS_AVISO_VISIBLE)
    return () => clearTimeout(id)
  }, [aviso])

  function empezar(tipo: Edicion['tipo'], sesion: Sesion) {
    setErrorPanel(null)
    setErrorSesion(null)
    setErrorNombre('')
    setAviso('')
    setNombre(sesion.nombre)
    setEdicion({ tipo, id: sesion.id })
  }

  function cancelar(sesion: Sesion) {
    focoPendiente.current = `${edicion?.tipo ?? 'renombrar'}:${sesion.id}`
    setEdicion(null)
  }

  async function renombrar(evento: FormEvent, sesion: Sesion) {
    evento.preventDefault()
    if (ocupado) return
    const revisado = validarNombreSesion(nombre)
    if (revisado.error !== null) {
      setErrorNombre(revisado.error)
      campoNombre.current?.focus()
      return
    }
    setOcupado(true)
    setErrorPanel(null)
    setErrorSesion(null)
    try {
      const nueva = await api.renombrarSesion(sesion.id, revisado.nombre)
      setAviso(`Se renombró la sesión «${nueva.nombre}».`)
      sesiones.recargar()
      focoPendiente.current = `renombrar:${sesion.id}`
      setEdicion(null)
    } catch (e) {
      setErrorSesion({ id: sesion.id, error: comoErrorApi(e) })
      campoNombre.current?.focus()
    } finally {
      setOcupado(false)
    }
  }

  async function borrar(sesion: Sesion) {
    if (ocupado) return
    setOcupado(true)
    setErrorPanel(null)
    setErrorSesion(null)
    try {
      await api.borrarSesion(sesion.id)
      setAviso(`Se borró la sesión «${sesion.nombre}».`)
      sesiones.recargar()
      // La sesión ya no existe: el foco va al botón que siempre está.
      focoPendiente.current = 'importar'
      setEdicion(null)
    } catch (e) {
      setErrorSesion({ id: sesion.id, error: comoErrorApi(e) })
      focoPendiente.current = `borrar:${sesion.id}`
      setEdicion(null)
    } finally {
      setOcupado(false)
    }
  }

  function pedirAbrir(sesion: Sesion) {
    if (abriendo) return
    // Una sesión importada puede traer cualquier archivo y pasos: se confirma antes de abrirla.
    if (sesion.importada) empezar('abrir', sesion)
    else alAbrir(sesion)
  }

  function confirmarAbrir(sesion: Sesion) {
    if (abriendo) return
    setEdicion(null)
    alAbrir(sesion)
  }

  function exportar(sesion: Sesion) {
    if (exportacion.ocupado) return
    setAviso('')
    void exportacion.descargar((senal) => api.exportarSesion(sesion.id, limpiarNombre(`${sesion.nombre}.json`), senal))
  }

  async function importar(archivo: File | undefined) {
    // Se vacía el campo para poder elegir el mismo archivo otra vez.
    if (entradaArchivo.current) entradaArchivo.current.value = ''
    if (!archivo || ocupado) return
    setErrorPanel(null)
    setAviso('')
    const tamano = errorTamanoSesion(archivo.size)
    if (tamano !== null) {
      setErrorPanel(new ErrorApi(tamano, 0))
      focoPendiente.current = 'importar'
      return
    }
    setOcupado(true)
    try {
      let contenido: unknown
      try {
        contenido = JSON.parse(await archivo.text())
      } catch {
        throw new ErrorApi(MENSAJE_SESION_ILEGIBLE, 0)
      }
      const nueva = await api.importarSesion(contenido)
      setAviso(`Se importó la sesión «${nueva.nombre}».`)
      sesiones.recargar()
    } catch (e) {
      setErrorPanel(comoErrorApi(e))
    } finally {
      setOcupado(false)
      focoPendiente.current = 'importar'
    }
  }

  function elegirArchivo() {
    if (ocupado) return
    setAviso('')
    setErrorSesion(null)
    entradaArchivo.current?.click()
  }

  const lista = sesiones.datos
  const idTitulo = useId()
  const idCuerpo = useId()
  const idMotivo = useId()
  const motivoAbrir = abriendo ? idMotivo : undefined

  return (
    <section className="panel" aria-labelledby={idTitulo}>
      <div className="panel-cabecera">
        <h2 id={idTitulo}>Sesiones</h2>
        <button
          type="button"
          className="boton boton-secundario solo-celular"
          aria-expanded={!plegado}
          aria-controls={idCuerpo}
          onClick={alPlegar}
        >
          {plegado ? 'Mostrar sesiones' : 'Ocultar sesiones'}
        </button>
      </div>
      <div id={idCuerpo} className="panel-cuerpo panel-cuerpo-bd" data-plegado={plegado}>
        <div role="status" className="aviso-panel">
          {aviso}
        </div>
        {abriendo && (
          <p id={idMotivo} className="solo-lectores">
            Espere: se está abriendo otra cosa.
          </p>
        )}
        {sesiones.cargando && lista === null && <Cargando texto="Cargando sesiones…" />}
        {sesiones.error && <MensajeError error={sesiones.error} alReintentar={sesiones.recargar} />}
        {errorPanel && <MensajeError error={errorPanel} />}
        {exportacion.error && <MensajeError error={exportacion.error} />}
        {exportacion.ocupado && <Cargando texto="Preparando la descarga…" />}
        {lista !== null && lista.length === 0 && (
          <Vacio>No hay sesiones guardadas. Abra un archivo y pulse Guardar sesión, o importe una sesión exportada.</Vacio>
        )}
        {lista !== null && lista.length > 0 && (
          <ul className="lista-conexiones">
            {lista.map((s) => (
              <li key={s.id} className="conexion">
                <p className="archivo-nombre">
                  {s.nombre}
                  {s.importada && <span className="etiqueta etiqueta-sesion">Importada</span>}
                </p>
                <p className="archivo-meta">
                  {s.origen} · {textoPasos(s.pasos)} · {fechaSesion(s.actualizada)}
                </p>
                <div className="acciones-conexion">
                  <button
                    type="button"
                    className="boton boton-secundario"
                    aria-disabled={abriendo}
                    aria-describedby={motivoAbrir}
                    ref={(el) => {
                      botones.current[`abrir:${s.id}`] = el
                    }}
                    onClick={() => pedirAbrir(s)}
                  >
                    Abrir <span className="solo-lectores">{s.nombre}</span>
                  </button>
                  <button
                    type="button"
                    className="boton boton-secundario"
                    ref={(el) => {
                      botones.current[`renombrar:${s.id}`] = el
                    }}
                    onClick={() => empezar('renombrar', s)}
                  >
                    Renombrar <span className="solo-lectores">{s.nombre}</span>
                  </button>
                  <button type="button" className="boton boton-secundario" aria-disabled={exportacion.ocupado} onClick={() => exportar(s)}>
                    Exportar <span className="solo-lectores">{s.nombre}</span>
                  </button>
                  <button
                    type="button"
                    className="boton boton-secundario"
                    ref={(el) => {
                      botones.current[`borrar:${s.id}`] = el
                    }}
                    onClick={() => empezar('borrar', s)}
                  >
                    Borrar <span className="solo-lectores">{s.nombre}</span>
                  </button>
                </div>
                {edicion?.tipo === 'renombrar' && edicion.id === s.id && (
                  <form
                    className="formulario-sesion"
                    aria-label={`Renombrar la sesión ${s.nombre}`}
                    noValidate
                    onSubmit={(e) => void renombrar(e, s)}
                    onKeyDown={(e) => {
                      if (e.key === 'Escape') {
                        e.stopPropagation()
                        cancelar(s)
                      }
                    }}
                  >
                    <CampoNombre
                      etiqueta="Nuevo nombre"
                      valor={nombre}
                      error={errorNombre || (errorSesion?.id === s.id ? errorSesion.error.detalle : '')}
                      refCampo={campoNombre}
                      alCambiar={(v) => {
                        setNombre(v)
                        setErrorNombre('')
                        setErrorSesion(null)
                      }}
                    />
                    <div className="acciones-conexion">
                      <button type="submit" className="boton" aria-disabled={ocupado}>
                        Guardar nombre
                      </button>
                      <button type="button" className="boton boton-secundario" onClick={() => cancelar(s)}>
                        Cancelar
                      </button>
                    </div>
                  </form>
                )}
                {edicion?.tipo === 'abrir' && edicion.id === s.id && (
                  <div
                    className="confirmacion confirmacion-abrir"
                    role="group"
                    aria-labelledby={`confirmar-${s.id}`}
                    onKeyDown={(e) => {
                      if (e.key === 'Escape') {
                        e.stopPropagation()
                        cancelar(s)
                      }
                    }}
                  >
                    <p id={`confirmar-${s.id}`}>
                      {`Esta sesión viene de un archivo importado. Se abrirá ${s.origen} y ${frasePasos(s.pasos)}.${textoConsultasSQL(s.consultas_sql)} ¿Abrirla?`}
                    </p>
                    <div className="acciones-conexion">
                      <button type="button" className="boton" aria-disabled={abriendo} onClick={() => confirmarAbrir(s)}>
                        Sí, abrir
                      </button>
                      <button type="button" className="boton boton-secundario" ref={botonCancelar} onClick={() => cancelar(s)}>
                        Cancelar
                      </button>
                    </div>
                  </div>
                )}
                {edicion?.tipo === 'borrar' && edicion.id === s.id && (
                  <div
                    className="confirmacion"
                    role="group"
                    aria-labelledby={`confirmar-${s.id}`}
                    onKeyDown={(e) => {
                      if (e.key === 'Escape') {
                        e.stopPropagation()
                        cancelar(s)
                      }
                    }}
                  >
                    <p id={`confirmar-${s.id}`}>
                      ¿Borrar la sesión «{s.nombre}»? Los archivos y las bases de datos no se modifican.
                    </p>
                    <div className="acciones-conexion">
                      <button type="button" className="boton" aria-disabled={ocupado} onClick={() => void borrar(s)}>
                        Sí, borrar
                      </button>
                      <button type="button" className="boton boton-secundario" ref={botonCancelar} onClick={() => cancelar(s)}>
                        Cancelar
                      </button>
                    </div>
                  </div>
                )}
                {errorSesion?.id === s.id && edicion?.tipo !== 'renombrar' && <MensajeError error={errorSesion.error} />}
              </li>
            ))}
          </ul>
        )}
        <button
          type="button"
          className="boton boton-secundario"
          ref={botonImportar}
          aria-disabled={ocupado}
          onClick={elegirArchivo}
        >
          Importar sesión
        </button>
        <input
          ref={entradaArchivo}
          type="file"
          accept=".json,application/json"
          hidden
          tabIndex={-1}
          aria-label="Archivo de sesión (.json)"
          onChange={(e) => void importar(e.target.files?.[0])}
        />
      </div>
    </section>
  )
}

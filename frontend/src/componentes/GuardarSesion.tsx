import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, ErrorApi, MENSAJE_SIN_CONEXION } from '../api/cliente.ts'
import { validarNombreSesion } from '../lib/sesiones.ts'
import { CampoNombre } from './CampoNombre.tsx'
import { MensajeError } from './Estado.tsx'

/** Guarda lo abierto y sus pasos como una sesión con el nombre que se escriba. */
export function GuardarSesion({ nombreSugerido, alGuardar }: { nombreSugerido: string; alGuardar: () => void }) {
  const [abierto, setAbierto] = useState(false)
  const [nombre, setNombre] = useState('')
  const [errorNombre, setErrorNombre] = useState('')
  const [error, setError] = useState<ErrorApi | null>(null)
  const [ocupado, setOcupado] = useState(false)
  const [aviso, setAviso] = useState('')
  const boton = useRef<HTMLButtonElement>(null)
  const campo = useRef<HTMLInputElement>(null)
  // Tras cerrar el formulario el foco vuelve al botón que lo abrió, cuando ya está dibujado.
  const devolverFoco = useRef(false)

  useEffect(() => {
    if (abierto) campo.current?.focus()
    else if (devolverFoco.current) {
      boton.current?.focus()
      devolverFoco.current = false
    }
  }, [abierto])

  function abrirFormulario() {
    setNombre(nombreSugerido)
    setErrorNombre('')
    setError(null)
    setAviso('')
    setAbierto(true)
  }

  function cerrar() {
    devolverFoco.current = true
    setAbierto(false)
  }

  async function guardar(evento: FormEvent) {
    evento.preventDefault()
    if (ocupado) return
    const revisado = validarNombreSesion(nombre)
    if (revisado.error !== null) {
      setErrorNombre(revisado.error)
      campo.current?.focus()
      return
    }
    setOcupado(true)
    setError(null)
    try {
      const sesion = await api.guardarSesion(revisado.nombre)
      setAviso(`Se guardó la sesión «${sesion.nombre}».`)
      alGuardar()
      cerrar()
    } catch (e) {
      setError(e instanceof ErrorApi ? e : new ErrorApi(MENSAJE_SIN_CONEXION, 0))
    } finally {
      setOcupado(false)
    }
  }

  return (
    <div className="guardar-sesion">
      {!abierto && (
        <button type="button" className="boton boton-secundario" ref={boton} onClick={abrirFormulario}>
          Guardar sesión
        </button>
      )}
      {abierto && (
        <form
          className="formulario-sesion"
          aria-label="Guardar sesión"
          noValidate
          onSubmit={(e) => void guardar(e)}
          onKeyDown={(e) => {
            if (e.key === 'Escape') cerrar()
          }}
        >
          <CampoNombre etiqueta="Nombre de la sesión" valor={nombre} error={errorNombre} refCampo={campo} alCambiar={(v) => {
            setNombre(v)
            setErrorNombre('')
          }} />
          <div className="acciones-conexion">
            <button type="submit" className="boton" aria-disabled={ocupado}>
              Guardar
            </button>
            <button type="button" className="boton boton-secundario" onClick={cerrar}>
              Cancelar
            </button>
          </div>
        </form>
      )}
      <div role="status" className="aviso-panel">
        {aviso}
      </div>
      {error && <MensajeError error={error} />}
    </div>
  )
}

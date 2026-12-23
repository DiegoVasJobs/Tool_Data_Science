import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { api, ErrorApi, MENSAJE_SIN_CONEXION } from '../api/cliente.ts'
import type { Conexion, Motor, NuevaConexion } from '../api/tipos.ts'
import {
  MOTORES,
  NOMBRE_MOTOR,
  SERVIDOR_POR_DEFECTO,
  puertoAlCambiarMotor,
  puertoPorDefecto,
  validarPuerto,
} from '../lib/conexion.ts'
import { Cargando } from './Estado.tsx'

type Campo = 'nombre' | 'servidor' | 'puerto' | 'base' | 'usuario'
type Errores = Partial<Record<Campo, string>>
type Resultado = { tipo: 'ok'; texto: string } | { tipo: 'error'; texto: string } | null

interface Props {
  alGuardar: (conexion: Conexion) => void
  alCancelar: () => void
}

function textoDeError(e: unknown): string {
  return e instanceof ErrorApi ? e.detalle : MENSAJE_SIN_CONEXION
}

export function FormularioConexion({ alGuardar, alCancelar }: Props) {
  const id = useId()
  const [nombre, setNombre] = useState('')
  const [motor, setMotor] = useState<Motor>('postgresql')
  const [servidor, setServidor] = useState(SERVIDOR_POR_DEFECTO)
  const [puerto, setPuerto] = useState(puertoPorDefecto('postgresql'))
  const [puertoEscrito, setPuertoEscrito] = useState(false)
  const [base, setBase] = useState('')
  const [usuario, setUsuario] = useState('')
  // La contraseña vive solo en este estado local: se vacía al guardar, al cancelar y al cerrarse el formulario.
  const [contrasena, setContrasena] = useState('')
  const [errores, setErrores] = useState<Errores>({})
  const [ocupado, setOcupado] = useState<'probando' | 'guardando' | null>(null)
  const [resultado, setResultado] = useState<Resultado>(null)
  const campos = useRef<Partial<Record<Campo, HTMLInputElement | null>>>({})

  const activo = useRef(true)
  useEffect(() => {
    activo.current = true
    campos.current.nombre?.focus()
    return () => {
      activo.current = false
    }
  }, [])

  /** Valida y devuelve el cuerpo; si hay errores los muestra y lleva el foco al primero. */
  function validar(): NuevaConexion | null {
    const nuevos: Errores = {}
    if (nombre.trim() === '') nuevos.nombre = 'Escriba un nombre para reconocer la conexión.'
    if (servidor.trim() === '') nuevos.servidor = 'Escriba el servidor.'
    const p = validarPuerto(puerto)
    if (p.error !== undefined) nuevos.puerto = p.error
    if (base.trim() === '') nuevos.base = 'Escriba el nombre de la base de datos.'
    if (usuario.trim() === '') nuevos.usuario = 'Escriba el usuario.'
    setErrores(nuevos)
    const primero = (['nombre', 'servidor', 'puerto', 'base', 'usuario'] as const).find((c) => nuevos[c] !== undefined)
    if (primero !== undefined || p.valor === undefined) {
      if (primero) campos.current[primero]?.focus()
      return null
    }
    return {
      nombre: nombre.trim(),
      motor,
      servidor: servidor.trim(),
      puerto: p.valor,
      base: base.trim(),
      usuario: usuario.trim(),
      contrasena: contrasena === '' ? null : contrasena,
    }
  }

  async function probar() {
    if (ocupado) return
    const cuerpo = validar()
    if (cuerpo === null) return
    setOcupado('probando')
    setResultado(null)
    try {
      const r = await api.probarConexion(cuerpo)
      if (activo.current) setResultado({ tipo: 'ok', texto: r.mensaje })
    } catch (e) {
      if (activo.current) setResultado({ tipo: 'error', texto: textoDeError(e) })
    } finally {
      if (activo.current) setOcupado(null)
    }
  }

  async function guardar(evento: FormEvent) {
    evento.preventDefault()
    if (ocupado) return
    const cuerpo = validar()
    if (cuerpo === null) return
    setOcupado('guardando')
    setResultado(null)
    try {
      const conexion = await api.crearConexion(cuerpo)
      setContrasena('')
      if (activo.current) alGuardar(conexion)
    } catch (e) {
      if (activo.current) {
        setResultado({ tipo: 'error', texto: textoDeError(e) })
        setOcupado(null)
      }
    }
  }

  function cancelar() {
    setContrasena('')
    alCancelar()
  }

  function campo(c: Campo, etiqueta: string, valor: string, cambiar: (v: string) => void, extra?: { inputMode?: 'numeric'; autoComplete?: string }) {
    const idCampo = `${id}-${c}`
    return (
      <div className="campo">
        <label htmlFor={idCampo}>{etiqueta}</label>
        <input
          id={idCampo}
          ref={(el) => {
            campos.current[c] = el
          }}
          type="text"
          value={valor}
          autoComplete={extra?.autoComplete ?? 'off'}
          inputMode={extra?.inputMode}
          spellCheck={false}
          aria-invalid={errores[c] !== undefined}
          aria-describedby={errores[c] !== undefined ? `${idCampo}-error` : undefined}
          onChange={(e) => cambiar(e.target.value)}
        />
        {errores[c] !== undefined && (
          <p id={`${idCampo}-error`} className="error-campo">
            {errores[c]}
          </p>
        )}
      </div>
    )
  }

  return (
    <form className="formulario-conexion" onSubmit={(e) => void guardar(e)} noValidate aria-labelledby={`${id}-titulo`}>
      <h3 id={`${id}-titulo`}>Nueva conexión</h3>
      {campo('nombre', 'Nombre', nombre, setNombre)}
      <div className="campo">
        <label htmlFor={`${id}-motor`}>Tipo de base de datos</label>
        <select
          id={`${id}-motor`}
          value={motor}
          onChange={(e) => {
            const nuevo = e.target.value as Motor
            setMotor(nuevo)
            setPuerto((actual) => puertoAlCambiarMotor(nuevo, actual, puertoEscrito))
          }}
        >
          {MOTORES.map((m) => (
            <option key={m} value={m}>
              {NOMBRE_MOTOR[m]}
            </option>
          ))}
        </select>
      </div>
      {campo('servidor', 'Servidor', servidor, setServidor)}
      {campo('puerto', 'Puerto', puerto, (v) => {
        setPuerto(v)
        setPuertoEscrito(true)
      }, { inputMode: 'numeric' })}
      {campo('base', 'Base de datos', base, setBase)}
      {campo('usuario', 'Usuario', usuario, setUsuario, { autoComplete: 'off' })}
      <div className="campo">
        <label htmlFor={`${id}-contrasena`}>Contraseña</label>
        <input
          id={`${id}-contrasena`}
          type="password"
          autoComplete="new-password"
          value={contrasena}
          onChange={(e) => setContrasena(e.target.value)}
        />
      </div>
      <p className="nota">La herramienta solo lee. La contraseña se guarda en el almacén de credenciales de Windows.</p>
      {motor === 'sqlserver' && <p className="nota">En SQL Server use un usuario con permiso solo de lectura.</p>}
      <div className="acciones-formulario">
        <button type="button" className="boton boton-secundario" aria-disabled={ocupado !== null} onClick={() => void probar()}>
          Probar
        </button>
        <button type="submit" className="boton" aria-disabled={ocupado !== null}>
          Guardar
        </button>
        <button type="button" className="boton boton-secundario" onClick={cancelar}>
          Cancelar
        </button>
      </div>
      {/* Región permanente: el resultado correcto se anuncia al cambiar su texto; el error tiene su propio role="alert". */}
      <div role="status">
        {ocupado === 'probando' && <Cargando texto="Probando la conexión…" />}
        {ocupado === 'guardando' && <Cargando texto="Guardando…" />}
        {resultado?.tipo === 'ok' && <p className="resultado-ok">{resultado.texto}</p>}
      </div>
      {resultado?.tipo === 'error' && (
        <div className="estado estado-error" role="alert">
          <p>
            <strong>Error:</strong> {resultado.texto}
          </p>
        </div>
      )}
    </form>
  )
}

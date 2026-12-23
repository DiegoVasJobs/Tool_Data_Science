import { useEffect, useId, useRef, useState, type FormEvent, type Ref } from 'react'
import { api, ErrorApi, MENSAJE_SIN_CONEXION } from '../api/cliente.ts'
import type { Conexion, Motor, NuevaConexion } from '../api/tipos.ts'
import {
  MOTORES,
  NOMBRE_MOTOR,
  SERVIDOR_POR_DEFECTO,
  cifradoPosible,
  esServidorLocal,
  opcionesCifrado,
  type Cifrado,
  puertoAlCambiarMotor,
  puertoPorDefecto,
  validarPuerto,
  validarServidor,
} from '../lib/conexion.ts'
import { Cargando } from './Estado.tsx'

type Campo = 'nombre' | 'servidor' | 'puerto' | 'base' | 'usuario'
type Errores = Partial<Record<Campo, string>>
type Resultado = { tipo: 'ok'; texto: string; aviso: string | null } | { tipo: 'error'; texto: string } | null

interface Props {
  alGuardar: (conexion: Conexion) => void
  alCancelar: () => void
  /** Referencia al encabezado: el panel le lleva el foco si la lista cambia con el formulario abierto. */
  refTitulo?: Ref<HTMLHeadingElement>
}

function textoDeError(e: unknown): string {
  return e instanceof ErrorApi ? e.detalle : MENSAJE_SIN_CONEXION
}

export function FormularioConexion({ alGuardar, alCancelar, refTitulo }: Props) {
  const id = useId()
  const [nombre, setNombre] = useState('')
  const [motor, setMotor] = useState<Motor>('postgresql')
  const [servidor, setServidor] = useState(SERVIDOR_POR_DEFECTO)
  const [puerto, setPuerto] = useState(puertoPorDefecto('postgresql'))
  const [puertoEscrito, setPuertoEscrito] = useState(false)
  const [base, setBase] = useState('')
  const [usuario, setUsuario] = useState('')
  const [cifrado, setCifrado] = useState<Cifrado>('verificado')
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

  // Si el motor o el servidor cambian y la opción elegida ya no es posible, se usa la cifrada que queda.
  const cifradoEfectivo = cifradoPosible(motor, servidor, cifrado)

  /** Valida y devuelve el cuerpo; si hay errores los muestra y lleva el foco al primero. */
  function validar(): NuevaConexion | null {
    const nuevos: Errores = {}
    if (nombre.trim() === '') nuevos.nombre = 'Escriba un nombre para reconocer la conexión.'
    const errorServidor = validarServidor(servidor, motor)
    if (errorServidor !== undefined) nuevos.servidor = errorServidor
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
      cifrado: cifradoEfectivo,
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
      if (activo.current) setResultado({ tipo: 'ok', texto: r.mensaje, aviso: r.aviso ?? null })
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

  function campo(
    c: Campo,
    etiqueta: string,
    valor: string,
    cambiar: (v: string) => void,
    extra?: { inputMode?: 'numeric'; autoComplete?: string; ayuda?: string },
  ) {
    const idCampo = `${id}-${c}`
    const descritoPor = [extra?.ayuda !== undefined ? `${idCampo}-ayuda` : null, errores[c] !== undefined ? `${idCampo}-error` : null]
      .filter((x) => x !== null)
      .join(' ')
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
          aria-required="true"
          aria-invalid={errores[c] !== undefined}
          aria-describedby={descritoPor === '' ? undefined : descritoPor}
          onChange={(e) => {
            cambiar(e.target.value)
            // Con datos nuevos, el resultado de la última prueba ya no vale.
            setResultado(null)
            // Al corregir un campo, su error deja de valer.
            setErrores((previos) => {
              if (previos[c] === undefined) return previos
              const resto = { ...previos }
              delete resto[c]
              return resto
            })
          }}
        />
        {extra?.ayuda !== undefined && (
          <p id={`${idCampo}-ayuda`} className="nota">
            {extra.ayuda}
          </p>
        )}
        {errores[c] !== undefined && (
          <p id={`${idCampo}-error`} className="error-campo">
            {errores[c]}
          </p>
        )}
      </div>
    )
  }

  // En el panel lateral con desplazamiento el resultado queda debajo de los botones: se lleva a la vista.
  const zonaResultado = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (resultado !== null || ocupado !== null) zonaResultado.current?.scrollIntoView?.({ block: 'nearest' })
  }, [resultado, ocupado])

  return (
    <form className="formulario-conexion" onSubmit={(e) => void guardar(e)} noValidate aria-labelledby={`${id}-titulo`}>
      <h3 id={`${id}-titulo`} ref={refTitulo} tabIndex={-1}>
        Nueva conexión
      </h3>
      <p className="nota">Todos los campos son obligatorios, menos la contraseña.</p>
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
      }, { inputMode: 'numeric', ayuda: 'Si no lo sabe, deje el número que aparece.' })}
      {campo('base', 'Base de datos', base, setBase)}
      {campo('usuario', 'Usuario', usuario, setUsuario, { autoComplete: 'off' })}
      <div className="campo">
        <label htmlFor={`${id}-contrasena`}>Contraseña (opcional)</label>
        <input
          id={`${id}-contrasena`}
          type="password"
          autoComplete="new-password"
          value={contrasena}
          onChange={(e) => setContrasena(e.target.value)}
        />
      </div>
      <div className="campo">
        <label htmlFor={`${id}-cifrado`}>Cifrado de la conexión</label>
        <select
          id={`${id}-cifrado`}
          aria-describedby={`${id}-cifrado-ayuda`}
          value={cifradoEfectivo}
          onChange={(e) => setCifrado(e.target.value as Cifrado)}
        >
          {opcionesCifrado(motor, servidor).map((o) => (
            <option key={o.valor} value={o.valor}>
              {o.texto}
            </option>
          ))}
        </select>
        <p id={`${id}-cifrado-ayuda`} className="nota">
          El cifrado protege la contraseña y los datos mientras viajan por la red hasta el servidor.
        </p>
      </div>
      {/* Región permanente: las notas del cifrado se anuncian al aparecer. */}
      <div role="status">
        {esServidorLocal(servidor) && (
          <p className="nota">
            En este equipo los datos no pasan por la red: el cifrado no hace falta. Si esa dirección es un túnel o un reenvío hacia otro
            equipo, ese tramo no queda cifrado por esta herramienta.
          </p>
        )}
        {motor === 'sqlserver' && !esServidorLocal(servidor) && cifradoEfectivo !== 'sin_cifrado' && (
          <p className="nota">SQL Server no permite comprobar el certificado desde esta herramienta: la conexión se cifra sin comprobarlo.</p>
        )}
        {cifradoEfectivo === 'sin_cifrado' && !esServidorLocal(servidor) && (
          <p className="advertencia">
            <strong>Advertencia:</strong> La contraseña y los datos pueden viajar sin cifrar. Úselo solo en redes de confianza.
          </p>
        )}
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
      <div ref={zonaResultado}>
        <div role="status">
          {ocupado === 'probando' && <Cargando texto="Probando la conexión…" />}
          {ocupado === 'guardando' && <Cargando texto="Guardando…" />}
          {resultado?.tipo === 'ok' && <p className="resultado-ok">{resultado.texto}</p>}
          {resultado?.tipo === 'ok' && resultado.aviso !== null && (
            <p className="resultado-aviso">
              <strong>Advertencia:</strong> {resultado.aviso}
            </p>
          )}
        </div>
        {resultado?.tipo === 'error' && (
          <div className="estado estado-error" role="alert">
            <p>
              <strong>Error:</strong> {resultado.texto}
            </p>
          </div>
        )}
      </div>
    </form>
  )
}

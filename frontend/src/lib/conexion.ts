// Lógica pura de las conexiones a bases de datos: valores por defecto, validación y filtros.
import type { Conexion, Motor, NuevaConexion, TablaBD } from '../api/tipos.ts'

export const MOTORES: Motor[] = ['postgresql', 'mysql', 'sqlserver']

export const NOMBRE_MOTOR: Record<Motor, string> = {
  postgresql: 'PostgreSQL',
  mysql: 'MySQL o MariaDB',
  sqlserver: 'SQL Server',
}

const PUERTO_POR_DEFECTO: Record<Motor, number> = { postgresql: 5432, mysql: 3306, sqlserver: 1433 }

export const SERVIDOR_POR_DEFECTO = '127.0.0.1'
export const FILAS_POR_DEFECTO = 1_000_000
/** Máximo de filas que acepta el backend en "una parte". */
export const FILAS_MAXIMO = 1_000_000_000

export type Cifrado = NuevaConexion['cifrado']

export const OPCIONES_CIFRADO: { valor: Cifrado; texto: string }[] = [
  { valor: 'verificado', texto: 'Cifrada y comprobada' },
  { valor: 'sin_verificar', texto: 'Cifrada sin comprobar' },
  { valor: 'sin_cifrado', texto: 'Sin cifrar' },
]

const TEXTO_CIFRADO: Record<Cifrado, string> = {
  verificado: 'cifrada',
  sin_verificar: 'cifrada sin certificado',
  sin_cifrado: 'sin cifrar',
}

/** IPv4 con cuatro números de 0 a 255. */
function octetos(texto: string): number[] | null {
  const partes = texto.split('.')
  if (partes.length !== 4 || !partes.every((p) => /^\d{1,3}$/.test(p))) return null
  const n = partes.map(Number)
  return n.every((x) => x <= 255) ? n : null
}

/** Grupos de 16 bits de una IPv6 (con «::» y con una IPv4 al final), o null si no es válida. */
function gruposIPv6(texto: string): number[] | null {
  let t = texto
  let cola: number[] = []
  const ultimo = t.lastIndexOf(':')
  if (t.slice(ultimo + 1).includes('.')) {
    const v4 = octetos(t.slice(ultimo + 1))
    if (v4 === null) return null
    cola = [v4[0] * 256 + v4[1], v4[2] * 256 + v4[3]]
    t = t.slice(0, ultimo + 1) + '0'
  }
  const mitades = t.split('::')
  if (mitades.length > 2) return null
  const leer = (m: string) => (m === '' ? [] : m.split(':'))
  const izq = leer(mitades[0])
  const der = mitades.length === 2 ? leer(mitades[1]) : []
  if (![...izq, ...der].every((g) => /^[0-9a-f]{1,4}$/.test(g))) return null
  if (cola.length > 0) (der.length > 0 ? der : izq).pop()
  const faltan = 8 - cola.length - izq.length - der.length
  if (mitades.length === 1 ? faltan !== 0 : faltan < 0) return null
  return [...izq.map((g) => parseInt(g, 16)), ...Array<number>(faltan).fill(0), ...der.map((g) => parseInt(g, 16)), ...cola]
}

/**
 * El servidor es este mismo equipo: los datos no pasan por la red. Misma regla que `es_local` del
 * backend: «localhost» (con un punto final opcional), 127.0.0.0/8, ::1 y ::ffff:127.x.x.x.
 */
export function esServidorLocal(servidor: string): boolean {
  let s = servidor.trim().toLowerCase()
  if (s.endsWith('.')) s = s.slice(0, -1)
  if (s === 'localhost') return true
  const v4 = octetos(s)
  if (v4 !== null) return v4[0] === 127
  const g = gruposIPv6(s)
  if (g === null) return false
  if (g.slice(0, 7).every((x) => x === 0) && g[7] === 1) return true // ::1
  return g.slice(0, 5).every((x) => x === 0) && g[5] === 0xffff && g[6] >> 8 === 127 // ::ffff:127.x.x.x
}

/**
 * Opciones de cifrado que el driver puede cumplir. SQL Server (FreeTDS) cifra pero no comprueba
 * el certificado: con un servidor remoto no se ofrece «con certificado comprobado».
 */
export function opcionesCifrado(motor: Motor, servidor: string): { valor: Cifrado; texto: string }[] {
  if (esServidorLocal(servidor)) return OPCIONES_CIFRADO // en este equipo ninguna hace falta: sin «recomendada»
  if (motor === 'sqlserver') return OPCIONES_CIFRADO.filter((o) => o.valor !== 'verificado')
  return OPCIONES_CIFRADO.map((o) => (o.valor === 'verificado' ? { ...o, texto: `${o.texto} (recomendada)` } : o))
}

/** El cifrado elegido si está entre las opciones posibles; si no, la opción cifrada que queda. */
export function cifradoPosible(motor: Motor, servidor: string, elegido: Cifrado): Cifrado {
  return opcionesCifrado(motor, servidor).some((o) => o.valor === elegido) ? elegido : 'sin_verificar'
}

const PATRON_SERVIDOR = /^[A-Za-z0-9:][A-Za-z0-9.\-:]*$/

/** Devuelve el mensaje de error del servidor, o `undefined` si es válido. */
export function validarServidor(texto: string, motor?: Motor): string | undefined {
  const t = texto.trim()
  if (t === '') return 'Escriba el servidor.'
  if (!PATRON_SERVIDOR.test(t)) return 'Escriba solo el nombre del equipo o su dirección, sin espacios, comas ni barras.'
  // pymssql arma «servidor:puerto»: con una dirección IPv6 es ambiguo (el backend también lo rechaza).
  if (motor === 'sqlserver' && t.includes(':')) return 'En SQL Server escriba el nombre del equipo o una dirección IPv4.'
  return undefined
}

export function puertoPorDefecto(motor: Motor): string {
  return String(PUERTO_POR_DEFECTO[motor])
}

/** Puerto que muestra el formulario al cambiar de motor: el del nuevo motor, salvo que la persona ya escribió uno. */
export function puertoAlCambiarMotor(motorNuevo: Motor, puertoActual: string, puertoEscrito: boolean): string {
  return puertoEscrito ? puertoActual : puertoPorDefecto(motorNuevo)
}

export function descripcionConexion(c: Pick<Conexion, 'motor' | 'servidor' | 'puerto' | 'base' | 'cifrado'>): string {
  return `${NOMBRE_MOTOR[c.motor]} · ${c.servidor}:${c.puerto}/${c.base} · ${TEXTO_CIFRADO[c.cifrado]}`
}

export type ResultadoFilas = { valor: number; error?: undefined } | { valor?: undefined; error: string }

/** Valida el texto de "primeras N filas": entero de 1 hasta el máximo del backend. */
export function validarFilas(texto: string): ResultadoFilas {
  const t = texto.trim()
  if (t === '') return { error: 'Escriba cuántas filas cargar.' }
  if (/^-?\d+$/.test(t)) {
    const n = Number(t)
    if (n < 1) return { error: 'El mínimo es 1 fila.' }
    if (n > FILAS_MAXIMO) return { error: 'El número es demasiado grande: el máximo es 1.000.000.000 de filas.' }
    return { valor: n }
  }
  if (/^-?\d+[.,]\d+$/.test(t)) return { error: 'Escriba un número entero, sin decimales.' }
  return { error: 'Escriba solo dígitos, sin puntos, comas ni letras.' }
}

export type ResultadoPuerto = { valor: number; error?: undefined } | { valor?: undefined; error: string }

export function validarPuerto(texto: string): ResultadoPuerto {
  const t = texto.trim()
  if (!/^\d+$/.test(t)) return { error: 'Escriba un número de puerto entre 1 y 65535.' }
  const n = Number(t)
  if (n < 1 || n > 65535) return { error: 'Escriba un número de puerto entre 1 y 65535.' }
  return { valor: n }
}

/** Texto de la tabla en las listas: con el esquema visible. */
export function etiquetaTablaBD(t: TablaBD): string {
  return `${t.esquema}.${t.nombre}`
}

/** Filtra por texto (sin distinguir mayúsculas) sobre "esquema.nombre". */
export function filtrarTablas(tablas: TablaBD[], texto: string): TablaBD[] {
  const buscado = texto.trim().toLowerCase()
  if (buscado === '') return tablas
  return tablas.filter((t) => etiquetaTablaBD(t).toLowerCase().includes(buscado))
}

export type ModoCarga = 'completa' | 'parte'

/** Cuerpo de `POST /api/dataset/bd`: en modo "completa" no se envía `filas`. */
export function cuerpoAbrirBD(conexionId: string, tabla: TablaBD, modo: ModoCarga, filas?: number) {
  const base = { conexion_id: conexionId, esquema: tabla.esquema, tabla: tabla.nombre, modo }
  return modo === 'parte' && filas !== undefined ? { ...base, filas } : base
}

// Lógica pura de las conexiones a bases de datos: valores por defecto, validación y filtros.
import type { Conexion, Motor, TablaBD } from '../api/tipos.ts'

export const MOTORES: Motor[] = ['postgresql', 'mysql', 'sqlserver']

export const NOMBRE_MOTOR: Record<Motor, string> = {
  postgresql: 'PostgreSQL',
  mysql: 'MySQL o MariaDB',
  sqlserver: 'SQL Server',
}

const PUERTO_POR_DEFECTO: Record<Motor, number> = { postgresql: 5432, mysql: 3306, sqlserver: 1433 }

export const SERVIDOR_POR_DEFECTO = '127.0.0.1'
export const FILAS_POR_DEFECTO = 1_000_000

export function puertoPorDefecto(motor: Motor): string {
  return String(PUERTO_POR_DEFECTO[motor])
}

/** Puerto que muestra el formulario al cambiar de motor: el del nuevo motor, salvo que la persona ya escribió uno. */
export function puertoAlCambiarMotor(motorNuevo: Motor, puertoActual: string, puertoEscrito: boolean): string {
  return puertoEscrito ? puertoActual : puertoPorDefecto(motorNuevo)
}

export function descripcionConexion(c: Pick<Conexion, 'motor' | 'servidor' | 'puerto' | 'base'>): string {
  return `${NOMBRE_MOTOR[c.motor]} · ${c.servidor}:${c.puerto}/${c.base}`
}

export type ResultadoFilas = { valor: number; error?: undefined } | { valor?: undefined; error: string }

/** Valida el texto de "primeras N filas": entero de 1 en adelante. */
export function validarFilas(texto: string): ResultadoFilas {
  const t = texto.trim()
  if (t === '') return { error: 'Escriba cuántas filas cargar.' }
  if (/^-?\d+$/.test(t)) {
    const n = Number(t)
    if (n < 1) return { error: 'El mínimo es 1 fila.' }
    if (!Number.isSafeInteger(n)) return { error: 'El número es demasiado grande.' }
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

// Lógica pura de las sesiones guardadas: nombres, tamaño del archivo importado, textos y origen reabierto.
import type { Archivo, ContenidoSesion } from '../api/tipos.ts'

/** Lo que está abierto: un archivo de la carpeta de datos o una tabla de una base en un servidor. */
export type Origen = { tipo: 'archivo'; archivoId: string; formato: Archivo['formato'] } | { tipo: 'bd'; conexionId: string }

/** Tamaño máximo de un archivo de sesión (el mismo tope que aplica el servidor). */
export const MAX_BYTES_SESION = 1_000_000

export const MENSAJE_SESION_GRANDE =
  'El archivo pesa más de 1 MB, así que no es una sesión guardada por esta herramienta. Elija otro archivo.'
export const MENSAJE_SESION_ILEGIBLE =
  'No se pudo leer el archivo como una sesión: no tiene el formato de la herramienta. Elija un archivo de sesión exportado desde aquí.'
export const MENSAJE_NOMBRE_VACIO = 'Escriba un nombre para la sesión.'

/** Nombre sin espacios sobrantes, o el motivo por el que no sirve. */
export function validarNombreSesion(texto: string): { nombre: string; error: null } | { nombre: null; error: string } {
  const nombre = texto.trim()
  return nombre === '' ? { nombre: null, error: MENSAJE_NOMBRE_VACIO } : { nombre, error: null }
}

/** Texto de error si el archivo no se debe enviar por su tamaño; null si está bien. */
export function errorTamanoSesion(bytes: number): string | null {
  return bytes > MAX_BYTES_SESION ? MENSAJE_SESION_GRANDE : null
}

/** «Sin pasos», «1 paso» o «N pasos». */
export function textoPasos(cantidad: number): string {
  if (cantidad === 0) return 'Sin pasos'
  return cantidad === 1 ? '1 paso' : `${cantidad} pasos`
}

/** Frase de la confirmación con las consultas SQL que trae una sesión; vacía si no trae. */
export function textoConsultasSQL(cantidad: number): string {
  if (cantidad === 0) return ''
  return cantidad === 1 ? ' Incluye 1 consulta SQL escrita a mano.' : ` Incluye ${cantidad} consultas SQL escritas a mano.`
}

const fechaHora = new Intl.DateTimeFormat('es', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })

/** Fecha y hora locales de una marca ISO; si no es válida, el mismo texto. */
export function fechaSesion(iso: string): string {
  const fecha = new Date(iso)
  return Number.isNaN(fecha.getTime()) ? iso : fechaHora.format(fecha)
}

/** Texto que se anuncia y se muestra al reabrir una sesión con pasos. */
export function resumenPasosAplicados(aplicados: number, total: number): string | null {
  if (total === 0) return null
  return aplicados === total
    ? `Se aplicaron los ${total} pasos de la sesión.`
    : `Se aplicaron ${aplicados} de ${total} pasos de la sesión.`
}

/**
 * Origen del estado de la pantalla a partir del origen guardado en la sesión. `archivos` es la lista actual
 * de la carpeta, de donde sale el formato (hoja o tabla); si el archivo ya no está, el servidor habría fallado antes.
 */
export function origenDeSesion(origen: ContenidoSesion['origen'], archivos: Archivo[]): Origen {
  if (origen.tipo === 'bd') return { tipo: 'bd', conexionId: origen.conexion_id }
  const formato = archivos.find((a) => a.id === origen.archivo_id)?.formato ?? 'csv'
  return { tipo: 'archivo', archivoId: origen.archivo_id, formato }
}

// Formato de números, fechas y tamaños para mostrar en pantalla (español).
import type { Archivo, TipoColumna, Valor } from '../api/tipos.ts'

const IDIOMA = 'es'

const entero = new Intl.NumberFormat(IDIOMA, { maximumFractionDigits: 0 })
const decimal = new Intl.NumberFormat(IDIOMA, { maximumFractionDigits: 4 })
const dosDecimales = new Intl.NumberFormat(IDIOMA, { maximumFractionDigits: 2 })
const unDecimal = new Intl.NumberFormat(IDIOMA, { maximumFractionDigits: 1 })
const porcentaje = new Intl.NumberFormat(IDIOMA, { style: 'percent', maximumFractionDigits: 1 })
const fechaCorta = new Intl.DateTimeFormat(IDIOMA, { day: 'numeric', month: 'short', year: 'numeric' })

// Con Intl "es", los números de 4 cifras no llevan separador de miles ("1234"); desde 5 sí.
export function formatearEntero(n: number): string {
  return entero.format(n)
}

/** "1 fila" o "3 filas". */
export const textoFilas = (n: number) => `${entero.format(n)} ${n === 1 ? 'fila' : 'filas'}`

/** "1 columna" o "3 columnas". */
export const textoColumnas = (n: number) => `${entero.format(n)} ${n === 1 ? 'columna' : 'columnas'}`

export function formatearDecimal(n: number): string {
  return decimal.format(n)
}

export function formatearNumero(n: number): string {
  return Number.isInteger(n) ? entero.format(n) : decimal.format(n)
}

export function formatearPorcentaje(parte: number, total: number): string {
  return porcentaje.format(total === 0 ? 0 : parte / total)
}

const UNIDADES = ['B', 'KB', 'MB', 'GB', 'TB']

export function formatearTamano(bytes: number): string {
  let valor = bytes
  let i = 0
  while (valor >= 1024 && i < UNIDADES.length - 1) {
    valor /= 1024
    i += 1
  }
  const texto = i === 0 ? entero.format(valor) : unDecimal.format(valor)
  return `${texto} ${UNIDADES[i]}`
}

/** Convierte "YYYY-MM-DD" en una fecha local (sin desfase por zona horaria). Null si no es válida. */
export function fechaIsoALocal(iso: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso)
  if (!m) return null
  const fecha = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
  return Number.isNaN(fecha.getTime()) ? null : fecha
}

export function formatearFecha(iso: string): string {
  const fecha = fechaIsoALocal(iso)
  return fecha ? fechaCorta.format(fecha) : iso
}

/** Número compacto para ejes: hasta 9.999 con 2 decimales como máximo; desde 10.000 "10 mil", "2,5 M". */
export function formatearCompacto(n: number): string {
  const abs = Math.abs(n)
  if (abs >= 1e6) return `${unDecimal.format(n / 1e6)} M`
  if (abs >= 1e4) return `${unDecimal.format(n / 1e3)} mil`
  return dosDecimales.format(n)
}

/** Texto de una celda según el tipo de la columna. Null cuando el valor está vacío. */
export function formatearCelda(valor: Valor | undefined, tipo: TipoColumna): string | null {
  if (valor === null || valor === undefined) return null
  if (typeof valor === 'boolean') return valor ? 'Sí' : 'No'
  if (typeof valor === 'number') return tipo === 'entero' ? formatearEntero(valor) : formatearDecimal(valor)
  if (tipo === 'fecha') return formatearFecha(valor)
  return valor
}

export const ETIQUETA_TIPO: Record<TipoColumna, string> = {
  entero: 'Número entero',
  decimal: 'Número decimal',
  texto: 'Texto',
  fecha: 'Fecha',
  booleano: 'Sí/No',
}

/** Fecha desde milisegundos (los ejes de tiempo de los gráficos usan fechas locales). */
export function formatearFechaMs(ms: number): string {
  return fechaCorta.format(new Date(ms))
}

/** Nombre de la subdivisión elegible de un archivo: "Hoja" (Excel), "Tabla" (SQLite, DuckDB) o null si no tiene. */
export function etiquetaTabla(formato: Archivo['formato']): 'Hoja' | 'Tabla' | null {
  if (formato === 'xlsx') return 'Hoja'
  if (formato === 'sqlite' || formato === 'duckdb') return 'Tabla'
  return null
}

/** Número de valores distintos; con estimación lleva el prefijo "≈" (el texto "aproximado" lo agrega la vista). */
export function formatearUnicos(n: number, aproximado: boolean): string {
  return aproximado ? `≈ ${entero.format(n)}` : entero.format(n)
}

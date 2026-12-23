// Qué combinaciones de gráfico son válidas según el tipo de las columnas.
import type { Agregacion, Columna, TipoGrafico } from '../api/tipos.ts'

export interface Controles {
  tipo: TipoGrafico
  x: string
  /** Vacío = sin columna Y (se cuentan filas). */
  y: string
  agregacion: Agregacion
}

export const ETIQUETA_GRAFICO: Record<TipoGrafico, string> = {
  barras: 'Barras',
  lineas: 'Líneas',
  dispersion: 'Dispersión',
  histograma: 'Histograma',
}

export const ETIQUETA_AGREGACION: Record<Agregacion, string> = {
  conteo: 'Contar filas',
  suma: 'Suma',
  promedio: 'Promedio',
}

export const TIPOS_GRAFICO: TipoGrafico[] = ['barras', 'lineas', 'dispersion', 'histograma']

const esNumerica = (c: Columna) => c.tipo === 'entero' || c.tipo === 'decimal'

export function columnasX(tipo: TipoGrafico, columnas: Columna[]): Columna[] {
  switch (tipo) {
    case 'barras':
      return columnas
    case 'lineas':
      return columnas.filter((c) => esNumerica(c) || c.tipo === 'fecha')
    default:
      return columnas.filter(esNumerica)
  }
}

/** Columnas posibles para Y. Lista vacía si el tipo no usa Y. */
export function columnasY(tipo: TipoGrafico, columnas: Columna[]): Columna[] {
  return tipo === 'histograma' ? [] : columnas.filter(esNumerica)
}

export function usaYOpcional(tipo: TipoGrafico): boolean {
  return tipo === 'barras' || tipo === 'lineas'
}

export function agregacionesPermitidas(tipo: TipoGrafico, y: string): Agregacion[] {
  if (!usaYOpcional(tipo)) return []
  return y === '' ? ['conteo'] : ['suma', 'promedio']
}

/** Frase que explica qué falta cuando el tipo elegido no se puede dibujar; null si se puede. */
export function explicarFalta(tipo: TipoGrafico, columnas: Columna[]): string | null {
  const x = columnasX(tipo, columnas).length
  if (tipo === 'lineas' && x === 0) {
    return 'Para un gráfico de líneas el archivo necesita una columna de fechas o de números.'
  }
  if (tipo === 'histograma' && x === 0) {
    return 'Para un histograma el archivo necesita una columna de números.'
  }
  if (tipo === 'dispersion' && x < 2) {
    return 'Para un gráfico de dispersión el archivo necesita al menos dos columnas de números.'
  }
  return null
}

/** Ajusta los controles para que siempre sean una combinación válida. */
export function normalizarControles(c: Controles, columnas: Columna[]): Controles {
  const xs = columnasX(c.tipo, columnas)
  // En líneas se prefiere una fecha, que es lo más habitual en una serie en el tiempo.
  const preferida = c.tipo === 'lineas' ? xs.find((col) => col.tipo === 'fecha') : undefined
  const x = xs.some((col) => col.nombre === c.x) ? c.x : (preferida ?? xs[0])?.nombre ?? ''
  const ys = columnasY(c.tipo, columnas).filter((col) => col.nombre !== x || c.tipo !== 'dispersion')
  let y = ys.some((col) => col.nombre === c.y) ? c.y : ''
  if (c.tipo === 'dispersion' && y === '') y = ys[0]?.nombre ?? ''
  if (!usaYOpcional(c.tipo) && c.tipo !== 'dispersion') y = ''
  const permitidas = agregacionesPermitidas(c.tipo, y)
  const agregacion = permitidas.includes(c.agregacion) ? c.agregacion : (permitidas[0] ?? 'conteo')
  return { tipo: c.tipo, x, y, agregacion }
}

export function esValido(c: Controles, columnas: Columna[]): boolean {
  if (explicarFalta(c.tipo, columnas) !== null || c.x === '') return false
  const n = normalizarControles(c, columnas)
  return n.x === c.x && n.y === c.y && n.agregacion === c.agregacion
}

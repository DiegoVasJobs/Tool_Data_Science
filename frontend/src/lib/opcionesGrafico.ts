// Arma las opciones de ECharts a partir de la respuesta del servidor y la paleta.
// Reglas de la skill de gráficos: una sola serie y sin leyenda; barras de 24 px como máximo con
// punta redondeada de 4 px; líneas de 2 px; puntos de 8 px o más con anillo del color de la
// superficie; cuadrícula de 1 px sólida; el texto nunca usa el color de la serie.
import type { EChartsCoreOption } from 'echarts/core'
import type { Grafico, Histograma, TipoColumna, Valor } from '../api/tipos.ts'
import {
  fechaIsoALocal,
  formatearCompacto,
  formatearFecha,
  formatearFechaMs,
  formatearNumero,
} from './formato.ts'
import type { Paleta } from './paleta.ts'

export const GROSOR_MAX_BARRA = 24
export const GROSOR_LINEA = 2
export const TAMANO_PUNTO = 10
export const RADIO_BARRA = 4
/** Por debajo de este ancho (px) las barras muestran todas las etiquetas, inclinadas. */
export const ANCHO_ESTRECHO = 500
const FUENTE = 'system-ui, -apple-system, "Segoe UI", sans-serif'

export function etiquetaY(g: Grafico): string {
  if (g.tipo === 'histograma' || g.y === null) return 'Cantidad de filas'
  if (g.tipo === 'dispersion') return g.y
  return `${g.agregacion === 'suma' ? 'Suma' : 'Promedio'} de ${g.y}`
}

export function tituloGrafico(g: Grafico): string {
  switch (g.tipo) {
    case 'histograma':
      return `Distribución de ${g.x}`
    case 'dispersion':
      return `${g.y ?? ''} según ${g.x}`
    default:
      return `${etiquetaY(g)} por ${g.x}`
  }
}

const NOMBRE_TIPO: Record<Grafico['tipo'], string> = {
  barras: 'barras',
  lineas: 'líneas',
  dispersion: 'dispersión',
  histograma: 'histograma',
}

export function descripcionGrafico(g: Grafico): string {
  const n = g.puntos.length
  return `${tituloGrafico(g)}. Gráfico de ${NOMBRE_TIPO[g.tipo]} con ${formatearNumero(n)} ${n === 1 ? 'punto' : 'puntos'}. Use «Ver como tabla» para leer los valores.`
}

export const esAnchoEstrecho = (ancho: number): boolean => ancho < ANCHO_ESTRECHO

const aNumero = (v: Valor): number | null => (typeof v === 'number' ? v : null)

function textoX(v: Valor, tipoX: TipoColumna): string {
  if (v === null) return '(vacío)'
  if (typeof v === 'number') return formatearNumero(v)
  if (typeof v === 'boolean') return v ? 'Sí' : 'No'
  return tipoX === 'fecha' ? formatearFecha(v) : v
}

function textoNumero(v: unknown): string {
  return typeof v === 'number' ? formatearNumero(v) : '—'
}

/** Datos de una marca del tooltip, sin depender de los tipos internos de ECharts. */
function marca(p: unknown): { nombre: string; serie: string; valor: unknown } {
  const m = (Array.isArray(p) ? p[0] : p) as { name?: unknown; seriesName?: unknown; value?: unknown }
  return { nombre: String(m.name ?? ''), serie: String(m.seriesName ?? ''), valor: m.value }
}

function tooltipBase(paleta: Paleta, disparo: 'item' | 'axis', formatter: (p: unknown) => string) {
  return {
    trigger: disparo,
    // Texto dibujado en el lienzo: no inserta HTML ni estilos en la página.
    renderMode: 'richText',
    backgroundColor: paleta.superficie,
    borderColor: paleta.base,
    borderWidth: 1,
    textStyle: { color: paleta.texto, fontFamily: FUENTE, fontSize: 13 },
    axisPointer: { type: 'line', lineStyle: { color: paleta.base, width: 1, type: 'solid' } },
    formatter,
  }
}

function ejeTexto(paleta: Paleta) {
  return { color: paleta.textoSecundario, fontFamily: FUENTE, fontSize: 12 }
}

function ejeBase(
  paleta: Paleta,
  nombre: string,
  extra: { type: string; data?: string[]; scale?: boolean; nameGap?: number; axisLabel?: object },
) {
  const { axisLabel, ...resto } = extra
  return {
    name: nombre,
    nameLocation: 'middle',
    nameGap: 36,
    nameTextStyle: ejeTexto(paleta),
    axisLabel: { ...ejeTexto(paleta), hideOverlap: true, ...axisLabel },
    axisLine: { show: true, lineStyle: { color: paleta.base, width: 1 } },
    axisTick: { show: false },
    splitLine: { show: false },
    ...resto,
  }
}

function ejeY(paleta: Paleta, nombre: string, soloEnteros = false) {
  return {
    type: 'value',
    // Un conteo no tiene decimales: el eje no marca 0,5 filas.
    ...(soloEnteros ? { minInterval: 1 } : {}),
    name: nombre,
    nameLocation: 'middle',
    nameGap: 52,
    nameTextStyle: ejeTexto(paleta),
    axisLabel: { ...ejeTexto(paleta), formatter: (v: number) => formatearCompacto(v) },
    axisLine: { show: false },
    axisTick: { show: false },
    // Cuadrícula: una línea fina, sólida, nunca punteada.
    splitLine: { show: true, lineStyle: { color: paleta.cuadricula, width: 1, type: 'solid' } },
  }
}

const REJILLA = {
  left: 8,
  right: 16,
  top: 16,
  bottom: 8,
  outerBoundsMode: 'same',
  outerBoundsContain: 'all',
}

function barras(
  nombres: string[],
  valores: (number | null)[],
  paleta: Paleta,
  nombreSerie: string,
  g: Grafico,
  tooltip: unknown,
  histograma: boolean,
  estrecho: boolean,
) {
  const muchas = nombres.length > 8
  // En ancho estrecho se muestran todas las etiquetas, inclinadas, para que ninguna categoría quede sin nombre.
  const inclinada = !histograma && estrecho
  return {
    grid: REJILLA,
    tooltip,
    xAxis: ejeBase(paleta, histograma ? `${g.x} (inicio de cada tramo)` : g.x, {
      type: 'category',
      data: nombres,
      axisLabel: inclinada
        ? { rotate: 45, interval: 0 }
        : { rotate: muchas && !histograma ? 30 : 0, interval: 'auto' },
      nameGap: inclinada ? 64 : muchas && !histograma ? 52 : 36,
    }),
    yAxis: ejeY(paleta, etiquetaY(g), g.tipo === 'histograma' || g.y === null),
    series: [
      {
        type: 'bar',
        name: nombreSerie,
        data: valores,
        // Histograma: las barras ocupan todo el tramo y se separan 2 px con el color de la superficie.
        ...(histograma ? { barCategoryGap: 0, barWidth: '100%' } : { barMaxWidth: GROSOR_MAX_BARRA }),
        itemStyle: {
          color: paleta.serie,
          borderRadius: [RADIO_BARRA, RADIO_BARRA, 0, 0],
          ...(histograma ? { borderColor: paleta.superficie, borderWidth: 2 } : {}),
        },
      },
    ],
  }
}

/** `ancho` es el ancho de la ventana en px; sin él se usan las opciones de escritorio. */
export function construirOpciones(g: Grafico, paleta: Paleta, tipoX: TipoColumna, ancho?: number): EChartsCoreOption {
  const estrecho = ancho !== undefined && esAnchoEstrecho(ancho)
  const nombreSerie = etiquetaY(g)
  switch (g.tipo) {
    case 'barras': {
      const nombres = g.puntos.map(([x]) => textoX(x, tipoX))
      const tooltip = tooltipBase(paleta, 'item', (p) => {
        const m = marca(p)
        return `${m.nombre}\n${m.serie}: ${textoNumero(m.valor)}`
      })
      return barras(nombres, g.puntos.map(([, y]) => aNumero(y)), paleta, nombreSerie, g, tooltip, false, estrecho)
    }
    case 'histograma': {
      const inicios = g.puntos.map(([x]) => aNumero(x) ?? 0)
      const ancho = inicios.length > 1 ? inicios[1] - inicios[0] : 0
      const tooltip = tooltipBase(paleta, 'item', (p) => {
        const m = marca(p)
        const indice = (p as { dataIndex?: number }).dataIndex ?? 0
        const desde = inicios[indice] ?? 0
        return `${formatearNumero(desde)} a ${formatearNumero(desde + ancho)}\n${m.serie}: ${textoNumero(m.valor)}`
      })
      return barras(inicios.map(formatearCompacto), g.puntos.map(([, y]) => aNumero(y)), paleta, nombreSerie, g, tooltip, true, estrecho)
    }
    case 'lineas': {
      const esFecha = tipoX === 'fecha'
      const datos = g.puntos.flatMap(([x, y]) => {
        const valorX = esFecha && typeof x === 'string' ? (fechaIsoALocal(x)?.getTime() ?? null) : aNumero(x)
        return valorX === null ? [] : [[valorX, aNumero(y)]]
      })
      const tooltip = tooltipBase(paleta, 'axis', (p) => {
        const m = marca(p)
        const par = Array.isArray(m.valor) ? (m.valor as unknown[]) : []
        const x = typeof par[0] === 'number' ? (esFecha ? formatearFechaMs(par[0]) : formatearNumero(par[0])) : ''
        return `${x}\n${m.serie}: ${textoNumero(par[1])}`
      })
      return {
        grid: REJILLA,
        tooltip,
        xAxis: ejeBase(paleta, g.x, {
          type: esFecha ? 'time' : 'value',
          scale: true,
          axisLabel: { formatter: (v: number) => (esFecha ? formatearFechaMs(v) : formatearCompacto(v)) },
        }),
        yAxis: ejeY(paleta, nombreSerie),
        series: [
          {
            type: 'line',
            name: nombreSerie,
            data: datos,
            showSymbol: datos.length <= 40,
            symbol: 'circle',
            symbolSize: 8,
            lineStyle: { color: paleta.serie, width: GROSOR_LINEA },
            itemStyle: { color: paleta.serie, borderColor: paleta.superficie, borderWidth: 2 },
          },
        ],
      }
    }
    case 'dispersion': {
      const datos = g.puntos.flatMap(([x, y]) => {
        const a = aNumero(x)
        const b = aNumero(y)
        return a === null || b === null ? [] : [[a, b]]
      })
      const tooltip = tooltipBase(paleta, 'item', (p) => {
        const par = Array.isArray(marca(p).valor) ? (marca(p).valor as unknown[]) : []
        return `${g.x}: ${textoNumero(par[0])}\n${g.y ?? ''}: ${textoNumero(par[1])}`
      })
      return {
        grid: REJILLA,
        tooltip,
        xAxis: ejeBase(paleta, g.x, {
          type: 'value',
          scale: true,
          axisLabel: { formatter: (v: number) => formatearCompacto(v) },
        }),
        yAxis: { ...ejeY(paleta, nombreSerie), scale: true },
        series: [
          {
            type: 'scatter',
            name: nombreSerie,
            data: datos,
            symbolSize: TAMANO_PUNTO,
            itemStyle: { color: paleta.serie, borderColor: paleta.superficie, borderWidth: 2 },
          },
        ],
      }
    }
  }
}

/** Mini histograma del perfil: sin ejes ni tooltip; los números están en el texto de la tarjeta. */
export function construirOpcionesMini(h: Histograma, paleta: Paleta): EChartsCoreOption {
  return {
    animation: false,
    grid: { left: 0, right: 0, top: 2, bottom: 0 },
    xAxis: { type: 'category', show: false, data: h.conteos.map((_, i) => i) },
    yAxis: { type: 'value', show: false },
    series: [
      {
        type: 'bar',
        data: h.conteos,
        silent: true,
        barCategoryGap: 0,
        barWidth: '100%',
        itemStyle: {
          color: paleta.serie,
          borderRadius: [RADIO_BARRA, RADIO_BARRA, 0, 0],
          borderColor: paleta.superficie,
          borderWidth: 2,
        },
      },
    ],
  }
}

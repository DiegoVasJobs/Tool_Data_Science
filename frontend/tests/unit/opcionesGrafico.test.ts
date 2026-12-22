import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import type { Grafico } from '../../src/api/tipos.ts'
import {
  construirOpciones,
  construirOpcionesMini,
  descripcionGrafico,
  esAnchoEstrecho,
  tituloGrafico,
} from '../../src/lib/opcionesGrafico.ts'
import { PALETA_CLARA, PALETA_OSCURA, VARIABLES_CSS } from '../../src/lib/paleta.ts'

type Opcion = {
  legend?: unknown
  series: Record<string, any>[] // eslint-disable-line @typescript-eslint/no-explicit-any -- acceso libre a la estructura de ECharts en pruebas
  tooltip?: Record<string, unknown>
  yAxis: Record<string, any> // eslint-disable-line @typescript-eslint/no-explicit-any -- ídem
  xAxis: Record<string, any> // eslint-disable-line @typescript-eslint/no-explicit-any -- ídem
}

const base = { y: null, agregacion: 'conteo', muestreado: false, nota: null } as const

const barras: Grafico = { ...base, tipo: 'barras', x: 'ciudad', puntos: [['Lima', 3], ['Quito', 5]] }
const lineas: Grafico = {
  ...base,
  tipo: 'lineas',
  x: 'fecha',
  y: 'precio',
  agregacion: 'suma',
  puntos: [['2024-01-01', 10], ['2024-01-02', 12]],
}
const dispersion: Grafico = { ...base, tipo: 'dispersion', x: 'a', y: 'b', puntos: [[1, 2], [3, 4]] }
const histograma: Grafico = { ...base, tipo: 'histograma', x: 'a', puntos: [[0, 4], [10, 7], [20, 1]] }

const opcion = (g: Grafico, tipoX: Parameters<typeof construirOpciones>[2], paleta = PALETA_CLARA) =>
  construirOpciones(g, paleta, tipoX) as unknown as Opcion

describe.each([
  ['claro', PALETA_CLARA],
  ['oscuro', PALETA_OSCURA],
])('opciones en modo %s', (_modo, paleta) => {
  it('barras: grosor máximo 24, punta redondeada de 4 y color de la serie', () => {
    const s = opcion(barras, 'texto', paleta).series[0]
    expect(s.type).toBe('bar')
    expect(s.barMaxWidth).toBe(24)
    expect(s.itemStyle.borderRadius).toEqual([4, 4, 0, 0])
    expect(s.itemStyle.color).toBe(paleta.serie)
  })

  it('líneas: 2 px, puntos de 8 px o más con anillo del color de la superficie', () => {
    const s = opcion(lineas, 'fecha', paleta).series[0]
    expect(s.lineStyle.width).toBe(2)
    expect(s.lineStyle.color).toBe(paleta.serie)
    expect(s.symbolSize).toBeGreaterThanOrEqual(8)
    expect(s.itemStyle.borderColor).toBe(paleta.superficie)
    expect(s.itemStyle.borderWidth).toBe(2)
    expect(s.areaStyle).toBeUndefined()
  })

  it('dispersión: puntos de 8 px o más con anillo de 2 px', () => {
    const s = opcion(dispersion, 'entero', paleta).series[0]
    expect(s.symbolSize).toBeGreaterThanOrEqual(8)
    expect(s.itemStyle.borderColor).toBe(paleta.superficie)
    expect(s.itemStyle.borderWidth).toBe(2)
    expect(s.itemStyle.color).toBe(paleta.serie)
  })

  it('histograma: barras pegadas separadas 2 px con el color de la superficie', () => {
    const s = opcion(histograma, 'entero', paleta).series[0]
    expect(s.barCategoryGap).toBe(0)
    expect(s.barMaxWidth).toBeUndefined()
    expect(s.itemStyle.borderColor).toBe(paleta.superficie)
    expect(s.itemStyle.borderWidth).toBe(2)
  })

  it('cuadrícula sólida de 1 px y texto de ejes en color secundario', () => {
    const o = opcion(barras, 'texto', paleta)
    expect(o.yAxis.splitLine.lineStyle).toMatchObject({ color: paleta.cuadricula, width: 1, type: 'solid' })
    expect(o.yAxis.axisLabel.color).toBe(paleta.textoSecundario)
    expect(o.xAxis.axisLine.lineStyle.color).toBe(paleta.base)
  })
})

describe('reglas comunes', () => {
  it.each([barras, lineas, dispersion, histograma])('$tipo: una serie, sin leyenda, una sola escala Y', (g) => {
    const o = opcion(g, g.tipo === 'lineas' ? 'fecha' : 'entero')
    expect(o.legend).toBeUndefined()
    expect(o.series).toHaveLength(1)
    expect(Array.isArray(o.yAxis)).toBe(false)
  })

  it('el tooltip no usa HTML ni el color de la serie para el texto', () => {
    const t = opcion(barras, 'texto').tooltip as Record<string, any> // eslint-disable-line @typescript-eslint/no-explicit-any -- estructura libre de ECharts
    expect(t.renderMode).toBe('richText')
    expect(t.textStyle.color).toBe(PALETA_CLARA.texto)
    expect(t.textStyle.color).not.toBe(PALETA_CLARA.serie)
  })

  it('las etiquetas del eje Y son compactas desde 10.000', () => {
    const f = opcion(barras, 'texto').yAxis.axisLabel.formatter as (v: number) => string
    expect(f(9000)).toBe('9000')
    expect(f(20000)).toBe('20 mil')
  })

  it('las fechas del eje de líneas son de tiempo y los datos son pares [ms, y]', () => {
    const o = opcion(lineas, 'fecha')
    expect(o.xAxis.type).toBe('time')
    expect(o.series[0].data[0][1]).toBe(10)
    expect(typeof o.series[0].data[0][0]).toBe('number')
  })

  it('el tooltip de barras muestra categoría y valor', () => {
    const t = opcion(barras, 'texto').tooltip as { formatter: (p: unknown) => string }
    expect(t.formatter({ name: 'Lima', seriesName: 'Cantidad de filas', value: 3 })).toBe('Lima\nCantidad de filas: 3')
  })
})

describe('textos del gráfico', () => {
  it('título y descripción dicen qué se grafica', () => {
    expect(tituloGrafico(barras)).toBe('Cantidad de filas por ciudad')
    expect(tituloGrafico(lineas)).toBe('Suma de precio por fecha')
    expect(tituloGrafico(dispersion)).toBe('b según a')
    expect(tituloGrafico(histograma)).toBe('Distribución de a')
    expect(descripcionGrafico(barras)).toContain('2 puntos')
  })
})

describe('mini histograma', () => {
  const o = construirOpcionesMini({ bordes: [0, 1, 2, 3], conteos: [1, 5, 2] }, PALETA_OSCURA) as unknown as Opcion
  it('no tiene ejes visibles, leyenda ni tooltip', () => {
    expect(o.xAxis.show).toBe(false)
    expect(o.yAxis.show).toBe(false)
    expect(o.legend).toBeUndefined()
    expect(o.tooltip).toBeUndefined()
  })
  it('usa el color de la serie del modo y separa 2 px', () => {
    expect(o.series[0].itemStyle.color).toBe(PALETA_OSCURA.serie)
    expect(o.series[0].itemStyle.borderColor).toBe(PALETA_OSCURA.superficie)
    expect(o.series[0].itemStyle.borderWidth).toBe(2)
  })
})

describe('paleta y index.css', () => {
  const css = readFileSync(new URL('../../src/index.css', import.meta.url), 'utf8')
  const [claro, oscuro] = css.split('prefers-color-scheme: dark')

  it.each(Object.entries(VARIABLES_CSS))('la variable %s coincide con la paleta en ambos modos', (clave, variable) => {
    const k = clave as keyof typeof PALETA_CLARA
    expect(claro).toContain(`${variable}: ${PALETA_CLARA[k]};`)
    expect(oscuro).toContain(`${variable}: ${PALETA_OSCURA[k]};`)
  })
})

describe('etiquetas del eje horizontal de las barras según el ancho', () => {
  const seis: Grafico = {
    ...base,
    tipo: 'barras',
    x: 'region',
    puntos: ['Norte', 'Sur', 'Este', 'Oeste', 'Centro', 'Costa'].map((r, i) => [r, i + 1]),
  }
  const eje = (g: Grafico, ancho?: number) =>
    (construirOpciones(g, PALETA_CLARA, 'texto', ancho) as unknown as Opcion).xAxis

  it('con ancho menor de 500 px muestra todas las etiquetas, rotadas 45 grados', () => {
    expect(esAnchoEstrecho(360)).toBe(true)
    const e = eje(seis, 360)
    expect(e.axisLabel.interval).toBe(0)
    expect(e.axisLabel.rotate).toBe(45)
  })

  it('con ancho de escritorio no rota las etiquetas', () => {
    expect(esAnchoEstrecho(1280)).toBe(false)
    expect(eje(seis, 1280).axisLabel.rotate).toBe(0)
    expect(eje(seis).axisLabel.rotate).toBe(0)
  })

  it('el histograma no cambia con el ancho', () => {
    const e = construirOpciones(histograma, PALETA_CLARA, 'entero', 360) as unknown as Opcion
    expect(e.xAxis.axisLabel.rotate).toBe(0)
  })

  it('el límite de grosor de la barra se mantiene en ancho estrecho', () => {
    const s = (construirOpciones(seis, PALETA_CLARA, 'texto', 360) as unknown as Opcion).series[0]
    expect(s.barMaxWidth).toBe(24)
    expect(s.itemStyle.borderRadius).toEqual([4, 4, 0, 0])
  })
})

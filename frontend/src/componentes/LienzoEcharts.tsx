// Envoltorio mínimo de ECharts: crea la instancia, la actualiza con las opciones, la ajusta al
// tamaño del contenedor y la destruye al salir. Importa solo los módulos que se usan.
import { BarChart, LineChart, SankeyChart, ScatterChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import type { ECharts, EChartsCoreOption } from 'echarts/core'
import { CanvasRenderer, SVGRenderer } from 'echarts/renderers'
import { useEffect, useImperativeHandle, useRef, type Ref } from 'react'
import type { ExportadorGrafico } from '../lib/descarga.ts'

echarts.use([BarChart, LineChart, SankeyChart, ScatterChart, GridComponent, TooltipComponent, CanvasRenderer, SVGRenderer])
// No se carga el dibujante SVG bajo demanda: `echarts/renderers` es la única entrada permitida por el `exports`
// de ECharts 6.1.0 y trae canvas y SVG juntos; separarlos no reduce el peso.

interface Props {
  opciones: EChartsCoreOption
  /** Resumen del gráfico para lectores de pantalla. Sin etiqueta, el lienzo se oculta (decorativo). */
  etiqueta?: string
  className?: string
  /** Permite pedir la imagen del gráfico (PNG o SVG) para guardarla. */
  exportador?: Ref<ExportadorGrafico>
}

export default function LienzoEcharts({ opciones, etiqueta, className, exportador }: Props) {
  const contenedor = useRef<HTMLDivElement>(null)
  const instancia = useRef<ECharts | null>(null)

  useImperativeHandle(exportador, () => ({
    png: (fondo) => {
      if (!instancia.current) throw new Error('El gráfico no está listo.')
      // `renderToCanvas` reemplaza a `getRenderedCanvas` (obsoleto en ECharts 6); `toBlob` codifica sin bloquear.
      const lienzo = instancia.current.renderToCanvas({ pixelRatio: 2, backgroundColor: fondo })
      return new Promise<Blob>((resolver, rechazar) => {
        lienzo.toBlob((blob) => (blob ? resolver(blob) : rechazar(new Error('No se pudo crear la imagen.'))), 'image/png')
      })
    },
    svg: (fondo) => {
      const actual = instancia.current
      if (!actual) throw new Error('El gráfico no está listo.')
      // Instancia aparte en modo SVG, sin DOM: se dibuja con las mismas opciones y se destruye.
      const aparte = echarts.init(null, null, { renderer: 'svg', ssr: true, width: actual.getWidth(), height: actual.getHeight() })
      try {
        aparte.setOption({ ...opciones, animation: false, backgroundColor: fondo })
        return Promise.resolve(aparte.renderToSVGString())
      } finally {
        aparte.dispose()
      }
    },
  }), [opciones])

  useEffect(() => {
    const elemento = contenedor.current
    if (!elemento) return
    const grafico = echarts.init(elemento)
    instancia.current = grafico
    const observador = new ResizeObserver(() => {
      // Con el contenedor oculto (pestaña inactiva) el tamaño es 0: no hay nada que ajustar.
      if (elemento.clientWidth > 0 && elemento.clientHeight > 0) grafico.resize()
    })
    observador.observe(elemento)
    return () => {
      observador.disconnect()
      grafico.dispose()
      instancia.current = null
    }
  }, [])

  useEffect(() => {
    const reducir = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    instancia.current?.setOption({ animation: !reducir, ...opciones }, { notMerge: true })
  }, [opciones])

  return (
    <div
      ref={contenedor}
      className={className}
      role={etiqueta ? 'img' : undefined}
      aria-label={etiqueta}
      aria-hidden={etiqueta ? undefined : true}
    />
  )
}

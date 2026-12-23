// Envoltorio mínimo de ECharts: crea la instancia, la actualiza con las opciones, la ajusta al
// tamaño del contenedor y la destruye al salir. Importa solo los módulos que se usan.
import { BarChart, LineChart, SankeyChart, ScatterChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import type { ECharts, EChartsCoreOption } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { useEffect, useRef } from 'react'

echarts.use([BarChart, LineChart, SankeyChart, ScatterChart, GridComponent, TooltipComponent, CanvasRenderer])

interface Props {
  opciones: EChartsCoreOption
  /** Resumen del gráfico para lectores de pantalla. Sin etiqueta, el lienzo se oculta (decorativo). */
  etiqueta?: string
  className?: string
}

export default function LienzoEcharts({ opciones, etiqueta, className }: Props) {
  const contenedor = useRef<HTMLDivElement>(null)
  const instancia = useRef<ECharts | null>(null)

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

import { lazy, Suspense, useMemo } from 'react'
import type { Histograma } from '../api/tipos.ts'
import { usePaleta } from '../hooks/usePaleta.ts'
import { construirOpcionesMini } from '../lib/opcionesGrafico.ts'

const LienzoEcharts = lazy(() => import('./LienzoEcharts.tsx'))

/** Histograma pequeño decorativo: los números de la tarjeta ya están en texto. */
export function MiniHistograma({ histograma }: { histograma: Histograma }) {
  const paleta = usePaleta()
  const opciones = useMemo(() => construirOpcionesMini(histograma, paleta), [histograma, paleta])
  return (
    <Suspense fallback={<div className="mini-histograma" aria-hidden="true" />}>
      <LienzoEcharts opciones={opciones} className="mini-histograma" />
    </Suspense>
  )
}

import { useEffect, useState } from 'react'
import { leerPaleta, type Paleta } from '../lib/paleta.ts'

/** Paleta de los gráficos según el modo claro u oscuro; se actualiza cuando cambia el modo. */
export function usePaleta(): Paleta {
  const [paleta, setPaleta] = useState(() => leerPaleta(document.documentElement))
  useEffect(() => {
    const consulta = window.matchMedia('(prefers-color-scheme: dark)')
    const alCambiar = () => setPaleta(leerPaleta(document.documentElement))
    consulta.addEventListener('change', alCambiar)
    return () => consulta.removeEventListener('change', alCambiar)
  }, [])
  return paleta
}

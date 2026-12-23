import { useSyncExternalStore } from 'react'

function suscribir(alCambiar: () => void) {
  window.addEventListener('resize', alCambiar)
  return () => window.removeEventListener('resize', alCambiar)
}

/** Ancho actual de la ventana en px; se actualiza al cambiar el tamaño. */
export function useAnchoVentana(): number {
  return useSyncExternalStore(suscribir, () => window.innerWidth)
}

import { useEffect, useSyncExternalStore } from 'react'
import { leerAnuncio, reiniciarAnuncios, suscribirAnuncios } from '../lib/anuncios.ts'

/** Región viva permanente: está montada desde el inicio, así que los lectores anuncian los cambios de su texto. */
export function RegionViva() {
  const texto = useSyncExternalStore(suscribirAnuncios, leerAnuncio)
  useEffect(() => reiniciarAnuncios, [])
  return (
    <div role="status" aria-live="polite" className="solo-lectores">
      {texto}
    </div>
  )
}

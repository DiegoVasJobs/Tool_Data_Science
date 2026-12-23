import { createContext, useContext, useEffect } from 'react'
import type { OpcionesAnuncio } from '../lib/anuncios.ts'

/** Función que escribe un mensaje en la región viva permanente de `App`. */
export type Anunciar = (texto: string, opciones?: OpcionesAnuncio) => void

/** Sin proveedor (por ejemplo, en una prueba aislada) no se anuncia nada. */
export const AnunciosContexto = createContext<Anunciar>(() => undefined)

export function useAnunciar(): Anunciar {
  return useContext(AnunciosContexto)
}

/** Anuncia `texto` cuando pasa a tener valor o cambia; con `null` no hace nada. */
export function useAnunciarCuando(texto: string | null): void {
  const anunciar = useAnunciar()
  useEffect(() => {
    if (texto !== null) anunciar(texto)
  }, [texto, anunciar])
}

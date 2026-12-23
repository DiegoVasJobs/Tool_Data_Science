// Almacén mínimo del texto de la región viva. Vive fuera de React para que anunciar repinte solo
// `RegionViva` y no `App` entero. Se usa con `useSyncExternalStore`.

/** Espera antes de anunciar el fin de una carga de las vistas; agrupa cambios seguidos. */
export const RETARDO_ANUNCIO_MS = 400
/** Pausa entre vaciar la región viva y repetir el mismo texto, para que se vuelva a anunciar. */
export const REPETICION_ANUNCIO_MS = 100

let texto = ''
// Último texto escrito en la región: un texto igual al anterior no cambia el DOM y no se vuelve a leer.
let ultimo = ''
// Un solo temporizador a propósito: cada anuncio nuevo, con espera o inmediato, reemplaza al
// pendiente, para que el lector no lea mensajes viejos uno tras otro.
let temporizador: number | undefined
// Hay un anuncio con espera que todavía no se escribió.
let pendiente = false
const oyentes = new Set<() => void>()

function fijar(nuevo: string) {
  if (nuevo === texto) return
  texto = nuevo
  oyentes.forEach((oyente) => oyente())
}

export function suscribirAnuncios(oyente: () => void): () => void {
  oyentes.add(oyente)
  return () => oyentes.delete(oyente)
}

export function leerAnuncio(): string {
  return texto
}

/** Escribe el texto de inmediato. Si es igual al anterior, vacía la región y lo escribe en el ciclo siguiente. */
export function escribirAnuncio(nuevo: string): void {
  window.clearTimeout(temporizador)
  pendiente = false
  if (nuevo !== '' && nuevo === ultimo) {
    fijar('')
    temporizador = window.setTimeout(() => fijar(nuevo), REPETICION_ANUNCIO_MS)
  } else {
    fijar(nuevo)
  }
  ultimo = nuevo
}

/** Opciones de un anuncio. `siLibre`: es de menor prioridad y no reemplaza a uno pendiente. */
export interface OpcionesAnuncio {
  siLibre?: boolean
}

/**
 * Anuncia pasado `RETARDO_ANUNCIO_MS`: si llegan varios seguidos (por ejemplo, al recorrer una lista con el
 * teclado), solo se anuncia el último. Con `siLibre` (avisos que nadie pidió, como «está tardando»), si hay
 * otro pendiente no se anuncia, para no tapar la respuesta a lo que la persona acaba de hacer.
 */
export function anunciar(nuevo: string, opciones: OpcionesAnuncio = {}): void {
  if (opciones.siLibre && pendiente) return
  window.clearTimeout(temporizador)
  pendiente = true
  temporizador = window.setTimeout(() => escribirAnuncio(nuevo), RETARDO_ANUNCIO_MS)
}

/** Cancela lo pendiente y vacía la región (al desmontarla y en las pruebas). */
export function reiniciarAnuncios(): void {
  window.clearTimeout(temporizador)
  pendiente = false
  ultimo = ''
  fijar('')
}

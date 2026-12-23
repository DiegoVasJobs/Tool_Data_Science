import { useEffect, useState, type ReactNode } from 'react'
import type { ErrorApi } from '../api/cliente.ts'
import { useAnunciar } from '../hooks/useAnunciar.ts'

/**
 * Mensaje de carga visible. No es una región viva: nace con su texto y los lectores de pantalla no
 * lo anunciarían; la carga de un archivo se anuncia en la región viva permanente de `App`.
 */
export function Cargando({ texto }: { texto: string }) {
  return (
    <p className="estado estado-carga">
      <span className="rueda" aria-hidden="true" />
      {texto}
    </p>
  )
}

/** Error con qué pasó (texto del servidor) y, si se puede, un botón para reintentar. Se anuncia como alerta. */
export function MensajeError({ error, alReintentar }: { error: ErrorApi; alReintentar?: () => void }) {
  return (
    <div className="estado estado-error" role="alert">
      <p>
        <strong>Error:</strong> {error.detalle}
      </p>
      {alReintentar && error.estado !== 401 && (
        <button type="button" className="boton" onClick={alReintentar}>
          Intentar de nuevo
        </button>
      )}
    </div>
  )
}

export function Vacio({ children }: { children: ReactNode }) {
  return <p className="estado estado-vacio">{children}</p>
}

/** Espera antes de avisar que una carga tarda más de lo normal. */
export const ESPERA_AVISO_MS = 1000
export const TEXTO_TARDANZA = 'Está tardando más de lo normal: con muchas filas o muchos valores distintos puede llevar unos segundos.'

/**
 * Aviso que aparece si la carga pasa de 1 segundo. Se muestra mientras está montado: quien lo usa lo
 * monta al empezar la carga y lo desmonta al terminar o cancelar, lo que borra el temporizador.
 * Se anuncia una vez por la región viva (cortés), sin interrumpir lo que se esté leyendo ni reemplazar un
 * anuncio pendiente.
 */
export function AvisoTardanza() {
  const [tarda, setTarda] = useState(false)
  useEffect(() => {
    const id = setTimeout(() => setTarda(true), ESPERA_AVISO_MS)
    return () => clearTimeout(id)
  }, [])
  const anunciar = useAnunciar()
  useEffect(() => {
    // Menor prioridad: no tapa el anuncio de algo que la persona acaba de hacer.
    if (tarda) anunciar(TEXTO_TARDANZA, { siLibre: true })
  }, [tarda, anunciar])
  return tarda ? <p className="aviso-tardanza">{TEXTO_TARDANZA}</p> : null
}

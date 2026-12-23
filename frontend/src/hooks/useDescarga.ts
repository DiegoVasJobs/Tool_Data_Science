import { useCallback, useRef, useState } from 'react'
import { ErrorApi, MENSAJE_SIN_CONEXION } from '../api/cliente.ts'
import { guardarArchivo } from '../lib/descarga.ts'
import { useAnunciar } from './useAnunciar.ts'

export interface Descarga {
  /** Hay una descarga en preparación. */
  ocupado: boolean
  error: ErrorApi | null
  /** Prepara el archivo con `preparar` y lo guarda. Ignora llamadas mientras hay una en curso. */
  descargar: (preparar: () => Promise<{ blob: Blob; nombre: string }>) => Promise<void>
}

/** Estado, anuncios y guardado de una descarga. Los textos son los que oyen los lectores de pantalla. */
export function useDescarga(): Descarga {
  const anunciar = useAnunciar()
  const [ocupado, setOcupado] = useState(false)
  const [error, setError] = useState<ErrorApi | null>(null)
  const enCurso = useRef(false)

  const descargar = useCallback(
    async (preparar: () => Promise<{ blob: Blob; nombre: string }>) => {
      if (enCurso.current) return
      enCurso.current = true
      setOcupado(true)
      setError(null)
      anunciar('Preparando la descarga…')
      try {
        const { blob, nombre } = await preparar()
        guardarArchivo(blob, nombre)
        anunciar(`Se descargó ${nombre}.`)
      } catch (e) {
        const fallo =
          e instanceof ErrorApi ? e : new ErrorApi(e instanceof Error && e.message ? e.message : MENSAJE_SIN_CONEXION, 0)
        setError(fallo)
        anunciar('')
      } finally {
        enCurso.current = false
        setOcupado(false)
      }
    },
    [anunciar],
  )

  return { ocupado, error, descargar }
}

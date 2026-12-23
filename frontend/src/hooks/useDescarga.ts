import { useCallback, useEffect, useRef, useState } from 'react'
import { ErrorApi } from '../api/cliente.ts'
import { ErrorDescarga, guardarArchivo } from '../lib/descarga.ts'
import { useAnunciar } from './useAnunciar.ts'

export const MENSAJE_DESCARGA_FALLIDA = 'No se pudo descargar. Intente de nuevo.'

export interface Descarga {
  /** Hay una descarga en preparación. */
  ocupado: boolean
  error: ErrorApi | null
  /**
   * Prepara el archivo con `preparar` (recibe la señal de cancelación) y lo guarda.
   * Ignora llamadas mientras hay una en curso. Al desmontar se cancela y no guarda nada.
   */
  descargar: (preparar: (senal: AbortSignal) => Promise<{ blob: Blob; nombre: string }>) => Promise<void>
}

/** Estado, anuncios y guardado de una descarga. Los textos son los que oyen los lectores de pantalla. */
export function useDescarga(): Descarga {
  const anunciar = useAnunciar()
  const [ocupado, setOcupado] = useState(false)
  const [error, setError] = useState<ErrorApi | null>(null)
  const enCurso = useRef(false)
  const control = useRef<AbortController | null>(null)

  // Al desmontar (por ejemplo, al abrir otro archivo) se cancela la descarga en curso.
  useEffect(() => () => control.current?.abort(), [])

  const descargar = useCallback(
    async (preparar: (senal: AbortSignal) => Promise<{ blob: Blob; nombre: string }>) => {
      if (enCurso.current) return
      enCurso.current = true
      const actual = new AbortController()
      control.current = actual
      setOcupado(true)
      setError(null)
      anunciar('Preparando la descarga…')
      try {
        const { blob, nombre } = await preparar(actual.signal)
        if (actual.signal.aborted) return
        guardarArchivo(blob, nombre)
        anunciar(`Se descargó ${nombre}.`)
      } catch (e) {
        // Una descarga cancelada no es un error para la persona usuaria.
        if (actual.signal.aborted) return
        const fallo =
          e instanceof ErrorApi ? e : new ErrorApi(e instanceof ErrorDescarga ? e.message : MENSAJE_DESCARGA_FALLIDA, 0)
        setError(fallo)
        anunciar('')
      } finally {
        enCurso.current = false
        if (!actual.signal.aborted) setOcupado(false)
      }
    },
    [anunciar],
  )

  return { ocupado, error, descargar }
}

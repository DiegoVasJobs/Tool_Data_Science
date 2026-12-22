import { useCallback, useEffect, useRef, useState } from 'react'
import { ErrorApi, MENSAJE_SIN_CONEXION } from '../api/cliente.ts'

interface Resultado<T> {
  clave: string
  datos: T | null
  error: ErrorApi | null
}

/**
 * Carga datos cuando cambia `clave` (null = no cargar). Mientras llega la respuesta nueva se
 * conservan los datos anteriores, para que la pantalla no parpadee. `recargar` repite la petición.
 */
export function useCarga<T>(clave: string | null, cargar: (senal: AbortSignal) => Promise<T>) {
  const [intento, setIntento] = useState(0)
  const [resultado, setResultado] = useState<Resultado<T> | null>(null)
  const cargarRef = useRef(cargar)

  useEffect(() => {
    cargarRef.current = cargar
  })

  const claveCompleta = clave === null ? null : `${clave}#${intento}`

  useEffect(() => {
    if (claveCompleta === null) return
    const control = new AbortController()
    cargarRef
      .current(control.signal)
      .then((datos) => setResultado({ clave: claveCompleta, datos, error: null }))
      .catch((e: unknown) => {
        if (control.signal.aborted) return
        const error = e instanceof ErrorApi ? e : new ErrorApi(MENSAJE_SIN_CONEXION, 0)
        setResultado((previo) => ({ clave: claveCompleta, datos: previo?.datos ?? null, error }))
      })
    return () => control.abort()
  }, [claveCompleta])

  const recargar = useCallback(() => setIntento((n) => n + 1), [])
  const alDia = resultado !== null && resultado.clave === claveCompleta
  return {
    datos: resultado?.datos ?? null,
    cargando: claveCompleta !== null && !alDia,
    error: alDia ? resultado.error : null,
    recargar,
  }
}

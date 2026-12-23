import { useCallback, useEffect, useRef, useState } from 'react'
import { ErrorApi, MENSAJE_SIN_CONEXION } from '../api/cliente.ts'

interface Resultado<T> {
  clave: string
  datos: T | null
  error: ErrorApi | null
}

/**
 * Carga datos cuando cambia `clave` (null = no cargar). Mientras llega la respuesta nueva se
 * conservan los datos anteriores, para que la pantalla no parpadee; si la petición falla, no se
 * devuelven datos (solo el error). `recargar` repite la petición.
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
      .then((datos) => {
        // Una respuesta que llega después de cancelar la petición no debe reemplazar a la vigente.
        if (control.signal.aborted) return
        setResultado({ clave: claveCompleta, datos, error: null })
      })
      .catch((e: unknown) => {
        if (control.signal.aborted) return
        const error = e instanceof ErrorApi ? e : new ErrorApi(MENSAJE_SIN_CONEXION, 0)
        // Con error no se conservan datos: pertenecerían a otra configuración.
        setResultado({ clave: claveCompleta, datos: null, error })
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

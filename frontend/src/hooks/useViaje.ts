import { useEffect, useRef, useState } from 'react'
import { api, ErrorApi, MENSAJE_SIN_CONEXION } from '../api/cliente.ts'
import type { Paso, Viaje } from '../api/tipos.ts'
import { useCarga } from './useCarga.ts'

const comoErrorApi = (e: unknown) => (e instanceof ErrorApi ? e : new ErrorApi(MENSAJE_SIN_CONEXION, 0))

/** Resultado de un «Agregar paso» que se canceló: lo que dice el viaje pedido después de cortar. */
export interface Cancelado {
  cancelado: true
  /** El paso alcanzó a terminar antes del corte. */
  agregado: boolean
  total: number
  /** No se pudo volver a pedir el viaje. */
  error: ErrorApi | null
}

/**
 * Los pasos del archivo abierto. `numero` identifica la apertura: al abrir otro archivo el servidor
 * borra los pasos, así que el viaje se pide de nuevo. Cada acción devuelve el error (o null si salió bien).
 * `alCambiar` se llama en el mismo cambio de estado que guarda el viaje nuevo (un solo render).
 */
export function useViaje(numero: number | undefined, alCambiar?: () => void) {
  const carga = useCarga(numero === undefined ? null : `viaje:${numero}`, (senal) => api.viaje(senal))
  const [reciente, setReciente] = useState<{ numero: number; viaje: Viaje } | null>(null)
  const [ocupado, setOcupado] = useState(false)
  // Apertura vigente: una acción lanzada en una apertura anterior puede responder después de abrir otro archivo.
  const vigente = useRef(numero)
  // El «Agregar paso» en marcha, para poder cortarlo.
  const envio = useRef<AbortController | null>(null)
  useEffect(() => {
    vigente.current = numero
    // Al abrir otro archivo, el paso que se estaba agregando ya no sirve.
    return () => envio.current?.abort()
  }, [numero])

  // Al abrir otro archivo, los datos de la carga anterior no corresponden: se esperan los nuevos.
  const viaje = reciente !== null && reciente.numero === numero ? reciente.viaje : carga.cargando ? null : carga.datos

  async function ejecutar(accion: () => Promise<Viaje>, cambio: (nuevo: Viaje) => boolean = () => true): Promise<ErrorApi | null> {
    if (numero === undefined) return null
    setOcupado(true)
    try {
      const nuevo = await accion()
      if (vigente.current !== numero) {
        // La respuesta es de una apertura anterior: se pide el viaje de la actual en vez de usarla.
        carga.recargar()
        return null
      }
      setReciente({ numero, viaje: nuevo })
      if (cambio(nuevo)) alCambiar?.()
      return null
    } catch (e) {
      return comoErrorApi(e)
    } finally {
      setOcupado(false)
    }
  }

  async function agregar(paso: Paso): Promise<ErrorApi | Cancelado | null> {
    if (numero === undefined) return null
    const control = new AbortController()
    envio.current = control
    const antes = viaje?.pasos.length ?? 0
    let total = antes
    const fallo = await ejecutar(
      async () => {
        try {
          const nuevo = await api.agregarPaso(paso, control.signal)
          if (!control.signal.aborted) return nuevo
        } catch (e) {
          if (!control.signal.aborted) throw e
        }
        // Cancelado: el paso pudo alcanzar a terminar, así que se pregunta qué hay.
        const actual = await api.viaje()
        total = actual.pasos.length
        return actual
      },
      // Sin paso nuevo se conserva el que la persona tenía elegido.
      (nuevo) => !control.signal.aborted || nuevo.pasos.length !== antes,
    )
    if (envio.current === control) envio.current = null
    // Cortado por abrir otro archivo: no hay nada que informar.
    if (vigente.current !== numero) return null
    return control.signal.aborted ? { cancelado: true, agregado: total > antes, total, error: fallo } : fallo
  }

  /** Corta el paso que se está agregando; dice si había alguno. */
  function cancelarAgregar(): boolean {
    if (envio.current === null) return false
    envio.current.abort()
    return true
  }

  return {
    viaje,
    error: carga.error,
    cargando: carga.cargando,
    recargar: carga.recargar,
    ocupado,
    agregar,
    cancelarAgregar,
    deshacer: () => ejecutar(() => api.deshacerPaso()),
    quitarTodos: () => ejecutar(() => api.quitarPasos()),
  }
}

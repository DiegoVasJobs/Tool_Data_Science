import { useEffect, useRef, useState } from 'react'
import { api, ErrorApi, MENSAJE_SIN_CONEXION } from '../api/cliente.ts'
import type { Paso, Viaje } from '../api/tipos.ts'
import { useCarga } from './useCarga.ts'

const comoErrorApi = (e: unknown) => (e instanceof ErrorApi ? e : new ErrorApi(MENSAJE_SIN_CONEXION, 0))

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
  useEffect(() => {
    vigente.current = numero
  }, [numero])

  // Al abrir otro archivo, los datos de la carga anterior no corresponden: se esperan los nuevos.
  const viaje = reciente !== null && reciente.numero === numero ? reciente.viaje : carga.cargando ? null : carga.datos

  async function ejecutar(accion: () => Promise<Viaje>): Promise<ErrorApi | null> {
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
      alCambiar?.()
      return null
    } catch (e) {
      return comoErrorApi(e)
    } finally {
      setOcupado(false)
    }
  }

  return {
    viaje,
    error: carga.error,
    cargando: carga.cargando,
    recargar: carga.recargar,
    ocupado,
    agregar: (paso: Paso) => ejecutar(() => api.agregarPaso(paso)),
    deshacer: () => ejecutar(() => api.deshacerPaso()),
    quitarTodos: () => ejecutar(() => api.quitarPasos()),
  }
}

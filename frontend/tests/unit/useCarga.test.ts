// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ErrorApi } from '../../src/api/cliente.ts'
import { useCarga } from '../../src/hooks/useCarga.ts'

/** Promesa que se resuelve o rechaza desde la prueba, para controlar el orden de las respuestas. */
function diferida<T>() {
  let resolver!: (v: T) => void
  let rechazar!: (e: unknown) => void
  const promesa = new Promise<T>((res, rej) => {
    resolver = res
    rechazar = rej
  })
  return { promesa, resolver, rechazar }
}

describe('useCarga', () => {
  it('muestra los datos cuando llega la respuesta', async () => {
    const { result, unmount } = renderHook(() => useCarga('a', () => Promise.resolve(1)))
    expect(result.current.cargando).toBe(true)
    await waitFor(() => expect(result.current.datos).toBe(1))
    expect(result.current.cargando).toBe(false)
    unmount()
  })

  it('la respuesta vieja que llega después no pisa a la nueva', async () => {
    const respuestas: Record<string, ReturnType<typeof diferida<string>>> = { a: diferida(), b: diferida() }
    const { result, rerender, unmount } = renderHook(({ clave }) => useCarga(clave, () => respuestas[clave].promesa), {
      initialProps: { clave: 'a' },
    })
    rerender({ clave: 'b' })
    // Las respuestas llegan en orden inverso: primero la de "b" y después la de "a".
    await act(async () => respuestas.b.resolver('datos-b'))
    await act(async () => respuestas.a.resolver('datos-a'))
    await waitFor(() => expect(result.current.datos).toBe('datos-b'))
    expect(result.current.cargando).toBe(false)
    unmount()
  })

  it('cancela la petición anterior al cambiar la clave', async () => {
    const senales: AbortSignal[] = []
    const { rerender, unmount } = renderHook(
      ({ clave }) =>
        useCarga(clave, (senal) => {
          senales.push(senal)
          return new Promise<string>(() => undefined)
        }),
      { initialProps: { clave: 'a' } },
    )
    expect(senales).toHaveLength(1)
    expect(senales[0].aborted).toBe(false)
    rerender({ clave: 'b' })
    expect(senales).toHaveLength(2)
    expect(senales[0].aborted).toBe(true)
    expect(senales[1].aborted).toBe(false)
    unmount()
    expect(senales[1].aborted).toBe(true)
  })

  it('no carga cuando la clave es null', () => {
    let llamadas = 0
    const { result, unmount } = renderHook(() =>
      useCarga(null, () => {
        llamadas++
        return Promise.resolve(1)
      }),
    )
    expect(llamadas).toBe(0)
    expect(result.current.cargando).toBe(false)
    expect(result.current.datos).toBeNull()
    unmount()
  })

  it('recargar repite la petición', async () => {
    let llamadas = 0
    const { result, unmount } = renderHook(() => useCarga('a', () => Promise.resolve(++llamadas)))
    await waitFor(() => expect(result.current.datos).toBe(1))
    act(() => result.current.recargar())
    await waitFor(() => expect(result.current.datos).toBe(2))
    expect(llamadas).toBe(2)
    unmount()
  })

  it('tras un error no se muestran los datos de la clave anterior', async () => {
    const { result, rerender, unmount } = renderHook(
      ({ clave }) => useCarga(clave, () => (clave === 'mala' ? Promise.reject(new ErrorApi('Falló', 500)) : Promise.resolve('viejo'))),
      { initialProps: { clave: 'buena' } },
    )
    await waitFor(() => expect(result.current.datos).toBe('viejo'))
    rerender({ clave: 'mala' })
    await waitFor(() => expect(result.current.error?.detalle).toBe('Falló'))
    expect(result.current.datos).toBeNull()
    expect(result.current.cargando).toBe(false)
    unmount()
  })

  it('un error que no es de la API se informa como falta de conexión', async () => {
    const { result, unmount } = renderHook(() => useCarga('a', () => Promise.reject(new TypeError('red'))))
    await waitFor(() => expect(result.current.error?.estado).toBe(0))
    unmount()
  })
})

// @vitest-environment jsdom
import { act, cleanup, render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { RegionViva } from '../../src/componentes/RegionViva.tsx'
import { anunciar, escribirAnuncio, leerAnuncio, reiniciarAnuncios, RETARDO_ANUNCIO_MS, REPETICION_ANUNCIO_MS } from '../../src/lib/anuncios.ts'

describe('anuncios', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    reiniciarAnuncios()
  })
  afterEach(() => {
    cleanup()
    vi.useRealTimers()
  })

  it('anunciar espera el retardo y solo dice el último texto', () => {
    anunciar('uno')
    vi.advanceTimersByTime(RETARDO_ANUNCIO_MS - 1)
    anunciar('dos')
    vi.advanceTimersByTime(RETARDO_ANUNCIO_MS - 1)
    expect(leerAnuncio()).toBe('')
    vi.advanceTimersByTime(1)
    expect(leerAnuncio()).toBe('dos')
  })

  it('un anuncio «si está libre» no reemplaza a otro pendiente, y sí se dice si no hay ninguno (B-1)', () => {
    anunciar('Se muestra la tabla')
    act(() => vi.advanceTimersByTime(RETARDO_ANUNCIO_MS - 100))
    anunciar('Está tardando…', { siLibre: true })
    act(() => vi.advanceTimersByTime(RETARDO_ANUNCIO_MS * 2))
    expect(leerAnuncio()).toBe('Se muestra la tabla')
    anunciar('Está tardando…', { siLibre: true })
    act(() => vi.advanceTimersByTime(RETARDO_ANUNCIO_MS))
    expect(leerAnuncio()).toBe('Está tardando…')
  })

  it('repetir el mismo texto vacía la región y lo vuelve a escribir', () => {
    escribirAnuncio('hola')
    expect(leerAnuncio()).toBe('hola')
    escribirAnuncio('hola')
    expect(leerAnuncio()).toBe('')
    vi.advanceTimersByTime(REPETICION_ANUNCIO_MS)
    expect(leerAnuncio()).toBe('hola')
  })

  it('la región viva muestra el texto anunciado y se vacía al desmontar', () => {
    const { container, unmount } = render(
      <div className="aplicacion">
        <RegionViva />
      </div>,
    )
    const region = container.querySelector('.aplicacion > [role="status"]')
    expect(region?.getAttribute('aria-live')).toBe('polite')
    act(() => escribirAnuncio('Perfil listo'))
    expect(region?.textContent).toBe('Perfil listo')
    unmount()
    expect(leerAnuncio()).toBe('')
  })
})

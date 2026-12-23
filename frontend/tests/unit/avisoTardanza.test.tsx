// @vitest-environment jsdom
import { act, cleanup, render } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AvisoTardanza, ESPERA_AVISO_MS, TEXTO_TARDANZA } from '../../src/componentes/Estado.tsx'
import { AnunciosContexto } from '../../src/hooks/useAnunciar.ts'

describe('AvisoTardanza', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => {
    cleanup()
    vi.useRealTimers()
  })

  it('no aparece antes de 1 segundo y aparece después', () => {
    const { container } = render(<AvisoTardanza />)
    act(() => vi.advanceTimersByTime(ESPERA_AVISO_MS - 1))
    expect(container.textContent).toBe('')
    act(() => vi.advanceTimersByTime(1))
    expect(container.textContent).toBe(TEXTO_TARDANZA)
  })

  it('desaparece al desmontarse (fin o cancelación) y no deja temporizadores', () => {
    const { container, unmount } = render(<AvisoTardanza />)
    act(() => vi.advanceTimersByTime(ESPERA_AVISO_MS))
    expect(container.textContent).toBe(TEXTO_TARDANZA)
    unmount()
    expect(container.textContent).toBe('')
    expect(vi.getTimerCount()).toBe(0)
  })

  it('desmontarlo antes de 1 segundo cancela el temporizador', () => {
    const { unmount } = render(<AvisoTardanza />)
    expect(vi.getTimerCount()).toBe(1)
    unmount()
    expect(vi.getTimerCount()).toBe(0)
  })

  it('se anuncia una sola vez, al aparecer', () => {
    const anunciar = vi.fn()
    const envolver = ({ children }: { children: ReactNode }) => (
      <AnunciosContexto.Provider value={anunciar}>{children}</AnunciosContexto.Provider>
    )
    const { rerender } = render(<AvisoTardanza />, { wrapper: envolver })
    expect(anunciar).not.toHaveBeenCalled()
    act(() => vi.advanceTimersByTime(ESPERA_AVISO_MS))
    rerender(<AvisoTardanza />)
    act(() => vi.advanceTimersByTime(5000))
    expect(anunciar).toHaveBeenCalledTimes(1)
    // Con menor prioridad: no reemplaza un anuncio pendiente de otra acción (B-1).
    expect(anunciar).toHaveBeenCalledWith(TEXTO_TARDANZA, { siLibre: true })
  })
})

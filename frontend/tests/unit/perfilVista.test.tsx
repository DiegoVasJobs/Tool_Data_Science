// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../src/api/cliente.ts'
import type { PerfilColumna } from '../../src/api/tipos.ts'
import { PerfilVista } from '../../src/componentes/PerfilVista.tsx'
import { AnunciosContexto } from '../../src/hooks/useAnunciar.ts'
import { anunciar, leerAnuncio, reiniciarAnuncios } from '../../src/lib/anuncios.ts'

// Margen amplio para esperar un anuncio (sale a los 400 ms): la condición es determinista y el
// margen solo evita fallos cuando la máquina está cargada (E-037).
const ESPERA_ANUNCIO_PRUEBA_MS = 5000

function columna(i: number): PerfilColumna {
  return { nombre: `c${i}`, tipo: 'texto', nulos: 0, unicos: 1, unicos_aproximado: false, frecuentes: null } as unknown as PerfilColumna
}

function perfilCon(n: number) {
  return { filas: 10, muestra: false, columnas: Array.from({ length: n }, (_, i) => columna(i + 1)) } as unknown as Awaited<ReturnType<typeof api.perfil>>
}

afterEach(() => {
  cleanup()
  reiniciarAnuncios()
  vi.restoreAllMocks()
})

describe('PerfilVista con muchas columnas', () => {
  it('muestra 50 tarjetas y agrega otras 50 con el botón, llevando el foco a la primera nueva', async () => {
    vi.spyOn(api, 'perfil').mockResolvedValue(perfilCon(120))
    render(<PerfilVista paso={0} />)
    const lista = await screen.findByRole('list', { name: 'Perfil de cada columna' })
    expect(lista.querySelectorAll(':scope > li')).toHaveLength(50)

    fireEvent.click(screen.getByRole('button', { name: 'Mostrar 50 columnas más (quedan 70)' }))
    await waitFor(() => expect(lista.querySelectorAll(':scope > li')).toHaveLength(100))
    expect(document.activeElement?.textContent).toBe('c51')

    fireEvent.click(screen.getByRole('button', { name: 'Mostrar 20 columnas más (quedan 20)' }))
    await waitFor(() => expect(lista.querySelectorAll(':scope > li')).toHaveLength(120))
    expect(document.activeElement?.textContent).toBe('c101')
    expect(screen.queryByRole('button', { name: /columnas más/ })).toBeNull()
  })

  it('al mostrar más columnas anuncia cuántas se ven (A-2)', async () => {
    vi.spyOn(api, 'perfil').mockResolvedValue(perfilCon(120))
    render(
      <AnunciosContexto.Provider value={anunciar}>
        <PerfilVista paso={0} />
      </AnunciosContexto.Provider>,
    )
    fireEvent.click(await screen.findByRole('button', { name: 'Mostrar 50 columnas más (quedan 70)' }))
    await waitFor(() => expect(leerAnuncio()).toBe('Se muestran 100 de 120 columnas.'), { timeout: ESPERA_ANUNCIO_PRUEBA_MS })
  })

  it('sin más de 50 columnas no hay botón', async () => {
    vi.spyOn(api, 'perfil').mockResolvedValue(perfilCon(8))
    render(<PerfilVista paso={0} />)
    await screen.findByRole('list', { name: 'Perfil de cada columna' })
    expect(screen.queryByRole('button', { name: /columnas más/ })).toBeNull()
  })
})

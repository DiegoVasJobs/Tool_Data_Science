// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../src/api/cliente.ts'
import { useDescarga } from '../../src/hooks/useDescarga.ts'
import { ErrorDescarga } from '../../src/lib/descarga.ts'
import { AnunciosContexto } from '../../src/hooks/useAnunciar.ts'
import { anunciar, leerAnuncio, reiniciarAnuncios } from '../../src/lib/anuncios.ts'

// Margen amplio para esperar un anuncio (sale a los 400 ms): la condición es determinista y el
// margen solo evita fallos cuando la máquina está cargada (E-037).
const ESPERA_ANUNCIO_PRUEBA_MS = 5000
import { DescargarDatos } from '../../src/componentes/DescargarDatos.tsx'
import { guardarArchivo, limpiarNombre, nombreDeContentDisposition, nombreDescarga, RETRASO_REVOCAR_MS } from '../../src/lib/descarga.ts'

describe('nombreDeContentDisposition', () => {
  it('usa filename* UTF-8 si viene', () => {
    expect(nombreDeContentDisposition(`attachment; filename="ventas.csv"; filename*=UTF-8''ventas%20a%C3%B1o.csv`)).toBe('ventas año.csv')
  })
  it('usa filename simple, con o sin comillas', () => {
    expect(nombreDeContentDisposition('attachment; filename="datos.parquet"')).toBe('datos.parquet')
    expect(nombreDeContentDisposition('attachment; filename=datos.xlsx')).toBe('datos.xlsx')
  })
  it('devuelve null sin cabecera o sin nombre, y no deja separadores de ruta', () => {
    expect(nombreDeContentDisposition(null)).toBeNull()
    expect(nombreDeContentDisposition('attachment')).toBeNull()
    expect(nombreDeContentDisposition(`attachment; filename*=UTF-8''..%2F..%2Fx.csv`)).toBe('.._.._x.csv')
  })
})

describe('nombres y blobs', () => {
  it('arma el nombre sin la extensión original', () => {
    expect(nombreDescarga('ventas.csv', 'barras', 'png')).toBe('ventas_barras.png')
    expect(nombreDescarga('base: tabla', 'paso_2', 'xlsx')).toBe('base_ tabla_paso_2.xlsx')
  })
  it('limpia caracteres no permitidos', () => {
    expect(limpiarNombre('a/b\\c:d')).toBe('a_b_c_d')
    expect(limpiarNombre('  ')).toBe('descarga')
  })
})

describe('api.exportar', () => {
  afterEach(() => vi.unstubAllGlobals())
  it('pide el formato y el paso, y devuelve el nombre de Content-Disposition', async () => {
    const f = vi.fn<typeof fetch>().mockResolvedValue(
      new Response('a,b\n1,2\n', { headers: { 'Content-Disposition': `attachment; filename*=UTF-8''zonas.csv` } }),
    )
    vi.stubGlobal('fetch', f)
    const r = await api.exportar('csv', 2, 'alterno.csv')
    expect(String(f.mock.calls[0][0])).toBe('/api/exportar?formato=csv&paso=2')
    expect(r.nombre).toBe('zonas.csv')
    expect(await r.blob.text()).toBe('a,b\n1,2\n')
  })
  it('usa el nombre alterno y no envía paso si no hay', async () => {
    const f = vi.fn<typeof fetch>().mockResolvedValue(new Response('x'))
    vi.stubGlobal('fetch', f)
    const r = await api.exportar('parquet', undefined, 'alterno.parquet')
    expect(String(f.mock.calls[0][0])).toBe('/api/exportar?formato=parquet')
    expect(r.nombre).toBe('alterno.parquet')
  })
  it('convierte el error del servidor en ErrorApi con su detalle', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ detalle: 'Excel admite hasta 1.048.575 filas.' }), { status: 422 })),
    )
    await expect(api.exportar('xlsx', 0, 'x.xlsx')).rejects.toMatchObject({ detalle: 'Excel admite hasta 1.048.575 filas.', estado: 422 })
  })
})

describe('DescargarDatos', () => {
  let guardados: string[]
  beforeEach(() => {
    guardados = []
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: () => 'blob:prueba', revokeObjectURL: vi.fn() }))
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      guardados.push(this.download)
    })
  })
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('descarga en el formato elegido', async () => {
    const f = vi.fn<typeof fetch>().mockResolvedValue(new Response('x', { headers: { 'Content-Disposition': 'attachment; filename="v.parquet"' } }))
    vi.stubGlobal('fetch', f)
    render(<DescargarDatos paso={1} nombreArchivo="ventas.csv" filas={200} />)
    fireEvent.change(screen.getByLabelText('Formato'), { target: { value: 'parquet' } })
    fireEvent.click(screen.getByRole('button', { name: 'Descargar datos' }))
    await waitFor(() => expect(guardados).toEqual(['v.parquet']))
    expect(String(f.mock.calls[0][0])).toBe('/api/exportar?formato=parquet&paso=1')
  })

  it('muestra el error del servidor en una alerta', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ detalle: 'Excel admite hasta 1.048.575 filas.' }), { status: 422 })),
    )
    render(<DescargarDatos paso={undefined} nombreArchivo="ventas.csv" filas={200} />)
    fireEvent.change(screen.getByLabelText('Formato'), { target: { value: 'xlsx' } })
    fireEvent.click(screen.getByRole('button', { name: 'Descargar datos' }))
    expect((await screen.findByRole('alert')).textContent).toContain('Excel admite hasta 1.048.575 filas.')
    expect(guardados).toEqual([])
  })
})

describe('guardarArchivo', () => {
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })
  it('libera el enlace blob: unos segundos después, no de inmediato', () => {
    vi.useFakeTimers()
    const revocar = vi.fn()
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: () => 'blob:prueba', revokeObjectURL: revocar }))
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    guardarArchivo(new Blob(['x']), 'a.csv')
    vi.advanceTimersByTime(RETRASO_REVOCAR_MS - 1)
    expect(revocar).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1)
    expect(revocar).toHaveBeenCalledWith('blob:prueba')
  })
})

describe('cancelación y errores de la descarga', () => {
  let guardados: string[]
  beforeEach(() => {
    guardados = []
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: () => 'blob:prueba', revokeObjectURL: vi.fn() }))
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      guardados.push(this.download)
    })
  })
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('api.exportar pasa la señal a fetch', async () => {
    const f = vi.fn<typeof fetch>().mockResolvedValue(new Response('x'))
    vi.stubGlobal('fetch', f)
    const control = new AbortController()
    await api.exportar('csv', 1, 'a.csv', control.signal)
    expect(f.mock.calls[0][1]?.signal).toBe(control.signal)
  })

  it('al desmontar cancela la petición y no guarda ni muestra error', async () => {
    let senal: AbortSignal | undefined
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>().mockImplementation(
        (_url, init) =>
          new Promise((_resolver, rechazar) => {
            senal = init?.signal ?? undefined
            senal?.addEventListener('abort', () => rechazar(new DOMException('cancelado', 'AbortError')))
          }),
      ),
    )
    const { unmount } = render(<DescargarDatos paso={1} nombreArchivo="ventas.csv" filas={200} />)
    fireEvent.click(screen.getByRole('button', { name: 'Descargar datos' }))
    await waitFor(() => expect(senal).toBeDefined())
    unmount()
    expect(senal?.aborted).toBe(true)
    await new Promise((r) => setTimeout(r, 0))
    expect(guardados).toEqual([])
  })

  it('no guarda si la descarga termina después de cancelarse', async () => {
    let terminar: (v: { blob: Blob; nombre: string }) => void = () => {}
    function Sonda() {
      const { descargar } = useDescarga()
      return (
        <button type="button" onClick={() => void descargar(() => new Promise((r) => (terminar = r)))}>
          ir
        </button>
      )
    }
    const { unmount } = render(<Sonda />)
    fireEvent.click(screen.getByRole('button', { name: 'ir' }))
    unmount()
    terminar({ blob: new Blob(['x']), nombre: 'tarde.csv' })
    await new Promise((r) => setTimeout(r, 0))
    expect(guardados).toEqual([])
  })

  function Fallo({ error }: { error: Error }) {
    const { descargar, error: e } = useDescarga()
    return (
      <>
        <button type="button" onClick={() => void descargar(() => Promise.reject(error))}>
          ir
        </button>
        {e && <p role="alert">{e.detalle}</p>}
      </>
    )
  }

  it('un error desconocido muestra un mensaje propio, no el del Error', async () => {
    render(<Fallo error={new Error('TypeError interno xyz')} />)
    fireEvent.click(screen.getByRole('button', { name: 'ir' }))
    expect((await screen.findByRole('alert')).textContent).toBe('No se pudo descargar. Intente de nuevo.')
  })

  it('un ErrorDescarga conserva su mensaje', async () => {
    render(<Fallo error={new ErrorDescarga('Mensaje propio.')} />)
    fireEvent.click(screen.getByRole('button', { name: 'ir' }))
    expect((await screen.findByRole('alert')).textContent).toBe('Mensaje propio.')
  })
})

describe('cancelar la preparación de la descarga', () => {
  afterEach(() => {
    cleanup()
    reiniciarAnuncios()
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  function fetchColgado(): { senal: () => AbortSignal | undefined } {
    let senal: AbortSignal | undefined
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>().mockImplementation(
        (_url, init) =>
          new Promise((_resolver, rechazar) => {
            senal = init?.signal ?? undefined
            senal?.addEventListener('abort', () => rechazar(new DOMException('cancelado', 'AbortError')))
          }),
      ),
    )
    return { senal: () => senal }
  }

  it('el botón Cancelar aborta la petición, anuncia, no muestra error y devuelve el foco', async () => {
    const { senal } = fetchColgado()
    render(
      <AnunciosContexto.Provider value={anunciar}>
        <DescargarDatos paso={1} nombreArchivo="ventas.csv" filas={200} />
      </AnunciosContexto.Provider>,
    )
    expect(screen.queryByRole('button', { name: 'Cancelar' })).toBeNull()
    const descargarBoton = screen.getByRole('button', { name: 'Descargar datos' })
    fireEvent.click(descargarBoton)
    fireEvent.click(await screen.findByRole('button', { name: 'Cancelar' }))
    expect(senal()?.aborted).toBe(true)
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Cancelar' })).toBeNull())
    expect(screen.queryByText('Preparando la descarga…')).toBeNull()
    expect(screen.queryByRole('alert')).toBeNull()
    expect(document.activeElement).toBe(descargarBoton)
    await waitFor(() => expect(leerAnuncio()).toBe('Se canceló la descarga.'), { timeout: ESPERA_ANUNCIO_PRUEBA_MS })
  })

  it('si la descarga termina con el foco en Cancelar, el foco vuelve a «Descargar datos» (A-1)', async () => {
    let responder: (r: Response) => void = () => undefined
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>().mockImplementation(() => new Promise<Response>((resolver) => (responder = resolver))),
    )
    render(<DescargarDatos paso={1} nombreArchivo="ventas.csv" filas={200} />)
    const descargarBoton = screen.getByRole('button', { name: 'Descargar datos' })
    fireEvent.click(descargarBoton)
    const cancelarBoton = await screen.findByRole('button', { name: 'Cancelar' })
    cancelarBoton.focus()
    // Termina sola (aquí con un error del servidor): «Cancelar» desaparece.
    responder(new Response(JSON.stringify({ detalle: 'No se pudo exportar.' }), { status: 422 }))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Cancelar' })).toBeNull())
    await waitFor(() => expect(document.activeElement).toBe(descargarBoton))
  })

  it('después de cancelar se puede descargar de nuevo', async () => {
    fetchColgado()
    render(<DescargarDatos paso={1} nombreArchivo="ventas.csv" filas={200} />)
    fireEvent.click(screen.getByRole('button', { name: 'Descargar datos' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Cancelar' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Cancelar' })).toBeNull())
    fireEvent.click(screen.getByRole('button', { name: 'Descargar datos' }))
    expect(await screen.findByRole('button', { name: 'Cancelar' })).toBeTruthy()
  })

  it('avisa que Excel con más de 200.000 filas tarda, enlazado al botón', () => {
    render(<DescargarDatos paso={1} nombreArchivo="ventas.csv" filas={200_001} />)
    const boton = screen.getByRole('button', { name: 'Descargar datos' })
    expect(boton.getAttribute('aria-describedby')).toBeNull()
    fireEvent.change(screen.getByLabelText('Formato'), { target: { value: 'xlsx' } })
    const nota = 'Excel con muchas filas puede tardar varios segundos. CSV o Parquet son más rápidos.'
    expect(screen.getByText(nota)).toBeTruthy()
    expect(boton.getAttribute('aria-describedby')).toBe(screen.getByText(nota).id)
    fireEvent.change(screen.getByLabelText('Formato'), { target: { value: 'csv' } })
    expect(screen.queryByText(nota)).toBeNull()
  })

  it('con 200.000 filas o menos no muestra la nota', () => {
    render(<DescargarDatos paso={1} nombreArchivo="ventas.csv" filas={200_000} />)
    fireEvent.change(screen.getByLabelText('Formato'), { target: { value: 'xlsx' } })
    expect(screen.queryByText(/puede tardar varios segundos/)).toBeNull()
  })
})

// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ErrorApi, MENSAJE_SESION_VENCIDA, MENSAJE_SIN_CONEXION, api, leerToken } from '../../src/api/cliente.ts'

function ponerToken(contenido: string | null) {
  document.head.innerHTML = contenido === null ? '' : `<meta name="tds-token" content="${contenido}">`
}

const json = (cuerpo: unknown, estado = 200) =>
  new Response(JSON.stringify(cuerpo), { status: estado, headers: { 'Content-Type': 'application/json' } })

describe('leerToken', () => {
  it('lee el token del meta', () => {
    ponerToken('abc123')
    expect(leerToken()).toBe('abc123')
  })
  it('devuelve vacío si falta el meta o la marca no se reemplazó', () => {
    ponerToken(null)
    expect(leerToken()).toBe('')
    ponerToken('%TDS_TOKEN%')
    expect(leerToken()).toBe('')
  })
})

describe('api', () => {
  const fetchSimulado = vi.fn<typeof fetch>()

  beforeEach(() => {
    ponerToken('token-de-prueba')
    vi.stubGlobal('fetch', fetchSimulado)
  })
  afterEach(() => {
    fetchSimulado.mockReset()
    vi.unstubAllGlobals()
  })

  it('envía el token y arma la consulta sin valores vacíos', async () => {
    fetchSimulado.mockResolvedValue(json({ total: 0, filas: [] }))
    await api.filas({ desde: 100, cantidad: 100, orden: 'precio', direccion: 'desc' })
    const [url, init] = fetchSimulado.mock.calls[0]
    expect(url).toBe('/api/dataset/filas?desde=100&cantidad=100&orden=precio&direccion=desc')
    expect((init?.headers as Record<string, string>)['X-TDS-Token']).toBe('token-de-prueba')
  })

  it('omite orden y dirección cuando no se piden', async () => {
    fetchSimulado.mockResolvedValue(json({ total: 0, filas: [] }))
    await api.filas({ desde: 0, cantidad: 100 })
    expect(fetchSimulado.mock.calls[0][0]).toBe('/api/dataset/filas?desde=0&cantidad=100')
  })

  it('abrir envía POST con JSON', async () => {
    fetchSimulado.mockResolvedValue(json({ nombre: 'a.csv', tabla: null, filas: 1, columnas: [] }))
    await api.abrir({ archivo_id: '0/a.csv' })
    const init = fetchSimulado.mock.calls[0][1]
    expect(init?.method).toBe('POST')
    expect(init?.body).toBe('{"archivo_id":"0/a.csv"}')
    expect((init?.headers as Record<string, string>)['Content-Type']).toBe('application/json')
  })

  it('codifica el id de archivo en la consulta', async () => {
    fetchSimulado.mockResolvedValue(json(['Hoja 1']))
    await api.tablas('0/mi carpeta/a&b.xlsx')
    expect(fetchSimulado.mock.calls[0][0]).toBe('/api/archivos/tablas?id=0%2Fmi+carpeta%2Fa%26b.xlsx')
  })

  it('convierte el detalle del servidor en ErrorApi', async () => {
    fetchSimulado.mockResolvedValue(json({ detalle: 'El archivo no existe.' }, 404))
    const error = await api.perfil().catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ErrorApi)
    expect(error).toMatchObject({ detalle: 'El archivo no existe.', estado: 404 })
  })

  it('401 pide recargar la página', async () => {
    fetchSimulado.mockResolvedValue(json({ detalle: 'token' }, 401))
    await expect(api.archivos()).rejects.toMatchObject({ detalle: MENSAJE_SESION_VENCIDA, estado: 401 })
  })

  it('usa un mensaje genérico si el cuerpo no trae detalle', async () => {
    fetchSimulado.mockResolvedValue(new Response('<html>', { status: 500 }))
    await expect(api.archivos()).rejects.toMatchObject({ estado: 500, detalle: expect.stringContaining('Intente de nuevo') })
  })

  it('un fallo de red se informa como falta de conexión', async () => {
    fetchSimulado.mockRejectedValue(new TypeError('Failed to fetch'))
    await expect(api.archivos()).rejects.toMatchObject({ detalle: MENSAJE_SIN_CONEXION, estado: 0 })
  })

  it('una petición cancelada no se convierte en ErrorApi', async () => {
    fetchSimulado.mockRejectedValue(new DOMException('cancelada', 'AbortError'))
    await expect(api.archivos()).rejects.not.toBeInstanceOf(ErrorApi)
  })
})

describe('api de conexiones', () => {
  const fetchSimulado = vi.fn<typeof fetch>()

  beforeEach(() => {
    ponerToken('token-de-prueba')
    vi.stubGlobal('fetch', fetchSimulado)
  })
  afterEach(() => {
    fetchSimulado.mockReset()
    vi.unstubAllGlobals()
  })

  it('borrar usa DELETE, acepta 204 sin cuerpo y envía el token', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(new Response(null, { status: 204 })))
    await expect(api.borrarConexion('a/b')).resolves.toBeUndefined()
    const [url, init] = fetchSimulado.mock.calls[0]
    expect(url).toBe('/api/conexiones/a%2Fb')
    expect(init?.method).toBe('DELETE')
    expect(init?.body).toBeUndefined()
    expect((init?.headers as Record<string, string>)['X-TDS-Token']).toBe('token-de-prueba')
  })

  it('un DELETE fallido trae el detalle del servidor', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json({ detalle: 'No existe esa conexión.' }, 404)))
    await expect(api.borrarConexion('x')).rejects.toMatchObject({ detalle: 'No existe esa conexión.', estado: 404 })
  })

  it('lista conexiones y tablas con GET', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json([])))
    await api.conexiones()
    await api.tablasBD('c 1')
    expect(fetchSimulado.mock.calls[0][0]).toBe('/api/conexiones')
    expect(fetchSimulado.mock.calls[0][1]?.method).toBeUndefined()
    expect(fetchSimulado.mock.calls[1][0]).toBe('/api/conexiones/c%201/tablas')
  })

  it('crear y probar envían POST con JSON', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json({ mensaje: 'ok' })))
    const cuerpo = { nombre: 'n', motor: 'postgresql', servidor: 's', puerto: 5432, base: 'b', usuario: 'u', cifrado: 'verificado' } as const
    await api.probarConexion(cuerpo)
    await api.crearConexion(cuerpo)
    expect(fetchSimulado.mock.calls[0][0]).toBe('/api/conexiones/probar')
    expect(fetchSimulado.mock.calls[1][0]).toBe('/api/conexiones')
    for (const [, init] of fetchSimulado.mock.calls) {
      expect(init?.method).toBe('POST')
      expect(init?.body).toBe(JSON.stringify(cuerpo))
    }
  })

  it('abrirBD envía POST a /api/dataset/bd', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json({ nombre: 'n', tabla: 'public.t', filas: 1, columnas: [] })))
    await api.abrirBD({ conexion_id: 'c', esquema: 'public', tabla: 't', modo: 'completa' })
    expect(fetchSimulado.mock.calls[0][0]).toBe('/api/dataset/bd')
    expect(fetchSimulado.mock.calls[0][1]?.method).toBe('POST')
  })
})

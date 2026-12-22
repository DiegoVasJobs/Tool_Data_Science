// Cabeceras de seguridad y protección de la API (sin navegador: solo el cliente HTTP de Playwright).
import { expect, test } from '@playwright/test'
import { ORIGEN } from './ayudas.ts'

async function leerToken(html: string): Promise<string> {
  const token = /<meta name="tds-token" content="([^"]+)"/.exec(html)?.[1]
  expect(token, 'el HTML debe traer el token de la sesión').toBeTruthy()
  return token as string
}

test.describe('cabeceras de seguridad', () => {
  test('la página principal trae la CSP estricta y las demás cabeceras', async ({ request }) => {
    const respuesta = await request.get('/')

    expect(respuesta.status()).toBe(200)
    const cabeceras = respuesta.headers()
    const csp = cabeceras['content-security-policy']
    expect(csp).toContain("default-src 'self'")
    expect(csp).toContain("script-src 'self'")
    expect(csp).not.toContain('unsafe-inline')
    expect(csp).not.toContain('unsafe-eval')
    expect(cabeceras['x-content-type-options']).toBe('nosniff')
    expect(cabeceras['referrer-policy']).toBe('no-referrer')
    expect(cabeceras['x-frame-options']).toBe('DENY')
    expect(cabeceras['cache-control']).toBe('no-store')
    expect(cabeceras['access-control-allow-origin']).toBeUndefined()
  })

  test('un archivo de /assets/ también trae la CSP y no habilita CORS', async ({ request }) => {
    const html = await (await request.get('/')).text()
    const ruta = /\/assets\/[^"']+\.js/.exec(html)?.[0]
    expect(ruta, 'index.html debe enlazar un script de /assets/').toBeTruthy()

    const respuesta = await request.get(ruta as string)

    expect(respuesta.status()).toBe(200)
    expect(respuesta.headers()['content-security-policy']).toContain("script-src 'self'")
    expect(respuesta.headers()['x-content-type-options']).toBe('nosniff')
    expect(respuesta.headers()['access-control-allow-origin']).toBeUndefined()
  })
})

test.describe('protección de la API', () => {
  test('sin token, /api/archivos responde 401', async ({ request }) => {
    const respuesta = await request.get('/api/archivos')

    expect(respuesta.status()).toBe(401)
  })

  test('con token incorrecto, /api/archivos responde 401', async ({ request }) => {
    const respuesta = await request.get('/api/archivos', { headers: { 'X-TDS-Token': 'token-incorrecto' } })

    expect(respuesta.status()).toBe(401)
  })

  test('con un Host que no es local, el servidor responde 400', async ({ request }) => {
    const respuesta = await request.get('/', { headers: { Host: 'evil.com' } })

    expect(respuesta.status()).toBe(400)
  })

  test('un POST con token correcto pero Origin ajeno responde 403', async ({ request }) => {
    const token = await leerToken(await (await request.get('/')).text())

    const respuesta = await request.post('/api/dataset', {
      headers: { 'X-TDS-Token': token, Origin: 'http://evil.com' },
      data: { archivo_id: '0/ventas_mini.csv' },
    })

    expect(respuesta.status()).toBe(403)
  })

  test('el mismo POST con el Origin del servidor sí se acepta (control de la prueba anterior)', async ({ request }) => {
    const token = await leerToken(await (await request.get('/')).text())

    const respuesta = await request.post('/api/dataset', {
      headers: { 'X-TDS-Token': token, Origin: ORIGEN },
      data: { archivo_id: '0/ventas_mini.csv' },
    })

    expect(respuesta.status()).toBe(200)
  })
})

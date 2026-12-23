// Bases de datos de punta a punta contra un PostgreSQL real en contenedor (datos ficticios).
//
// Requisitos: contenedor de docker/compose.bd-pruebas.yml y la variable TDS_PRUEBA_CONTRASENA (la sube
// `uv run python ../scripts/bd_pruebas.py e2e` desde backend/). global-setup.ts siembra las
// tablas con las semillas del backend. Sin eso, todas las pruebas de este archivo se saltan.
import type { APIRequestContext, Page } from '@playwright/test'
import { expect, irAlInicio, ORIGEN, sinDesplazamientoHorizontal, test } from './ayudas.ts'

const PREFIJO = 'E2E bd'
const PUERTO_POSTGRES = 55432
const CLAVE_INCORRECTA = 'clave-incorrecta-ficticia-1'
// Los números de 4 cifras van sin separador (2500) en la interfaz y en las notas del servidor (app/servicios/formato.py).
const CONSOLA_502 = /^Failed to load resource: the server responded with a status of 502\b/

function contrasena(): string {
  const c = process.env.TDS_PRUEBA_CONTRASENA
  if (!c) throw new Error('Falta TDS_PRUEBA_CONTRASENA')
  return c
}

async function cabecerasApi(request: APIRequestContext): Promise<Record<string, string>> {
  const html = await (await request.get('/')).text()
  const token = /<meta name="tds-token" content="([^"]+)"/.exec(html)?.[1]
  expect(token, 'el HTML debe traer el token de la sesión').toBeTruthy()
  return { 'X-TDS-Token': token as string, Origin: ORIGEN }
}

/** Crea una conexión por API (más rápido que el formulario) y devuelve su nombre. */
async function crearConexionPorApi(request: APIRequestContext, sufijo: string): Promise<string> {
  const nombre = `${PREFIJO} ${sufijo}`
  const r = await request.post('/api/conexiones', {
    headers: await cabecerasApi(request),
    data: {
      nombre,
      motor: 'postgresql',
      servidor: '127.0.0.1',
      puerto: PUERTO_POSTGRES,
      base: 'tds_prueba',
      usuario: 'tds_prueba',
      contrasena: contrasena(),
    },
  })
  expect(r.status(), 'crear la conexión por API').toBe(201)
  return nombre
}

const regionBases = (page: Page) => page.getByRole('region', { name: 'Bases de datos' })

async function llenarFormulario(page: Page, nombre: string, clave: string): Promise<void> {
  const region = regionBases(page)
  await region.getByRole('button', { name: 'Nueva conexión' }).click()
  await region.getByLabel('Nombre', { exact: true }).fill(nombre)
  await region.getByLabel('Puerto').fill(String(PUERTO_POSTGRES))
  await region.getByRole('textbox', { name: 'Base de datos' }).fill('tds_prueba')
  await region.getByLabel('Usuario').fill('tds_prueba')
  await region.getByLabel('Contraseña').fill(clave)
}

/** Abre "Ver tablas", elige ventas.pedidos y deja visibles las opciones de carga. */
async function elegirPedidos(page: Page, nombre: string): Promise<void> {
  const region = regionBases(page)
  await region.getByRole('button', { name: new RegExp(`^Ver tablas de ${nombre}$`) }).click()
  await region.getByRole('button', { name: /^ventas pedidos$/ }).click()
  await expect(region.getByText('Qué cargar de ventas.pedidos')).toBeVisible()
}

test.describe('bases de datos con PostgreSQL real', () => {
  test.beforeEach(() => {
    test.skip(
      process.env.TDS_E2E_BD !== '1',
      `Pruebas de bases de datos saltadas: ${process.env.TDS_E2E_BD_MOTIVO || 'no hay PostgreSQL de prueba'}`,
    )
  })

  // Deja el servidor como estaba, también si la prueba falla: borra por API toda conexión creada aquí.
  test.afterEach(async ({ request }) => {
    if (process.env.TDS_E2E_BD !== '1') return
    const cabeceras = await cabecerasApi(request)
    const lista = await (await request.get('/api/conexiones', { headers: cabeceras })).json()
    for (const c of lista as { id: string; nombre: string }[]) {
      if (c.nombre.startsWith(PREFIJO)) await request.delete(`/api/conexiones/${c.id}`, { headers: cabeceras })
    }
  })

  test('crear una conexión desde el formulario la lista sin guardar la contraseña a la vista', async ({ page, request }) => {
    const nombre = `${PREFIJO} crear`
    await irAlInicio(page)
    await llenarFormulario(page, nombre, contrasena())
    const region = regionBases(page)

    await region.getByRole('button', { name: 'Probar', exact: true }).click()
    await expect(region.getByText('Conexión correcta.')).toBeVisible()
    await region.getByRole('button', { name: 'Guardar', exact: true }).click()

    await expect(region.getByText(`Se guardó la conexión ${nombre}.`)).toBeVisible()
    const elemento = region.getByRole('listitem').filter({ hasText: nombre })
    await expect(elemento).toContainText(`PostgreSQL · 127.0.0.1:${PUERTO_POSTGRES}/tds_prueba`)
    await expect(region.getByRole('heading', { name: 'Nueva conexión' })).toHaveCount(0)

    expect(await page.content(), 'la contraseña no debe estar en el DOM').not.toContain(contrasena())
    const almacenes = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]))
    expect(almacenes, 'la contraseña no debe estar en localStorage ni sessionStorage').not.toContain(contrasena())
    const respuesta = await (await request.get('/api/conexiones', { headers: await cabecerasApi(request) })).text()
    expect(respuesta, 'la API no devuelve la contraseña').not.toContain(contrasena())
    await sinDesplazamientoHorizontal(page)
  })

  test('ver tablas muestra pedidos, la vista y la tabla rara, y la búsqueda filtra', async ({ page, request }) => {
    const nombre = await crearConexionPorApi(request, 'tablas')
    await irAlInicio(page)
    const region = regionBases(page)

    await region.getByRole('button', { name: new RegExp(`^Ver tablas de ${nombre}$`) }).click()

    const lista = region.getByRole('list', { name: `Tablas de ${nombre}` })
    await expect(lista.getByRole('button', { name: /^ventas pedidos$/ })).toBeVisible()
    await expect(lista.getByRole('button', { name: /^ventas pedidos_vista$/ })).toBeVisible()
    await expect(lista.getByRole('button', { name: /^ventas Tabla "Rara" 2$/ })).toBeVisible()
    await expect(lista.getByRole('button', { name: /^ventas sin_filas$/ })).toBeVisible()
    await expect(lista.getByRole('button', { name: /^ventas pedidos_resumen$/ })).toBeVisible() // vista materializada
    // Las semillas agregan otras tablas de prueba (por ejemplo, un esquema llamado «sys»): el conteo
    // debe coincidir con los botones de la lista, sean cuantos sean.
    const total = await lista.getByRole('button').count()
    expect(total).toBeGreaterThanOrEqual(5)
    await expect(region.getByText(`${total} tablas`, { exact: true })).toBeVisible()

    await region.getByLabel('Buscar tabla').fill('vista')
    await expect(lista.getByRole('button')).toHaveCount(1)
    await expect(lista.getByRole('button', { name: /^ventas pedidos_vista$/ })).toBeVisible()
    await expect(region.getByText(`1 de ${total} tablas`, { exact: true })).toBeVisible()

    await region.getByLabel('Buscar tabla').fill('no-existe-ninguna')
    await expect(region.getByText('Ninguna tabla coincide con la búsqueda.')).toBeVisible()
    await sinDesplazamientoHorizontal(page)
  })

  test('abrir una parte de 1000 filas muestra la tabla, la nota de recorte y el perfil', async ({ page, request }) => {
    const nombre = await crearConexionPorApi(request, 'parte')
    await irAlInicio(page)
    await elegirPedidos(page, nombre)
    const region = regionBases(page)

    await region.getByRole('textbox', { name: 'Una parte: las primeras filas' }).fill('1000')
    await region.getByRole('button', { name: 'Abrir', exact: true }).click()

    await expect(page.getByRole('heading', { level: 2, name: `${nombre} · Tabla ventas.pedidos` })).toBeVisible()
    await expect(page.getByText(/^1000 filas · 9 columnas$/)).toBeVisible()
    // La misma nota se repite en la región viva (anuncio); aquí se mira la que ve la persona.
    const nota = page.locator('.nota-abierta')
    await expect(nota).toContainText('Se cargaron las primeras 1000 filas; la tabla tiene más.')
    await expect(nota).toContainText('No se copiaron las columnas binarias: adjunto.')
    const tabla = page.getByRole('table', { name: `Filas de ${nombre}` })
    await expect(tabla.locator('tbody tr')).toHaveCount(100)
    await expect(page.getByText('Filas 1–100 de 1000')).toBeVisible()
    await expect(tabla.getByRole('columnheader', { name: 'cliente', exact: true })).toBeVisible()

    await page.getByRole('tab', { name: 'Perfil' }).click()
    await expect(page.getByRole('list', { name: 'Perfil de cada columna' })).toBeVisible()
    await sinDesplazamientoHorizontal(page)
  })

  test('abrir toda la tabla carga las 2.500 filas sin aviso de recorte', async ({ page, request }) => {
    const nombre = await crearConexionPorApi(request, 'completa')
    await irAlInicio(page)
    await elegirPedidos(page, nombre)
    const region = regionBases(page)

    await region.getByRole('radio', { name: 'Toda la tabla' }).check()
    await region.getByRole('button', { name: 'Abrir', exact: true }).click()

    await expect(page.getByRole('heading', { level: 2, name: `${nombre} · Tabla ventas.pedidos` })).toBeVisible()
    await expect(page.getByText(/^2500 filas · 9 columnas$/)).toBeVisible()
    await expect(page.locator('.nota-abierta')).not.toContainText('Se cargaron las primeras')
    await expect(page.getByRole('status').filter({ hasText: 'Se abrió' })).not.toContainText('Se cargaron las primeras')
    await expect(page.getByText('Filas 1–100 de 2500')).toBeVisible()
    await sinDesplazamientoHorizontal(page)
  })

  test('una contraseña incorrecta al probar muestra un error de una frase sin la contraseña', async ({ page, vigilancia }) => {
    vigilancia.permitirConsola(CONSOLA_502)
    await irAlInicio(page)
    await llenarFormulario(page, `${PREFIJO} clave mala`, CLAVE_INCORRECTA)
    const region = regionBases(page)

    await region.getByRole('button', { name: 'Probar', exact: true }).click()

    const error = region.getByRole('alert').filter({ hasText: 'No se pudo conectar' })
    await expect(error).toBeVisible()
    await expect(error).toContainText('revise servidor, puerto, usuario y contraseña.')
    await expect(error).not.toContainText(CLAVE_INCORRECTA)
    expect(await page.content()).not.toContain(contrasena())
    await expect(region.getByText('Conexión correcta.')).toHaveCount(0)
    await sinDesplazamientoHorizontal(page)
  })

  test('borrar una conexión con la confirmación la quita de la lista', async ({ page, request }) => {
    const nombre = await crearConexionPorApi(request, 'borrar')
    await irAlInicio(page)
    const region = regionBases(page)
    const elemento = region.getByRole('listitem').filter({ hasText: nombre })
    await expect(elemento).toBeVisible()

    await region.getByRole('button', { name: new RegExp(`^Borrar ${nombre}$`) }).click()
    await expect(region.getByText(`¿Borrar la conexión «${nombre}»?`)).toBeVisible()
    await region.getByRole('button', { name: 'Sí, borrar' }).click()

    await expect(region.getByText(`Se borró la conexión ${nombre}.`)).toBeVisible()
    await expect(elemento).toHaveCount(0)
    const lista = await (await request.get('/api/conexiones', { headers: await cabecerasApi(request) })).json()
    expect((lista as { nombre: string }[]).map((c) => c.nombre)).not.toContain(nombre)
    await sinDesplazamientoHorizontal(page)
  })
})

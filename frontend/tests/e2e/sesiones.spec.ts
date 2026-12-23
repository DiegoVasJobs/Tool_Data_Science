// Sesiones guardadas (Fase 6, ADR 0006): guardar, reabrir tras recargar, renombrar, borrar con confirmación,
// exportar, importar (válida, dañada y con un paso que falla) y panel sin desplazamiento a 360 px.
// Datos: ventas_mini.csv (ficticio). Cada prueba usa nombres propios con el proyecto y borra sus sesiones al terminar.
import type { Locator, Page, TestInfo } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { abrirArchivo, capturar, expect, leerVentas, sinDesplazamientoHorizontal, test } from './ayudas.ts'

const MINIMO_UNIDADES = 10
const DESCRIPCION_FILTRO = `Filtrar: unidades mayor que ${MINIMO_UNIDADES}`
const DESCRIPCION_AGRUPAR = 'Agrupar por region y calcular conteo'
const ERROR_400 = /^Failed to load resource: the server responded with a status of 400\b/

const prefijo = (testInfo: TestInfo) => `e2e-${testInfo.project.name}-`
const nombreDe = (testInfo: TestInfo, tema: string) => `${prefijo(testInfo)}${tema}`

const panel = (page: Page) => page.getByRole('region', { name: 'Sesiones' })
const filaSesion = (page: Page, nombre: string) => panel(page).getByRole('listitem').filter({ has: page.getByText(nombre, { exact: true }) })
const botonDe = (page: Page, accion: string, nombre: string) => panel(page).getByRole('button', { name: `${accion} ${nombre}`, exact: true })
const lista = (page: Page) => page.getByRole('list', { name: /^Pasos del viaje/ })
const itemPaso = (page: Page, numero: number) => lista(page).getByRole('button', { name: new RegExp(`^Paso ${numero}:`) })
const formulario = (page: Page) => page.getByRole('form', { name: 'Agregar paso' })

/** En celular el panel de sesiones está plegado: se despliega si hace falta. */
async function mostrarSesiones(page: Page): Promise<void> {
  await expect(page.getByRole('heading', { level: 2, name: 'Sesiones' })).toBeVisible()
  const mostrar = page.getByRole('button', { name: 'Mostrar sesiones' })
  if (await mostrar.isVisible()) await mostrar.click()
  await expect(panel(page).getByRole('button', { name: 'Importar sesión' })).toBeVisible()
}

/** Abre una sesión importada: pide confirmación en línea, con el foco en «Cancelar». */
async function abrirImportada(page: Page, nombre: string): Promise<void> {
  await botonDe(page, 'Abrir', nombre).click()
  const confirmacion = panel(page).getByRole('group', { name: /Esta sesión viene de un archivo importado/ })
  await expect(confirmacion).toBeVisible()
  await confirmacion.getByRole('button', { name: 'Sí, abrir' }).click()
}

async function irAViaje(page: Page): Promise<void> {
  await abrirArchivo(page, 'ventas_mini.csv')
  await page.getByRole('tab', { name: 'Viaje' }).click()
  await expect(page.getByText('Todavía no hay pasos.')).toBeVisible()
}

async function agregarPaso(page: Page, numero: number, llenar: (f: Locator) => Promise<void>): Promise<void> {
  await page.locator('.viaje-acciones').getByRole('button', { name: 'Agregar paso' }).click()
  const f = formulario(page)
  await expect(f).toBeVisible()
  await llenar(f)
  await f.getByRole('button', { name: 'Agregar este paso' }).click()
  await expect(itemPaso(page, numero)).toBeVisible()
  await expect(f).toHaveCount(0)
}

/** Abre ventas_mini.csv con 2 pasos: filtrar unidades > 10 y agrupar por región. */
async function viajeConDosPasos(page: Page): Promise<void> {
  await irAViaje(page)
  await agregarPaso(page, 1, async (f) => {
    await f.getByLabel('Columna', { exact: true }).selectOption('unidades')
    await f.getByLabel('Condición').selectOption({ label: 'es mayor que' })
    await f.getByLabel('Valor', { exact: true }).fill(String(MINIMO_UNIDADES))
  })
  await agregarPaso(page, 2, async (f) => {
    await f.getByLabel('Qué quiere hacer').selectOption({ label: 'Agrupar y resumir' })
    await f.getByRole('checkbox', { name: 'region', exact: true }).check()
  })
  await expect(itemPaso(page, 2)).toContainText(DESCRIPCION_AGRUPAR)
}

async function guardarSesion(page: Page, nombre: string): Promise<void> {
  await page.getByRole('button', { name: 'Guardar sesión', exact: true }).click()
  const f = page.getByRole('form', { name: 'Guardar sesión' })
  await f.getByLabel('Nombre de la sesión').fill(nombre)
  await f.getByRole('button', { name: 'Guardar', exact: true }).click()
  await expect(page.getByText(`Se guardó la sesión «${nombre}».`)).toBeVisible()
}

/** Filas de la tabla del paso elegido (texto de cada celda). */
async function filasDeLaTabla(page: Page): Promise<string[][]> {
  await page.getByRole('tab', { name: 'Tabla' }).click()
  const tabla = page.getByRole('table', { name: 'Filas de ventas_mini.csv' })
  await expect(tabla.locator('tbody tr').first()).toBeVisible()
  return tabla.locator('tbody tr').evaluateAll((trs) => trs.map((tr) => [...tr.querySelectorAll('td')].map((td) => td.textContent ?? '')))
}

function sesionHechaAMano(nombre: string, pasos: unknown[]): Buffer {
  const ahora = new Date().toISOString()
  return Buffer.from(
    JSON.stringify({
      formato: 'tool-data-science/sesion',
      version: 1,
      nombre,
      creada: ahora,
      actualizada: ahora,
      origen: { tipo: 'archivo', archivo_id: '0/ventas_mini.csv', tabla: null },
      pasos,
    }),
  )
}

async function importarArchivo(page: Page, nombre: string, contenido: Buffer | string): Promise<void> {
  await panel(page)
    .getByLabel('Archivo de sesión (.json)')
    .setInputFiles({ name: nombre, mimeType: 'application/json', buffer: Buffer.from(contenido) })
}

// Las sesiones y los pasos quedan en el servidor: se borran las sesiones de esta prueba (por su prefijo) y los pasos.
test.afterEach(async ({ page }, testInfo) => {
  await page
    .evaluate(async (pref) => {
      const token = document.querySelector('meta[name="tds-token"]')?.getAttribute('content') ?? ''
      const cabeceras = { 'X-TDS-Token': token }
      const respuesta = await fetch('/api/sesiones', { headers: cabeceras })
      const sesiones: { id: string; nombre: string }[] = respuesta.ok ? await respuesta.json() : []
      for (const s of sesiones) {
        if (s.nombre.startsWith(pref)) await fetch(`/api/sesiones/${s.id}`, { method: 'DELETE', headers: cabeceras })
      }
      await fetch('/api/pasos', { method: 'DELETE', headers: cabeceras })
    }, prefijo(testInfo))
    .catch(() => undefined)
})

test.describe('sesiones guardadas', () => {
  test('guardar con 2 pasos, recargar la página y abrir la sesión devuelve el archivo, los pasos y las mismas filas', async ({ page }, testInfo) => {
    const nombre = nombreDe(testInfo, 'guardar-y-reabrir')
    const regiones = new Set(leerVentas().filter((f) => f.unidades > MINIMO_UNIDADES).map((f) => f.region))
    await viajeConDosPasos(page)
    const antes = await filasDeLaTabla(page)
    expect(antes.length).toBe(regiones.size)
    await guardarSesion(page, nombre)

    await page.reload()
    await mostrarSesiones(page)
    await expect(page.getByRole('heading', { level: 2, name: /^ventas_mini\.csv/ })).toHaveCount(0)
    const fila = filaSesion(page, nombre)
    await expect(fila).toContainText('2 pasos')
    await capturar(page, testInfo, '-lista')
    await sinDesplazamientoHorizontal(page)
    await botonDe(page, 'Abrir', nombre).click()

    await expect(page.getByRole('heading', { level: 2, name: /^ventas_mini\.csv/ })).toBeVisible()
    await page.getByRole('tab', { name: 'Viaje' }).click()
    await expect(lista(page).getByRole('button')).toHaveCount(3)
    await expect(itemPaso(page, 1)).toContainText(DESCRIPCION_FILTRO)
    await expect(itemPaso(page, 2)).toContainText(DESCRIPCION_AGRUPAR)
    await expect(page.locator('.paso-mostrado')).toHaveText(`Mostrando: Paso 2 de 2: ${DESCRIPCION_AGRUPAR}`)
    expect(await filasDeLaTabla(page)).toEqual(antes)
    await sinDesplazamientoHorizontal(page)
  })

  test('renombrar cambia el nombre en la lista y devuelve el foco al botón Renombrar', async ({ page }, testInfo) => {
    const nombre = nombreDe(testInfo, 'renombrar-antes')
    const nuevo = nombreDe(testInfo, 'renombrar-despues')
    await abrirArchivo(page, 'ventas_mini.csv')
    await guardarSesion(page, nombre)
    await mostrarSesiones(page)

    await botonDe(page, 'Renombrar', nombre).click()
    const f = panel(page).getByRole('form', { name: `Renombrar la sesión ${nombre}` })
    await expect(f.getByLabel('Nuevo nombre')).toBeFocused()
    await f.getByLabel('Nuevo nombre').fill(nuevo)
    await f.getByRole('button', { name: 'Guardar nombre' }).click()

    await expect(panel(page).getByText(`Se renombró la sesión «${nuevo}».`)).toBeVisible()
    await expect(filaSesion(page, nuevo)).toBeVisible()
    await expect(filaSesion(page, nombre)).toHaveCount(0)
    await expect(botonDe(page, 'Renombrar', nuevo)).toBeFocused()
    await sinDesplazamientoHorizontal(page)
  })

  test('borrar pide confirmación con el foco en Cancelar; Escape cancela y confirmar quita la sesión', async ({ page }, testInfo) => {
    const nombre = nombreDe(testInfo, 'borrar')
    await abrirArchivo(page, 'ventas_mini.csv')
    await guardarSesion(page, nombre)
    await mostrarSesiones(page)
    const confirmacion = panel(page).getByRole('group', { name: new RegExp(`¿Borrar la sesión «${nombre}»\\?`) })

    await botonDe(page, 'Borrar', nombre).click()
    await expect(confirmacion).toBeVisible()
    await expect(confirmacion.getByRole('button', { name: 'Cancelar' })).toBeFocused()
    await capturar(page, testInfo, '-confirmar-borrado')
    await page.keyboard.press('Escape')
    await expect(confirmacion).toHaveCount(0)
    await expect(botonDe(page, 'Borrar', nombre)).toBeFocused()
    await expect(filaSesion(page, nombre)).toBeVisible()

    await botonDe(page, 'Borrar', nombre).click()
    await confirmacion.getByRole('button', { name: 'Sí, borrar' }).click()

    await expect(panel(page).getByText(`Se borró la sesión «${nombre}».`)).toBeVisible()
    await expect(filaSesion(page, nombre)).toHaveCount(0)
    await expect(panel(page).getByRole('button', { name: 'Importar sesión' })).toBeFocused()
    await sinDesplazamientoHorizontal(page)
  })

  test('exportar descarga un .json con la receta, e importarlo agrega otra sesión que se puede abrir', async ({ page }, testInfo) => {
    const nombre = nombreDe(testInfo, 'exportar')
    const importada = nombreDe(testInfo, 'exportar-importada')
    await viajeConDosPasos(page)
    await guardarSesion(page, nombre)
    await mostrarSesiones(page)

    const espera = page.waitForEvent('download')
    await botonDe(page, 'Exportar', nombre).click()
    const descarga = await espera
    expect(descarga.suggestedFilename()).toMatch(/\.json$/)
    const exportada = JSON.parse(readFileSync(await descarga.path(), 'utf-8')) as {
      formato: string
      version: number
      nombre: string
      origen: { tipo: string; archivo_id: string }
      pasos: { tipo: string }[]
    }
    expect(exportada.formato).toBe('tool-data-science/sesion')
    expect(exportada.version).toBe(1)
    expect(exportada.nombre).toBe(nombre)
    expect(exportada.origen.tipo).toBe('archivo')
    expect(exportada.pasos.map((p) => p.tipo)).toEqual(['filtrar', 'agrupar'])

    // Como en otra computadora: se importa el mismo contenido con otro nombre para distinguir la copia.
    await importarArchivo(page, descarga.suggestedFilename(), JSON.stringify({ ...exportada, nombre: importada }))

    await expect(panel(page).getByText(`Se importó la sesión «${importada}».`)).toBeVisible()
    await expect(filaSesion(page, importada)).toContainText('2 pasos')
    await expect(filaSesion(page, nombre)).toBeVisible()
    await capturar(page, testInfo, '-lista')
    await sinDesplazamientoHorizontal(page)

    await page.reload()
    await mostrarSesiones(page)
    await abrirImportada(page, importada)
    await expect(page.getByRole('heading', { level: 2, name: /^ventas_mini\.csv/ })).toBeVisible()
    await page.getByRole('tab', { name: 'Viaje' }).click()
    await expect(lista(page).getByRole('button')).toHaveCount(3)
    await expect(itemPaso(page, 2)).toContainText(DESCRIPCION_AGRUPAR)
  })

  test('importar un JSON que no es una sesión muestra el error en una frase y no agrega nada', async ({ page, vigilancia }, testInfo) => {
    vigilancia.permitirConsola(ERROR_400)
    await irAlInicioConSesiones(page)
    const antes = await panel(page).getByRole('listitem').count()

    await importarArchivo(page, 'otra-cosa.json', JSON.stringify({ formato: 'otra-cosa', hola: 1 }))

    await expect(panel(page).getByRole('alert')).toContainText('El archivo no es una sesión válida de Tool Data Science.')
    await expect(panel(page).getByRole('listitem')).toHaveCount(antes)
    await expect(panel(page).getByRole('button', { name: 'Importar sesión' })).toBeFocused()
    await capturar(page, testInfo, '-error')
    await sinDesplazamientoHorizontal(page)
  })

  test('importar un archivo que ni siquiera es JSON se explica sin enviarlo al servidor', async ({ page }) => {
    await irAlInicioConSesiones(page)
    const antes = await panel(page).getByRole('listitem').count()

    await importarArchivo(page, 'roto.json', 'esto no es json {')

    await expect(panel(page).getByRole('alert')).toContainText('No se pudo leer el archivo como una sesión')
    await expect(panel(page).getByRole('listitem')).toHaveCount(antes)
    await sinDesplazamientoHorizontal(page)
  })

  test('si un paso falla al reabrir, se abre el archivo con los pasos anteriores y un aviso dice cuál falló', async ({ page }, testInfo) => {
    const nombre = nombreDe(testInfo, 'paso-que-falla')
    const pasoBueno = { tipo: 'filtrar', columna: 'unidades', operador: 'mayor', valor: MINIMO_UNIDADES }
    const pasoMalo = { tipo: 'filtrar', columna: 'columna_que_no_existe', operador: 'igual', valor: 1 }
    await irAlInicioConSesiones(page)
    await importarArchivo(page, 'a-mano.json', sesionHechaAMano(nombre, [pasoBueno, pasoMalo]))
    await expect(filaSesion(page, nombre)).toContainText('2 pasos')

    await abrirImportada(page, nombre)

    await expect(page.getByRole('heading', { level: 2, name: /^ventas_mini\.csv/ })).toBeVisible()
    const aviso = page.locator('.advertencia').filter({ hasText: /Se aplicó 1 de 2 pasos; el paso 2/ })
    await expect(aviso).toBeVisible()
    await expect(aviso).toContainText('columna_que_no_existe')
    await capturar(page, testInfo, '-aviso')
    await page.getByRole('tab', { name: 'Viaje' }).click()
    await expect(lista(page).getByRole('button')).toHaveCount(2)
    await expect(itemPaso(page, 1)).toContainText(DESCRIPCION_FILTRO)
    await sinDesplazamientoHorizontal(page)
  })

  test('con un único paso que falla, el aviso lo dice y se abre el archivo sin pasos', async ({ page }, testInfo) => {
    const nombre = nombreDe(testInfo, 'unico-paso-malo')
    await irAlInicioConSesiones(page)
    await importarArchivo(
      page,
      'a-mano.json',
      sesionHechaAMano(nombre, [{ tipo: 'filtrar', columna: 'columna_que_no_existe', operador: 'igual', valor: 1 }]),
    )

    await abrirImportada(page, nombre)

    await expect(page.getByRole('heading', { level: 2, name: /^ventas_mini\.csv/ })).toBeVisible()
    await expect(page.locator('.advertencia').filter({ hasText: /No se pudo aplicar el único paso/ })).toBeVisible()
    await page.getByRole('tab', { name: 'Viaje' }).click()
    await expect(page.getByText('Todavía no hay pasos.')).toBeVisible()
    await capturar(page, testInfo, '-aviso')
  })

  test('una sesión importada se marca, pide confirmar al abrirla y deja de marcarse después de abrirla', async ({ page }, testInfo) => {
    const nombre = nombreDe(testInfo, 'importada-marcada')
    const pasoBueno = { tipo: 'filtrar', columna: 'unidades', operador: 'mayor', valor: MINIMO_UNIDADES }
    await irAlInicioConSesiones(page)
    await importarArchivo(page, 'a-mano.json', sesionHechaAMano(nombre, [pasoBueno]))
    const fila = filaSesion(page, nombre)
    await expect(fila.getByText('Importada', { exact: true })).toBeVisible()

    await botonDe(page, 'Abrir', nombre).click()
    const confirmacion = panel(page).getByRole('group', { name: /Esta sesión viene de un archivo importado/ })
    await expect(confirmacion).toContainText('Se abrirá ventas_mini.csv y se aplicará 1 paso. ¿Abrirla?')
    await expect(confirmacion.getByRole('button', { name: 'Cancelar' })).toBeFocused()
    await capturar(page, testInfo, '-confirmar-abrir')
    await sinDesplazamientoHorizontal(page)
    await page.keyboard.press('Escape')
    await expect(confirmacion).toHaveCount(0)
    await expect(botonDe(page, 'Abrir', nombre)).toBeFocused()

    await abrirImportada(page, nombre)
    await expect(page.getByRole('heading', { level: 2, name: /^ventas_mini\.csv/ })).toBeVisible()

    await page.reload()
    await mostrarSesiones(page)
    await expect(filaSesion(page, nombre)).toBeVisible()
    await expect(filaSesion(page, nombre).getByText('Importada', { exact: true })).toHaveCount(0)
    await sinDesplazamientoHorizontal(page)
  })
})

async function irAlInicioConSesiones(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByRole('button', { name: /^ventas_mini\.csv/ })).toBeVisible()
  await mostrarSesiones(page)
}

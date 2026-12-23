// Pestaña "Viaje": agregar, elegir, deshacer y quitar pasos; unir con otro archivo; errores de validación;
// diagrama decorativo, Sankey con su tabla y uso con teclado. Datos: ventas_mini.csv y libro_dos_hojas.xlsx (ficticios).
import type { Locator, Page } from '@playwright/test'
import { abrirArchivo, capturar, expect, leerVentas, sinDesplazamientoHorizontal, test } from './ayudas.ts'

const MINIMO_UNIDADES = 10
const REGIONES_DEL_LIBRO = ['Región Norte', 'Región Sur', 'Región Este', 'Región Oeste']

const DESCRIPCION_FILTRO = `Filtrar: unidades mayor que ${MINIMO_UNIDADES}`
// El servidor escribe los números como la interfaz: «2», no «2.0» (app/dominio/sql.py, mostrar_numero).
const DESCRIPCION_CALCULO = 'Columna nueva doble_unidades = unidades × 2'
const DESCRIPCION_AGRUPAR = 'Agrupar por region y calcular conteo'

const filtradas = () => leerVentas().filter((f) => f.unidades > MINIMO_UNIDADES)

function conteoPorRegion(): Map<string, number> {
  const conteo = new Map<string, number>()
  for (const f of filtradas()) conteo.set(f.region, (conteo.get(f.region) ?? 0) + 1)
  return conteo
}

const lista = (page: Page) => page.getByRole('list', { name: /^Pasos del viaje/ })
const itemPaso = (page: Page, numero: number) => lista(page).getByRole('button', { name: new RegExp(`^Paso ${numero}:`) })
const formulario = (page: Page) => page.getByRole('form', { name: 'Agregar paso' })
const mostrando = (page: Page) => page.locator('.paso-mostrado')

async function abrirViaje(page: Page): Promise<void> {
  await abrirArchivo(page, 'ventas_mini.csv')
  await page.getByRole('tab', { name: 'Viaje' }).click()
  await expect(page.getByRole('heading', { level: 3, name: 'Recorrido de los datos' })).toBeVisible()
  await expect(page.getByText('Todavía no hay pasos.')).toBeVisible()
}

async function abrirFormulario(page: Page): Promise<Locator> {
  await page.locator('.viaje-acciones').getByRole('button', { name: 'Agregar paso' }).click()
  const f = formulario(page)
  await expect(f).toBeVisible()
  return f
}

/** Envía el formulario y espera a que el paso aparezca en la lista y el formulario se cierre. */
async function enviarYEsperar(page: Page, numero: number): Promise<void> {
  await formulario(page).getByRole('button', { name: 'Agregar este paso' }).click()
  await expect(itemPaso(page, numero)).toBeVisible()
  await expect(formulario(page)).toHaveCount(0)
}

async function agregarFiltro(page: Page): Promise<void> {
  const f = await abrirFormulario(page)
  await f.getByLabel('Columna', { exact: true }).selectOption('unidades')
  await f.getByLabel('Condición').selectOption({ label: 'es mayor que' })
  await f.getByLabel('Valor', { exact: true }).fill(String(MINIMO_UNIDADES))
  await enviarYEsperar(page, 1)
}

async function agregarCalculo(page: Page): Promise<void> {
  const f = await abrirFormulario(page)
  await f.getByLabel('Qué quiere hacer').selectOption({ label: 'Calcular una columna nueva' })
  await f.getByLabel('Nombre de la columna nueva').fill('doble_unidades')
  await f.getByLabel('Primera columna').selectOption('unidades')
  await f.getByLabel('Operación').selectOption({ label: 'Multiplicación (×)' })
  await f.getByLabel('Con', { exact: true }).selectOption({ label: 'Un número fijo' })
  await f.getByLabel('Número', { exact: true }).fill('2')
  await enviarYEsperar(page, 2)
}

async function agregarAgrupacion(page: Page): Promise<void> {
  const f = await abrirFormulario(page)
  await f.getByLabel('Qué quiere hacer').selectOption({ label: 'Agrupar y resumir' })
  await f.getByRole('checkbox', { name: 'region', exact: true }).check()
  await enviarYEsperar(page, 3)
}

async function tresPasos(page: Page): Promise<void> {
  await abrirViaje(page)
  await agregarFiltro(page)
  await agregarCalculo(page)
  await agregarAgrupacion(page)
}

/** Texto de cada celda del cuerpo de una tabla. */
const celdas = (tabla: Locator) =>
  tabla.locator('tbody tr').evaluateAll((trs) => trs.map((tr) => [...tr.querySelectorAll('td')].map((td) => td.textContent ?? '')))

async function focoVisible(page: Page): Promise<void> {
  const estado = await page.evaluate(() => {
    const el = document.activeElement as HTMLElement
    const estilo = getComputedStyle(el)
    const contorno = estilo.outlineStyle !== 'none' && parseFloat(estilo.outlineWidth) > 0
    return { visible: el.matches(':focus-visible'), indicador: contorno || estilo.boxShadow !== 'none' }
  })
  expect(estado, 'el foco debe verse').toEqual({ visible: true, indicador: true })
}

// Los pasos viven en el servidor mientras el archivo sigue abierto: se quitan al terminar cada prueba.
test.afterEach(async ({ page }) => {
  await page
    .evaluate(async () => {
      const token = document.querySelector('meta[name="tds-token"]')?.getAttribute('content') ?? ''
      await fetch('/api/pasos', { method: 'DELETE', headers: { 'X-TDS-Token': token } })
    })
    .catch(() => undefined)
})

test.describe('viaje de los datos', () => {
  test('sin pasos, el origen muestra sus filas y columnas y el diagrama se dibuja sin elementos enfocables', async ({ page }) => {
    await abrirViaje(page)

    const origen = lista(page).getByRole('button', { name: /^Origen/ })
    await expect(origen).toContainText('ventas_mini.csv · 200 filas · 8 columnas')
    await expect(origen).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByRole('region', { name: 'Origen' })).toContainText('200')

    const diagrama = page.locator('.diagrama-viaje')
    await expect(diagrama.locator('.react-flow__viewport')).toBeVisible()
    await expect(diagrama.locator('.react-flow__node')).toHaveCount(1)
    await expect(diagrama).toHaveAttribute('aria-hidden', 'true')
    const enfocables = await diagrama.evaluate(
      (el) =>
        [...el.querySelectorAll('a[href], button, input, select, textarea, [tabindex]')]
          .filter((n) => n.getAttribute('tabindex') !== '-1')
          .map((n) => `${n.tagName.toLowerCase()}.${n.className}`),
    )
    expect(enfocables, 'elementos enfocables dentro del diagrama oculto').toEqual([])
    await sinDesplazamientoHorizontal(page)
  })

  test('filtrar muestra el paso 1 con sus filas descartadas, el detalle antes y después, y la tabla filtrada', async ({ page }) => {
    const quedan = filtradas().length
    const descartadas = 200 - quedan
    // El filtro debe separar las filas: si el fixture cambiara y dejara todas o ninguna, la prueba no distinguiría nada.
    expect(quedan).toBeGreaterThan(0)
    expect(descartadas).toBeGreaterThan(0)
    expect(conteoPorRegion().size).toBeGreaterThan(1)
    await abrirViaje(page)

    await agregarFiltro(page)

    const paso = itemPaso(page, 1)
    await expect(paso).toContainText(DESCRIPCION_FILTRO)
    await expect(paso).toContainText(`${quedan} filas · 8 columnas · ${descartadas} filas descartadas`)
    await expect(paso).toHaveAttribute('aria-pressed', 'true')
    await expect(mostrando(page)).toHaveText(`Mostrando: Paso 1 de 1: ${DESCRIPCION_FILTRO}`)
    const detalle = page.getByRole('region', { name: 'Paso 1' })
    await expect(detalle.locator('div:has(> dt:text-is("Filas antes")) dd')).toHaveText('200')
    await expect(detalle.locator('div:has(> dt:text-is("Filas después")) dd')).toHaveText(`${quedan} (${descartadas} filas descartadas)`)
    await expect(page.locator('.diagrama-viaje .react-flow__node')).toHaveCount(2)

    await page.getByRole('tab', { name: 'Tabla' }).click()
    await expect(page.getByText(`Filas 1–${Math.min(100, quedan)} de ${quedan}`)).toBeVisible()
    await expect(page.locator('.resumen')).toHaveText(`${quedan} filas · 8 columnas`)
    const unidades = await page
      .getByRole('table', { name: 'Filas de ventas_mini.csv' })
      .locator('tbody tr')
      .evaluateAll((trs) => trs.map((tr) => Number(tr.querySelectorAll('td')[4].textContent)))
    expect(unidades.length).toBe(Math.min(100, quedan))
    expect(Math.min(...unidades)).toBeGreaterThan(MINIMO_UNIDADES)
    await sinDesplazamientoHorizontal(page)
  })

  test('con filtrar, columna calculada y agrupar, la tabla del último paso muestra la agrupación y el perfil y los gráficos cargan', async ({
    page,
  }, testInfo) => {
    const porRegion = conteoPorRegion()
    await tresPasos(page)

    await expect(itemPaso(page, 2)).toContainText(DESCRIPCION_CALCULO)
    await expect(itemPaso(page, 2)).toContainText(`${filtradas().length} filas · 9 columnas`)
    await expect(itemPaso(page, 3)).toContainText(DESCRIPCION_AGRUPAR)
    await expect(itemPaso(page, 3)).toContainText(`${porRegion.size} filas · 2 columnas · ${filtradas().length} filas combinadas en ${porRegion.size} grupos`)
    await expect(mostrando(page)).toHaveText(`Mostrando: Paso 3 de 3: ${DESCRIPCION_AGRUPAR}`)
    await capturar(page, testInfo, '-viaje-3-pasos')
    await sinDesplazamientoHorizontal(page)

    await page.getByRole('tab', { name: 'Tabla' }).click()
    const tabla = page.getByRole('table', { name: 'Filas de ventas_mini.csv' })
    await expect(tabla.getByRole('columnheader')).toHaveText(['region', 'conteo'])
    await expect(tabla.locator('tbody tr')).toHaveCount(porRegion.size)
    const filas = await celdas(tabla)
    for (const [region, conteo] of porRegion) expect(filas).toContainEqual([region, String(conteo)])

    await page.getByRole('tab', { name: 'Perfil' }).click()
    await expect(page.getByRole('list', { name: 'Perfil de cada columna' }).getByRole('heading', { level: 3 })).toHaveText(['region', 'conteo'])

    await page.getByRole('tab', { name: 'Gráficos' }).click()
    await expect(page.getByRole('img', { name: /Gráfico/ })).toBeVisible()
    await expect(page.getByText('Error:')).toHaveCount(0)
    await sinDesplazamientoHorizontal(page)
  })

  test('elegir el paso 1 cambia el encabezado a "Paso 1 de 3" y la tabla vuelve a las filas filtradas', async ({ page }) => {
    const quedan = filtradas().length
    await tresPasos(page)

    await itemPaso(page, 1).click()

    await expect(mostrando(page)).toHaveText(`Mostrando: Paso 1 de 3: ${DESCRIPCION_FILTRO}`)
    await expect(itemPaso(page, 1)).toHaveAttribute('aria-pressed', 'true')
    await expect(itemPaso(page, 3)).toHaveAttribute('aria-pressed', 'false')
    await page.getByRole('tab', { name: 'Tabla' }).click()
    await expect(page.getByText(`Filas 1–${Math.min(100, quedan)} de ${quedan}`)).toBeVisible()
    await expect(page.getByRole('table', { name: 'Filas de ventas_mini.csv' }).getByRole('columnheader')).toHaveCount(8)
    await sinDesplazamientoHorizontal(page)
  })

  test('deshacer quita el paso 3 y deja el último como elegido', async ({ page }) => {
    await tresPasos(page)
    await itemPaso(page, 1).click()

    await page.getByRole('button', { name: 'Deshacer el último paso' }).click()

    await expect(itemPaso(page, 3)).toHaveCount(0)
    await expect(itemPaso(page, 2)).toBeVisible()
    await expect(mostrando(page)).toHaveText(new RegExp(`^Mostrando: Paso 2 de 2: ${DESCRIPCION_CALCULO}$`))
    await expect(itemPaso(page, 2)).toHaveAttribute('aria-pressed', 'true')
    await expect(page.locator('.diagrama-viaje .react-flow__node')).toHaveCount(3)
  })

  test('quitar todos pide confirmación con el foco en Cancelar; Escape cancela y confirmar deja solo el origen', async ({ page }) => {
    await tresPasos(page)
    const quitar = page.getByRole('button', { name: 'Quitar todos los pasos' })
    const confirmacion = page.getByRole('group', { name: /¿Quitar los 3 pasos\?/ })

    await quitar.click()
    await expect(confirmacion).toBeVisible()
    await expect(confirmacion.getByRole('button', { name: 'Cancelar' })).toBeFocused()

    await page.keyboard.press('Escape')
    await expect(confirmacion).toHaveCount(0)
    await expect(quitar).toBeFocused()
    await expect(itemPaso(page, 3)).toBeVisible()

    await quitar.click()
    await confirmacion.getByRole('button', { name: 'Sí, quitar todos' }).click()

    await expect(lista(page).getByRole('button')).toHaveCount(1)
    await expect(lista(page).getByRole('button', { name: /^Origen/ })).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByText('Todavía no hay pasos.')).toBeVisible()
    await expect(mostrando(page)).toHaveCount(0)
    await expect(page.getByText('200 filas · 8 columnas', { exact: true })).toBeVisible()
  })

  test('unir con la hoja Regiones del libro conserva solo las filas con coincidencia y agrega su columna', async ({ page }) => {
    const esperadas = leerVentas().filter((f) => REGIONES_DEL_LIBRO.includes(f.region)).length
    expect(esperadas).toBeGreaterThan(0)
    expect(esperadas).toBeLessThan(200)
    await abrirViaje(page)

    const f = await abrirFormulario(page)
    await f.getByLabel('Qué quiere hacer').selectOption({ label: 'Unir con otro archivo' })
    await f.getByLabel('Archivo con el que unir').selectOption({ label: 'libro_dos_hojas.xlsx' })
    await f.getByLabel('Hoja', { exact: true }).selectOption('Regiones')
    await f.getByLabel('Columna de este archivo').selectOption('region')
    // La lista de columnas del otro archivo sale del servidor (sin abrirlo) y propone la que se llama igual.
    const otra = f.getByLabel('Columna del otro archivo')
    await expect(otra).toBeEnabled()
    await expect(otra.locator('option')).toHaveText(['region', 'habitantes_ficticios'])
    await expect(otra).toHaveValue('region')
    await enviarYEsperar(page, 1)

    await expect(itemPaso(page, 1)).toContainText('Unir con libro_dos_hojas.xlsx por region = region (solo coincidencias)')
    await expect(itemPaso(page, 1)).toContainText(`${esperadas} filas · 9 columnas · ${200 - esperadas} filas descartadas`)
    const detalle = page.getByRole('region', { name: 'Paso 1' })
    await expect(detalle.locator('div:has(> dt:text-is("Columnas agregadas")) dd')).toHaveText('habitantes_ficticios')
    await page.getByRole('tab', { name: 'Tabla' }).click()
    await expect(page.getByText(`Filas 1–${Math.min(100, esperadas)} de ${esperadas}`)).toBeVisible()
    const cabeceras = page.getByRole('table', { name: 'Filas de ventas_mini.csv' }).getByRole('columnheader')
    await expect(cabeceras).toHaveCount(9)
    await expect(cabeceras.last()).toHaveText('habitantes_ficticios')
    await sinDesplazamientoHorizontal(page)
  })

  test('un valor que no es número en una columna numérica se explica en una frase y no agrega el paso', async ({ page }) => {
    await abrirViaje(page)
    const f = await abrirFormulario(page)
    await f.getByLabel('Columna', { exact: true }).selectOption('unidades')
    await f.getByLabel('Valor', { exact: true }).fill('muchas')

    await f.getByRole('button', { name: 'Agregar este paso' }).click()

    // El error se asocia al campo (se lee al enfocarlo) y no se repite como alerta aparte.
    await expect(f.locator('#paso-valor-error')).toHaveText('El valor no es válido. Escriba un número entero.')
    await expect(f.getByLabel('Valor', { exact: true })).toHaveAccessibleDescription(/El valor no es válido\. Escriba un número entero\./)
    await expect(f.getByRole('alert')).toHaveCount(0)
    await expect(f.getByLabel('Valor', { exact: true })).toHaveAttribute('aria-invalid', 'true')
    await expect(f.getByLabel('Valor', { exact: true })).toBeFocused()
    await expect(lista(page).getByRole('button')).toHaveCount(1)
    await sinDesplazamientoHorizontal(page)
  })

  test('si no se pueden leer las columnas del otro archivo, se escribe el nombre y el servidor explica si no existe', async ({
    page,
    vigilancia,
  }) => {
    // Los 500 simulados y el 400 del servidor son el resultado esperado: se aceptan SOLO esos mensajes.
    vigilancia.permitirConsola(/^Failed to load resource: the server responded with a status of (400|500)\b/)
    await page.route('**/api/archivos/columnas*', (ruta) =>
      ruta.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detalle: 'No se pudieron leer las columnas del archivo.' }) }),
    )
    await abrirViaje(page)
    const f = await abrirFormulario(page)
    await f.getByLabel('Qué quiere hacer').selectOption({ label: 'Unir con otro archivo' })
    await f.getByLabel('Archivo con el que unir').selectOption({ label: 'libro_dos_hojas.xlsx' })
    await f.getByLabel('Hoja', { exact: true }).selectOption('Regiones')
    await expect(f).toContainText('No se pudieron leer las columnas del archivo.')
    await f.getByLabel('Columna del otro archivo').fill('no_existe')

    await f.getByRole('button', { name: 'Agregar este paso' }).click()

    await expect(f).toContainText('No existe la columna «no_existe» en el archivo que se une.')
    await expect(f).toBeVisible()
    await expect(lista(page).getByRole('button')).toHaveCount(1)
    await expect(page.getByText('Todavía no hay pasos.')).toBeVisible()
    await sinDesplazamientoHorizontal(page)
  })

  test('el Sankey "Ver como tabla" muestra las filas antes y después de cada paso, las descartadas y qué pasó', async ({ page }) => {
    const quedan = filtradas().length
    const grupos = conteoPorRegion().size
    await tresPasos(page)
    const figura = page.getByRole('figure').filter({ has: page.getByRole('heading', { name: 'Filas que pasan por cada paso' }) })
    await expect(figura.getByRole('img')).toBeVisible()

    await figura.getByRole('button', { name: 'Ver como tabla' }).click()

    const tabla = figura.getByRole('table', { name: 'Filas antes y después de cada paso, filas descartadas y qué pasó' })
    await expect(tabla.getByRole('columnheader')).toHaveText(['Paso', 'Filas antes', 'Filas después', 'Descartadas', 'Qué pasó'])
    // El nombre del paso es el encabezado de su fila.
    await expect(tabla.getByRole('rowheader')).toHaveText([`Paso 1: ${DESCRIPCION_FILTRO}`, `Paso 2: ${DESCRIPCION_CALCULO}`, `Paso 3: ${DESCRIPCION_AGRUPAR}`])
    const filas = await celdas(tabla)
    expect(filas).toEqual([
      ['200', String(quedan), String(200 - quedan), `Se descartaron ${200 - quedan} filas`],
      [String(quedan), String(quedan), '0', 'Las filas no cambian'],
      [String(quedan), String(grupos), '0', `Se combinaron en ${grupos} grupos`],
    ])
    await expect(page.locator('.aplicacion > [role="status"]')).toHaveText('Se muestra la tabla')
    await sinDesplazamientoHorizontal(page)

    await figura.getByRole('button', { name: 'Ver gráfico' }).click()
    await expect(figura.getByRole('img')).toBeVisible()
  })

  test('con el teclado se recorre la lista de pasos y se elige uno con Enter o Espacio, con el foco visible', async ({ page }) => {
    await tresPasos(page)
    await lista(page).getByRole('button', { name: /^Origen/ }).focus()

    await page.keyboard.press('Enter')
    await focoVisible(page)
    await expect(lista(page).getByRole('button', { name: /^Origen/ })).toHaveAttribute('aria-pressed', 'true')
    await expect(mostrando(page)).toHaveText('Mostrando: Origen')

    await page.keyboard.press('Tab')
    await expect(itemPaso(page, 1)).toBeFocused()
    await focoVisible(page)
    await page.keyboard.press('Space')
    await expect(itemPaso(page, 1)).toHaveAttribute('aria-pressed', 'true')
    await expect(mostrando(page)).toHaveText(`Mostrando: Paso 1 de 3: ${DESCRIPCION_FILTRO}`)

    await page.keyboard.press('Tab')
    await page.keyboard.press('Tab')
    await expect(itemPaso(page, 3)).toBeFocused()
    await focoVisible(page)
    await page.keyboard.press('Enter')
    await expect(mostrando(page)).toHaveText(`Mostrando: Paso 3 de 3: ${DESCRIPCION_AGRUPAR}`)
    await expect(itemPaso(page, 3)).toHaveAttribute('aria-pressed', 'true')
  })

  test('el diagrama no encoge el texto: zoom 1 y letra de 12 px o más, aunque haya muchos pasos (M-2)', async ({ page }) => {
    await tresPasos(page)
    await page.getByRole('button', { name: 'Deshacer el último paso' }).click()
    for (let i = 0; i < 3; i++) {
      // Más pasos: nodos suficientes para que antes el diagrama se encogiera por su alto máximo.
      const f = await abrirFormulario(page)
      await f.getByLabel('Qué quiere hacer').selectOption({ label: 'Renombrar una columna' })
      await f.getByLabel('Columna', { exact: true }).selectOption({ index: 0 })
      await f.getByLabel('Nombre nuevo').fill(`nombre_nuevo_${i}`)
      await enviarYEsperar(page, 3 + i)
    }
    const medidas = await page.locator('.diagrama-viaje').evaluate((el) => {
      const vista = getComputedStyle(el.querySelector('.react-flow__viewport') as Element).transform
      const escala = new DOMMatrixReadOnly(vista).a
      const nodo = el.querySelector('.nodo-paso-titulo') as HTMLElement
      return { escala, letra: parseFloat(getComputedStyle(nodo).fontSize), nodos: el.querySelectorAll('.react-flow__node').length }
    })
    expect(medidas.nodos).toBe(6)
    expect(medidas.escala).toBe(1)
    expect(medidas.letra * medidas.escala).toBeGreaterThanOrEqual(12)
    await sinDesplazamientoHorizontal(page)
  })

  test('elegir un paso con Perfil visitado anuncia el paso elegido y no «Perfil listo» (M-1)', async ({ page }) => {
    await tresPasos(page)
    await page.getByRole('tab', { name: 'Perfil' }).click()
    await expect(page.locator('.aplicacion > [role="status"]')).toHaveText('Perfil listo')
    await page.getByRole('tab', { name: 'Viaje' }).click()

    await itemPaso(page, 1).click()

    await expect(page.locator('.aplicacion > [role="status"]')).toHaveText(`Se muestra el paso 1: ${DESCRIPCION_FILTRO}`)
    // Las pestañas ocultas terminan de recargar y la frase no cambia.
    await page.waitForTimeout(1500)
    await expect(page.locator('.aplicacion > [role="status"]')).toHaveText(`Se muestra el paso 1: ${DESCRIPCION_FILTRO}`)
  })

  test('el viaje con 3 pasos no desplaza la página en horizontal y no hay elementos enfocables en el diagrama', async ({ page }) => {
    await tresPasos(page)

    await sinDesplazamientoHorizontal(page)
    const enfocables = await page.locator('.diagrama-viaje').evaluate(
      (el) =>
        [...el.querySelectorAll('a[href], button, input, select, textarea, [tabindex]')].filter((n) => n.getAttribute('tabindex') !== '-1').length,
    )
    expect(enfocables).toBe(0)
    await expect(page.locator('.diagrama-viaje .react-flow__node')).toHaveCount(4)
  })
})

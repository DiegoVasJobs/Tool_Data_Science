// Paso «Consulta SQL» (Fase 7, ADR 0007) contra el servidor real: ejemplo, lectura de pasos previos, errores junto
// al campo, teclado, sesiones guardadas e importadas, descargas y ancho de 360 px. Datos: ventas_mini.csv (ficticio).
import { readFileSync } from 'node:fs'
import type { Locator, Page, TestInfo } from '@playwright/test'
import { abrirArchivo, capturar, expect, leerVentas, sinDesplazamientoHorizontal, test } from './ayudas.ts'

const MINIMO_UNIDADES = 10
/** El ejemplo que propone la interfaz para ventas_mini.csv: su primera columna de texto es «region». */
const CONSULTA_EJEMPLO = 'SELECT region, COUNT(*) AS filas\nFROM anterior\nGROUP BY region\nORDER BY filas DESC'
/** El rechazo de una consulta llega como 400 o 422: solo se acepta en las pruebas que lo provocan. */
const ERROR_DE_CONSULTA = /^Failed to load resource: the server responded with a status of (400|422)\b/
/** Restos de un error interno: texto de DuckDB o de Python, o una ruta del equipo. */
const TEXTO_INTERNO = /(Binder|Parser|Catalog|Conversion|Invalid Input) ?(Error|Exception)|Error:|Traceback|LINE \d|[A-Z]:\\|\/(home|tmp|Users)\//

const literal = (texto: string) => texto.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
const prefijo = (testInfo: TestInfo) => `e2e-sql-${testInfo.project.name}-`

const lista = (page: Page) => page.getByRole('list', { name: /^Pasos del viaje/ })
const itemPaso = (page: Page, numero: number) => lista(page).getByRole('button', { name: new RegExp(`^Paso ${numero}:`) })
const formulario = (page: Page) => page.getByRole('form', { name: 'Agregar paso' })
const campoConsulta = (page: Page) => formulario(page).getByLabel('Consulta', { exact: true })
const botonAgregar = (page: Page) => formulario(page).getByRole('button', { name: 'Agregar este paso' })
const detalleConsulta = (page: Page, numero: number) => page.getByRole('region', { name: `Consulta SQL del paso ${numero}` })
const panel = (page: Page) => page.getByRole('region', { name: 'Sesiones' })
const tablaDatos = (page: Page) => page.getByRole('table', { name: 'Filas de ventas_mini.csv' })

/** Filas por región de `ventas_mini.csv`, como las calcula el ejemplo. */
function conteoPorRegion(): [string, string][] {
  const conteo = new Map<string, number>()
  for (const f of leerVentas()) conteo.set(f.region, (conteo.get(f.region) ?? 0) + 1)
  return [...conteo].map(([region, filas]) => [region, String(filas)])
}

async function abrirViaje(page: Page): Promise<void> {
  await abrirArchivo(page, 'ventas_mini.csv')
  await page.getByRole('tab', { name: 'Viaje' }).click()
  await expect(page.getByText('Todavía no hay pasos.')).toBeVisible()
}

async function abrirFormulario(page: Page): Promise<Locator> {
  await page.locator('.viaje-acciones').getByRole('button', { name: 'Agregar paso' }).click()
  const f = formulario(page)
  await expect(f).toBeVisible()
  return f
}

async function abrirFormularioSQL(page: Page): Promise<Locator> {
  const f = await abrirFormulario(page)
  await f.getByLabel('Qué quiere hacer').selectOption('sql')
  await expect(campoConsulta(page)).toBeVisible()
  return f
}

/** Envía el formulario y espera a que el paso aparezca en la lista y el formulario se cierre. */
async function enviarYEsperar(page: Page, numero: number): Promise<void> {
  await botonAgregar(page).click()
  await expect(itemPaso(page, numero)).toBeVisible()
  await expect(formulario(page)).toHaveCount(0)
}

async function agregarConsulta(page: Page, numero: number, consulta: string): Promise<void> {
  await abrirFormularioSQL(page)
  await campoConsulta(page).fill(consulta)
  await enviarYEsperar(page, numero)
}

async function agregarFiltroUnidades(page: Page, numero: number): Promise<void> {
  const f = await abrirFormulario(page)
  await f.getByLabel('Columna', { exact: true }).selectOption('unidades')
  await f.getByLabel('Condición').selectOption({ label: 'es mayor que' })
  await f.getByLabel('Valor', { exact: true }).fill(String(MINIMO_UNIDADES))
  await enviarYEsperar(page, numero)
}

/** Texto de cada celda del cuerpo de la tabla del paso elegido, cuando ya tiene las columnas esperadas. */
async function filasDeLaTabla(page: Page, columnas: string[]): Promise<string[][]> {
  await page.getByRole('tab', { name: 'Tabla' }).click()
  const tabla = tablaDatos(page)
  await expect(tabla.getByRole('columnheader')).toHaveText(columnas)
  await expect(tabla.locator('tbody tr').first()).toBeVisible()
  return tabla.locator('tbody tr').evaluateAll((trs) => trs.map((tr) => [...tr.querySelectorAll('td')].map((td) => td.textContent ?? '')))
}

/** En celular el panel de sesiones está plegado: se despliega si hace falta. */
async function mostrarSesiones(page: Page): Promise<void> {
  await expect(page.getByRole('heading', { level: 2, name: 'Sesiones' })).toBeVisible()
  const mostrar = page.getByRole('button', { name: 'Mostrar sesiones' })
  if (await mostrar.isVisible()) await mostrar.click()
  await expect(panel(page).getByRole('button', { name: 'Importar sesión' })).toBeVisible()
}

async function importarSesion(page: Page, nombre: string, pasos: unknown[]): Promise<void> {
  const ahora = new Date().toISOString()
  const sesion = {
    formato: 'tool-data-science/sesion',
    version: 1,
    nombre,
    creada: ahora,
    actualizada: ahora,
    origen: { tipo: 'archivo', archivo_id: '0/ventas_mini.csv', tabla: null },
    pasos,
  }
  await panel(page)
    .getByLabel('Archivo de sesión (.json)')
    .setInputFiles({ name: 'a-mano.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(sesion)) })
  await expect(panel(page).getByText(`Se importó la sesión «${nombre}».`)).toBeVisible()
}

/** Pulsa «Abrir» en una sesión importada y devuelve la confirmación en línea. */
async function pedirAbrir(page: Page, nombre: string): Promise<Locator> {
  await panel(page).getByRole('button', { name: `Abrir ${nombre}`, exact: true }).click()
  const confirmacion = panel(page).getByRole('group', { name: /Esta sesión viene de un archivo importado/ })
  await expect(confirmacion).toBeVisible()
  return confirmacion
}

// Los pasos y las sesiones quedan en el servidor: se borran los de esta prueba.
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

test.describe('paso «Consulta SQL»', () => {
  test('usar el ejemplo agrega el paso y el viaje, el detalle y la tabla muestran su resultado ordenado', async ({ page }, testInfo) => {
    const esperadas = conteoPorRegion()
    expect(esperadas.length).toBeGreaterThan(1)
    // El orden debe poder distinguirse: las regiones no tienen todas la misma cantidad.
    expect(new Set(esperadas.map(([, n]) => n)).size).toBeGreaterThan(1)
    await abrirViaje(page)
    const f = await abrirFormularioSQL(page)

    await f.getByText('Ayuda, columnas y ejemplo').click()
    await expect(f.getByRole('list', { name: 'Columnas de anterior' }).getByRole('listitem')).toHaveCount(8)
    await f.getByRole('button', { name: 'Usar este ejemplo' }).click()

    await expect(campoConsulta(page)).toHaveValue(CONSULTA_EJEMPLO)
    await expect(campoConsulta(page)).toBeFocused()
    await expect(f.getByRole('button', { name: 'Usar este ejemplo' })).toHaveAttribute('aria-disabled', 'true')
    await sinDesplazamientoHorizontal(page)
    await capturar(page, testInfo, '-formulario')

    await enviarYEsperar(page, 1)

    await expect(itemPaso(page, 1)).toContainText('Consulta SQL: SELECT region, COUNT(*) AS filas')
    await expect(itemPaso(page, 1)).toContainText(`${esperadas.length} filas · 2 columnas`)
    await expect(itemPaso(page, 1)).not.toContainText('descartad')
    await expect(detalleConsulta(page, 1)).toHaveText(CONSULTA_EJEMPLO, { useInnerText: true })
    await sinDesplazamientoHorizontal(page)
    await capturar(page, testInfo, '-detalle')

    const filas = await filasDeLaTabla(page, ['region', 'filas'])
    expect([...filas].sort()).toEqual([...esperadas].sort())
    const conteos = filas.map(([, n]) => Number(n))
    expect(conteos, 'orden de ORDER BY filas DESC').toEqual([...conteos].sort((a, b) => b - a))
    await sinDesplazamientoHorizontal(page)
  })

  test('el perfil y los gráficos funcionan sobre el resultado de la consulta', async ({ page }) => {
    await abrirViaje(page)
    await agregarConsulta(page, 1, CONSULTA_EJEMPLO)

    await page.getByRole('tab', { name: 'Perfil' }).click()
    await expect(page.getByRole('list', { name: 'Perfil de cada columna' }).getByRole('heading', { level: 3 })).toHaveText(['region', 'filas'])
    await sinDesplazamientoHorizontal(page)

    await page.getByRole('tab', { name: 'Gráficos' }).click()
    await expect(page.getByRole('img', { name: /Gráfico/ })).toBeVisible()
    await expect(page.getByText('Error:')).toHaveCount(0)
    await sinDesplazamientoHorizontal(page)
  })

  test('una consulta lee anterior, origen y paso_1, admite otro paso encima y se puede deshacer', async ({ page }) => {
    const filtradas = leerVentas().filter((f) => f.unidades > MINIMO_UNIDADES)
    const web = filtradas.filter((f) => f.canal === 'Web')
    // Los tres conteos tienen que ser distintos para que cada nombre quede comprobado.
    expect(web.length).toBeGreaterThan(0)
    expect(web.length).toBeLessThan(filtradas.length)
    expect(filtradas.length).toBeLessThan(200)
    await abrirViaje(page)
    await agregarFiltroUnidades(page, 1)
    const f = await abrirFormulario(page)
    await f.getByLabel('Columna', { exact: true }).selectOption('canal')
    await f.getByLabel('Valor', { exact: true }).fill('Web')
    await enviarYEsperar(page, 2)

    await agregarConsulta(
      page,
      3,
      'SELECT (SELECT COUNT(*) FROM anterior) AS en_anterior,\n  (SELECT COUNT(*) FROM origen) AS en_origen,\n  (SELECT COUNT(*) FROM paso_1) AS en_paso_1',
    )
    const g = await abrirFormulario(page)
    await g.getByLabel('Qué quiere hacer').selectOption({ label: 'Renombrar una columna' })
    await g.getByLabel('Columna', { exact: true }).selectOption('en_origen')
    await g.getByLabel('Nombre nuevo').fill('total')
    await enviarYEsperar(page, 4)

    const conteos = [String(web.length), '200', String(filtradas.length)]
    expect(await filasDeLaTabla(page, ['en_anterior', 'total', 'en_paso_1'])).toEqual([conteos])

    await page.getByRole('tab', { name: 'Viaje' }).click()
    await page.getByRole('button', { name: 'Deshacer el último paso' }).click()
    await expect(itemPaso(page, 4)).toHaveCount(0)
    await expect(itemPaso(page, 3)).toHaveAttribute('aria-pressed', 'true')
    expect(await filasDeLaTabla(page, ['en_anterior', 'en_origen', 'en_paso_1'])).toEqual([conteos])

    await page.getByRole('tab', { name: 'Viaje' }).click()
    await page.getByRole('button', { name: 'Deshacer el último paso' }).click()
    await expect(itemPaso(page, 3)).toHaveCount(0)
    await expect(detalleConsulta(page, 3)).toHaveCount(0)
    await expect(itemPaso(page, 2)).toHaveAttribute('aria-pressed', 'true')
    await sinDesplazamientoHorizontal(page)
  })

  test('una consulta rechazada se explica junto al campo, sin perder lo escrito, y después se puede corregir', async ({
    page,
    vigilancia,
  }, testInfo) => {
    vigilancia.permitirConsola(ERROR_DE_CONSULTA)
    const casos: [consulta: string, mensaje: string | RegExp][] = [
      ['', 'Escriba la consulta antes de agregar el paso.'],
      ['SELECT region FROM anterior WHERE', /^Error de sintaxis/],
      ['SELECT columna_inventada FROM anterior', 'No existe la columna «columna_inventada».'],
      ['SELECT * FROM tabla_inventada', 'No existe la tabla «tabla_inventada». Puede leer: anterior, origen.'],
      ["SELECT * FROM read_csv('x.csv')", 'La función «read_csv» no se puede usar como tabla. Solo range, generate_series y unnest.'],
      ['DROP TABLE datos', 'Solo se permiten consultas que leen datos (SELECT).'],
    ]
    await abrirViaje(page)
    const f = await abrirFormularioSQL(page)
    const campo = campoConsulta(page)
    const error = page.locator('#paso-consulta-error')

    for (const [consulta, mensaje] of casos) {
      await campo.fill(consulta)
      // El foco sale del campo al pulsar el botón: el error tiene que devolverlo.
      await botonAgregar(page).click()

      await expect(error, consulta).toHaveText(mensaje)
      await expect(error, consulta).not.toHaveText(TEXTO_INTERNO)
      await expect(campo, consulta).toBeFocused()
      await expect(campo, consulta).toHaveValue(consulta)
      await expect(campo, consulta).toHaveAttribute('aria-invalid', 'true')
      await expect(campo, consulta).toHaveAccessibleDescription(mensaje instanceof RegExp ? /Error de sintaxis/ : new RegExp(literal(mensaje)))
      await expect(f.getByRole('alert'), consulta).toHaveCount(0)
      await expect(lista(page).getByRole('button'), consulta).toHaveCount(1)
    }
    await sinDesplazamientoHorizontal(page)
    await capturar(page, testInfo, '-error')

    await campo.fill('SELECT region FROM anterior')
    await expect(error).toHaveCount(0)
    await enviarYEsperar(page, 1)
    await expect(itemPaso(page, 1)).toContainText('200 filas · 1 columna')
  })

  test('con el teclado, Enter agrega una línea, Tab sale del campo y Ctrl+Enter agrega el paso', async ({ page }) => {
    await abrirViaje(page)
    const f = await abrirFormularioSQL(page)
    const campo = campoConsulta(page)
    await campo.focus()

    await page.keyboard.type('SELECT region')
    await page.keyboard.press('Enter')
    await page.keyboard.type('FROM anterior')
    await expect(campo).toHaveValue('SELECT region\nFROM anterior')
    await expect(lista(page).getByRole('button')).toHaveCount(1)

    await page.keyboard.press('Tab')
    await expect(f.locator('summary')).toBeFocused()
    await expect(campo).toHaveValue('SELECT region\nFROM anterior')
    await page.keyboard.press('Shift+Tab')
    await expect(campo).toBeFocused()

    await page.keyboard.press('Control+Enter')
    await expect(itemPaso(page, 1)).toBeVisible()
    await expect(f).toHaveCount(0)
    await expect(detalleConsulta(page, 1)).toHaveText('SELECT region\nFROM anterior', { useInnerText: true })
  })

  test('con Ctrl+Enter, un error deja el foco en el campo y se anuncia', async ({ page, vigilancia }) => {
    vigilancia.permitirConsola(ERROR_DE_CONSULTA)
    const mensaje = 'No existe la columna «columna_inventada».'
    await abrirViaje(page)
    await abrirFormularioSQL(page)
    const campo = campoConsulta(page)
    await campo.fill('SELECT columna_inventada FROM anterior')

    await campo.press('Control+Enter')

    await expect(page.locator('#paso-consulta-error')).toHaveText(mensaje)
    await expect(page.locator('.aplicacion > [role="status"]')).toHaveText(mensaje)
    await expect(campo).toBeFocused()
    await expect(campo).toHaveValue('SELECT columna_inventada FROM anterior')
  })

  test('cancelar una consulta en curso la corta: no queda el paso y se puede agregar otro', async ({ page }) => {
    await abrirViaje(page)
    await abrirFormularioSQL(page)
    // No termina en minutos: solo se libera si el servidor la corta.
    await campoConsulta(page).fill('SELECT sum(a.range * b.range) AS s FROM range(10000000) a, range(9999999) b')
    const pedido = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/api/pasos'))
    await botonAgregar(page).click()
    await pedido
    await expect(page.getByText('Agregando el paso…')).toHaveCount(1)
    await formulario(page).getByRole('button', { name: 'Cancelar' }).click()

    await expect(page.getByText('Se canceló: no se agregó el paso.')).toHaveCount(1)
    await expect(formulario(page)).toHaveCount(0)
    await expect(page.locator('.viaje-acciones').getByRole('button', { name: 'Agregar paso' })).toBeFocused()
    await expect(page.getByText('Todavía no hay pasos.')).toBeVisible()
    await expect(page.getByRole('alert')).toHaveCount(0)

    await agregarConsulta(page, 1, 'SELECT count(*) AS n FROM anterior')
    await expect(lista(page).getByRole('button')).toHaveCount(2)
  })

  test('una sesión guardada con una consulta se reabre tras recargar con las mismas filas', async ({ page }, testInfo) => {
    const nombre = `${prefijo(testInfo)}guardar`
    await abrirViaje(page)
    await agregarConsulta(page, 1, CONSULTA_EJEMPLO)
    const antes = await filasDeLaTabla(page, ['region', 'filas'])
    await page.getByRole('button', { name: 'Guardar sesión', exact: true }).click()
    const g = page.getByRole('form', { name: 'Guardar sesión' })
    await g.getByLabel('Nombre de la sesión').fill(nombre)
    await g.getByRole('button', { name: 'Guardar', exact: true }).click()
    await expect(page.getByText(`Se guardó la sesión «${nombre}».`)).toBeVisible()

    await page.reload()
    await mostrarSesiones(page)
    await panel(page).getByRole('button', { name: `Abrir ${nombre}`, exact: true }).click()

    await expect(page.getByRole('heading', { level: 2, name: /^ventas_mini\.csv/ })).toBeVisible()
    await page.getByRole('tab', { name: 'Viaje' }).click()
    await expect(lista(page).getByRole('button')).toHaveCount(2)
    await expect(detalleConsulta(page, 1)).toHaveText(CONSULTA_EJEMPLO, { useInnerText: true })
    expect(await filasDeLaTabla(page, ['region', 'filas'])).toEqual(antes)
  })

  test('abrir una sesión importada con una consulta avisa que la incluye antes de ejecutarla', async ({ page }, testInfo) => {
    const nombre = `${prefijo(testInfo)}importada`
    await page.goto('/')
    await mostrarSesiones(page)
    await importarSesion(page, nombre, [{ tipo: 'sql', consulta: CONSULTA_EJEMPLO }])

    const confirmacion = await pedirAbrir(page, nombre)

    await expect(confirmacion).toContainText('Se abrirá ventas_mini.csv y se aplicará 1 paso. Incluye 1 consulta SQL escrita a mano. ¿Abrirla?')
    await sinDesplazamientoHorizontal(page)
    await capturar(page, testInfo, '-confirmar')
    await confirmacion.getByRole('button', { name: 'Sí, abrir' }).click()
    await expect(page.getByRole('heading', { level: 2, name: /^ventas_mini\.csv/ })).toBeVisible()
    await page.getByRole('tab', { name: 'Viaje' }).click()
    await expect(detalleConsulta(page, 1)).toHaveText(CONSULTA_EJEMPLO, { useInnerText: true })
    const filas = await filasDeLaTabla(page, ['region', 'filas'])
    expect([...filas].sort()).toEqual(conteoPorRegion().sort())
  })

  test('una consulta prohibida dentro de una sesión importada no se ejecuta: se abre el archivo con un aviso', async ({ page }, testInfo) => {
    const nombre = `${prefijo(testInfo)}prohibida`
    await page.goto('/')
    await mostrarSesiones(page)
    await importarSesion(page, nombre, [
      { tipo: 'filtrar', columna: 'unidades', operador: 'mayor', valor: MINIMO_UNIDADES },
      { tipo: 'sql', consulta: "SELECT * FROM read_csv('x.csv')" },
    ])

    const confirmacion = await pedirAbrir(page, nombre)
    await confirmacion.getByRole('button', { name: 'Sí, abrir' }).click()

    await expect(page.getByRole('heading', { level: 2, name: /^ventas_mini\.csv/ })).toBeVisible()
    const aviso = page.locator('.advertencia').filter({ hasText: /Se aplicó 1 de 2 pasos; el paso 2/ })
    await expect(aviso).toContainText('La función «read_csv» no se puede usar como tabla.')
    await expect(aviso).not.toHaveText(TEXTO_INTERNO)
    await sinDesplazamientoHorizontal(page)
    await capturar(page, testInfo, '-aviso')
    await page.getByRole('tab', { name: 'Viaje' }).click()
    await expect(lista(page).getByRole('button')).toHaveCount(2)
    await expect(detalleConsulta(page, 2)).toHaveCount(0)
  })

  test('el CSV del paso trae el resultado en orden y el script de Python contiene la consulta', async ({ page }) => {
    await abrirViaje(page)
    await agregarConsulta(page, 1, 'SELECT region, COUNT(*) AS marca_de_la_prueba\nFROM anterior\nGROUP BY region\nORDER BY region DESC')
    const esperadas = conteoPorRegion()
      // Orden por código de carácter, como DuckDB sin intercalación.
      .sort(([a], [b]) => (a < b ? 1 : -1))
      .map((fila) => fila.join(','))

    const esperaCsv = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Descargar datos', exact: true }).click()
    const csv = readFileSync(await (await esperaCsv).path(), 'utf-8').trim().split(/\r?\n/)
    expect(csv).toEqual(['region,marca_de_la_prueba', ...esperadas])

    const esperaScript = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Descargar script de Python', exact: true }).click()
    const descarga = await esperaScript
    expect(descarga.suggestedFilename()).toMatch(/\.py$/)
    const script = readFileSync(await descarga.path(), 'utf-8')
    expect(script).toContain('CREATE TABLE "paso_1"')
    expect(script).toContain('marca_de_la_prueba')
    expect(script).toContain('ORDER BY region DESC')
  })

  test('una consulta con líneas y nombres muy largos no desplaza la página en horizontal', async ({ page }, testInfo) => {
    const columnaLarga = `columna_${'muy_larga_'.repeat(12)}fin`
    const consulta = `SELECT region AS ${columnaLarga}, '${'x'.repeat(200)}' AS texto_largo FROM anterior`
    await abrirViaje(page)
    const f = await abrirFormularioSQL(page)
    await campoConsulta(page).fill(consulta)
    await f.getByText('Ayuda, columnas y ejemplo').click()
    await sinDesplazamientoHorizontal(page)
    await capturar(page, testInfo, '-formulario')

    await enviarYEsperar(page, 1)

    await expect(detalleConsulta(page, 1)).toHaveText(consulta)
    await sinDesplazamientoHorizontal(page)
    await capturar(page, testInfo, '-detalle')

    const figura = page.getByRole('figure').filter({ has: page.getByRole('heading', { name: 'Filas que pasan por cada paso' }) })
    await figura.getByRole('button', { name: 'Ver como tabla' }).click()
    await expect(figura.getByRole('table')).toBeVisible()
    await sinDesplazamientoHorizontal(page)

    // Con un segundo formulario, las columnas largas aparecen en la ayuda.
    const g = await abrirFormularioSQL(page)
    await g.getByText('Ayuda, columnas y ejemplo').click()
    await expect(g.getByRole('list', { name: 'Columnas de anterior' })).toContainText(columnaLarga)
    await sinDesplazamientoHorizontal(page)
    await capturar(page, testInfo, '-ayuda-columnas')
    await g.getByRole('button', { name: 'Cancelar' }).click()

    await filasDeLaTabla(page, [columnaLarga, 'texto_largo'])
    await sinDesplazamientoHorizontal(page)
  })
})

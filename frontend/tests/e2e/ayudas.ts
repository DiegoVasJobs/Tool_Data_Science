// Ayudas comunes de las pruebas E2E: vigilancia de consola, CSP y red, captura y lectura de los fixtures.
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, test as base, type Page, type TestInfo } from '@playwright/test'

export const ORIGEN = 'http://127.0.0.1:8797'

const CARPETA_CAPTURAS = join(import.meta.dirname, 'capturas')
const CARPETA_FIXTURES = join(import.meta.dirname, '..', 'fixtures')

export interface Vigilancia {
  /** Mensajes de consola que se aceptan en esta prueba (solo para casos concretos y justificados). */
  permitirConsola: (patron: RegExp) => void
  permitidos: RegExp[]
}

interface VentanaConCsp {
  __violacionesCsp?: string[]
}

/**
 * Cada `page` de las pruebas de interfaz se vigila: al terminar se exigen 0 errores de consola,
 * 0 violaciones de CSP y 0 peticiones a otros orígenes, y se toma una captura.
 */
export const test = base.extend<{ vigilancia: Vigilancia }>({
  // eslint-disable-next-line no-empty-pattern
  vigilancia: async ({}, usar) => {
    const permitidos: RegExp[] = []
    await usar({ permitidos, permitirConsola: (patron) => void permitidos.push(patron) })
  },
  page: async ({ page, vigilancia }, usar, testInfo) => {
    const errores: string[] = []
    const externas: string[] = []
    page.on('console', (m) => {
      if (m.type() === 'error') errores.push(m.text())
    })
    page.on('pageerror', (e) => errores.push(`pageerror: ${e.message}`))
    page.on('request', (r) => {
      const url = r.url()
      if (url.startsWith('data:') || url.startsWith('blob:')) return
      if (new URL(url).origin !== ORIGEN) externas.push(url)
    })
    await page.addInitScript(() => {
      const w = window as unknown as VentanaConCsp
      w.__violacionesCsp = []
      document.addEventListener('securitypolicyviolation', (e) => {
        w.__violacionesCsp?.push(`${e.violatedDirective} ${e.blockedURI}`)
      })
    })

    await usar(page)

    await capturar(page, testInfo)
    const csp = await page.evaluate(() => (window as unknown as VentanaConCsp).__violacionesCsp ?? []).catch(() => [])
    const inesperados = errores.filter((e) => !vigilancia.permitidos.some((p) => p.test(e)))
    expect(inesperados, 'errores de consola').toEqual([])
    expect(csp, 'violaciones de CSP').toEqual([])
    expect(externas, 'peticiones a otros orígenes').toEqual([])
  },
})

export { expect }

function nombreArchivo(titulo: string): string {
  return titulo
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-zA-Z0-9]+/g, '-')
    .replace(/^-|-$/g, '')
    .toLowerCase()
    .slice(0, 80)
}

export async function capturar(page: Page, testInfo: TestInfo, sufijo = ''): Promise<void> {
  const ruta = join(CARPETA_CAPTURAS, `${nombreArchivo(testInfo.title)}${sufijo}-${testInfo.project.name}.png`)
  await page.screenshot({ path: ruta, fullPage: true }).catch(() => undefined)
}

/** Abre la aplicación y espera la lista de archivos. */
export async function irAlInicio(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByRole('button', { name: /^ventas_mini\.csv/ })).toBeVisible()
}

/** Abre un archivo CSV o Parquet de la lista y espera el encabezado con su nombre. */
export async function abrirArchivo(page: Page, nombre: string): Promise<void> {
  await irAlInicio(page)
  await page.getByRole('button', { name: new RegExp(`^${nombre.replace('.', '\\.')}`) }).click()
  await expect(page.getByRole('heading', { level: 2, name: new RegExp(`^${nombre.replace('.', '\\.')}`) })).toBeVisible()
}

/** Comprueba que la página no se desplaza en horizontal (importa sobre todo a 360 px). */
export async function sinDesplazamientoHorizontal(page: Page): Promise<void> {
  const medidas = await page.evaluate(() => ({
    ancho: document.documentElement.scrollWidth,
    ventana: window.innerWidth,
  }))
  expect(medidas.ancho, `scrollWidth ${medidas.ancho} > innerWidth ${medidas.ventana}`).toBeLessThanOrEqual(medidas.ventana)
}

export interface FilaVentas {
  fecha: string
  region: string
  canal: string
  producto: string
  unidades: number
  precio_unitario: number | null
  total: number | null
  devuelto: boolean
}

/** Lee `ventas_mini.csv` (ficticio, sin comillas) para comparar lo que muestra la interfaz. */
export function leerVentas(): FilaVentas[] {
  const lineas = readFileSync(join(CARPETA_FIXTURES, 'ventas_mini.csv'), 'utf-8').trim().split(/\r?\n/)
  const nombres = lineas[0].split(',')
  return lineas.slice(1).map((linea) => {
    const c = Object.fromEntries(nombres.map((n, i) => [n, linea.split(',')[i] ?? '']))
    const numero = (t: string) => (t === '' ? null : Number(t))
    return {
      fecha: c.fecha,
      region: c.region,
      canal: c.canal,
      producto: c.producto,
      unidades: Number(c.unidades),
      precio_unitario: numero(c.precio_unitario),
      total: numero(c.total),
      devuelto: c.devuelto === 'true',
    }
  })
}

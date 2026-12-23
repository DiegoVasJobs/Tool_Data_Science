// Descargas: datos (CSV, Parquet, Excel), gráficos (PNG y SVG) y script de Python.
// Datos: ventas_mini.csv (ficticio). Cada descarga se guarda en la carpeta temporal de Playwright.
import { readFileSync } from 'node:fs'
import type { Download, Page } from '@playwright/test'
import { abrirArchivo, capturar, expect, leerVentas, sinDesplazamientoHorizontal, test } from './ayudas.ts'

const FIRMA_PNG = [0x89, 0x50, 0x4e, 0x47]
const FIRMA_PARQUET = 'PAR1'
const FIRMA_ZIP = 'PK'

async function descargar(page: Page, boton: string): Promise<Download> {
  const espera = page.waitForEvent('download')
  await page.getByRole('button', { name: boton, exact: true }).click()
  return espera
}

async function contenido(descarga: Download): Promise<Buffer> {
  const ruta = await descarga.path()
  return readFileSync(ruta)
}

test.describe('exportar', () => {
  test('datos en CSV: nombre y contenido iguales al archivo de origen', async ({ page }, testInfo) => {
    const ventas = leerVentas()
    await abrirArchivo(page, 'ventas_mini.csv')

    const d = await descargar(page, 'Descargar datos')

    expect(d.suggestedFilename()).toMatch(/\.csv$/)
    const lineas = (await contenido(d)).toString('utf-8').trim().split(/\r?\n/)
    expect(lineas[0]).toBe('fecha,region,canal,producto,unidades,precio_unitario,total,devuelto')
    expect(lineas.length - 1).toBe(ventas.length)
    const claves = (filas: string[][]) => filas.map((c) => `${c[0]}|${c[1]}|${c[3]}|${c[4]}`).sort()
    expect(claves(lineas.slice(1).map((l) => l.split(',')))).toEqual(
      claves(ventas.map((f) => [f.fecha, f.region, f.canal, f.producto, String(f.unidades)])),
    )
    await expect(page.locator('.aplicacion > [role="status"]')).toContainText(`Se descargó ${d.suggestedFilename()}`)
    await sinDesplazamientoHorizontal(page)
    await capturar(page, testInfo, '-descarga')
  })

  test('datos en Parquet y en Excel tienen el formato correcto', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')

    await page.getByLabel('Formato').selectOption({ label: 'Parquet' })
    const parquet = await descargar(page, 'Descargar datos')
    expect(parquet.suggestedFilename()).toMatch(/\.parquet$/)
    expect((await contenido(parquet)).subarray(0, 4).toString('latin1')).toBe(FIRMA_PARQUET)

    await page.getByLabel('Formato').selectOption({ label: 'Excel' })
    const excel = await descargar(page, 'Descargar datos')
    expect(excel.suggestedFilename()).toMatch(/\.xlsx$/)
    expect((await contenido(excel)).subarray(0, 2).toString('latin1')).toBe(FIRMA_ZIP)
  })

  test('datos del paso mostrado: tras un filtro el CSV trae solo las filas filtradas', async ({ page }) => {
    const minimo = 10
    const esperadas = leerVentas().filter((f) => f.unidades > minimo).length
    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Viaje' }).click()
    await page.locator('.viaje-acciones').getByRole('button', { name: 'Agregar paso' }).click()
    const formulario = page.getByRole('form', { name: 'Agregar paso' })
    await formulario.getByLabel('Columna', { exact: true }).selectOption('unidades')
    await formulario.getByLabel('Condición').selectOption({ label: 'es mayor que' })
    await formulario.getByLabel('Valor', { exact: true }).fill(String(minimo))
    await formulario.getByRole('button', { name: 'Agregar este paso' }).click()
    await expect(page.locator('.paso-mostrado')).toBeVisible()

    const d = await descargar(page, 'Descargar datos')

    const lineas = (await contenido(d)).toString('utf-8').trim().split(/\r?\n/)
    expect(lineas.length - 1).toBe(esperadas)
  })

  test('script de Python del viaje', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Viaje' }).click()

    const d = await descargar(page, 'Descargar script de Python')

    expect(d.suggestedFilename()).toMatch(/\.py$/)
    const texto = (await contenido(d)).toString('utf-8')
    expect(texto).toContain('duckdb')
    await sinDesplazamientoHorizontal(page)
  })

  test('gráfico en PNG y en SVG', async ({ page }, testInfo) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Gráficos' }).click()
    await expect(page.getByRole('img', { name: /Gráfico de barras/ })).toBeVisible()

    const png = await descargar(page, 'Descargar PNG')
    expect(png.suggestedFilename()).toBe('ventas_mini_barras.png')
    const bytesPng = await contenido(png)
    expect([...bytesPng.subarray(0, 4)]).toEqual(FIRMA_PNG)
    expect(bytesPng.length).toBeGreaterThan(1000)

    const svg = await descargar(page, 'Descargar SVG')
    expect(svg.suggestedFilename()).toBe('ventas_mini_barras.svg')
    const textoSvg = (await contenido(svg)).toString('utf-8')
    expect(textoSvg.trimStart().startsWith('<svg')).toBe(true)
    expect(textoSvg.length).toBeGreaterThan(1000)

    await sinDesplazamientoHorizontal(page)
    await capturar(page, testInfo, '-grafico')
  })

  test('diagrama de filas del viaje en SVG', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Viaje' }).click()
    await page.locator('.viaje-acciones').getByRole('button', { name: 'Agregar paso' }).click()
    const formulario = page.getByRole('form', { name: 'Agregar paso' })
    await formulario.getByLabel('Columna', { exact: true }).selectOption('unidades')
    await formulario.getByLabel('Condición').selectOption({ label: 'es mayor que' })
    await formulario.getByLabel('Valor', { exact: true }).fill('10')
    await formulario.getByRole('button', { name: 'Agregar este paso' }).click()
    await expect(page.getByRole('heading', { level: 3, name: 'Filas que pasan por cada paso' })).toBeVisible()
    // El gráfico se carga aparte: se espera a que esté dibujado antes de pedir su imagen.
    await expect(page.getByRole('img', { name: /Diagrama de flujo de filas por paso/ })).toBeVisible()

    const d = await descargar(page, 'Descargar SVG')

    expect(d.suggestedFilename()).toBe('ventas_mini_filas_por_paso.svg')
    expect((await contenido(d)).toString('utf-8').trimStart().startsWith('<svg')).toBe(true)
  })
})

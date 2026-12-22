// Excel con varias hojas y error visible de un archivo mal formado.
import { expect, irAlInicio, sinDesplazamientoHorizontal, test } from './ayudas.ts'

test.describe('Excel con hojas', () => {
  test('elegir la hoja Regiones muestra su nombre en el encabezado y sus 4 filas', async ({ page }) => {
    await irAlInicio(page)

    await page.getByRole('button', { name: /^libro_dos_hojas\.xlsx/ }).click()
    await expect(page.getByLabel('Hoja').locator('option')).toHaveText(['Ventas', 'Regiones'])
    await page.getByLabel('Hoja').selectOption('Regiones')
    await page.getByRole('button', { name: 'Abrir', exact: true }).click()

    await expect(page.getByRole('heading', { level: 2, name: 'libro_dos_hojas.xlsx · Hoja Regiones' })).toBeVisible()
    await expect(page.getByText('4 filas · 2 columnas')).toBeVisible()
    const tabla = page.getByRole('table', { name: 'Filas de libro_dos_hojas.xlsx' })
    await expect(tabla.getByRole('columnheader')).toHaveText(['region', 'habitantes_ficticios'])
    await expect(tabla.locator('tbody tr')).toHaveCount(4)
    await sinDesplazamientoHorizontal(page)
  })
})

test.describe('errores visibles', () => {
  test('un CSV sin filas de datos muestra el mensaje del servidor', async ({ page, vigilancia }) => {
    // Chrome escribe en la consola (como error) toda respuesta 4xx de fetch: "Failed to load resource".
    // Aquí el 422 es el resultado esperado, así que se acepta SOLO ese mensaje con ese estado.
    // Cualquier otro error de consola sigue haciendo fallar la prueba.
    vigilancia.permitirConsola(/^Failed to load resource: the server responded with a status of 422\b/)
    await irAlInicio(page)

    await page.getByRole('button', { name: /^mal_formado\.csv/ }).click()

    const aviso = page.getByRole('status').filter({ hasText: 'no tiene filas de datos' })
    await expect(aviso).toBeVisible()
    await expect(aviso).toContainText('mal_formado.csv')
    await expect(page.getByRole('tab')).toHaveCount(0)
    await sinDesplazamientoHorizontal(page)
  })
})

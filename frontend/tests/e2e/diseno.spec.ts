// La página no debe desplazarse en horizontal en ninguna vista (importa a 360 px; también se exige a 1280 px).
import { abrirArchivo, sinDesplazamientoHorizontal, test, expect } from './ayudas.ts'

test('ninguna vista de ventas_mini.csv desplaza la página en horizontal', async ({ page }) => {
  await abrirArchivo(page, 'ventas_mini.csv')
  await sinDesplazamientoHorizontal(page)

  await page.getByRole('tab', { name: 'Perfil' }).click()
  await expect(page.getByRole('list', { name: 'Perfil de cada columna' })).toBeVisible()
  await sinDesplazamientoHorizontal(page)

  await page.getByRole('tab', { name: 'Gráficos' }).click()
  await expect(page.getByRole('img', { name: /Gráfico de barras/ })).toBeVisible()
  await sinDesplazamientoHorizontal(page)

  await page.getByRole('button', { name: 'Ver como tabla' }).click()
  await expect(page.getByRole('region', { name: /Valores del gráfico/ })).toBeVisible()
  await sinDesplazamientoHorizontal(page)

  for (const tipo of ['Líneas', 'Dispersión', 'Histograma']) {
    await page.getByLabel('Tipo de gráfico').selectOption({ label: tipo })
    await expect(page.getByRole('heading', { level: 3 })).toBeVisible()
    await sinDesplazamientoHorizontal(page)
  }
})

// Formatos nuevos de la Fase 3a: JSON con columna anidada, SQLite con tablas, Feather y tablas anchas.
import { abrirArchivo, expect, irAlInicio, sinDesplazamientoHorizontal, test } from './ayudas.ts'

test.describe('formatos nuevos', () => {
  test('mini.json muestra la columna anidada dispositivo como texto JSON', async ({ page }) => {
    await abrirArchivo(page, 'mini.json')

    await expect(page.getByText('20 filas · 5 columnas')).toBeVisible()
    const tabla = page.getByRole('table', { name: 'Filas de mini.json' })
    await expect(tabla.getByRole('columnheader', { name: 'dispositivo', exact: true })).toBeVisible()
    await expect(tabla.locator('tbody tr')).toHaveCount(20)
    await expect(tabla.locator('tbody tr').first()).toContainText(/\{.*"?sistema"?.*:.*\}/)
    await sinDesplazamientoHorizontal(page)
  })

  test('mini.sqlite: elegir la tabla pedidos muestra "Tabla pedidos" y sus 60 filas', async ({ page }) => {
    await irAlInicio(page)

    await page.getByRole('button', { name: /^mini\.sqlite/ }).click()
    await expect(page.getByLabel('Tabla').locator('option')).toContainText([/clientes/, /pedidos/])
    await page.getByLabel('Tabla').selectOption('pedidos')
    await page.getByRole('button', { name: 'Abrir', exact: true }).click()

    await expect(page.getByRole('heading', { level: 2, name: 'mini.sqlite · Tabla pedidos' })).toBeVisible()
    await expect(page.getByText('60 filas · 5 columnas')).toBeVisible()
    const tabla = page.getByRole('table', { name: 'Filas de mini.sqlite' })
    await expect(tabla.getByRole('columnheader')).toHaveText(['id', 'cliente_id', 'fecha', 'monto', 'estado'])
    await expect(page.getByText('Filas 1–60 de 60')).toBeVisible()
    await sinDesplazamientoHorizontal(page)
  })

  test('mini.feather abre y su perfil tiene una tarjeta por columna', async ({ page }) => {
    await abrirArchivo(page, 'mini.feather')
    await expect(page.getByText('200 filas · 8 columnas')).toBeVisible()

    await page.getByRole('tab', { name: 'Perfil' }).click()

    const tarjetas = page.getByRole('list', { name: 'Perfil de cada columna' }).locator(':scope > li')
    await expect(tarjetas).toHaveCount(8)
    await sinDesplazamientoHorizontal(page)
  })

  test('ancho_300.csv pagina de a 25 filas y no desplaza la página en horizontal', async ({ page }) => {
    await abrirArchivo(page, 'ancho_300.csv')

    await expect(page.getByText('Filas 1–25 de 200')).toBeVisible()
    await expect(page.getByRole('table', { name: 'Filas de ancho_300.csv' }).locator('tbody tr')).toHaveCount(25)
    await sinDesplazamientoHorizontal(page)

    await page.getByRole('button', { name: 'Siguiente' }).click()

    await expect(page.getByText('Filas 26–50 de 200')).toBeVisible()
    await sinDesplazamientoHorizontal(page)
  })

  test('abrir otro archivo mientras carga el perfil no deja errores en la vista nueva', async ({ page }) => {
    // Al empezar a abrir el archivo nuevo, las vistas del anterior se desmontan y cancelan su
    // pedido de perfil: no debe quedar ningún 409 ni otro error en la consola.
    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Perfil' }).click()
    if (await page.getByRole('button', { name: 'Mostrar lista' }).isVisible()) {
      await page.getByRole('button', { name: 'Mostrar lista' }).click()
    }

    await page.getByRole('button', { name: /^mini\.feather/ }).click()

    await expect(page.getByRole('heading', { level: 2, name: /^mini\.feather/ })).toBeVisible()
    await page.getByRole('tab', { name: 'Perfil' }).click()
    await expect(page.getByRole('list', { name: 'Perfil de cada columna' }).locator(':scope > li')).toHaveCount(8)
    await expect(page.getByRole('alert')).toHaveCount(0)
  })
})

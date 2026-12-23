// Lista de archivos, tabla (orden y paginación) y perfil de un CSV.
import { abrirArchivo, expect, irAlInicio, leerVentas, sinDesplazamientoHorizontal, test } from './ayudas.ts'

const COLUMNAS = ['fecha', 'region', 'canal', 'producto', 'unidades', 'precio_unitario', 'total', 'devuelto']

test.describe('lista de archivos y tabla', () => {
  test('la lista muestra los archivos de la carpeta de datos', async ({ page }) => {
    await irAlInicio(page)

    for (const nombre of [
      'ancho_300.csv',
      'libro_dos_hojas.xlsx',
      'mal_formado.csv',
      'mini.feather',
      'mini.json',
      'mini.sqlite',
      'ventas_mini.csv',
    ]) {
      await expect(page.getByRole('button', { name: new RegExp(`^${nombre.replace('.', '\\.')}`) })).toBeVisible()
    }
    await expect(page.getByText('Abra un archivo o una tabla de una base de datos para ver su contenido.')).toBeVisible()
    await sinDesplazamientoHorizontal(page)
  })

  test('abrir ventas_mini.csv muestra nombre, 200 filas, las columnas y filas en la tabla', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')

    await expect(page.getByText('200 filas · 8 columnas')).toBeVisible()
    const tabla = page.getByRole('table', { name: 'Filas de ventas_mini.csv' })
    await expect(tabla.getByRole('columnheader')).toHaveText(COLUMNAS)
    await expect(tabla.locator('tbody tr')).toHaveCount(100)
    await expect(page.getByText('Filas 1–100 de 200')).toBeVisible()
    await sinDesplazamientoHorizontal(page)
  })

  test('ordenar por unidades alterna ascendente y descendente con el menor y el mayor valor primero', async ({ page }) => {
    const unidades = leerVentas().map((f) => f.unidades)
    const minimo = Math.min(...unidades)
    const maximo = Math.max(...unidades)
    expect(minimo).not.toBe(maximo)
    await abrirArchivo(page, 'ventas_mini.csv')
    const tabla = page.getByRole('table', { name: 'Filas de ventas_mini.csv' })
    const cabecera = tabla.getByRole('columnheader', { name: 'unidades', exact: true })
    const primeraCelda = tabla.locator('tbody tr').first().locator('td').nth(4)

    await cabecera.getByRole('button').click()
    await expect(cabecera).toHaveAttribute('aria-sort', 'ascending')
    await expect(primeraCelda).toHaveText(String(minimo))

    await cabecera.getByRole('button').click()
    await expect(cabecera).toHaveAttribute('aria-sort', 'descending')
    await expect(primeraCelda).toHaveText(String(maximo))
    await sinDesplazamientoHorizontal(page)
  })

  test('Siguiente lleva a las filas 101 a 200 y deshabilita Siguiente; Anterior vuelve', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    const siguiente = page.getByRole('button', { name: 'Siguiente' })
    const anterior = page.getByRole('button', { name: 'Anterior' })
    await expect(anterior).toBeDisabled()

    await siguiente.click()

    await expect(page.getByText('Filas 101–200 de 200')).toBeVisible()
    await expect(siguiente).toBeDisabled()
    await expect(page.getByRole('table', { name: 'Filas de ventas_mini.csv' }).locator('tbody tr')).toHaveCount(100)

    await anterior.click()

    await expect(page.getByText('Filas 1–100 de 200')).toBeVisible()
  })

  test('al llegar a la última y a la primera página el foco no cae en el documento', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    const siguiente = page.getByRole('button', { name: 'Siguiente' })
    const anterior = page.getByRole('button', { name: 'Anterior' })

    await siguiente.click()
    await expect(page.getByText('Filas 101–200 de 200')).toBeVisible()
    await expect(siguiente).toHaveAttribute('aria-disabled', 'true')
    await expect(siguiente).toBeFocused()

    // Un clic en un botón sin función no cambia la página (force: Playwright no hace clic en aria-disabled).
    await siguiente.click({ force: true })
    await expect(page.getByText('Filas 101–200 de 200')).toBeVisible()

    await anterior.click()
    await expect(page.getByText('Filas 1–100 de 200')).toBeVisible()
    await expect(anterior).toHaveAttribute('aria-disabled', 'true')
    await expect(anterior).toBeFocused()
  })

  test('al abrir un archivo el foco pasa al título y se anuncia en la región viva', async ({ page }) => {
    await irAlInicio(page)
    const region = page.locator('.aplicacion > [role="status"]')
    await expect(region).toHaveCount(1)

    await page.getByRole('button', { name: /^ventas_mini\.csv/ }).click()

    await expect(page.getByRole('heading', { level: 2, name: /^ventas_mini\.csv/ })).toBeFocused()
    await expect(region).toHaveText('Se abrió ventas_mini.csv: 200 filas')
    await expect(page).toHaveTitle('ventas_mini.csv — Tool Data Science')
    await expect(page.getByRole('main', { name: 'Contenido' })).toBeVisible()
  })
})

test.describe('perfil de columnas', () => {
  test('hay una tarjeta por columna y los vacíos coinciden con el archivo', async ({ page }) => {
    const filas = leerVentas()
    const vacios = {
      canal: filas.filter((f) => f.canal === '').length,
      precio_unitario: filas.filter((f) => f.precio_unitario === null).length,
      total: filas.filter((f) => f.total === null).length,
      region: filas.filter((f) => f.region === '').length,
    }
    expect(vacios.canal).toBeGreaterThan(0)
    await abrirArchivo(page, 'ventas_mini.csv')

    await page.getByRole('tab', { name: 'Perfil' }).click()

    const tarjetas = page.getByRole('list', { name: 'Perfil de cada columna' }).locator(':scope > li')
    await expect(tarjetas).toHaveCount(COLUMNAS.length)
    await expect(tarjetas.getByRole('heading', { level: 3 })).toHaveText(COLUMNAS)
    for (const [columna, esperado] of Object.entries(vacios)) {
      const tarjeta = tarjetas.filter({ has: page.getByRole('heading', { level: 3, name: columna, exact: true }) })
      await expect(tarjeta.locator('div:has(> dt:text-is("Vacíos")) > dd')).toHaveText(new RegExp(`^${esperado}\\s\\(`))
    }
    await sinDesplazamientoHorizontal(page)
  })

  test('el perfil no desplaza la página al reducir la ventana de 1280 a 320 px', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Perfil' }).click()
    await expect(page.getByRole('list', { name: 'Perfil de cada columna' })).toBeVisible()
    await sinDesplazamientoHorizontal(page)

    await page.setViewportSize({ width: 320, height: 700 })

    await expect(page.getByRole('list', { name: 'Perfil de cada columna' })).toBeVisible()
    await sinDesplazamientoHorizontal(page)
  })
})

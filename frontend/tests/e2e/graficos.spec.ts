// Gráficos de barras y líneas, su vista como tabla y el aviso cuando faltan columnas.
import { abrirArchivo, capturar, expect, leerVentas, sinDesplazamientoHorizontal, test } from './ayudas.ts'

test.describe('gráficos', () => {
  test('barras: región contra cantidad de filas, con su tabla equivalente', async ({ page }, testInfo) => {
    const porRegion = new Map<string, number>()
    for (const f of leerVentas()) porRegion.set(f.region, (porRegion.get(f.region) ?? 0) + 1)
    await abrirArchivo(page, 'ventas_mini.csv')

    await page.getByRole('tab', { name: 'Gráficos' }).click()

    await expect(page.getByRole('img', { name: /Gráfico de barras/ })).toBeVisible()
    await expect(page.getByRole('heading', { level: 3, name: 'Cantidad de filas por region' })).toBeVisible()

    await capturar(page, testInfo, '-grafico')
    await page.getByRole('button', { name: 'Ver como tabla' }).click()

    const tabla = page.getByRole('region', { name: /Valores del gráfico/ }).getByRole('table')
    await expect(tabla.locator('tbody tr')).toHaveCount(porRegion.size)
    // La primera celda de cada fila es su encabezado (th scope="row"); se leen las dos.
    await expect(tabla.getByRole('rowheader')).toHaveCount(porRegion.size)
    const filas = await tabla.locator('tbody tr').evaluateAll((trs) =>
      trs.map((tr) => [...tr.querySelectorAll('th, td')].map((c) => c.textContent ?? '')),
    )
    for (const [region, conteo] of porRegion) {
      expect(filas).toContainEqual([region, String(conteo)])
    }
    await sinDesplazamientoHorizontal(page)
  })

  test('líneas: fecha contra la suma de total, con su tabla equivalente', async ({ page }, testInfo) => {
    const filas = leerVentas()
    const fechas = new Set(filas.map((f) => f.fecha))
    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Gráficos' }).click()

    await page.getByLabel('Tipo de gráfico').selectOption({ label: 'Líneas' })
    await page.getByLabel('Columna del eje vertical').selectOption({ label: 'total' })

    await expect(page.getByLabel('Columna del eje horizontal')).toHaveValue('fecha')
    await expect(page.getByLabel('Cálculo')).toHaveValue('suma')
    await expect(page.getByRole('img', { name: /Gráfico de líneas/ })).toBeVisible()
    await expect(page.getByRole('heading', { level: 3, name: 'Suma de total por fecha' })).toBeVisible()

    await capturar(page, testInfo, '-grafico')
    await page.getByRole('button', { name: 'Ver como tabla' }).click()

    const tabla = page.getByRole('region', { name: /Valores del gráfico/ }).getByRole('table')
    await expect(tabla.locator('tbody tr')).toHaveCount(fechas.size)
    await sinDesplazamientoHorizontal(page)
  })

  test('avisa que la carga tarda cuando el gráfico pasa de 1 segundo, también al actualizar', async ({ page }, testInfo) => {
    const aviso = page.locator('.aviso-tardanza')
    let retener = true
    await page.route('**/api/dataset/grafico*', async (ruta) => {
      if (retener) await new Promise((r) => setTimeout(r, 1800))
      await ruta.continue()
    })
    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Gráficos' }).click()

    // Primera carga: sin aviso al principio, con aviso después de 1 segundo, y se va al terminar.
    await expect(page.getByText('Preparando el gráfico…')).toBeVisible()
    await expect(aviso).toHaveCount(0)
    await expect(aviso).toBeVisible()
    await capturar(page, testInfo, '-aviso-primera-carga')
    await expect(page.getByRole('img', { name: /Gráfico de barras/ })).toBeVisible()
    await expect(aviso).toHaveCount(0)

    // Actualización: el aviso va dentro del aviso superpuesto y no mueve el gráfico.
    const figura = page.locator('figure.figura-grafico')
    const yFigura = () => figura.evaluate((el) => el.getBoundingClientRect().top + window.scrollY)
    await page.getByLabel('Tipo de gráfico').selectOption('histograma')
    await expect(page.getByText('Actualizando el gráfico…')).toBeVisible()
    const antes = await yFigura()
    await expect(page.locator('.figura-actualizando .aviso-tardanza')).toBeVisible()
    await capturar(page, testInfo, '-aviso-actualizando')
    expect(await yFigura()).toBe(antes)
    retener = false
    await expect(page.getByRole('img', { name: /Gráfico de histograma/ })).toBeVisible()
    await expect(aviso).toHaveCount(0)
    await sinDesplazamientoHorizontal(page)
  })

  test('cambiar de tipo no mueve el gráfico en escritorio y los huecos de los selectores que no aplican no se ven', async ({ page }, testInfo) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Gráficos' }).click()
    const figura = page.locator('figure.figura-grafico')
    const posiciones: number[] = []
    for (const tipo of ['barras', 'lineas', 'dispersion', 'histograma']) {
      await page.getByLabel('Tipo de gráfico').selectOption(tipo)
      await expect(figura.getByRole('img')).toBeVisible()
      posiciones.push(await figura.evaluate((f) => Math.round(f.getBoundingClientRect().top + window.scrollY)))
    }
    // En celular los selectores van apilados y los huecos no ocupan lugar (no dejan un espacio vacío grande).
    if (testInfo.project.name === 'escritorio') expect(new Set(posiciones).size).toBe(1)
    // En histograma no hay eje vertical ni cálculo: sus lugares están reservados, ocultos y fuera del teclado.
    const huecos = page.locator('.campo-reservado')
    await expect(huecos).toHaveCount(2)
    for (const hueco of await huecos.all()) {
      await expect(hueco).toBeHidden()
      expect(await hueco.evaluate((h) => getComputedStyle(h).visibility)).toBe('hidden')
      // En celular no dejan un espacio vacío entre los selectores y el gráfico.
      if (testInfo.project.name === 'celular') expect(await hueco.evaluate((h) => getComputedStyle(h).display)).toBe('none')
    }
  })

  test('si el archivo no tiene dos columnas numéricas, Dispersión muestra el aviso y no un error', async ({ page }) => {
    await page.goto('/')
    await page.getByRole('button', { name: /^libro_dos_hojas\.xlsx/ }).click()
    await page.getByLabel('Hoja').selectOption('Regiones')
    await page.getByRole('button', { name: 'Abrir', exact: true }).click()
    await expect(page.getByRole('heading', { level: 2, name: /Hoja Regiones/ })).toBeVisible()
    await page.getByRole('tab', { name: 'Gráficos' }).click()

    await page.getByLabel('Tipo de gráfico').selectOption({ label: 'Dispersión' })

    await expect(
      page.getByText('Para un gráfico de dispersión el archivo necesita al menos dos columnas de números.'),
    ).toBeVisible()
    await expect(page.getByText('Error:')).toHaveCount(0)
    await expect(page.getByRole('img', { name: /Gráfico/ })).toHaveCount(0)
    await sinDesplazamientoHorizontal(page)
  })
})

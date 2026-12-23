// Estabilidad visual, precarga del gráfico y anuncios de la región viva.
import { abrirArchivo, expect, irAlInicio, test } from './ayudas.ts'

interface VentanaConCls {
  __cls?: number
}

test.describe('estabilidad visual', () => {
  test('la carga inicial desplaza el contenido menos de 0,02 (CLS)', async ({ page }) => {
    await page.addInitScript(() => {
      const w = window as unknown as VentanaConCls
      w.__cls = 0
      new PerformanceObserver((lista) => {
        for (const e of lista.getEntries()) {
          const cambio = e as PerformanceEntry & { value: number; hadRecentInput: boolean }
          if (!cambio.hadRecentInput) w.__cls = (w.__cls ?? 0) + cambio.value
        }
      }).observe({ type: 'layout-shift', buffered: true })
    })

    await irAlInicio(page)
    // Margen para que lleguen los cambios de diseño tardíos (fuentes, estilos).
    await page.waitForTimeout(1000)

    const cls = await page.evaluate(() => (window as unknown as VentanaConCls).__cls ?? -1)
    expect(cls, `CLS ${cls}`).toBeGreaterThanOrEqual(0)
    expect(cls, `CLS ${cls}`).toBeLessThan(0.02)
  })

  test('al cambiar el tipo de gráfico, el lienzo no se mueve mientras se actualiza', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Gráficos' }).click()
    const lienzo = page.getByRole('img', { name: /Gráfico de barras/ })
    await expect(lienzo).toBeVisible()
    const antes = await lienzo.evaluate((el) => el.getBoundingClientRect().top)

    // La respuesta se retrasa para que el aviso de actualización dure lo suficiente para medir.
    await page.route('**/api/dataset/grafico*', async (ruta) => {
      await new Promise((resolver) => setTimeout(resolver, 1200))
      await ruta.continue()
    })
    await page.getByLabel('Tipo de gráfico').selectOption({ label: 'Líneas' })

    await expect(page.getByText('Actualizando el gráfico…')).toBeVisible()
    const durante = await lienzo.evaluate((el) => el.getBoundingClientRect().top)
    expect(durante).toBe(antes)
    await expect(page.getByRole('figure')).toHaveAttribute('aria-busy', 'true')

    await expect(page.getByText('Actualizando el gráfico…')).toHaveCount(0)
    await expect(page.getByRole('img', { name: /Gráfico de líneas/ })).toBeVisible()
    await page.unroute('**/api/dataset/grafico*')
  })
})

test.describe('precarga de ECharts', () => {
  test('el trozo de ECharts se pide antes de que llegue la respuesta del gráfico', async ({ page }) => {
    const tiempos: { trozo?: number; respuesta?: number } = {}
    page.on('request', (r) => {
      if (/\/assets\/LienzoEcharts-[^/]*\.js$/.test(new URL(r.url()).pathname)) tiempos.trozo ??= Date.now()
    })
    page.on('response', (r) => {
      if (new URL(r.url()).pathname === '/api/dataset/grafico') tiempos.respuesta ??= Date.now()
    })
    // Retraso del servidor: sin precarga, el trozo se pediría recién al llegar los datos.
    await page.route('**/api/dataset/grafico*', async (ruta) => {
      await new Promise((resolver) => setTimeout(resolver, 600))
      await ruta.continue()
    })

    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Gráficos' }).click()
    await expect(page.getByRole('img', { name: /Gráfico de barras/ })).toBeVisible()

    expect(tiempos.trozo, 'no se pidió el trozo LienzoEcharts').toBeDefined()
    expect(tiempos.respuesta, 'no llegó la respuesta del gráfico').toBeDefined()
    expect(tiempos.trozo!).toBeLessThan(tiempos.respuesta!)
  })
})

test.describe('región viva', () => {
  test('anuncia el fin de las cargas de tabla, perfil y gráfico', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    const region = page.locator('.aplicacion > [role="status"]')
    await expect(region).toHaveText('Se abrió ventas_mini.csv: 200 filas')

    await page.getByRole('button', { name: 'Siguiente' }).click()
    await expect(region).toHaveText('Tabla actualizada: filas 101–200 de 200')

    await page
      .getByRole('table', { name: 'Filas de ventas_mini.csv' })
      .getByRole('columnheader', { name: 'unidades', exact: true })
      .getByRole('button')
      .click()
    await expect(region).toHaveText('Tabla actualizada, ordenada por unidades de menor a mayor: filas 1–100 de 200')

    await page.getByRole('tab', { name: 'Perfil' }).click()
    await expect(region).toHaveText('Perfil listo')

    await page.getByRole('tab', { name: 'Gráficos' }).click()
    await expect(region).toHaveText('Gráfico listo: Cantidad de filas por region (barras)')

    // Sigue habiendo una sola región viva: no nacen regiones nuevas con texto.
    await expect(region).toHaveCount(1)
  })

  test('al recorrer opciones seguidas solo se anuncia la última', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Gráficos' }).click()
    const region = page.locator('.aplicacion > [role="status"]')
    await expect(region).toHaveText('Gráfico listo: Cantidad de filas por region (barras)')

    const textos: string[] = []
    await page.exposeFunction('registrar', (t: string) => void textos.push(t))
    await page.evaluate(() => {
      const nodo = document.querySelector('[role="status"]')
      if (!nodo) return
      const registrar = (window as unknown as { registrar: (t: string) => void }).registrar
      new MutationObserver(() => registrar(nodo.textContent ?? '')).observe(nodo, {
        childList: true,
        characterData: true,
        subtree: true,
      })
    })

    const tipo = page.getByLabel('Tipo de gráfico')
    await tipo.selectOption({ label: 'Líneas' })
    await tipo.selectOption({ label: 'Histograma' })
    await expect(region).toHaveText(/^Gráfico listo: Distribución de .+ \(histograma\)$/)
    expect(textos.filter((t) => t.endsWith('(líneas)'))).toEqual([])
  })
})

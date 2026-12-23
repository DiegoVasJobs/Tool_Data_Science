// Accesibilidad (auditoría WCAG 2.2 AA): enlace para saltar, anillo de foco, avisos de la región viva,
// resultado del formulario de conexión a la vista, 320 px, pestañas y marcas de botones deshabilitados.
// Datos: ventas_mini.csv (ficticio). Las respuestas del formulario de conexión se simulan: no hace falta Docker.
import { abrirArchivo, expect, irAlInicio, test } from './ayudas.ts'

const REGION = '.aplicacion > [role="status"]'

test.describe('accesibilidad', () => {
  test('el enlace «Ir al contenido» es el primer foco, se ve y lleva el foco al contenido', async ({ page }) => {
    await irAlInicio(page)
    await page.keyboard.press('Tab')
    const enlace = page.getByRole('link', { name: 'Ir al contenido' })
    await expect(enlace).toBeFocused()
    const caja = await enlace.boundingBox()
    expect(caja && caja.y >= 0 && caja.x >= 0, 'el enlace con foco debe estar dentro de la ventana').toBe(true)

    await page.keyboard.press('Enter')
    await expect(page.locator('main#contenido')).toBeFocused()
  })

  test('el anillo de foco del primer archivo cabe en el área visible de la lista', async ({ page }) => {
    await irAlInicio(page)
    await page.getByRole('button', { name: /^ventas_mini\.csv/ }).focus()
    await page.keyboard.press('Shift+Tab')
    await page.keyboard.press('Tab')
    const medidas = await page.evaluate(() => {
      const boton = document.activeElement as HTMLElement
      const lista = boton.closest('.lista-archivos') as HTMLElement
      const estilo = getComputedStyle(boton)
      // Extensión del anillo hacia afuera del botón (negativa: el anillo queda dentro).
      const fuera = Math.max(0, parseFloat(estilo.outlineOffset) + parseFloat(estilo.outlineWidth))
      const b = boton.getBoundingClientRect()
      const l = lista.getBoundingClientRect()
      return {
        visible: boton.matches(':focus-visible'),
        izquierda: b.left - fuera - l.left,
        derecha: l.right - (b.right + fuera),
        arriba: b.top - fuera - l.top,
      }
    })
    expect(medidas.visible).toBe(true)
    expect(medidas.izquierda).toBeGreaterThanOrEqual(0)
    expect(medidas.derecha).toBeGreaterThanOrEqual(0)
    expect(medidas.arriba).toBeGreaterThanOrEqual(0)
  })

  test('el aviso de orden dice el sentido y cambia al invertirlo', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    const region = page.locator(REGION)
    const orden = page
      .getByRole('table', { name: 'Filas de ventas_mini.csv' })
      .getByRole('columnheader', { name: 'unidades', exact: true })
      .getByRole('button')
    await orden.click()
    await expect(region).toHaveText('Tabla actualizada, ordenada por unidades de menor a mayor: filas 1–100 de 200')
    await orden.click()
    await expect(region).toHaveText('Tabla actualizada, ordenada por unidades de mayor a menor: filas 1–100 de 200')
  })

  test('el aviso del gráfico cambia al cambiar la columna vertical o el cálculo', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Gráficos' }).click()
    const region = page.locator(REGION)
    await expect(region).toHaveText('Gráfico listo: Cantidad de filas por region (barras)')

    await page.getByLabel('Columna del eje vertical').selectOption('unidades')
    await expect(region).toHaveText('Gráfico listo: Suma de unidades por region (barras)')
    await page.getByLabel('Cálculo').selectOption({ label: 'Promedio' })
    await expect(region).toHaveText('Gráfico listo: Promedio de unidades por region (barras)')
  })

  test('«Ver como tabla» y «Ver gráfico» se anuncian', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Gráficos' }).click()
    const region = page.locator(REGION)
    await expect(region).toHaveText(/^Gráfico listo/)
    await page.getByRole('button', { name: 'Ver como tabla' }).click()
    await expect(region).toHaveText('Se muestra la tabla')
    await page.getByRole('button', { name: 'Ver gráfico' }).click()
    await expect(region).toHaveText('Se muestra el gráfico')
  })

  test('un aviso igual al anterior se vuelve a escribir en la región viva', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    const region = page.locator(REGION)
    await page.evaluate(() => {
      const w = window as unknown as { __textos: string[] }
      w.__textos = []
      const nodo = document.querySelector('.aplicacion > [role="status"]')
      new MutationObserver(() => w.__textos.push(nodo?.textContent ?? '')).observe(nodo as Node, {
        childList: true,
        characterData: true,
        subtree: true,
      })
    })
    for (let i = 0; i < 2; i++) {
      const espera = page.waitForEvent('download')
      await page.getByRole('button', { name: 'Descargar datos', exact: true }).click()
      await espera
      await expect(region).toContainText('Se descargó')
    }
    await expect
      .poll(() => page.evaluate(() => (window as unknown as { __textos: string[] }).__textos.filter((t) => t.startsWith('Se descargó')).length))
      .toBe(2)
  })

  test('al elegir una hoja o una tabla se anuncia cuántas hay', async ({ page }) => {
    await irAlInicio(page)
    await page.getByRole('button', { name: /^mini\.sqlite/ }).click()
    await expect(page.locator(REGION)).toHaveText(/^Tablas listas: 2$/)
  })

  test('el anuncio de apertura incluye la hoja elegida', async ({ page }) => {
    await irAlInicio(page)
    await page.getByRole('button', { name: /^mini\.sqlite/ }).click()
    await page.getByRole('button', { name: 'Abrir', exact: true }).click()
    await expect(page.locator(REGION)).toHaveText(/^Se abrió mini\.sqlite \(tabla clientes\): /)
  })

  test('el resultado de «Probar» queda a la vista aunque el panel tenga poca altura', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 520 })
    await page.route('**/api/conexiones/probar', (ruta) =>
      ruta.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ mensaje: 'La conexión funciona.' }) }),
    )
    await irAlInicio(page)
    const region = page.getByRole('region', { name: 'Bases de datos' })
    await region.getByRole('button', { name: 'Nueva conexión' }).click()
    await region.getByLabel('Nombre', { exact: true }).fill('Prueba ficticia')
    await region.getByRole('textbox', { name: 'Base de datos' }).fill('base_ficticia')
    await region.getByLabel('Usuario').fill('usuario_ficticio')
    await region.getByRole('button', { name: 'Probar' }).click()
    const resultado = region.getByText('La conexión funciona.')
    await expect(resultado).toBeVisible()

    await expect
      .poll(() =>
        page.evaluate(() => {
          const r = document.querySelector('.resultado-ok')?.getBoundingClientRect()
          const panel = document.querySelector('.lateral')?.getBoundingClientRect()
          if (!r || !panel) return false
          return r.top >= panel.top && r.bottom <= panel.bottom + 1
        }),
      )
      .toBe(true)
  })

  test('a 320 px la barra de pestañas no se desplaza', async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 640 })
    await abrirArchivo(page, 'ventas_mini.csv')
    const medidas = await page.locator('.pestanas').evaluate((el) => ({ ancho: el.scrollWidth, visible: el.clientWidth }))
    expect(medidas.ancho).toBeLessThanOrEqual(medidas.visible)
    const pagina = await page.evaluate(() => ({ ancho: document.documentElement.scrollWidth, ventana: window.innerWidth }))
    expect(pagina.ancho).toBeLessThanOrEqual(pagina.ventana)
  })

  test('el panel de Perfil entra en el orden de Tab y las demás pestañas no cambian', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Perfil' }).click()
    await expect(page.getByRole('tab', { name: 'Perfil' })).toBeFocused()
    await page.keyboard.press('Tab')
    await expect(page.getByRole('tabpanel', { name: 'Perfil' })).toBeFocused()
    await expect(page.locator('#panel-tabla')).not.toHaveAttribute('tabindex', /.*/)
  })

  test('los botones deshabilitados llevan borde punteado y un texto de ayuda', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    const anterior = page.getByRole('button', { name: 'Anterior' })
    await expect(anterior).toHaveAttribute('aria-disabled', 'true')
    await expect(anterior).toHaveCSS('border-top-style', 'dashed')
    await expect(anterior).toHaveAccessibleDescription('Ya está en la primera página.')

    await page.getByRole('tab', { name: 'Viaje' }).click()
    const deshacer = page.getByRole('button', { name: 'Deshacer el último paso' })
    await expect(deshacer).toHaveAttribute('aria-disabled', 'true')
    await expect(deshacer).toHaveCSS('border-top-style', 'dashed')
    await expect(deshacer).toHaveAccessibleDescription('No hay pasos agregados.')
  })

  test('la pestaña elegida se subraya en contraste alto', async ({ page }) => {
    await page.emulateMedia({ forcedColors: 'active' })
    await abrirArchivo(page, 'ventas_mini.csv')
    await expect(page.getByRole('tab', { name: 'Tabla' })).toHaveCSS('text-decoration-line', 'underline')
    await expect(page.getByRole('tab', { name: 'Perfil' })).toHaveCSS('text-decoration-line', 'none')
  })

  test('el selector de tipo de gráfico tiene una explicación', async ({ page }) => {
    await abrirArchivo(page, 'ventas_mini.csv')
    await page.getByRole('tab', { name: 'Gráficos' }).click()
    const tipo = page.getByLabel('Tipo de gráfico')
    await tipo.selectOption({ label: 'Histograma' })
    await expect(tipo).toHaveAccessibleDescription(/tramo de valores/)
    await tipo.selectOption({ label: 'Dispersión' })
    await expect(tipo).toHaveAccessibleDescription(/dos columnas numéricas/)
  })

  test('el selector de cifrado de la conexión tiene una explicación', async ({ page }) => {
    await irAlInicio(page)
    const region = page.getByRole('region', { name: 'Bases de datos' })
    await region.getByRole('button', { name: 'Nueva conexión' }).click()
    await expect(region.getByLabel('Cifrado de la conexión')).toHaveAccessibleDescription(/protege la contraseña/)
  })
})

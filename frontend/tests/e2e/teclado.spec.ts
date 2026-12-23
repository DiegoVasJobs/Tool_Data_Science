// Uso solo con teclado: abrir un archivo, moverse entre pestañas y ordenar una columna.
import { expect, irAlInicio, test } from './ayudas.ts'
import type { Page } from '@playwright/test'

/** Presiona Tab hasta que el elemento con foco cumpla la condición (máximo 40 veces). */
async function tabularHasta(page: Page, descripcion: string, condicion: (el: Element) => boolean): Promise<void> {
  for (let i = 0; i < 40; i++) {
    await page.keyboard.press('Tab')
    const cumple = await page.evaluate(`(${condicion.toString()})(document.activeElement)`)
    if (cumple) return
  }
  throw new Error(`El foco no llegó a: ${descripcion}`)
}

/** El elemento con foco muestra un indicador visible (contorno o sombra) y coincide con :focus-visible. */
async function focoVisible(page: Page): Promise<void> {
  const estado = await page.evaluate(() => {
    const el = document.activeElement as HTMLElement
    const estilo = getComputedStyle(el)
    const contorno = estilo.outlineStyle !== 'none' && parseFloat(estilo.outlineWidth) > 0
    const sombra = estilo.boxShadow !== 'none'
    return { visible: el.matches(':focus-visible'), indicador: contorno || sombra }
  })
  expect(estado, 'el foco debe verse').toEqual({ visible: true, indicador: true })
}

test('con el teclado se abre un archivo, se cambia de pestaña y se ordena una columna', async ({ page }) => {
  await irAlInicio(page)

  await tabularHasta(page, 'el botón ventas_mini.csv', (el) => el.textContent?.startsWith('ventas_mini.csv') ?? false)
  await focoVisible(page)
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { level: 2, name: /^ventas_mini\.csv/ })).toBeVisible()

  await tabularHasta(page, 'la pestaña Tabla', (el) => el.getAttribute('role') === 'tab')
  await focoVisible(page)
  await expect(page.getByRole('tab', { name: 'Tabla' })).toBeFocused()
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('tab', { name: 'Perfil' })).toBeFocused()
  await expect(page.getByRole('tab', { name: 'Perfil' })).toHaveAttribute('aria-selected', 'true')
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('tab', { name: 'Gráficos' })).toBeFocused()
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('tab', { name: 'Viaje' })).toBeFocused()
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('tab', { name: 'Tabla' })).toBeFocused()
  await expect(page.getByRole('tab', { name: 'Tabla' })).toHaveAttribute('aria-selected', 'true')

  await tabularHasta(page, 'el botón de orden de unidades', (el) => el.closest('th')?.textContent?.startsWith('unidades') ?? false)
  await focoVisible(page)
  await page.keyboard.press('Enter')
  const cabecera = page.getByRole('columnheader', { name: 'unidades', exact: true })
  await expect(cabecera).toHaveAttribute('aria-sort', 'ascending')
})

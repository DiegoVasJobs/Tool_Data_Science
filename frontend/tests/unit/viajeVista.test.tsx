// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../../src/App.tsx'
import type { Columna, InfoPaso, Paso, Viaje } from '../../src/api/tipos.ts'

// React Flow y ECharts dibujan en elementos que jsdom no mide: se reemplazan por texto simple.
vi.mock('../../src/componentes/DiagramaViaje.tsx', () => ({
  default: ({ nodos }: { nodos: { id: string }[] }) => <div data-testid="diagrama">{nodos.length} nodos</div>,
}))
vi.mock('../../src/componentes/LienzoEcharts.tsx', () => ({
  default: ({ etiqueta }: { etiqueta?: string }) => <div role="img" aria-label={etiqueta} />,
}))

const json = (cuerpo: unknown, estado = 200) =>
  new Response(JSON.stringify(cuerpo), { status: estado, headers: { 'Content-Type': 'application/json' } })

const columnas: Columna[] = [
  { nombre: 'region', tipo: 'texto' },
  { nombre: 'monto', tipo: 'decimal' },
]

const archivos = [
  { id: '0/ventas.csv', nombre: 'ventas.csv', carpeta: 'datos', formato: 'csv', tamano_bytes: 100 },
  { id: '0/zonas.xlsx', nombre: 'zonas.xlsx', carpeta: 'datos', formato: 'xlsx', tamano_bytes: 100 },
]

const info = { nombre: 'ventas.csv', tabla: null, filas: 1000, columnas, nota: null }

interface Llamada {
  metodo: string
  url: string
  cuerpo: unknown
}

/** Servidor simulado con estado: guarda los pasos que se agregan y quita; cada paso baja 100 filas. */
function servidor(opciones: { viajeFalla?: boolean; agregarFalla?: boolean } = {}) {
  const pasos: InfoPaso[] = []
  const llamadas: Llamada[] = []
  const viaje = (): Viaje => ({ origen: info, pasos: [...pasos] })
  const fetchSimulado = vi.fn<typeof fetch>((entrada, init) => {
    const url = String(entrada)
    const metodo = init?.method ?? 'GET'
    const cuerpo: unknown = init?.body ? JSON.parse(String(init.body)) : undefined
    llamadas.push({ metodo, url, cuerpo })
    if (url === '/api/archivos') return Promise.resolve(json(archivos))
    if (url === '/api/conexiones') return Promise.resolve(json([]))
    if (url.startsWith('/api/archivos/tablas')) return Promise.resolve(json(['Hoja1', 'Hoja2']))
    if (url === '/api/dataset') return Promise.resolve(json(info))
    if (url === '/api/pasos' && metodo === 'GET') {
      return Promise.resolve(opciones.viajeFalla ? json({ detalle: 'Los pasos todavía no están disponibles.' }, 501) : json(viaje()))
    }
    if (url === '/api/pasos' && metodo === 'POST') {
      if (opciones.agregarFalla) return Promise.resolve(json({ detalle: 'La columna «monto» no existe en el paso anterior.' }, 400))
      const antes = pasos.length === 0 ? 1000 : pasos[pasos.length - 1].filas_despues
      pasos.push({
        indice: pasos.length + 1,
        paso: cuerpo as Paso,
        descripcion: `Paso de prueba ${pasos.length + 1}`,
        filas_antes: antes,
        filas_despues: antes - 100,
        columnas,
        columnas_agregadas: [],
        columnas_quitadas: [],
        nota: null,
      })
      return Promise.resolve(json(viaje()))
    }
    if (url === '/api/pasos/ultimo' && metodo === 'DELETE') {
      pasos.pop()
      return Promise.resolve(json(viaje()))
    }
    if (url === '/api/pasos' && metodo === 'DELETE') {
      pasos.length = 0
      return Promise.resolve(json(viaje()))
    }
    if (url.startsWith('/api/dataset/filas')) return Promise.resolve(json({ total: 5, filas: [{ region: 'Norte', monto: 1 }] }))
    if (url.startsWith('/api/dataset/perfil')) return Promise.resolve(json({ filas: 5, columnas: [] }))
    return Promise.resolve(json({ detalle: 'No existe.' }, 404))
  })
  vi.stubGlobal('fetch', fetchSimulado)
  return { llamadas, pasos }
}

beforeEach(() => {
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: () => undefined, removeEventListener: () => undefined }))
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

async function abrirYIrAViaje() {
  render(<App />)
  fireEvent.click(await screen.findByRole('button', { name: /ventas\.csv/ }))
  await screen.findByRole('tab', { name: 'Viaje' })
  fireEvent.click(screen.getByRole('tab', { name: 'Viaje' }))
  await screen.findByRole('list', { name: /Pasos del viaje/ })
}

const peticionesDe = (llamadas: Llamada[], prefijo: string) => llamadas.filter((l) => l.url.startsWith(prefijo)).map((l) => l.url)

function escribir(etiqueta: string | RegExp, valor: string) {
  fireEvent.change(screen.getByLabelText(etiqueta), { target: { value: valor } })
}

async function agregarFiltro(valor = '100') {
  fireEvent.click(screen.getByRole('button', { name: 'Agregar paso' }))
  const formulario = await screen.findByRole('form', { name: 'Agregar paso' })
  escribir('Columna', 'monto')
  escribir('Condición', 'mayor')
  escribir('Valor', valor)
  fireEvent.click(within(formulario).getByRole('button', { name: 'Agregar paso' }))
}

describe('Viaje', () => {
  it('sin pasos muestra el origen, el aviso de vacío y deja a Tabla pedir sin paso', async () => {
    const { llamadas } = servidor()
    await abrirYIrAViaje()
    expect(screen.getByRole('button', { name: /Origen/ }).getAttribute('aria-pressed')).toBe('true')
    expect(screen.getByText(/Todavía no hay pasos/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Deshacer el último paso' }).getAttribute('aria-disabled')).toBe('true')
    expect(screen.getByRole('button', { name: 'Quitar todos los pasos' }).getAttribute('aria-disabled')).toBe('true')
    expect(screen.queryByText(/Mostrando: /)).toBeNull()
    // La tabla se pidió una sola vez, sin paso: cargar los pasos vacíos no la vuelve a pedir.
    await waitFor(() => expect(peticionesDe(llamadas, '/api/dataset/filas')).toHaveLength(1))
    expect(peticionesDe(llamadas, '/api/dataset/filas')[0]).not.toContain('paso=')
  })

  it('agregar un paso lo envía, actualiza la lista, lleva el foco y las demás pestañas piden ese paso', async () => {
    const { llamadas } = servidor()
    await abrirYIrAViaje()
    await agregarFiltro('100')
    await waitFor(() => expect(screen.getByRole('button', { name: /Paso 1: Paso de prueba 1/ })).toBeTruthy())
    expect(llamadas.find((l) => l.metodo === 'POST' && l.url === '/api/pasos')?.cuerpo).toEqual({ tipo: 'filtrar', columna: 'monto', operador: 'mayor', valor: 100 })
    const boton = screen.getByRole('button', { name: /Paso 1: Paso de prueba 1/ })
    await waitFor(() => expect(document.activeElement).toBe(boton))
    expect(boton.getAttribute('aria-pressed')).toBe('true')
    expect(screen.queryByRole('form', { name: 'Agregar paso' })).toBeNull()
    expect(screen.getByText('Mostrando: Paso 1 de 1: Paso de prueba 1')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Deshacer el último paso' }).getAttribute('aria-disabled')).toBe('false')
    // El detalle dice filas antes y después, con las descartadas.
    const detalle = screen.getByRole('region', { name: 'Paso 1' })
    expect(within(detalle).getByText('900 (100 filas descartadas)')).toBeTruthy()
    // La tabla ya pidió el paso nuevo.
    await waitFor(() => expect(peticionesDe(llamadas, '/api/dataset/filas').at(-1)).toContain('paso=1'))
    // El diagrama y la tabla del Sankey existen para el paso.
    expect(screen.getByTestId('diagrama').textContent).toBe('2 nodos')
    expect(await screen.findByRole('img', { name: /Diagrama de flujo de filas/ })).toBeTruthy()
  })

  it('elegir el origen o un paso cambia el paso que piden Tabla, Perfil y Gráficos', async () => {
    const { llamadas } = servidor()
    await abrirYIrAViaje()
    await agregarFiltro()
    await screen.findByRole('button', { name: /Paso 1: Paso de prueba 1/ })
    await agregarFiltro()
    await screen.findByRole('button', { name: /Paso 2: Paso de prueba 2/ })
    expect(screen.getByText('Mostrando: Paso 2 de 2: Paso de prueba 2')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: /^Paso 1:/ }))
    expect(screen.getByText('Mostrando: Paso 1 de 2: Paso de prueba 1')).toBeTruthy()
    fireEvent.click(screen.getByRole('tab', { name: 'Perfil' }))
    await waitFor(() => expect(peticionesDe(llamadas, '/api/dataset/perfil').at(-1)).toBe('/api/dataset/perfil?paso=1'))

    fireEvent.click(screen.getByRole('tab', { name: 'Viaje' }))
    fireEvent.click(screen.getByRole('button', { name: /^Origen/ }))
    expect(screen.getByText('Origen', { selector: '#titulo-detalle-paso' })).toBeTruthy()
    fireEvent.click(screen.getByRole('tab', { name: 'Tabla' }))
    await waitFor(() => expect(peticionesDe(llamadas, '/api/dataset/filas').at(-1)).toContain('paso=0'))
    expect(document.querySelector('.resumen')?.textContent).toBe('1000 filas · 2 columnas')
  })

  it('deshacer quita el último paso y vuelve a mostrar el nuevo último', async () => {
    const { llamadas } = servidor()
    await abrirYIrAViaje()
    await agregarFiltro()
    await screen.findByRole('button', { name: /^Paso 1:/ })
    await agregarFiltro()
    await screen.findByRole('button', { name: /^Paso 2:/ })
    fireEvent.click(screen.getByRole('button', { name: 'Deshacer el último paso' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: /^Paso 2:/ })).toBeNull())
    expect(llamadas.some((l) => l.metodo === 'DELETE' && l.url === '/api/pasos/ultimo')).toBe(true)
    expect(screen.getByText('Mostrando: Paso 1 de 1: Paso de prueba 1')).toBeTruthy()
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('button', { name: /^Paso 1:/ })))
  })

  it('quitar todos pide confirmación con el foco en Cancelar; Escape cancela y devuelve el foco', async () => {
    const { llamadas } = servidor()
    await abrirYIrAViaje()
    await agregarFiltro()
    await screen.findByRole('button', { name: /^Paso 1:/ })
    const quitar = screen.getByRole('button', { name: 'Quitar todos los pasos' })
    fireEvent.click(quitar)
    const grupo = await screen.findByRole('group', { name: /¿Quitar los 1 pasos\?/ })
    await waitFor(() => expect(document.activeElement).toBe(within(grupo).getByRole('button', { name: 'Cancelar' })))
    fireEvent.keyDown(grupo, { key: 'Escape' })
    expect(screen.queryByRole('group')).toBeNull()
    expect(document.activeElement).toBe(quitar)
    expect(llamadas.some((l) => l.metodo === 'DELETE')).toBe(false)

    fireEvent.click(quitar)
    fireEvent.click(await screen.findByRole('button', { name: 'Sí, quitar todos' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: /^Paso 1:/ })).toBeNull())
    expect(llamadas.some((l) => l.metodo === 'DELETE' && l.url === '/api/pasos')).toBe(true)
    expect(screen.getByRole('button', { name: /^Origen/ }).getAttribute('aria-pressed')).toBe('true')
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('button', { name: /^Origen/ })))
  })

  it('un valor que no sirve muestra una frase asociada al campo y no envía nada', async () => {
    const { llamadas } = servidor()
    await abrirYIrAViaje()
    await agregarFiltro('abc')
    const campo = await screen.findByLabelText('Valor')
    expect(campo.getAttribute('aria-invalid')).toBe('true')
    expect(document.getElementById(campo.getAttribute('aria-describedby')?.split(' ').pop() ?? '')?.textContent).toContain('El valor no es válido')
    expect(document.activeElement).toBe(campo)
    expect(llamadas.some((l) => l.metodo === 'POST' && l.url === '/api/pasos')).toBe(false)
  })

  it('un error del servidor se muestra en el formulario y el formulario sigue abierto', async () => {
    servidor({ agregarFalla: true })
    await abrirYIrAViaje()
    await agregarFiltro()
    expect((await screen.findByRole('alert')).textContent).toContain('La columna «monto» no existe en el paso anterior.')
    expect(screen.getByRole('form', { name: 'Agregar paso' })).toBeTruthy()
  })

  it('si los pasos no se pueden cargar, la pestaña lo dice y las demás siguen funcionando', async () => {
    const { llamadas } = servidor({ viajeFalla: true })
    await abrirYIrAViaje0()
    expect(await screen.findByText(/Los pasos todavía no están disponibles/)).toBeTruthy()
    expect(peticionesDe(llamadas, '/api/dataset/filas')).toHaveLength(1)
  })

  it('formulario de agrupar envía columnas y cálculos', async () => {
    const { llamadas } = servidor()
    await abrirYIrAViaje()
    fireEvent.click(screen.getByRole('button', { name: 'Agregar paso' }))
    escribir('Qué quiere hacer', 'agrupar')
    fireEvent.click(await screen.findByLabelText('region'))
    fireEvent.click(screen.getByRole('button', { name: 'Agregar otro cálculo' }))
    escribir('Cálculo 2', 'suma')
    escribir('Columna del cálculo 2', 'monto')
    fireEvent.click(within(screen.getByRole('form', { name: 'Agregar paso' })).getByRole('button', { name: 'Agregar paso' }))
    await screen.findByRole('button', { name: /^Paso 1:/ })
    expect(llamadas.find((l) => l.metodo === 'POST' && l.url === '/api/pasos')?.cuerpo).toEqual({
      tipo: 'agrupar',
      por: ['region'],
      agregaciones: [{ funcion: 'conteo' }, { funcion: 'suma', columna: 'monto' }],
    })
  })

  it('formulario de unir: lista de archivos, hoja del Excel y columnas', async () => {
    const { llamadas } = servidor()
    await abrirYIrAViaje()
    fireEvent.click(screen.getByRole('button', { name: 'Agregar paso' }))
    escribir('Qué quiere hacer', 'unir')
    await screen.findByLabelText('Archivo con el que unir')
    // Sin elegir archivo, el formulario explica qué falta.
    fireEvent.click(within(screen.getByRole('form', { name: 'Agregar paso' })).getByRole('button', { name: 'Agregar paso' }))
    expect((await screen.findAllByText('Elija el archivo con el que unir.')).length).toBeGreaterThan(0)
    escribir('Archivo con el que unir', '0/zonas.xlsx')
    const hoja = (await screen.findByLabelText('Hoja')) as HTMLSelectElement
    await waitFor(() => expect(hoja.value).toBe('Hoja1'))
    escribir('Hoja', 'Hoja2')
    escribir('Columna de este archivo', 'region')
    escribir('Columna del otro archivo', 'zona')
    escribir('Qué filas conservar', 'izquierda')
    fireEvent.click(within(screen.getByRole('form', { name: 'Agregar paso' })).getByRole('button', { name: 'Agregar paso' }))
    await screen.findByRole('button', { name: /^Paso 1:/ })
    expect(llamadas.find((l) => l.metodo === 'POST' && l.url === '/api/pasos')?.cuerpo).toEqual({
      tipo: 'unir',
      archivo_id: '0/zonas.xlsx',
      tabla: 'Hoja2',
      columna_izquierda: 'region',
      columna_derecha: 'zona',
      tipo_union: 'izquierda',
    })
  })
})

/** Variante de `abrirYIrAViaje` cuando la lista de pasos no llega (la lista no existe). */
async function abrirYIrAViaje0() {
  render(<App />)
  fireEvent.click(await screen.findByRole('button', { name: /ventas\.csv/ }))
  fireEvent.click(await screen.findByRole('tab', { name: 'Viaje' }))
}

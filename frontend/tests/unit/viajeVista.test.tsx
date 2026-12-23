// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../../src/App.tsx'
import { useViaje } from '../../src/hooks/useViaje.ts'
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
function servidor(opciones: { viajeFalla?: boolean; agregarFalla?: boolean; columnasFalla?: boolean; agregarCuelga?: 'sin agregar' | 'agregado' } = {}) {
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
    if (url === '/api/sesiones') return Promise.resolve(json([]))
    if (url.startsWith('/api/archivos/columnas')) {
      return Promise.resolve(
        opciones.columnasFalla
          ? json({ detalle: 'No se pudieron leer las columnas del archivo.' }, 500)
          : json([{ nombre: 'zona', tipo: 'texto' }, { nombre: 'habitantes', tipo: 'entero' }]),
      )
    }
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
      if (opciones.agregarCuelga) {
        // El servidor no contesta: solo termina si el navegador corta la petición.
        if (opciones.agregarCuelga === 'sin agregar') pasos.pop()
        return new Promise<Response>((_, rechazar) =>
          init?.signal?.addEventListener('abort', () => rechazar(new DOMException('cortada', 'AbortError'))),
        )
      }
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
  fireEvent.click(within(formulario).getByRole('button', { name: 'Agregar este paso' }))
}

describe('Viaje: cancelar mientras se agrega', () => {
  const region = () => document.querySelector('.aplicacion > [role="status"]')

  async function cancelarEnMarcha() {
    await abrirYIrAViaje()
    await agregarFiltro()
    fireEvent.click(await screen.findByRole('button', { name: 'Cancelar' }))
  }

  it.each([
    ['sin agregar', 'Se canceló: no se agregó el paso.', 0],
    ['agregado', 'El paso 1 ya se había agregado.', 1],
  ] as const)('corta la petición, vuelve a pedir el viaje y dice lo que pasó (%s)', async (caso, frase, cantidad) => {
    const { llamadas } = servidor({ agregarCuelga: caso })
    await cancelarEnMarcha()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Agregar paso' }))
    expect(screen.getByText('Cancelando el paso…')).toBeTruthy()
    await waitFor(() => expect(region()?.textContent).toBe(frase), { timeout: 5000 })
    expect(llamadas.filter((l) => l.metodo === 'GET' && l.url === '/api/pasos')).toHaveLength(2)
    expect(screen.queryAllByRole('button', { name: /^Paso 1:/ })).toHaveLength(cantidad)
    expect(screen.queryByRole('form', { name: 'Agregar paso' })).toBeNull()
    expect(screen.queryByText('Cancelando el paso…')).toBeNull()
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.getByRole('button', { name: 'Agregar paso' }).getAttribute('aria-disabled')).toBe('false')
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Agregar paso' }))
  })

  it('al abrir otro archivo a mitad se corta la petición y no queda ocupado', async () => {
    servidor({ agregarCuelga: 'sin agregar' })
    const { result, rerender } = renderHook(({ n }) => useViaje(n), { initialProps: { n: 1 } })
    await waitFor(() => expect(result.current.viaje).not.toBeNull())
    let respuesta: Promise<unknown> = Promise.resolve()
    act(() => {
      respuesta = result.current.agregar({ tipo: 'sql', consulta: 'SELECT 1' })
    })
    expect(result.current.ocupado).toBe(true)
    rerender({ n: 2 })
    await act(async () => expect(await respuesta).toBeNull())
    expect(result.current.ocupado).toBe(false)
  })
})

describe('Viaje', () => {
  it('el detalle de un paso SQL muestra la consulta completa como texto', async () => {
    servidor()
    await abrirYIrAViaje()
    const consulta = 'SELECT *\nFROM anterior\nWHERE region <> \'<b>x</b>\''
    fireEvent.click(screen.getByRole('button', { name: 'Agregar paso' }))
    await screen.findByRole('form', { name: 'Agregar paso' })
    escribir('Qué quiere hacer', 'sql')
    escribir('Consulta', consulta)
    fireEvent.click(screen.getByRole('button', { name: 'Agregar este paso' }))
    const bloque = await screen.findByRole('region', { name: 'Consulta SQL del paso 1' })
    expect(bloque.textContent).toBe(consulta)
    expect(bloque.querySelector('b')).toBeNull()
    expect(bloque.tabIndex).toBe(0)
  })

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
    // La tabla, oculta, no pide nada hasta que se abre; entonces pide el paso nuevo.
    expect(peticionesDe(llamadas, '/api/dataset/filas')).toHaveLength(1)
    fireEvent.click(screen.getByRole('tab', { name: 'Tabla' }))
    await waitFor(() => expect(peticionesDe(llamadas, '/api/dataset/filas').at(-1)).toContain('paso=1'))
    fireEvent.click(screen.getByRole('tab', { name: 'Viaje' }))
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
    expect(screen.getByText('Origen', { selector: 'h3.viaje-titulo' })).toBeTruthy()
    // La tabla se cargó con el origen y no cambió de paso mientras estuvo oculta: no repite la petición (P-2).
    fireEvent.click(screen.getByRole('tab', { name: 'Tabla' }))
    await screen.findByRole('table')
    expect(peticionesDe(llamadas, '/api/dataset/filas')).toHaveLength(1)
    expect(document.querySelector('.resumen')?.textContent).toBe('1000 filas · 2 columnas')
  })

  it('deshacer quita el último paso y vuelve a mostrar el nuevo último', async () => {
    const { llamadas } = servidor()
    await abrirYIrAViaje()
    await agregarFiltro()
    await screen.findByRole('button', { name: /^Paso 1:/ })
    await agregarFiltro()
    await screen.findByRole('button', { name: /^Paso 2:/ })
    const deshacer = screen.getByRole('button', { name: 'Deshacer el último paso' })
    deshacer.focus()
    fireEvent.click(deshacer)
    await waitFor(() => expect(screen.queryByRole('button', { name: /^Paso 2:/ })).toBeNull())
    expect(llamadas.some((l) => l.metodo === 'DELETE' && l.url === '/api/pasos/ultimo')).toBe(true)
    expect(screen.getByText('Mostrando: Paso 1 de 1: Paso de prueba 1')).toBeTruthy()
    // Con pasos restantes el foco se queda en «Deshacer» para poder seguir (I-3).
    expect(document.activeElement).toBe(deshacer)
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
    fireEvent.click(within(screen.getByRole('form', { name: 'Agregar paso' })).getByRole('button', { name: 'Agregar este paso' }))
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
    fireEvent.click(within(screen.getByRole('form', { name: 'Agregar paso' })).getByRole('button', { name: 'Agregar este paso' }))
    expect(await screen.findByText('Elija el archivo con el que unir.')).toBeTruthy()
    escribir('Archivo con el que unir', '0/zonas.xlsx')
    const hoja = (await screen.findByLabelText('Hoja')) as HTMLSelectElement
    await waitFor(() => expect(hoja.value).toBe('Hoja1'))
    escribir('Hoja', 'Hoja2')
    escribir('Columna de este archivo', 'region')
    // Las columnas del otro archivo vienen del servidor, sin abrirlo (U-1).
    const otra = (await screen.findByLabelText('Columna del otro archivo')) as HTMLSelectElement
    await waitFor(() => expect(otra.disabled).toBe(false))
    expect([...otra.options].map((o) => o.value)).toEqual(['zona', 'habitantes'])
    expect(otra.value).toBe('zona')
    expect(peticionesDe(llamadas, '/api/archivos/columnas').at(-1)).toBe('/api/archivos/columnas?id=0%2Fzonas.xlsx&tabla=Hoja2')
    escribir('Columna del otro archivo', 'zona')
    escribir('Qué filas conservar', 'izquierda')
    fireEvent.click(within(screen.getByRole('form', { name: 'Agregar paso' })).getByRole('button', { name: 'Agregar este paso' }))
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

const regionViva = () => document.querySelector('.aplicacion > [role="status"]')?.textContent ?? ''

describe('Viaje: correcciones de la revisión', () => {
  it('agrupar explica qué pasa sin columnas y se envía con la lista vacía (R-1)', async () => {
    const { llamadas } = servidor()
    await abrirYIrAViaje()
    fireEvent.click(screen.getByRole('button', { name: 'Agregar paso' }))
    escribir('Qué quiere hacer', 'agrupar')
    expect(await screen.findByText('Sin columnas: un resumen de toda la tabla en una sola fila.')).toBeTruthy()
    fireEvent.click(within(screen.getByRole('form', { name: 'Agregar paso' })).getByRole('button', { name: 'Agregar este paso' }))
    await screen.findByRole('button', { name: /^Paso 1:/ })
    expect(llamadas.find((l) => l.metodo === 'POST' && l.url === '/api/pasos')?.cuerpo).toEqual({
      tipo: 'agrupar',
      por: [],
      agregaciones: [{ funcion: 'conteo' }],
    })
  })

  it('el formulario indica los obligatorios y el error de un campo se lee una sola vez (B-2, B-3)', async () => {
    servidor()
    await abrirYIrAViaje()
    fireEvent.click(screen.getByRole('button', { name: 'Agregar paso' }))
    const formulario = await screen.findByRole('form', { name: 'Agregar paso' })
    expect(within(formulario).getByText('Todos los campos son obligatorios salvo los marcados como opcionales.')).toBeTruthy()
    expect(screen.getByLabelText('Columna').getAttribute('aria-required')).toBe('true')
    expect(screen.getByLabelText('Valor').getAttribute('aria-required')).toBe('true')
    fireEvent.click(within(formulario).getByRole('button', { name: 'Agregar este paso' }))
    await waitFor(() => expect(screen.getByLabelText('Valor').getAttribute('aria-invalid')).toBe('true'))
    expect(within(formulario).queryAllByRole('alert')).toHaveLength(0)
    expect(within(formulario).getAllByText('Escriba el valor con el que comparar.')).toHaveLength(1)
  })

  it('al cambiar «Qué quiere hacer» se anuncian los campos nuevos sin mover el foco (B-1)', async () => {
    servidor()
    await abrirYIrAViaje()
    fireEvent.click(screen.getByRole('button', { name: 'Agregar paso' }))
    const tipo = await screen.findByLabelText('Qué quiere hacer')
    tipo.focus()
    escribir('Qué quiere hacer', 'unir')
    await waitFor(() => expect(regionViva()).toBe('Campos para: Unir con otro archivo'))
    expect(document.activeElement).toBe(tipo)
  })

  it('con el formulario abierto, «Agregar paso» lleva el foco a su encabezado (I-1)', async () => {
    servidor()
    await abrirYIrAViaje()
    const abrir = screen.getByRole('button', { name: 'Agregar paso' })
    fireEvent.click(abrir)
    const encabezado = await screen.findByRole('heading', { name: 'Agregar paso' })
    await waitFor(() => expect(document.activeElement).toBe(encabezado))
    abrir.focus()
    fireEvent.click(abrir)
    expect(document.activeElement).toBe(encabezado)
  })

  it('los anuncios dicen el paso, su descripción y las filas (I-2)', async () => {
    servidor()
    await abrirYIrAViaje()
    await agregarFiltro()
    await waitFor(() => expect(regionViva()).toBe('Paso 1 agregado: Paso de prueba 1. 900 filas.'))
    await agregarFiltro()
    await waitFor(() => expect(regionViva()).toBe('Paso 2 agregado: Paso de prueba 2. 800 filas.'))
    fireEvent.click(screen.getByRole('button', { name: 'Deshacer el último paso' }))
    await waitFor(() => expect(regionViva()).toBe('Se quitó el paso 2. Se muestra el paso 1: Paso de prueba 1.'))
    fireEvent.click(screen.getByRole('button', { name: 'Deshacer el último paso' }))
    await waitFor(() => expect(regionViva()).toBe('Se quitó el paso 1. Se muestra el origen.'))
    // Sin pasos, el foco pasa al origen (I-3).
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('button', { name: /^Origen/ })))
  })

  it('elegir un paso con Perfil ya visitado anuncia el paso y no «Perfil listo» (M-1)', async () => {
    servidor()
    await abrirYIrAViaje()
    await agregarFiltro()
    await screen.findByRole('button', { name: /^Paso 1:/ })
    await agregarFiltro()
    await screen.findByRole('button', { name: /^Paso 2:/ })
    fireEvent.click(screen.getByRole('tab', { name: 'Perfil' }))
    await waitFor(() => expect(regionViva()).toBe('Perfil listo'))
    fireEvent.click(screen.getByRole('tab', { name: 'Viaje' }))
    fireEvent.click(screen.getByRole('button', { name: /^Paso 1:/ }))
    // Espera más que el retardo de los anuncios y la recarga de las pestañas ocultas.
    await new Promise((resolver) => setTimeout(resolver, 900))
    expect(regionViva()).toBe('Se muestra el paso 1: Paso de prueba 1')
  })

  it('las pestañas ocultas no piden al cambiar de paso: piden al abrirse y no repiten sin cambio (P-2)', async () => {
    const { llamadas } = servidor()
    await abrirYIrAViaje()
    fireEvent.click(screen.getByRole('tab', { name: 'Perfil' }))
    await waitFor(() => expect(peticionesDe(llamadas, '/api/dataset/perfil')).toHaveLength(1))
    fireEvent.click(screen.getByRole('tab', { name: 'Viaje' }))
    await agregarFiltro()
    await screen.findByRole('button', { name: /^Paso 1:/ })
    await new Promise((resolver) => setTimeout(resolver, 300))
    // Tabla y Perfil visitadas pero ocultas: ninguna pidió el paso nuevo.
    expect(peticionesDe(llamadas, '/api/dataset/filas')).toHaveLength(1)
    expect(peticionesDe(llamadas, '/api/dataset/perfil')).toHaveLength(1)
    fireEvent.click(screen.getByRole('tab', { name: 'Perfil' }))
    await waitFor(() => expect(peticionesDe(llamadas, '/api/dataset/perfil').at(-1)).toBe('/api/dataset/perfil?paso=1'))
    expect(peticionesDe(llamadas, '/api/dataset/filas')).toHaveLength(1)
    // Volver a una pestaña sin cambiar de paso no repite la petición.
    fireEvent.click(screen.getByRole('tab', { name: 'Viaje' }))
    fireEvent.click(screen.getByRole('tab', { name: 'Perfil' }))
    await new Promise((resolver) => setTimeout(resolver, 300))
    expect(peticionesDe(llamadas, '/api/dataset/perfil')).toHaveLength(2)
  })

  it('la tabla del Sankey usa encabezados de fila y anuncia el cambio de vista (B-6, M-3)', async () => {
    servidor()
    await abrirYIrAViaje()
    await agregarFiltro()
    await screen.findByRole('button', { name: /^Paso 1:/ })
    fireEvent.click(await screen.findByRole('button', { name: 'Ver como tabla' }))
    const tabla = await screen.findByRole('table', { name: /Filas antes y después/ })
    expect(within(tabla).getAllByRole('columnheader').map((c) => c.textContent)).toEqual(['Paso', 'Filas antes', 'Filas después', 'Descartadas', 'Qué pasó'])
    const encabezadoFila = within(tabla).getByRole('rowheader')
    expect(encabezadoFila.textContent).toBe('Paso 1: Paso de prueba 1')
    expect(encabezadoFila.getAttribute('scope')).toBe('row')
    expect(within(tabla).getByText('Se descartaron 100 filas')).toBeTruthy()
    await waitFor(() => expect(regionViva()).toBe('Se muestra la tabla'))
    fireEvent.click(screen.getByRole('button', { name: 'Ver gráfico' }))
    await waitFor(() => expect(regionViva()).toBe('Se muestra el gráfico'))
  })

  it('si no se pueden leer las columnas del otro archivo, vuelve el campo de texto con el error (U-1)', async () => {
    const { llamadas } = servidor({ columnasFalla: true })
    await abrirYIrAViaje()
    fireEvent.click(screen.getByRole('button', { name: 'Agregar paso' }))
    escribir('Qué quiere hacer', 'unir')
    await screen.findByLabelText('Archivo con el que unir')
    escribir('Archivo con el que unir', '0/ventas.csv')
    expect((await screen.findByRole('alert')).textContent).toContain('No se pudieron leer las columnas del archivo.')
    const campo = screen.getByLabelText('Columna del otro archivo') as HTMLInputElement
    expect(campo.tagName).toBe('INPUT')
    fireEvent.change(campo, { target: { value: 'zona' } })
    expect(campo.value).toBe('zona')
    expect(peticionesDe(llamadas, '/api/archivos/columnas')).toEqual(['/api/archivos/columnas?id=0%2Fventas.csv'])
  })
})

describe('useViaje: respuesta de una apertura anterior (S-5)', () => {
  it('si llega después de abrir otro archivo, se vuelve a pedir el viaje de la apertura actual', async () => {
    const pasosNuevo: InfoPaso[] = []
    let soltar: (r: Response) => void = () => undefined
    let gets = 0
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>((entrada, init) => {
        const url = String(entrada)
        if (url === '/api/pasos' && init?.method === 'POST') return new Promise<Response>((resolver) => (soltar = resolver))
        gets += 1
        return Promise.resolve(json({ origen: info, pasos: pasosNuevo }))
      }),
    )
    const { result, rerender } = renderHook(({ n }) => useViaje(n), { initialProps: { n: 1 } })
    await waitFor(() => expect(result.current.viaje).not.toBeNull())
    const antes = gets
    const accion = result.current.agregar({ tipo: 'renombrar', columna: 'a', nuevo_nombre: 'b' })
    rerender({ n: 2 })
    await waitFor(() => expect(gets).toBe(antes + 1))
    // La respuesta de la apertura 1 (con un paso) no debe mostrarse en la 2.
    soltar(json({ origen: info, pasos: [{ indice: 1 }] }))
    expect(await accion).toBeNull()
    await waitFor(() => expect(gets).toBe(antes + 2))
    await waitFor(() => expect(result.current.viaje?.pasos).toEqual([]))
  })
})

/** Variante de `abrirYIrAViaje` cuando la lista de pasos no llega (la lista no existe). */
async function abrirYIrAViaje0() {
  render(<App />)
  fireEvent.click(await screen.findByRole('button', { name: /ventas\.csv/ }))
  fireEvent.click(await screen.findByRole('tab', { name: 'Viaje' }))
}

describe('Descargar script de Python', () => {
  it('pide el script hasta el paso mostrado y lo guarda con el nombre del servidor', async () => {
    const guardados: string[] = []
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: () => 'blob:prueba', revokeObjectURL: vi.fn() }))
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      guardados.push(this.download)
    })
    const { llamadas } = servidor()
    const base = (globalThis.fetch as typeof fetch).bind(globalThis)
    vi.stubGlobal('fetch', (entrada: RequestInfo | URL, init?: RequestInit) =>
      String(entrada).startsWith('/api/pasos/script')
        ? Promise.resolve(json({ nombre_archivo: 'viaje_ventas.py', contenido: 'print(1)\n' }))
        : base(entrada, init),
    )
    await abrirYIrAViaje()
    fireEvent.click(screen.getByRole('button', { name: 'Descargar script de Python' }))
    await waitFor(() => expect(guardados).toEqual(['viaje_ventas.py']))
    void llamadas
    vi.restoreAllMocks()
  })

  it('limpia el nombre del servidor antes de guardar', async () => {
    const guardados: string[] = []
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: () => 'blob:prueba', revokeObjectURL: vi.fn() }))
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      guardados.push(this.download)
    })
    servidor()
    const base = (globalThis.fetch as typeof fetch).bind(globalThis)
    vi.stubGlobal('fetch', (entrada: RequestInfo | URL, init?: RequestInit) =>
      String(entrada).startsWith('/api/pasos/script')
        ? Promise.resolve(json({ nombre_archivo: '..\\x/viaje.py', contenido: 'print(1)\n' }))
        : base(entrada, init),
    )
    await abrirYIrAViaje()
    fireEvent.click(screen.getByRole('button', { name: 'Descargar script de Python' }))
    await waitFor(() => expect(guardados).toEqual(['.._x_viaje.py']))
    vi.restoreAllMocks()
  })
})

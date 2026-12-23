// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ErrorApi } from '../../src/api/cliente.ts'
import type { Columna, InfoPaso } from '../../src/api/tipos.ts'
import { AnunciosContexto } from '../../src/hooks/useAnunciar.ts'
import { FormularioPaso } from '../../src/componentes/FormularioPaso.tsx'
import { armarPaso, borradorInicial, citar, ejemploSQL, nombresConsulta, nombresCortos } from '../../src/lib/pasos.ts'
import { cambioDeFilas, datosSankey, descartadas, queSucedio } from '../../src/lib/viaje.ts'

const columnas: Columna[] = [
  { nombre: 'monto', tipo: 'decimal' },
  { nombre: 'region', tipo: 'texto' },
]

afterEach(cleanup)

const borrador = (consulta: string) => ({ ...borradorInicial(columnas, 'sql'), consulta })

describe('lib: consulta SQL', () => {
  it('arma el paso con la consulta tal como se escribió', () => {
    const consulta = 'SELECT *\nFROM anterior\n'
    expect(armarPaso(borrador(consulta), columnas)).toEqual({ paso: { tipo: 'sql', consulta } })
  })

  it('una consulta vacía da una frase y señala el campo', () => {
    expect(armarPaso(borrador(' \n '), columnas)).toEqual({
      error: { campo: 'paso-consulta', mensaje: 'Escriba la consulta antes de agregar el paso.' },
    })
  })

  it('con más de 10.000 caracteres da una frase con la cantidad', () => {
    expect(armarPaso(borrador('x'.repeat(10_000)), columnas)).toHaveProperty('paso')
    // Se cuentan caracteres, no unidades UTF-16: igual que en el servidor.
    expect(armarPaso(borrador('\u{1F600}'.repeat(10_000)), columnas)).toHaveProperty('paso')
    expect(armarPaso(borrador('x'.repeat(12_345)), columnas)).toEqual({
      error: { campo: 'paso-consulta', mensaje: 'La consulta tiene 12.345 caracteres; el máximo es 10.000.' },
    })
  })

  it('la ayuda corta nombra solo lo que se puede leer', () => {
    expect(nombresCortos(0)).toBe('anterior y origen')
    expect(nombresCortos(1)).toBe('anterior, origen y paso_1')
    expect(nombresCortos(3)).toBe('anterior, origen y paso_1 a paso_3')
  })

  it('cita solo los nombres que no son un identificador simple o son palabras reservadas', () => {
    expect(citar('region')).toBe('region')
    expect(citar('Total_2')).toBe('Total_2')
    expect(citar('fecha de venta')).toBe('"fecha de venta"')
    expect(citar('el "mejor"')).toBe('"el ""mejor"""')
    expect(citar('2025')).toBe('"2025"')
    expect(citar('año')).toBe('"año"')
    expect(citar('Order')).toBe('"Order"')
  })

  it('el ejemplo agrupa la primera columna de texto y cuenta', () => {
    expect(ejemploSQL(columnas)).toBe('SELECT region, COUNT(*) AS filas\nFROM anterior\nGROUP BY region\nORDER BY filas DESC')
  })

  it('el ejemplo cita columnas con espacios o comillas', () => {
    expect(ejemploSQL([{ nombre: 'nombre "corto"', tipo: 'texto' }])).toContain('GROUP BY "nombre ""corto"""\n')
    expect(ejemploSQL([{ nombre: 'zona norte', tipo: 'texto' }])).toContain('SELECT "zona norte", COUNT(*)')
  })

  it('el ejemplo no repite el nombre de la columna como alias', () => {
    expect(ejemploSQL([{ nombre: 'Filas', tipo: 'texto' }])).toContain('COUNT(*) AS total_filas')
  })

  it('sin columnas de texto el ejemplo muestra las primeras filas', () => {
    expect(ejemploSQL([columnas[0]])).toBe('SELECT *\nFROM anterior\nLIMIT 100')
  })

  it('los nombres que puede leer dependen de la cantidad de pasos', () => {
    expect(nombresConsulta(0)).toBe('anterior (el paso anterior) y origen (lo que se abrió)')
    expect(nombresConsulta(1)).toBe('anterior (el paso anterior), origen (lo que se abrió) y paso_1 (el paso 1)')
    expect(nombresConsulta(3)).toBe('anterior (el paso anterior), origen (lo que se abrió) y de paso_1 a paso_3 (los pasos ya agregados)')
  })

  it('un paso SQL con menos filas no se cuenta como filas descartadas', () => {
    const paso: InfoPaso = {
      indice: 1,
      paso: { tipo: 'sql', consulta: 'SELECT 1' },
      descripcion: 'Consulta SQL: SELECT 1',
      filas_antes: 10,
      filas_despues: 1,
      columnas,
      columnas_agregadas: [],
      columnas_quitadas: [],
      nota: null,
    }
    expect(descartadas(paso)).toBe(0)
    expect(cambioDeFilas(paso)).toBeNull()
    expect(queSucedio(paso)).toBe('La consulta devolvió 1 fila')
    const sankey = datosSankey({ origen: { nombre: 'a', tabla: null, filas: 10, columnas, nota: null }, pasos: [paso] })
    expect(sankey.enlaces).toEqual([{ source: 'Origen', target: 'Paso 1: Consulta SQL: SELECT 1', value: 10 }])
  })
})

function montar(pasosPrevios = 0, alGuardar = vi.fn().mockResolvedValue(null), anunciar: (texto: string) => void = () => {}) {
  render(
    <AnunciosContexto.Provider value={anunciar}>
      <FormularioPaso columnas={columnas} pasosPrevios={pasosPrevios} posicion="después del origen" alGuardar={alGuardar} alCancelar={() => {}} />
    </AnunciosContexto.Provider>,
  )
  fireEvent.change(screen.getByLabelText('Qué quiere hacer'), { target: { value: 'sql' } })
  const campo = screen.getByLabelText('Consulta') as HTMLTextAreaElement
  return { alGuardar, campo }
}

const escribir = (campo: HTMLElement, valor: string) => fireEvent.change(campo, { target: { value: valor } })
const enviar = () => fireEvent.click(screen.getByRole('button', { name: 'Agregar este paso' }))
const descripcionDe = (el: HTMLElement) =>
  (el.getAttribute('aria-describedby') ?? '')
    .split(' ')
    .map((id) => document.getElementById(id)?.textContent ?? '')
    .join(' ')

describe('formulario: consulta SQL', () => {
  it('el campo tiene los atributos pedidos y la ayuda asociada', () => {
    const { campo } = montar(2)
    expect(campo.tagName).toBe('TEXTAREA')
    expect(campo.rows).toBe(6)
    // Sin `maxlength`: recortaría en silencio lo pegado.
    expect(campo.hasAttribute('maxlength')).toBe(false)
    expect(campo.getAttribute('spellcheck')).toBe('false')
    expect(campo.getAttribute('autocapitalize')).toBe('off')
    expect(campo.getAttribute('autocomplete')).toBe('off')
    expect(campo.getAttribute('aria-required')).toBe('true')
    expect(descripcionDe(campo)).toBe('Escriba un SELECT. Puede leer: anterior, origen y paso_1 a paso_2. Ctrl+Enter agrega el paso.')
    const plegable = screen.getByText('Ayuda, columnas y ejemplo').closest('details')
    for (const frase of [
      'El resultado será el paso 3.',
      'anterior (el paso anterior)',
      'Enter agrega una línea',
      '10.000 caracteres',
      'Sin ORDER BY, LIMIT devuelve las primeras filas en el orden en que se ven.',
    ]) {
      expect(plegable?.textContent).toContain(frase)
    }
  })

  it('el error se ve y se lee antes que la ayuda', () => {
    const { campo } = montar()
    enviar()
    expect(campo.getAttribute('aria-describedby')).toBe('paso-consulta-error paso-consulta-ayuda')
    const error = document.getElementById('paso-consulta-error') as HTMLElement
    const ayuda = document.getElementById('paso-consulta-ayuda') as HTMLElement
    expect(error.compareDocumentPosition(ayuda) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('al enviar anuncia que está agregando el paso', async () => {
    const anunciado = vi.fn()
    const { campo } = montar(0, vi.fn().mockReturnValue(new Promise(() => {})), anunciado)
    escribir(campo, 'SELECT 1')
    enviar()
    expect(anunciado).toHaveBeenLastCalledWith('Agregando el paso…')
  })

  it('si se cambió de tipo antes de que llegue el error de la consulta, se muestra como alerta', async () => {
    let responder: (e: ErrorApi) => void = () => {}
    const { campo } = montar(0, vi.fn().mockReturnValue(new Promise((r) => (responder = r))))
    escribir(campo, 'SELECT montos FROM anterior')
    enviar()
    fireEvent.change(screen.getByLabelText('Qué quiere hacer'), { target: { value: 'filtrar' } })
    await act(async () => responder(new ErrorApi('No existe la columna «montos».', 422)))
    expect(screen.getByRole('alert').textContent).toContain('No existe la columna «montos».')
  })

  it('la lista de columnas recibe el foco solo si se desplaza', () => {
    montar()
    const lista = screen.getByRole('list', { name: 'Columnas de anterior' })
    const plegable = lista.closest('details') as HTMLDetailsElement
    fireEvent(plegable, new Event('toggle'))
    expect(lista.hasAttribute('tabindex')).toBe(false)
    Object.defineProperty(lista, 'scrollHeight', { value: 400 })
    Object.defineProperty(lista, 'clientHeight', { value: 192 })
    fireEvent(plegable, new Event('toggle'))
    expect(lista.getAttribute('tabindex')).toBe('0')
  })

  it('envía el paso y Tab no se captura', async () => {
    const { campo, alGuardar } = montar()
    escribir(campo, 'SELECT * FROM anterior')
    expect(fireEvent.keyDown(campo, { key: 'Tab' })).toBe(true)
    enviar()
    await waitFor(() => expect(alGuardar).toHaveBeenCalledWith({ tipo: 'sql', consulta: 'SELECT * FROM anterior' }))
  })

  it('Ctrl+Enter envía; Enter solo no', async () => {
    const { campo, alGuardar } = montar()
    escribir(campo, 'SELECT 1')
    expect(fireEvent.keyDown(campo, { key: 'Enter' })).toBe(true)
    expect(alGuardar).not.toHaveBeenCalled()
    expect(fireEvent.keyDown(campo, { key: 'Enter', ctrlKey: true })).toBe(false)
    await waitFor(() => expect(alGuardar).toHaveBeenCalledTimes(1))
  })

  it('vacía: frase junto al campo, con foco, y no envía', () => {
    const { campo, alGuardar } = montar()
    enviar()
    expect(campo.getAttribute('aria-invalid')).toBe('true')
    expect(descripcionDe(campo)).toContain('Escriba la consulta antes de agregar el paso.')
    expect(document.activeElement).toBe(campo)
    expect(alGuardar).not.toHaveBeenCalled()
  })

  it('el error del servidor queda junto al campo, con foco y sin perder lo escrito', async () => {
    const detalle = 'No existe la columna «montos» en la consulta.'
    const { campo } = montar(0, vi.fn().mockResolvedValue(new ErrorApi(detalle, 422)))
    escribir(campo, 'SELECT montos FROM anterior')
    enviar()
    await waitFor(() => expect(campo.getAttribute('aria-invalid')).toBe('true'))
    expect(descripcionDe(campo)).toContain(detalle)
    await waitFor(() => expect(document.activeElement).toBe(campo))
    expect(campo.value).toBe('SELECT montos FROM anterior')
    // Se muestra una sola vez: no además como alerta general.
    expect(screen.getAllByText(detalle)).toHaveLength(1)
    escribir(campo, 'SELECT monto FROM anterior')
    expect(campo.getAttribute('aria-invalid')).toBeNull()
  })

  it('un error que no es de la consulta se muestra como alerta general', async () => {
    const { campo } = montar(0, vi.fn().mockResolvedValue(new ErrorApi('No se pudo conectar.', 0)))
    escribir(campo, 'SELECT 1')
    enviar()
    expect((await screen.findByRole('alert')).textContent).toContain('No se pudo conectar.')
    expect(campo.getAttribute('aria-invalid')).toBeNull()
  })

  it('mientras agrega, el botón dice que trabaja', async () => {
    const { campo } = montar(0, vi.fn().mockReturnValue(new Promise(() => {})))
    escribir(campo, 'SELECT 1')
    enviar()
    expect(await screen.findByRole('button', { name: 'Agregando…' })).toBeTruthy()
  })

  it('muestra las columnas y copia el ejemplo solo con el campo vacío', () => {
    const { campo } = montar()
    const lista = screen.getByRole('list', { name: 'Columnas de anterior' })
    expect(within(lista).getByText('region')).toBeTruthy()
    expect(within(lista).getByText('Texto')).toBeTruthy()
    const boton = screen.getByRole('button', { name: 'Usar este ejemplo' })
    expect(boton.getAttribute('aria-disabled')).toBe('false')
    fireEvent.click(boton)
    expect(campo.value).toBe(ejemploSQL(columnas))
    expect(document.activeElement).toBe(campo)
    expect(boton.getAttribute('aria-disabled')).toBe('true')
    expect(descripcionDe(boton)).toContain('solo se copia si el campo «Consulta» está vacío')
    escribir(campo, 'SELECT 1')
    fireEvent.click(boton)
    expect(campo.value).toBe('SELECT 1')
  })
})

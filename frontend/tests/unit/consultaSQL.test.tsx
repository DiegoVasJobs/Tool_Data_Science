// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ErrorApi } from '../../src/api/cliente.ts'
import type { Columna, InfoPaso } from '../../src/api/tipos.ts'
import { FormularioPaso } from '../../src/componentes/FormularioPaso.tsx'
import { armarPaso, borradorInicial, citar, ejemploSQL, nombresConsulta } from '../../src/lib/pasos.ts'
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

function montar(pasosPrevios = 0, alGuardar = vi.fn().mockResolvedValue(null)) {
  render(
    <FormularioPaso columnas={columnas} pasosPrevios={pasosPrevios} posicion="después del origen" alGuardar={alGuardar} alCancelar={() => {}} />,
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
    expect(campo.maxLength).toBe(10000)
    expect(campo.getAttribute('spellcheck')).toBe('false')
    expect(campo.getAttribute('autocapitalize')).toBe('off')
    expect(campo.getAttribute('autocomplete')).toBe('off')
    expect(campo.getAttribute('aria-required')).toBe('true')
    const ayuda = descripcionDe(campo)
    expect(ayuda).toContain('Escriba un SELECT. El resultado será el paso 3.')
    expect(ayuda).toContain('de paso_1 a paso_2')
    expect(ayuda).toContain('Ctrl+Enter')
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

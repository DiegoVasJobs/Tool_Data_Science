// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { FormularioConexion } from '../../src/componentes/FormularioConexion.tsx'
import { validarFilas } from '../../src/lib/conexion.ts'
import { api } from '../../src/api/cliente.ts'
import { PanelBasesDatos } from '../../src/componentes/PanelBasesDatos.tsx'
import { useCarga } from '../../src/hooks/useCarga.ts'
import { TablasConexion } from '../../src/componentes/TablasConexion.tsx'

const json = (cuerpo: unknown, estado = 200) =>
  new Response(JSON.stringify(cuerpo), { status: estado, headers: { 'Content-Type': 'application/json' } })

const conexion = {
  id: 'c1',
  nombre: 'Demo',
  motor: 'postgresql',
  servidor: '127.0.0.1',
  puerto: 5432,
  base: 'demo',
  usuario: 'lector',
  tiene_contrasena: true,
} as const

const fetchSimulado = vi.fn<typeof fetch>()

beforeEach(() => {
  vi.stubGlobal('fetch', fetchSimulado)
})
afterEach(() => {
  cleanup()
  fetchSimulado.mockReset()
  vi.unstubAllGlobals()
})

function escribir(etiqueta: string | RegExp, valor: string) {
  fireEvent.change(screen.getByLabelText(etiqueta), { target: { value: valor } })
}

describe('FormularioConexion', () => {
  it('al cambiar de motor cambia el puerto, salvo que la persona ya lo escribió', () => {
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    const motor = screen.getByLabelText('Tipo de base de datos')
    const puerto = screen.getByLabelText('Puerto') as HTMLInputElement
    expect(puerto.value).toBe('5432')
    fireEvent.change(motor, { target: { value: 'mysql' } })
    expect(puerto.value).toBe('3306')
    fireEvent.change(motor, { target: { value: 'sqlserver' } })
    expect(puerto.value).toBe('1433')
    escribir('Puerto', '6000')
    fireEvent.change(motor, { target: { value: 'postgresql' } })
    expect(puerto.value).toBe('6000')
  })

  it('la contraseña es un campo de contraseña y SQL Server muestra su aviso', () => {
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    const contrasena = screen.getByLabelText('Contraseña')
    expect(contrasena).toHaveProperty('type', 'password')
    expect(contrasena.getAttribute('autocomplete')).toBe('new-password')
    expect(screen.queryByText(/permiso solo de lectura/)).toBeNull()
    fireEvent.change(screen.getByLabelText('Tipo de base de datos'), { target: { value: 'sqlserver' } })
    expect(screen.getByText('En SQL Server use un usuario con permiso solo de lectura.')).toBeTruthy()
  })

  it('valida los campos obligatorios y los asocia con su error', () => {
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    const nombre = screen.getByLabelText('Nombre')
    expect(nombre.getAttribute('aria-invalid')).toBe('true')
    const idError = nombre.getAttribute('aria-describedby') ?? ''
    expect(document.getElementById(idError)?.textContent).toMatch(/nombre/)
    expect(fetchSimulado).not.toHaveBeenCalled()
  })

  it('probar muestra el resultado correcto en una región de estado', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json({ mensaje: 'Conexión correcta.' })))
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    llenar()
    fireEvent.click(screen.getByRole('button', { name: 'Probar' }))
    const texto = await screen.findByText('Conexión correcta.')
    expect(texto.closest('[role="status"]')).not.toBeNull()
  })

  it('probar con fallo muestra el error del servidor', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json({ detalle: 'No se pudo conectar con el servidor.' }, 502)))
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    llenar()
    fireEvent.click(screen.getByRole('button', { name: 'Probar' }))
    expect((await screen.findByRole('alert')).textContent).toMatch(/No se pudo conectar con el servidor/)
  })

  it('guardar envía la contraseña solo al servidor y deja el formulario vacío al reabrirlo', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json(conexion, 201)))
    const alGuardar = vi.fn()
    const { unmount } = render(<FormularioConexion alGuardar={alGuardar} alCancelar={() => {}} />)
    llenar()
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(alGuardar).toHaveBeenCalledOnce())
    const cuerpo = JSON.parse(fetchSimulado.mock.calls[0][1]?.body as string) as Record<string, unknown>
    expect(cuerpo).toMatchObject({ nombre: 'Demo', motor: 'postgresql', puerto: 5432, contrasena: 'prueba-ficticia' })
    expect((screen.getByLabelText('Contraseña') as HTMLInputElement).value).toBe('')
    unmount()
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    expect((screen.getByLabelText('Contraseña') as HTMLInputElement).value).toBe('')
    expect(screen.queryByDisplayValue('prueba-ficticia')).toBeNull()
  })

  it('cancelar vacía la contraseña', () => {
    const alCancelar = vi.fn()
    render(<FormularioConexion alGuardar={() => {}} alCancelar={alCancelar} />)
    escribir('Contraseña', 'prueba-ficticia')
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(alCancelar).toHaveBeenCalledOnce()
    expect(screen.queryByDisplayValue('prueba-ficticia')).toBeNull()
  })
})

function llenar() {
  escribir('Nombre', 'Demo')
  escribir('Base de datos', 'demo')
  escribir('Usuario', 'lector')
  escribir('Contraseña', 'prueba-ficticia')
}

describe('TablasConexion', () => {
  const tablas = [
    { esquema: 'public', nombre: 'clientes' },
    { esquema: 'public', nombre: 'ventas' },
    { esquema: 'rrhh', nombre: 'empleados' },
  ]

  async function mostrar(alAbrir = vi.fn()) {
    fetchSimulado.mockImplementation(() => Promise.resolve(json(tablas)))
    render(<TablasConexion conexion={conexion} abriendo={false} alAbrir={alAbrir} />)
    await screen.findByText('3 tablas')
    return alAbrir
  }

  it('busca por texto y avisa cuando no hay coincidencias', async () => {
    await mostrar()
    escribir('Buscar tabla', 'VEN')
    expect(screen.getAllByRole('button', { name: /ventas/ })).toHaveLength(1)
    expect(screen.queryByRole('button', { name: /clientes/ })).toBeNull()
    expect(screen.getByText('1 de 3 tablas')).toBeTruthy()
    escribir('Buscar tabla', 'zzz')
    expect(screen.getByText('Ninguna tabla coincide con la búsqueda.')).toBeTruthy()
  })

  it('abre toda la tabla sin enviar filas', async () => {
    const alAbrir = await mostrar()
    fireEvent.click(screen.getByRole('button', { name: /clientes/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Abrir' }))
    expect(alAbrir).toHaveBeenCalledWith(conexion, tablas[0], 'completa')
  })

  it('abre una parte con N filas', async () => {
    const alAbrir = await mostrar()
    fireEvent.click(screen.getByRole('button', { name: /ventas/ }))
    fireEvent.click(screen.getByLabelText(/Una parte/))
    expect((screen.getByLabelText('Cantidad de filas') as HTMLInputElement).value).toBe('1000000')
    escribir('Cantidad de filas', '250')
    fireEvent.click(screen.getByRole('button', { name: 'Abrir' }))
    expect(alAbrir).toHaveBeenCalledWith(conexion, tablas[1], 'parte', 250)
    expect(screen.getByText(/primeras filas que entrega la base/)).toBeTruthy()
  })

  it.each(['', '0', '-3', '2.5'])('no abre con N inválido (%j) y muestra el error', async (texto) => {
    const alAbrir = await mostrar()
    fireEvent.click(screen.getByRole('button', { name: /ventas/ }))
    fireEvent.click(screen.getByLabelText(/Una parte/))
    escribir('Cantidad de filas', texto)
    fireEvent.click(screen.getByRole('button', { name: 'Abrir' }))
    expect(alAbrir).not.toHaveBeenCalled()
    const campo = screen.getByLabelText('Cantidad de filas')
    expect(campo.getAttribute('aria-invalid')).toBe('true')
    expect(document.getElementById(campo.getAttribute('aria-describedby')?.split(' ')[1] ?? '')?.textContent).toBe(validarFilas(texto).error)
  })

  it('no abre mientras se está abriendo otra cosa', async () => {
    const alAbrir = vi.fn()
    fetchSimulado.mockImplementation(() => Promise.resolve(json(tablas)))
    render(<TablasConexion conexion={conexion} abriendo alAbrir={alAbrir} />)
    await screen.findByText('3 tablas')
    fireEvent.click(screen.getByRole('button', { name: /clientes/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Abrir' }))
    expect(alAbrir).not.toHaveBeenCalled()
  })

  it('muestra el error del servidor al listar', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json({ detalle: 'No se pudo conectar con el servidor.' }, 502)))
    render(<TablasConexion conexion={conexion} abriendo={false} alAbrir={() => {}} />)
    expect((await screen.findByRole('alert')).textContent).toMatch(/No se pudo conectar/)
  })
})

describe('PanelBasesDatos', () => {
  const props = { abriendo: false, abiertaConexionId: null, plegado: false, alAbrir: () => {}, alPlegar: () => {} }

  // En la aplicación, App carga la lista; aquí la carga un envoltorio igual.
  function ConLista(p: typeof props) {
    const conexiones = useCarga('conexiones', (senal) => api.conexiones(senal))
    return <PanelBasesDatos {...p} conexiones={conexiones} />
  }

  it('muestra el texto de lista vacía', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json([])))
    render(<ConLista {...props} />)
    expect(await screen.findByText(/No hay conexiones guardadas/)).toBeTruthy()
  })

  it('lista la conexión con motor legible y sin contraseña', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json([conexion])))
    render(<ConLista {...props} />)
    expect(await screen.findByText('PostgreSQL · 127.0.0.1:5432/demo')).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/contraseña guardada\.?\s*$/i)
  })

  it('borrar pide confirmación, enfoca "Cancelar" y solo borra al confirmar', async () => {
    fetchSimulado.mockImplementation((_entrada, init) => {
      if (init?.method === 'DELETE') return Promise.resolve(new Response(null, { status: 204 }))
      return Promise.resolve(json([conexion]))
    })
    render(<ConLista {...props} />)
    fireEvent.click(await screen.findByRole('button', { name: /Borrar Demo/ }))
    expect(screen.getByText(/¿Borrar la conexión «Demo»\?/)).toBeTruthy()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Cancelar' }))
    expect(fetchSimulado.mock.calls.some(([, i]) => i?.method === 'DELETE')).toBe(false)

    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByText(/¿Borrar la conexión/)).toBeNull()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: /Borrar Demo/ }))

    fireEvent.click(screen.getByRole('button', { name: /Borrar Demo/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Sí, borrar' }))
    await waitFor(() => expect(fetchSimulado.mock.calls.some(([, i]) => i?.method === 'DELETE')).toBe(true))
    expect(await screen.findByText('Se borró la conexión Demo.')).toBeTruthy()
  })
})

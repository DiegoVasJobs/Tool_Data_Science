// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { FormularioConexion } from '../../src/componentes/FormularioConexion.tsx'
import { validarFilas } from '../../src/lib/conexion.ts'
import { api } from '../../src/api/cliente.ts'
import { PanelBasesDatos } from '../../src/componentes/PanelBasesDatos.tsx'
import { useCarga } from '../../src/hooks/useCarga.ts'
import { TablasConexion } from '../../src/componentes/TablasConexion.tsx'
import App from '../../src/App.tsx'
import { AnunciosContexto } from '../../src/hooks/useAnunciar.ts'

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
  cifrado: 'verificado',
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

const NOMBRE_FILAS = 'Una parte: las primeras filas'

function escribir(etiqueta: string | RegExp, valor: string) {
  const campo = etiqueta === NOMBRE_FILAS ? screen.getByRole('textbox', { name: NOMBRE_FILAS }) : screen.getByLabelText(etiqueta)
  fireEvent.change(campo, { target: { value: valor } })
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
    const contrasena = screen.getByLabelText('Contraseña (opcional)')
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
    expect(cuerpo).toMatchObject({ nombre: 'Demo', motor: 'postgresql', puerto: 5432, cifrado: 'verificado', contrasena: 'prueba-ficticia' })
    expect((screen.getByLabelText('Contraseña (opcional)') as HTMLInputElement).value).toBe('')
    unmount()
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    expect((screen.getByLabelText('Contraseña (opcional)') as HTMLInputElement).value).toBe('')
    expect(screen.queryByDisplayValue('prueba-ficticia')).toBeNull()
  })

  it('el selector de cifrado ofrece tres opciones y envía la elegida', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json(conexion, 201)))
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    const selector = screen.getByLabelText('Cifrado de la conexión') as HTMLSelectElement
    expect([...selector.options].map((o) => o.text)).toEqual([
      'Cifrada y comprobada',
      'Cifrada sin comprobar',
      'Sin cifrar',
    ])
    expect(selector.value).toBe('verificado')
    fireEvent.change(selector, { target: { value: 'sin_verificar' } })
    llenar()
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(fetchSimulado).toHaveBeenCalledOnce())
    expect(JSON.parse(fetchSimulado.mock.calls[0][1]?.body as string)).toMatchObject({ cifrado: 'sin_verificar' })
  })

  it('en SQL Server remoto no ofrece «certificado comprobado» y envía el cifrado sin verificar', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json(conexion, 201)))
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    fireEvent.change(screen.getByLabelText('Tipo de base de datos'), { target: { value: 'sqlserver' } })
    escribir('Servidor', 'bd.empresa.cl')
    const selector = screen.getByLabelText('Cifrado de la conexión') as HTMLSelectElement
    expect([...selector.options].map((o) => o.value)).toEqual(['sin_verificar', 'sin_cifrado'])
    expect(selector.value).toBe('sin_verificar')
    expect(screen.getByText(/SQL Server no permite comprobar el certificado/)).toBeTruthy()
    llenar()
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(fetchSimulado).toHaveBeenCalledOnce())
    expect(JSON.parse(fetchSimulado.mock.calls[0][1]?.body as string)).toMatchObject({ motor: 'sqlserver', cifrado: 'sin_verificar' })
  })

  it('en SQL Server rechaza una dirección IPv6 antes de enviar', () => {
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    fireEvent.change(screen.getByLabelText('Tipo de base de datos'), { target: { value: 'sqlserver' } })
    escribir('Servidor', 'fe80::1')
    llenar()
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect(screen.getByText(/En SQL Server escriba el nombre del equipo o una dirección IPv4/)).toBeTruthy()
    expect(fetchSimulado).not.toHaveBeenCalled()
  })

  it('en este equipo muestra la nota de que el cifrado no hace falta, y no en otro servidor', () => {
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    const nota = /En este equipo los datos no pasan por la red: el cifrado no hace falta\./
    expect(screen.getByText(nota).closest('[role="status"]')).not.toBeNull()
    for (const local of ['localhost', '::1']) {
      escribir('Servidor', local)
      expect(screen.queryByText(nota)).not.toBeNull()
    }
    escribir('Servidor', 'bd.empresa.cl')
    expect(screen.queryByText(nota)).toBeNull()
    expect((screen.getByLabelText('Cifrado de la conexión') as HTMLSelectElement).disabled).toBe(false)
  })

  it('"Sin cifrar" con un servidor remoto muestra la advertencia en una región de estado; en este equipo no', () => {
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    escribir('Servidor', 'bd.empresa.cl')
    expect(screen.queryByText(/pueden viajar sin cifrar/)).toBeNull()
    fireEvent.change(screen.getByLabelText('Cifrado de la conexión'), { target: { value: 'sin_cifrado' } })
    const aviso = screen.getByText(/La contraseña y los datos pueden viajar sin cifrar\./)
    expect(aviso.closest('[role="status"]')).not.toBeNull()
    // En este equipo no se contradice con la nota de que el cifrado no hace falta.
    escribir('Servidor', '127.0.0.1')
    expect(screen.queryByText(/pueden viajar sin cifrar/)).toBeNull()
  })

  it('valida el servidor: sin espacios, comas ni barras', () => {
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    llenar()
    escribir('Servidor', 'bd/ventas, uno')
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    const campo = screen.getByLabelText('Servidor')
    expect(campo.getAttribute('aria-invalid')).toBe('true')
    expect(document.getElementById(campo.getAttribute('aria-describedby') ?? '')?.textContent).toBe(
      'Escriba solo el nombre del equipo o su dirección, sin espacios, comas ni barras.',
    )
    expect(fetchSimulado).not.toHaveBeenCalled()
  })

  it('probar muestra el aviso del servidor como advertencia de estado, no como error', async () => {
    fetchSimulado.mockImplementation(() =>
      Promise.resolve(json({ mensaje: 'Conexión correcta.', aviso: 'Este usuario puede modificar la base.' })),
    )
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    llenar()
    fireEvent.click(screen.getByRole('button', { name: 'Probar' }))
    const aviso = await screen.findByText(/Este usuario puede modificar la base\./)
    expect(aviso.closest('[role="status"]')).not.toBeNull()
    expect(screen.getByText('Conexión correcta.')).toBeTruthy()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('el resultado de la última prueba se borra al editar un campo', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json({ detalle: 'No se pudo conectar.' }, 502)))
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    llenar()
    fireEvent.click(screen.getByRole('button', { name: 'Probar' }))
    await screen.findByText(/No se pudo conectar/)
    escribir('Usuario', 'otro')
    expect(screen.queryByText(/No se pudo conectar/)).toBeNull()
  })

  it('«recomendada» solo con un servidor remoto, y SQL Server sin cifrar no se contradice', () => {
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    const selector = () => screen.getByLabelText('Cifrado de la conexión') as HTMLSelectElement
    expect(selector().options[0].text).toBe('Cifrada y comprobada')
    escribir('Servidor', 'bd.empresa.cl')
    expect(selector().options[0].text).toBe('Cifrada y comprobada (recomendada)')
    fireEvent.change(screen.getByLabelText('Tipo de base de datos'), { target: { value: 'sqlserver' } })
    fireEvent.change(selector(), { target: { value: 'sin_cifrado' } })
    expect(screen.queryByText(/la conexión se cifra sin comprobarlo/)).toBeNull()
    expect(screen.getByText(/pueden viajar sin cifrar/)).toBeTruthy()
  })

  it('indica los campos obligatorios y que la contraseña es opcional', () => {
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    expect(screen.getByText('Todos los campos son obligatorios, menos la contraseña.')).toBeTruthy()
    for (const e of ['Nombre', 'Servidor', 'Puerto', 'Base de datos', 'Usuario'])
      expect(screen.getByLabelText(e).getAttribute('aria-required')).toBe('true')
    expect(screen.getByLabelText('Contraseña (opcional)').getAttribute('aria-required')).toBeNull()
  })

  it('el puerto tiene su ayuda asociada', () => {
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    const ayuda = document.getElementById(screen.getByLabelText('Puerto').getAttribute('aria-describedby') ?? '')
    expect(ayuda?.textContent).toBe('Si no lo sabe, deje el número que aparece.')
  })

  it('al editar un campo con error se borra su error y su aria-invalid', () => {
    render(<FormularioConexion alGuardar={() => {}} alCancelar={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    const nombre = screen.getByLabelText('Nombre')
    const usuario = screen.getByLabelText('Usuario')
    expect(nombre.getAttribute('aria-invalid')).toBe('true')
    escribir('Nombre', 'D')
    expect(nombre.getAttribute('aria-invalid')).toBe('false')
    expect(nombre.getAttribute('aria-describedby')).toBeNull()
    expect(screen.queryByText(/Escriba un nombre/)).toBeNull()
    // Los demás errores siguen hasta que se editen.
    expect(usuario.getAttribute('aria-invalid')).toBe('true')
  })

  it('cancelar vacía la contraseña', () => {
    const alCancelar = vi.fn()
    render(<FormularioConexion alGuardar={() => {}} alCancelar={alCancelar} />)
    escribir('Contraseña (opcional)', 'prueba-ficticia')
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(alCancelar).toHaveBeenCalledOnce()
    expect(screen.queryByDisplayValue('prueba-ficticia')).toBeNull()
  })
})

function llenar() {
  escribir('Nombre', 'Demo')
  escribir('Base de datos', 'demo')
  escribir('Usuario', 'lector')
  escribir('Contraseña (opcional)', 'prueba-ficticia')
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

  it('«Elegir otra tabla» lleva el foco a la búsqueda', async () => {
    await mostrar()
    fireEvent.click(screen.getByRole('button', { name: /ventas/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Elegir otra tabla' }))
    expect(document.activeElement).toBe(screen.getByLabelText('Buscar tabla'))
  })

  it('busca por texto y avisa cuando no hay coincidencias', async () => {
    await mostrar()
    escribir('Buscar tabla', 'VEN')
    expect(screen.getAllByRole('button', { name: /ventas/ })).toHaveLength(1)
    expect(screen.queryByRole('button', { name: /clientes/ })).toBeNull()
    expect(await screen.findByText('1 de 3 tablas')).toBeTruthy()
    escribir('Buscar tabla', 'zzz')
    expect(await screen.findByText(/Ninguna tabla coincide con la búsqueda\./)).toBeTruthy()
  })

  it('el conteo es una región de estado siempre presente y no se actualiza en cada tecla', async () => {
    await mostrar()
    const conteo = screen.getByText('3 tablas')
    expect(conteo.getAttribute('role')).toBe('status')
    escribir('Buscar tabla', 'v')
    escribir('Buscar tabla', 've')
    escribir('Buscar tabla', 'zzz')
    // Sin esperar, el texto anunciado no cambió.
    expect(conteo.textContent).toBe('3 tablas')
    await waitFor(() => expect(conteo.textContent).toMatch(/^0 de 3 tablas\. Ninguna tabla coincide con la búsqueda\.$/))
    // Con cero coincidencias la región sigue en el árbol.
    expect(conteo.isConnected).toBe(true)
    expect(conteo.getAttribute('role')).toBe('status')
  })

  it('al elegir una tabla el foco pasa a las opciones de carga, sin un anuncio aparte que lo repita', async () => {
    const anunciar = vi.fn()
    fetchSimulado.mockImplementation(() => Promise.resolve(json(tablas)))
    render(
      <AnunciosContexto.Provider value={anunciar}>
        <TablasConexion conexion={conexion} abriendo={false} alAbrir={() => {}} />
      </AnunciosContexto.Provider>,
    )
    await screen.findByText('3 tablas')
    fireEvent.click(screen.getByRole('button', { name: /ventas/ }))
    const leyenda = screen.getByText('Qué cargar de public.ventas')
    expect(document.activeElement).toBe(leyenda)
    expect(leyenda.getAttribute('tabindex')).toBe('-1')
    // El foco en la leyenda ya dice qué tabla se eligió: un anuncio más se oiría dos veces.
    expect(anunciar).not.toHaveBeenCalled()
  })

  it('la tabla elegida se indica con aria-pressed y una marca, sin texto "(elegida)"', async () => {
    await mostrar()
    const boton = screen.getByRole('button', { name: /ventas/ })
    expect(boton.getAttribute('aria-pressed')).toBe('false')
    fireEvent.click(boton)
    expect(boton.getAttribute('aria-pressed')).toBe('true')
    expect(boton.querySelector('[aria-hidden="true"]')?.textContent).toBe('✓')
    expect(boton.textContent).not.toMatch(/elegida/)
    expect(boton.getAttribute('aria-label')).toBeNull()
  })

  it('enfocar el campo de filas no cambia el modo; escribir sí', async () => {
    await mostrar()
    fireEvent.click(screen.getByRole('button', { name: /ventas/ }))
    const campo = screen.getByRole('textbox', { name: 'Una parte: las primeras filas' })
    const completa = screen.getByRole('radio', { name: 'Toda la tabla' }) as HTMLInputElement
    const parte = screen.getByRole('radio', { name: /Una parte/ }) as HTMLInputElement
    fireEvent.focus(campo)
    expect(completa.checked).toBe(true)
    fireEvent.change(campo, { target: { value: '50' } })
    expect(parte.checked).toBe(true)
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
    fireEvent.click(screen.getByRole('radio', { name: /Una parte/ }))
    expect((screen.getByRole('textbox', { name: 'Una parte: las primeras filas' }) as HTMLInputElement).value).toBe('1000000')
    escribir(NOMBRE_FILAS, '250')
    fireEvent.click(screen.getByRole('button', { name: 'Abrir' }))
    expect(alAbrir).toHaveBeenCalledWith(conexion, tablas[1], 'parte', 250)
    expect(screen.getByText(/primeras filas que entrega la base/)).toBeTruthy()
  })

  it.each(['', '0', '-3', '2.5'])('no abre con N inválido (%j) y muestra el error', async (texto) => {
    const alAbrir = await mostrar()
    fireEvent.click(screen.getByRole('button', { name: /ventas/ }))
    fireEvent.click(screen.getByRole('radio', { name: /Una parte/ }))
    escribir(NOMBRE_FILAS, texto)
    fireEvent.click(screen.getByRole('button', { name: 'Abrir' }))
    expect(alAbrir).not.toHaveBeenCalled()
    const campo = screen.getByRole('textbox', { name: NOMBRE_FILAS })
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
    expect(await screen.findByText('PostgreSQL · 127.0.0.1:5432/demo · cifrada')).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/contraseña guardada\.?\s*$/i)
  })

  it('la región de aviso está siempre presente, aun vacía', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json([])))
    const { container } = render(<ConLista {...props} />)
    await screen.findByText(/No hay conexiones guardadas/)
    const region = container.querySelector('.aviso-panel')
    expect(region?.getAttribute('role')).toBe('status')
    expect(region?.textContent).toBe('')
  })

  it('Escape cancela la confirmación de borrado y devuelve el foco a "Borrar"', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json([conexion])))
    render(<ConLista {...props} />)
    fireEvent.click(await screen.findByRole('button', { name: /Borrar Demo/ }))
    fireEvent.keyDown(screen.getByRole('button', { name: 'Cancelar' }), { key: 'Escape' })
    expect(screen.queryByText(/¿Borrar la conexión/)).toBeNull()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: /Borrar Demo/ }))
    expect(fetchSimulado.mock.calls.some(([, i]) => i?.method === 'DELETE')).toBe(false)
  })

  it('al borrar con el formulario abierto el foco va al encabezado del formulario', async () => {
    fetchSimulado.mockImplementation((_entrada, init) => {
      if (init?.method === 'DELETE') return Promise.resolve(new Response(null, { status: 204 }))
      return Promise.resolve(json([conexion]))
    })
    render(<ConLista {...props} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Nueva conexión' }))
    fireEvent.click(screen.getByRole('button', { name: /Borrar Demo/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Sí, borrar' }))
    await screen.findByText('Se borró la conexión Demo.')
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Nueva conexión' })))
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

describe('App: plegado de los paneles en celular', () => {
  it('cada botón pliega solo su panel', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(json([])))
    render(<App />)
    const ocultarLista = await screen.findByRole('button', { name: 'Ocultar lista' })
    const ocultarBases = await screen.findByRole('button', { name: 'Ocultar bases' })
    fireEvent.click(ocultarLista)
    expect(screen.getByRole('button', { name: 'Mostrar lista' }).getAttribute('aria-expanded')).toBe('false')
    expect(screen.getByRole('button', { name: 'Ocultar bases' }).getAttribute('aria-expanded')).toBe('true')
    fireEvent.click(ocultarBases)
    expect(screen.getByRole('button', { name: 'Mostrar bases' }).getAttribute('aria-expanded')).toBe('false')
    fireEvent.click(screen.getByRole('button', { name: 'Mostrar lista' }))
    expect(screen.getByRole('button', { name: 'Ocultar lista' }).getAttribute('aria-expanded')).toBe('true')
    expect(screen.getByRole('button', { name: 'Mostrar bases' }).getAttribute('aria-expanded')).toBe('false')
  })
})

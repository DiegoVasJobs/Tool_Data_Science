// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../src/api/cliente.ts'
import type { Sesion } from '../../src/api/tipos.ts'
import App from '../../src/App.tsx'
import { GuardarSesion } from '../../src/componentes/GuardarSesion.tsx'
import { PanelSesiones } from '../../src/componentes/PanelSesiones.tsx'
import { useCarga } from '../../src/hooks/useCarga.ts'

const json = (cuerpo: unknown, estado = 200) =>
  new Response(JSON.stringify(cuerpo), { status: estado, headers: { 'Content-Type': 'application/json' } })

const sesion: Sesion = {
  id: 's1',
  nombre: 'Ventas de prueba',
  creada: '2026-12-20T10:00:00',
  actualizada: '2026-12-22T15:30:00',
  origen: 'ventas.csv',
  pasos: 3,
  consultas_sql: 0,
  importada: false,
}
const importada: Sesion = { ...sesion, importada: true }

interface Llamada {
  metodo: string
  url: string
  cuerpo: unknown
}

const llamadas: Llamada[] = []
const fetchSimulado = vi.fn<typeof fetch>()

/** Responde según método y ruta; `rutas` tiene prioridad sobre la lista (`/api/sesiones` GET). */
function simular(lista: Sesion[] | Response, rutas: Record<string, () => Response> = {}) {
  fetchSimulado.mockImplementation((entrada, init) => {
    const url = String(entrada)
    const metodo = init?.method ?? 'GET'
    llamadas.push({ metodo, url, cuerpo: init?.body ? JSON.parse(String(init.body)) : undefined })
    const propia = rutas[`${metodo} ${url}`]
    if (propia) return Promise.resolve(propia())
    if (metodo === 'GET' && url === '/api/sesiones') return Promise.resolve(lista instanceof Response ? lista : json(lista))
    return Promise.resolve(json({ detalle: 'No existe.' }, 404))
  })
}

beforeEach(() => {
  vi.stubGlobal('fetch', fetchSimulado)
})
afterEach(() => {
  cleanup()
  fetchSimulado.mockReset()
  llamadas.length = 0
  vi.unstubAllGlobals()
})

const props = { abriendo: false, plegado: false, alAbrir: () => {}, alPlegar: () => {} }

function ConLista(p: Partial<typeof props>) {
  const sesiones = useCarga('sesiones', (senal) => api.sesiones(senal))
  return <PanelSesiones {...props} {...p} sesiones={sesiones} />
}

const hizo = (metodo: string, url: string) => llamadas.filter((l) => l.metodo === metodo && l.url === url)

describe('PanelSesiones', () => {
  it('lista cada sesión con nombre, origen, pasos y fecha', async () => {
    simular([sesion])
    render(<ConLista />)
    expect(await screen.findByText('Ventas de prueba', { selector: 'p' })).toBeTruthy()
    const meta = screen.getByText(/ventas\.csv · 3 pasos · /)
    expect(meta.textContent).toMatch(/2026/)
  })

  it('muestra el texto de lista vacía', async () => {
    simular([])
    render(<ConLista />)
    expect(await screen.findByText(/No hay sesiones guardadas/)).toBeTruthy()
  })

  it('un error del servidor se ve con su frase y se puede reintentar', async () => {
    simular(json({ detalle: 'No se pudo leer la carpeta de sesiones.' }, 500))
    render(<ConLista />)
    const alerta = await screen.findByRole('alert')
    expect(alerta.textContent).toContain('No se pudo leer la carpeta de sesiones.')
    expect(screen.getByRole('button', { name: 'Intentar de nuevo' })).toBeTruthy()
  })

  it('Abrir avisa a quien lo usa con la sesión elegida', async () => {
    simular([sesion])
    const alAbrir = vi.fn()
    render(<ConLista alAbrir={alAbrir} />)
    fireEvent.click(await screen.findByRole('button', { name: /Abrir Ventas de prueba/ }))
    expect(alAbrir).toHaveBeenCalledWith(sesion)
  })

  it('con algo abriéndose, Abrir no hace nada y explica el motivo', async () => {
    simular([sesion])
    const alAbrir = vi.fn()
    render(<ConLista abriendo alAbrir={alAbrir} />)
    const boton = await screen.findByRole('button', { name: /Abrir Ventas de prueba/ })
    expect(boton.getAttribute('aria-disabled')).toBe('true')
    fireEvent.click(boton)
    expect(alAbrir).not.toHaveBeenCalled()
    const motivo = document.getElementById(boton.getAttribute('aria-describedby') ?? '')
    expect(motivo?.textContent).toMatch(/se está abriendo/)
  })

  it('renombrar: el foco pasa al campo, valida el nombre vacío, guarda y devuelve el foco al botón', async () => {
    simular([sesion], { 'PATCH /api/sesiones/s1': () => json({ ...sesion, nombre: 'Ventas nuevas' }) })
    render(<ConLista />)
    fireEvent.click(await screen.findByRole('button', { name: /Renombrar Ventas de prueba/ }))
    const campo = screen.getByLabelText('Nuevo nombre') as HTMLInputElement
    expect(document.activeElement).toBe(campo)
    expect(campo.value).toBe('Ventas de prueba')

    fireEvent.change(campo, { target: { value: '   ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar nombre' }))
    expect(campo.getAttribute('aria-invalid')).toBe('true')
    expect(hizo('PATCH', '/api/sesiones/s1')).toHaveLength(0)

    fireEvent.change(campo, { target: { value: ' Ventas nuevas ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar nombre' }))
    expect(await screen.findByText('Se renombró la sesión «Ventas nuevas».')).toBeTruthy()
    expect(hizo('PATCH', '/api/sesiones/s1')[0].cuerpo).toEqual({ nombre: 'Ventas nuevas' })
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('button', { name: /Renombrar Ventas de prueba/ })))
  })

  it('cancelar el renombrado con Escape devuelve el foco y no envía nada', async () => {
    simular([sesion])
    render(<ConLista />)
    fireEvent.click(await screen.findByRole('button', { name: /Renombrar Ventas de prueba/ }))
    fireEvent.keyDown(screen.getByLabelText('Nuevo nombre'), { key: 'Escape' })
    expect(screen.queryByLabelText('Nuevo nombre')).toBeNull()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: /Renombrar Ventas de prueba/ }))
    expect(hizo('PATCH', '/api/sesiones/s1')).toHaveLength(0)
  })

  it('borrar pide confirmación, enfoca «Cancelar» y solo borra al confirmar', async () => {
    simular([sesion], { 'DELETE /api/sesiones/s1': () => new Response(null, { status: 204 }) })
    render(<ConLista />)
    fireEvent.click(await screen.findByRole('button', { name: /Borrar Ventas de prueba/ }))
    expect(screen.getByText(/¿Borrar la sesión «Ventas de prueba»\?/)).toBeTruthy()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Cancelar' }))
    expect(hizo('DELETE', '/api/sesiones/s1')).toHaveLength(0)

    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(document.activeElement).toBe(screen.getByRole('button', { name: /Borrar Ventas de prueba/ }))

    fireEvent.click(screen.getByRole('button', { name: /Borrar Ventas de prueba/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Sí, borrar' }))
    expect(await screen.findByText('Se borró la sesión «Ventas de prueba».')).toBeTruthy()
    expect(hizo('DELETE', '/api/sesiones/s1')).toHaveLength(1)
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Importar sesión' })))
  })

  it('una sesión importada lleva la etiqueta «Importada» y pide confirmar antes de abrirse', async () => {
    simular([importada])
    const alAbrir = vi.fn()
    render(<ConLista alAbrir={alAbrir} />)
    expect(await screen.findByText('Importada', { selector: '.etiqueta' })).toBeTruthy()
    const abrir = screen.getByRole('button', { name: /Abrir Ventas de prueba/ })
    fireEvent.click(abrir)
    expect(alAbrir).not.toHaveBeenCalled()
    const grupo = screen.getByRole('group', { name: /Esta sesión viene de un archivo importado/ })
    expect(grupo.textContent).toContain('Se abrirá ventas.csv y se aplicarán 3 pasos. ¿Abrirla?')
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Cancelar' }))

    fireEvent.keyDown(screen.getByRole('button', { name: 'Cancelar' }), { key: 'Escape' })
    expect(screen.queryByRole('group')).toBeNull()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: /Abrir Ventas de prueba/ }))
    expect(alAbrir).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: /Abrir Ventas de prueba/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Sí, abrir' }))
    expect(alAbrir).toHaveBeenCalledWith(importada)
    expect(screen.queryByRole('group')).toBeNull()
  })

  it.each([
    [1, 'Incluye 1 consulta SQL escrita a mano. ¿Abrirla?'],
    [2, 'Incluye 2 consultas SQL escritas a mano. ¿Abrirla?'],
  ])('la confirmación de una sesión importada dice cuántas consultas SQL trae (%i)', async (cantidad, frase) => {
    simular([{ ...importada, consultas_sql: cantidad }])
    render(<ConLista />)
    fireEvent.click(await screen.findByRole('button', { name: /Abrir Ventas de prueba/ }))
    expect(screen.getByRole('group').textContent).toContain(`se aplicarán 3 pasos. ${frase}`)
  })

  it('una sesión no importada no tiene etiqueta ni pide confirmación', async () => {
    simular([sesion])
    render(<ConLista />)
    await screen.findByText('Ventas de prueba', { selector: 'p' })
    expect(screen.queryByText('Importada', { selector: '.etiqueta' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /Abrir Ventas de prueba/ }))
    expect(screen.queryByRole('group')).toBeNull()
  })

  it('si el servidor rechaza el nuevo nombre, lo muestra en el campo, lo marca y devuelve el foco', async () => {
    simular([sesion], { 'PATCH /api/sesiones/s1': () => json({ detalle: 'Ya existe una sesión con ese nombre.' }, 409) })
    render(<ConLista />)
    fireEvent.click(await screen.findByRole('button', { name: /Renombrar Ventas de prueba/ }))
    const campo = screen.getByLabelText('Nuevo nombre') as HTMLInputElement
    fireEvent.change(campo, { target: { value: 'Otra' } })
    campo.blur()
    fireEvent.click(screen.getByRole('button', { name: 'Guardar nombre' }))
    await waitFor(() => expect(campo.getAttribute('aria-invalid')).toBe('true'))
    const detalle = document.getElementById(campo.getAttribute('aria-describedby') ?? '')
    expect(detalle?.textContent).toContain('Ya existe una sesión con ese nombre.')
    await waitFor(() => expect(document.activeElement).toBe(campo))
    // Al escribir de nuevo, el error se quita.
    fireEvent.change(campo, { target: { value: 'Otra 2' } })
    expect(campo.getAttribute('aria-invalid')).toBeNull()
  })

  it('si el servidor no puede borrar, el error se ve dentro de esa tarjeta', async () => {
    simular([sesion], { 'DELETE /api/sesiones/s1': () => json({ detalle: 'No se pudo borrar el archivo de la sesión.' }, 500) })
    render(<ConLista />)
    fireEvent.click(await screen.findByRole('button', { name: /Borrar Ventas de prueba/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Sí, borrar' }))
    const alerta = await screen.findByRole('alert')
    expect(alerta.textContent).toContain('No se pudo borrar el archivo de la sesión.')
    expect(alerta.closest('li')).not.toBeNull()
  })

  describe('mensajes de estado', () => {
    afterEach(() => vi.restoreAllMocks())

    it('se vacían a los 8 segundos, el aviso sigue presente y el temporizador se limpia al desmontar', async () => {
      simular([sesion], { 'DELETE /api/sesiones/s1': () => new Response(null, { status: 204 }) })
      // Los temporizadores falsos dejan colgadas las esperas de la biblioteca de pruebas: se observa el de 8 s.
      const programar = vi.spyOn(globalThis, 'setTimeout')
      const limpiar = vi.spyOn(globalThis, 'clearTimeout')
      const { unmount } = render(<ConLista />)
      fireEvent.click(await screen.findByRole('button', { name: /Borrar Ventas de prueba/ }))
      fireEvent.click(screen.getByRole('button', { name: 'Sí, borrar' }))
      const estado = (await screen.findByText('Se borró la sesión «Ventas de prueba».')).closest('[role="status"]')
      expect(estado).not.toBeNull()
      const llamada = programar.mock.calls.filter((c) => c[1] === 8000).at(-1)
      expect(llamada).toBeDefined()
      act(() => (llamada?.[0] as () => void)())
      expect(estado?.textContent).toBe('')
      expect(estado?.isConnected).toBe(true)
      unmount()
      expect(limpiar).toHaveBeenCalled()
    })

    it('se vacían al empezar otra acción del panel', async () => {
      simular([sesion], { 'DELETE /api/sesiones/s1': () => new Response(null, { status: 204 }) })
      render(<ConLista />)
      fireEvent.click(await screen.findByRole('button', { name: /Borrar Ventas de prueba/ }))
      fireEvent.click(screen.getByRole('button', { name: 'Sí, borrar' }))
      await screen.findByText('Se borró la sesión «Ventas de prueba».')
      fireEvent.click(screen.getByRole('button', { name: 'Importar sesión' }))
      expect(screen.queryByText(/Se borró la sesión/)).toBeNull()
    })
  })

  it('exportar descarga el archivo con el nombre que propone el servidor', async () => {
    const crear = vi.fn(() => 'blob:prueba')
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: crear, revokeObjectURL: vi.fn() }))
    simular([sesion], {
      'GET /api/sesiones/s1/archivo': () =>
        new Response('{"formato":"tool-data-science/sesion"}', {
          headers: { 'Content-Type': 'application/json', 'Content-Disposition': 'attachment; filename="ventas.json"' },
        }),
    })
    render(<ConLista />)
    fireEvent.click(await screen.findByRole('button', { name: /Exportar Ventas de prueba/ }))
    await waitFor(() => expect(crear).toHaveBeenCalledOnce())
    expect(hizo('GET', '/api/sesiones/s1/archivo')).toHaveLength(1)
  })

  it('importar un archivo válido lo envía como JSON y avisa', async () => {
    simular([], { 'POST /api/sesiones/importar': () => json({ ...sesion, nombre: 'Importada' }, 201) })
    render(<ConLista />)
    await screen.findByText(/No hay sesiones guardadas/)
    const contenido = { formato: 'tool-data-science/sesion', version: 1, nombre: 'Importada' }
    const archivo = new File([JSON.stringify(contenido)], 'sesion.json', { type: 'application/json' })
    fireEvent.change(screen.getByLabelText('Archivo de sesión (.json)'), { target: { files: [archivo] } })
    expect(await screen.findByText('Se importó la sesión «Importada».')).toBeTruthy()
    expect(hizo('POST', '/api/sesiones/importar')[0].cuerpo).toEqual(contenido)
  })

  it('importar un archivo demasiado grande no envía nada y lo explica', async () => {
    simular([])
    render(<ConLista />)
    await screen.findByText(/No hay sesiones guardadas/)
    const grande = new File(['x'.repeat(1_000_001)], 'grande.json')
    fireEvent.change(screen.getByLabelText('Archivo de sesión (.json)'), { target: { files: [grande] } })
    expect((await screen.findByRole('alert')).textContent).toMatch(/pesa más de 1 MB/)
    expect(hizo('POST', '/api/sesiones/importar')).toHaveLength(0)
  })

  it('importar un archivo que no es JSON lo explica sin enviar', async () => {
    simular([])
    render(<ConLista />)
    await screen.findByText(/No hay sesiones guardadas/)
    const roto = new File(['esto no es json'], 'roto.json')
    fireEvent.change(screen.getByLabelText('Archivo de sesión (.json)'), { target: { files: [roto] } })
    expect((await screen.findByRole('alert')).textContent).toMatch(/No se pudo leer el archivo como una sesión/)
    expect(hizo('POST', '/api/sesiones/importar')).toHaveLength(0)
  })

  it('si el servidor rechaza el archivo importado, muestra su frase', async () => {
    simular([], { 'POST /api/sesiones/importar': () => json({ detalle: 'La versión 9 de la sesión no se conoce.' }, 400) })
    render(<ConLista />)
    await screen.findByText(/No hay sesiones guardadas/)
    fireEvent.change(screen.getByLabelText('Archivo de sesión (.json)'), { target: { files: [new File(['{}'], 'a.json')] } })
    expect((await screen.findByRole('alert')).textContent).toContain('La versión 9 de la sesión no se conoce.')
  })
})

describe('GuardarSesion', () => {
  it('pide el nombre, guarda, avisa y devuelve el foco al botón', async () => {
    simular([], { 'POST /api/sesiones': () => json(sesion, 201) })
    const alGuardar = vi.fn()
    render(<GuardarSesion nombreSugerido="ventas.csv" alGuardar={alGuardar} />)
    fireEvent.click(screen.getByRole('button', { name: 'Guardar sesión' }))
    const campo = screen.getByLabelText('Nombre de la sesión') as HTMLInputElement
    expect(document.activeElement).toBe(campo)
    expect(campo.value).toBe('ventas.csv')
    fireEvent.change(campo, { target: { value: 'Ventas de prueba' } })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect(await screen.findByText('Se guardó la sesión «Ventas de prueba».')).toBeTruthy()
    expect(hizo('POST', '/api/sesiones')[0].cuerpo).toEqual({ nombre: 'Ventas de prueba' })
    expect(alGuardar).toHaveBeenCalledOnce()
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Guardar sesión' })))
  })

  it('con el nombre vacío no envía y señala el campo', () => {
    simular([])
    render(<GuardarSesion nombreSugerido="" alGuardar={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: 'Guardar sesión' }))
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect(screen.getByLabelText('Nombre de la sesión').getAttribute('aria-invalid')).toBe('true')
    expect(screen.getByText('Escriba un nombre para la sesión.')).toBeTruthy()
    expect(hizo('POST', '/api/sesiones')).toHaveLength(0)
  })

  it('si el servidor no puede guardar, muestra su frase y deja el formulario abierto', async () => {
    simular([], { 'POST /api/sesiones': () => json({ detalle: 'No hay nada abierto para guardar.' }, 409) })
    render(<GuardarSesion nombreSugerido="a" alGuardar={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: 'Guardar sesión' }))
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect((await screen.findByRole('alert')).textContent).toContain('No hay nada abierto para guardar.')
    expect(screen.getByLabelText('Nombre de la sesión')).toBeTruthy()
  })
})

describe('App: abrir una sesión', () => {
  const info = { nombre: 'ventas.csv', tabla: null, filas: 5, columnas: [{ nombre: 'region', tipo: 'texto' }], nota: null }
  const origenArchivo = { tipo: 'archivo', archivo_id: '0/ventas.csv', tabla: null }

  function montar(abierta: Record<string, unknown>) {
    simular([sesion], {
      'GET /api/archivos': () => json([{ id: '0/ventas.csv', nombre: 'ventas.csv', carpeta: 'datos', formato: 'csv', tamano_bytes: 10 }]),
      'GET /api/conexiones': () => json([]),
      'POST /api/sesiones/s1/abrir': () => json({ info, origen: origenArchivo, ...abierta }),
      'GET /api/pasos': () => json({ origen: info, pasos: [] }),
      'GET /api/dataset/filas?desde=0&cantidad=50': () => json({ total: 5, filas: [] }),
    })
    return render(<App />)
  }

  it('sin aviso: abre el origen real y no muestra aviso', async () => {
    montar({ aplicados: 3, total: 3, aviso: null })
    fireEvent.click(await screen.findByRole('button', { name: /Abrir Ventas de prueba/ }))
    const titulo = await screen.findByRole('heading', { name: 'ventas.csv' })
    await waitFor(() => expect(document.activeElement).toBe(titulo))
    expect(screen.queryByText(/no se pudo aplicar/)).toBeNull()
    expect(screen.getByRole('button', { name: 'Guardar sesión' })).toBeTruthy()
  })

  it('con aviso: lo muestra bajo el título', async () => {
    montar({ aplicados: 2, total: 3, aviso: 'Se aplicaron 2 de 3 pasos; el paso 3 no se pudo aplicar: falta la columna monto.' })
    fireEvent.click(await screen.findByRole('button', { name: /Abrir Ventas de prueba/ }))
    const aviso = await screen.findByText(/el paso 3 no se pudo aplicar/, { selector: '.advertencia' })
    expect(aviso.textContent).toMatch(/^Aviso:/)
  })
})

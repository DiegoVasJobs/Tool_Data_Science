// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../src/api/cliente.ts'
import type { Columna, InfoPaso, Viaje } from '../../src/api/tipos.ts'
import { PALETA_CLARA } from '../../src/lib/paleta.ts'
import { armarPaso, borradorInicial, convertirValor, operadoresFiltro } from '../../src/lib/pasos.ts'
import {
  cambioDeFilas,
  construirDiagrama,
  datosSankey,
  descartadas,
  encabezadoPaso,
  etiquetaCorta,
  filasFlujo,
  formaDelPaso,
  opcionesSankey,
} from '../../src/lib/viaje.ts'

const columnas: Columna[] = [
  { nombre: 'region', tipo: 'texto' },
  { nombre: 'monto', tipo: 'decimal' },
  { nombre: 'unidades', tipo: 'entero' },
  { nombre: 'dia', tipo: 'fecha' },
  { nombre: 'activo', tipo: 'booleano' },
]

function paso(indice: number, antes: number, despues: number, descripcion: string, cols: Columna[] = columnas): InfoPaso {
  return {
    indice,
    paso: { tipo: 'filtrar', columna: 'monto', operador: 'mayor', valor: 100 },
    descripcion,
    filas_antes: antes,
    filas_despues: despues,
    columnas: cols,
    columnas_agregadas: [],
    columnas_quitadas: [],
    nota: null,
  }
}

const viaje: Viaje = {
  origen: { nombre: 'ventas.csv', tabla: null, filas: 1000, columnas, nota: null },
  pasos: [paso(1, 1000, 850, 'Filtrar: monto mayor que 100'), paso(2, 850, 850, 'Renombrar region a zona'), paso(3, 850, 4, 'Agrupar por zona')],
}

describe('diagrama del viaje', () => {
  it('crea un nodo por paso más el origen, en vertical, unidos en secuencia', () => {
    const { nodos, arcos } = construirDiagrama(viaje, 3)
    expect(nodos.map((n) => n.id)).toEqual(['paso-0', 'paso-1', 'paso-2', 'paso-3'])
    expect(nodos.map((n) => n.position.x)).toEqual([0, 0, 0, 0])
    expect(nodos[1].position.y).toBeGreaterThan(nodos[0].position.y)
    expect(arcos.map((a) => [a.source, a.target])).toEqual([
      ['paso-0', 'paso-1'],
      ['paso-1', 'paso-2'],
      ['paso-2', 'paso-3'],
    ])
  })

  it('el nodo del origen dice nombre, filas y columnas; el de un paso, filas y descartadas', () => {
    const { nodos } = construirDiagrama(viaje, 0)
    expect(nodos[0].data.titulo).toBe('Origen')
    expect(nodos[0].data.detalle).toBe('ventas.csv · 1000 filas · 5 columnas')
    expect(nodos[1].data.titulo).toBe('Paso 1: Filtrar: monto mayor que 100')
    expect(nodos[1].data.descartadas).toBe('150 filas descartadas')
    expect(nodos[2].data.descartadas).toBeNull()
  })

  it('marca solo el paso elegido', () => {
    const { nodos } = construirDiagrama(viaje, 2)
    expect(nodos.map((n) => n.data.elegido)).toEqual([false, false, true, false])
  })

  it('sin pasos solo está el origen y no hay aristas', () => {
    const { nodos, arcos } = construirDiagrama({ ...viaje, pasos: [] }, 0)
    expect(nodos).toHaveLength(1)
    expect(arcos).toHaveLength(0)
  })
})

describe('textos del paso mostrado', () => {
  it('el encabezado dice "Origen" o "Paso N de M: descripción"', () => {
    expect(encabezadoPaso(viaje, 0)).toBe('Origen')
    expect(encabezadoPaso(viaje, 2)).toBe('Paso 2 de 3: Renombrar region a zona')
    expect(encabezadoPaso(null, 2)).toBe('Origen')
  })

  it('filas y columnas del paso: las del origen en 0 y las del paso después', () => {
    const info = viaje.origen
    expect(formaDelPaso(viaje, info, 0)).toEqual({ filas: 1000, columnas })
    const reducidas = [columnas[0]]
    const otro: Viaje = { ...viaje, pasos: [paso(1, 1000, 3, 'Agrupar', reducidas)] }
    expect(formaDelPaso(otro, info, 1)).toEqual({ filas: 3, columnas: reducidas })
    expect(formaDelPaso(null, info, 1)).toEqual({ filas: 1000, columnas })
  })

  it('las filas descartadas nunca son negativas (unir puede sumar filas)', () => {
    expect(descartadas(paso(1, 10, 25, 'Unir'))).toBe(0)
    expect(descartadas(paso(1, 10, 4, 'Filtrar'))).toBe(6)
  })
})

describe('flujo de filas (Sankey)', () => {
  it('conecta cada etapa con la siguiente y las filas descartadas con su propio nodo', () => {
    const d = datosSankey(viaje)
    expect(d.nodos).toEqual([
      'Origen',
      'Paso 1: Filtrar: monto mayor que 100',
      'Descartadas en el paso 1',
      'Paso 2: Renombrar region a zona',
      'Paso 3: Agrupar por zona',
      'Descartadas en el paso 3',
    ])
    expect(d.enlaces).toEqual([
      { source: 'Origen', target: 'Paso 1: Filtrar: monto mayor que 100', value: 850 },
      { source: 'Origen', target: 'Descartadas en el paso 1', value: 150 },
      { source: 'Paso 1: Filtrar: monto mayor que 100', target: 'Paso 2: Renombrar region a zona', value: 850 },
      { source: 'Paso 2: Renombrar region a zona', target: 'Paso 3: Agrupar por zona', value: 4 },
      { source: 'Paso 2: Renombrar region a zona', target: 'Descartadas en el paso 3', value: 846 },
    ])
  })

  it('un paso que deja 0 filas no genera un enlace de valor 0', () => {
    const d = datosSankey({ ...viaje, pasos: [paso(1, 10, 0, 'Filtrar')] })
    expect(d.enlaces).toEqual([{ source: 'Origen', target: 'Descartadas en el paso 1', value: 10 }])
  })

  it('la tabla alternativa tiene una fila por paso', () => {
    expect(filasFlujo(viaje).map((f) => [f.antes, f.conservadas, f.descartadas])).toEqual([
      [1000, 850, 150],
      [850, 850, 0],
      [850, 4, 846],
    ])
  })

  it('las opciones usan la paleta, sin leyenda y con tooltip de texto', () => {
    const o = opcionesSankey(datosSankey(viaje), PALETA_CLARA, false) as {
      tooltip: { renderMode: string }
      series: { orient: string; data: { name: string; itemStyle: { color: string } }[] }[]
    }
    expect(o.tooltip.renderMode).toBe('richText')
    expect(o.series[0].orient).toBe('horizontal')
    expect(etiquetaCorta('Paso 2: Filtrar: total mayor que 2')).toBe('Paso 2')
    expect(etiquetaCorta('Descartadas en el paso 3')).toBe('Descartadas 3')
    expect(etiquetaCorta('Origen')).toBe('Origen')
    const colores = Object.fromEntries(o.series[0].data.map((n) => [n.name, n.itemStyle.color]))
    expect(colores['Origen']).toBe(PALETA_CLARA.serie)
    expect(colores['Descartadas en el paso 1']).toBe(PALETA_CLARA.base)
    const estrecho = opcionesSankey(datosSankey(viaje), PALETA_CLARA, true) as { series: { right: number; label: { formatter: (p: { name: string }) => string } }[] }
    expect(estrecho.series[0].right).toBeLessThan(160)
    expect(estrecho.series[0].label.formatter({ name: 'Paso 1: Filtrar' })).toBe('Paso 1')
  })
})

describe('formulario de pasos: cuerpo y validación', () => {
  const base = () => borradorInicial(columnas)

  it('filtrar con número convierte el valor según la columna', () => {
    const r = armarPaso({ ...base(), columna: 'monto', operador: 'mayor', valor: '100,5' }, columnas)
    expect(r).toEqual({ paso: { tipo: 'filtrar', columna: 'monto', operador: 'mayor', valor: 100.5 } })
  })

  it('filtrar texto con "contiene" envía el texto tal cual, aunque la columna sea numérica', () => {
    expect(armarPaso({ ...base(), columna: 'region', operador: 'contiene', valor: ' Nor ' }, columnas)).toEqual({
      paso: { tipo: 'filtrar', columna: 'region', operador: 'contiene', valor: ' Nor ' },
    })
  })

  it('filtrar vacío no lleva valor', () => {
    expect(armarPaso({ ...base(), columna: 'region', operador: 'vacio' }, columnas)).toEqual({
      paso: { tipo: 'filtrar', columna: 'region', operador: 'vacio' },
    })
  })

  it('filtrar sin valor o con un valor que no es del tipo explica cómo corregirlo', () => {
    const sin = armarPaso({ ...base(), columna: 'monto', valor: '' }, columnas)
    expect(sin).toEqual({ error: { campo: 'paso-valor', mensaje: 'Escriba el valor con el que comparar.' } })
    const malo = armarPaso({ ...base(), columna: 'monto', valor: 'abc' }, columnas)
    expect('error' in malo && malo.error.mensaje).toBe('El valor no es válido. Escriba un número, con coma o punto para los decimales.')
    const fecha = armarPaso({ ...base(), columna: 'dia', valor: '2025-02-30' }, columnas)
    expect('error' in fecha).toBe(true)
    expect(armarPaso({ ...base(), columna: 'dia', valor: '2025-02-28' }, columnas)).toMatchObject({ paso: { valor: '2025-02-28' } })
  })

  it('convertirValor valida enteros, booleanos y fechas', () => {
    expect(convertirValor('3', 'entero')).toBe(3)
    expect(convertirValor('3,5', 'entero')).toBeNull()
    expect(convertirValor('Sí', 'booleano')).toBe(true)
    expect(convertirValor('falso', 'booleano')).toBe(false)
    expect(convertirValor('tal vez', 'booleano')).toBeNull()
    expect(convertirValor('Infinity', 'decimal')).toBeNull()
  })

  it('los operadores de comparación no se ofrecen en texto ni en booleanos', () => {
    expect(operadoresFiltro('texto')).not.toContain('mayor')
    expect(operadoresFiltro('texto')).toContain('contiene')
    expect(operadoresFiltro('booleano')).toEqual(['igual', 'distinto', 'vacio', 'no_vacio'])
    expect(operadoresFiltro('entero')).not.toContain('contiene')
  })

  it('cambiar tipo y renombrar', () => {
    expect(armarPaso({ ...base(), tipo: 'cambiar_tipo', columna: 'unidades', nuevoTipo: 'texto' }, columnas)).toEqual({
      paso: { tipo: 'cambiar_tipo', columna: 'unidades', nuevo_tipo: 'texto' },
    })
    expect(armarPaso({ ...base(), tipo: 'renombrar', columna: 'region', nuevoNombre: ' zona ' }, columnas)).toEqual({
      paso: { tipo: 'renombrar', columna: 'region', nuevo_nombre: 'zona' },
    })
    expect(armarPaso({ ...base(), tipo: 'renombrar', columna: 'region', nuevoNombre: '' }, columnas)).toMatchObject({ error: { campo: 'paso-nuevo-nombre' } })
    expect(armarPaso({ ...base(), tipo: 'renombrar', columna: 'region', nuevoNombre: 'monto' }, columnas)).toMatchObject({
      error: { mensaje: 'Ya existe una columna con ese nombre. Elija otro.' },
    })
  })

  it('limpiar vacíos: quitar filas (todas las columnas) o rellenar con un valor del tipo', () => {
    expect(armarPaso({ ...base(), tipo: 'limpiar_nulos', accion: 'eliminar_filas' }, columnas)).toEqual({
      paso: { tipo: 'limpiar_nulos', columnas: [], accion: 'eliminar_filas' },
    })
    expect(armarPaso({ ...base(), tipo: 'limpiar_nulos', accion: 'rellenar', columnasNulos: ['monto', 'unidades'], valor: '0' }, columnas)).toEqual({
      paso: { tipo: 'limpiar_nulos', columnas: ['monto', 'unidades'], accion: 'rellenar', valor: 0 },
    })
    expect(armarPaso({ ...base(), tipo: 'limpiar_nulos', accion: 'rellenar', columnasNulos: ['region'], valor: 'sin dato' }, columnas)).toMatchObject({
      paso: { valor: 'sin dato' },
    })
    expect(armarPaso({ ...base(), tipo: 'limpiar_nulos', accion: 'rellenar', columnasNulos: ['monto'], valor: 'x' }, columnas)).toMatchObject({
      error: { campo: 'paso-valor' },
    })
  })

  it('columna calculada con otra columna o con un número, sin dividir entre cero', () => {
    const calc = { ...base(), tipo: 'columna_calculada' as const, nombre: 'total', izquierda: 'monto', operadorCalculo: 'multiplicacion' as const }
    expect(armarPaso({ ...calc, derechaModo: 'columna', derechaColumna: 'unidades' }, columnas)).toEqual({
      paso: { tipo: 'columna_calculada', nombre: 'total', izquierda: 'monto', operador: 'multiplicacion', derecha_columna: 'unidades' },
    })
    expect(armarPaso({ ...calc, derechaModo: 'numero', derechaNumero: '1,19' }, columnas)).toEqual({
      paso: { tipo: 'columna_calculada', nombre: 'total', izquierda: 'monto', operador: 'multiplicacion', derecha_numero: 1.19 },
    })
    expect(armarPaso({ ...calc, operadorCalculo: 'division', derechaModo: 'numero', derechaNumero: '0' }, columnas)).toMatchObject({
      error: { mensaje: 'No se puede dividir entre cero.' },
    })
    expect(armarPaso({ ...calc, nombre: 'monto', derechaModo: 'numero', derechaNumero: '2' }, columnas)).toMatchObject({ error: { campo: 'paso-nombre' } })
    expect(armarPaso({ ...calc, derechaModo: 'numero', derechaNumero: '' }, columnas)).toMatchObject({ error: { campo: 'paso-derecha-numero' } })
  })

  it('agrupar: el conteo no lleva columna y los demás cálculos la exigen', () => {
    const agrupar = { ...base(), tipo: 'agrupar' as const, por: ['region'] }
    expect(
      armarPaso({ ...agrupar, agregaciones: [{ funcion: 'conteo', columna: '' }, { funcion: 'suma', columna: 'monto' }] }, columnas),
    ).toEqual({
      paso: { tipo: 'agrupar', por: ['region'], agregaciones: [{ funcion: 'conteo' }, { funcion: 'suma', columna: 'monto' }] },
    })
    expect(armarPaso({ ...agrupar, agregaciones: [{ funcion: 'promedio', columna: '' }] }, columnas)).toMatchObject({
      error: { campo: 'paso-agregacion-columna-0' },
    })
    expect(armarPaso({ ...agrupar, agregaciones: [] }, columnas)).toMatchObject({ error: { campo: 'paso-agregacion-0' } })
  })

  it('unir: archivo, hoja opcional, columnas y tipo de unión', () => {
    const unir = { ...base(), tipo: 'unir' as const, columnaIzquierda: 'region', columnaDerecha: ' zona ', archivoId: '0/zonas.xlsx' }
    expect(armarPaso({ ...unir, tabla: 'Hoja1', tipoUnion: 'izquierda' }, columnas)).toEqual({
      paso: {
        tipo: 'unir',
        archivo_id: '0/zonas.xlsx',
        tabla: 'Hoja1',
        columna_izquierda: 'region',
        columna_derecha: 'zona',
        tipo_union: 'izquierda',
      },
    })
    const sinHoja = armarPaso(unir, columnas)
    expect('paso' in sinHoja && 'tabla' in sinHoja.paso).toBe(false)
    expect(armarPaso({ ...unir, archivoId: '' }, columnas)).toMatchObject({ error: { campo: 'paso-archivo' } })
    expect(armarPaso({ ...unir, columnaDerecha: '  ' }, columnas)).toMatchObject({ error: { campo: 'paso-columna-derecha' } })
  })
})

describe('api de los pasos', () => {
  const fetchSimulado = vi.fn<typeof fetch>()
  const respuesta = () => new Response(JSON.stringify(viaje), { status: 200, headers: { 'Content-Type': 'application/json' } })
  beforeEach(() => {
    document.head.innerHTML = '<meta name="tds-token" content="t">'
    vi.stubGlobal('fetch', fetchSimulado)
    fetchSimulado.mockImplementation(() => Promise.resolve(respuesta()))
  })
  afterEach(() => {
    fetchSimulado.mockReset()
    vi.unstubAllGlobals()
  })

  it('GET del viaje', async () => {
    expect(await api.viaje()).toEqual(viaje)
    const [url, init] = fetchSimulado.mock.calls[0]
    expect(url).toBe('/api/pasos')
    expect(init?.method).toBeUndefined()
  })

  it('POST con el paso como JSON', async () => {
    await api.agregarPaso({ tipo: 'renombrar', columna: 'a', nuevo_nombre: 'b' })
    const [url, init] = fetchSimulado.mock.calls[0]
    expect(url).toBe('/api/pasos')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({ tipo: 'renombrar', columna: 'a', nuevo_nombre: 'b' })
    expect((init?.headers as Record<string, string>)['Content-Type']).toBe('application/json')
  })

  it('DELETE del último paso y de todos, que devuelven el viaje', async () => {
    expect(await api.deshacerPaso()).toEqual(viaje)
    expect(await api.quitarPasos()).toEqual(viaje)
    expect(fetchSimulado.mock.calls[0][0]).toBe('/api/pasos/ultimo')
    expect(fetchSimulado.mock.calls[0][1]?.method).toBe('DELETE')
    expect(fetchSimulado.mock.calls[1][0]).toBe('/api/pasos')
    expect(fetchSimulado.mock.calls[1][1]?.method).toBe('DELETE')
  })

  it('filas, perfil y gráfico envían el paso; sin paso no lo envían', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(new Response('{}', { status: 200 })))
    await api.filas({ desde: 0, cantidad: 10, paso: 0 })
    await api.perfil(2)
    await api.perfil()
    await api.grafico({ tipo: 'histograma', x: 'monto', paso: 1 })
    expect(fetchSimulado.mock.calls.map((c) => c[0])).toEqual([
      '/api/dataset/filas?desde=0&cantidad=10&paso=0',
      '/api/dataset/perfil?paso=2',
      '/api/dataset/perfil',
      '/api/dataset/grafico?tipo=histograma&x=monto&paso=1',
    ])
  })
})

describe('agrupar combina filas, no las descarta', () => {
  const agrupar: InfoPaso = {
    ...paso(1, 10, 2, 'Agrupar por region'),
    paso: { tipo: 'agrupar', por: ['region'], agregaciones: [{ funcion: 'conteo', columna: null }] },
  }
  const filtro = paso(2, 2, 1, 'Filtrar: conteo mayor que 3')

  it('el texto dice cuántas filas se combinaron en cuántos grupos', () => {
    expect(descartadas(agrupar)).toBe(0)
    expect(cambioDeFilas(agrupar)).toBe('10 filas combinadas en 2 grupos')
    expect(cambioDeFilas(filtro)).toBe('1 fila descartada')
    expect(cambioDeFilas(paso(1, 5, 5, 'Renombrar'))).toBeNull()
  })

  it('el Sankey no crea un nodo de descartadas para la agrupación', () => {
    const v: Viaje = { ...viaje, pasos: [agrupar, filtro] }
    const { nodos, enlaces } = datosSankey(v)
    expect(nodos.some((n) => n === 'Descartadas en el paso 1')).toBe(false)
    expect(enlaces.find((e) => e.target === 'Paso 1: Agrupar por region')?.value).toBe(10)
    expect(nodos).toContain('Descartadas en el paso 2')
  })
})

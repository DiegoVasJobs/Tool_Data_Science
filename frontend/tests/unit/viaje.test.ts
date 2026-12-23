// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../src/api/cliente.ts'
import type { Columna, InfoPaso, Viaje } from '../../src/api/tipos.ts'
import { PALETA_CLARA, PALETA_OSCURA } from '../../src/lib/paleta.ts'
import { armarPaso, borradorInicial, convertirValor, operadoresFiltro } from '../../src/lib/pasos.ts'
import {
  altoDiagrama,
  ALTO_NODO,
  cambioDeFilas,
  OPACIDAD_DESCARTADAS,
  OPACIDAD_ENLACES,
  queSucedio,
  SEPARACION_NODOS,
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
    expect(filasFlujo(viaje).map((f) => [f.antes, f.despues, f.descartadas])).toEqual([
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
    expect(colores['Descartadas en el paso 1']).toBe(PALETA_CLARA.descartadas)
    const estrecho = opcionesSankey(datosSankey(viaje), PALETA_CLARA, true) as { series: { right: number; label: { formatter: (p: { name: string }) => string } }[] }
    expect(estrecho.series[0].right).toBeLessThan(160)
    expect(estrecho.series[0].label.formatter({ name: 'Paso 1: Filtrar' })).toBe('Paso 1')
  })
})

const aRgb = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))
const luminancia = (hex: string) => {
  const [r, g, b] = aRgb(hex).map((v) => {
    const c = v / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}
const contraste = (a: string, b: string) => {
  const [claro, oscuro] = [luminancia(a), luminancia(b)].sort((x, y) => y - x)
  return (claro + 0.05) / (oscuro + 0.05)
}
/** Color de `frente` con opacidad `alfa` sobre `fondo`. */
const mezclar = (frente: string, fondo: string, alfa: number) =>
  '#' +
  aRgb(frente)
    .map((v, i) => Math.round(alfa * v + (1 - alfa) * aRgb(fondo)[i]).toString(16).padStart(2, '0'))
    .join('')

describe.each([
  ['claro', PALETA_CLARA],
  ['oscuro', PALETA_OSCURA],
])('contraste del Sankey en modo %s (B-5)', (_modo, paleta) => {
  it('el nodo y el enlace de las filas descartadas superan 3:1 contra la superficie', () => {
    expect(contraste(paleta.descartadas, paleta.superficie)).toBeGreaterThanOrEqual(3)
    expect(contraste(mezclar(paleta.descartadas, paleta.superficie, OPACIDAD_DESCARTADAS), paleta.superficie)).toBeGreaterThanOrEqual(3)
  })

  it('el enlace de las filas conservadas también supera 3:1', () => {
    expect(contraste(mezclar(paleta.serie, paleta.superficie, OPACIDAD_ENLACES), paleta.superficie)).toBeGreaterThanOrEqual(3)
  })

  it('las opciones usan esos colores y opacidades', () => {
    const o = opcionesSankey(datosSankey(viaje), paleta, false) as {
      series: { lineStyle: { opacity: number }; links: { target: string; lineStyle?: { color: string; opacity: number } }[] }[]
    }
    expect(o.series[0].lineStyle.opacity).toBe(OPACIDAD_ENLACES)
    const fuera = o.series[0].links.find((e) => e.target.startsWith('Descartadas'))
    expect(fuera?.lineStyle).toEqual({ color: paleta.descartadas, opacity: OPACIDAD_DESCARTADAS })
  })
})

describe('diagrama a tamaño real (M-2)', () => {
  it('el alto deja espacio para todos los nodos sin encogerlos', () => {
    expect(altoDiagrama(1)).toBeGreaterThanOrEqual(ALTO_NODO)
    // 7 nodos: el alto crece con la cantidad (no hay tope), así el zoom puede quedarse en 1.
    expect(altoDiagrama(7)).toBeGreaterThanOrEqual(7 * ALTO_NODO + 6 * SEPARACION_NODOS)
    expect(altoDiagrama(7)).toBeGreaterThan(altoDiagrama(6))
  })
})

describe('textos de los nodos (U-2)', () => {
  it('el título empieza por el número y el tipo del paso, para que el corte con «…» no los oculte', () => {
    const { nodos } = construirDiagrama(viaje, 1)
    expect(nodos[1].data.titulo.startsWith('Paso 1: Filtrar')).toBe(true)
    expect(nodos[3].data.titulo.startsWith('Paso 3: Agrupar')).toBe(true)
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

  it('agrupar sin columnas de grupo se envía con la lista vacía: resume toda la tabla en una fila (R-1)', () => {
    const sinGrupo = { ...base(), tipo: 'agrupar' as const, por: [], agregaciones: [{ funcion: 'conteo' as const, columna: '' }] }
    expect(armarPaso(sinGrupo, columnas)).toEqual({ paso: { tipo: 'agrupar', por: [], agregaciones: [{ funcion: 'conteo' }] } })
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

  it('columnas de otro archivo: GET con id y hoja; sin hoja no la envía', async () => {
    fetchSimulado.mockImplementation(() => Promise.resolve(new Response('[]', { status: 200 })))
    await api.columnas('0/zonas.xlsx', 'Hoja 2')
    await api.columnas('0/ventas.csv')
    expect(fetchSimulado.mock.calls.map((c) => c[0])).toEqual([
      '/api/archivos/columnas?id=0%2Fzonas.xlsx&tabla=Hoja+2',
      '/api/archivos/columnas?id=0%2Fventas.csv',
    ])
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

describe('qué pasó con las filas (M-3)', () => {
  const unir = (antes: number, despues: number): InfoPaso => ({
    ...paso(1, antes, despues, 'Unir con zonas.csv'),
    paso: { tipo: 'unir', archivo_id: 'a', columna_izquierda: 'x', columna_derecha: 'y', tipo_union: 'interna' },
  })
  const agrupar: InfoPaso = {
    ...paso(1, 10, 4, 'Agrupar por region'),
    paso: { tipo: 'agrupar', por: ['region'], agregaciones: [{ funcion: 'conteo' }] },
  }

  it('una agrupación dice en cuántos grupos se combinaron', () => {
    expect(queSucedio(agrupar)).toBe('Se combinaron en 4 grupos')
    expect(queSucedio({ ...agrupar, filas_despues: 1 })).toBe('Se combinaron en 1 grupo')
  })

  it('una unión que suma filas dice que repite las que coinciden', () => {
    expect(queSucedio(unir(10, 14))).toBe('La unión repite filas que coinciden')
    expect(filasFlujo({ ...viaje, pasos: [unir(10, 14)] })[0]).toMatchObject({ antes: 10, despues: 14, descartadas: 0 })
  })

  it('un filtro dice cuántas filas se descartaron y un renombrado, que no cambian', () => {
    expect(queSucedio(paso(1, 10, 7, 'Filtrar'))).toBe('Se descartaron 3 filas')
    expect(queSucedio(paso(1, 10, 9, 'Filtrar'))).toBe('Se descartó 1 fila')
    expect(queSucedio(paso(1, 5, 5, 'Renombrar'))).toBe('Las filas no cambian')
  })
})

describe('etiquetas del Sankey con muchos pasos', () => {
  it('con más de 3 pasos usa la etiqueta corta también en escritorio, para que no se pisen', () => {
    const muchos: Viaje = {
      ...viaje,
      pasos: [1, 2, 3, 4].map((i) => paso(i, 10, 10, `Renombrar la columna ${i}`)),
    }
    const opciones = opcionesSankey(datosSankey(muchos), PALETA_CLARA, false) as {
      series: { label: { formatter: string | ((p: { name: string }) => string) } }[]
    }
    const f = opciones.series[0].label.formatter
    expect(typeof f).toBe('function')
    expect((f as (p: { name: string }) => string)({ name: 'Paso 4: Renombrar la columna 4' })).toBe('Paso 4')
    const pocos = opcionesSankey(datosSankey({ ...viaje, pasos: muchos.pasos.slice(0, 2) }), PALETA_CLARA, false) as {
      series: { label: { formatter: unknown } }[]
    }
    expect(pocos.series[0].label.formatter).toBe('{b}')
  })
})

describe('cambiar tipo propone un destino distinto del actual', () => {
  it('el borrador inicial y el primer destino distinto', async () => {
    const { borradorInicial: inicial, tipoDestinoPorDefecto } = await import('../../src/lib/pasos.ts')
    expect(tipoDestinoPorDefecto('entero')).toBe('decimal')
    expect(tipoDestinoPorDefecto('texto')).toBe('entero')
    expect(tipoDestinoPorDefecto(undefined)).toBe('entero')
    expect(inicial([{ nombre: 'region', tipo: 'texto' }], 'cambiar_tipo').nuevoTipo).not.toBe('texto')
  })
})

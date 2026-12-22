import { describe, expect, it } from 'vitest'
import type { Columna } from '../../src/api/tipos.ts'
import {
  agregacionesPermitidas,
  columnasX,
  columnasY,
  esValido,
  explicarFalta,
  normalizarControles,
  type Controles,
} from '../../src/lib/graficos.ts'

const columnas: Columna[] = [
  { nombre: 'ciudad', tipo: 'texto' },
  { nombre: 'fecha', tipo: 'fecha' },
  { nombre: 'unidades', tipo: 'entero' },
  { nombre: 'precio', tipo: 'decimal' },
  { nombre: 'activo', tipo: 'booleano' },
]

const nombres = (cs: Columna[]) => cs.map((c) => c.nombre)

describe('columnas disponibles', () => {
  it('barras: X cualquiera, Y numérica', () => {
    expect(nombres(columnasX('barras', columnas))).toHaveLength(5)
    expect(nombres(columnasY('barras', columnas))).toEqual(['unidades', 'precio'])
  })
  it('líneas: X fecha o número', () => {
    expect(nombres(columnasX('lineas', columnas))).toEqual(['fecha', 'unidades', 'precio'])
  })
  it('dispersión: X e Y numéricas', () => {
    expect(nombres(columnasX('dispersion', columnas))).toEqual(['unidades', 'precio'])
    expect(nombres(columnasY('dispersion', columnas))).toEqual(['unidades', 'precio'])
  })
  it('histograma: X numérica y sin Y', () => {
    expect(nombres(columnasX('histograma', columnas))).toEqual(['unidades', 'precio'])
    expect(columnasY('histograma', columnas)).toEqual([])
  })
})

describe('agregaciones', () => {
  it('sin Y solo se cuentan filas; con Y, suma o promedio', () => {
    expect(agregacionesPermitidas('barras', '')).toEqual(['conteo'])
    expect(agregacionesPermitidas('barras', 'precio')).toEqual(['suma', 'promedio'])
    expect(agregacionesPermitidas('dispersion', 'precio')).toEqual([])
    expect(agregacionesPermitidas('histograma', '')).toEqual([])
  })
})

describe('explicarFalta', () => {
  const soloTexto: Columna[] = [{ nombre: 'a', tipo: 'texto' }]
  it('explica qué falta', () => {
    expect(explicarFalta('lineas', soloTexto)).toContain('fechas o de números')
    expect(explicarFalta('histograma', soloTexto)).toContain('números')
    expect(explicarFalta('dispersion', [{ nombre: 'n', tipo: 'entero' }])).toContain('dos columnas')
  })
  it('devuelve null si se puede dibujar', () => {
    expect(explicarFalta('barras', soloTexto)).toBeNull()
    expect(explicarFalta('dispersion', columnas)).toBeNull()
  })
})

describe('normalizarControles', () => {
  const base: Controles = { tipo: 'barras', x: 'ciudad', y: '', agregacion: 'conteo' }

  it('deja intacta una combinación válida', () => {
    expect(normalizarControles(base, columnas)).toEqual(base)
  })
  it('al cambiar a líneas elige una X válida', () => {
    expect(normalizarControles({ ...base, tipo: 'lineas' }, columnas).x).toBe('fecha')
  })
  it('al poner Y, la agregación pasa a suma', () => {
    const c = normalizarControles({ ...base, y: 'precio' }, columnas)
    expect(c.agregacion).toBe('suma')
  })
  it('al quitar Y, la agregación vuelve a conteo', () => {
    const c = normalizarControles({ ...base, y: '', agregacion: 'promedio' }, columnas)
    expect(c.agregacion).toBe('conteo')
  })
  it('dispersión siempre tiene Y distinta de X', () => {
    const c = normalizarControles({ ...base, tipo: 'dispersion' }, columnas)
    expect([c.x, c.y]).toEqual(['unidades', 'precio'])
  })
  it('histograma no usa Y ni agregación', () => {
    const c = normalizarControles({ tipo: 'histograma', x: 'precio', y: 'unidades', agregacion: 'suma' }, columnas)
    expect(c).toEqual({ tipo: 'histograma', x: 'precio', y: '', agregacion: 'conteo' })
  })
})

describe('esValido', () => {
  it('acepta combinaciones válidas y rechaza el resto', () => {
    expect(esValido({ tipo: 'barras', x: 'ciudad', y: 'precio', agregacion: 'promedio' }, columnas)).toBe(true)
    expect(esValido({ tipo: 'barras', x: 'ciudad', y: 'ciudad', agregacion: 'suma' }, columnas)).toBe(false)
    expect(esValido({ tipo: 'lineas', x: 'ciudad', y: '', agregacion: 'conteo' }, columnas)).toBe(false)
    expect(esValido({ tipo: 'dispersion', x: 'precio', y: 'precio', agregacion: 'conteo' }, columnas)).toBe(false)
    expect(esValido({ tipo: 'histograma', x: 'precio', y: '', agregacion: 'conteo' }, columnas)).toBe(true)
  })
})

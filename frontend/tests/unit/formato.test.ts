import { describe, expect, it } from 'vitest'
import {
  formatearCelda,
  formatearCompacto,
  etiquetaTabla,
  formatearEntero,
  formatearUnicos,
  formatearFecha,
  formatearNumero,
  formatearPorcentaje,
  formatearTamano,
  fechaIsoALocal,
} from '../../src/lib/formato.ts'

// Intl usa espacio duro (U+00A0) entre número y unidad; se normaliza para comparar.
const n = (texto: string) => texto.replace(/[\u00a0\u202f]/g, ' ')

describe('formatearEntero y formatearNumero', () => {
  it('usa punto de miles desde 5 cifras', () => {
    expect(formatearEntero(100000)).toBe('100.000')
    expect(formatearEntero(1234567)).toBe('1.234.567')
  })
  it('usa coma decimal', () => {
    expect(formatearNumero(3.5)).toBe('3,5')
    expect(formatearNumero(12)).toBe('12')
  })
})

describe('formatearPorcentaje', () => {
  it('calcula el porcentaje con coma decimal', () => {
    expect(n(formatearPorcentaje(1, 8))).toBe('12,5 %')
  })
  it('devuelve 0 % si el total es 0', () => {
    expect(n(formatearPorcentaje(0, 0))).toBe('0 %')
  })
})

describe('formatearTamano', () => {
  it('muestra bytes, KB y MB legibles', () => {
    expect(formatearTamano(512)).toBe('512 B')
    expect(formatearTamano(1536)).toBe('1,5 KB')
    expect(formatearTamano(5 * 1024 * 1024)).toBe('5 MB')
  })
})

describe('fechas', () => {
  it('lee YYYY-MM-DD como fecha local sin desfase', () => {
    const f = fechaIsoALocal('2024-03-15')
    expect([f?.getFullYear(), f?.getMonth(), f?.getDate()]).toEqual([2024, 2, 15])
  })
  it('rechaza textos que no son fecha', () => {
    expect(fechaIsoALocal('hola')).toBeNull()
    expect(formatearFecha('hola')).toBe('hola')
  })
  it('formatea en español', () => {
    expect(n(formatearFecha('2024-03-15'))).toContain('mar')
    expect(n(formatearFecha('2024-03-15'))).toContain('2024')
  })
})

describe('formatearCompacto', () => {
  it('no abrevia por debajo de 10.000', () => {
    expect(formatearCompacto(9999)).toBe('9999')
    expect(formatearCompacto(250)).toBe('250')
    expect(formatearCompacto(2220.2973)).toBe('2220,3')
    expect(formatearCompacto(0.12345)).toBe('0,12')
  })
  it('abrevia desde 10.000', () => {
    expect(formatearCompacto(10000)).toBe('10 mil')
    expect(formatearCompacto(20000)).toBe('20 mil')
    expect(formatearCompacto(2500000)).toBe('2,5 M')
    expect(formatearCompacto(-30000)).toBe('-30 mil')
  })
})

describe('formatearCelda', () => {
  it('devuelve null para vacíos', () => {
    expect(formatearCelda(null, 'texto')).toBeNull()
    expect(formatearCelda(undefined, 'entero')).toBeNull()
  })
  it('formatea según el tipo', () => {
    expect(formatearCelda(12345, 'entero')).toBe('12.345')
    expect(formatearCelda(1.5, 'decimal')).toBe('1,5')
    expect(formatearCelda(true, 'booleano')).toBe('Sí')
    expect(formatearCelda(false, 'booleano')).toBe('No')
    expect(formatearCelda('abc', 'texto')).toBe('abc')
    expect(n(formatearCelda('2024-03-15', 'fecha') ?? '')).toContain('2024')
  })
})

describe('etiquetaTabla', () => {
  it('distingue hoja, tabla y formatos sin selector', () => {
    expect(etiquetaTabla('xlsx')).toBe('Hoja')
    expect(etiquetaTabla('sqlite')).toBe('Tabla')
    expect(etiquetaTabla('duckdb')).toBe('Tabla')
    for (const f of ['csv', 'tsv', 'json', 'jsonl', 'parquet', 'feather'] as const) {
      expect(etiquetaTabla(f)).toBeNull()
    }
  })
})

describe('formatearUnicos', () => {
  it('agrega el símbolo solo si es aproximado', () => {
    expect(formatearUnicos(9876543, true)).toBe('≈ 9.876.543')
    expect(formatearUnicos(9876543, false)).toBe('9.876.543')
  })
})

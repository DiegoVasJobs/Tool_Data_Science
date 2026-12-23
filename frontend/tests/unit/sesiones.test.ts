import { describe, expect, it } from 'vitest'
import type { Archivo } from '../../src/api/tipos.ts'
import {
  errorTamanoSesion,
  fechaSesion,
  MAX_BYTES_SESION,
  MENSAJE_NOMBRE_VACIO,
  MENSAJE_SESION_GRANDE,
  origenDeSesion,
  resumenPasosAplicados,
  textoPasos,
  validarNombreSesion,
} from '../../src/lib/sesiones.ts'

describe('validarNombreSesion', () => {
  it('quita espacios sobrantes', () => {
    expect(validarNombreSesion('  Ventas 2025  ')).toEqual({ nombre: 'Ventas 2025', error: null })
  })
  it('rechaza un nombre vacío o solo de espacios', () => {
    expect(validarNombreSesion('   ')).toEqual({ nombre: null, error: MENSAJE_NOMBRE_VACIO })
  })
})

describe('errorTamanoSesion', () => {
  it('acepta hasta el máximo y rechaza más', () => {
    expect(errorTamanoSesion(MAX_BYTES_SESION)).toBeNull()
    expect(errorTamanoSesion(MAX_BYTES_SESION + 1)).toBe(MENSAJE_SESION_GRANDE)
  })
})

describe('textoPasos', () => {
  it('singular, plural y cero', () => {
    expect(textoPasos(0)).toBe('Sin pasos')
    expect(textoPasos(1)).toBe('1 paso')
    expect(textoPasos(4)).toBe('4 pasos')
  })
})

describe('resumenPasosAplicados', () => {
  it('sin pasos no dice nada', () => expect(resumenPasosAplicados(0, 0)).toBeNull())
  it('todos aplicados', () => expect(resumenPasosAplicados(3, 3)).toBe('Se aplicaron los 3 pasos de la sesión.'))
  it('aplicados en parte', () => expect(resumenPasosAplicados(2, 5)).toBe('Se aplicaron 2 de 5 pasos de la sesión.'))
})

describe('fechaSesion', () => {
  it('formatea una marca ISO y deja igual un texto inválido', () => {
    expect(fechaSesion('2026-12-23T10:30:00')).toMatch(/2026/)
    expect(fechaSesion('no es fecha')).toBe('no es fecha')
  })
})

describe('origenDeSesion', () => {
  const archivos = [{ id: '0/libro.xlsx', formato: 'xlsx' }] as Archivo[]
  it('una base de datos guarda solo la conexión', () => {
    const origen = { tipo: 'bd', conexion_id: 'c1', esquema: 'public', tabla: 't', modo: 'parte' } as const
    expect(origenDeSesion(origen, archivos)).toEqual({ tipo: 'bd', conexionId: 'c1' })
  })
  it('un archivo toma su formato de la lista', () => {
    expect(origenDeSesion({ tipo: 'archivo', archivo_id: '0/libro.xlsx', tabla: 'Hoja1' }, archivos)).toEqual({
      tipo: 'archivo',
      archivoId: '0/libro.xlsx',
      formato: 'xlsx',
    })
  })
})

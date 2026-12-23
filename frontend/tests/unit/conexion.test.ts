import { describe, expect, it } from 'vitest'
import {
  cuerpoAbrirBD,
  descripcionConexion,
  filtrarTablas,
  puertoAlCambiarMotor,
  puertoPorDefecto,
  validarFilas,
  validarPuerto,
} from '../../src/lib/conexion.ts'

describe('puertos', () => {
  it('cada motor tiene su puerto por defecto', () => {
    expect(puertoPorDefecto('postgresql')).toBe('5432')
    expect(puertoPorDefecto('mysql')).toBe('3306')
    expect(puertoPorDefecto('sqlserver')).toBe('1433')
  })
  it('al cambiar de motor toma el puerto del nuevo motor', () => {
    expect(puertoAlCambiarMotor('mysql', '5432', false)).toBe('3306')
  })
  it('no pisa un puerto escrito por la persona', () => {
    expect(puertoAlCambiarMotor('mysql', '6000', true)).toBe('6000')
  })
  it('valida el puerto', () => {
    expect(validarPuerto('5432')).toEqual({ valor: 5432 })
    for (const malo of ['', '0', '65536', '-1', '12.5', 'abc']) expect(validarPuerto(malo).error).toBeDefined()
  })
})

describe('validarFilas', () => {
  it('acepta enteros desde 1', () => {
    expect(validarFilas('1')).toEqual({ valor: 1 })
    expect(validarFilas(' 1000000 ')).toEqual({ valor: 1000000 })
  })
  it('rechaza vacío, cero y negativos', () => {
    expect(validarFilas('').error).toMatch(/cuántas filas/)
    expect(validarFilas('   ').error).toMatch(/cuántas filas/)
    expect(validarFilas('0').error).toMatch(/mínimo es 1/)
    expect(validarFilas('-5').error).toMatch(/mínimo es 1/)
  })
  it('rechaza decimales y texto', () => {
    expect(validarFilas('1.5').error).toMatch(/entero/)
    expect(validarFilas('1,5').error).toMatch(/entero/)
    expect(validarFilas('abc').error).toMatch(/dígitos/)
    expect(validarFilas('1.000.000').error).toMatch(/dígitos/)
  })
  it('rechaza números demasiado grandes', () => {
    expect(validarFilas('99999999999999999999').error).toMatch(/grande/)
  })
})

describe('tablas', () => {
  const tablas = [
    { esquema: 'public', nombre: 'clientes' },
    { esquema: 'public', nombre: 'Ventas' },
    { esquema: 'rrhh', nombre: 'empleados' },
  ]
  it('filtra sin distinguir mayúsculas y por esquema', () => {
    expect(filtrarTablas(tablas, 'VENTAS')).toEqual([tablas[1]])
    expect(filtrarTablas(tablas, 'rrhh')).toEqual([tablas[2]])
    expect(filtrarTablas(tablas, 'zzz')).toEqual([])
  })
  it('sin texto devuelve todas', () => {
    expect(filtrarTablas(tablas, '  ')).toBe(tablas)
  })
})

describe('cuerpoAbrirBD', () => {
  const tabla = { esquema: 'public', nombre: 'clientes' }
  it('en modo completa no envía filas', () => {
    const cuerpo = cuerpoAbrirBD('c1', tabla, 'completa', 50)
    expect(cuerpo).toEqual({ conexion_id: 'c1', esquema: 'public', tabla: 'clientes', modo: 'completa' })
    expect('filas' in cuerpo).toBe(false)
  })
  it('en modo parte envía filas', () => {
    expect(cuerpoAbrirBD('c1', tabla, 'parte', 50)).toEqual({
      conexion_id: 'c1',
      esquema: 'public',
      tabla: 'clientes',
      modo: 'parte',
      filas: 50,
    })
  })
})

describe('descripcionConexion', () => {
  it('muestra motor legible y servidor:puerto/base', () => {
    expect(descripcionConexion({ motor: 'mysql', servidor: '127.0.0.1', puerto: 3306, base: 'demo' })).toBe(
      'MySQL o MariaDB · 127.0.0.1:3306/demo',
    )
  })
})

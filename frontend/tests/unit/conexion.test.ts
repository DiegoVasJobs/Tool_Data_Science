import { describe, expect, it } from 'vitest'
import {
  cifradoPosible,
  cuerpoAbrirBD,
  descripcionConexion,
  esServidorLocal,
  filtrarTablas,
  opcionesCifrado,
  puertoAlCambiarMotor,
  puertoPorDefecto,
  validarFilas,
  validarPuerto,
  validarServidor,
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
  it('aplica el máximo del backend (1.000.000.000)', () => {
    expect(validarFilas('1000000000')).toEqual({ valor: 1_000_000_000 })
    expect(validarFilas('1000000001').error).toMatch(/máximo es 1\.000\.000\.000/)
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
    expect(descripcionConexion({ motor: 'mysql', servidor: '127.0.0.1', puerto: 3306, base: 'demo', cifrado: 'verificado' })).toBe(
      'MySQL o MariaDB · 127.0.0.1:3306/demo · cifrada',
    )
  })
})

describe('descripcionConexion y cifrado', () => {
  const base = { motor: 'postgresql', servidor: 'db', puerto: 5432, base: 'x' } as const
  it.each([
    ['verificado', 'cifrada'],
    ['sin_verificar', 'cifrada sin certificado'],
    ['sin_cifrado', 'sin cifrar'],
  ] as const)('muestra %s como "%s"', (cifrado, texto) => {
    expect(descripcionConexion({ ...base, cifrado })).toBe(`PostgreSQL · db:5432/x · ${texto}`)
  })
})

describe('esServidorLocal', () => {
  it('reconoce este equipo', () => {
    for (const s of ['127.0.0.1', 'localhost', ' LOCALHOST ', '::1']) expect(esServidorLocal(s)).toBe(true)
    for (const s of ['10.0.0.5', 'servidor.local', '']) expect(esServidorLocal(s)).toBe(false)
  })
})

describe('validarServidor', () => {
  it('acepta nombres de equipo y direcciones', () => {
    for (const s of ['127.0.0.1', 'bd-ventas.empresa.cl', '::1', 'fe80::1', ' localhost ']) expect(validarServidor(s)).toBeUndefined()
  })
  it('rechaza vacío y caracteres no permitidos', () => {
    expect(validarServidor('')).toMatch(/Escriba el servidor/)
    for (const s of ['a b', 'a,b', 'a/b', 'a;b', '-host', '.host', 'host?x=1'])
      expect(validarServidor(s)).toBe('Escriba solo el nombre del equipo o su dirección, sin espacios, comas ni barras.')
  })
})

describe('cifrado según el motor y el servidor', () => {
  it('reconoce este equipo igual que el backend', () => {
    // Las mismas listas que LOCALES, REMOTOS y NO_LOCALES_BORDE de backend/tests/test_bd.py.
    for (const s of ['127.0.0.1', '127.0.0.2', 'localhost', 'LOCALHOST', 'localhost.', '::1', '::ffff:127.0.0.1', '0:0:0:0:0:0:0:1', '::ffff:7f00:1']) {
      expect(esServidorLocal(s), s).toBe(true)
    }
    for (const s of ['10.0.0.5', 'bd.empresa.cl', 'localhost.empresa.cl', '2001:db8::1', '127.999.1.1', 'localhost..', '::2', '::ffff:10.0.0.1']) {
      expect(esServidorLocal(s), s).toBe(false)
    }
  })

  it('SQL Server remoto no ofrece el modo verificado; en este equipo sí', () => {
    expect(opcionesCifrado('sqlserver', 'bd.empresa.cl').map((o) => o.valor)).toEqual(['sin_verificar', 'sin_cifrado'])
    expect(opcionesCifrado('sqlserver', '127.0.0.1').map((o) => o.valor)).toContain('verificado')
    expect(opcionesCifrado('postgresql', 'bd.empresa.cl').map((o) => o.valor)).toContain('verificado')
  })

  it('si la opción elegida no es posible, usa la cifrada sin verificar', () => {
    expect(cifradoPosible('sqlserver', 'bd.empresa.cl', 'verificado')).toBe('sin_verificar')
    expect(cifradoPosible('sqlserver', 'bd.empresa.cl', 'sin_cifrado')).toBe('sin_cifrado')
    expect(cifradoPosible('mysql', 'bd.empresa.cl', 'verificado')).toBe('verificado')
  })

  it('SQL Server no acepta IPv6; los demás motores sí', () => {
    expect(validarServidor('fe80::1', 'sqlserver')).toMatch(/IPv4/)
    expect(validarServidor('fe80::1', 'postgresql')).toBeUndefined()
    expect(validarServidor('10.0.0.5', 'sqlserver')).toBeUndefined()
  })
})

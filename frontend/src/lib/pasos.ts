// Formulario "Agregar paso": borrador con los campos de todos los tipos, validación en una frase y
// armado del cuerpo que espera el servidor. Lógica pura, sin React.
import type { AgregacionPaso, Columna, Paso, TipoColumna, TipoPaso } from '../api/tipos.ts'

export const TIPOS_PASO: TipoPaso[] = [
  'filtrar',
  'cambiar_tipo',
  'limpiar_nulos',
  'renombrar',
  'columna_calculada',
  'agrupar',
  'unir',
]

export const ETIQUETA_PASO: Record<TipoPaso, string> = {
  filtrar: 'Filtrar filas',
  cambiar_tipo: 'Cambiar el tipo de una columna',
  limpiar_nulos: 'Limpiar valores vacíos',
  renombrar: 'Renombrar una columna',
  columna_calculada: 'Calcular una columna nueva',
  agrupar: 'Agrupar y resumir',
  unir: 'Unir con otro archivo',
}

type OperadorFiltro = Extract<Paso, { tipo: 'filtrar' }>['operador']
type OperadorCalculo = Extract<Paso, { tipo: 'columna_calculada' }>['operador']
type FuncionAgregacion = AgregacionPaso['funcion']
type TipoUnion = Extract<Paso, { tipo: 'unir' }>['tipo_union']

export const ETIQUETA_OPERADOR_FILTRO: Record<OperadorFiltro, string> = {
  igual: 'es igual a',
  distinto: 'es distinto de',
  mayor: 'es mayor que',
  mayor_igual: 'es mayor o igual que',
  menor: 'es menor que',
  menor_igual: 'es menor o igual que',
  contiene: 'contiene',
  vacio: 'está vacío',
  no_vacio: 'no está vacío',
}

export const ETIQUETA_OPERADOR_CALCULO: Record<OperadorCalculo, string> = {
  suma: 'Suma (+)',
  resta: 'Resta (−)',
  multiplicacion: 'Multiplicación (×)',
  division: 'División (÷)',
}

export const ETIQUETA_FUNCION: Record<FuncionAgregacion, string> = {
  conteo: 'Contar filas',
  suma: 'Suma',
  promedio: 'Promedio',
  minimo: 'Mínimo',
  maximo: 'Máximo',
}

export const ETIQUETA_UNION: Record<TipoUnion, string> = {
  interna: 'Solo las filas que coinciden en los dos archivos',
  izquierda: 'Todas las filas de este archivo, con o sin coincidencia',
}

export const TIPOS_DESTINO: TipoColumna[] = ['entero', 'decimal', 'texto', 'fecha', 'booleano']

export const esNumerica = (tipo: TipoColumna) => tipo === 'entero' || tipo === 'decimal'

/** Operadores de filtro que tienen sentido según el tipo de la columna. */
export function operadoresFiltro(tipo: TipoColumna | undefined): OperadorFiltro[] {
  if (tipo === 'texto') return ['igual', 'distinto', 'contiene', 'vacio', 'no_vacio']
  if (tipo === 'booleano') return ['igual', 'distinto', 'vacio', 'no_vacio']
  return ['igual', 'distinto', 'mayor', 'mayor_igual', 'menor', 'menor_igual', 'vacio', 'no_vacio']
}

export const necesitaValor = (operador: OperadorFiltro) => operador !== 'vacio' && operador !== 'no_vacio'

export interface Borrador {
  tipo: TipoPaso
  columna: string
  operador: OperadorFiltro
  valor: string
  nuevoTipo: TipoColumna
  /** Limpiar vacíos: columnas elegidas; ninguna = todas. */
  columnasNulos: string[]
  accion: 'eliminar_filas' | 'rellenar'
  nuevoNombre: string
  nombre: string
  izquierda: string
  operadorCalculo: OperadorCalculo
  derechaModo: 'columna' | 'numero'
  derechaColumna: string
  derechaNumero: string
  por: string[]
  agregaciones: { funcion: FuncionAgregacion; columna: string }[]
  archivoId: string
  tabla: string
  columnaIzquierda: string
  columnaDerecha: string
  tipoUnion: TipoUnion
}

/** Primer tipo de destino distinto del tipo actual de la columna (cambiar al mismo tipo no sirve). */
export function tipoDestinoPorDefecto(actual: TipoColumna | undefined): TipoColumna {
  return TIPOS_DESTINO.find((t) => t !== actual) ?? 'texto'
}

export function borradorInicial(columnas: Columna[], tipo: TipoPaso = 'filtrar'): Borrador {
  const primera = columnas[0]?.nombre ?? ''
  const numerica = columnas.find((c) => esNumerica(c.tipo))?.nombre ?? ''
  return {
    tipo,
    columna: primera,
    operador: 'igual',
    valor: '',
    nuevoTipo: tipoDestinoPorDefecto(columnas[0]?.tipo),
    columnasNulos: [],
    accion: 'eliminar_filas',
    nuevoNombre: '',
    nombre: '',
    izquierda: numerica,
    operadorCalculo: 'suma',
    derechaModo: 'columna',
    derechaColumna: numerica,
    derechaNumero: '',
    por: [],
    agregaciones: [{ funcion: 'conteo', columna: '' }],
    archivoId: '',
    tabla: '',
    columnaIzquierda: primera,
    columnaDerecha: '',
    tipoUnion: 'interna',
  }
}

/** Convierte lo escrito al tipo de la columna; null si no es un valor válido para ese tipo. */
export function convertirValor(texto: string, tipo: TipoColumna): string | number | boolean | null {
  const limpio = texto.trim()
  if (limpio === '') return null
  if (esNumerica(tipo)) {
    const n = Number(limpio.replace(',', '.'))
    if (!Number.isFinite(n)) return null
    return tipo === 'entero' && !Number.isInteger(n) ? null : n
  }
  if (tipo === 'booleano') {
    const minuscula = limpio.toLowerCase()
    if (['sí', 'si', 'verdadero', 'true'].includes(minuscula)) return true
    if (['no', 'falso', 'false'].includes(minuscula)) return false
    return null
  }
  if (tipo === 'fecha') {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(limpio)
    if (!m) return null
    const fecha = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
    const valida = fecha.getFullYear() === Number(m[1]) && fecha.getMonth() === Number(m[2]) - 1 && fecha.getDate() === Number(m[3])
    return valida ? limpio : null
  }
  return texto
}

/** Mensaje que explica cómo escribir un valor del tipo dado. */
export function ayudaValor(tipo: TipoColumna): string {
  switch (tipo) {
    case 'entero':
      return 'Escriba un número entero.'
    case 'decimal':
      return 'Escriba un número, con coma o punto para los decimales.'
    case 'fecha':
      return 'Escriba la fecha como AAAA-MM-DD, por ejemplo 2025-03-31.'
    case 'booleano':
      return 'Escriba Sí o No.'
    default:
      return 'Escriba el texto.'
  }
}

export interface ErrorFormulario {
  /** Identificador de la columna o campo con el problema (el formulario lleva el foco ahí). */
  campo: string
  mensaje: string
}

const tipoDe = (columnas: Columna[], nombre: string): TipoColumna | undefined => columnas.find((c) => c.nombre === nombre)?.tipo

/** Tipos de las columnas elegidas para limpiar; con ninguna elegida, los de todas. */
function tiposObjetivo(b: Borrador, columnas: Columna[]): TipoColumna[] {
  const nombres = b.columnasNulos.length > 0 ? b.columnasNulos : columnas.map((c) => c.nombre)
  return nombres.flatMap((n) => tipoDe(columnas, n) ?? [])
}

/** Valor para rellenar: número si todas las columnas lo son, Sí/No si todas son booleanas; si no, texto. */
function valorRelleno(texto: string, tipos: TipoColumna[]): string | number | boolean | null {
  const distintos = new Set(tipos)
  if (distintos.size === 1) return convertirValor(texto, tipos[0])
  if (tipos.every((t) => esNumerica(t))) return convertirValor(texto, 'decimal')
  return texto.trim() === '' ? null : texto
}

const CAMPO = {
  columna: 'paso-columna',
  valor: 'paso-valor',
  nuevoNombre: 'paso-nuevo-nombre',
  nombre: 'paso-nombre',
  izquierda: 'paso-izquierda',
  derechaColumna: 'paso-derecha-columna',
  derechaNumero: 'paso-derecha-numero',
  por: 'paso-por',
  agregaciones: 'paso-agregacion-0',
  archivo: 'paso-archivo',
  columnaIzquierda: 'paso-columna-izquierda',
  columnaDerecha: 'paso-columna-derecha',
} as const

export const CAMPOS_PASO = CAMPO

/** Arma el cuerpo del paso o, si falta algo, una frase y el campo donde corregirlo. */
export function armarPaso(b: Borrador, columnas: Columna[]): { paso: Paso } | { error: ErrorFormulario } {
  const falla = (campo: string, mensaje: string) => ({ error: { campo, mensaje } })
  const nombres = columnas.map((c) => c.nombre)

  switch (b.tipo) {
    case 'filtrar': {
      const tipo = tipoDe(columnas, b.columna)
      if (tipo === undefined) return falla(CAMPO.columna, 'Elija la columna que quiere filtrar.')
      if (!necesitaValor(b.operador)) return { paso: { tipo: 'filtrar', columna: b.columna, operador: b.operador } }
      // «Contiene» siempre compara texto, aunque la columna sea de otro tipo.
      const valor = b.operador === 'contiene' ? (b.valor === '' ? null : b.valor) : convertirValor(b.valor, tipo)
      if (valor === null) {
        return falla(CAMPO.valor, b.valor.trim() === '' ? 'Escriba el valor con el que comparar.' : `El valor no es válido. ${ayudaValor(tipo)}`)
      }
      return { paso: { tipo: 'filtrar', columna: b.columna, operador: b.operador, valor } }
    }
    case 'cambiar_tipo': {
      if (tipoDe(columnas, b.columna) === undefined) return falla(CAMPO.columna, 'Elija la columna que quiere cambiar.')
      return { paso: { tipo: 'cambiar_tipo', columna: b.columna, nuevo_tipo: b.nuevoTipo } }
    }
    case 'limpiar_nulos': {
      if (b.accion === 'eliminar_filas') {
        return { paso: { tipo: 'limpiar_nulos', columnas: b.columnasNulos, accion: 'eliminar_filas' } }
      }
      const valor = valorRelleno(b.valor, tiposObjetivo(b, columnas))
      if (valor === null) {
        return falla(CAMPO.valor, b.valor.trim() === '' ? 'Escriba el valor con el que rellenar.' : 'El valor no sirve para el tipo de esas columnas.')
      }
      return { paso: { tipo: 'limpiar_nulos', columnas: b.columnasNulos, accion: 'rellenar', valor } }
    }
    case 'renombrar': {
      if (tipoDe(columnas, b.columna) === undefined) return falla(CAMPO.columna, 'Elija la columna que quiere renombrar.')
      const nuevo = b.nuevoNombre.trim()
      if (nuevo === '') return falla(CAMPO.nuevoNombre, 'Escriba el nombre nuevo de la columna.')
      if (nuevo !== b.columna && nombres.includes(nuevo)) return falla(CAMPO.nuevoNombre, 'Ya existe una columna con ese nombre. Elija otro.')
      return { paso: { tipo: 'renombrar', columna: b.columna, nuevo_nombre: nuevo } }
    }
    case 'columna_calculada': {
      const nombre = b.nombre.trim()
      if (nombre === '') return falla(CAMPO.nombre, 'Escriba el nombre de la columna nueva.')
      if (nombres.includes(nombre)) return falla(CAMPO.nombre, 'Ya existe una columna con ese nombre. Elija otro.')
      if (b.izquierda === '') return falla(CAMPO.izquierda, 'Este archivo no tiene columnas de números para calcular.')
      if (b.derechaModo === 'columna') {
        if (b.derechaColumna === '') return falla(CAMPO.derechaColumna, 'Elija la segunda columna del cálculo.')
        return {
          paso: { tipo: 'columna_calculada', nombre, izquierda: b.izquierda, operador: b.operadorCalculo, derecha_columna: b.derechaColumna },
        }
      }
      const numero = convertirValor(b.derechaNumero, 'decimal')
      if (typeof numero !== 'number') return falla(CAMPO.derechaNumero, 'Escriba el número del cálculo.')
      if (b.operadorCalculo === 'division' && numero === 0) return falla(CAMPO.derechaNumero, 'No se puede dividir entre cero.')
      return {
        paso: { tipo: 'columna_calculada', nombre, izquierda: b.izquierda, operador: b.operadorCalculo, derecha_numero: numero },
      }
    }
    case 'agrupar': {
      if (b.agregaciones.length === 0) return falla(CAMPO.agregaciones, 'Agregue al menos un cálculo, por ejemplo contar filas.')
      const sinColumna = b.agregaciones.findIndex((a) => a.funcion !== 'conteo' && a.columna === '')
      if (sinColumna >= 0) return falla(`paso-agregacion-columna-${sinColumna}`, 'Elija la columna de cada cálculo.')
      const agregaciones = b.agregaciones.map((a): AgregacionPaso => (a.funcion === 'conteo' ? { funcion: 'conteo' } : { funcion: a.funcion, columna: a.columna }))
      return { paso: { tipo: 'agrupar', por: b.por, agregaciones } }
    }
    case 'unir': {
      if (b.archivoId === '') return falla(CAMPO.archivo, 'Elija el archivo con el que unir.')
      if (b.columnaIzquierda === '') return falla(CAMPO.columnaIzquierda, 'Elija la columna de este archivo que sirve para unir.')
      const derecha = b.columnaDerecha.trim()
      if (derecha === '') return falla(CAMPO.columnaDerecha, 'Escriba el nombre de la columna del otro archivo.')
      return {
        paso: {
          tipo: 'unir',
          archivo_id: b.archivoId,
          ...(b.tabla !== '' ? { tabla: b.tabla } : {}),
          columna_izquierda: b.columnaIzquierda,
          columna_derecha: derecha,
          tipo_union: b.tipoUnion,
        },
      }
    }
  }
}

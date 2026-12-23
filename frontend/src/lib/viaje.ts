// Datos derivados del viaje de los datos: nodos y aristas del diagrama, filas conservadas y
// descartadas (Sankey) y textos del paso mostrado. Lógica pura, sin React.
import type { EChartsCoreOption } from 'echarts/core'
import type { Columna, InfoArchivo, InfoPaso, Viaje } from '../api/tipos.ts'
import { formatearEntero, formatearNumero, textoColumnas, textoFilas } from './formato.ts'
import type { Paleta } from './paleta.ts'

export const ALTO_NODO = 92
export const SEPARACION_NODOS = 40
/** Espacio libre arriba y abajo del diagrama. */
export const MARGEN_DIAGRAMA = 24

/** Alto del diagrama para que todos los nodos se vean a tamaño real (zoom 1, sin encogerse). */
export const altoDiagrama = (nodos: number): number =>
  nodos * ALTO_NODO + Math.max(0, nodos - 1) * SEPARACION_NODOS + 2 * MARGEN_DIAGRAMA

export interface DatosNodo extends Record<string, unknown> {
  titulo: string
  detalle: string
  /** Filas que el paso dejó fuera; null si no bajaron. */
  descartadas: string | null
  elegido: boolean
}

export interface NodoDiagrama {
  id: string
  type: 'paso'
  position: { x: number; y: number }
  data: DatosNodo
  draggable: false
  selectable: false
  connectable: false
  focusable: false
}

export interface ArcoDiagrama {
  id: string
  source: string
  target: string
  focusable: false
}

/** Agrupar no descarta filas: las combina en grupos. */
const esAgrupacion = (p: InfoPaso) => p.paso.tipo === 'agrupar'

/**
 * Agrupar y la consulta SQL arman un resultado a partir de las filas que entran: de una consulta no se
 * puede saber si descartó filas o las resumió, así que no se cuentan como descartadas.
 */
const rearmaFilas = (p: InfoPaso) => esAgrupacion(p) || p.paso.tipo === 'sql'

/** Filas que el paso quitó (0 en una agrupación, que las combina en grupos). */
export const descartadas = (p: InfoPaso): number => (rearmaFilas(p) ? 0 : Math.max(0, p.filas_antes - p.filas_despues))

/** Qué pasó con las filas, en una frase corta: «3 filas descartadas» o «10 filas combinadas en 2 grupos». */
export function cambioDeFilas(p: InfoPaso): string | null {
  if (esAgrupacion(p)) {
    const combinadas = p.filas_antes === 1 ? 'combinada' : 'combinadas'
    return `${textoFilas(p.filas_antes)} ${combinadas} en ${formatearEntero(p.filas_despues)} ${p.filas_despues === 1 ? 'grupo' : 'grupos'}`
  }
  const quitadas = descartadas(p)
  if (quitadas === 0) return null
  return `${textoFilas(quitadas)} ${quitadas === 1 ? 'descartada' : 'descartadas'}`
}

/** "Origen" o "Paso 2 de 3: descripción" para el encabezado de lo que se muestra. */
export function encabezadoPaso(viaje: Viaje | null, indice: number): string {
  if (indice === 0 || viaje === null || viaje.pasos[indice - 1] === undefined) return 'Origen'
  return `Paso ${indice} de ${viaje.pasos.length}: ${viaje.pasos[indice - 1].descripcion}`
}

/** Origen del paso mostrado: filas y columnas tras ese paso (0 = origen). */
export function formaDelPaso(
  viaje: Viaje | null,
  info: InfoArchivo,
  indice: number,
): { filas: number; columnas: Columna[] } {
  const paso = indice > 0 ? viaje?.pasos[indice - 1] : undefined
  return paso ? { filas: paso.filas_despues, columnas: paso.columnas } : { filas: info.filas, columnas: info.columnas }
}

/** Diagrama vertical: el origen y un nodo por paso, unidos en secuencia. */
export function construirDiagrama(viaje: Viaje, elegido: number): { nodos: NodoDiagrama[]; arcos: ArcoDiagrama[] } {
  const base = { type: 'paso', draggable: false, selectable: false, connectable: false, focusable: false } as const
  const nodos: NodoDiagrama[] = [
    {
      ...base,
      id: 'paso-0',
      position: { x: 0, y: 0 },
      data: {
        titulo: 'Origen',
        detalle: `${viaje.origen.nombre} · ${textoFilas(viaje.origen.filas)} · ${textoColumnas(viaje.origen.columnas.length)}`,
        descartadas: null,
        elegido: elegido === 0,
      },
    },
  ]
  const arcos: ArcoDiagrama[] = []
  viaje.pasos.forEach((p, i) => {
    nodos.push({
      ...base,
      id: `paso-${p.indice}`,
      position: { x: 0, y: (i + 1) * (ALTO_NODO + SEPARACION_NODOS) },
      data: {
        titulo: `Paso ${p.indice}: ${p.descripcion}`,
        detalle: `${textoFilas(p.filas_despues)} · ${textoColumnas(p.columnas.length)}`,
        descartadas: cambioDeFilas(p),
        elegido: elegido === p.indice,
      },
    })
    arcos.push({ id: `arco-${i}`, source: `paso-${i}`, target: `paso-${p.indice}`, focusable: false })
  })
  return { nodos, arcos }
}

export interface FilaFlujo {
  etiqueta: string
  antes: number
  despues: number
  descartadas: number
  /** Frase que explica el cambio de filas (combinadas, repetidas por una unión, descartadas). */
  queSucedio: string
}

/** Qué pasó con las filas del paso, en una frase. */
export function queSucedio(p: InfoPaso): string {
  if (esAgrupacion(p)) return `Se combinaron en ${formatearEntero(p.filas_despues)} ${p.filas_despues === 1 ? 'grupo' : 'grupos'}`
  if (p.paso.tipo === 'sql') return `La consulta devolvió ${textoFilas(p.filas_despues)}`
  if (p.paso.tipo === 'unir' && p.filas_despues > p.filas_antes) return 'La unión repite filas que coinciden'
  const quitadas = descartadas(p)
  if (quitadas > 0) return `${quitadas === 1 ? 'Se descartó' : 'Se descartaron'} ${textoFilas(quitadas)}`
  return 'Las filas no cambian'
}

/** Una fila por paso: cuántas filas había antes, cuántas hay después, cuántas se descartaron y qué pasó. */
export function filasFlujo(viaje: Viaje): FilaFlujo[] {
  return viaje.pasos.map((p) => ({
    etiqueta: `Paso ${p.indice}: ${p.descripcion}`,
    antes: p.filas_antes,
    despues: p.filas_despues,
    descartadas: descartadas(p),
    queSucedio: queSucedio(p),
  }))
}

export interface DatosSankey {
  nodos: string[]
  enlaces: { source: string; target: string; value: number }[]
}

/**
 * Flujo de filas: cada etapa pasa sus filas conservadas a la siguiente y las descartadas van a un
 * nodo aparte. Si un paso suma filas (unir), se muestran solo las que ya existían.
 */
export function datosSankey(viaje: Viaje): DatosSankey {
  const nombreEtapa = (i: number) => (i === 0 ? 'Origen' : `Paso ${i}: ${viaje.pasos[i - 1].descripcion}`)
  const nodos = [nombreEtapa(0)]
  const enlaces: DatosSankey['enlaces'] = []
  viaje.pasos.forEach((p, i) => {
    const etapa = nombreEtapa(p.indice)
    nodos.push(etapa)
    // En una agrupación o una consulta entran todas las filas; en los demás pasos siguen las que quedan.
    const conservadas = rearmaFilas(p) ? p.filas_antes : Math.min(p.filas_antes, p.filas_despues)
    if (conservadas > 0) enlaces.push({ source: nombreEtapa(i), target: etapa, value: conservadas })
    const fuera = descartadas(p)
    if (fuera > 0) {
      const destino = `Descartadas en el paso ${p.indice}`
      nodos.push(destino)
      enlaces.push({ source: nombreEtapa(i), target: destino, value: fuera })
    }
  })
  return { nodos, enlaces }
}

/** "Paso 2: Filtrar..." pasa a "Paso 2"; "Descartadas en el paso 2" pasa a "Descartadas 2". */
export function etiquetaCorta(nombre: string): string {
  const paso = /^(Paso \d+):/.exec(nombre)
  if (paso) return paso[1]
  const fuera = /^Descartadas en el paso (\d+)$/.exec(nombre)
  return fuera ? `Descartadas ${fuera[1]}` : nombre
}

/** Opacidad de los enlaces del Sankey; con estos valores azul y gris superan 3:1 contra el fondo (WCAG 1.4.11). */
export const OPACIDAD_ENLACES = 0.8
export const OPACIDAD_DESCARTADAS = 0.85

const FUENTE = 'system-ui, -apple-system, "Segoe UI", sans-serif'

/** Texto de lectores para el Sankey (el lienzo no se puede leer). */
export function descripcionSankey(viaje: Viaje): string {
  const fuera = viaje.pasos.reduce((total, p) => total + descartadas(p), 0)
  return `Diagrama de flujo de filas por paso: ${viaje.pasos.length} ${viaje.pasos.length === 1 ? 'paso' : 'pasos'}, ${formatearNumero(fuera)} filas descartadas en total. Use «Ver como tabla» para leer los valores.`
}

/** Pasos desde los que el nombre completo ya no cabe entre las columnas del Sankey y se pisan. */
const PASOS_CON_ETIQUETA_LARGA = 3

/**
 * Opciones del Sankey. Las filas conservadas usan el color de las series; las descartadas, un gris oscuro (`descartadas`), y también se distinguen por su nombre (el color no es la única señal).
 */
export function opcionesSankey(datos: DatosSankey, paleta: Paleta, estrecho: boolean): EChartsCoreOption {
  // Etiqueta corta ("Paso 1") en celular o con muchos pasos; el nombre completo está en la lista,
  // en el tooltip y en «Ver como tabla».
  const corta = estrecho || datos.nodos.filter((n) => n.startsWith('Paso ')).length > PASOS_CON_ETIQUETA_LARGA
  return {
    tooltip: {
      trigger: 'item',
      // Texto dibujado en el lienzo: no inserta HTML ni estilos en la página.
      renderMode: 'richText',
      backgroundColor: paleta.superficie,
      borderColor: paleta.base,
      borderWidth: 1,
      textStyle: { color: paleta.texto, fontFamily: FUENTE, fontSize: 13 },
    },
    series: [
      {
        type: 'sankey',
        orient: 'horizontal',
        left: 8,
        // En celular las etiquetas son cortas ("Paso 1"); el nombre completo sale al tocar y en la tabla.
        right: estrecho ? 88 : 160,
        top: 8,
        bottom: 8,
        nodeWidth: 14,
        nodeGap: 12,
        draggable: false,
        emphasis: { focus: 'adjacency' },
        data: datos.nodos.map((name) => ({
          name,
          itemStyle: {
            color: name.startsWith('Descartadas') ? paleta.descartadas : paleta.serie,
            borderColor: paleta.superficie,
            borderWidth: 1,
          },
        })),
        links: datos.enlaces.map((e) =>
          e.target.startsWith('Descartadas') ? { ...e, lineStyle: { color: paleta.descartadas, opacity: OPACIDAD_DESCARTADAS } } : e,
        ),
        lineStyle: { color: 'source', opacity: OPACIDAD_ENLACES, curveness: 0.5 },
        label: {
          color: paleta.texto,
          // Halo del color del fondo: las etiquetas quedan encima de los enlaces y sin él no llegan a
          // 4,5:1 en modo oscuro.
          textBorderColor: paleta.superficie,
          textBorderWidth: 3,
          fontFamily: FUENTE,
          fontSize: 12,
          overflow: 'truncate',
          width: estrecho ? 80 : 150,
          formatter: corta ? (p: { name: string }) => etiquetaCorta(p.name) : '{b}',
        },
      },
    ],
  }
}

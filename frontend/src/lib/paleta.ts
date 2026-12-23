// Colores de los gráficos. Los valores viven en index.css como variables (modo claro y oscuro);
// aquí se leen para pasarlos a ECharts. PALETA_CLARA y PALETA_OSCURA repiten esos valores y una
// prueba comprueba que coinciden con index.css.

export interface Paleta {
  /** Color de la serie (slot 1). */
  serie: string
  /** Fondo del gráfico. */
  superficie: string
  texto: string
  textoSecundario: string
  cuadricula: string
  /** Eje o línea base. */
  base: string
  /** Filas descartadas del Sankey: gris con contraste mínimo 3:1 contra la superficie. */
  descartadas: string
}

export const PALETA_CLARA: Paleta = {
  serie: '#257de0',
  superficie: '#ffffff',
  texto: '#191919',
  textoSecundario: '#666666',
  cuadricula: '#e7e7e7',
  base: '#c2c2c2',
  descartadas: '#767676',
}

export const PALETA_OSCURA: Paleta = {
  serie: '#338ced',
  superficie: '#191919',
  texto: '#efefef',
  textoSecundario: '#9c9c9c',
  cuadricula: '#303030',
  base: '#474747',
  descartadas: '#8a8a8a',
}

export const VARIABLES_CSS: Record<keyof Paleta, string> = {
  serie: '--grafico-serie',
  superficie: '--grafico-superficie',
  texto: '--grafico-texto',
  textoSecundario: '--grafico-texto-secundario',
  cuadricula: '--grafico-cuadricula',
  base: '--grafico-base',
  descartadas: '--grafico-descartadas',
}

/** Lee la paleta vigente de las variables CSS del elemento. */
export function leerPaleta(elemento: Element): Paleta {
  const estilo = getComputedStyle(elemento)
  const paleta = { ...PALETA_CLARA }
  for (const clave of Object.keys(VARIABLES_CSS) as (keyof Paleta)[]) {
    const valor = estilo.getPropertyValue(VARIABLES_CSS[clave]).trim()
    if (valor !== '') paleta[clave] = valor
  }
  return paleta
}

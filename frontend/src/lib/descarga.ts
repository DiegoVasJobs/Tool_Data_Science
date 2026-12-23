// Ayudas para guardar archivos desde el navegador. Todo ocurre en la computadora: no hay peticiones externas.

/** Nombre de archivo de una cabecera `Content-Disposition` (`filename*` UTF-8 tiene prioridad). Null si no viene. */
export function nombreDeContentDisposition(cabecera: string | null): string | null {
  if (!cabecera) return null
  const extendido = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(cabecera)
  if (extendido) {
    try {
      return limpiarNombre(decodeURIComponent(extendido[1].trim()))
    } catch {
      // Codificación inválida: se prueba con el nombre simple.
    }
  }
  const simple = /filename\s*=\s*(?:"([^"]*)"|([^;]+))/i.exec(cabecera)
  const valor = simple ? (simple[1] ?? simple[2]).trim() : ''
  return valor ? limpiarNombre(valor) : null
}

/** Quita separadores de ruta y caracteres no permitidos en nombres de archivo de Windows. */
export function limpiarNombre(nombre: string): string {
  // eslint-disable-next-line no-control-regex
  const limpio = nombre.replace(/[\\/:*?"<>|\u0000-\u001f]+/g, '_').trim()
  return limpio === '' ? 'descarga' : limpio
}

/** `<archivo sin extensión>_<sufijo>.<extensión>`; ejemplo: `ventas.csv` + `barras` + `png` -> `ventas_barras.png`. */
export function nombreDescarga(archivo: string, sufijo: string, extension: string): string {
  const base = archivo.replace(/\.[^./\\]{1,8}$/, '')
  return limpiarNombre(`${base}_${sufijo}.${extension}`)
}

/** Convierte una URL `data:` en base64 (la que da ECharts) en un Blob, sin usar `fetch` (la CSP no lo permite). */
export function blobDeDataUrl(url: string): Blob {
  const coincide = /^data:([^;,]+);base64,(.*)$/s.exec(url)
  if (!coincide) throw new ErrorDescarga('Formato de imagen no válido.')
  const binario = atob(coincide[2])
  const bytes = new Uint8Array(binario.length)
  for (let i = 0; i < binario.length; i++) bytes[i] = binario.charCodeAt(i)
  return new Blob([bytes], { type: coincide[1] })
}

/** Error con un mensaje propio, pensado para mostrarse tal cual a la persona usuaria. */
export class ErrorDescarga extends Error {
  constructor(mensaje: string) {
    super(mensaje)
    this.name = 'ErrorDescarga'
  }
}

/** Tiempo que el enlace `blob:` sigue vivo después del clic: algunos navegadores leen el Blob mientras descargan. */
export const RETRASO_REVOCAR_MS = 10_000

/** Guarda un Blob con un enlace `blob:` que se crea al momento y se libera pasado `RETRASO_REVOCAR_MS`. */
export function guardarArchivo(blob: Blob, nombre: string): void {
  const url = URL.createObjectURL(blob)
  const enlace = document.createElement('a')
  enlace.href = url
  enlace.download = nombre
  enlace.hidden = true
  document.body.append(enlace)
  enlace.click()
  enlace.remove()
  // El temporizador se dispara una sola vez y no depende de ningún componente.
  setTimeout(() => URL.revokeObjectURL(url), RETRASO_REVOCAR_MS)
}

/** Lo que un gráfico sabe entregar para guardarse; `fondo` es el color de la superficie. */
export interface ExportadorGrafico {
  /** Imagen PNG como URL `data:` (doble resolución). */
  png: (fondo: string) => string
  /** Imagen SVG como texto. */
  svg: (fondo: string) => string
}

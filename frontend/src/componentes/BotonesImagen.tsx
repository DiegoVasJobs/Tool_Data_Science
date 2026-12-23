import type { RefObject } from 'react'
import { useDescarga } from '../hooks/useDescarga.ts'
import { usePaleta } from '../hooks/usePaleta.ts'
import { blobDeDataUrl, ErrorDescarga, nombreDescarga, type ExportadorGrafico } from '../lib/descarga.ts'
import { MensajeError } from './Estado.tsx'

/** Botones para guardar el gráfico visible como PNG o SVG. `nombreBase` es el archivo de origen; `tipo`, el gráfico. */
export function BotonesImagen({
  exportador,
  nombreBase,
  tipo,
}: {
  exportador: RefObject<ExportadorGrafico | null>
  nombreBase: string
  tipo: string
}) {
  const { superficie } = usePaleta()
  const { ocupado, error, descargar } = useDescarga()

  function guardar(extension: 'png' | 'svg') {
    if (ocupado) return
    void descargar(async () => {
      const lienzo = exportador.current
      if (!lienzo) throw new ErrorDescarga('El gráfico todavía no está listo. Espere un momento e intente de nuevo.')
      const blob =
        extension === 'png'
          ? blobDeDataUrl(lienzo.png(superficie))
          : new Blob([lienzo.svg(superficie)], { type: 'image/svg+xml' })
      return { blob, nombre: nombreDescarga(nombreBase, tipo, extension) }
    })
  }

  return (
    <div className="acciones-imagen">
      <button type="button" className="boton boton-secundario" aria-disabled={ocupado} onClick={() => guardar('png')}>
        Descargar PNG
      </button>
      <button type="button" className="boton boton-secundario" aria-disabled={ocupado} onClick={() => guardar('svg')}>
        Descargar SVG
      </button>
      {error && <MensajeError error={error} />}
    </div>
  )
}

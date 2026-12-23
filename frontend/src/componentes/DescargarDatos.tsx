import { useEffect, useId, useRef, useState } from 'react'
import { api } from '../api/cliente.ts'
import type { FormatoExportacion } from '../api/tipos.ts'
import { useDescarga } from '../hooks/useDescarga.ts'
import { nombreDescarga } from '../lib/descarga.ts'
import { Cargando, MensajeError } from './Estado.tsx'

const FORMATOS: { id: FormatoExportacion; etiqueta: string }[] = [
  { id: 'csv', etiqueta: 'CSV' },
  { id: 'parquet', etiqueta: 'Parquet' },
  { id: 'xlsx', etiqueta: 'Excel' },
]

/** Desde estas filas, preparar un Excel puede tardar varios segundos. */
const FILAS_EXCEL_LENTO = 200_000
const NOTA_EXCEL = 'Excel con muchas filas puede tardar varios segundos. CSV o Parquet son más rápidos.'

/** Guarda las filas del paso mostrado (`filas` de ellas) en CSV, Parquet o Excel. */
export function DescargarDatos({
  paso,
  nombreArchivo,
  filas,
}: {
  paso: number | undefined
  nombreArchivo: string
  filas: number
}) {
  const [formato, setFormato] = useState<FormatoExportacion>('csv')
  const { ocupado, error, descargar, cancelar } = useDescarga()
  const idFormato = useId()
  const idNota = useId()
  const botonDescargar = useRef<HTMLButtonElement>(null)
  // El foco estuvo en «Cancelar» durante esta descarga: si termina sola, el botón desaparece.
  const focoEnCancelar = useRef(false)
  const avisarExcel = formato === 'xlsx' && filas > FILAS_EXCEL_LENTO

  useEffect(() => {
    if (ocupado) return
    // Al terminar (bien o con error), si el foco quedó en el cuerpo de la página porque
    // «Cancelar» se quitó, vuelve al botón de descarga en vez de perderse.
    const perdido = document.activeElement === null || document.activeElement === document.body
    if (focoEnCancelar.current && perdido) botonDescargar.current?.focus()
    focoEnCancelar.current = false
  }, [ocupado])

  function iniciar() {
    if (ocupado) return
    const sufijo = paso ? `paso_${paso}` : 'datos'
    void descargar((senal) => api.exportar(formato, paso, nombreDescarga(nombreArchivo, sufijo, formato), senal))
  }

  function cancelarYVolver() {
    cancelar()
    // El botón «Cancelar» desaparece: el foco vuelve al botón de descarga.
    botonDescargar.current?.focus()
  }

  return (
    <div className="descarga-datos">
      <form className="descarga-datos-controles" aria-label="Descargar datos" onSubmit={(e) => e.preventDefault()}>
        <div className="campo">
          <label htmlFor={idFormato}>Formato</label>
          <select id={idFormato} value={formato} onChange={(e) => setFormato(e.target.value as FormatoExportacion)}>
            {FORMATOS.map((f) => (
              <option key={f.id} value={f.id}>
                {f.etiqueta}
              </option>
            ))}
          </select>
        </div>
        <button
          ref={botonDescargar}
          type="button"
          className="boton boton-secundario"
          aria-disabled={ocupado}
          aria-describedby={avisarExcel ? idNota : undefined}
          onClick={iniciar}
        >
          Descargar datos
        </button>
      </form>
      {/* Con Excel el espacio de la nota se reserva siempre, para que el contenido no se mueva si el paso cruza el límite. */}
      {formato === 'xlsx' && (
        <p id={avisarExcel ? idNota : undefined} className="nota nota-descarga">
          {avisarExcel ? NOTA_EXCEL : null}
        </p>
      )}
      {ocupado && (
        <div className="descarga-preparando">
          <Cargando texto="Preparando la descarga…" />
          <button
            type="button"
            className="boton boton-secundario"
            onClick={cancelarYVolver}
            onFocus={() => (focoEnCancelar.current = true)}
          >
            Cancelar
          </button>
        </div>
      )}
      {error && <MensajeError error={error} />}
    </div>
  )
}

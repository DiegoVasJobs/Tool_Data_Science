import { useState } from 'react'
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

/** Guarda las filas del paso mostrado en CSV, Parquet o Excel. */
export function DescargarDatos({ paso, nombreArchivo }: { paso: number | undefined; nombreArchivo: string }) {
  const [formato, setFormato] = useState<FormatoExportacion>('csv')
  const { ocupado, error, descargar } = useDescarga()

  function iniciar() {
    if (ocupado) return
    const sufijo = paso ? `paso_${paso}` : 'datos'
    void descargar((senal) => api.exportar(formato, paso, nombreDescarga(nombreArchivo, sufijo, formato), senal))
  }

  return (
    <div className="descarga-datos">
      <form className="descarga-datos-controles" aria-label="Descargar datos" onSubmit={(e) => e.preventDefault()}>
        <div className="campo">
          <label htmlFor="d-formato">Formato</label>
          <select id="d-formato" value={formato} onChange={(e) => setFormato(e.target.value as FormatoExportacion)}>
            {FORMATOS.map((f) => (
              <option key={f.id} value={f.id}>
                {f.etiqueta}
              </option>
            ))}
          </select>
        </div>
        <button type="button" className="boton boton-secundario" aria-disabled={ocupado} onClick={iniciar}>
          Descargar datos
        </button>
      </form>
      {ocupado && <Cargando texto="Preparando la descarga…" />}
      {error && <MensajeError error={error} />}
    </div>
  )
}

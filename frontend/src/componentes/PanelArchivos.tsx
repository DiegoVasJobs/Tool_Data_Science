import { useState } from 'react'
import { api, type ErrorApi } from '../api/cliente.ts'
import type { Archivo } from '../api/tipos.ts'
import { useCarga } from '../hooks/useCarga.ts'
import { formatearTamano } from '../lib/formato.ts'
import { Cargando, MensajeError, Vacio } from './Estado.tsx'

const FORMATO: Record<Archivo['formato'], string> = {
  csv: 'CSV',
  tsv: 'TSV',
  json: 'JSON',
  jsonl: 'JSON por líneas',
  parquet: 'Parquet',
  feather: 'Feather',
  xlsx: 'Excel',
  sqlite: 'SQLite',
  duckdb: 'DuckDB',
}

interface Props {
  archivos: Archivo[] | null
  cargando: boolean
  error: ErrorApi | null
  abriendo: boolean
  /** Id del archivo abierto ahora. */
  abiertoId: string | null
  /** Hoja del archivo abierto (null si no es un Excel). */
  abiertaHoja: string | null
  plegado: boolean
  alActualizar: () => void
  alAbrir: (archivo: Archivo, hoja?: string) => void
  alPlegar: () => void
}

export function PanelArchivos({
  archivos,
  cargando,
  error,
  abriendo,
  abiertoId,
  abiertaHoja,
  plegado,
  alActualizar,
  alAbrir,
  alPlegar,
}: Props) {
  const [elegido, setElegido] = useState<string | null>(null)

  function alElegir(archivo: Archivo) {
    if (abriendo) return
    if (archivo.formato === 'xlsx') setElegido((actual) => (actual === archivo.id ? null : archivo.id))
    else {
      setElegido(null)
      alAbrir(archivo)
    }
  }

  return (
    <section className="panel" aria-labelledby="titulo-archivos">
      <div className="panel-cabecera">
        <h2 id="titulo-archivos">Archivos</h2>
        <button
          type="button"
          className="boton boton-secundario"
          aria-disabled={cargando}
          onClick={() => !cargando && alActualizar()}
        >
          Actualizar
        </button>
        <button
          type="button"
          className="boton boton-secundario solo-celular"
          aria-expanded={!plegado}
          aria-controls="cuerpo-archivos"
          onClick={alPlegar}
        >
          {plegado ? 'Mostrar lista' : 'Ocultar lista'}
        </button>
      </div>
      <div id="cuerpo-archivos" className="panel-cuerpo" data-plegado={plegado}>
        {cargando && archivos === null && <Cargando texto="Cargando archivos…" />}
        {error && <MensajeError error={error} />}
        {archivos !== null && archivos.length === 0 && (
          <Vacio>
            No hay archivos. Copie archivos CSV, Excel o Parquet en la carpeta datos y pulse Actualizar.
          </Vacio>
        )}
        {archivos !== null && archivos.length > 0 && (
          <ul className="lista-archivos">
            {archivos.map((archivo) => (
              <li key={archivo.id}>
                <button
                  type="button"
                  className="archivo"
                  aria-disabled={abriendo}
                  aria-current={archivo.id === abiertoId ? 'true' : undefined}
                  aria-expanded={archivo.formato === 'xlsx' ? elegido === archivo.id : undefined}
                  onClick={() => alElegir(archivo)}
                >
                  <span className="archivo-nombre">{archivo.nombre}</span>
                  <span className="archivo-meta">
                    {archivo.carpeta} · {FORMATO[archivo.formato]} · {formatearTamano(archivo.tamano_bytes)}
                    {archivo.id === abiertoId && ` · Abierto${abiertaHoja !== null ? ` · Hoja ${abiertaHoja}` : ''}`}
                  </span>
                </button>
                {elegido === archivo.id && (
                  <SelectorHoja
                    archivo={archivo}
                    abriendo={abriendo}
                    abiertaHoja={archivo.id === abiertoId ? abiertaHoja : null}
                    alAbrir={alAbrir}
                  />
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}

function SelectorHoja({
  archivo,
  abriendo,
  abiertaHoja,
  alAbrir,
}: {
  archivo: Archivo
  abriendo: boolean
  /** Hoja abierta de este archivo, si este archivo es el abierto. */
  abiertaHoja: string | null
  alAbrir: (archivo: Archivo, hoja?: string) => void
}) {
  const hojas = useCarga(`hojas:${archivo.id}`, (senal) => api.tablas(archivo.id, senal))
  const [hoja, setHoja] = useState<string | null>(null)
  const actual = hoja ?? hojas.datos?.[0] ?? ''

  if (hojas.error) return <MensajeError error={hojas.error} alReintentar={hojas.recargar} />
  if (hojas.datos === null) return <Cargando texto="Cargando hojas…" />
  return (
    <div className="selector-hoja">
      <label htmlFor={`hoja-${archivo.id}`}>Hoja</label>
      <select
        id={`hoja-${archivo.id}`}
        aria-label={`Hoja de ${archivo.nombre}`}
        value={actual}
        onChange={(e) => setHoja(e.target.value)}
      >
        {hojas.datos.map((nombre) => (
          <option key={nombre} value={nombre}>
            {nombre}
            {nombre === abiertaHoja && ' (abierta)'}
          </option>
        ))}
      </select>
      <button
        type="button"
        className="boton"
        aria-disabled={abriendo || actual === ''}
        onClick={() => !abriendo && actual !== '' && alAbrir(archivo, actual)}
      >
        Abrir
      </button>
    </div>
  )
}

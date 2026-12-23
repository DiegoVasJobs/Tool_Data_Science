import { useId, useState } from 'react'
import { api, type ErrorApi } from '../api/cliente.ts'
import type { Archivo } from '../api/tipos.ts'
import { useAnunciarCuando } from '../hooks/useAnunciar.ts'
import { useCarga } from '../hooks/useCarga.ts'
import { etiquetaTabla, formatearTamano } from '../lib/formato.ts'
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
  /** Hoja o tabla del archivo abierto (null si su formato no tiene). */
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

  const idTitulo = useId()
  const idCuerpo = useId()

  function alElegir(archivo: Archivo) {
    if (abriendo) return
    if (etiquetaTabla(archivo.formato) !== null) setElegido((actual) => (actual === archivo.id ? null : archivo.id))
    else {
      setElegido(null)
      alAbrir(archivo)
    }
  }

  return (
    <section className="panel" aria-labelledby={idTitulo}>
      <div className="panel-cabecera">
        <h2 id={idTitulo}>Archivos</h2>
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
          aria-controls={idCuerpo}
          onClick={alPlegar}
        >
          {plegado ? 'Mostrar lista' : 'Ocultar lista'}
        </button>
      </div>
      <div id={idCuerpo} className="panel-cuerpo" data-plegado={plegado}>
        {cargando && archivos === null && <Cargando texto="Cargando archivos…" />}
        {error && <MensajeError error={error} />}
        {archivos !== null && archivos.length === 0 && (
          <Vacio>
            No hay archivos. Copie en la carpeta datos archivos CSV, Excel, Parquet, JSON, SQLite u otros formatos compatibles y pulse Actualizar.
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
                  aria-expanded={etiquetaTabla(archivo.formato) !== null ? elegido === archivo.id : undefined}
                  onClick={() => alElegir(archivo)}
                >
                  <span className="archivo-nombre">{archivo.nombre}</span>
                  <span className="archivo-meta">
                    {archivo.carpeta} · {FORMATO[archivo.formato]} · {formatearTamano(archivo.tamano_bytes)}
                    {archivo.id === abiertoId && ` · Abierto${abiertaHoja !== null ? ` · ${etiquetaTabla(archivo.formato) ?? 'Hoja'} ${abiertaHoja}` : ''}`}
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
  const etiqueta = etiquetaTabla(archivo.formato) ?? 'Hoja'
  useAnunciarCuando(hojas.datos !== null ? `${etiqueta === 'Hoja' ? 'Hojas' : 'Tablas'} listas: ${hojas.datos.length}` : null)

  if (hojas.error) return <MensajeError error={hojas.error} alReintentar={hojas.recargar} />
  if (hojas.datos === null) return <Cargando texto={`Cargando ${etiqueta === 'Hoja' ? 'hojas' : 'tablas'}…`} />
  return (
    <div className="selector-hoja">
      <label htmlFor={`hoja-${archivo.id}`}>{etiqueta}</label>
      <select
        id={`hoja-${archivo.id}`}
        aria-label={`${etiqueta} de ${archivo.nombre}`}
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

import { useState } from 'react'
import { api } from '../api/cliente.ts'
import type { Archivo } from '../api/tipos.ts'
import { useCarga } from '../hooks/useCarga.ts'
import { formatearTamano } from '../lib/formato.ts'
import { Cargando, MensajeError, Vacio } from './Estado.tsx'
import type { ErrorApi } from '../api/cliente.ts'

const FORMATO: Record<Archivo['formato'], string> = { csv: 'CSV', xlsx: 'Excel', parquet: 'Parquet' }

interface Props {
  archivos: Archivo[] | null
  cargando: boolean
  error: ErrorApi | null
  abriendo: boolean
  /** Id del archivo abierto ahora. */
  abiertoId: string | null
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
  plegado,
  alActualizar,
  alAbrir,
  alPlegar,
}: Props) {
  const [elegido, setElegido] = useState<string | null>(null)

  function alElegir(archivo: Archivo) {
    if (archivo.formato === 'xlsx') setElegido((actual) => (actual === archivo.id ? null : archivo.id))
    else alAbrir(archivo)
  }

  return (
    <section className="panel" aria-labelledby="titulo-archivos">
      <div className="panel-cabecera">
        <h2 id="titulo-archivos">Archivos</h2>
        <button type="button" className="boton boton-secundario" onClick={alActualizar} disabled={cargando}>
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
                  disabled={abriendo}
                  aria-current={archivo.id === abiertoId ? 'true' : undefined}
                  aria-expanded={archivo.formato === 'xlsx' ? elegido === archivo.id : undefined}
                  onClick={() => alElegir(archivo)}
                >
                  <span className="archivo-nombre">{archivo.nombre}</span>
                  <span className="archivo-meta">
                    {archivo.carpeta} · {FORMATO[archivo.formato]} · {formatearTamano(archivo.tamano_bytes)}
                    {archivo.id === abiertoId && ' · Abierto'}
                  </span>
                </button>
                {elegido === archivo.id && (
                  <SelectorHoja archivo={archivo} abriendo={abriendo} alAbrir={alAbrir} />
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
  alAbrir,
}: {
  archivo: Archivo
  abriendo: boolean
  alAbrir: (archivo: Archivo, hoja?: string) => void
}) {
  const hojas = useCarga(`hojas:${archivo.id}`, (senal) => api.hojas(archivo.id, senal))
  const [hoja, setHoja] = useState<string | null>(null)
  const actual = hoja ?? hojas.datos?.[0] ?? ''

  if (hojas.error) return <MensajeError error={hojas.error} alReintentar={hojas.recargar} />
  if (hojas.datos === null) return <Cargando texto="Cargando hojas…" />
  return (
    <div className="selector-hoja">
      <label htmlFor={`hoja-${archivo.id}`}>Hoja</label>
      <select id={`hoja-${archivo.id}`} value={actual} onChange={(e) => setHoja(e.target.value)}>
        {hojas.datos.map((nombre) => (
          <option key={nombre} value={nombre}>
            {nombre}
          </option>
        ))}
      </select>
      <button
        type="button"
        className="boton"
        disabled={abriendo || actual === ''}
        onClick={() => alAbrir(archivo, actual)}
      >
        Abrir
      </button>
    </div>
  )
}

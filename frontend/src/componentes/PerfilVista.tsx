import { useEffect, useRef, useState } from 'react'
import { api } from '../api/cliente.ts'
import type { PerfilColumna } from '../api/tipos.ts'
import { useAnunciar, useAnunciarCuando } from '../hooks/useAnunciar.ts'
import { useCarga } from '../hooks/useCarga.ts'
import {
  ETIQUETA_TIPO,
  formatearCelda,
  formatearDecimal,
  formatearEntero,
  formatearPorcentaje,
  formatearUnicos,
} from '../lib/formato.ts'
import { AvisoTardanza, Cargando, MensajeError } from './Estado.tsx'
import { MiniHistograma } from './MiniHistograma.tsx'

/** Tarjetas que se dibujan primero y cada vez que se pide más: con cientos de columnas, dibujarlas todas bloqueaba la página. */
const LOTE_TARJETAS = 50

/** `paso`: paso del viaje que se perfila (sin valor, el último). */
export function PerfilVista({ paso }: { paso?: number }) {
  const carga = useCarga(`perfil:${paso ?? 0}`, (senal) => api.perfil(paso, senal))
  useAnunciarCuando(carga.datos !== null ? 'Perfil listo' : null)
  const anunciar = useAnunciar()
  // La vista se remonta al cambiar de archivo o de paso (`key` en `Pestanas`), así que la cantidad vuelve a un lote.
  const [visibles, setVisibles] = useState(LOTE_TARJETAS)
  const lista = useRef<HTMLUListElement>(null)
  const primeraNueva = useRef<number | null>(null)
  useEffect(() => {
    // Tras mostrar más columnas, el foco pasa al título de la primera tarjeta nueva.
    if (primeraNueva.current === null) return
    lista.current?.children[primeraNueva.current]?.querySelector('h3')?.focus()
    primeraNueva.current = null
  }, [visibles])
  if (carga.error) return <MensajeError error={carga.error} alReintentar={carga.recargar} />
  if (carga.datos === null)
    return (
      <>
        <Cargando texto="Calculando el perfil de las columnas…" />
        <AvisoTardanza />
      </>
    )
  const { filas, columnas } = carga.datos
  const quedan = columnas.length - visibles
  return (
    <>
      <ul className="rejilla-perfil" aria-label="Perfil de cada columna" ref={lista}>
        {columnas.slice(0, visibles).map((columna) => (
          <li key={columna.nombre}>
            <TarjetaColumna columna={columna} filas={filas} />
          </li>
        ))}
      </ul>
      {quedan > 0 && (
        <button
          type="button"
          className="boton boton-secundario mas-columnas"
          onClick={() => {
            primeraNueva.current = visibles
            setVisibles(visibles + LOTE_TARJETAS)
            // El foco va a la primera tarjeta nueva; el anuncio dice cuántas se ven ahora.
            const total = columnas.length
            anunciar(`Se muestran ${formatearEntero(Math.min(visibles + LOTE_TARJETAS, total))} de ${formatearEntero(total)} columnas.`)
          }}
        >
          Mostrar {Math.min(LOTE_TARJETAS, quedan)} columnas más (quedan {formatearEntero(quedan)})
        </button>
      )}
    </>
  )
}

function TarjetaColumna({ columna, filas }: { columna: PerfilColumna; filas: number }) {
  const numerica = columna.tipo === 'entero' || columna.tipo === 'decimal'
  const conRango = numerica || columna.tipo === 'fecha'
  return (
    <article className="tarjeta">
      <header className="tarjeta-cabecera">
        <h3 tabIndex={-1}>{columna.nombre}</h3>
        <span className="etiqueta">{ETIQUETA_TIPO[columna.tipo]}</span>
      </header>
      <dl className="datos">
        <div>
          <dt>Vacíos</dt>
          <dd>
            {formatearEntero(columna.nulos)} ({formatearPorcentaje(columna.nulos, filas)})
          </dd>
        </div>
        <div>
          <dt>Valores distintos</dt>
          <dd>
            {formatearUnicos(columna.unicos, columna.unicos_aproximado)}
            {columna.unicos_aproximado && ' (aproximado)'}
          </dd>
        </div>
        {conRango && (
          <>
            <div>
              <dt>Mínimo</dt>
              <dd>{formatearCelda(columna.min, columna.tipo) ?? '—'}</dd>
            </div>
            <div>
              <dt>Máximo</dt>
              <dd>{formatearCelda(columna.max, columna.tipo) ?? '—'}</dd>
            </div>
          </>
        )}
        {numerica && columna.media !== null && (
          <div>
            <dt>Promedio</dt>
            <dd>{formatearDecimal(columna.media)}</dd>
          </div>
        )}
      </dl>
      {columna.histograma && <MiniHistograma histograma={columna.histograma} />}
      {columna.frecuentes && columna.frecuentes.length > 0 && <Frecuentes columna={columna} />}
    </article>
  )
}

function Frecuentes({ columna }: { columna: PerfilColumna }) {
  const lista = columna.frecuentes ?? []
  const mayor = Math.max(...lista.map((f) => f.conteo), 1)
  return (
    <div>
      <h4 className="subtitulo">Valores más frecuentes</h4>
      {columna.frecuentes_aproximado && (
        <p className="nota">Valores elegidos de forma aproximada; los conteos son exactos.</p>
      )}
      <ul className="frecuentes">
        {lista.map((f, i) => {
          const texto = formatearCelda(f.valor, columna.tipo) ?? '(vacío)'
          return (
            <li key={i} className="frecuente">
              <span className="frecuente-valor">{texto}</span>
              <span className="barra" aria-hidden="true">
                <span className="barra-relleno" style={{ width: `${(f.conteo / mayor) * 100}%` }} />
              </span>
              <span className="frecuente-conteo">{formatearEntero(f.conteo)}</span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

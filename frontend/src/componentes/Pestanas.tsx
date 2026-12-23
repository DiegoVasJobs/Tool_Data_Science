import { useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import type { InfoArchivo } from '../api/tipos.ts'
import { AnunciosContexto, useAnunciar } from '../hooks/useAnunciar.ts'
import { GraficosVista } from './GraficosVista.tsx'
import { PerfilVista } from './PerfilVista.tsx'
import { TablaDatos } from './TablaDatos.tsx'
import { ViajeVista, type PropsViaje } from './ViajeVista.tsx'

/** Anunciador de un panel oculto: no dice nada, para que sus cargas no pisen el anuncio de la pestaña visible. */
const SILENCIO = () => undefined

const PESTANAS = [
  { id: 'tabla', etiqueta: 'Tabla' },
  { id: 'perfil', etiqueta: 'Perfil' },
  { id: 'graficos', etiqueta: 'Gráficos' },
  { id: 'viaje', etiqueta: 'Viaje' },
] as const

type IdPestana = (typeof PESTANAS)[number]['id']

interface Props {
  /** Forma del paso mostrado (columnas y filas); las pestañas Tabla, Perfil y Gráficos la usan. */
  info: InfoArchivo
  /** Paso que se pide al servidor; sin valor, el último. Al cambiar se reinician Tabla, Perfil y Gráficos, pero cada una solo cuando se muestra. */
  paso: number | undefined
  viaje: PropsViaje
}

interface PropsPanel {
  activo: boolean
  info: InfoArchivo
  paso: number | undefined
  children: (info: InfoArchivo, paso: number | undefined) => ReactNode
}

/**
 * Guarda el paso con el que se cargó el panel y solo lo actualiza cuando el panel está activo.
 * Un panel oculto no cambia de paso, así que no repite sus peticiones ni pierde su página y orden.
 */
function PanelDelPaso({ activo, info, paso, children }: PropsPanel) {
  const [visto, setVisto] = useState({ info, paso })
  if (activo && (visto.paso !== paso || visto.info !== info)) setVisto({ info, paso })
  return <>{children(visto.info, visto.paso)}</>
}

/** Pestañas con el patrón WAI-ARIA: flechas, Inicio y Fin; cada panel se crea al visitarlo. */
export function Pestanas({ info, paso, viaje }: Props) {
  const anunciar = useAnunciar()
  const [activa, setActiva] = useState<IdPestana>('tabla')
  const [visitadas, setVisitadas] = useState<IdPestana[]>(['tabla'])
  const botones = useRef<(HTMLButtonElement | null)[]>([])

  function ir(indice: number) {
    const { id } = PESTANAS[indice]
    setActiva(id)
    setVisitadas((v) => (v.includes(id) ? v : [...v, id]))
    botones.current[indice]?.focus()
  }

  function alTeclear(evento: KeyboardEvent, indice: number) {
    const total = PESTANAS.length
    const destino =
      evento.key === 'ArrowRight' ? (indice + 1) % total
      : evento.key === 'ArrowLeft' ? (indice - 1 + total) % total
      : evento.key === 'Home' ? 0
      : evento.key === 'End' ? total - 1
      : null
    if (destino === null) return
    evento.preventDefault()
    ir(destino)
  }

  return (
    <div>
      <div role="tablist" aria-label="Vistas del archivo" className="pestanas">
        {PESTANAS.map((p, i) => (
          <button
            key={p.id}
            ref={(el) => {
              botones.current[i] = el
            }}
            type="button"
            role="tab"
            id={`pestana-${p.id}`}
            aria-selected={activa === p.id}
            aria-controls={`panel-${p.id}`}
            tabIndex={activa === p.id ? 0 : -1}
            className="pestana"
            onClick={() => ir(i)}
            onKeyDown={(e) => alTeclear(e, i)}
          >
            {p.etiqueta}
          </button>
        ))}
      </div>
      {PESTANAS.map((p) => (
        <div
          key={p.id}
          role="tabpanel"
          id={`panel-${p.id}`}
          aria-labelledby={`pestana-${p.id}`}
          hidden={activa !== p.id}
          // Sin contenido enfocable (Perfil), el panel entra en el orden de Tab (guía WAI-ARIA de pestañas).
          tabIndex={p.id === 'perfil' ? 0 : undefined}
          className="panel-pestana"
        >
          {/* Un panel oculto sigue cargando (por ejemplo, al elegir otro paso), pero no anuncia. */}
          <AnunciosContexto.Provider value={activa === p.id ? anunciar : SILENCIO}>
            {visitadas.includes(p.id) && p.id === 'tabla' && (
              <PanelDelPaso activo={activa === p.id} info={info} paso={paso}>
                {(i, s) => <TablaDatos key={s ?? 0} info={i} paso={s} />}
              </PanelDelPaso>
            )}
            {visitadas.includes(p.id) && p.id === 'perfil' && (
              <PanelDelPaso activo={activa === p.id} info={info} paso={paso}>
                {(_i, s) => <PerfilVista key={s ?? 0} paso={s} />}
              </PanelDelPaso>
            )}
            {visitadas.includes(p.id) && p.id === 'graficos' && (
              <PanelDelPaso activo={activa === p.id} info={info} paso={paso}>
                {(i, s) => <GraficosVista key={s ?? 0} info={i} paso={s} />}
              </PanelDelPaso>
            )}
            {visitadas.includes(p.id) && p.id === 'viaje' && <ViajeVista {...viaje} />}
          </AnunciosContexto.Provider>
        </div>
      ))}
    </div>
  )
}

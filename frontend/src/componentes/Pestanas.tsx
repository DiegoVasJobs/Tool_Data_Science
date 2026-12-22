import { useRef, useState, type KeyboardEvent } from 'react'
import type { InfoArchivo } from '../api/tipos.ts'
import { GraficosVista } from './GraficosVista.tsx'
import { PerfilVista } from './PerfilVista.tsx'
import { TablaDatos } from './TablaDatos.tsx'

const PESTANAS = [
  { id: 'tabla', etiqueta: 'Tabla' },
  { id: 'perfil', etiqueta: 'Perfil' },
  { id: 'graficos', etiqueta: 'Gráficos' },
] as const

type IdPestana = (typeof PESTANAS)[number]['id']

/** Pestañas con el patrón WAI-ARIA: flechas, Inicio y Fin; cada panel se crea al visitarlo. */
export function Pestanas({ info }: { info: InfoArchivo }) {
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
          className="panel-pestana"
        >
          {visitadas.includes(p.id) && p.id === 'tabla' && <TablaDatos info={info} />}
          {visitadas.includes(p.id) && p.id === 'perfil' && <PerfilVista />}
          {visitadas.includes(p.id) && p.id === 'graficos' && <GraficosVista info={info} />}
        </div>
      ))}
    </div>
  )
}

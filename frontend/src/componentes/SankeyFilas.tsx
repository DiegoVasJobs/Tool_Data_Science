import { lazy, Suspense, useMemo, useState } from 'react'
import type { Viaje } from '../api/tipos.ts'
import { useAnchoVentana } from '../hooks/useAnchoVentana.ts'
import { usePaleta } from '../hooks/usePaleta.ts'
import { formatearEntero } from '../lib/formato.ts'
import { esAnchoEstrecho } from '../lib/opcionesGrafico.ts'
import { datosSankey, descripcionSankey, filasFlujo, opcionesSankey } from '../lib/viaje.ts'
import { Cargando } from './Estado.tsx'

const LienzoEcharts = lazy(() => import('./LienzoEcharts.tsx'))

/** Filas conservadas y descartadas en cada paso, como diagrama de flujo o como tabla. */
export function SankeyFilas({ viaje }: { viaje: Viaje }) {
  const paleta = usePaleta()
  const estrecho = esAnchoEstrecho(useAnchoVentana())
  const [comoTabla, setComoTabla] = useState(false)
  const opciones = useMemo(() => opcionesSankey(datosSankey(viaje), paleta, estrecho), [viaje, paleta, estrecho])
  const flujo = filasFlujo(viaje)

  return (
    <figure className="figura-grafico">
      <div className="figura-cabecera">
        <h3>Filas que pasan por cada paso</h3>
        <button type="button" className="boton boton-secundario" onClick={() => setComoTabla((v) => !v)}>
          {comoTabla ? 'Ver gráfico' : 'Ver como tabla'}
        </button>
      </div>
      <div className="figura-cuerpo">
        {comoTabla ? (
          <div className="tabla-contenedor tabla-puntos" tabIndex={0} role="region" aria-label="Filas por paso, con desplazamiento">
            <table className="tabla">
              <caption className="solo-lectores">Filas que entran, siguen y se descartan en cada paso</caption>
              <thead>
                <tr>
                  <th scope="col">
                    <span className="orden">Paso</span>
                  </th>
                  <th scope="col" className="num">
                    <span className="orden">Entran</span>
                  </th>
                  <th scope="col" className="num">
                    <span className="orden">Siguen</span>
                  </th>
                  <th scope="col" className="num">
                    <span className="orden">Descartadas</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {flujo.map((f) => (
                  <tr key={f.etiqueta}>
                    <td>{f.etiqueta}</td>
                    <td className="num">{formatearEntero(f.antes)}</td>
                    <td className="num">{formatearEntero(f.conservadas)}</td>
                    <td className="num">{formatearEntero(f.descartadas)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Suspense fallback={<Cargando texto="Preparando el gráfico…" />}>
            <LienzoEcharts opciones={opciones} etiqueta={descripcionSankey(viaje)} className="lienzo-sankey" />
          </Suspense>
        )}
      </div>
    </figure>
  )
}

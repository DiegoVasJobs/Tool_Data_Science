import { lazy, Suspense, useMemo, useRef, useState } from 'react'
import type { Viaje } from '../api/tipos.ts'
import { useAnunciar } from '../hooks/useAnunciar.ts'
import { useAnchoVentana } from '../hooks/useAnchoVentana.ts'
import { usePaleta } from '../hooks/usePaleta.ts'
import { formatearEntero } from '../lib/formato.ts'
import { esAnchoEstrecho } from '../lib/opcionesGrafico.ts'
import { datosSankey, descripcionSankey, filasFlujo, opcionesSankey } from '../lib/viaje.ts'
import type { ExportadorGrafico } from '../lib/descarga.ts'
import { BotonesImagen } from './BotonesImagen.tsx'
import { Cargando } from './Estado.tsx'

const LienzoEcharts = lazy(() => import('./LienzoEcharts.tsx'))

/** Filas conservadas y descartadas en cada paso, como diagrama de flujo o como tabla. */
export function SankeyFilas({ viaje, nombreArchivo }: { viaje: Viaje; nombreArchivo: string }) {
  const paleta = usePaleta()
  const estrecho = esAnchoEstrecho(useAnchoVentana())
  const anunciar = useAnunciar()
  const [comoTabla, setComoTabla] = useState(false)
  const opciones = useMemo(() => opcionesSankey(datosSankey(viaje), paleta, estrecho), [viaje, paleta, estrecho])
  const flujo = filasFlujo(viaje)
  const exportador = useRef<ExportadorGrafico>(null)

  return (
    <figure className="figura-grafico">
      <div className="figura-cabecera">
        <h3>Filas que pasan por cada paso</h3>
        <div className="acciones-figura">
          <button
            type="button"
            className="boton boton-secundario"
            onClick={() => {
              setComoTabla(!comoTabla)
              anunciar(comoTabla ? 'Se muestra el gráfico' : 'Se muestra la tabla')
            }}
          >
            {comoTabla ? 'Ver gráfico' : 'Ver como tabla'}
          </button>
          {!comoTabla && <BotonesImagen exportador={exportador} nombreBase={nombreArchivo} tipo="filas_por_paso" />}
        </div>
      </div>
      <div className="figura-cuerpo">
        {comoTabla ? (
          <div className="tabla-contenedor tabla-puntos" tabIndex={0} role="region" aria-label="Filas por paso, con desplazamiento">
            <table className="tabla">
              <caption className="solo-lectores">Filas antes y después de cada paso, filas descartadas y qué pasó</caption>
              <thead>
                <tr>
                  <th scope="col">
                    <span className="orden">Paso</span>
                  </th>
                  <th scope="col" className="num">
                    <span className="orden">Filas antes</span>
                  </th>
                  <th scope="col" className="num">
                    <span className="orden">Filas después</span>
                  </th>
                  <th scope="col" className="num">
                    <span className="orden">Descartadas</span>
                  </th>
                  <th scope="col">
                    <span className="orden">Qué pasó</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {flujo.map((f) => (
                  <tr key={f.etiqueta}>
                    <th scope="row">{f.etiqueta}</th>
                    <td className="num">{formatearEntero(f.antes)}</td>
                    <td className="num">{formatearEntero(f.despues)}</td>
                    <td className="num">{formatearEntero(f.descartadas)}</td>
                    <td>{f.queSucedio}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Suspense fallback={<Cargando texto="Preparando el gráfico…" />}>
            <LienzoEcharts opciones={opciones} etiqueta={descripcionSankey(viaje)} className="lienzo-sankey" exportador={exportador} />
          </Suspense>
        )}
      </div>
    </figure>
  )
}

import { lazy, Suspense, useEffect, useId, useMemo, useRef, useState } from 'react'
import { api } from '../api/cliente.ts'
import type { Grafico, InfoArchivo, TipoColumna } from '../api/tipos.ts'
import { useAnunciar, useAnunciarCuando } from '../hooks/useAnunciar.ts'
import { useCarga } from '../hooks/useCarga.ts'
import { useAnchoVentana } from '../hooks/useAnchoVentana.ts'
import { usePaleta } from '../hooks/usePaleta.ts'
import { formatearCelda, formatearEntero } from '../lib/formato.ts'
import {
  ETIQUETA_AGREGACION,
  ETIQUETA_GRAFICO,
  TIPOS_GRAFICO,
  agregacionesPermitidas,
  columnasX,
  columnasY,
  esValido,
  explicarFalta,
  normalizarControles,
  usaYOpcional,
  type Controles,
} from '../lib/graficos.ts'
import type { ExportadorGrafico } from '../lib/descarga.ts'
import { construirOpciones, descripcionGrafico, etiquetaY, tituloGrafico } from '../lib/opcionesGrafico.ts'
import { BotonesImagen } from './BotonesImagen.tsx'
import { AvisoTardanza, Cargando, MensajeError, Vacio } from './Estado.tsx'

const cargarLienzo = () => import('./LienzoEcharts.tsx')
const LienzoEcharts = lazy(cargarLienzo)

const MAX_FILAS_TABLA = 500

/** Una frase por tipo de gráfico, para quien no conoce el nombre técnico. */
const EXPLICACION_TIPO: Record<Controles['tipo'], string> = {
  barras: 'Compara una cantidad entre categorías.',
  lineas: 'Muestra cómo cambia un valor a lo largo de otra columna, por ejemplo una fecha.',
  dispersion: 'Cada punto es una fila: sirve para ver si dos columnas numéricas se relacionan.',
  histograma: 'Cuenta cuántas filas caen en cada tramo de valores de una columna numérica.',
}

/** Hueco con el alto de un selector, oculto y fuera del teclado: el gráfico no se mueve al cambiar de tipo (E-016). */
function CampoReservado() {
  return (
    <div className="campo campo-reservado" aria-hidden="true" inert>
      <label>&nbsp;</label>
      <select disabled tabIndex={-1}>
        <option />
      </select>
    </div>
  )
}

/** `info` describe el paso mostrado (sus columnas); `paso` es el que se pide al servidor (sin valor, el último). */
export function GraficosVista({ info, paso }: { info: InfoArchivo; paso?: number }) {
  const [controles, setControles] = useState<Controles>(() =>
    normalizarControles(
      {
        tipo: 'barras',
        // Para contar filas conviene una columna de categorías, no un identificador.
        x: info.columnas.find((c) => c.tipo === 'texto' || c.tipo === 'booleano')?.nombre ?? '',
        y: '',
        agregacion: 'conteo',
      },
      info.columnas,
    ),
  )
  const [comoTabla, setComoTabla] = useState(false)

  // Precarga el trozo de ECharts: viaja en paralelo con la petición de datos y no después de ella.
  // `import()` repetido devuelve el mismo módulo, así que `lazy` lo encuentra ya cargado.
  useEffect(() => {
    void cargarLienzo()
  }, [])

  const falta = explicarFalta(controles.tipo, info.columnas)
  const idTipo = useId()
  const idNota = useId()
  const idX = useId()
  const idY = useId()
  const idAgregacion = useId()
  const valido = falta === null && esValido(controles, info.columnas)
  const usaAgregacion = usaYOpcional(controles.tipo)

  const carga = useCarga(valido ? `${paso ?? 0}:${JSON.stringify(controles)}` : null, (senal) =>
    api.grafico(
      {
        tipo: controles.tipo,
        x: controles.x,
        y: controles.y || undefined,
        agregacion: usaAgregacion ? controles.agregacion : undefined,
        paso,
      },
      senal,
    ),
  )

  useAnunciarCuando(
    falta === null && carga.datos !== null && !carga.cargando
      ? `Gráfico listo: ${tituloGrafico(carga.datos)} (${ETIQUETA_GRAFICO[carga.datos.tipo].toLowerCase()})`
      : null,
  )

  function cambiar(cambio: Partial<Controles>) {
    setControles((actual) => normalizarControles({ ...actual, ...cambio }, info.columnas))
  }

  const xs = columnasX(controles.tipo, info.columnas)
  const ys = columnasY(controles.tipo, info.columnas).filter(
    (c) => controles.tipo !== 'dispersion' || c.nombre !== controles.x,
  )
  const agregaciones = agregacionesPermitidas(controles.tipo, controles.y)

  return (
    <div>
      <form className="controles-grafico" onSubmit={(e) => e.preventDefault()} aria-label="Opciones del gráfico">
        <div className="campo">
          <label htmlFor={idTipo}>Tipo de gráfico</label>
          <select id={idTipo} aria-describedby={idNota} value={controles.tipo} onChange={(e) => cambiar({ tipo: e.target.value as Controles['tipo'] })}>
            {TIPOS_GRAFICO.map((t) => (
              <option key={t} value={t}>
                {ETIQUETA_GRAFICO[t]}
              </option>
            ))}
          </select>
          {/* Las cuatro frases ocupan el mismo lugar (la más larga fija el alto): al cambiar de tipo, el gráfico no se mueve. */}
          <p id={idNota} className="nota nota-apilada">
            {TIPOS_GRAFICO.map((t) => (
              <span key={t} data-activa={t === controles.tipo}>
                {EXPLICACION_TIPO[t]}
              </span>
            ))}
          </p>
        </div>
        {falta === null && (
          <>
            <div className="campo">
              <label htmlFor={idX}>Columna del eje horizontal</label>
              <select id={idX} value={controles.x} onChange={(e) => cambiar({ x: e.target.value })}>
                {xs.map((c) => (
                  <option key={c.nombre} value={c.nombre}>
                    {c.nombre}
                  </option>
                ))}
              </select>
            </div>
            {controles.tipo === 'histograma' ? (
              <CampoReservado />
            ) : (
              <div className="campo">
                <label htmlFor={idY}>Columna del eje vertical</label>
                <select id={idY} value={controles.y} onChange={(e) => cambiar({ y: e.target.value })}>
                  {usaYOpcional(controles.tipo) && <option value="">(Contar filas)</option>}
                  {ys.map((c) => (
                    <option key={c.nombre} value={c.nombre}>
                      {c.nombre}
                    </option>
                  ))}
                </select>
              </div>
            )}
            {!usaAgregacion ? (
              <CampoReservado />
            ) : (
              <div className="campo">
                <label htmlFor={idAgregacion}>Cálculo</label>
                <select
                  id={idAgregacion}
                  value={controles.agregacion}
                  disabled={agregaciones.length <= 1}
                  onChange={(e) => cambiar({ agregacion: e.target.value as Controles['agregacion'] })}
                >
                  {agregaciones.map((a) => (
                    <option key={a} value={a}>
                      {ETIQUETA_AGREGACION[a]}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </>
        )}
      </form>

      {falta !== null && <Vacio>{falta}</Vacio>}
      {falta === null && carga.error && <MensajeError error={carga.error} alReintentar={carga.recargar} />}
      {falta === null && !carga.error && carga.datos === null && (
        <>
          <Cargando texto="Preparando el gráfico…" />
          <AvisoTardanza />
        </>
      )}
      {falta === null && carga.datos !== null && (
        <ResultadoGrafico
          grafico={carga.datos}
          info={info}
          cargando={carga.cargando}
          comoTabla={comoTabla}
          alAlternar={() => setComoTabla((v) => !v)}
        />
      )}
    </div>
  )
}

function ResultadoGrafico({
  grafico,
  info,
  cargando,
  comoTabla,
  alAlternar,
}: {
  grafico: Grafico
  info: InfoArchivo
  cargando: boolean
  comoTabla: boolean
  alAlternar: () => void
}) {
  const paleta = usePaleta()
  const ancho = useAnchoVentana()
  const tipoX: TipoColumna = info.columnas.find((c) => c.nombre === grafico.x)?.tipo ?? 'texto'
  const opciones = useMemo(() => construirOpciones(grafico, paleta, tipoX, ancho), [grafico, paleta, tipoX, ancho])
  const exportador = useRef<ExportadorGrafico>(null)
  const anunciar = useAnunciar()

  function alternar() {
    anunciar(comoTabla ? 'Se muestra el gráfico' : 'Se muestra la tabla')
    alAlternar()
  }

  return (
    <figure className="figura-grafico" aria-busy={cargando}>
      <div className="figura-cabecera">
        <h3>{tituloGrafico(grafico)}</h3>
        <div className="acciones-figura">
          <button type="button" className="boton boton-secundario" onClick={alternar}>
            {comoTabla ? 'Ver gráfico' : 'Ver como tabla'}
          </button>
          {!comoTabla && <BotonesImagen exportador={exportador} nombreBase={info.nombre} tipo={grafico.tipo} />}
        </div>
      </div>
      {grafico.nota && <p className="nota">{grafico.nota}</p>}
      {/* El aviso de actualización se superpone: no desplaza el gráfico. */}
      <div className="figura-cuerpo">
        {cargando && (
          <div className="figura-actualizando">
            <Cargando texto="Actualizando el gráfico…" />
            <AvisoTardanza />
          </div>
        )}
        {comoTabla ? (
          <TablaPuntos grafico={grafico} tipoX={tipoX} />
        ) : (
          <Suspense fallback={<Cargando texto="Preparando el gráfico…" />}>
            <LienzoEcharts
              opciones={opciones}
              etiqueta={descripcionGrafico(grafico)}
              className="lienzo-grafico"
              exportador={exportador}
            />
          </Suspense>
        )}
      </div>
    </figure>
  )
}

function TablaPuntos({ grafico, tipoX }: { grafico: Grafico; tipoX: TipoColumna }) {
  const visibles = grafico.puntos.slice(0, MAX_FILAS_TABLA)
  const encabezadoX = grafico.tipo === 'histograma' ? `${grafico.x} (inicio del tramo)` : grafico.x
  const tipoY: TipoColumna = 'decimal'
  return (
    <div>
      <div className="tabla-contenedor tabla-puntos" tabIndex={0} role="region" aria-label="Valores del gráfico, con desplazamiento">
        <table className="tabla">
          <caption className="solo-lectores">{tituloGrafico(grafico)}</caption>
          <thead>
            <tr>
              <th scope="col" className={tipoX === 'texto' || tipoX === 'fecha' ? undefined : 'num'}>
                <span className="orden">{encabezadoX}</span>
              </th>
              <th scope="col" className="num">
                <span className="orden">{etiquetaY(grafico)}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {visibles.map(([x, y], i) => (
              <tr key={i}>
                <th scope="row" className={tipoX === 'texto' || tipoX === 'fecha' ? undefined : 'num'}>
                  {formatearCelda(x, grafico.tipo === 'histograma' ? 'decimal' : tipoX) ?? '(vacío)'}
                </th>
                <td className="num">{formatearCelda(y, tipoY) ?? '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {grafico.puntos.length > MAX_FILAS_TABLA && (
        <p className="nota">
          Se muestran los primeros {formatearEntero(MAX_FILAS_TABLA)} de {formatearEntero(grafico.puntos.length)} valores.
        </p>
      )}
    </div>
  )
}

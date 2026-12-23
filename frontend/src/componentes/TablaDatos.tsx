import { rowSortingFeature, tableFeatures, useTable } from '@tanstack/react-table'
import type { ColumnDef, SortingState } from '@tanstack/react-table'
import { useId, useMemo, useState } from 'react'
import { api } from '../api/cliente.ts'
import type { Fila, InfoArchivo, TipoColumna } from '../api/tipos.ts'
import { useAnunciarCuando } from '../hooks/useAnunciar.ts'
import { useCarga } from '../hooks/useCarga.ts'
import { formatearCelda, formatearEntero } from '../lib/formato.ts'
import { MensajeError } from './Estado.tsx'

const FILAS_POR_PAGINA_NORMAL = 100
// Con muchas columnas cada página se dibuja con más celdas (300 columnas × 100 filas tardaban ~280 ms): se acorta.
const COLUMNAS_TABLA_ANCHA = 100
const FILAS_POR_PAGINA_ANCHA = 25

// El orden lo hace el servidor (manualSorting): la tabla solo muestra la página recibida.
const funciones = tableFeatures({ rowSortingFeature })

const NUMERICOS: TipoColumna[] = ['entero', 'decimal']

function Celda({ valor, tipo }: { valor: Fila[string]; tipo: TipoColumna }) {
  const texto = formatearCelda(valor, tipo)
  if (texto === null) {
    return (
      <span className="celda-vacia">
        <span aria-hidden="true">—</span>
        <span className="solo-lectores">vacío</span>
      </span>
    )
  }
  return <>{texto}</>
}

/** `info` describe el paso mostrado (sus columnas); `paso` es el que se pide al servidor (sin valor, el último). */
export function TablaDatos({ info, paso }: { info: InfoArchivo; paso?: number }) {
  const idAyudaOrden = useId()
  const idAyudaPagina = useId()
  const filasPorPagina = info.columnas.length > COLUMNAS_TABLA_ANCHA ? FILAS_POR_PAGINA_ANCHA : FILAS_POR_PAGINA_NORMAL
  const [pagina, setPagina] = useState(0)
  const [orden, setOrden] = useState<SortingState>([])
  const [cambiada, setCambiada] = useState(false)
  const columnaOrden = orden[0]?.id
  const direccion = orden[0] ? (orden[0].desc ? 'desc' : 'asc') : undefined

  const carga = useCarga(`filas:${paso ?? 0}:${pagina}:${columnaOrden}:${direccion}`, (senal) =>
    api.filas(
      { desde: pagina * filasPorPagina, cantidad: filasPorPagina, orden: columnaOrden, direccion, paso },
      senal,
    ),
  )

  const columnas = useMemo<ColumnDef<typeof funciones, Fila>[]>(
    () =>
      info.columnas.map((c) => ({
        id: c.nombre,
        header: c.nombre,
        accessorFn: (fila: Fila) => fila[c.nombre],
        cell: (contexto) => <Celda valor={contexto.getValue() as Fila[string]} tipo={c.tipo} />,
        sortDescFirst: false,
        meta: { tipo: c.tipo },
      })),
    [info.columnas],
  )

  const tabla = useTable({
    features: funciones,
    columns: columnas,
    data: carga.datos?.filas ?? [],
    manualSorting: true,
    enableMultiSort: false,
    state: { sorting: orden },
    onSortingChange: (cambio) => {
      setOrden(cambio)
      setPagina(0)
      setCambiada(true)
    },
  })

  const total = carga.datos?.total ?? info.filas
  const desde = total === 0 ? 0 : pagina * filasPorPagina + 1
  const hasta = Math.min(total, (pagina + 1) * filasPorPagina)
  const ultimaPagina = Math.max(0, Math.ceil(total / filasPorPagina) - 1)

  // La primera carga ya se anunció al abrir el archivo; después se anuncia cada página u orden nuevo.
  useAnunciarCuando(
    cambiada && carga.datos !== null && !carga.cargando
      ? `Tabla actualizada${columnaOrden ? `, ordenada por ${columnaOrden} ${direccion === 'desc' ? 'de mayor a menor' : 'de menor a mayor'}` : ''}: filas ${formatearEntero(desde)}–${formatearEntero(hasta)} de ${formatearEntero(total)}`
      : null,
  )

  return (
    <div>
      {carga.error && <MensajeError error={carga.error} alReintentar={carga.recargar} />}
      <div className="tabla-contenedor" tabIndex={0} role="region" aria-label="Tabla de datos, con desplazamiento">
        <span id={idAyudaOrden} className="solo-lectores">
          Pulse el encabezado para ordenar por esta columna.
        </span>
        <table className="tabla" aria-busy={carga.cargando}>
          <caption className="solo-lectores">Filas de {info.nombre}</caption>
          <thead>
            {tabla.getHeaderGroups().map((grupo) => (
              <tr key={grupo.id}>
                {grupo.headers.map((cabecera) => {
                  const orden = cabecera.column.getIsSorted()
                  const tipo = (cabecera.column.columnDef.meta as { tipo: TipoColumna }).tipo
                  return (
                    <th
                      key={cabecera.id}
                      scope="col"
                      className={NUMERICOS.includes(tipo) ? 'num' : undefined}
                      aria-sort={orden === 'asc' ? 'ascending' : orden === 'desc' ? 'descending' : 'none'}
                    >
                      <button
                        type="button"
                        className="orden"
                        onClick={cabecera.column.getToggleSortingHandler()}
                        aria-describedby={idAyudaOrden}
                      >
                        <tabla.FlexRender header={cabecera} />
                        <span className="orden-flecha" data-orden={orden || undefined} aria-hidden="true">
                          {orden === 'asc' ? '▲' : orden === 'desc' ? '▼' : ''}
                        </span>
                      </button>
                    </th>
                  )
                })}
              </tr>
            ))}
          </thead>
          <tbody>
            {tabla.getRowModel().rows.map((fila) => (
              <tr key={fila.id}>
                {fila.getAllCells().map((celda) => {
                  const tipo = (celda.column.columnDef.meta as { tipo: TipoColumna }).tipo
                  return (
                    <td key={celda.id} className={NUMERICOS.includes(tipo) ? 'num' : undefined}>
                      <tabla.FlexRender cell={celda} />
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="paginacion">
        <p className="paginacion-texto">
          {carga.cargando && carga.datos === null ? 'Cargando filas…' : (
            <>
              Filas {formatearEntero(desde)}–{formatearEntero(hasta)} de {formatearEntero(total)}
              {carga.cargando && ' · Cargando…'}
            </>
          )}
        </p>
        <span id={idAyudaPagina} className="solo-lectores">
          {pagina === 0 && pagina >= ultimaPagina ? 'Hay una sola página.' : pagina === 0 ? 'Ya está en la primera página.' : 'Ya está en la última página.'}
        </span>
        <div className="paginacion-botones">
          <button
            type="button"
            className="boton boton-secundario"
            aria-disabled={pagina === 0}
            aria-describedby={pagina === 0 ? idAyudaPagina : undefined}
            onClick={() => {
              if (pagina === 0) return
              setPagina(pagina - 1)
              setCambiada(true)
            }}
          >
            Anterior
          </button>
          <button
            type="button"
            className="boton boton-secundario"
            aria-disabled={pagina >= ultimaPagina}
            aria-describedby={pagina >= ultimaPagina ? idAyudaPagina : undefined}
            onClick={() => {
              if (pagina >= ultimaPagina) return
              setPagina(pagina + 1)
              setCambiada(true)
            }}
          >
            Siguiente
          </button>
        </div>
      </div>
    </div>
  )
}

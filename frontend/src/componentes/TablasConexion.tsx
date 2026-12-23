import { useId, useState } from 'react'
import { api } from '../api/cliente.ts'
import type { Conexion, TablaBD } from '../api/tipos.ts'
import { useCarga } from '../hooks/useCarga.ts'
import {
  FILAS_POR_DEFECTO,
  etiquetaTablaBD,
  filtrarTablas,
  validarFilas,
  type ModoCarga,
} from '../lib/conexion.ts'
import { formatearEntero } from '../lib/formato.ts'
import { Cargando, MensajeError, Vacio } from './Estado.tsx'

/** Máximo de tablas dibujadas a la vez; con más, la búsqueda las acota. */
const MAXIMO_VISIBLES = 300

interface Props {
  conexion: Conexion
  abriendo: boolean
  alAbrir: (conexion: Conexion, tabla: TablaBD, modo: ModoCarga, filas?: number) => void
}

/** Lista de tablas de una conexión, con búsqueda, y las opciones para abrir la elegida. */
export function TablasConexion({ conexion, abriendo, alAbrir }: Props) {
  const id = useId()
  const tablas = useCarga(`tablasbd:${conexion.id}`, (senal) => api.tablasBD(conexion.id, senal))
  const [busqueda, setBusqueda] = useState('')
  const [elegida, setElegida] = useState<string | null>(null)
  const [modo, setModo] = useState<ModoCarga>('completa')
  const [textoFilas, setTextoFilas] = useState(String(FILAS_POR_DEFECTO))
  const [errorFilas, setErrorFilas] = useState<string | null>(null)

  if (tablas.error) return <MensajeError error={tablas.error} alReintentar={tablas.recargar} />
  if (tablas.datos === null) return <Cargando texto="Cargando tablas…" />
  if (tablas.datos.length === 0) return <Vacio>Esta base de datos no tiene tablas visibles para este usuario.</Vacio>

  const filtradas = filtrarTablas(tablas.datos, busqueda)
  const visibles = filtradas.slice(0, MAXIMO_VISIBLES)
  const tabla = tablas.datos.find((t) => etiquetaTablaBD(t) === elegida) ?? null

  function abrir() {
    if (abriendo || tabla === null) return
    if (modo === 'completa') {
      alAbrir(conexion, tabla, 'completa')
      return
    }
    const r = validarFilas(textoFilas)
    if (r.error !== undefined) {
      setErrorFilas(r.error)
      document.getElementById(`${id}-filas`)?.focus()
      return
    }
    setErrorFilas(null)
    alAbrir(conexion, tabla, 'parte', r.valor)
  }

  return (
    <div className="tablas-conexion">
      <div className="campo">
        <label htmlFor={`${id}-buscar`}>Buscar tabla</label>
        <input
          id={`${id}-buscar`}
          type="search"
          autoComplete="off"
          value={busqueda}
          onChange={(e) => setBusqueda(e.target.value)}
        />
      </div>
      <p className="nota" id={`${id}-conteo`}>
        {filtradas.length === tablas.datos.length
          ? `${formatearEntero(tablas.datos.length)} tablas`
          : `${formatearEntero(filtradas.length)} de ${formatearEntero(tablas.datos.length)} tablas`}
        {filtradas.length > MAXIMO_VISIBLES && `. Se muestran las primeras ${MAXIMO_VISIBLES}; escriba más en la búsqueda para acotar`}
      </p>
      {filtradas.length === 0 ? (
        <Vacio>Ninguna tabla coincide con la búsqueda.</Vacio>
      ) : (
        <ul className="lista-tablas" aria-label={`Tablas de ${conexion.nombre}`}>
          {visibles.map((t) => {
            const etiqueta = etiquetaTablaBD(t)
            return (
              <li key={etiqueta}>
                <button
                  type="button"
                  className="tabla-bd"
                  aria-pressed={etiqueta === elegida}
                  onClick={() => setElegida(etiqueta)}
                >
                  <span className="tabla-bd-esquema">{t.esquema}</span>
                  <span className="tabla-bd-nombre">{t.nombre}</span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
      {tabla !== null && (
        <fieldset className="opciones-carga">
          <legend>Qué cargar de {etiquetaTablaBD(tabla)}</legend>
          <label className="opcion">
            <input type="radio" name={`${id}-modo`} checked={modo === 'completa'} onChange={() => setModo('completa')} />
            Toda la tabla
          </label>
          <div className="opcion">
            <label className="opcion-interna">
              <input type="radio" name={`${id}-modo`} checked={modo === 'parte'} onChange={() => setModo('parte')} />
              Una parte: las primeras
            </label>
            <input
              id={`${id}-filas`}
              className="entrada-filas"
              type="text"
              inputMode="numeric"
              autoComplete="off"
              aria-label="Cantidad de filas"
              aria-invalid={modo === 'parte' && errorFilas !== null}
              aria-describedby={`${id}-ayuda-filas${errorFilas !== null ? ` ${id}-error-filas` : ''}`}
              value={textoFilas}
              onFocus={() => setModo('parte')}
              onChange={(e) => {
                setTextoFilas(e.target.value)
                setErrorFilas(null)
              }}
            />
            <span>filas</span>
          </div>
          <p className="nota" id={`${id}-ayuda-filas`}>
            Una parte son las primeras filas que entrega la base, no una muestra al azar.
          </p>
          {modo === 'parte' && errorFilas !== null && (
            <p id={`${id}-error-filas`} className="error-campo">
              {errorFilas}
            </p>
          )}
          <button type="button" className="boton" aria-disabled={abriendo} onClick={abrir}>
            Abrir
          </button>
        </fieldset>
      )}
    </div>
  )
}

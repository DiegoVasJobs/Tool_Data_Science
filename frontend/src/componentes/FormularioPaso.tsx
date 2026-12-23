import { cloneElement, isValidElement, useEffect, useId, useRef, useState, type FormEvent, type ReactElement, type ReactNode } from 'react'
import { api, type ErrorApi } from '../api/cliente.ts'
import type { Columna, Paso, TipoPaso } from '../api/tipos.ts'
import { useAnunciar } from '../hooks/useAnunciar.ts'
import { useCarga } from '../hooks/useCarga.ts'
import { etiquetaTabla, ETIQUETA_TIPO } from '../lib/formato.ts'
import {
  armarPaso,
  ayudaValor,
  borradorInicial,
  CAMPOS_PASO,
  ETIQUETA_FUNCION,
  ETIQUETA_OPERADOR_CALCULO,
  ETIQUETA_OPERADOR_FILTRO,
  ETIQUETA_PASO,
  ETIQUETA_UNION,
  esNumerica,
  necesitaValor,
  operadoresFiltro,
  TIPOS_DESTINO,
  tipoDestinoPorDefecto,
  TIPOS_PASO,
  type Borrador,
  type ErrorFormulario,
} from '../lib/pasos.ts'
import { MensajeError } from './Estado.tsx'

interface Props {
  /** Columnas del último paso: el paso nuevo se agrega al final y trabaja sobre ellas. */
  columnas: Columna[]
  /** Frase que dice después de qué paso se agrega, por ejemplo "después del paso 2". */
  posicion: string
  alGuardar: (paso: Paso) => Promise<ErrorApi | null>
  alCancelar: () => void
}

/** Campo con etiqueta, ayuda y error. Salvo que sea `opcional`, el control se marca como obligatorio. */
function Campo({
  id,
  etiqueta,
  ayuda,
  error,
  opcional = false,
  children,
}: {
  id: string
  etiqueta: string
  ayuda?: string
  error?: string
  opcional?: boolean
  children: ReactNode
}) {
  return (
    <div className="campo">
      <label htmlFor={id}>{etiqueta}</label>
      {!opcional && isValidElement(children) ? cloneElement(children as ReactElement<Record<string, unknown>>, { 'aria-required': true }) : children}
      {ayuda && (
        <p className="nota" id={`${id}-ayuda`}>
          {ayuda}
        </p>
      )}
      {error && (
        <p className="error-campo" id={`${id}-error`}>
          {error}
        </p>
      )}
    </div>
  )
}

export function FormularioPaso({ columnas, posicion, alGuardar, alCancelar }: Props) {
  const [b, setB] = useState<Borrador>(() => borradorInicial(columnas))
  const [error, setError] = useState<ErrorFormulario | null>(null)
  const [errorApi, setErrorApi] = useState<ErrorApi | null>(null)
  const [guardando, setGuardando] = useState(false)
  // Error de un campo que no está en pantalla: es el único que se anuncia como alerta aparte.
  const [errorSinCampo, setErrorSinCampo] = useState<string | null>(null)
  const anunciar = useAnunciar()
  const titulo = useRef<HTMLHeadingElement>(null)
  const idTitulo = useId()

  useEffect(() => {
    titulo.current?.focus()
  }, [])

  const cambiar = (cambio: Partial<Borrador>) => {
    setB((actual) => ({ ...actual, ...cambio }))
    setError(null)
    setErrorSinCampo(null)
  }

  const numericas = columnas.filter((c) => esNumerica(c.tipo))
  const tipoColumna = columnas.find((c) => c.nombre === b.columna)?.tipo

  function elegirTipo(tipo: TipoPaso) {
    setB(borradorInicial(columnas, tipo))
    setError(null)
    setErrorSinCampo(null)
    setErrorApi(null)
    // El foco se queda en la lista; se avisa que los campos de abajo cambiaron.
    anunciar(`Campos para: ${ETIQUETA_PASO[tipo]}`)
  }

  async function enviar(e: FormEvent) {
    e.preventDefault()
    if (guardando) return
    const resultado = armarPaso(b, columnas)
    if ('error' in resultado) {
      setError(resultado.error)
      setErrorApi(null)
      const campo = document.getElementById(resultado.error.campo)
      if (campo) {
        // El mensaje del campo se lee al enfocarlo (aria-describedby): no se repite como alerta.
        // Si el foco ya estaba en ese campo, enfocarlo no dice nada: se anuncia el error.
        setErrorSinCampo(null)
        if (document.activeElement === campo) anunciar(resultado.error.mensaje)
        campo.focus()
      } else {
        setErrorSinCampo(resultado.error.mensaje)
      }
      return
    }
    setGuardando(true)
    setErrorApi(null)
    const fallo = await alGuardar(resultado.paso)
    setGuardando(false)
    if (fallo) setErrorApi(fallo)
  }

  /** Atributos que asocian el mensaje de error al campo. */
  const marca = (campo: string) =>
    error?.campo === campo ? { 'aria-invalid': true, 'aria-describedby': `${campo}-error` } : {}
  const mensaje = (campo: string) => (error?.campo === campo ? error.mensaje : undefined)

  const selectorColumna = (id: string, valor: string, alCambiar: (v: string) => void, lista: Columna[] = columnas) => (
    <select id={id} value={valor} onChange={(e) => alCambiar(e.target.value)} {...marca(id)}>
      {lista.map((c) => (
        <option key={c.nombre} value={c.nombre}>
          {c.nombre}
        </option>
      ))}
    </select>
  )

  return (
    <form className="formulario-paso" onSubmit={(e) => void enviar(e)} noValidate aria-labelledby={idTitulo}>
      <h3 id={idTitulo} ref={titulo} tabIndex={-1}>
        Agregar paso
      </h3>
      <p className="nota">El paso se agrega {posicion}.</p>
      <p className="nota">Todos los campos son obligatorios salvo los marcados como opcionales.</p>

      <Campo id="paso-tipo" etiqueta="Qué quiere hacer">
        <select id="paso-tipo" value={b.tipo} onChange={(e) => elegirTipo(e.target.value as TipoPaso)}>
          {TIPOS_PASO.map((t) => (
            <option key={t} value={t}>
              {ETIQUETA_PASO[t]}
            </option>
          ))}
        </select>
      </Campo>

      {b.tipo === 'filtrar' && (
        <>
          <Campo id={CAMPOS_PASO.columna} etiqueta="Columna" error={mensaje(CAMPOS_PASO.columna)}>
            {selectorColumna(CAMPOS_PASO.columna, b.columna, (columna) => {
              const tipo = columnas.find((c) => c.nombre === columna)?.tipo
              cambiar({ columna, operador: operadoresFiltro(tipo).includes(b.operador) ? b.operador : 'igual', valor: '' })
            })}
          </Campo>
          <Campo id="paso-operador" etiqueta="Condición">
            <select
              id="paso-operador"
              value={b.operador}
              onChange={(e) => cambiar({ operador: e.target.value as Borrador['operador'] })}
            >
              {operadoresFiltro(tipoColumna).map((o) => (
                <option key={o} value={o}>
                  {ETIQUETA_OPERADOR_FILTRO[o]}
                </option>
              ))}
            </select>
          </Campo>
          {necesitaValor(b.operador) && (
            <Campo
              id={CAMPOS_PASO.valor}
              etiqueta="Valor"
              ayuda={tipoColumna && b.operador !== 'contiene' ? ayudaValor(tipoColumna) : undefined}
              error={mensaje(CAMPOS_PASO.valor)}
            >
              <input
                id={CAMPOS_PASO.valor}
                type="text"
                value={b.valor}
                autoComplete="off"
                onChange={(e) => cambiar({ valor: e.target.value })}
                {...marca(CAMPOS_PASO.valor)}
                aria-describedby={[`${CAMPOS_PASO.valor}-ayuda`, error?.campo === CAMPOS_PASO.valor ? `${CAMPOS_PASO.valor}-error` : '']
                  .filter(Boolean)
                  .join(' ')}
              />
            </Campo>
          )}
        </>
      )}

      {b.tipo === 'cambiar_tipo' && (
        <>
          <Campo id={CAMPOS_PASO.columna} etiqueta="Columna" error={mensaje(CAMPOS_PASO.columna)}>
            {selectorColumna(CAMPOS_PASO.columna, b.columna, (columna) => {
              const actual = columnas.find((c) => c.nombre === columna)?.tipo
              // Si el destino elegido es el tipo que ya tiene la columna, se propone otro.
              cambiar({ columna, nuevoTipo: b.nuevoTipo === actual ? tipoDestinoPorDefecto(actual) : b.nuevoTipo })
            })}
          </Campo>
          <Campo id="paso-nuevo-tipo" etiqueta="Nuevo tipo" ayuda="Los valores que no se puedan convertir quedan vacíos; el paso avisa cuántos fueron.">
            <select id="paso-nuevo-tipo" value={b.nuevoTipo} onChange={(e) => cambiar({ nuevoTipo: e.target.value as Borrador['nuevoTipo'] })}>
              {TIPOS_DESTINO.map((t) => (
                <option key={t} value={t}>
                  {ETIQUETA_TIPO[t]}
                </option>
              ))}
            </select>
          </Campo>
        </>
      )}

      {b.tipo === 'limpiar_nulos' && (
        <>
          <fieldset className="opciones-carga">
            <legend>Columnas (opcional: si no elige ninguna, se usan todas)</legend>
            <div className="lista-casillas">
              {columnas.map((c, i) => (
                <label key={c.nombre} className="opcion">
                  <input
                    type="checkbox"
                    id={`paso-nulos-${i}`}
                    checked={b.columnasNulos.includes(c.nombre)}
                    onChange={(e) =>
                      cambiar({ columnasNulos: e.target.checked ? [...b.columnasNulos, c.nombre] : b.columnasNulos.filter((n) => n !== c.nombre) })
                    }
                  />
                  {c.nombre}
                </label>
              ))}
            </div>
          </fieldset>
          <Campo id="paso-accion" etiqueta="Qué hacer con los vacíos">
            <select id="paso-accion" value={b.accion} onChange={(e) => cambiar({ accion: e.target.value as Borrador['accion'] })}>
              <option value="eliminar_filas">Quitar las filas con valores vacíos</option>
              <option value="rellenar">Rellenar los vacíos con un valor</option>
            </select>
          </Campo>
          {b.accion === 'rellenar' && (
            <Campo id={CAMPOS_PASO.valor} etiqueta="Valor de relleno" error={mensaje(CAMPOS_PASO.valor)}>
              <input
                id={CAMPOS_PASO.valor}
                type="text"
                value={b.valor}
                autoComplete="off"
                onChange={(e) => cambiar({ valor: e.target.value })}
                {...marca(CAMPOS_PASO.valor)}
              />
            </Campo>
          )}
        </>
      )}

      {b.tipo === 'renombrar' && (
        <>
          <Campo id={CAMPOS_PASO.columna} etiqueta="Columna" error={mensaje(CAMPOS_PASO.columna)}>
            {selectorColumna(CAMPOS_PASO.columna, b.columna, (columna) => cambiar({ columna }))}
          </Campo>
          <Campo id={CAMPOS_PASO.nuevoNombre} etiqueta="Nombre nuevo" error={mensaje(CAMPOS_PASO.nuevoNombre)}>
            <input
              id={CAMPOS_PASO.nuevoNombre}
              type="text"
              value={b.nuevoNombre}
              autoComplete="off"
              onChange={(e) => cambiar({ nuevoNombre: e.target.value })}
              {...marca(CAMPOS_PASO.nuevoNombre)}
            />
          </Campo>
        </>
      )}

      {b.tipo === 'columna_calculada' && (
        <>
          <Campo id={CAMPOS_PASO.nombre} etiqueta="Nombre de la columna nueva" error={mensaje(CAMPOS_PASO.nombre)}>
            <input
              id={CAMPOS_PASO.nombre}
              type="text"
              value={b.nombre}
              autoComplete="off"
              onChange={(e) => cambiar({ nombre: e.target.value })}
              {...marca(CAMPOS_PASO.nombre)}
            />
          </Campo>
          <Campo id={CAMPOS_PASO.izquierda} etiqueta="Primera columna" error={mensaje(CAMPOS_PASO.izquierda)}>
            {selectorColumna(CAMPOS_PASO.izquierda, b.izquierda, (izquierda) => cambiar({ izquierda }), numericas)}
          </Campo>
          <Campo id="paso-operador-calculo" etiqueta="Operación">
            <select
              id="paso-operador-calculo"
              value={b.operadorCalculo}
              onChange={(e) => cambiar({ operadorCalculo: e.target.value as Borrador['operadorCalculo'] })}
            >
              {Object.entries(ETIQUETA_OPERADOR_CALCULO).map(([valor, texto]) => (
                <option key={valor} value={valor}>
                  {texto}
                </option>
              ))}
            </select>
          </Campo>
          <Campo id="paso-derecha-modo" etiqueta="Con">
            <select
              id="paso-derecha-modo"
              value={b.derechaModo}
              onChange={(e) => cambiar({ derechaModo: e.target.value as Borrador['derechaModo'] })}
            >
              <option value="columna">Otra columna</option>
              <option value="numero">Un número fijo</option>
            </select>
          </Campo>
          {b.derechaModo === 'columna' ? (
            <Campo id={CAMPOS_PASO.derechaColumna} etiqueta="Segunda columna" error={mensaje(CAMPOS_PASO.derechaColumna)}>
              {selectorColumna(CAMPOS_PASO.derechaColumna, b.derechaColumna, (derechaColumna) => cambiar({ derechaColumna }), numericas)}
            </Campo>
          ) : (
            <Campo id={CAMPOS_PASO.derechaNumero} etiqueta="Número" error={mensaje(CAMPOS_PASO.derechaNumero)}>
              <input
                id={CAMPOS_PASO.derechaNumero}
                type="text"
                inputMode="decimal"
                value={b.derechaNumero}
                autoComplete="off"
                onChange={(e) => cambiar({ derechaNumero: e.target.value })}
                {...marca(CAMPOS_PASO.derechaNumero)}
              />
            </Campo>
          )}
        </>
      )}

      {b.tipo === 'agrupar' && (
        <>
          <fieldset className="opciones-carga">
            <legend>Agrupar por (opcional)</legend>
            <p className="nota">Sin columnas: un resumen de toda la tabla en una sola fila.</p>
            <div className="lista-casillas">
              {columnas.map((c, i) => (
                <label key={c.nombre} className="opcion">
                  <input
                    type="checkbox"
                    id={`paso-por-${i}`}
                    checked={b.por.includes(c.nombre)}
                    onChange={(e) => cambiar({ por: e.target.checked ? [...b.por, c.nombre] : b.por.filter((n) => n !== c.nombre) })}
                  />
                  {c.nombre}
                </label>
              ))}
            </div>
          </fieldset>
          <fieldset className="opciones-carga">
            <legend>Cálculos</legend>
            {b.agregaciones.map((a, i) => (
              <div className="fila-agregacion" key={i}>
                <Campo id={`paso-agregacion-${i}`} etiqueta={`Cálculo ${i + 1}`}>
                  <select
                    id={`paso-agregacion-${i}`}
                    {...(i === 0 ? marca(CAMPOS_PASO.agregaciones) : {})}
                    value={a.funcion}
                    onChange={(e) =>
                      cambiar({
                        agregaciones: b.agregaciones.map((x, j) =>
                          j === i ? { funcion: e.target.value as typeof a.funcion, columna: e.target.value === 'conteo' ? '' : (numericas[0]?.nombre ?? columnas[0]?.nombre ?? '') } : x,
                        ),
                      })
                    }
                  >
                    {Object.entries(ETIQUETA_FUNCION).map(([valor, texto]) => (
                      <option key={valor} value={valor}>
                        {texto}
                      </option>
                    ))}
                  </select>
                </Campo>
                {a.funcion !== 'conteo' && (
                  <Campo id={`paso-agregacion-columna-${i}`} etiqueta={`Columna del cálculo ${i + 1}`} error={mensaje(`paso-agregacion-columna-${i}`)}>
                    {selectorColumna(
                      `paso-agregacion-columna-${i}`,
                      a.columna,
                      (columna) => cambiar({ agregaciones: b.agregaciones.map((x, j) => (j === i ? { ...x, columna } : x)) }),
                      a.funcion === 'suma' || a.funcion === 'promedio' ? numericas : columnas,
                    )}
                  </Campo>
                )}
                {b.agregaciones.length > 1 && (
                  <button
                    type="button"
                    className="boton boton-secundario"
                    onClick={() => cambiar({ agregaciones: b.agregaciones.filter((_, j) => j !== i) })}
                  >
                    Quitar cálculo {i + 1}
                  </button>
                )}
              </div>
            ))}
            <button
              type="button"
              className="boton boton-secundario"
              onClick={() => cambiar({ agregaciones: [...b.agregaciones, { funcion: 'conteo', columna: '' }] })}
            >
              Agregar otro cálculo
            </button>
            {mensaje(CAMPOS_PASO.agregaciones) && (
              <p className="error-campo" id={`${CAMPOS_PASO.agregaciones}-error`}>
                {mensaje(CAMPOS_PASO.agregaciones)}
              </p>
            )}
          </fieldset>
        </>
      )}

      {b.tipo === 'unir' && <CamposUnir b={b} columnas={columnas} cambiar={cambiar} marca={marca} mensaje={mensaje} />}

      {errorSinCampo && (
        <p className="error-campo" role="alert">
          {errorSinCampo}
        </p>
      )}
      {errorApi && <MensajeError error={errorApi} />}
      <div className="acciones-conexion">
        <button type="submit" className="boton" aria-disabled={guardando}>
          {guardando ? 'Agregando…' : 'Agregar este paso'}
        </button>
        <button type="button" className="boton boton-secundario" onClick={alCancelar}>
          Cancelar
        </button>
      </div>
    </form>
  )
}

function CamposUnir({
  b,
  columnas,
  cambiar,
  marca,
  mensaje,
}: {
  b: Borrador
  columnas: Columna[]
  cambiar: (c: Partial<Borrador>) => void
  marca: (campo: string) => object
  mensaje: (campo: string) => string | undefined
}) {
  const archivos = useCarga('archivos-unir', (senal) => api.archivos(senal))
  const archivo = archivos.datos?.find((a) => a.id === b.archivoId)
  const etiqueta = archivo ? etiquetaTabla(archivo.formato) : null
  const tablas = useCarga(archivo && etiqueta ? `tablas-unir:${archivo.id}` : null, (senal) => api.tablas(archivo?.id ?? '', senal))

  // Con el archivo ya elegido, la hoja o tabla por defecto es la primera de la lista.
  useEffect(() => {
    if (etiqueta && tablas.datos && tablas.datos.length > 0 && !tablas.datos.includes(b.tabla)) cambiar({ tabla: tablas.datos[0] })
    // `cambiar` cambia en cada render; solo importa cuando llega la lista.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tablas.datos, etiqueta])

  // Las columnas del otro archivo se piden cuando ya se sabe su hoja o tabla (si el formato las tiene).
  const hojaLista = etiqueta === null || (tablas.datos !== null && (tablas.datos.length === 0 || b.tabla !== ''))
  const columnasOtro = useCarga(archivo && hojaLista ? `columnas-unir:${archivo.id}:${b.tabla}` : null, (senal) =>
    api.columnas(archivo?.id ?? '', b.tabla === '' ? undefined : b.tabla, senal),
  )
  const listaOtro = columnasOtro.datos
  // Sin poder leer sus columnas (o sus hojas), se vuelve al campo de texto.
  const errorColumnas = columnasOtro.error ?? (etiqueta ? tablas.error : null)

  // Mientras se cargan, el campo de columnas está deshabilitado y Tab lo salta: se avisa al llegar.
  const anunciarColumnas = useAnunciar()
  useEffect(() => {
    if (listaOtro && listaOtro.length > 0) anunciarColumnas(`Columnas del otro archivo listas: ${listaOtro.length}.`)
  }, [listaOtro, anunciarColumnas])

  // Al llegar las columnas se elige por defecto la que se llama igual que la de este archivo, o la primera.
  useEffect(() => {
    if (!listaOtro || listaOtro.length === 0 || listaOtro.some((c) => c.nombre === b.columnaDerecha)) return
    cambiar({ columnaDerecha: (listaOtro.find((c) => c.nombre === b.columnaIzquierda) ?? listaOtro[0]).nombre })
    // Solo importa cuando llega la lista.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [listaOtro])

  if (archivos.error) return <MensajeError error={archivos.error} alReintentar={archivos.recargar} />
  if (archivos.datos === null) return <p className="estado">Cargando la lista de archivos…</p>

  return (
    <>
      <Campo id={CAMPOS_PASO.archivo} etiqueta="Archivo con el que unir" error={mensaje(CAMPOS_PASO.archivo)}>
        <select
          id={CAMPOS_PASO.archivo}
          value={b.archivoId}
          onChange={(e) => cambiar({ archivoId: e.target.value, tabla: '', columnaDerecha: '' })}
          {...marca(CAMPOS_PASO.archivo)}
        >
          <option value="">Elija un archivo</option>
          {archivos.datos.map((a) => (
            <option key={a.id} value={a.id}>
              {a.nombre}
            </option>
          ))}
        </select>
      </Campo>
      {etiqueta && tablas.error && <MensajeError error={tablas.error} alReintentar={tablas.recargar} />}
      {etiqueta && tablas.datos && tablas.datos.length > 0 && (
        <Campo id="paso-tabla" etiqueta={etiqueta}>
          <select id="paso-tabla" value={b.tabla} onChange={(e) => cambiar({ tabla: e.target.value, columnaDerecha: '' })}>
            {tablas.datos.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </Campo>
      )}
      <Campo id={CAMPOS_PASO.columnaIzquierda} etiqueta="Columna de este archivo" error={mensaje(CAMPOS_PASO.columnaIzquierda)}>
        <select
          id={CAMPOS_PASO.columnaIzquierda}
          value={b.columnaIzquierda}
          onChange={(e) => cambiar({ columnaIzquierda: e.target.value })}
          {...marca(CAMPOS_PASO.columnaIzquierda)}
        >
          {columnas.map((c) => (
            <option key={c.nombre} value={c.nombre}>
              {c.nombre}
            </option>
          ))}
        </select>
      </Campo>
      {columnasOtro.error && <MensajeError error={columnasOtro.error} alReintentar={columnasOtro.recargar} />}
      {errorColumnas === null ? (
        <Campo
          id={CAMPOS_PASO.columnaDerecha}
          etiqueta="Columna del otro archivo"
          ayuda={archivo ? 'Elija la columna que se corresponde.' : 'Primero elija el archivo con el que unir.'}
          error={mensaje(CAMPOS_PASO.columnaDerecha)}
        >
          <select
            id={CAMPOS_PASO.columnaDerecha}
            value={b.columnaDerecha}
            disabled={listaOtro === null || columnasOtro.cargando || listaOtro.length === 0}
            aria-busy={columnasOtro.cargando}
            onChange={(e) => cambiar({ columnaDerecha: e.target.value })}
            {...marca(CAMPOS_PASO.columnaDerecha)}
            aria-describedby={[`${CAMPOS_PASO.columnaDerecha}-ayuda`, mensaje(CAMPOS_PASO.columnaDerecha) ? `${CAMPOS_PASO.columnaDerecha}-error` : '']
              .filter(Boolean)
              .join(' ')}
          >
            {listaOtro === null || columnasOtro.cargando ? (
              <option value="">{archivo ? 'Cargando columnas…' : 'Elija primero un archivo'}</option>
            ) : listaOtro.length === 0 ? (
              <option value="">El archivo no tiene columnas</option>
            ) : (
              listaOtro.map((c) => (
                <option key={c.nombre} value={c.nombre}>
                  {c.nombre}
                </option>
              ))
            )}
          </select>
        </Campo>
      ) : (
        <Campo
          id={CAMPOS_PASO.columnaDerecha}
          etiqueta="Columna del otro archivo"
          ayuda="No se pudo leer la lista de columnas. Escriba el nombre exacto de la columna que se corresponde."
          error={mensaje(CAMPOS_PASO.columnaDerecha)}
        >
          <input
            id={CAMPOS_PASO.columnaDerecha}
            type="text"
            value={b.columnaDerecha}
            autoComplete="off"
            onChange={(e) => cambiar({ columnaDerecha: e.target.value })}
            {...marca(CAMPOS_PASO.columnaDerecha)}
            aria-describedby={[`${CAMPOS_PASO.columnaDerecha}-ayuda`, mensaje(CAMPOS_PASO.columnaDerecha) ? `${CAMPOS_PASO.columnaDerecha}-error` : '']
              .filter(Boolean)
              .join(' ')}
          />
        </Campo>
      )}
      <Campo id="paso-tipo-union" etiqueta="Qué filas conservar">
        <select id="paso-tipo-union" value={b.tipoUnion} onChange={(e) => cambiar({ tipoUnion: e.target.value as Borrador['tipoUnion'] })}>
          {Object.entries(ETIQUETA_UNION).map(([valor, texto]) => (
            <option key={valor} value={valor}>
              {texto}
            </option>
          ))}
        </select>
      </Campo>
    </>
  )
}

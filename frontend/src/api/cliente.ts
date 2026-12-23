// Cliente de la API local. Pone el token de sesión y convierte los errores en ErrorApi.
import type { components } from './esquema.ts'
import { nombreDeContentDisposition } from '../lib/descarga.ts'
import type {
  Agregacion,
  Archivo,
  Columna,
  Conexion,
  Direccion,
  Grafico,
  InfoArchivo,
  Mensaje,
  NuevaConexion,
  PaginaFilas,
  Paso,
  Perfil,
  FormatoExportacion,
  ScriptPython,
  Sesion,
  SesionAbierta,
  TablaBD,
  TipoGrafico,
  Viaje,
} from './tipos.ts'

export const MENSAJE_SESION_VENCIDA = 'La sesión venció: recargue la página.'
export const MENSAJE_SIN_CONEXION =
  'No se pudo conectar con el programa. Compruebe que sigue abierto e intente de nuevo.'
const MENSAJE_GENERICO = 'Ocurrió un error inesperado. Intente de nuevo.'

export class ErrorApi extends Error {
  readonly detalle: string
  readonly estado: number

  constructor(detalle: string, estado: number) {
    super(detalle)
    this.name = 'ErrorApi'
    this.detalle = detalle
    this.estado = estado
  }
}

/** Lee el token que el servidor puso en `<meta name="tds-token">`. Vacío si no está. */
export function leerToken(documento: Document = document): string {
  const contenido = documento.querySelector('meta[name="tds-token"]')?.getAttribute('content') ?? ''
  // En el servidor de desarrollo la marca no se reemplaza: no es un token.
  return contenido.startsWith('%') ? '' : contenido
}

type Consulta = Record<string, string | number | undefined | null>

function armarRuta(ruta: string, consulta?: Consulta): string {
  const params = new URLSearchParams()
  for (const [clave, valor] of Object.entries(consulta ?? {})) {
    if (valor !== undefined && valor !== null) params.set(clave, String(valor))
  }
  const texto = params.toString()
  return texto ? `${ruta}?${texto}` : ruta
}

async function detalleDeError(respuesta: Response): Promise<string> {
  if (respuesta.status === 401) return MENSAJE_SESION_VENCIDA
  try {
    const cuerpo: unknown = await respuesta.json()
    if (typeof cuerpo === 'object' && cuerpo !== null && 'detalle' in cuerpo) {
      const detalle = (cuerpo as { detalle: unknown }).detalle
      if (typeof detalle === 'string' && detalle !== '') return detalle
    }
  } catch {
    // El cuerpo no era JSON: se usa el mensaje genérico.
  }
  return MENSAJE_GENERICO
}

type Opciones = { consulta?: Consulta; cuerpo?: unknown; metodo?: 'DELETE' | 'PATCH' | 'POST'; senal?: AbortSignal }

/** Hace la petición y devuelve la respuesta correcta; los fallos se convierten en ErrorApi. */
async function pedirRespuesta(ruta: string, opciones: Opciones): Promise<Response> {
  const cabeceras: Record<string, string> = { 'X-TDS-Token': leerToken() }
  const init: RequestInit = { headers: cabeceras, signal: opciones.senal }
  if (opciones.metodo !== undefined) init.method = opciones.metodo
  if (opciones.cuerpo !== undefined) {
    init.method = opciones.metodo ?? 'POST'
    init.body = JSON.stringify(opciones.cuerpo)
    cabeceras['Content-Type'] = 'application/json'
  }
  let respuesta: Response
  try {
    respuesta = await fetch(armarRuta(ruta, opciones.consulta), init)
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ErrorApi(MENSAJE_SIN_CONEXION, 0)
  }
  if (!respuesta.ok) throw new ErrorApi(await detalleDeError(respuesta), respuesta.status)
  return respuesta
}

async function pedir<T>(ruta: string, opciones: Opciones = {}): Promise<T> {
  const respuesta = await pedirRespuesta(ruta, opciones)
  // 204: la respuesta no tiene cuerpo (por ejemplo, al borrar una conexión).
  if (respuesta.status === 204) return undefined as T
  return (await respuesta.json()) as T
}

/** Descarga un archivo: el contenido y el nombre que propone el servidor (o `nombreAlterno`). */
async function pedirArchivo(
  ruta: string,
  consulta: Consulta,
  nombreAlterno: string,
  senal?: AbortSignal,
): Promise<{ blob: Blob; nombre: string }> {
  const respuesta = await pedirRespuesta(ruta, { consulta, senal })
  const nombre = nombreDeContentDisposition(respuesta.headers.get('Content-Disposition')) ?? nombreAlterno
  return { blob: await respuesta.blob(), nombre }
}

type CuerpoAbrir = components['schemas']['AbrirDataset']
type CuerpoAbrirBD = components['schemas']['AbrirTablaBD']

export const api = {
  archivos: (senal?: AbortSignal) => pedir<Archivo[]>('/api/archivos', { senal }),
  tablas: (id: string, senal?: AbortSignal) =>
    pedir<string[]>('/api/archivos/tablas', { consulta: { id }, senal }),
  /** Columnas de un archivo (y su hoja o tabla) sin abrirlo. */
  columnas: (id: string, tabla?: string, senal?: AbortSignal) =>
    pedir<Columna[]>('/api/archivos/columnas', { consulta: { id, tabla }, senal }),
  abrir: (cuerpo: CuerpoAbrir) => pedir<InfoArchivo>('/api/dataset', { cuerpo }),
  conexiones: (senal?: AbortSignal) => pedir<Conexion[]>('/api/conexiones', { senal }),
  crearConexion: (cuerpo: NuevaConexion) => pedir<Conexion>('/api/conexiones', { cuerpo }),
  probarConexion: (cuerpo: NuevaConexion) => pedir<Mensaje>('/api/conexiones/probar', { cuerpo }),
  borrarConexion: (id: string) => pedir<void>(`/api/conexiones/${encodeURIComponent(id)}`, { metodo: 'DELETE' }),
  tablasBD: (id: string, senal?: AbortSignal) =>
    pedir<TablaBD[]>(`/api/conexiones/${encodeURIComponent(id)}/tablas`, { senal }),
  abrirBD: (cuerpo: CuerpoAbrirBD) => pedir<InfoArchivo>('/api/dataset/bd', { cuerpo }),
  filas: (
    p: { desde: number; cantidad: number; orden?: string; direccion?: Direccion; paso?: number },
    senal?: AbortSignal,
  ) => pedir<PaginaFilas>('/api/dataset/filas', { consulta: p, senal }),
  perfil: (paso?: number, senal?: AbortSignal) => pedir<Perfil>('/api/dataset/perfil', { consulta: { paso }, senal }),
  grafico: (
    p: { tipo: TipoGrafico; x: string; y?: string; agregacion?: Agregacion; paso?: number },
    senal?: AbortSignal,
  ) => pedir<Grafico>('/api/dataset/grafico', { consulta: p, senal }),
  viaje: (senal?: AbortSignal) => pedir<Viaje>('/api/pasos', { senal }),
  agregarPaso: (cuerpo: Paso, senal?: AbortSignal) => pedir<Viaje>('/api/pasos', { cuerpo, senal }),
  /** Quita el último paso. */
  deshacerPaso: () => pedir<Viaje>('/api/pasos/ultimo', { metodo: 'DELETE' }),
  quitarPasos: () => pedir<Viaje>('/api/pasos', { metodo: 'DELETE' }),
  /** Script de Python que repite el viaje hasta el paso `paso` (sin valor, el último). */
  script: (paso?: number, senal?: AbortSignal) => pedir<ScriptPython>('/api/pasos/script', { consulta: { paso }, senal }),
  /** Filas del paso `paso` (0 = origen; sin valor, el último) como archivo para guardar. */
  exportar: (formato: FormatoExportacion, paso: number | undefined, nombreAlterno: string, senal?: AbortSignal) =>
    pedirArchivo('/api/exportar', { formato, paso }, nombreAlterno, senal),
  sesiones: (senal?: AbortSignal) => pedir<Sesion[]>('/api/sesiones', { senal }),
  /** Guarda lo abierto y sus pasos con ese nombre. */
  guardarSesion: (nombre: string) => pedir<Sesion>('/api/sesiones', { cuerpo: { nombre } }),
  renombrarSesion: (id: string, nombre: string) =>
    pedir<Sesion>(`/api/sesiones/${encodeURIComponent(id)}`, { metodo: 'PATCH', cuerpo: { nombre } }),
  borrarSesion: (id: string) => pedir<void>(`/api/sesiones/${encodeURIComponent(id)}`, { metodo: 'DELETE' }),
  /** Archivo de la sesión para guardar en el equipo. */
  exportarSesion: (id: string, nombreAlterno: string, senal?: AbortSignal) =>
    pedirArchivo(`/api/sesiones/${encodeURIComponent(id)}/archivo`, {}, nombreAlterno, senal),
  /** `contenido` es el JSON leído de un archivo ajeno: el servidor lo valida, aquí no se interpreta. */
  importarSesion: (contenido: unknown) => pedir<Sesion>('/api/sesiones/importar', { cuerpo: contenido }),
  abrirSesion: (id: string) => pedir<SesionAbierta>(`/api/sesiones/${encodeURIComponent(id)}/abrir`, { metodo: 'POST' }),
}

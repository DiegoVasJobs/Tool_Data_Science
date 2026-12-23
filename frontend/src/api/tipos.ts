// Nombres cortos para los tipos del contrato (generados en esquema.ts; no se editan a mano).
import type { components } from './esquema.ts'

type Esquemas = components['schemas']

export type Archivo = Esquemas['Archivo']
export type Conexion = Esquemas['Conexion']
export type NuevaConexion = Esquemas['NuevaConexion']
export type Mensaje = Esquemas['Mensaje']
export type TablaBD = Esquemas['TablaBD']
export type Motor = Conexion['motor']
export type Columna = Esquemas['Columna']
export type InfoArchivo = Esquemas['InfoDataset']
export type PaginaFilas = Esquemas['PaginaFilas']
export type Perfil = Esquemas['Perfil']
export type PerfilColumna = Esquemas['PerfilColumna']
export type Grafico = Esquemas['Grafico']
export type Frecuente = Esquemas['Frecuente']
export type Histograma = Esquemas['Histograma']
export type Viaje = Esquemas['Viaje']
export type InfoPaso = Esquemas['InfoPaso']
export type Paso = InfoPaso['paso']
export type TipoPaso = Paso['tipo']
export type AgregacionPaso = Esquemas['AgregacionPaso']

export type TipoColumna = Columna['tipo']
export type TipoGrafico = Grafico['tipo']
export type Agregacion = Grafico['agregacion']
export type Direccion = 'asc' | 'desc'
export type Valor = Esquemas['Frecuente']['valor']
export type Fila = PaginaFilas['filas'][number]
export type ScriptPython = Esquemas['ScriptPython']
export type FormatoExportacion = 'csv' | 'parquet' | 'xlsx'

export type Sesion = Esquemas['Sesion']
export type SesionAbierta = Esquemas['SesionAbierta']
export type ContenidoSesion = Esquemas['ContenidoSesion']

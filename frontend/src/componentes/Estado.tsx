import type { ReactNode } from 'react'
import type { ErrorApi } from '../api/cliente.ts'

/** Mensaje de carga anunciado por lectores de pantalla. */
export function Cargando({ texto }: { texto: string }) {
  return (
    <p className="estado estado-carga" role="status" aria-live="polite">
      <span className="rueda" aria-hidden="true" />
      {texto}
    </p>
  )
}

/** Error con qué pasó (texto del servidor) y, si se puede, un botón para reintentar. */
export function MensajeError({ error, alReintentar }: { error: ErrorApi; alReintentar?: () => void }) {
  return (
    <div className="estado estado-error" role="status" aria-live="polite">
      <p>
        <strong>Error:</strong> {error.detalle}
      </p>
      {alReintentar && error.estado !== 401 && (
        <button type="button" className="boton" onClick={alReintentar}>
          Intentar de nuevo
        </button>
      )}
    </div>
  )
}

export function Vacio({ children }: { children: ReactNode }) {
  return <p className="estado estado-vacio">{children}</p>
}

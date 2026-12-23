import { useId, type RefObject } from 'react'

/** Campo de texto con etiqueta y error asociado. */
export function CampoNombre({
  etiqueta,
  valor,
  error,
  refCampo,
  alCambiar,
}: {
  etiqueta: string
  valor: string
  error: string
  refCampo: RefObject<HTMLInputElement | null>
  alCambiar: (valor: string) => void
}) {
  const id = useId()
  const idError = useId()
  return (
    <div className="campo">
      <label htmlFor={id}>{etiqueta}</label>
      <input
        id={id}
        ref={refCampo}
        type="text"
        value={valor}
        autoComplete="off"
        aria-invalid={error !== '' ? true : undefined}
        aria-describedby={error !== '' ? idError : undefined}
        onChange={(e) => alCambiar(e.target.value)}
      />
      {error !== '' && (
        <p id={idError} className="error-campo">
          {error}
        </p>
      )}
    </div>
  )
}

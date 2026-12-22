import { existsSync } from 'node:fs'
import { rm } from 'node:fs/promises'

// Borra la carpeta de datos temporal y comprueba que ya no existe.
export default async function globalTeardown() {
  const carpeta = process.env.TDS_E2E_DATOS
  if (!carpeta) return
  await rm(carpeta, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 })
  if (existsSync(carpeta)) throw new Error(`La carpeta temporal de datos no se borró: ${carpeta}`)
}

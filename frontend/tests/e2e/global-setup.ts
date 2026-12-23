import { spawnSync } from 'node:child_process'
import { createConnection } from 'node:net'
import { resolve } from 'node:path'

const PUERTO_POSTGRES = 55432

function puertoAbierto(puerto: number): Promise<boolean> {
  return new Promise((resolver) => {
    const socket = createConnection({ host: '127.0.0.1', port: puerto, timeout: 1500 })
    socket.once('connect', () => {
      socket.destroy()
      resolver(true)
    })
    socket.once('error', () => resolver(false))
    socket.once('timeout', () => {
      socket.destroy()
      resolver(false)
    })
  })
}

/**
 * Prepara las pruebas con PostgreSQL real (bases-datos.spec.ts). Si falta la variable
 * TDS_PRUEBA_CONTRASENA o el contenedor no responde, no hace nada: esas pruebas se saltan y las
 * demás siguen igual. Si todo está, siembra los datos ficticios con las mismas semillas de las
 * pruebas del backend (sin duplicarlas) y marca TDS_E2E_BD=1 para que el archivo las ejecute.
 * En el CI no se saltan nunca: si falta algo, falla (así un CI en verde siempre las corrió).
 */
export default async function globalSetup() {
  delete process.env.TDS_E2E_BD
  process.env.TDS_E2E_BD_MOTIVO = ''
  const saltar = (motivo: string) => {
    if (process.env.CI) throw new Error(`Las pruebas E2E de bases de datos no pueden correr en el CI: ${motivo}`)
    process.env.TDS_E2E_BD_MOTIVO = motivo
  }
  if (!process.env.TDS_PRUEBA_CONTRASENA) {
    saltar('falta la variable TDS_PRUEBA_CONTRASENA')
    return
  }
  if (!(await puertoAbierto(PUERTO_POSTGRES))) {
    saltar(`PostgreSQL no responde en 127.0.0.1:${PUERTO_POSTGRES} (use scripts/bd_pruebas.py e2e)`)
    return
  }
  const codigo =
    'import os; from tests.integracion_bd.semillas import DESTINOS, Entorno, sembrar; ' +
    "sembrar(Entorno(DESTINOS['postgresql'], os.environ['TDS_PRUEBA_CONTRASENA']))"
  const r = spawnSync('uv', ['run', '--locked', 'python', '-c', codigo], {
    cwd: resolve(import.meta.dirname, '..', '..', '..', 'backend'),
    env: process.env,
    encoding: 'utf-8',
  })
  if (r.status !== 0) {
    // Sin imprimir el entorno ni la contraseña: solo el final de lo que escribió el proceso.
    throw new Error(`No se pudo sembrar PostgreSQL (código ${r.status}):\n${(r.stderr || r.stdout).slice(-800)}`)
  }
  process.env.TDS_E2E_BD = '1'
}

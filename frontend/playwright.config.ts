// Pruebas E2E contra el build servido por el backend real (mismas cabeceras que el uso real).
//
// Antes de correr (en local): `npm run build` en esta carpeta. El backend lee `dist/index.html`
// al arrancar; si no existe, sirve una página de aviso y las pruebas fallan.
//
// Navegador: se usa el Chromium de Playwright. Si no está instalado (en local), se usa el Chrome
// del sistema (`channel: 'chrome'`). Para forzar uno: `E2E_CANAL=chrome` o `E2E_CANAL=chromium`.
//
// El backend guarda UN archivo abierto a la vez, por eso las pruebas van en serie (1 worker) y
// cada una abre el archivo que necesita.
import { existsSync, copyFileSync, mkdirSync, mkdtempSync, readdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { chromium, defineConfig, devices } from '@playwright/test'

const PUERTO = 8797
const URL_BASE = `http://127.0.0.1:${PUERTO}`

// La carpeta de datos temporal se crea una sola vez: este archivo también lo cargan los workers,
// que heredan la variable de entorno que fija el proceso principal.
function carpetaDatos(): string {
  const existente = process.env.TDS_E2E_DATOS
  if (existente) return existente
  const carpeta = mkdtempSync(join(tmpdir(), 'tds-e2e-'))
  const origen = resolve(import.meta.dirname, 'tests', 'fixtures')
  for (const nombre of readdirSync(origen)) copyFileSync(join(origen, nombre), join(carpeta, nombre))
  mkdirSync(join(import.meta.dirname, 'tests', 'e2e', 'capturas'), { recursive: true })
  process.env.TDS_E2E_DATOS = carpeta
  return carpeta
}

const datos = carpetaDatos()

const forzado = process.env.E2E_CANAL
const usarChromeDelSistema = forzado ? forzado === 'chrome' : !existsSync(chromium.executablePath())
const navegador = usarChromeDelSistema ? { channel: 'chrome' as const } : {}

export default defineConfig({
  testDir: './tests/e2e',
  outputDir: './test-results',
  globalSetup: './tests/e2e/global-setup.ts',
  globalTeardown: './tests/e2e/global-teardown.ts',
  workers: 1,
  fullyParallel: false,
  retries: process.env.CI ? 1 : 0,
  forbidOnly: !!process.env.CI,
  reporter: [['list'], ['html', { open: 'never' }]],
  timeout: 30_000,
  expect: { timeout: 10_000 },
  use: {
    baseURL: URL_BASE,
    trace: 'retain-on-failure',
    locale: 'es',
    // La interfaz desactiva las animaciones de ECharts con esta preferencia: capturas completas y estables.
    reducedMotion: 'reduce',
    ...navegador,
  },
  projects: [
    {
      name: 'celular',
      // Sin `isMobile`: ese modo cambia el viewport meta y el desplazamiento; aquí solo se mide el ancho de 360 px.
      use: { viewport: { width: 360, height: 740 }, hasTouch: true },
    },
    {
      name: 'escritorio',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 800 } },
    },
  ],
  webServer: {
    command: `uv run --locked python -m app --puerto ${PUERTO} --datos "${datos}"`,
    cwd: '../backend',
    url: `${URL_BASE}/`,
    timeout: 120_000,
    reuseExistingServer: !process.env.CI,
    // Almacén de credenciales en memoria solo para este servidor (ver backend/tests/keyring_e2e.py).
    // El servidor solo obedece a PYTHON_KEYRING_BACKEND si TDS_PERMITIR_KEYRING_PRUEBAS vale 1.
    env: {
      PYTHON_KEYRING_BACKEND: 'tests.keyring_e2e.KeyringMemoria',
      TDS_PERMITIR_KEYRING_PRUEBAS: '1',
    },
    stdout: 'pipe',
    stderr: 'pipe',
  },
})

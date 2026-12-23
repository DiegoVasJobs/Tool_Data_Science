import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  build: {
    // El backend sirve estos archivos tal cual; se avisa si un trozo pasa de 500 kB.
    chunkSizeWarningLimit: 500,
    rolldownOptions: {
      onLog(nivel, registro, manejar) {
        // react-compiler-runtime (dependencia de @xyflow/react) trae la directiva "use no memo", que
        // solo le habla al React Compiler; el proyecto no lo usa y el empaquetado no la necesita.
        // Se calla solo ese aviso de ese archivo: cualquier otro sigue apareciendo.
        if (registro.code === 'MODULE_LEVEL_DIRECTIVE' && registro.id?.includes('react-compiler-runtime')) return
        manejar(nivel, registro)
      },
      output: {
        // ECharts se carga bajo demanda (import dinámico) y se reparte en dos trozos.
        codeSplitting: {
          groups: [{ name: 'zrender', test: /node_modules[\\/]zrender/ }],
        },
      },
    },
  },
  test: {
    // Solo las pruebas unitarias; las E2E (tests/e2e) las corre Playwright.
    include: ['tests/unit/**/*.test.{ts,tsx}'],
  },
})

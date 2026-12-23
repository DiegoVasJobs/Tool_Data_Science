// Presupuesto de peso: mide en gzip lo que carga la página al abrirse y falla si pasa los límites.
// Uso: npm run presupuesto (después de npm run build). Solo usa módulos de Node.
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { gzipSync } from 'node:zlib'

const DIST = join(import.meta.dirname, '..', 'dist')
const LIMITE_ENTRADA_KB = 150
const LIMITE_ZRENDER_KB = 70

const kb = (bytes) => bytes / 1024
const gzip = (ruta) => gzipSync(readFileSync(ruta)).length

const html = readFileSync(join(DIST, 'index.html'), 'utf-8')
// Solo lo que `index.html` carga directamente (scripts y hojas de estilo); los trozos bajo demanda no cuentan.
const entrada = [...html.matchAll(/(?:src|href)="\/(assets\/[^"]+\.(?:js|css))"/g)].map((m) => m[1])
if (entrada.length === 0) {
  console.error('No se encontraron archivos de entrada en dist/index.html. Ejecute antes: npm run build')
  process.exit(1)
}

let totalEntrada = 0
for (const archivo of entrada) {
  const peso = gzip(join(DIST, archivo))
  totalEntrada += peso
  console.log(`  entrada  ${archivo}: ${kb(peso).toFixed(1)} KB gzip`)
}

const zrender = readdirSync(join(DIST, 'assets')).filter((n) => /^zrender.*\.js$/.test(n))
let totalZrender = 0
for (const nombre of zrender) {
  const peso = gzip(join(DIST, 'assets', nombre))
  totalZrender += peso
  console.log(`  zrender  assets/${nombre}: ${kb(peso).toFixed(1)} KB gzip`)
}

console.log(`Entrada total: ${kb(totalEntrada).toFixed(1)} KB gzip (límite ${LIMITE_ENTRADA_KB} KB)`)
console.log(`zrender total: ${kb(totalZrender).toFixed(1)} KB gzip (límite ${LIMITE_ZRENDER_KB} KB)`)

let falla = false
if (kb(totalEntrada) > LIMITE_ENTRADA_KB) {
  console.error(`Error: la entrada pesa ${kb(totalEntrada).toFixed(1)} KB gzip y el límite es ${LIMITE_ENTRADA_KB} KB.`)
  falla = true
}
if (zrender.length === 0) {
  console.error('Error: no se encontró el trozo de zrender en dist/assets.')
  falla = true
} else if (kb(totalZrender) > LIMITE_ZRENDER_KB) {
  console.error(`Error: zrender pesa ${kb(totalZrender).toFixed(1)} KB gzip y el límite es ${LIMITE_ZRENDER_KB} KB.`)
  falla = true
}
process.exit(falla ? 1 : 0)

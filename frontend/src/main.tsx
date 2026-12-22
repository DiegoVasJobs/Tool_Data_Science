import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import rutaIcono from './assets/favicon.svg'

// El icono se agrega aquí porque index.html no lleva el enlace y el servidor solo sirve /assets.
const icono = document.createElement('link')
icono.rel = 'icon'
icono.type = 'image/svg+xml'
icono.href = rutaIcono
document.head.appendChild(icono)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)

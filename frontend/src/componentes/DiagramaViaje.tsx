// Diagrama del viaje con React Flow. Es una vista, no un editor: nada se arrastra ni se conecta.
// Se carga bajo demanda (React.lazy) para no sumar su peso a la pantalla de entrada.
import { Handle, MarkerType, Position, ReactFlow, useNodesInitialized, useReactFlow, type Node, type NodeProps } from '@xyflow/react'
import '@xyflow/react/style.css'
import { useEffect, useMemo, useRef, type RefObject } from 'react'
import { altoDiagrama, type ArcoDiagrama, type DatosNodo, type NodoDiagrama } from '../lib/viaje.ts'

type NodoPaso = Node<DatosNodo & { alElegir: () => void }, 'paso'>

function NodoDelPaso({ data }: NodeProps<NodoPaso>) {
  return (
    // Tocar el nodo elige el paso con el puntero; con teclado se usa la lista de pasos.
    <div className={`nodo-paso${data.elegido ? ' nodo-paso-elegido' : ''}`} onClick={data.alElegir}>
      <Handle type="target" position={Position.Top} isConnectable={false} />
      <p className="nodo-paso-titulo">{data.titulo}</p>
      <p className="nodo-paso-detalle">{data.detalle}</p>
      {data.descartadas && <p className="nodo-paso-descartadas">{data.descartadas}</p>}
      {data.elegido && <p className="nodo-paso-marca">Mostrando este paso</p>}
      <Handle type="source" position={Position.Bottom} isConnectable={false} />
    </div>
  )
}

const tiposDeNodo = { paso: NodoDelPaso }
// Zoom fijo en 1: el texto de los nodos mide siempre 12 px. Si hay muchos pasos, la página se desplaza.
const opcionesAjuste = { padding: 0.1, minZoom: 1, maxZoom: 1 }

/** Vuelve a ajustar la vista cuando cambia el ancho del contenedor (por ejemplo, al girar el celular) o la cantidad de pasos. */
function AjusteAlTamano({ contenedor, cantidad }: { contenedor: RefObject<HTMLDivElement | null>; cantidad: number }) {
  const { fitView } = useReactFlow()
  const medidos = useNodesInitialized()
  // Con pasos nuevos, espera a que estén medidos y reajusta sin rehacer el diagrama.
  useEffect(() => {
    if (medidos) void fitView(opcionesAjuste)
  }, [cantidad, medidos, fitView])
  useEffect(() => {
    const elemento = contenedor.current
    if (!elemento) return
    let anterior = elemento.clientWidth
    const observador = new ResizeObserver(() => {
      if (elemento.clientWidth > 0 && elemento.clientWidth !== anterior) void fitView(opcionesAjuste)
      anterior = elemento.clientWidth
    })
    observador.observe(elemento)
    return () => observador.disconnect()
  }, [contenedor, fitView])
  return null
}

interface Props {
  nodos: NodoDiagrama[]
  arcos: ArcoDiagrama[]
  alElegir: (indice: number) => void
}

export default function DiagramaViaje({ nodos, arcos, alElegir }: Props) {
  const nodosConAccion = useMemo(
    () => nodos.map((n, i) => ({ ...n, data: { ...n.data, alElegir: () => alElegir(i) } })),
    [nodos, alElegir],
  )
  const aristas = useMemo(
    () => arcos.map((a) => ({ ...a, type: 'smoothstep', markerEnd: { type: MarkerType.ArrowClosed } })),
    [arcos],
  )
  const contenedor = useRef<HTMLDivElement>(null)
  const alto = altoDiagrama(nodos.length)
  return (
    // Los lectores de pantalla usan la lista de pasos, que dice lo mismo: el diagrama se oculta para ellos.
    <div className="diagrama-viaje" ref={contenedor} aria-hidden="true" style={{ height: alto }}>
      <ReactFlow
        nodes={nodosConAccion}
        edges={aristas}
        nodeTypes={tiposDeNodo}
        fitView
        fitViewOptions={opcionesAjuste}
        minZoom={1}
        maxZoom={1}
        nodesDraggable={false}
        nodesConnectable={false}
        nodesFocusable={false}
        edgesFocusable={false}
        elementsSelectable={false}
        disableKeyboardA11y
        panOnDrag={false}
        zoomOnScroll={false}
        zoomOnPinch={false}
        zoomOnDoubleClick={false}
        preventScrolling={false}
        proOptions={{ hideAttribution: true }}
      >
        <AjusteAlTamano contenedor={contenedor} cantidad={nodos.length} />
      </ReactFlow>
    </div>
  )
}

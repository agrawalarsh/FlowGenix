import { useEffect, useRef } from 'react'
import { DataSet } from 'vis-data'
import { Network, type Data } from 'vis-network'
import 'vis-network/styles/vis-network.min.css'
import { toVisNetworkData } from '../graphModel'
import type { GraphNode } from '../types'

type Props = {
  graphVersion: number
  nodeMap: Map<string, GraphNode>
  edgeKeys: Set<string>
  startDataset: string
  showSources: boolean
  selectedId: string | null
  onSelectNode: (id: string | null) => void
}

const COLOR: Record<string, { border: string }> = {
  cobol: { border: '#c2410c' },
  cobol_focus: { border: '#9a3412' },
  source: { border: '#166534' },
  dataset: { border: '#0369a1' },
  dataset_focus: { border: '#0369a1' },
}

export function VisLineageGraph({
  graphVersion,
  nodeMap,
  edgeKeys,
  startDataset,
  showSources,
  selectedId,
  onSelectNode,
}: Props) {
  const hostRef = useRef<HTMLDivElement>(null)
  const netRef = useRef<Network | null>(null)
  const nodesDsRef = useRef<DataSet<Record<string, unknown>> | null>(null)
  const onSelectRef = useRef(onSelectNode)
  onSelectRef.current = onSelectNode

  useEffect(() => {
    const el = hostRef.current
    if (!el) return

    const { nodes, edges, layout } = toVisNetworkData(nodeMap, edgeKeys, {
      startDataset,
      showSources,
      selectedId: null,
    })

    const nodesDs = new DataSet(nodes as Record<string, unknown>[])
    const edgesDs = new DataSet(edges as Record<string, unknown>[])
    nodesDsRef.current = nodesDs

    const data: Data = { nodes: nodesDs, edges: edgesDs }

    const options = {
      layout: layout.useHierarchical
        ? {
            hierarchical: {
              enabled: true,
              direction: 'LR' as const,
              levelSeparation: 180,
              treeSpacing: 160,
              sortMethod: 'directed' as const,
            },
          }
        : { hierarchical: { enabled: false } },
      physics: layout.useHierarchical
        ? { enabled: false }
        : {
            enabled: true,
            stabilization: { iterations: 120 },
            barnesHut: {
              gravitationalConstant: -12000,
              springLength: 180,
            },
          },
      edges: {
        smooth: true,
      },
      interaction: {
        hover: true,
        navigationButtons: true,
        zoomView: true,
        dragView: true,
      },
    }

    const net = new Network(el, data, options)
    netRef.current = net

    net.on('click', (p) => {
      if (p.nodes.length) onSelectRef.current(String(p.nodes[0]))
      else onSelectRef.current(null)
    })

    return () => {
      net.destroy()
      netRef.current = null
      nodesDsRef.current = null
    }
  }, [graphVersion, nodeMap, edgeKeys, startDataset, showSources])

  useEffect(() => {
    const ds = nodesDsRef.current
    if (!ds) return
    const ids = ds.getIds()
    const updates: Record<string, unknown>[] = []
    for (const raw of ids) {
      const id = String(raw)
      const meta = nodeMap.get(id)
      if (!meta) continue
      const c = COLOR[meta.type] ?? COLOR.cobol
      const isSel = selectedId === id
      updates.push({
        id,
        borderWidth: isSel ? 3 : 2,
        color: {
          border: isSel ? '#1d4ed8' : c.border,
        },
      })
    }
    if (updates.length) ds.update(updates)
  }, [selectedId, nodeMap, graphVersion])

  return <div className="vis-host" ref={hostRef} role="application" aria-label="Interactive lineage graph" />
}

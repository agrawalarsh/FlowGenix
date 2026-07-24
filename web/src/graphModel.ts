import type { GraphEdge, GraphNode } from './types'

const COLOR: Record<string, { bg: string; border: string; fg: string }> = {
  cobol: { bg: '#FFA500', border: '#c2410c', fg: '#1c1917' },
  cobol_focus: { bg: '#FF6B00', border: '#9a3412', fg: '#fff' },
  source: { bg: '#86efac', border: '#166534', fg: '#14532d' },
  dataset: { bg: '#7dd3fc', border: '#0369a1', fg: '#0c4a6e' },
  dataset_focus: { bg: '#00C2FF', border: '#0369a1', fg: '#082f49' },
}

function edgeKey(source: string, target: string, label: string | null | undefined): string {
  return `${source}\x1f${target}\x1f${label ?? ''}`
}

export function mergeGraph(
  nodeMap: Map<string, GraphNode>,
  edgeSet: Set<string>,
  nodes: GraphNode[],
  edges: GraphEdge[],
): void {
  for (const n of nodes) {
    nodeMap.set(n.id, { id: n.id, label: n.label, type: n.type })
  }
  for (const e of edges) {
    edgeSet.add(edgeKey(e.source, e.target, e.label ?? ''))
  }
}

export function parseEdgeKey(key: string): GraphEdge {
  const [source, target, label] = key.split('\x1f')
  return { source, target, label: label || null }
}

export function resolveStartNodeId(startDataset: string, nodeMap: Map<string, GraphNode>): string | null {
  const t = startDataset.trim().toUpperCase()
  if (!t) return null
  const direct = `DS:${t}`
  if (nodeMap.has(direct)) return direct
  for (const id of nodeMap.keys()) {
    if (id.toUpperCase().includes(t)) return id
  }
  return null
}

/** BFS upstream levels from the focus dataset (matches Streamlit agraph behaviour). */
export function computeUpstreamLevels(
  startNodeId: string | null,
  nodeMap: Map<string, GraphNode>,
  edgeKeys: Set<string>,
): Map<string, number> | null {
  if (!startNodeId) return null
  const edges: GraphEdge[] = [...edgeKeys].map(parseEdgeKey)
  const levels = new Map<string, number>()
  levels.set(startNodeId, 0)
  let front = new Set<string>([startNodeId])
  let depth = 0
  while (front.size && depth < 100) {
    const next = new Set<string>()
    for (const cur of front) {
      for (const e of edges) {
        if (e.target === cur && !levels.has(e.source)) {
          levels.set(e.source, (levels.get(cur) ?? 0) + 1)
          next.add(e.source)
        }
      }
    }
    front = next
    depth++
  }
  const visible = [...nodeMap.keys()]
  const allHaveLevel = visible.every((id) => levels.has(id))
  return allHaveLevel ? levels : null
}

export function toVisNetworkData(
  nodeMap: Map<string, GraphNode>,
  edgeKeys: Set<string>,
  options: {
    startDataset: string
    showSources: boolean
    selectedId: string | null
  },
) {
  const startId = resolveStartNodeId(options.startDataset, nodeMap)
  const levels = computeUpstreamLevels(startId, nodeMap, edgeKeys)
  const n = nodeMap.size
  const e = edgeKeys.size
  const largeGraph = n > 250 || e > 1000
  const useHierarchical = !largeGraph && levels !== null

  const nodes: unknown[] = []
  for (const [id, meta] of nodeMap) {
    if (!options.showSources && meta.type === 'source') continue
    const c = COLOR[meta.type] ?? COLOR.cobol
    let label = meta.label || id
    if (meta.type.startsWith('cobol') && id.startsWith('SORT@')) {
      try {
        const proc = id.split('@', 2)[1] ?? ''
        label = `SORT@${proc.replace('.txt', '')}`
      } catch {
        label = 'SORT'
      }
    }
    const isSel = options.selectedId === id
    const node: Record<string, unknown> = {
      id,
      label,
      shape: meta.type.includes('dataset') || meta.type === 'source' ? 'ellipse' : 'box',
      margin: 12,
      font: { color: c.fg, size: meta.type.includes('focus') ? 15 : 14, face: 'Inter, system-ui, sans-serif' },
      color: {
        background: c.bg,
        border: isSel ? '#1d4ed8' : c.border,
        highlight: { background: c.bg, border: '#1d4ed8' },
        hover: { background: c.bg, border: '#2563eb' },
      },
      borderWidth: isSel ? 3 : 2,
    }
    if (useHierarchical && levels?.has(id)) {
      node.level = levels.get(id)!
    }
    nodes.push(node)
  }

  const allowed = new Set(nodes.map((x) => (x as { id: string }).id))
  const visEdges: unknown[] = []
  let ei = 0
  for (const key of edgeKeys) {
    const { source, target, label } = parseEdgeKey(key)
    if (!allowed.has(source) || !allowed.has(target)) continue
    const metaS = nodeMap.get(source)
    const metaT = nodeMap.get(target)
    if (!options.showSources && (metaS?.type === 'source' || metaT?.type === 'source')) continue

    let isStartDsEdge = false
    if (typeof target === 'string') {
      const parts = target.split(':', 2)
      if (parts.length === 2) {
        const core = parts[1]
        if ((label || '').toUpperCase() === core.toUpperCase()) isStartDsEdge = true
      }
    }
    const lbl = label || ''
    visEdges.push({
      id: `e${ei++}`,
      from: source,
      to: target,
      label: lbl,
      arrows: 'to',
      font: { align: 'middle', size: 11, strokeWidth: 0, color: '#475569' },
      color: isStartDsEdge ? { color: '#FF6B6B', highlight: '#ef4444' } : { color: '#94a3b8', highlight: '#64748b' },
      width: isStartDsEdge ? 2.5 : 1.5,
    })
  }

  return { nodes, edges: visEdges, layout: { useHierarchical, largeGraph } as const }
}

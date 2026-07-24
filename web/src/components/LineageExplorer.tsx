import { useCallback, useMemo, useState } from 'react'
import { excelDownloadUrl, fetchGraphJson, pngDownloadUrl } from '../api'
import { mergeGraph, parseEdgeKey } from '../graphModel'
import type { GraphEdge, GraphNode } from '../types'
import { VisLineageGraph } from './VisLineageGraph'

export type GraphState = {
  nodes: Map<string, GraphNode>
  edges: Set<string>
}

type Props = {
  datasets: string[]
  startDataset: string
  onStartDatasetChange: (v: string) => void
  depth: number
  onDepthChange: (v: number) => void
  graphVersion: number
  onGraphVersionBump: () => void
}

function emptyGraph(): GraphState {
  return { nodes: new Map(), edges: new Set() }
}

export function LineageExplorer({
  datasets,
  startDataset,
  onStartDatasetChange,
  depth,
  onDepthChange,
  graphVersion,
  onGraphVersionBump,
}: Props) {
  const [graph, setGraph] = useState<GraphState>(emptyGraph)
  const [showSources, setShowSources] = useState(true)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [expandBy, setExpandBy] = useState(1)
  const [selExpandDepth, setSelExpandDepth] = useState(3)
  const [selDatasets, setSelDatasets] = useState<string[]>([])

  const hasGraph = graph.nodes.size > 0

  const incomingForSelected = useMemo(() => {
    if (!selectedId) return []
    const labels = new Set<string>()
    for (const k of graph.edges) {
      const e = parseEdgeKey(k)
      if (e.target === selectedId && e.label) labels.add(e.label)
    }
    return [...labels].sort()
  }, [graph.edges, selectedId])

  const loadGraph = useCallback(async () => {
    setError(null)
    const name = startDataset.trim()
    if (!name) {
      setError('Enter a dataset name (for example PFC8A.RBILLSRT).')
      return
    }
    setBusy(true)
    try {
      const data = await fetchGraphJson(name, depth)
      const nm = new Map<string, GraphNode>()
      const es = new Set<string>()
      mergeGraph(nm, es, data.nodes, data.edges)
      setGraph({ nodes: nm, edges: es })
      setSelectedId(null)
      onGraphVersionBump()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load graph.')
    } finally {
      setBusy(false)
    }
  }, [startDataset, depth, onGraphVersionBump])

  const clearGraph = useCallback(() => {
    setGraph(emptyGraph())
    setSelectedId(null)
    setError(null)
    onGraphVersionBump()
  }, [onGraphVersionBump])

  const expandAllUpstream = useCallback(async () => {
    if (!hasGraph || !startDataset.trim()) return
    setBusy(true)
    setError(null)
    const nextDepth = depth + expandBy
    try {
      const data = await fetchGraphJson(startDataset.trim(), nextDepth)
      setGraph((g) => {
        const nm = new Map(g.nodes)
        const es = new Set(g.edges)
        mergeGraph(nm, es, data.nodes, data.edges)
        return { nodes: nm, edges: es }
      })
      onDepthChange(nextDepth)
      onGraphVersionBump()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Expand failed.')
    } finally {
      setBusy(false)
    }
  }, [hasGraph, startDataset, depth, expandBy, onDepthChange, onGraphVersionBump])

  const expandSelectedInputs = useCallback(async () => {
    if (!selDatasets.length) return
    setBusy(true)
    setError(null)
    try {
      const chunks: { nodes: GraphNode[]; edges: GraphEdge[] }[] = []
      for (const ds of selDatasets) {
        chunks.push(await fetchGraphJson(ds, selExpandDepth))
      }
      setGraph((g) => {
        const nm = new Map(g.nodes)
        const es = new Set(g.edges)
        for (const data of chunks) {
          mergeGraph(nm, es, data.nodes, data.edges)
        }
        return { nodes: nm, edges: es }
      })
      onGraphVersionBump()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Expand failed.')
    } finally {
      setBusy(false)
    }
  }, [selDatasets, selExpandDepth, onGraphVersionBump])

  return (
    <section className="panel lineage-panel" aria-labelledby="lineage-heading">
      <div className="panel-head">
        <h2 id="lineage-heading">Lineage explorer</h2>
        <p className="panel-lead">
          Trace upstream producers and programs for any dataset in the indexed landscape.
        </p>
      </div>

      <div className="lineage-toolbar">
        <div className="field-group field-grow">
          <label htmlFor="dataset-input">Start dataset</label>
          <input
            id="dataset-input"
            className="input"
            list="dataset-suggestions"
            value={startDataset}
            onChange={(e) => onStartDatasetChange(e.target.value)}
            placeholder="e.g. PFC8A.RBILLSRT"
            autoComplete="off"
          />
          <datalist id="dataset-suggestions">
            {datasets.slice(0, 500).map((d) => (
              <option key={d} value={d} />
            ))}
          </datalist>
        </div>
        <div className="field-group">
          <label htmlFor="depth-input">Traversal depth</label>
          <input
            id="depth-input"
            className="input input-narrow"
            type="number"
            min={1}
            max={50}
            value={depth}
            onChange={(e) => onDepthChange(Math.min(50, Math.max(1, Number(e.target.value) || 3)))}
          />
        </div>
        <div className="toolbar-actions">
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void loadGraph()}>
            {busy ? 'Loading…' : 'Load graph'}
          </button>
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={clearGraph}>
            Clear
          </button>
        </div>
      </div>

      <div className="lineage-options">
        <label className="check">
          <input type="checkbox" checked={showSources} onChange={(e) => setShowSources(e.target.checked)} />
          Show external SOURCE nodes
        </label>
      </div>

      {error ? (
        <div className="alert alert-error" role="alert">
          {error}
        </div>
      ) : null}

      <div className="lineage-body">
        <div className="graph-wrap">
          {hasGraph ? (
            <VisLineageGraph
              graphVersion={graphVersion}
              nodeMap={graph.nodes}
              edgeKeys={graph.edges}
              startDataset={startDataset}
              showSources={showSources}
              selectedId={selectedId}
              onSelectNode={setSelectedId}
            />
          ) : (
            <div className="graph-placeholder">
              <p>Load a dataset to render the interactive graph.</p>
              <p className="muted">Pan and zoom with the mouse; click a node for details and expansion options.</p>
            </div>
          )}
        </div>

        <aside className="lineage-aside" aria-label="Graph tools and legend">
          <div className="card">
            <h3>Legend</h3>
            <ul className="legend">
              <li>
                <span className="swatch swatch-prog" /> Programs &amp; steps
              </li>
              <li>
                <span className="swatch swatch-ds" /> Datasets
              </li>
              <li>
                <span className="swatch swatch-src" /> External sources
              </li>
            </ul>
          </div>

          <div className="card">
            <h3>Expand upstream</h3>
            <p className="muted small">Increase traversal depth and merge additional nodes into the current view.</p>
            <div className="field-group">
              <label htmlFor="expand-by">Increase depth by</label>
              <input
                id="expand-by"
                className="input input-narrow"
                type="number"
                min={1}
                max={5}
                value={expandBy}
                onChange={(e) => setExpandBy(Math.min(5, Math.max(1, Number(e.target.value) || 1)))}
              />
            </div>
            <button
              type="button"
              className="btn btn-secondary btn-block"
              disabled={busy || !hasGraph}
              onClick={() => void expandAllUpstream()}
            >
              Expand all upstream
            </button>
          </div>

          <div className="card">
            <h3>Selected node</h3>
            {!selectedId ? (
              <p className="muted small">Click a node in the graph to inspect labeled inputs.</p>
            ) : (
              <>
                <p className="mono small wrap">{selectedId}</p>
                {incomingForSelected.length === 0 ? (
                  <p className="muted small">No labeled inputs in the current view.</p>
                ) : (
                  <>
                    <label className="small" htmlFor="ms-exp">
                      Expand upstream for dataset(s)
                    </label>
                    <select
                      id="ms-exp"
                      className="input"
                      multiple
                      size={Math.min(8, incomingForSelected.length)}
                      value={selDatasets}
                      onChange={(e) => {
                        const opts = [...e.target.selectedOptions].map((o) => o.value)
                        setSelDatasets(opts)
                      }}
                    >
                      {incomingForSelected.map((d) => (
                        <option key={d} value={d}>
                          {d}
                        </option>
                      ))}
                    </select>
                    <div className="field-group">
                      <label htmlFor="sel-depth">Depth</label>
                      <input
                        id="sel-depth"
                        className="input input-narrow"
                        type="number"
                        min={1}
                        max={10}
                        value={selExpandDepth}
                        onChange={(e) =>
                          setSelExpandDepth(Math.min(10, Math.max(1, Number(e.target.value) || 3)))
                        }
                      />
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary btn-block"
                      disabled={busy || selDatasets.length === 0}
                      onClick={() => void expandSelectedInputs()}
                    >
                      Merge selected into graph
                    </button>
                  </>
                )}
              </>
            )}
          </div>

          <div className="card">
            <h3>Exports</h3>
            {!hasGraph || !startDataset.trim() ? (
              <p className="muted small">Load a graph to enable downloads.</p>
            ) : (
              <div className="stack">
                <a
                  className="btn btn-outline btn-block"
                  href={excelDownloadUrl(startDataset.trim(), depth)}
                  target="_blank"
                  rel="noreferrer"
                >
                  Download Excel
                </a>
                <a
                  className="btn btn-outline btn-block"
                  href={pngDownloadUrl(startDataset.trim())}
                  target="_blank"
                  rel="noreferrer"
                >
                  Download PNG
                </a>
              </div>
            )}
          </div>
        </aside>
      </div>
    </section>
  )
}

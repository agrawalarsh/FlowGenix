import { useCallback, useEffect, useState } from 'react'
import { API_BASE } from './config'
import { fetchDatasets, fetchHealth } from './api'
import { AssistantChat } from './components/AssistantChat'
import { LineageExplorer } from './components/LineageExplorer'

export default function App() {
  const [apiOk, setApiOk] = useState<boolean | null>(null)
  const [datasets, setDatasets] = useState<string[]>([])
  const [startDataset, setStartDataset] = useState('')
  const [depth, setDepth] = useState(3)
  const [graphVersion, setGraphVersion] = useState(0)

  const bumpGraph = useCallback(() => setGraphVersion((v) => v + 1), [])

  useEffect(() => {
    let cancelled = false
    fetchHealth()
      .then(() => {
        if (!cancelled) setApiOk(true)
      })
      .catch(() => {
        if (!cancelled) setApiOk(false)
      })
    fetchDatasets()
      .then((d) => {
        if (!cancelled) setDatasets(d)
      })
      .catch(() => {
        if (!cancelled) setDatasets([])
      })
    return () => {
      cancelled = true
    }
  }, [])

  return (
    <div className="app-shell">
      <header className="site-header">
        <div className="brand">
          <span className="brand-mark" aria-hidden />
          <div>
            <div className="brand-name">FlowGenix</div>
            <div className="brand-tag">Lineage intelligence</div>
          </div>
        </div>
        <div className="header-actions">
          <span
            className={`status-pill ${apiOk === null ? '' : apiOk ? 'status-ok' : 'status-bad'}`}
            title={`API: ${API_BASE}`}
          >
            {apiOk === null ? 'Checking API…' : apiOk ? 'API connected' : 'API unreachable'}
          </span>
        </div>
      </header>

      <main className="main-grid">
        <LineageExplorer
          datasets={datasets}
          startDataset={startDataset}
          onStartDatasetChange={setStartDataset}
          depth={depth}
          onDepthChange={setDepth}
          graphVersion={graphVersion}
          onGraphVersionBump={bumpGraph}
        />
        <AssistantChat contextDataset={startDataset} contextDepth={depth} />
      </main>

      <footer className="site-footer">
        <p>
          FlowGenix visualises metadata extracted from COBOL, JCL, and PROC sources. Customer-facing experience —
          internal data governance remains your responsibility.
        </p>
      </footer>
    </div>
  )
}

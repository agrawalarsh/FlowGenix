import { useCallback, useEffect, useRef, useState } from 'react'
import { fetchChatConfig, postChat } from '../api'
import type { ChatConfig, ChatResponse } from '../types'

type Msg = { role: 'user' | 'assistant'; payload: ChatResponse | { text: string } }

type Props = {
  contextDataset: string
  contextDepth: number
}

export function AssistantChat({ contextDataset, contextDepth }: Props) {
  const [config, setConfig] = useState<ChatConfig | null>(null)
  const [input, setInput] = useState('')
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let cancelled = false
    fetchChatConfig()
      .then((c) => {
        if (!cancelled) setConfig(c)
      })
      .catch(() => {
        if (!cancelled) setConfig(null)
      })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [msgs, busy])

  const send = useCallback(async () => {
    const q = input.trim()
    if (!q) return
    setErr(null)
    setInput('')
    setMsgs((m) => [...m, { role: 'user', payload: { text: q } }])
    setBusy(true)
    try {
      const resp = await postChat({
        question: q,
        dataset: contextDataset.trim() || null,
        depth: contextDepth,
      })
      setMsgs((m) => [...m, { role: 'assistant', payload: resp }])
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Request failed.')
      setMsgs((m) => [
        ...m,
        {
          role: 'assistant',
          payload: {
            text: 'We could not complete that request. Please try again in a moment.',
          },
        },
      ])
    } finally {
      setBusy(false)
    }
  }, [input, contextDataset, contextDepth])

  return (
    <section className="panel chat-panel" aria-labelledby="chat-heading">
      <div className="panel-head">
        <h2 id="chat-heading">FlowGenix assistant</h2>
        <p className="panel-lead">
          Ask about producers, consumers, lineage paths, and document snippets. Answers are grounded in your
          indexed metadata; verify critical paths in the graph.
        </p>
      </div>

      <div className="chat-disclaimer">
        <strong>Accuracy.</strong> Generated text may be incomplete or incorrect. Always confirm against official
        specifications and the lineage graph before making operational decisions.
      </div>

      {config ? (
        <div className="chat-meta-bar">
          <span className={`pill ${config.llm_enabled ? 'pill-ok' : 'pill-warn'}`}>
            {config.llm_enabled ? 'AI answers enabled' : 'Deterministic mode'}
          </span>
          {config.deployment ? (
            <span className="muted small">Model deployment: {config.deployment}</span>
          ) : null}
        </div>
      ) : null}

      {err ? (
        <div className="alert alert-error" role="alert">
          {err}
        </div>
      ) : null}

      <div className="chat-context muted small">
        Context: dataset <span className="mono">{contextDataset.trim() || '—'}</span>, depth{' '}
        <span className="mono">{contextDepth}</span>
      </div>

      <div className="chat-thread" role="log" aria-live="polite" aria-relevant="additions">
        {msgs.length === 0 ? (
          <div className="chat-empty">
            <p>Try one of these to get started:</p>
            <ul>
              <li>Who produces PFC8A.RBILLSRT?</li>
              <li>Show upstream path for PFC8A.RBILLSRT</li>
              <li>What programs consume PFC8A.RBILLSRT?</li>
            </ul>
          </div>
        ) : null}

        {msgs.map((m, i) =>
          m.role === 'user' ? (
            <div key={i} className="bubble bubble-user">
              <div className="bubble-label">You</div>
              <div className="bubble-body">{'text' in m.payload ? m.payload.text : ''}</div>
            </div>
          ) : (
            <AssistantBubble key={i} payload={m.payload as ChatResponse | { text: string }} />
          ),
        )}

        {busy ? (
          <div className="bubble bubble-assistant thinking" aria-busy="true">
            <div className="bubble-label">Assistant</div>
            <div className="bubble-body">
              <span className="dots" aria-hidden>
                <span />
                <span />
                <span />
              </span>{' '}
              Working on your question…
            </div>
          </div>
        ) : null}
        <div ref={bottomRef} />
      </div>

      <div className="chat-composer">
        <label htmlFor="chat-q" className="sr-only">
          Your question
        </label>
        <textarea
          id="chat-q"
          className="input chat-input"
          rows={2}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about lineage, programs, JCL, or COBOL…"
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              if (!busy) void send()
            }
          }}
        />
        <button type="button" className="btn btn-primary chat-send" disabled={busy} onClick={() => void send()}>
          Send
        </button>
      </div>
    </section>
  )
}

function AssistantBubble({ payload }: { payload: ChatResponse | { text: string } }) {
  if ('text' in payload && !('answer' in payload)) {
    return (
      <div className="bubble bubble-assistant">
        <div className="bubble-label">Assistant</div>
        <div className="bubble-body">{payload.text}</div>
      </div>
    )
  }
  const p = payload as ChatResponse
  return (
    <div className="bubble bubble-assistant">
      <div className="bubble-label">Assistant</div>
      <div className="bubble-body markdown-lite">{p.answer}</div>
      <div className="bubble-meta">
        {p.intent ? <span className="tag">Intent: {p.intent}</span> : null}
        {p.dataset ? <span className="tag">Dataset: {p.dataset}</span> : null}
        <span className="tag">Depth: {p.depth}</span>
      </div>
      {p.evidence?.length ? (
        <details className="evidence">
          <summary>Supporting evidence ({p.evidence.length})</summary>
          <ol>
            {p.evidence.map((line, i) => (
              <li key={i} className="mono small evidence-line">
                {line}
              </li>
            ))}
          </ol>
        </details>
      ) : null}
      {p.suggestions?.length ? (
        <div className="suggestions">
          <span className="muted small">Try next:</span>
          <div className="chip-row">
            {p.suggestions.map((s, i) => (
              <span key={i} className="chip">
                {s}
              </span>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  )
}

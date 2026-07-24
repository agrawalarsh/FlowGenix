import { API_BASE } from './config'
import type { ChatConfig, ChatResponse, GraphJson } from './types'

async function parseJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText
    try {
      const j = await res.json()
      if (j?.detail) detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch {
      /* ignore */
    }
    throw new Error(detail || `HTTP ${res.status}`)
  }
  return res.json() as Promise<T>
}

export async function fetchHealth(): Promise<{ status: string; message?: string }> {
  const res = await fetch(`${API_BASE}/`)
  return parseJson(res)
}

export async function fetchSummary(): Promise<Record<string, number>> {
  const res = await fetch(`${API_BASE}/summary`)
  return parseJson(res)
}

export async function fetchDatasets(): Promise<string[]> {
  const res = await fetch(`${API_BASE}/datasets`)
  return parseJson(res)
}

export async function fetchGraphJson(
  fileName: string,
  maxDepth: number,
  signal?: AbortSignal,
): Promise<GraphJson> {
  const q = new URLSearchParams({ file_name: fileName, max_depth: String(maxDepth) })
  const res = await fetch(`${API_BASE}/file-flow-graph-json?${q}`, { signal })
  return parseJson(res)
}

export async function postChat(
  body: { question: string; dataset?: string | null; depth: number },
  signal?: AbortSignal,
): Promise<ChatResponse> {
  const res = await fetch(`${API_BASE}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  return parseJson(res)
}

export async function fetchChatConfig(): Promise<ChatConfig> {
  const res = await fetch(`${API_BASE}/chat-config`)
  return parseJson(res)
}

export function excelDownloadUrl(fileName: string, maxDepth: number): string {
  const q = new URLSearchParams({ file_name: fileName, max_depth: String(maxDepth) })
  return `${API_BASE}/file-flow-graph-xlsx?${q}`
}

export function pngDownloadUrl(fileName: string): string {
  const q = new URLSearchParams({ file_name: fileName })
  return `${API_BASE}/file-flow-graph?${q}`
}

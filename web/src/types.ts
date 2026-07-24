export type GraphNode = {
  id: string
  label: string
  type: string
}

export type GraphEdge = {
  source: string
  target: string
  label: string | null
}

export type GraphJson = {
  nodes: GraphNode[]
  edges: GraphEdge[]
}

export type ChatResponse = {
  intent: string
  dataset?: string | null
  depth: number
  answer: string
  evidence: string[]
  suggestions: string[]
}

export type ChatConfig = {
  llm_enabled: boolean
  require_llm: boolean
  provider: string
  deployment?: string | null
  api_version?: string
}

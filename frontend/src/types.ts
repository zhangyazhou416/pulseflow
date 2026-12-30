export interface Project {
  id: string
  name: string
  workspace: string
  created_at: string
}

export interface FileEntry {
  name: string
  path: string
  is_dir: boolean
  size: number
}

export type ToolStatus = 'running' | 'ok' | 'error'

export interface TextItem {
  kind: 'text'
  text: string
}

export interface ToolItem {
  kind: 'tool'
  id: string
  name: string
  arguments: Record<string, unknown>
  status: ToolStatus
  summary: string
}

export type TurnItem = TextItem | ToolItem

export interface Turn {
  role: 'user' | 'assistant'
  items: TurnItem[]
}

export interface ChatEvent {
  type: 'message_delta' | 'tool_start' | 'tool_end' | 'plan' | 'done' | 'error'
  text?: string
  id?: string
  name?: string
  arguments?: Record<string, unknown>
  ok?: boolean
  summary?: string
  message?: string
}

export interface FlowNode {
  id: string
  label: string
  tool: string
  status: ToolStatus
  detail: string
}

export interface FlowEdge {
  source: string
  target: string
}

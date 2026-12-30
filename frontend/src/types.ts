export interface Project {
  id: string
  name: string
  workspace: string
  created_at: string
  /** 本项目对话期间产生的 processed_xxx 目录名，删项目时连带清理 */
  processed?: string[]
  /** 本项目专属 psrmcp 会话的 ses_* 目录名，删项目时连带清理 */
  sessions?: string[]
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
  /** plan_processing 卡片专属：解析出的可编辑步骤 */
  planSteps?: PlanStep[]
}

export interface PlanStep {
  id: string
  tool: string
  args: Record<string, unknown>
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
  steps?: PlanStep[]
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

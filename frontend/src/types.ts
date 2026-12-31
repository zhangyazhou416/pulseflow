export interface Project {
  id: string
  name: string
  workspace: string
  created_at: string
  /** Processed run dirs produced by this project (workspace-relative), removed with the project */
  processed?: string[]
  /** ses_* dir names of this project's own psrmcp session, removed with the project */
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

export interface WfStep {
  /** 1-based step index */
  index: number
  /** Step name, e.g. fold */
  name: string
  /** Tool name, e.g. dedisperse */
  tool: string
  status: ToolStatus | 'skipped'
  detail?: string
}

export interface ToolItem {
  kind: 'tool'
  id: string
  name: string
  arguments: Record<string, unknown>
  status: ToolStatus
  summary: string
  /** plan_processing cards only: parsed editable steps */
  planSteps?: PlanStep[]
  /** workflow_run cards only: per-step status parsed from the result summary */
  wfSteps?: WfStep[]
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
  status: ToolStatus | 'skipped'
  detail: string
  /** ToolItem id this node was built from (step nodes point at their workflow card) */
  refId: string
}

export interface FlowEdge {
  source: string
  target: string
}

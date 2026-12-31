import { defineStore } from 'pinia'
import { api, streamChat, streamPlanExecute } from '../api'
import type {
  ChatEvent,
  FlowEdge,
  FlowNode,
  PlanStep,
  TextItem,
  ToolItem,
  Turn,
  WfStep,
} from '../types'

function shortArgs(args: Record<string, unknown>): string {
  const keys = ['input', 'archive', 'path', 'file', 'goal', 'template', 'dm', 'source']
  const parts: string[] = []
  for (const k of keys) {
    const v = args[k]
    if (typeof v === 'string' || typeof v === 'number') parts.push(String(v))
    if (parts.length >= 2) break
  }
  return parts.join(' · ') || Object.keys(args).slice(0, 3).join(', ')
}

/** Parse per-step status lines from workflow_run / job_get result summaries:
 *  "- ✓ 1. fold (dedisperse): Dedispersion complete…" / "- ✗ 1. … — [E_…] …" */
function parseWorkflowSteps(summary: string): WfStep[] {
  const steps: WfStep[] = []
  const mark: Record<string, WfStep['status']> = { '✓': 'ok', '✗': 'error', '⏭': 'skipped' }
  for (const line of summary.split('\n')) {
    const m = line.match(/^\s*-\s*([✓✗⏭⚠]?)\s*(\d+)\.\s*([\w-]+)\s*\(([\w-]+)\)\s*[:：—-]\s*(.*)$/)
    if (!m) continue
    steps.push({
      index: Number(m[2]),
      name: m[3],
      tool: m[4],
      status: mark[m[1]] ?? 'running',
      detail: m[5].slice(0, 100),
    })
  }
  return steps
}

export const useSessionStore = defineStore('session', {
  state: () => ({
    sessionId: crypto.randomUUID(),
    projectId: localStorage.getItem('pulseflow.project') ?? '',
    workspace: '',
    turns: [] as Turn[],
    streaming: false,
    flowNodes: [] as FlowNode[],
    flowEdges: [] as FlowEdge[],
    controller: null as AbortController | null,
  }),
  getters: {
    /** Only feed completed text back to the model; tool cards stay UI-side and the tool loop is rebuilt by the backend each turn. */
    history(state): { role: string; content: string }[] {
      return state.turns
        .map((t) => ({
          role: t.role,
          content: t.items
            .filter((i): i is TextItem => i.kind === 'text')
            .map((i) => i.text)
            .join(''),
        }))
        .filter((m) => m.content)
    },
  },
  actions: {
    setProject(id: string) {
      this.projectId = id
      localStorage.setItem('pulseflow.project', id)
    },
    /** Load the last conversation when entering/switching projects; clear context when none exists. */
    async loadConversation(id: string) {
      this.turns = []
      this.flowNodes = []
      this.flowEdges = []
      try {
        const data = await api.getConversation(id)
        if (data && Array.isArray(data.turns)) {
          this.sessionId = data.session_id || crypto.randomUUID()
          this.turns = data.turns as Turn[]
          this.rebuildFlow()
          return
        }
      } catch {
        /* backend down: treat as no archive */
      }
      this.sessionId = crypto.randomUUID()
    },
    /** Rebuild the flow graph from tool cards in turns (history replay); workflow_run expands into per-step nodes. */
    rebuildFlow() {
      this.flowNodes = []
      this.flowEdges = []
      for (const t of this.turns) {
        for (const it of t.items) {
          if (it.kind !== 'tool') continue
          this.addFlowNode(it.id, it.name, shortArgs(it.arguments), it.id)
          const node = this.flowNodes.find((n) => n.id === it.id)
          if (node) {
            node.status = it.status
            node.detail = (it.summary ?? '').slice(0, 80)
          }
          if (it.name === 'workflow_run') {
            // Historical cards saved before this feature have no wfSteps: backfill from the summary
            if (!it.wfSteps?.length) it.wfSteps = parseWorkflowSteps(it.summary ?? '')
            for (const s of it.wfSteps ?? []) {
              this.addFlowNode(`${it.id}:s${s.index}`, `${s.index}. ${s.tool}`, s.detail ?? '', it.id)
              const sn = this.flowNodes[this.flowNodes.length - 1]
              sn.status = s.status
            }
          }
        }
      }
    },
    async saveConversation() {
      if (!this.projectId) return
      try {
        await api.saveConversation(this.projectId, {
          session_id: this.sessionId,
          turns: JSON.parse(JSON.stringify(this.turns)) as unknown[],
        })
      } catch {
        /* save failure must not interrupt the conversation */
      }
    },
    newChat() {
      this.turns = []
      this.flowNodes = []
      this.flowEdges = []
      this.sessionId = crypto.randomUUID()
      this.saveConversation()
    },
    stop() {
      this.controller?.abort()
      this.controller = null
      this.streaming = false
      this.saveConversation()
    },
    /** Execute a plan directly with edited steps (bypassing the LLM); reuses the chat event handling. */
    async executePlan(steps: PlanStep[], label?: string) {
      if (this.streaming || !steps.length) return
      const summary = label ?? steps.map((s) => s.tool).join(' → ')
      this.turns.push({ role: 'user', items: [{ kind: 'text', text: `⚙ 直接执行：${summary}` }] })
      const turn: Turn = { role: 'assistant', items: [] }
      this.turns.push(turn)

      this.streaming = true
      this.controller = new AbortController()
      try {
        await streamPlanExecute(
          { project_id: this.projectId || null, steps },
          (ev) => this.applyEvent(turn, ev),
          this.controller.signal,
        )
      } catch (err) {
        const last = turn.items[turn.items.length - 1]
        if (last && last.kind === 'text') last.text += `\n\n**连接中断**: ${(err as Error).message}`
        else turn.items.push({ kind: 'text', text: `**连接中断**: ${(err as Error).message}` })
      } finally {
        this.streaming = false
        this.controller = null
        this.saveConversation()
      }
    },
    async send(text: string) {
      if (!text.trim() || this.streaming) return
      this.turns.push({ role: 'user', items: [{ kind: 'text', text }] })
      const turn: Turn = { role: 'assistant', items: [] }
      this.turns.push(turn)

      const ensureText = (): TextItem => {
        const last = turn.items[turn.items.length - 1]
        if (last && last.kind === 'text') return last
        const item: TextItem = { kind: 'text', text: '' }
        turn.items.push(item)
        return item
      }

      this.streaming = true
      this.controller = new AbortController()
      try {
        await streamChat(
          {
            session_id: this.sessionId,
            message: text,
            project_id: this.projectId || null,
            history: this.history,
          },
          (ev) => this.applyEvent(turn, ev),
          this.controller.signal,
        )
      } catch (err) {
        const item = ensureText()
        item.text += `\n\n**连接中断**: ${(err as Error).message}`
      } finally {
        this.streaming = false
        this.controller = null
        this.saveConversation()
      }
    },
    applyEvent(turn: Turn, ev: ChatEvent) {
      switch (ev.type) {
        case 'plan': {
          // Attach parsed steps to the matching plan_processing card for inline editing
          const item = this.turns
            .flatMap((t) => t.items)
            .find((i) => i.kind === 'tool' && i.id === ev.id)
          if (item && item.kind === 'tool' && ev.steps?.length) {
            item.planSteps = ev.steps
          }
          break
        }
        case 'message_delta': {
          const last = turn.items[turn.items.length - 1]
          if (last && last.kind === 'text') last.text += ev.text ?? ''
          else turn.items.push({ kind: 'text', text: ev.text ?? '' })
          break
        }
        case 'tool_start': {
          const item: ToolItem = {
            kind: 'tool',
            id: ev.id ?? crypto.randomUUID(),
            name: ev.name ?? '?',
            arguments: ev.arguments ?? {},
            status: 'running',
            summary: '',
          }
          turn.items.push(item)
          this.addFlowNode(item.id, item.name, shortArgs(item.arguments))
          break
        }
        case 'tool_end': {
          const item = turn.items.find((i) => i.kind === 'tool' && i.id === ev.id)
          if (item && item.kind === 'tool') {
            item.status = ev.ok ? 'ok' : 'error'
            item.summary = ev.summary ?? ''
            // Terminal summaries of workflow_run / job_get carry per-step status:
            // parse them and expand the flow graph into a step chain.
            if (item.name === 'workflow_run' || item.name === 'job_get') {
              const steps = parseWorkflowSteps(item.summary)
              if (steps.length) {
                item.wfSteps = steps
                this.rebuildFlow()
                break
              }
            }
          }
          const node = this.flowNodes.find((n) => n.id === ev.id)
          if (node) {
            node.status = ev.ok ? 'ok' : 'error'
            node.detail = (ev.summary ?? '').slice(0, 80)
          }
          break
        }
        case 'error': {
          turn.items.push({ kind: 'text', text: `\n\n**错误**: ${ev.message}` })
          break
        }
      }
    },
    addFlowNode(id: string, tool: string, detail: string, refId = id) {
      const prev = this.flowNodes[this.flowNodes.length - 1]
      this.flowNodes.push({ id, label: tool, tool, status: 'running', detail, refId })
      if (prev) this.flowEdges.push({ source: prev.id, target: id })
    },
  },
})

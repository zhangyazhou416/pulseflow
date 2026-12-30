import { defineStore } from 'pinia'
import { api, streamChat, streamPlanExecute } from '../api'
import type { ChatEvent, FlowEdge, FlowNode, PlanStep, TextItem, ToolItem, Turn } from '../types'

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

export const useSessionStore = defineStore('session', {
  state: () => ({
    sessionId: crypto.randomUUID(),
    projectId: localStorage.getItem('pulseflow.project') ?? '',
    turns: [] as Turn[],
    streaming: false,
    flowNodes: [] as FlowNode[],
    flowEdges: [] as FlowEdge[],
    controller: null as AbortController | null,
  }),
  getters: {
    /** 只把已完成的文本回传给模型；工具卡片留在 UI 侧，工具循环由后端每轮重建。 */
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
    /** 切换/进入项目时载入上次对话；没有存档就清空上下文。 */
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
        /* 后端没起就当没有存档 */
      }
      this.sessionId = crypto.randomUUID()
    },
    /** 从 turns 里的工具卡片重建流程图节点（历史回放）。 */
    rebuildFlow() {
      this.flowNodes = []
      this.flowEdges = []
      for (const t of this.turns) {
        for (const it of t.items) {
          if (it.kind !== 'tool') continue
          this.addFlowNode(it.id, it.name, shortArgs(it.arguments))
          const node = this.flowNodes.find((n) => n.id === it.id)
          if (node) {
            node.status = it.status
            node.detail = (it.summary ?? '').slice(0, 80)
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
        /* 保存失败不打断对话 */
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
    /** 按编辑后的 steps 直接执行计划（绕过 LLM），事件流复用 chat 的处理。 */
    async executePlan(steps: PlanStep[]) {
      if (this.streaming || !steps.length) return
      const label = steps.map((s) => s.tool).join(' → ')
      this.turns.push({ role: 'user', items: [{ kind: 'text', text: `⚙ 按修改后的参数执行：${label}` }] })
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
          // 把解析出的步骤挂到对应 plan_processing 工具卡上，供内联编辑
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
    addFlowNode(id: string, tool: string, detail: string) {
      const prev = this.flowNodes[this.flowNodes.length - 1]
      this.flowNodes.push({ id, label: tool, tool, status: 'running', detail })
      if (prev) this.flowEdges.push({ source: prev.id, target: id })
    },
  },
})

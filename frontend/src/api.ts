import type { ChatEvent, FileEntry, Project } from './types'

async function json<T>(resp: Response): Promise<T> {
  if (!resp.ok) {
    const detail = await resp.json().catch(() => ({}))
    throw new Error((detail as { detail?: string }).detail ?? `HTTP ${resp.status}`)
  }
  return resp.json() as Promise<T>
}

export const api = {
  async health(): Promise<{ status: string; model: string; psrmcp_tools: number; workspace: string }> {
    return json(await fetch('/api/health'))
  },
  async projects(): Promise<Project[]> {
    return json(await fetch('/api/projects'))
  },
  async createProject(name: string): Promise<Project> {
    return json(
      await fetch('/api/projects', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name }),
      }),
    )
  },
  async deleteProject(id: string): Promise<{ ok: boolean }> {
    return json(await fetch(`/api/projects/${id}`, { method: 'DELETE' }))
  },
  async files(projectId: string, path = '.'): Promise<{ path: string; children: FileEntry[] }> {
    return json(await fetch(`/api/projects/${projectId}/files?path=${encodeURIComponent(path)}`))
  },
  fileUrl(projectId: string, path: string): string {
    return `/api/projects/${projectId}/file?path=${encodeURIComponent(path)}`
  },

  // ---- 会话持久化 ----
  async getConversation(
    projectId: string,
  ): Promise<{ session_id: string; turns: unknown[] } | null> {
    return json(await fetch(`/api/projects/${projectId}/conversation`))
  },
  async saveConversation(
    projectId: string,
    data: { session_id: string; turns: unknown[] },
  ): Promise<{ ok: boolean }> {
    return json(
      await fetch(`/api/projects/${projectId}/conversation`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      }),
    )
  },

  // ---- 工作区级处理产物（processed/<数据集>/<会话>/，不属于任何项目）----
  async processed(): Promise<{ name: string; path: string; mtime: string }[]> {
    return json(await fetch('/api/processed'))
  },
  async processedFiles(path: string): Promise<{ path: string; children: FileEntry[] }> {
    return json(await fetch(`/api/processed/files?path=${encodeURIComponent(path)}`))
  },
  processedFileUrl(path: string): string {
    return `/api/processed/file?path=${encodeURIComponent(path)}`
  },

  // ---- read_roots 多根浏览 ----
  async rootsFiles(
    root: string,
    path = '.',
  ): Promise<{ path: string; children: FileEntry[] }> {
    return json(
      await fetch(
        `/api/roots/files?root=${encodeURIComponent(root)}&path=${encodeURIComponent(path)}`,
      ),
    )
  },
  rootsFileUrl(root: string, path: string): string {
    return `/api/roots/file?root=${encodeURIComponent(root)}&path=${encodeURIComponent(path)}`
  },

  // ---- 数据根目录管理 ----
  async getDataRoots(): Promise<{ workspace: string; extra_roots: string[] }> {
    return json(await fetch('/api/dataroots'))
  },
  async addDataRoot(path: string): Promise<{ workspace: string; extra_roots: string[] }> {
    return json(
      await fetch('/api/dataroots', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path }),
      }),
    )
  },
  async removeDataRoot(path: string): Promise<{ workspace: string; extra_roots: string[] }> {
    return json(await fetch(`/api/dataroots?path=${encodeURIComponent(path)}`, { method: 'DELETE' }))
  },
}

export interface ChatRequestBody {
  session_id: string
  message: string
  project_id: string | null
  history: { role: string; content: string }[]
}

/** POST + SSE 流式读取（EventSource 只支持 GET，所以自己解析 SSE 帧）。 */
async function postSSE(
  url: string,
  body: unknown,
  onEvent: (ev: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const resp = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  if (!resp.ok || !resp.body) throw new Error(`HTTP ${resp.status}`)
  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let idx: number
    while ((idx = buffer.indexOf('\n\n')) >= 0) {
      const frame = buffer.slice(0, idx)
      buffer = buffer.slice(idx + 2)
      for (const line of frame.split('\n')) {
        if (line.startsWith('data: ')) {
          try {
            onEvent(JSON.parse(line.slice(6)) as ChatEvent)
          } catch {
            // 忽略残缺帧
          }
        }
      }
    }
  }
}

export async function streamChat(
  body: ChatRequestBody,
  onEvent: (ev: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  return postSSE('/api/chat', body, onEvent, signal)
}

/** 按编辑后的 steps 直接执行 workflow_run（绕过 LLM），事件流与 chat 同构。 */
export function streamPlanExecute(
  body: { project_id: string | null; steps: unknown[] },
  onEvent: (ev: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  return postSSE('/api/plan/execute', body, onEvent, signal)
}

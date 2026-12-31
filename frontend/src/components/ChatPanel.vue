<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import MarkdownIt from 'markdown-it'
import { NButton, NDrawer, NDrawerContent, NInput, NTag } from 'naive-ui'
import { api } from '../api'
import { useSessionStore } from '../stores/session'
import type { PlanStep, ToolItem } from '../types'

const store = useSessionStore()
const input = ref('')
const listEl = ref<HTMLElement | null>(null)
const md = new MarkdownIt({ breaks: true, linkify: true })
const render = (s: string) => md.render(s)

const send = () => {
  const text = input.value.trim()
  if (!text) return
  input.value = ''
  store.send(text)
}

const onKeydown = (e: KeyboardEvent) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    send()
  }
}

const confirmPlan = (item: ToolItem) => {
  store.send('确认执行该处理计划。')
}

// ---- Domain-specific rendering of tool results ----

// Split on top-level commas (ignore commas inside quotes / brackets).
function splitTop(s: string): string[] {
  const parts: string[] = []
  let buf = ''
  let depth = 0
  let quote = ''
  for (const ch of s) {
    if (quote) {
      buf += ch
      if (ch === quote) quote = ''
      continue
    }
    if (ch === '"' || ch === "'") {
      quote = ch
      buf += ch
      continue
    }
    if (ch === '(' || ch === '[' || ch === '{') depth++
    if (ch === ')' || ch === ']' || ch === '}') depth--
    if (ch === ',' && depth === 0) {
      parts.push(buf)
      buf = ''
      continue
    }
    buf += ch
  }
  if (buf) parts.push(buf)
  return parts
}

function catalogChips(item: ToolItem): { k: string; v: string }[] {
  if (item.name !== 'catalog_get' && item.name !== 'catalog_query') return []
  const chips: { k: string; v: string }[] = []
  for (const line of (item.summary ?? '').split('\n')) {
    const t = line.match(/^\*\*(.+?)\*\*\s*$/)
    if (t) {
      chips.push({ k: '源', v: t[1] })
      continue
    }
    const b = line.match(/^\s*-\s*(.+)$/)
    if (!b) continue
    for (const seg of splitTop(b[1])) {
      const m = seg.match(/^(.+?)\s*[=:]\s*(.+)$/)
      if (m) chips.push({ k: m[1].trim(), v: m[2].trim() })
    }
  }
  return chips
}

function qualityBadges(item: ToolItem): { label: string; value: string; kind: string }[] {
  const s = item.summary ?? ''
  const out: { label: string; value: string; kind: string }[] = []
  if (item.name === 'quality_check') {
    const v = s.match(/Quality check:\s*(\w+)/)
    if (v) out.push({ label: '质检', value: v[1], kind: v[1].toLowerCase() === 'ok' ? 'ok' : 'warn' })
    const met = s.match(/-\s*metrics:\s*(.+)/)
    if (met) {
      const kv: Record<string, string> = {}
      for (const seg of splitTop(met[1])) {
        const i = seg.indexOf('=')
        if (i > 0) kv[seg.slice(0, i).trim()] = seg.slice(i + 1).trim()
      }
      if (kv.snr) out.push({ label: 'S/N', value: Number(kv.snr).toFixed(1), kind: 'info' })
      if (kv.rfi_bad_channels)
        out.push({ label: '坏通道', value: kv.rfi_bad_channels, kind: Number(kv.rfi_bad_channels) > 0 ? 'warn' : 'ok' })
      if (kv.rfi_fraction)
        out.push({ label: 'RFI', value: (Number(kv.rfi_fraction) * 100).toFixed(1) + '%', kind: Number(kv.rfi_fraction) > 0.05 ? 'warn' : 'ok' })
      if (kv.nchan) out.push({ label: '通道', value: kv.nchan, kind: 'info' })
      if (kv.nbin) out.push({ label: '相位箱', value: kv.nbin, kind: 'info' })
      if (kv.dm) out.push({ label: 'DM', value: kv.dm, kind: 'info' })
    }
  }
  if (item.name === 'profile_measure') {
    const m = s.match(/S\/N = ([\d.]+)/)
    if (m) out.push({ label: 'S/N', value: m[1], kind: 'info' })
    const f = s.match(/FWHM = ([\d.]+\s*\w+)/)
    if (f) out.push({ label: 'FWHM', value: f[1], kind: 'info' })
  }
  if (item.name === 'rfi_scan') {
    const m = s.match(/(\d+) bad channels \(([\d.]+)%\)/)
    if (m) out.push({ label: '坏道', value: `${m[1]} (${m[2]}%)`, kind: Number(m[1]) > 0 ? 'warn' : 'ok' })
  }
  return out
}

// Plot artifacts referenced in the summary (.png/.jpg paths) rendered inline.
// Workspace-relative or absolute paths under the workspace are served by the roots API.
function plotUrls(item: ToolItem): string[] {
  const s = item.summary ?? ''
  const ws = store.workspace
  if (!ws || !s) return []
  const urls: string[] = []
  const re = /([A-Za-z0-9_\-\u4e00-\u9fff./]+\.(?:png|jpe?g))(?![\w.])/g
  let m: RegExpExecArray | null
  while ((m = re.exec(s))) {
    let rel = m[1]
    if (rel.startsWith(ws + '/')) rel = rel.slice(ws.length + 1)
    if (rel.startsWith('/')) continue // outside the workspace: not servable
    // Bare filename (tool summaries often name generated plots without a dir):
    // the backend searches the processed trees for it.
    const url = !rel.includes('/')
      ? `/api/processed/find-file?name=${encodeURIComponent(rel)}`
      : rel.startsWith('processed/')
        ? api.processedFileUrl(rel)
        : `/api/roots/file?root=${encodeURIComponent(ws)}&path=${encodeURIComponent(rel)}`
    if (!urls.includes(url)) urls.push(url)
  }
  return urls
}

function hideImg(e: Event) {
  ;(e.target as HTMLImageElement).style.display = 'none'
}

// Ticking clock so elapsed/ETA text on running cards updates every second.
const now = ref(Date.now())
let ticker: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  ticker = setInterval(() => {
    now.value = Date.now()
  }, 1000)
})
onUnmounted(() => {
  if (ticker) clearInterval(ticker)
})

function fmtDur(ms: number): string {
  const sec = Math.max(0, Math.round(ms / 1000))
  const m = Math.floor(sec / 60)
  const r = sec % 60
  return m > 0 ? `${m}m${String(r).padStart(2, '0')}s` : `${r}s`
}

// Live status line for a running tool card: percent, elapsed, ETA, phase.
function progressInfo(item: ToolItem): { pct: number | null; text: string } | null {
  if (item.status !== 'running') return null
  now.value // touch for reactivity
  const bits: string[] = []
  if (item.startedAt) bits.push(`\u23f1 ${fmtDur(now.value - item.startedAt)}`)
  let pct: number | null = null
  if (item.progress != null) {
    pct = Math.round(item.progress * 100)
    bits.unshift(`${pct}%`)
    // psrmcp estimates the ETA from its own progress samples when it can
    if (item.eta_s != null) bits.push(`ETA ${fmtDur(item.eta_s * 1000)}`)
  }
  if (item.phase) bits.push(item.phase)
  if (!bits.length) return null
  return { pct, text: bits.join(' \u00b7 ') }
}

// Click-to-enlarge for inline plot images.
const imgPreview = ref<{ show: boolean; url: string }>({ show: false, url: '' })
const openImg = (url: string) => {
  imgPreview.value = { show: true, url }
}

// ---- Inline plan card editing ----
const editingId = ref<string | null>(null)
const editingText = ref('')
const editingError = ref('')

const startEdit = (item: ToolItem) => {
  editingId.value = item.id
  editingError.value = ''
  editingText.value = JSON.stringify(item.planSteps ?? [], null, 2)
}

const cancelEdit = () => {
  editingId.value = null
  editingError.value = ''
}

const runEdited = (item: ToolItem) => {
  editingError.value = ''
  let steps: unknown
  try {
    steps = JSON.parse(editingText.value)
  } catch (err) {
    editingError.value = `JSON 解析失败: ${(err as Error).message}`
    return
  }
  if (!Array.isArray(steps) || steps.length === 0 || steps.some((s) => !s || typeof s.tool !== 'string')) {
    editingError.value = '格式应为 [{"id":…, "tool":…, "args":{…}}, …]'
    return
  }
  editingId.value = null
  store.executePlan(steps as PlanStep[])
}

watch(
  () => store.turns,
  async () => {
    await nextTick()
    listEl.value?.scrollTo({ top: listEl.value.scrollHeight })
  },
  { deep: true },
)

const argPreview = (item: ToolItem): string => {
  const entries = Object.entries(item.arguments).slice(0, 4)
  return entries.map(([k, v]) => `${k}=${typeof v === 'string' ? v : JSON.stringify(v)}`).join(', ')
}
</script>

<template>
  <div class="chat">
    <div ref="listEl" class="messages">
      <div v-if="store.turns.length === 0" class="empty">
        <h2>PulseFlow</h2>
        <p>通过对话框驱动 psrmcp 处理脉冲星数据。</p>
        <p class="hint">试试：「帮我把这个 archive 折叠一下」「扫描这个目录里的 RFI」<br />先在左侧选择或新建项目。</p>
      </div>

      <template v-for="(turn, ti) in store.turns" :key="ti">
        <div v-if="turn.role === 'user'" class="row user">
          <div class="bubble user">{{ turn.items[0]?.kind === 'text' ? turn.items[0].text : '' }}</div>
        </div>
        <div v-else class="row assistant">
          <template v-for="item in turn.items" :key="item.kind === 'tool' ? item.id : `t-${ti}-${item.text.length}`">
            <div v-if="item.kind === 'text' && item.text" class="bubble assistant md" v-html="render(item.text)" />

            <div v-else-if="item.kind === 'tool'" class="tool-card" :class="`is-${item.status}`">
              <div class="tool-head">
                <span class="dot" />
                <code class="tool-name">{{ item.name }}</code>
                <NTag size="small" :type="item.status === 'ok' ? 'success' : item.status === 'error' ? 'error' : 'info'">
                  {{ item.status === 'ok' ? '完成' : item.status === 'error' ? '失败' : '运行中…' }}
                </NTag>
                <span v-if="item.durationMs != null" class="tool-duration">⏱ {{ fmtDur(item.durationMs) }}</span>
              </div>
              <div v-if="argPreview(item)" class="tool-args">{{ argPreview(item) }}</div>
              <div v-if="qualityBadges(item).length" class="badges">
                <span v-for="(b, i) in qualityBadges(item)" :key="i" class="badge" :class="b.kind">
                  <b>{{ b.label }}</b>{{ b.value }}
                </span>
              </div>
              <div v-if="catalogChips(item).length" class="chips">
                <span v-for="(c, i) in catalogChips(item)" :key="i" class="chip"><b>{{ c.k }}</b>{{ c.v }}</span>
              </div>
              <div v-if="plotUrls(item).length" class="plots">
                <img
                  v-for="(u, i) in plotUrls(item)"
                  :key="i"
                  :src="u"
                  class="plot-img"
                  title="点击放大"
                  @click="openImg(u)"
                  @error="hideImg"
                />
              </div>
              <div v-if="progressInfo(item)" class="wf-live">
                <div v-if="progressInfo(item)!.pct !== null" class="wf-bar">
                  <div class="wf-bar-fill" :style="{ width: progressInfo(item)!.pct + '%' }" />
                </div>
                <div class="wf-meta">{{ progressInfo(item)!.text }}</div>
              </div>
              <details v-if="item.summary" class="tool-detail">
                <summary>工具输出</summary>
                <pre>{{ item.summary }}</pre>
              </details>
              <div v-if="item.name === 'plan_processing' && item.status === 'ok'" class="plan-actions">
                <template v-if="editingId !== item.id">
                  <span>计划已生成，确认后执行：</span>
                  <NButton size="small" type="primary" :disabled="store.streaming" @click="confirmPlan(item)">确认执行</NButton>
                  <NButton size="small" :disabled="store.streaming" @click="startEdit(item)">⚙ 编辑参数</NButton>
                </template>
                <template v-else>
                  <div class="plan-edit">
                    <NInput
                      v-model:value="editingText"
                      type="textarea"
                      :autosize="{ minRows: 6, maxRows: 18 }"
                      class="plan-edit-json"
                      placeholder="[]"
                    />
                    <div v-if="editingError" class="plan-edit-error">{{ editingError }}</div>
                    <div class="plan-edit-actions">
                      <span class="plan-edit-tip">直接改 JSON 里的参数值（${…} 引用会被 psrmcp 解析），保存后绕过模型直接执行。</span>
                      <NButton size="small" @click="cancelEdit">取消</NButton>
                      <NButton size="small" type="primary" :disabled="store.streaming" @click="runEdited(item)">按修改后执行</NButton>
                    </div>
                  </div>
                </template>
              </div>
            </div>
          </template>
        </div>
      </template>
    </div>

    <NDrawer v-model:show="imgPreview.show" :width="720" placement="right">
      <NDrawerContent title="图像预览" closable>
        <img :src="imgPreview.url" style="max-width: 100%" />
      </NDrawerContent>
    </NDrawer>

    <div class="composer">
      <textarea
        v-model="input"
        class="input"
        rows="3"
        placeholder="向 PulseFlow 描述你的处理需求…（Enter 发送，Shift+Enter 换行）"
        @keydown="onKeydown"
      />
      <div class="composer-actions">
        <span class="model-hint">{{ store.projectId ? '已选择项目' : '未选择项目' }}</span>
        <NButton v-if="store.streaming" size="small" @click="store.stop()">停止</NButton>
        <NButton v-else size="small" type="primary" :disabled="!input.trim()" @click="send">发送</NButton>
      </div>
    </div>
  </div>
</template>

<style scoped>
.chat {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.messages {
  flex: 1;
  overflow-y: auto;
  padding: 16px 20px;
}

.empty {
  text-align: center;
  margin-top: 18vh;
  opacity: 0.75;
}

.hint {
  font-size: 12px;
  opacity: 0.7;
}

.row {
  display: flex;
  margin-bottom: 14px;
}

.row.user {
  justify-content: flex-end;
}

.row.assistant {
  flex-direction: column;
}

.bubble {
  max-width: 78%;
  padding: 10px 14px;
  border-radius: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}

.bubble.user {
  background: rgba(122, 162, 255, 0.22);
  border: 1px solid rgba(122, 162, 255, 0.28);
  border-radius: 14px 14px 4px 14px;
}

.bubble.assistant {
  background: rgba(128, 128, 128, 0.1);
  border: 1px solid rgba(128, 128, 128, 0.16);
  border-radius: 14px 14px 14px 4px;
  max-width: 92%;
  white-space: normal; /* rendered HTML; pre-wrap would double blank lines */
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.12);
}

.md {
  font-size: 13.5px;
}

.tool-card {
  border: 1px solid rgba(128, 128, 128, 0.24);
  border-radius: 12px;
  padding: 10px 14px;
  margin: 4px 0;
  background: rgba(128, 128, 128, 0.06);
  max-width: 92%;
  font-size: 13px;
  transition: border-color 0.2s;
}

.tool-card:hover {
  border-color: rgba(122, 162, 255, 0.4);
}

.tool-card.is-error {
  border-color: rgba(220, 80, 80, 0.55);
}

.tool-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #4098fc;
}

.is-ok .dot {
  background: #63e2b7;
}

.is-error .dot {
  background: #e88080;
}

.tool-duration {
  font-size: 11px;
  opacity: 0.6;
  font-variant-numeric: tabular-nums;
}

.tool-name {
  font-size: 12px;
  color: #93b3ff;
}

.tool-args {
  margin-top: 4px;
  font-size: 12px;
  opacity: 0.65;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.badges {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}

.badge {
  font-size: 12px;
  padding: 2px 9px;
  border-radius: 999px;
  background: rgba(128, 128, 128, 0.16);
}

.badge b {
  margin-right: 5px;
  opacity: 0.7;
}

.badge.ok {
  background: rgba(99, 226, 183, 0.18);
  color: #2f9e77;
}

.badge.warn {
  background: rgba(251, 146, 60, 0.2);
  color: #d97706;
}

.badge.info {
  background: rgba(64, 152, 252, 0.16);
  color: #4098fc;
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}

.chip {
  font-size: 12px;
  padding: 2px 9px;
  border-radius: 6px;
  background: rgba(128, 128, 128, 0.14);
}

.chip b {
  margin-right: 5px;
  opacity: 0.7;
}

.plots {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 8px;
}

.plots img {
  max-width: 100%;
  max-height: 260px;
  border-radius: 8px;
  cursor: zoom-in;
}

.wf-live {
  margin-top: 8px;
}

.wf-bar {
  height: 6px;
  border-radius: 4px;
  background: rgba(128, 128, 128, 0.18);
  overflow: hidden;
}

.wf-bar-fill {
  height: 100%;
  border-radius: 4px;
  background: #7aa2ff;
  transition: width 1s ease;
}

.wf-meta {
  margin-top: 5px;
  font-size: 11px;
  opacity: 0.65;
  font-variant-numeric: tabular-nums;
}

.tool-detail {
  margin-top: 4px;
}

.tool-detail summary {
  cursor: pointer;
  font-size: 12px;
  opacity: 0.7;
}

.tool-detail pre {
  font-family: 'JetBrains Mono', 'Fira Code', Consolas, monospace;
  font-size: 11px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 220px;
  overflow-y: auto;
  background: rgba(128, 128, 128, 0.12);
  padding: 8px 10px;
  border-radius: 6px;
  margin: 4px 0 0;
}

.plan-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 8px;
  font-size: 12px;
}

.plan-edit {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.plan-edit-json :deep(textarea) {
  font-family: 'JetBrains Mono', 'Fira Code', Consolas, monospace;
  font-size: 12px;
  line-height: 1.5;
}

.plan-edit-error {
  color: #e88080;
  font-size: 12px;
}

.plan-edit-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.plan-edit-tip {
  font-size: 11px;
  opacity: 0.55;
  margin-right: auto;
  line-height: 1.5;
}

.composer {
  border-top: 1px solid rgba(128, 128, 128, 0.25);
  padding: 10px 16px;
}

.input {
  width: 100%;
  resize: none;
  border: 1px solid rgba(128, 128, 128, 0.35);
  border-radius: 10px;
  padding: 10px 12px;
  background: transparent;
  color: inherit;
  font: inherit;
}

.composer-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 8px;
}

.model-hint {
  font-size: 12px;
  opacity: 0.55;
  margin-right: auto;
}
</style>

<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import MarkdownIt from 'markdown-it'
import { NButton, NInput, NTag } from 'naive-ui'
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
              </div>
              <div v-if="argPreview(item)" class="tool-args">{{ argPreview(item) }}</div>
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
  background: rgba(64, 128, 255, 0.18);
}

.bubble.assistant {
  background: rgba(128, 128, 128, 0.12);
  max-width: 92%;
  white-space: normal; /* 内容是渲染后的 HTML，pre-wrap 会叠加双倍空行 */
}

.md {
  font-size: 13.5px;
}

.tool-card {
  border: 1px solid rgba(128, 128, 128, 0.3);
  border-radius: 10px;
  padding: 8px 12px;
  margin: 4px 0;
  background: rgba(128, 128, 128, 0.06);
  max-width: 92%;
  font-size: 13px;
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

.tool-name {
  font-size: 12px;
}

.tool-args {
  margin-top: 4px;
  font-size: 12px;
  opacity: 0.65;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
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

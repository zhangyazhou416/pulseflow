<script setup lang="ts">
import { computed, ref } from 'vue'
import { Handle, Position, VueFlow } from '@vue-flow/core'
import { Background } from '@vue-flow/background'
import { Controls } from '@vue-flow/controls'
import { NDrawer, NDrawerContent, NTag } from 'naive-ui'
import MarkdownIt from 'markdown-it'
import { useSessionStore } from '../stores/session'
import { dark } from '../theme'
import type { Node } from '@vue-flow/core'

import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import '@vue-flow/controls/dist/style.css'

const store = useSessionStore()
const md = new MarkdownIt({ breaks: true, linkify: true })
const renderMd = (s: string) => md.render(s)

// Strip common markdown markers for one-line previews (node detail text).
const stripMd = (s: string) => s.replace(/\*\*|__|`|^#+\s*/gm, '')

const nodes = computed<Node[]>(() =>
  store.flowNodes.map((n, i) => ({
    id: n.id,
    type: 'psr',
    position: { x: 30 + (i % 2) * 26, y: 24 + i * 96 },
    data: { label: n.label, status: n.status, detail: stripMd(n.detail), progress: n.progress, phase: n.phase },
  })),
)

const edges = computed(() =>
  store.flowEdges.map((e) => ({
    id: `${e.source}->${e.target}`,
    source: e.source,
    target: e.target,
    animated: true,
  })),
)

// ---- node click -> detail drawer (arguments / repro commands / raw output) ----
const showDetail = ref(false)

const selected = computed(() => {
  if (!showDetail.value) return null
  return store.flowNodes.find((n) => n.id === selectedId.value) ?? null
})

const selectedId = ref('')

function onNodeClick(e: { node: { id: string } }) {
  selectedId.value = e.node.id
  showDetail.value = true
}

const sourceItem = computed(() => {
  const refId = selected.value?.refId
  if (!refId) return null
  for (const t of store.turns) {
    for (const it of t.items) {
      if (it.kind === 'tool' && it.id === refId) return it
    }
  }
  return null
})

const argsText = computed(() =>
  JSON.stringify(sourceItem.value?.arguments ?? {}, null, 2),
)

/** Reproduction command blocks (```bash fenced) from the tool output summary. */
const reproBlocks = computed<string[]>(() => {
  const s = sourceItem.value?.summary ?? ''
  const blocks: string[] = []
  const re = /```(?:bash|sh)?\s*\n([\s\S]*?)```/g
  let m: RegExpExecArray | null
  while ((m = re.exec(s))) {
    const body = m[1].trim()
    if (body) blocks.push(body)
  }
  return blocks
})
</script>

<template>
  <div class="flow" :class="dark ? 'is-dark' : 'is-light'">
    <div class="flow-head">
      <span>处理流程</span>
      <span class="hint">实时 · 来自 psrmcp 工具调用</span>
    </div>
    <div class="flow-wrap">
      <!-- max-zoom 封顶 1：fit-view 只自动缩小（长链），不再把少量节点放大撑满面板 -->
      <VueFlow
        v-if="store.flowNodes.length"
        :nodes="nodes"
        @node-click="onNodeClick"
        :edges="edges"
        fit-view-on-init
        :max-zoom="1"
        :min-zoom="0.15"
        :zoom-on-scroll="true"
      >
        <Background :gap="16" :pattern-color="dark ? 'rgba(255,255,255,0.14)' : 'rgba(0,0,0,0.1)'" />
        <Controls />
        <template #node-psr="{ data }">
          <div class="psr-node" :class="`is-${data.status}`">
            <Handle type="target" :position="Position.Top" />
            <div class="psr-node-title">
              <span class="dot" />
              <code>{{ data.label }}</code>
            </div>
            <div class="psr-node-detail">{{ data.detail }}</div>
            <div v-if="data.progress != null" class="node-bar">
              <div class="node-bar-fill" :style="{ width: data.progress * 100 + '%' }" />
            </div>
            <div v-if="data.phase" class="node-phase">{{ data.phase }}</div>
            <Handle type="source" :position="Position.Bottom" />
          </div>
        </template>
      </VueFlow>
      <div v-else class="empty-hint">
        <p>暂无处理流程。</p>
        <p>对话中每一次 psrmcp 工具调用都会在这里生成一个节点，实时显示运行状态。</p>
      </div>
    </div>

    <NDrawer v-model:show="showDetail" :width="500" placement="right">
      <NDrawerContent :title="`节点详情 · ${selected?.label ?? ''}`" closable>
        <div v-if="selected" class="detail">
          <div class="detail-row">
            <span class="detail-label">状态</span>
            <NTag size="small" :type="selected.status === 'ok' ? 'success' : selected.status === 'error' ? 'error' : 'info'">
              {{ selected.status === 'ok' ? '完成' : selected.status === 'error' ? '失败' : selected.status === 'skipped' ? '跳过' : '运行中' }}
            </NTag>
          </div>
          <div class="detail-row" v-if="selected.detail">
            <span class="detail-label">概要</span>
            <span class="detail-value">{{ stripMd(selected.detail) }}</span>
          </div>
          <div class="detail-block">
            <div class="detail-label">工具调用参数</div>
            <pre class="code">{{ argsText }}</pre>
          </div>
          <div class="detail-block" v-if="reproBlocks.length">
            <div class="detail-label">复现命令</div>
            <pre v-for="(blk, i) in reproBlocks" :key="i" class="code">{{ blk }}</pre>
          </div>
          <div class="detail-block" v-if="sourceItem?.summary">
            <div class="detail-label">工具输出</div>
            <div class="md detail-md" v-html="renderMd(sourceItem.summary)" />
          </div>
        </div>
      </NDrawerContent>
    </NDrawer>
  </div>
</template>

<style scoped>
.flow {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.flow-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px;
  border-bottom: 1px solid rgba(128, 128, 128, 0.2);
  font-size: 13px;
}

.hint {
  font-size: 11px;
  opacity: 0.55;
}

.flow-wrap {
  flex: 1;
  position: relative;
  min-height: 0;
}

.psr-node {
  min-width: 150px;
  max-width: 240px;
  border: 1px solid rgba(128, 128, 128, 0.45);
  border-radius: 12px;
  padding: 8px 12px;
  background: rgba(128, 128, 128, 0.1);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.15);
  font-size: 12px;
  transition: border-color 0.2s, box-shadow 0.2s, background 0.2s;
}

.is-dark .psr-node {
  background: rgba(24, 24, 28, 0.72);
}

.psr-node:hover {
  border-color: #7aa2ff;
  box-shadow: 0 4px 14px rgba(122, 162, 255, 0.2);
}

.psr-node.is-ok {
  border-color: #63e2b7;
}

.psr-node.is-error {
  border-color: #e88080;
}

.psr-node.is-skipped {
  border-color: rgba(128, 128, 128, 0.45);
  opacity: 0.6;
}

.psr-node.is-running {
  border-color: #4098fc;
}

.psr-node-title {
  display: flex;
  align-items: center;
  gap: 6px;
}

.is-dark .psr-node-title code {
  color: #93b3ff;
}

.is-light .psr-node-title code {
  color: #3b6fd4;
}

.psr-node-detail {
  margin-top: 4px;
  opacity: 0.65;
  font-size: 11px;
  overflow: hidden;
  text-overflow: ellipsis;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #4098fc;
  animation: pulse 1.2s infinite;
}

.is-ok .dot {
  background: #18a058;
  animation: none;
}

.is-error .dot {
  background: #d03050;
  animation: none;
}

.is-skipped .dot {
  background: #909090;
  animation: none;
}

@keyframes pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.35;
  }
}

.empty-hint {
  padding: 20px;
  font-size: 12px;
  opacity: 0.65;
  line-height: 1.7;
}

.detail {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.detail-row {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.detail-label {
  font-size: 12px;
  font-weight: 600;
  opacity: 0.75;
  min-width: 88px;
}

.detail-value {
  font-size: 12px;
  opacity: 0.85;
  word-break: break-all;
}

.detail-block {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.code {
  font-family: 'JetBrains Mono', 'Fira Code', Consolas, monospace;
  font-size: 12px;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-word;
  background: rgba(24, 24, 28, 0.92);
  color: #e3e3e6;
  padding: 10px 12px;
  border-radius: 8px;
  margin: 0;
}

.detail-md {
  max-height: 420px;
  overflow-y: auto;
  font-size: 12.5px;
  padding: 10px 12px;
  border-radius: 8px;
  background: rgba(128, 128, 128, 0.08);
}

.node-bar {
  margin-top: 6px;
  height: 5px;
  border-radius: 4px;
  background: rgba(128, 128, 128, 0.2);
  overflow: hidden;
}

.node-bar-fill {
  height: 100%;
  border-radius: 4px;
  background: #7aa2ff;
  transition: width 1s ease;
}

.node-phase {
  margin-top: 5px;
  font-size: 10px;
  opacity: 0.6;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* vue-flow's built-in Controls / edges are hardcoded light — invert for the dark theme */
.is-dark :deep(.vue-flow__controls) {
  background: rgba(30, 30, 34, 0.92);
  border: 1px solid rgba(255, 255, 255, 0.12);
}

.is-dark :deep(.vue-flow__controls-button) {
  background: transparent;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}

.is-dark :deep(.vue-flow__controls-button svg) {
  fill: rgba(255, 255, 255, 0.78);
}

.is-dark :deep(.vue-flow__edge-path) {
  stroke: rgba(255, 255, 255, 0.4);
}
</style>

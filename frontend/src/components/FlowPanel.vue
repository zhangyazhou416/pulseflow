<script setup lang="ts">
import { computed } from 'vue'
import { Handle, Position, VueFlow } from '@vue-flow/core'
import { Background } from '@vue-flow/background'
import { Controls } from '@vue-flow/controls'
import { useSessionStore } from '../stores/session'
import { dark } from '../theme'
import type { Node } from '@vue-flow/core'

import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import '@vue-flow/controls/dist/style.css'

const store = useSessionStore()

const nodes = computed<Node[]>(() =>
  store.flowNodes.map((n, i) => ({
    id: n.id,
    type: 'psr',
    position: { x: 30 + (i % 2) * 26, y: 24 + i * 96 },
    data: { label: n.label, status: n.status, detail: n.detail },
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
            <Handle type="source" :position="Position.Bottom" />
          </div>
        </template>
      </VueFlow>
      <div v-else class="empty-hint">
        <p>暂无处理流程。</p>
        <p>对话中每一次 psrmcp 工具调用都会在这里生成一个节点，实时显示运行状态。</p>
      </div>
    </div>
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
  border-radius: 10px;
  padding: 8px 12px;
  background: rgba(128, 128, 128, 0.12);
  font-size: 12px;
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

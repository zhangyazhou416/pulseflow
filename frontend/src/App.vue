<script setup lang="ts">
import { computed, ref } from 'vue'
import { NConfigProvider, NGlobalStyle, darkTheme, dateZhCN, zhCN } from 'naive-ui'
import ChatPanel from './components/ChatPanel.vue'
import FilePanel from './components/FilePanel.vue'
import FlowPanel from './components/FlowPanel.vue'
import { dark, toggleTheme } from './theme'

const theme = computed(() => (dark.value ? darkTheme : null))

// 流程面板宽度：拖拽条调整，280px ~ 60% 视口，持久化，双击复位
const DEFAULT_FLOW_W = 380
const KEY = 'pf-flow-width'

function clampW(w: number): number {
  const min = 280
  const max = Math.max(min, Math.floor(window.innerWidth * 0.6))
  return Math.min(max, Math.max(min, w))
}

const flowWidth = ref(clampW(Number(localStorage.getItem(KEY)) || DEFAULT_FLOW_W))
const dragging = ref(false)
let startX = 0
let startW = 0

function onDragStart(e: PointerEvent) {
  dragging.value = true
  startX = e.clientX
  startW = flowWidth.value
  ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
}

function onDragMove(e: PointerEvent) {
  if (!dragging.value) return
  flowWidth.value = clampW(startW + (startX - e.clientX))
}

function onDragEnd(e: PointerEvent) {
  if (!dragging.value) return
  dragging.value = false
  ;(e.currentTarget as HTMLElement).releasePointerCapture(e.pointerId)
  localStorage.setItem(KEY, String(flowWidth.value))
}

function resetFlowWidth() {
  flowWidth.value = DEFAULT_FLOW_W
  localStorage.setItem(KEY, String(DEFAULT_FLOW_W))
}
</script>

<template>
  <NConfigProvider :theme="theme" :locale="zhCN" :date-locale="dateZhCN" style="height: 100%">
    <!-- 把主题同步到 body 背景/文字色：没有它页面永远是白底，深色组件全隐形 -->
    <NGlobalStyle />
    <div class="app">
      <header class="topbar">
        <div class="brand">
          🛰️ <strong>PulseFlow</strong>
          <span class="sub">脉冲星数据处理工作台 · powered by psrmcp</span>
        </div>
        <button class="ghost" @click="toggleTheme">{{ dark ? '☀ 浅色' : '🌙 深色' }}</button>
      </header>
      <main class="panels" :class="{ dragging }" :style="{ '--flow-w': flowWidth + 'px' }">
        <FilePanel class="panel panel-left" />
        <ChatPanel class="panel panel-center" />
        <div
          class="flow-resizer"
          title="拖拽调整流程面板宽度 · 双击复位"
          @pointerdown="onDragStart"
          @pointermove="onDragMove"
          @pointerup="onDragEnd"
          @pointercancel="onDragEnd"
          @dblclick="resetFlowWidth"
        />
        <FlowPanel class="panel panel-right" />
      </main>
    </div>
  </NConfigProvider>
</template>

<style scoped>
.app {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 16px;
  border-bottom: 1px solid rgba(128, 128, 128, 0.25);
}

.brand {
  font-size: 16px;
}

.sub {
  margin-left: 10px;
  font-size: 12px;
  opacity: 0.6;
}

.ghost {
  border: 1px solid rgba(128, 128, 128, 0.4);
  background: transparent;
  border-radius: 6px;
  padding: 4px 10px;
  cursor: pointer;
  font-size: 12px;
}

.panels {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 300px minmax(0, 1fr) 6px var(--flow-w, 380px);
}

.panel {
  min-height: 0;
  overflow: hidden;
}

.panel-left {
  border-right: 1px solid rgba(128, 128, 128, 0.2);
}

.flow-resizer {
  cursor: col-resize;
  border-left: 1px solid rgba(128, 128, 128, 0.2);
}

.flow-resizer:hover,
.dragging .flow-resizer {
  background: rgba(64, 128, 255, 0.3);
}

.dragging,
.dragging * {
  cursor: col-resize !important;
  user-select: none;
}

@media (max-width: 1100px) {
  .panels {
    grid-template-columns: 240px minmax(0, 1fr);
  }
  .flow-resizer,
  .panel-right {
    display: none;
  }
}
</style>

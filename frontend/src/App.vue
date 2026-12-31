<script setup lang="ts">
import { computed, ref } from 'vue'
import { NConfigProvider, NGlobalStyle, darkTheme, dateZhCN, zhCN } from 'naive-ui'
import type { GlobalThemeOverrides } from 'naive-ui'
import ChatPanel from './components/ChatPanel.vue'
import FilePanel from './components/FilePanel.vue'
import FlowPanel from './components/FlowPanel.vue'
import { dark, toggleTheme } from './theme'

const theme = computed(() => (dark.value ? darkTheme : null))

// Brand accent shared by naive-ui widgets and the custom panels.
const overrides = computed<GlobalThemeOverrides>(() => ({
  common: {
    primaryColor: '#7aa2ff',
    primaryColorHover: '#93b3ff',
    primaryColorPressed: '#5f8df2',
    primaryColorSuppl: '#7aa2ff',
    borderRadius: '8px',
    successColor: '#63e2b7',
    warningColor: '#fbbf24',
    errorColor: '#f472b6',
  },
}))

// Panel width drag: persisted to localStorage, double-click resets. invert = dragging left widens (right panel).
const resizing = ref(0)

function useResizer(key: string, def: number, min: number, maxFrac: number, invert = false) {
  const saved = Number(localStorage.getItem(key))
  const w = ref(saved >= min ? saved : def)
  let sx = 0
  let sw = 0
  let active = false

  function clamp(v: number): number {
    const max = Math.max(min + 120, Math.floor(window.innerWidth * maxFrac))
    return Math.min(max, Math.max(min, v))
  }
  function down(e: PointerEvent) {
    active = true
    resizing.value++
    sx = e.clientX
    sw = w.value
    ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
  }
  function move(e: PointerEvent) {
    if (!active) return
    w.value = clamp(sw + (invert ? sx - e.clientX : e.clientX - sx))
  }
  function up(e: PointerEvent) {
    if (!active) return
    active = false
    resizing.value--
    ;(e.currentTarget as HTMLElement).releasePointerCapture(e.pointerId)
    localStorage.setItem(key, String(w.value))
  }
  function reset() {
    w.value = def
    localStorage.setItem(key, String(def))
  }
  return { w, down, move, up, reset }
}

const leftRz = useResizer('pf-left-width', 300, 220, 0.4)
const flowRz = useResizer('pf-flow-width', 380, 280, 0.6, true)
</script>

<template>
  <NConfigProvider
    :theme="theme"
    :theme-overrides="overrides"
    :locale="zhCN"
    :date-locale="dateZhCN"
    style="height: 100%"
  >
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
      <main
        class="panels"
        :class="{ dragging: resizing > 0 }"
        :style="{ '--left-w': leftRz.w.value + 'px', '--flow-w': flowRz.w.value + 'px' }"
      >
        <FilePanel class="panel panel-left" />
        <div
          class="left-resizer"
          title="拖拽调整文件面板宽度 · 双击复位"
          @pointerdown="leftRz.down"
          @pointermove="leftRz.move"
          @pointerup="leftRz.up"
          @pointercancel="leftRz.up"
          @dblclick="leftRz.reset"
        />
        <ChatPanel class="panel panel-center" />
        <div
          class="flow-resizer"
          title="拖拽调整流程面板宽度 · 双击复位"
          @pointerdown="flowRz.down"
          @pointermove="flowRz.move"
          @pointerup="flowRz.up"
          @pointercancel="flowRz.up"
          @dblclick="flowRz.reset"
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
  padding: 12px 18px;
  border-bottom: 1px solid rgba(122, 162, 255, 0.18);
  background: rgba(122, 162, 255, 0.05);
}

.brand {
  font-size: 17px;
  display: flex;
  align-items: baseline;
}

.brand strong {
  letter-spacing: 0.4px;
  color: #93b3ff;
}

.sub {
  margin-left: 12px;
  font-size: 12px;
  opacity: 0.55;
  letter-spacing: 0.3px;
}

.ghost {
  border: 1px solid rgba(122, 162, 255, 0.35);
  color: inherit;
  background: rgba(122, 162, 255, 0.08);
  border-radius: 8px;
  padding: 5px 12px;
  cursor: pointer;
  font-size: 12px;
  transition: background 0.2s, border-color 0.2s;
}

.ghost:hover {
  background: rgba(122, 162, 255, 0.18);
  border-color: rgba(122, 162, 255, 0.6);
}

.panels {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: var(--left-w, 300px) 6px minmax(0, 1fr) 6px var(--flow-w, 380px);
}

.panel {
  min-height: 0;
  overflow: hidden;
}

.left-resizer {
  cursor: col-resize;
  border-right: 1px solid rgba(128, 128, 128, 0.2);
}

.flow-resizer {
  cursor: col-resize;
  border-left: 1px solid rgba(128, 128, 128, 0.2);
}

.left-resizer:hover,
.flow-resizer:hover,
.dragging .left-resizer,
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
  .left-resizer,
  .flow-resizer,
  .panel-right {
    display: none;
  }
}
</style>

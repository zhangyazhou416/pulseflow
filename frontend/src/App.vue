<script setup lang="ts">
import { computed } from 'vue'
import { NConfigProvider, NGlobalStyle, darkTheme, dateZhCN, zhCN } from 'naive-ui'
import ChatPanel from './components/ChatPanel.vue'
import FilePanel from './components/FilePanel.vue'
import FlowPanel from './components/FlowPanel.vue'
import { dark, toggleTheme } from './theme'

const theme = computed(() => (dark.value ? darkTheme : null))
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
      <main class="panels">
        <FilePanel class="panel panel-left" />
        <ChatPanel class="panel panel-center" />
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
  grid-template-columns: 300px minmax(0, 1fr) 380px;
}

.panel {
  min-height: 0;
  overflow: hidden;
}

.panel-left,
.panel-right {
  border-right: 1px solid rgba(128, 128, 128, 0.2);
}

@media (max-width: 1100px) {
  .panels {
    grid-template-columns: 240px minmax(0, 1fr);
  }
  .panel-right {
    display: none;
  }
}
</style>

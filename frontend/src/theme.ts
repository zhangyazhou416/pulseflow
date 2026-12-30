import { ref } from 'vue'

const KEY = 'pf-theme'

/** 全局主题状态：App.vue 切换，FlowPanel 等读取；持久化到 localStorage。 */
export const dark = ref(localStorage.getItem(KEY) !== 'light')

export function toggleTheme() {
  dark.value = !dark.value
  localStorage.setItem(KEY, dark.value ? 'dark' : 'light')
}

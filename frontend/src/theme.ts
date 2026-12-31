import { ref } from 'vue'

const KEY = 'pf-theme'

/** Global theme state: toggled in App.vue, read elsewhere (FlowPanel...); persisted to localStorage. */
export const dark = ref(localStorage.getItem(KEY) !== 'light')

export function toggleTheme() {
  dark.value = !dark.value
  localStorage.setItem(KEY, dark.value ? 'dark' : 'light')
}

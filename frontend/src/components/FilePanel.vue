<script setup lang="ts">
import { onMounted, ref } from 'vue'
import {
  NButton,
  NDrawer,
  NDrawerContent,
  NInput,
  NModal,
  NSelect,
  NTree,
  type TreeOption,
} from 'naive-ui'
import MarkdownIt from 'markdown-it'
import { api } from '../api'
import { useSessionStore } from '../stores/session'
import type { Project } from '../types'

const store = useSessionStore()
const md = new MarkdownIt({ breaks: true })

const projects = ref<Project[]>([])
const creating = ref(false)
const newName = ref('')
const newWorkspace = ref('')
const createError = ref('')

const treeData = ref<TreeOption[]>([])
const selectedKeys = ref<string[]>([])

const preview = ref<{ show: boolean; name: string; path: string; kind: string; content: string }>({
  show: false,
  name: '',
  path: '',
  kind: '',
  content: '',
})

const projectOptions = () =>
  projects.value.map((p) => ({ label: p.name, value: p.id }))

async function refreshProjects() {
  projects.value = await api.projects()
  if (!store.projectId && projects.value.length > 0) store.setProject(projects.value[0].id)
  await refreshTree()
}

async function refreshTree() {
  treeData.value = []
  if (!store.projectId) return
  const root = await api.files(store.projectId, '.')
  treeData.value = toTreeOptions(root.children)
}

function toTreeOptions(children: { name: string; path: string; is_dir: boolean }[]): TreeOption[] {
  return children.map((c) => ({
    key: c.path,
    label: c.name,
    isLeaf: !c.is_dir,
    path: c.path,
    is_dir: c.is_dir,
  }))
}

async function loadDir(node: TreeOption): Promise<void> {
  if (!store.projectId || !node.path) return
  const sub = await api.files(store.projectId, String(node.path))
  node.children = toTreeOptions(sub.children as never)
}

const IMAGE = ['png', 'jpg', 'jpeg', 'svg', 'gif']
const TEXT = ['md', 'txt', 'json', 'log', 'csv', 'toml', 'yaml', 'yml']

function extOf(name: string): string {
  return name.split('.').pop()?.toLowerCase() ?? ''
}

async function onSelect(keys: (string | number)[], options: Array<TreeOption | null>) {
  if (!keys.length || !store.projectId) return
  const node = options.find(Boolean) ?? null
  if (!node || node.is_dir) return
  const path = String(node.path)
  const ext = extOf(String(node.label))
  let kind = 'binary'
  if (IMAGE.includes(ext)) kind = 'image'
  else if (ext === 'pdf') kind = 'pdf'
  else if (TEXT.includes(ext)) kind = 'text'
  preview.value = { show: true, name: String(node.label), path, kind, content: '' }
  if (kind === 'text') {
    const resp = await fetch(api.fileUrl(store.projectId, path))
    preview.value.content = await resp.text()
  }
}

async function createProject() {
  createError.value = ''
  try {
    const p = await api.createProject(newName.value, newWorkspace.value)
    creating.value = false
    newName.value = ''
    newWorkspace.value = ''
    store.setProject(p.id)
    await refreshProjects()
  } catch (err) {
    createError.value = (err as Error).message
  }
}

onMounted(refreshProjects)
</script>

<template>
  <div class="files">
    <div class="toolbar">
      <NSelect
        size="small"
        style="flex: 1"
        :value="store.projectId || null"
        :options="projectOptions()"
        placeholder="选择项目"
        @update:value="(v: string) => { store.setProject(v); refreshTree() }"
      />
      <NButton size="small" @click="creating = true">新建</NButton>
      <NButton size="small" quaternary @click="refreshTree">刷新</NButton>
    </div>

    <div class="tree-wrap">
      <NTree
        v-if="store.projectId"
        block-line
        :data="treeData"
        key-field="key"
        label-field="label"
        children-field="children"
        :selected-keys="selectedKeys"
        :on-load="loadDir"
        @update:selected-keys="onSelect"
      />
      <div v-else class="empty-hint">
        <p>还没有项目。</p>
        <p>点「新建」，把工作目录指向 psrmcp 的数据目录（例如 psrmcp/ws 或观测数据所在目录）。</p>
      </div>
    </div>

    <NModal v-model:show="creating" preset="card" title="新建项目" style="width: 460px">
      <div class="form">
        <label>项目名称</label>
        <NInput v-model:value="newName" placeholder="如：M87 2024 观测" />
        <label>工作目录（绝对路径）</label>
        <NInput v-model:value="newWorkspace" placeholder="/home/you/data/m87" />
        <div v-if="createError" class="error">{{ createError }}</div>
        <div class="form-actions">
          <NButton size="small" @click="creating = false">取消</NButton>
          <NButton size="small" type="primary" :disabled="!newWorkspace.trim()" @click="createProject">
            创建
          </NButton>
        </div>
      </div>
    </NModal>

    <NDrawer v-model:show="preview.show" :width="560" placement="right">
      <NDrawerContent :title="preview.name" closable>
        <img
          v-if="preview.kind === 'image'"
          :src="store.projectId ? api.fileUrl(store.projectId, preview.path) : ''"
          style="max-width: 100%"
        />
        <iframe
          v-else-if="preview.kind === 'pdf'"
          :src="store.projectId ? api.fileUrl(store.projectId, preview.path) : ''"
          style="width: 100%; height: 80vh; border: 0"
        />
        <div v-else-if="preview.kind === 'text'" class="md" v-html="md.render(preview.content)" />
        <div v-else class="empty-hint">该类型暂不支持预览，处理完成后会出现在这里。</div>
      </NDrawerContent>
    </NDrawer>
  </div>
</template>

<style scoped>
.files {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.toolbar {
  display: flex;
  gap: 6px;
  padding: 10px;
  border-bottom: 1px solid rgba(128, 128, 128, 0.2);
}

.tree-wrap {
  flex: 1;
  overflow: auto;
  padding: 8px;
  font-size: 13px;
}

.empty-hint {
  padding: 16px;
  font-size: 12px;
  opacity: 0.65;
  line-height: 1.7;
}

.form {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.form label {
  font-size: 12px;
  opacity: 0.7;
  margin-top: 8px;
}

.form-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 14px;
}

.error {
  color: #e88080;
  font-size: 12px;
}

.md :deep(pre) {
  background: rgba(128, 128, 128, 0.15);
  padding: 8px;
  border-radius: 6px;
  overflow-x: auto;
  font-size: 12px;
}
</style>

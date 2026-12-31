<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  NButton,
  NDrawer,
  NDrawerContent,
  NDropdown,
  NInput,
  NModal,
  NPopconfirm,
  NTree,
  type TreeOption,
} from 'naive-ui'
import MarkdownIt from 'markdown-it'
import { api } from '../api'
import { useSessionStore } from '../stores/session'
import type { PlanStep, Project } from '../types'

const store = useSessionStore()
const md = new MarkdownIt({ breaks: true })

const projects = ref<Project[]>([])
const workspace = ref('')
const creating = ref(false)
const newName = ref('')
const createError = ref('')

// ---- Data roots management ----
const rootsShow = ref(false)
const rootsList = ref<string[]>([])
const rootsWorkspace = ref('')
const newRoot = ref('')
const rootsError = ref('')

// ---- Direct tool actions on files (bypass the LLM) ----
// Right-click a file -> pick a common processing action -> confirm the
// prefilled tool arguments -> executed via /api/plan/execute.

const RAW_EXTS = ['dada', 'fil', 'sf']
const ARCH_EXTS = ['ar', 'fits']

const ctxShow = ref(false)
const ctxX = ref(0)
const ctxY = ref(0)
const ctxFile = ref<{ path: string; name: string } | null>(null)

const cfgShow = ref(false)
const cfgTool = ref('')
const cfgFile = ref('')
const cfgArgsText = ref('')
const cfgError = ref('')

function extOfName(name: string): string {
  return name.split('.').pop()?.toLowerCase() ?? ''
}

// Derive the pulsar name from a file name (J0437-4715.dada -> J0437-4715).
function detectPulsar(name: string): string | null {
  const m = name.match(/(J?\d{4}[+-]\d{1,4}[A-Z]?)/i)
  if (!m) return null
  const up = m[1].toUpperCase()
  return up.startsWith('J') ? up : `J${up}`
}

interface ActionDef {
  label: string
  build: (relPath: string, pulsar: string | null) => Record<string, unknown>
}

const ACTIONS: Record<string, ActionDef> = {
  fold: {
    label: '折叠出轮廓 (dedisperse)',
    build: (rel, pulsar) => {
      const args: Record<string, unknown> = { input: rel, nchan: 1024, nbin: 1024 }
      if (pulsar) args.pulsar_name = pulsar
      return args
    },
  },
  quality: {
    label: '质量检查 (quality_check)',
    build: (rel) => ({ archive: rel }),
  },
  measure: {
    label: '轮廓测量 (profile_measure)',
    build: (rel) => ({ archive: rel, generate_plot: true }),
  },
  standardize: {
    label: '标准轮廓 (profile_standardize)',
    build: (rel) => ({ archive: rel }),
  },
  rfi_scan: {
    label: 'RFI 扫描 (rfi_scan)',
    build: (rel) => ({ archive: rel }),
  },
}

function openCtx(e: MouseEvent, path: string, name: string) {
  if (!store.projectId) return
  e.preventDefault()
  ctxFile.value = { path, name }
  ctxX.value = e.clientX
  ctxY.value = e.clientY
  ctxShow.value = true
}

const ctxOptions = computed(() => {
  const ext = ctxFile.value ? extOfName(ctxFile.value.name) : ''
  const keys: string[] = []
  if (RAW_EXTS.includes(ext)) keys.push('fold')
  if (ARCH_EXTS.includes(ext)) keys.push('quality', 'measure', 'standardize', 'rfi_scan')
  return keys.map((k) => ({ label: ACTIONS[k].label, key: k }))
})

function onCtxSelect(key: string) {
  ctxShow.value = false
  if (!ctxFile.value || !ACTIONS[key]) return
  const rel = ctxFile.value.path
  cfgTool.value = key
  cfgFile.value = rel
  // Prefill the workflow steps array (what /api/plan/execute consumes),
  // not a bare args object — runDirect validates the steps shape.
  const args = ACTIONS[key].build(rel, detectPulsar(ctxFile.value.name))
  cfgArgsText.value = JSON.stringify([{ id: key, tool: key, args }], null, 2)
  cfgError.value = ''
  cfgShow.value = true
}

async function runDirect() {
  cfgError.value = ''
  let steps: unknown
  try {
    steps = JSON.parse(cfgArgsText.value)
  } catch (err) {
    cfgError.value = `JSON 解析失败: ${(err as Error).message}`
    return
  }
  if (!Array.isArray(steps) || steps.length === 0 || steps.some((x) => !x || typeof x.tool !== 'string')) {
    cfgError.value = '格式应为 [{ "id": …, "tool": …, "args": {…} }]'
    return
  }
  cfgShow.value = false
  await store.executePlan(steps as PlanStep[], `${ACTIONS[cfgTool.value]?.label ?? cfgTool.value} · ${cfgFile.value}`)
}


async function openRoots() {
  rootsError.value = ''
  newRoot.value = ''
  try {
    const d = await api.getDataRoots()
    rootsList.value = d.extra_roots
    rootsWorkspace.value = d.workspace
  } catch (err) {
    rootsError.value = (err as Error).message
  }
  rootsShow.value = true
}

async function addRoot() {
  rootsError.value = ''
  if (!newRoot.value.trim()) return
  try {
    const d = await api.addDataRoot(newRoot.value.trim())
    rootsList.value = d.extra_roots
    newRoot.value = ''
  } catch (err) {
    rootsError.value = (err as Error).message
  }
}

async function removeRoot(path: string) {
  try {
    const d = await api.removeDataRoot(path)
    rootsList.value = d.extra_roots
  } catch (err) {
    rootsError.value = (err as Error).message
  }
}

const treeData = ref<TreeOption[]>([])
const selectedKeys = ref<string[]>([])

// ---- Vertical height drag for the three sections: projects (drag down = taller), artifacts (drag up = taller) ----
const panelEl = ref<HTMLElement | null>(null)

function makeVResizer(key: string, def: number, min: number, invert = false) {
  const saved = Number(localStorage.getItem(key))
  const h = ref(saved >= min ? saved : def)
  const resizing = ref(false)
  let sy = 0
  let sh = 0

  function clamp(v: number): number {
    const total = panelEl.value?.clientHeight ?? 640
    // the other section + two drag bars + minimum for the files section
    const floor = 150 + 12 + 140
    const max = Math.max(min + 60, total - floor)
    return Math.min(max, Math.max(min, v))
  }
  function down(e: PointerEvent) {
    resizing.value = true
    sy = e.clientY
    sh = h.value
    ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
  }
  function move(e: PointerEvent) {
    if (!resizing.value) return
    h.value = clamp(sh + (invert ? sy - e.clientY : e.clientY - sy))
  }
  function up(e: PointerEvent) {
    if (!resizing.value) return
    resizing.value = false
    ;(e.currentTarget as HTMLElement).releasePointerCapture(e.pointerId)
    localStorage.setItem(key, String(h.value))
  }
  function reset() {
    h.value = def
    localStorage.setItem(key, String(def))
  }
  return { h, resizing, down, move, up, reset }
}

const projRz = makeVResizer('pf-left-proj-h', 190, 96)
const procRz = makeVResizer('pf-left-proc-h', 170, 84, true)

// psrmcp processed run dirs: processed/<dataset>/<session>/ (legacy processed_xxx compatible)
const processedTree = ref<TreeOption[]>([])
let procTimer: ReturnType<typeof setInterval> | null = null

const procMenuShow = ref(false)
const procMenuX = ref(0)
const procMenuY = ref(0)
const procMenuPath = ref('')

function procCtx(e: MouseEvent, path: string) {
  e.preventDefault()
  procMenuPath.value = path
  procMenuX.value = e.clientX
  procMenuY.value = e.clientY
  procMenuShow.value = true
}

async function removeProcessedRun() {
  procMenuShow.value = false
  if (!procMenuPath.value) return
  if (!window.confirm(`删除处理产物目录 ${procMenuPath.value}？（不可恢复）`)) return
  try {
    await api.removeProcessedRun(procMenuPath.value)
  } catch (err) {
    window.alert(`删除失败: ${(err as Error).message}`)
  }
  refreshProcessed()
}

async function refreshProcessed() {
  try {
    const dirs = await api.processed()
    processedTree.value = dirs.map((d) => ({
      key: `proc:${d.path}`,
      label: d.name,
      isLeaf: false,
      path: d.path,
    }))
  } catch {
    /* backend down or denied: stay silent, the rest of the panel is unaffected */
  }
}

watch(
  () => store.streaming,
  (streaming) => {
    if (streaming && procTimer === null) {
      procTimer = setInterval(refreshProcessed, 3000)
    } else if (!streaming && procTimer !== null) {
      clearInterval(procTimer)
      procTimer = null
      refreshProcessed() // 收尾再刷一次，拿到最终产物
    }
  },
)

const preview = ref<{
  show: boolean
  name: string
  path: string
  kind: string
  content: string
  url: string
  /** which tree the file came from: processed / project / read_root */
  src: 'proc' | 'proj' | 'root'
  /** absolute root (only for src === 'root') */
  root: string
}>({
  show: false,
  name: '',
  path: '',
  kind: '',
  content: '',
  url: '',
  src: 'proc',
  root: '',
})

// ---- preview edit / download ----
const editing = ref(false)
const editText = ref('')
const editError = ref('')
const saving = ref(false)

const isTextPreview = computed(() => preview.value.kind === 'md' || preview.value.kind === 'code')

// External read roots are read-only: only files inside the workspace are editable.
const canEditPreview = computed(() => {
  if (!isTextPreview.value) return false
  if (preview.value.src !== 'root') return true
  const ws = store.workspace
  return !!ws && (preview.value.root === ws || preview.value.root.startsWith(ws + '/'))
})

function startEdit() {
  editText.value = preview.value.content
  editError.value = ''
  editing.value = true
}

function cancelEdit() {
  editing.value = false
  editError.value = ''
}

async function saveEdit() {
  editError.value = ''
  saving.value = true
  try {
    const p = preview.value
    if (p.src === 'proc') await api.saveProcessedFile(p.path, editText.value)
    else if (p.src === 'proj') await api.saveProjectFile(store.projectId, p.path, editText.value)
    else await api.saveRootFile(p.root, p.path, editText.value)
    p.content = editText.value
    editing.value = false
  } catch (err) {
    editError.value = (err as Error).message
  } finally {
    saving.value = false
  }
}

function downloadPreview() {
  const a = document.createElement('a')
  a.href = preview.value.url
  a.download = preview.value.name
  document.body.appendChild(a)
  a.click()
  a.remove()
}

async function refreshProjects() {
  projects.value = await api.projects()
  // Selected id invalid (migrated/deleted): fall back to the first project
  if (projects.value.length > 0 && !projects.value.some((p) => p.id === store.projectId)) {
    store.setProject(projects.value[0].id)
  }
}

async function refreshTree() {
  // Files section = multi-root browsing over all read_roots (workspace + UI-added + inherited roots)
  try {
    const d = await api.getDataRoots()
    treeData.value = d.roots.map((r) => ({
      key: `root:${r}`,
      label: r === d.workspace ? `工作区 · ${r}` : r,
      isLeaf: false,
      path: r,
    }))
  } catch {
    treeData.value = []
  }
}

async function selectProject(id: string) {
  if (store.projectId === id) return
  store.setProject(id)
  selectedKeys.value = []
  if (!store.streaming) await store.loadConversation(id)
}

async function removeProject(p: Project) {
  await api.deleteProject(p.id) // backend also removes the conversation archive/artifacts/child process
  const next = projects.value.find((x) => x.id !== p.id)?.id ?? ''
  if (store.projectId === p.id) {
    // Switch context first, then refresh the list so refreshTree never hits the deleted project
    store.setProject(next)
    selectedKeys.value = []
    if (!store.streaming) {
      if (next) await store.loadConversation(next)
      else {
        store.turns = []
        store.flowNodes = []
        store.flowEdges = []
        store.sessionId = crypto.randomUUID()
      }
    }
  }
  await refreshProjects()
  refreshTree()
  refreshProcessed()
}

function toTreeOptions(children: { name: string; path: string; is_dir: boolean }[], src: 'proc' | 'root' = 'proc'): TreeOption[] {
  return children.map((c) => ({
    key: `${src}:${c.path}`,
    label: c.name,
    isLeaf: !c.is_dir,
    path: c.path,
    is_dir: c.is_dir,
  }))
}

/** Parse a "root:"-prefixed key — "root:<abs>" is a root node, "root:<abs>:<rel>" is content. */
function parseRootKey(key: string): { root: string; rel: string } | null {
  if (!key.startsWith('root:')) return null
  const rest = key.slice(5)
  const i = rest.indexOf(':')
  if (i < 0) return { root: rest, rel: '.' }
  return { root: rest.slice(0, i), rel: rest.slice(i + 1) }
}

const nodeProps = ({ option }: { option: TreeOption }) => ({
  onContextmenu: (e: MouseEvent) => {
    if (option.is_dir || !store.projectId) return
    openCtx(e, String(option.path), String(option.label))
  },
})

async function loadDir(node: TreeOption): Promise<void> {
  // Key prefixes distinguish the two trees (naive-ui may not pass custom fields through, but always keeps keys)
  const key = String(node.key)
  if (key.startsWith('proc:')) {
    const sub = await api.processedFiles(String(node.path))
    node.children = toTreeOptions(sub.children as never, 'proc')
    return
  }
  const pr = parseRootKey(key)
  if (pr) {
    const sub = await api.rootsFiles(pr.root, pr.rel)
    node.children = toRootOptions(pr.root, sub.children as never)
  }
}

function toRootOptions(root: string, children: { name: string; path: string; is_dir: boolean }[]): TreeOption[] {
  return children.map((c) => ({
    key: `root:${root}:${c.path}`,
    label: c.name,
    isLeaf: !c.is_dir,
    path: c.path,
    is_dir: c.is_dir,
  }))
}

const procNodeProps = ({ option }: { option: TreeOption }) => ({
  onContextmenu: (e: MouseEvent) => {
    // Only run-level nodes (processed/<dataset>/<session>) are removable.
    const key = String(option.key ?? '')
    if (key.startsWith('proc:') && key.slice(5).split('/').length === 3) {
      procCtx(e, key.slice(5))
    }
  },
})

const IMAGE = ['png', 'jpg', 'jpeg', 'svg', 'gif', 'webp']
const MD = ['md', 'markdown']
const CODE = [
  'txt', 'json', 'jsonl', 'log', 'csv', 'tsv', 'toml', 'yaml', 'yml',
  'py', 'sh', 'bash', 'cfg', 'ini', 'conf', 'c', 'h', 'cpp', 'hpp',
  'f', 'f90', 'out', 'err', 'lock', 'text', 'rst',
  'par', 'tim', /* 脉冲星星历/TOA，纯文本 */
]
const MAX_PREVIEW_CHARS = 400_000

function extOf(name: string): string {
  return name.split('.').pop()?.toLowerCase() ?? ''
}

async function onSelect(keys: (string | number)[], options: Array<TreeOption | null>) {
  if (!keys.length) return
  const node = options.find(Boolean) ?? null
  if (!node || node.is_dir) return
  const key = String(node.key)
  const path = String(node.path)
  const ext = extOf(String(node.label))
  let kind = 'binary'
  if (IMAGE.includes(ext)) kind = 'image'
  else if (ext === 'pdf') kind = 'pdf'
  else if (MD.includes(ext)) kind = 'md'
  else if (CODE.includes(ext)) kind = 'code'
  let url = ''
  let src: 'proc' | 'proj' | 'root' = 'proc'
  let root = ''
  if (key.startsWith('proc:')) url = api.processedFileUrl(path)
  else {
    const pr = parseRootKey(key)
    if (!pr) return
    url = api.rootsFileUrl(pr.root, pr.rel)
    src = 'root'
    root = pr.root
  }
  editing.value = false
  editError.value = ''
  preview.value = {
    show: true,
    name: String(node.label),
    path,
    kind,
    content: '',
    url,
    src,
    root,
  }
  if (kind === 'md' || kind === 'code') {
    const resp = await fetch(preview.value.url)
    let text = await resp.text()
    if (text.length > MAX_PREVIEW_CHARS) {
      text = text.slice(0, MAX_PREVIEW_CHARS) + '\n\n…（文件过大，仅显示前 40 万字符）'
    }
    preview.value.content = text
  }
}

async function createProject() {
  createError.value = ''
  if (!newName.value.trim()) {
    createError.value = '项目名称不能为空'
    return
  }
  try {
    const p = await api.createProject(newName.value)
    creating.value = false
    newName.value = ''
    store.setProject(p.id)
    await refreshProjects()
    await store.loadConversation(p.id)
  } catch (err) {
    createError.value = (err as Error).message
  }
}

onMounted(async () => {
  try {
    workspace.value = (await api.health()).workspace
  } catch {
    workspace.value = ''
  }
  store.workspace = workspace.value
  await refreshProjects()
  if (store.projectId && !store.streaming) await store.loadConversation(store.projectId)
  await refreshTree()
  await refreshProcessed()
})
</script>

<template>
  <div
    ref="panelEl"
    class="files"
    :class="{ 'v-dragging': projRz.resizing.value || procRz.resizing.value }"
    :style="{ '--proj-h': projRz.h.value + 'px', '--proc-h': procRz.h.value + 'px' }"
  >
    <div class="proj-section">
      <div class="sec-head">
        <span class="sec-title">项目</span>
        <NButton size="tiny" @click="creating = true">＋ 新建</NButton>
      </div>
      <div class="ws-path" :title="workspace">工作区：{{ workspace || '…' }}</div>
      <div class="proj-list">
        <div
          v-for="p in projects"
          :key="p.id"
          class="proj-row"
          :class="{ active: p.id === store.projectId }"
          @click="selectProject(p.id)"
        >
          <div class="proj-text">
            <div class="proj-name">{{ p.name }}</div>
            <div class="proj-time">{{ p.created_at }}</div>
          </div>
          <NPopconfirm @positive-click="removeProject(p)">
            <template #trigger>
              <NButton class="proj-del" quaternary size="tiny" @click.stop>删除</NButton>
            </template>
            将删除项目「{{ p.name }}」{{ p.processed?.length ? `及其 ${p.processed.length} 个处理产物目录` : '（无处理产物）' }}；项目目录里的数据文件保留。确认？
          </NPopconfirm>
        </div>
        <div v-if="projects.length === 0" class="empty-hint">
          还没有项目。点「＋ 新建」在工作区里开一个。
        </div>
      </div>
    </div>

    <div
      class="v-resizer"
      title="拖拽调整项目区高度 · 双击复位"
      @pointerdown="projRz.down"
      @pointermove="projRz.move"
      @pointerup="projRz.up"
      @pointercancel="projRz.up"
      @dblclick="projRz.reset"
    />

    <div class="files-section">
      <div class="sec-head">
        <span class="sec-title">文件</span>
        <span class="roots-actions">
          <NButton size="tiny" quaternary @click="openRoots">数据目录</NButton>
          <NButton size="tiny" quaternary @click="refreshTree">刷新</NButton>
        </span>
      </div>
      <div class="tree-wrap">
        <NTree
          v-if="treeData.length"
          block-line
          :data="treeData"
          key-field="key"
          label-field="label"
          children-field="children"
          :selected-keys="selectedKeys"
          :on-load="loadDir"
          :node-props="nodeProps"
          @update:selected-keys="onSelect"
        />
        <div v-else class="empty-hint">没有可浏览的数据根。点上方「数据目录」添加。</div>
      </div>
    </div>

    <div
      class="v-resizer"
      title="拖拽调整处理产物区高度 · 双击复位"
      @pointerdown="procRz.down"
      @pointermove="procRz.move"
      @pointerup="procRz.up"
      @pointercancel="procRz.up"
      @dblclick="procRz.reset"
    />

    <div class="proc-section">
      <div class="sec-head">
        <span class="sec-title">处理产物</span>
        <span class="proc-hint">{{ store.streaming ? '处理中，自动刷新…' : '工作区 processed/ 输出' }}</span>
        <NButton size="tiny" quaternary @click="refreshProcessed">刷新</NButton>
      </div>
      <div class="tree-wrap proc-tree">
        <NTree
          v-if="processedTree.length"
          block-line
          :data="processedTree"
          key-field="key"
          label-field="label"
          children-field="children"
          :on-load="loadDir"
          :node-props="procNodeProps"
          @update:selected-keys="onSelect"
        />
        <div v-else class="empty-hint">暂无处理产物。跑一次处理，产物会出现在 processed/<数据集>/<会话>/ 下。</div>
      </div>
    </div>

    <NModal v-model:show="creating" preset="card" title="新建项目" style="width: 420px">
      <div class="form">
        <label>项目名称</label>
        <NInput v-model:value="newName" placeholder="如：M87 2024 观测" @keydown.enter="createProject" />
        <div class="form-tip">会在 psrmcp 工作区的 projects/ 下创建同名目录，数据放进去即可处理。</div>
        <div v-if="createError" class="error">{{ createError }}</div>
        <div class="form-actions">
          <NButton size="small" @click="creating = false">取消</NButton>
          <NButton size="small" type="primary" :disabled="!newName.trim()" @click="createProject">
            创建
          </NButton>
        </div>
      </div>
    </NModal>

    <NModal v-model:show="rootsShow" preset="card" title="数据根目录" style="width: 540px">
      <div class="form">
        <div class="form-tip">
          psrmcp 只能读取这些目录里的数据。工作区目录内置必含；下面增删的是额外数据根，
          保存后自动合并进配置并重启 psrmcp 子进程（进行中的任务会被取消）。
        </div>
        <div class="roots-list">
          <div class="roots-row">
            <code>{{ rootsWorkspace }}</code>
            <span class="roots-tag">工作区 · 内置</span>
          </div>
          <div v-for="r in rootsList" :key="r" class="roots-row">
            <code>{{ r }}</code>
            <NButton size="tiny" quaternary @click="removeRoot(r)">移除</NButton>
          </div>
        </div>
        <div class="roots-add">
          <NInput v-model:value="newRoot" placeholder="/绝对路径/数据目录" size="small" @keydown.enter="addRoot" />
          <NButton size="small" type="primary" :disabled="!newRoot.trim()" @click="addRoot">添加</NButton>
        </div>
        <div v-if="rootsError" class="error">{{ rootsError }}</div>
      </div>
    </NModal>

    <NDropdown
      trigger="manual"
      :show="ctxShow"
      :x="ctxX"
      :y="ctxY"
      :options="ctxOptions"
      placement="bottom-start"
      @select="onCtxSelect"
      @clickoutside="ctxShow = false"
    />

    <NDropdown
      trigger="manual"
      :show="procMenuShow"
      :x="procMenuX"
      :y="procMenuY"
      :options="[{ label: '删除此运行目录', key: 'del' }]"
      placement="bottom-start"
      @select="removeProcessedRun"
      @clickoutside="procMenuShow = false"
    />

    <NModal v-model:show="cfgShow" preset="card" :title="`直达执行 · ${cfgTool}`" style="width: 560px">
      <div class="form">
        <div class="form-tip">
          目标文件：<code class="ws-file-path">{{ cfgFile }}</code><br />
          参数已按文件名预填（脉冲星名自动识别），可手改；确认后绕过模型直接执行，
          过程会出现在对话与流程面板里。
        </div>
        <label>工具调用参数（JSON）</label>
        <NInput v-model:value="cfgArgsText" type="textarea" :autosize="{ minRows: 6, maxRows: 16 }" />
        <div v-if="cfgError" class="error">{{ cfgError }}</div>
        <div class="form-actions">
          <NButton size="small" @click="cfgShow = false">取消</NButton>
          <NButton size="small" type="primary" :disabled="store.streaming" @click="runDirect">执行</NButton>
        </div>
      </div>
    </NModal>

    <NDrawer v-model:show="preview.show" :width="620" placement="right">
      <NDrawerContent closable>
        <template #header>
          <div class="pv-head">
            <span class="pv-title">{{ preview.name }}</span>
            <span class="pv-actions">
              <NButton
                v-if="!editing && canEditPreview"
                size="tiny"
                secondary
                @click="startEdit"
              >编辑</NButton>
              <NButton size="tiny" secondary @click="downloadPreview">下载</NButton>
            </span>
          </div>
        </template>
        <template v-if="editing">
          <NInput
            v-model:value="editText"
            type="textarea"
            :autosize="{ minRows: 18, maxRows: 30 }"
            class="pv-editor"
          />
          <div v-if="editError" class="error">{{ editError }}</div>
        </template>
        <template v-else>
          <img v-if="preview.kind === 'image'" :src="preview.url" style="max-width: 100%" />
          <iframe
            v-else-if="preview.kind === 'pdf'"
            :src="preview.url"
            style="width: 100%; height: 80vh; border: 0"
          />
          <div v-else-if="preview.kind === 'md'" class="md" v-html="md.render(preview.content)" />
          <pre v-else-if="preview.kind === 'code'" class="codeview">{{ preview.content }}</pre>
          <div v-else class="empty-hint">二进制格式（.ar / .fits 等）暂不支持在线预览，可以在对话里让 psrmcp 工具查看。</div>
        </template>
        <template #footer v-if="editing">
          <div class="pv-edit-actions">
            <span class="pv-edit-tip">保存后写回磁盘，预览将立即更新。</span>
            <NButton size="small" :disabled="saving" @click="cancelEdit">取消</NButton>
            <NButton size="small" type="primary" :loading="saving" @click="saveEdit">保存</NButton>
          </div>
        </template>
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

.proj-section {
  display: flex;
  flex-direction: column;
  height: var(--proj-h, 190px);
  flex-shrink: 0;
}

.sec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 10px 2px;
}

.sec-title {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 1.2px;
  text-transform: uppercase;
  opacity: 0.65;
}

.roots-actions {
  display: flex;
  gap: 2px;
}

.roots-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 8px 0;
}

.roots-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 4px 8px;
  background: rgba(128, 128, 128, 0.1);
  border-radius: 6px;
}

.roots-row code {
  font-size: 12px;
  word-break: break-all;
}

.roots-tag {
  font-size: 11px;
  opacity: 0.55;
  white-space: nowrap;
}

.roots-add {
  display: flex;
  gap: 8px;
}

.ws-path {
  padding: 0 10px 6px;
  font-size: 11px;
  opacity: 0.5;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.proj-list {
  flex: 1;
  overflow-y: auto;
  padding: 2px 6px 6px;
}

.proj-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  padding: 6px 8px;
  border-radius: 8px;
  cursor: pointer;
  border-left: 3px solid transparent;
}

.proj-row:hover {
  background: rgba(128, 128, 128, 0.12);
}

.proj-row.active {
  background: rgba(122, 162, 255, 0.14);
  border-left-color: #7aa2ff;
}

.proj-row .proj-del {
  visibility: hidden;
}

.proj-row:hover .proj-del {
  visibility: visible;
}

.proj-text {
  min-width: 0;
}

.proj-name {
  font-size: 13px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.proj-time {
  font-size: 11px;
  opacity: 0.5;
  margin-top: 1px;
}

.files-section {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
}

.v-resizer {
  height: 6px;
  flex-shrink: 0;
  cursor: row-resize;
}

.v-resizer:hover,
.v-dragging .v-resizer {
  background: rgba(64, 128, 255, 0.3);
}

.v-dragging,
.v-dragging * {
  cursor: row-resize !important;
  user-select: none;
}

.proc-section {
  display: flex;
  flex-direction: column;
  height: var(--proc-h, 170px);
  flex-shrink: 0;
}

.proc-hint {
  font-size: 11px;
  opacity: 0.55;
  margin-right: auto;
  margin-left: 8px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.proc-tree {
  flex: 1;
  min-height: 0;
}

.tree-wrap {
  flex: 1;
  overflow: auto;
  padding: 4px 8px 8px;
  font-size: 13px;
}

.empty-hint {
  padding: 12px;
  font-size: 12px;
  opacity: 0.6;
  line-height: 1.7;
}

.ws-file-path {
  word-break: break-all;
  background: rgba(128, 128, 128, 0.14);
  padding: 1px 4px;
  border-radius: 4px;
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

.form-tip {
  font-size: 11px;
  opacity: 0.55;
  line-height: 1.6;
  margin-top: 4px;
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

.pv-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-right: 28px; /* leave room for the absolute close button */
  min-width: 0;
}

.pv-title {
  font-size: 15px;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pv-actions {
  display: flex;
  gap: 6px;
  flex-shrink: 0;
}

.pv-editor :deep(textarea) {
  font-family: 'JetBrains Mono', 'Fira Code', Consolas, monospace;
  font-size: 12px;
  line-height: 1.55;
}

.pv-edit-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 10px;
}

.pv-edit-tip {
  font-size: 11px;
  opacity: 0.55;
  margin-right: auto;
}

.codeview {
  margin: 0;
  font-family: 'JetBrains Mono', 'Fira Code', Consolas, monospace;
  font-size: 12px;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-word;
  background: rgba(128, 128, 128, 0.1);
  padding: 10px 12px;
  border-radius: 8px;
}
</style>

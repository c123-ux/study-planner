<script setup lang="ts">
import { ref, onMounted, onUnmounted, nextTick, computed } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import MarkdownIt from 'markdown-it'
import katex from 'katex'
import 'katex/dist/katex.min.css'
import { chatApi } from '../api'
import { normalizeStructured } from '../utils/aiText'
import { useAuthStore } from '../stores/auth'
import AiLoading from '../components/AiLoading.vue'
import type { ChatMessageOut, ChatSessionOut, ChatEvent, ChatModelChoice } from '../api/types'

const route = useRoute()
const auth = useAuthStore()
const sessions = ref<ChatSessionOut[]>([])
const currentId = ref<number | null>(null)
const messages = ref<ChatMessageOut[]>([])
const input = ref('')
// 待发送图片：data:image/...;base64 格式，最多 4 张、每张 ≤3MB（与后端校验一致）
const images = ref<string[]>([])
const fileInputRef = ref<HTMLInputElement | null>(null)
const streaming = ref(false)
const streamText = ref('')
const streamError = ref('')
const toolStatus = ref('')
const abortRef = ref<AbortController | null>(null)
const msgBox = ref<HTMLElement | null>(null)
const taRef = ref<HTMLTextAreaElement | null>(null)

// ---- 模型选择（后端算好可用列表，前端只展示与传达，不自己猜哪个能用） ----
const modelsInfo = ref<import('../api/types').ChatModelsOut | null>(null)
const DEFAULT_MODEL_KEY = '__default__'
const selectedKey = ref<string>(DEFAULT_MODEL_KEY)
function apiModelKey(key: string) {
  return key === DEFAULT_MODEL_KEY ? null : key
}
// 思考强度：对应后端的推理等级，每轮自由选择
const reasoningLevel = ref<'low' | 'medium' | 'high'>('medium')
const levelLabel = computed(() => ({ low: '低', medium: '中', high: '高' }[reasoningLevel.value]))
const metaModel = ref<Extract<ChatEvent, { type: 'meta' }>['model'] | null>(null)

// ---- 会话管理：菜单 / 多选 / 置顶 ----
const menuOpenId = ref<number | null>(null)
const menuStyle = ref<Record<string, string>>({})
const multiSelect = ref(false)
const selectedIds = ref<number[]>([])
// 照抄 DeepSeek：搜索历史对话 + 收起/展开历史对话侧栏
const searchOpen = ref(false)
const searchQuery = ref('')
const sessionsCollapsed = ref(false)
const searchInputRef = ref<HTMLInputElement | null>(null)
function toggleSearch() {
  searchOpen.value = !searchOpen.value
  if (searchOpen.value) {
    sessionsCollapsed.value = false
    nextTick(() => searchInputRef.value?.focus())
  } else {
    searchQuery.value = ''
  }
}
function toggleSessions() {
  sessionsCollapsed.value = !sessionsCollapsed.value
  if (sessionsCollapsed.value) {
    searchOpen.value = false
    searchQuery.value = ''
  }
}
const filteredSessions = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  return q ? sessions.value.filter((s) => s.title.toLowerCase().includes(q)) : sessions.value
})

// ---- 输入框高度：拖拽调整并记住 ----
const HEIGHT_KEY = 'sp_chat_input_height'
const inputHeight = ref(Number(localStorage.getItem(HEIGHT_KEY)) || 76)
let dragStartY = 0
let dragStartH = 76
function onResizeDown(e: MouseEvent) {
  e.preventDefault()
  dragStartY = e.clientY
  dragStartH = inputHeight.value
  window.addEventListener('mousemove', onResizeMove)
  window.addEventListener('mouseup', onResizeUp)
}
function onResizeMove(e: MouseEvent) {
  // 把手在上方：往下拖（clientY 增大）让输入框变矮，故用减法。
  // 上限按视口动态计算，保证消息区至少还有 140px，输入框永远不把界面顶出去。
  const maxH = Math.max(120, Math.min(240, window.innerHeight - 60 - 140 - 118))
  const h = Math.min(maxH, Math.max(44, dragStartH - (e.clientY - dragStartY)))
  inputHeight.value = h
}
function onResizeUp() {
  window.removeEventListener('mousemove', onResizeMove)
  window.removeEventListener('mouseup', onResizeUp)
  localStorage.setItem(HEIGHT_KEY, String(inputHeight.value))
}
function onInputEnter(e: KeyboardEvent) {
  if (e.shiftKey || e.isComposing) return
  e.preventDefault()
  send()
}

const currentSession = computed(() => sessions.value.find((s) => s.id === currentId.value))
const canSend = computed(
  () => (input.value.trim().length > 0 || images.value.length > 0) && !streaming.value,
)

// ---- 图片输入：选择文件 / 剪贴板粘贴，自动压缩到后端允许的大小 ----
function readImageAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error('读取图片失败'))
    reader.onload = () => {
      const raw = String(reader.result || '')
      const img = new Image()
      img.onerror = () => reject(new Error('图片格式不支持'))
      img.onload = () => {
        const maxEdge = 1280
        const scale = Math.min(1, maxEdge / Math.max(img.width, img.height))
        const w = Math.max(1, Math.round(img.width * scale))
        const h = Math.max(1, Math.round(img.height * scale))
        const canvas = document.createElement('canvas')
        canvas.width = w
        canvas.height = h
        const ctx = canvas.getContext('2d')
        if (!ctx) return resolve(raw)
        ctx.drawImage(img, 0, 0, w, h)
        // 逐级降质，保证 ≤3MB（后端单张上限）
        for (const q of [0.88, 0.75, 0.6, 0.45]) {
          const out = canvas.toDataURL('image/jpeg', q)
          if (out.length <= 2_800_000) return resolve(out)
        }
        resolve(canvas.toDataURL('image/jpeg', 0.35))
      }
      img.src = raw
    }
    reader.readAsDataURL(file)
  })
}

async function addImages(files: FileList | File[]) {
  for (const f of Array.from(files || [])) {
    if (!f.type.startsWith('image/')) {
      ElMessage.warning('只能发送图片，文档请到「资料库」上传')
      continue
    }
    if (images.value.length >= 4) {
      ElMessage.warning('一次最多发送 4 张图片')
      break
    }
    try {
      images.value.push(await readImageAsDataUrl(f))
    } catch (e: any) {
      ElMessage.warning(e?.message || '图片读取失败')
    }
  }
}

function onFilePick(e: Event) {
  const el = e.target as HTMLInputElement
  if (el.files?.length) void addImages(el.files)
  el.value = ''
}

async function onPaste(e: ClipboardEvent) {
  const items = e.clipboardData?.items
  if (!items) return
  const files: File[] = []
  for (const it of Array.from(items)) {
    if (it.kind === 'file' && it.type.startsWith('image/')) {
      const f = it.getAsFile()
      if (f) files.push(f)
    }
  }
  if (!files.length) return
  e.preventDefault()
  await addImages(files)
}

function removeImage(i: number) {
  images.value.splice(i, 1)
}
const noChoices = computed(() => (modelsInfo.value?.items.length ?? 0) === 0)

const md = new MarkdownIt({ html: false, linkify: true, breaks: true })
const defaultLinkOpen = md.renderer.rules.link_open
md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  tokens[idx].attrSet('target', '_blank')
  tokens[idx].attrSet('rel', 'noopener noreferrer')
  return defaultLinkOpen
    ? defaultLinkOpen(tokens, idx, options, env, self)
    : self.renderToken(tokens, idx, options)
}
function renderMarkdown(text: string): string {
  // 与手机端一致：先做脱敏与结构化拆分，再渲染
  const raw = normalizeStructured(text || '')
  // 先把 LaTeX 公式渲染成 HTML 占位符，避免 markdown-it 破坏反斜杠与花括号，
  // 同时保持 html:false 的 XSS 防护（渲染后再回填）。
  const mathSlots: string[] = []
  const hold = (html: string) => {
    mathSlots.push(html)
    return `@@MATH_SLOT_${mathSlots.length - 1}@@`
  }
  let s = raw.replace(/\$\$([\s\S]+?)\$\$/g, (_, expr: string) => {
    try {
      return hold(`<div class="math-block">${katex.renderToString(expr.trim(), {
        displayMode: true, throwOnError: false, strict: 'ignore',
      })}</div>`)
    } catch {
      return '```\n' + expr.trim() + '\n```'
    }
  })
  s = s.replace(/(?<!\\)\$([^$\n]+?)\$/g, (_, expr: string) => {
    try {
      return hold(`<span class="math-inline">${katex.renderToString(expr.trim(), {
        throwOnError: false, strict: 'ignore',
      })}</span>`)
    } catch {
      return '`' + expr.trim() + '`'
    }
  })
  return md.render(s).replace(/@@MATH_SLOT_(\d+)@@/g, (_, i: string) => mathSlots[Number(i)] ?? '')
}

function choiceByKey(key: string | null | undefined): ChatModelChoice | null {
  if (!key || !modelsInfo.value) return null
  return modelsInfo.value.items.find((c) => c.key === key) ?? null
}

const defaultLabel = computed(() => {
  const info = modelsInfo.value
  if (!info) return '加载中…'
  if (info.default_key) {
    const c = choiceByKey(info.default_key)
    if (c) return c.name || c.model
  }
  if (info.env_fallback?.usable) return info.env_fallback.label
  return '尚未配置可用模型'
})

function choiceLabel(c: ChatModelChoice) {
  return `${c.name} · ${c.model}（${c.source_label}）`
}

const greeting = computed(() => {
  const h = new Date().getHours()
  if (h < 6) return '夜深了'
  if (h < 12) return '早上好'
  if (h < 14) return '中午好'
  if (h < 18) return '下午好'
  return '晚上好'
})

const starters = [
  '我最近的学习进度怎么样？',
  '帮我看看还有哪些任务没做',
  '总结一下我最近的打卡情况',
  '根据我的资料，帮我梳理一个知识点',
]

/** 会话按时间分组：置顶单独放最前，其余按更新时间分今天/昨天/7天内/30天内/更早 */
const sessionGroups = computed(() => {
  const now = new Date()
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const day = 86400000
  const groups: { label: string; items: ChatSessionOut[] }[] = [
    { label: '置顶', items: [] },
    { label: '今天', items: [] },
    { label: '昨天', items: [] },
    { label: '7 天内', items: [] },
    { label: '30 天内', items: [] },
    { label: '更早', items: [] },
  ]
  for (const s of filteredSessions.value) {
    if (s.is_pinned) {
      groups[0].items.push(s)
      continue
    }
    const t = new Date(s.updated_at).setHours(0, 0, 0, 0)
    if (t >= today) groups[1].items.push(s)
    else if (t >= today - day) groups[2].items.push(s)
    else if (t >= today - 7 * day) groups[3].items.push(s)
    else if (t >= today - 30 * day) groups[4].items.push(s)
    else groups[5].items.push(s)
  }
  return groups.filter((g) => g.items.length > 0)
})

async function loadModels() {
  try {
    modelsInfo.value = await chatApi.listModels()
  } catch {
    /* 拦截器已提示；界面会显示「尚未配置」 */
  }
}

async function onModelChange(key: string) {
  const mk = apiModelKey(key)
  if (currentId.value) {
    try {
      const s = await chatApi.setSessionModel(currentId.value, mk)
      const row = sessions.value.find((x) => x.id === currentId.value)
      if (row) row.model_key = s.model_key
    } catch {
      /* 拦截器已提示 */
    }
  }
}

async function pickStarter(text: string) {
  if (streaming.value) return
  try {
    if (!currentId.value) await newSession()
    input.value = text
    await nextTick()
    taRef.value?.focus()
  } catch {
    /* 拦截器已提示 */
  }
}

function scrollBottom() {
  nextTick(() => {
    if (msgBox.value) msgBox.value.scrollTop = msgBox.value.scrollHeight
  })
}

async function loadSessions() {
  sessions.value = await chatApi.listSessions()
  if (currentId.value && !sessions.value.find((s) => s.id === currentId.value)) {
    currentId.value = null
    messages.value = []
  }
}

async function selectSession(id: number) {
  if (multiSelect.value) return
  menuOpenId.value = null
  currentId.value = id
  const s = sessions.value.find((x) => x.id === id)
  selectedKey.value = s?.model_key || DEFAULT_MODEL_KEY
  messages.value = await chatApi.listMessages(id)
  scrollBottom()
}

async function newSession() {
  menuOpenId.value = null
  multiSelect.value = false
  sessionsCollapsed.value = false
  searchOpen.value = false
  searchQuery.value = ''
  // 已有「还没发过任何消息」的空对话时，直接打开它，不重复新建
  const empty = sessions.value.find((s) => s.title === '新对话' && s.message_count === 0)
  if (empty) {
    await selectSession(empty.id)
    input.value = ''
    await nextTick()
    taRef.value?.focus()
    return
  }
  const s = await chatApi.createSession(undefined, apiModelKey(selectedKey.value))
  await loadSessions()
  currentId.value = s.id
  selectedKey.value = s.model_key || DEFAULT_MODEL_KEY
  messages.value = []
  input.value = ''
  await nextTick()
  taRef.value?.focus()
}

function openMenu(s: ChatSessionOut, ev: MouseEvent) {
  ev.stopPropagation()
  if (menuOpenId.value === s.id) {
    menuOpenId.value = null
    return
  }
  const rect = (ev.currentTarget as HTMLElement).getBoundingClientRect()
  menuStyle.value = {
    top: `${rect.bottom + 6}px`,
    left: `${Math.max(8, Math.min(rect.right - 150, window.innerWidth - 162))}px`,
  }
  menuOpenId.value = s.id
}

function closeMenu() {
  menuOpenId.value = null
}

async function renameSession(s: ChatSessionOut) {
  closeMenu()
  try {
    const { value } = await ElMessageBox.prompt('给会话起个名字', '重命名', {
      confirmButtonText: '保存',
      cancelButtonText: '取消',
      inputValue: s.title,
    })
    if (!value) return
    await chatApi.renameSession(s.id, value)
    await loadSessions()
  } catch {
    /* 用户取消 */
  }
}

async function togglePin(s: ChatSessionOut) {
  closeMenu()
  try {
    await chatApi.setSessionPin(s.id, !s.is_pinned)
    await loadSessions()
  } catch {
    /* 拦截器已提示 */
  }
}

async function removeSession(s: ChatSessionOut) {
  closeMenu()
  try {
    await ElMessageBox.confirm(`删除「${s.title}」及其全部消息？`, '删除会话', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
    await chatApi.deleteSession(s.id)
    if (currentId.value === s.id) {
      currentId.value = null
      messages.value = []
    }
    await loadSessions()
  } catch {
    /* 用户取消 */
  }
}

function enterMultiSelect() {
  closeMenu()
  multiSelect.value = true
  selectedIds.value = []
}

function toggleSelected(id: number) {
  const i = selectedIds.value.indexOf(id)
  if (i >= 0) selectedIds.value.splice(i, 1)
  else selectedIds.value.push(id)
}

function toggleSelectAll() {
  selectedIds.value = selectedIds.value.length === sessions.value.length
    ? []
    : sessions.value.map((s) => s.id)
}

async function batchAction(action: 'delete' | 'pin' | 'unpin') {
  if (!selectedIds.value.length) {
    ElMessage.info('请先勾选会话')
    return
  }
  if (action === 'delete') {
    try {
      await ElMessageBox.confirm(`删除选中的 ${selectedIds.value.length} 个会话及其全部消息？`, '批量删除', {
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        type: 'warning',
      })
    } catch {
      return
    }
  }
  try {
    const ids = [...selectedIds.value]
    await chatApi.batchSessions(ids, action)
    if (action === 'delete' && currentId.value && ids.includes(currentId.value)) {
      currentId.value = null
      messages.value = []
    }
    multiSelect.value = false
    selectedIds.value = []
    await loadSessions()
    ElMessage.success(action === 'delete' ? '已删除所选会话' : action === 'pin' ? '已置顶所选会话' : '已取消置顶')
  } catch {
    /* 拦截器已提示 */
  }
}

function handleEvent(ev: ChatEvent) {
  if (ev.type === 'meta') {
    streaming.value = true
    streamText.value = ''
    streamError.value = ''
    toolStatus.value = ''
    metaModel.value = ev.model ?? null
    return
  }
  if (ev.type === 'tool') {
    // 内部参考检索对用户不可见，不展示工具名与查询状态
    toolStatus.value = ''
    return
  }
  if (ev.type === 'delta') {
    streamText.value += ev.content
    scrollBottom()
    return
  }
  if (ev.type === 'done') {
    if (ev.content) streamText.value = ev.content
    return
  }
  if (ev.type === 'error') {
    streamError.value = ev.message
    return
  }
  if (ev.type === 'persisted') {
    if (ev.message_id !== null) streamError.value = ''
    finishStream()
  }
}

function finishStream() {
  const sid = currentId.value
  streaming.value = false
  streamText.value = ''
  toolStatus.value = ''
  abortRef.value = null
  if (sid) {
    chatApi
      .listMessages(sid)
      .then((rows) => {
        if (currentId.value === sid) {
          messages.value = rows
          scrollBottom()
        }
      })
      .catch(() => {})
  }
  loadSessions()
}

async function send() {
  const text = input.value.trim()
  const imgs = [...images.value]
  if ((!text && !imgs.length) || streaming.value) return
  if (!currentId.value) {
    await newSession()
  }
  const sid = currentId.value
  if (sid == null) return
  // 选中的模型不支持图片时，提前拦下并提示，避免白等一轮
  if (imgs.length) {
    const items = modelsInfo.value?.items ?? []
    const chosen = items.find((c) => c.key === selectedKey.value)
    const cur = chosen || items.find((c) => c.key === modelsInfo.value?.default_key) || items.find((c) => c.is_default)
    if (cur && !cur.supports_vision) {
      ElMessage.warning('当前模型不支持图片识别，请在输入框切换支持图片的模型')
      return
    }
  }
  messages.value.push({
    id: -Date.now(),
    session_id: sid,
    role: 'user',
    content: text || '请描述这张图片的内容',
    mode: 'real',
    tool_calls: null,
    created_at: new Date().toISOString(),
    model_name: null,
    _images: imgs,
  } as ChatMessageOut & { _images?: string[] })
  input.value = ''
  images.value = []
  scrollBottom()
  abortRef.value = chatApi.streamMessage(
    sid,
    text || '请描述这张图片的内容',
    handleEvent,
    apiModelKey(selectedKey.value),
    reasoningLevel.value,
    imgs,
  )
}

function stop() {
  abortRef.value?.abort()
  abortRef.value = null
  streaming.value = false
  toolStatus.value = ''
  const sid = currentId.value
  window.setTimeout(() => {
    if (!sid || currentId.value !== sid) return
    chatApi
      .listMessages(sid)
      .then((rows) => {
        messages.value = rows
        scrollBottom()
      })
      .catch(() => {})
  }, 600)
}

function retryMsg(m: ChatMessageOut) {
  if (streaming.value) return
  const idx = messages.value.indexOf(m)
  for (let i = idx - 1; i >= 0; i--) {
    if (messages.value[i].role === 'user') {
      input.value = messages.value[i].content
      send()
      return
    }
  }
}

async function copyMsg(m: ChatMessageOut) {
  try {
    await navigator.clipboard.writeText(m.content)
    ElMessage.success('已复制')
  } catch {
    ElMessage.warning('复制失败')
  }
}

function failedMsg(m: ChatMessageOut): boolean {
  return m.role === 'assistant' && (m.mode === 'error' || m.mode === 'unconfigured')
}

onMounted(() => {
  loadSessions()
  loadModels()
  document.addEventListener('click', closeMenu)
  const kp = route.query.kp
  if (typeof kp === 'string' && kp) {
    const note = route.query.note
    let base = `请结合我的资料讲解知识点「${kp}」：它是什么、为什么重要，举一个具体例子。`
    if (typeof note === 'string' && note.trim()) {
      base += `\n\n这是我的学习笔记，请参考并点评：\n${note.trim()}`
    }
    input.value = base
  }
})

onUnmounted(() => {
  document.removeEventListener('click', closeMenu)
  window.removeEventListener('mousemove', onResizeMove)
  window.removeEventListener('mouseup', onResizeUp)
})
</script>

<template>
  <div class="chat-page" @click="closeMenu">
    <!-- ============ 左侧：DeepSeek 式历史会话 ============ -->
    <!-- 收起后的窄栏：只留展开 / 搜索 / 新建三个图标 -->
    <aside v-if="sessionsCollapsed" class="chat-sessions collapsed">
      <div class="rail-icons">
        <button type="button" class="rail-icon" title="展开历史对话" @click="toggleSessions">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></svg>
        </button>
        <button type="button" class="rail-icon" title="搜索历史对话" @click="toggleSearch">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
        </button>
        <button type="button" class="rail-icon" title="开启新对话" @click="newSession">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 5v14M5 12h14"/></svg>
        </button>
      </div>
    </aside>

    <aside v-else class="chat-sessions">
      <!-- DeepSeek 式顶部：品牌 + 搜索 + 收起 -->
      <div class="side-top">
        <span class="side-brand">知页</span>
        <div class="side-top-actions">
          <button type="button" class="top-icon" :class="{ on: searchOpen }" title="搜索历史对话" @click="toggleSearch">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
          </button>
          <button type="button" class="top-icon" title="收起历史对话" @click="toggleSessions">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></svg>
          </button>
        </div>
      </div>

      <!-- 搜索框 -->
      <div v-if="searchOpen" class="side-search">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
        <input ref="searchInputRef" v-model="searchQuery" type="text" placeholder="搜索历史对话" />
        <button v-if="searchQuery" type="button" title="清空" @click="searchQuery = ''">×</button>
      </div>

      <button type="button" class="new-chat" @click="newSession">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/></svg>
        <span>开启新对话</span>
      </button>

      <div class="sessions-head">
        <span class="sessions-label">历史对话</span>
        <button
          type="button"
          class="list-btn"
          :class="{ on: multiSelect }"
          title="多选管理"
          @click="multiSelect ? (multiSelect = false, selectedIds = []) : enterMultiSelect()"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/></svg>
        </button>
      </div>

      <div class="sessions-list">
        <template v-for="g in sessionGroups" :key="g.label">
          <div class="s-group-label">{{ g.label }}</div>
          <div
            v-for="s in g.items"
            :key="s.id"
            class="s-item"
            :class="{ active: s.id === currentId }"
            @click="multiSelect ? toggleSelected(s.id) : selectSession(s.id)"
          >
            <input
              v-if="multiSelect"
              type="checkbox"
              class="s-check"
              :checked="selectedIds.includes(s.id)"
              @click.stop="toggleSelected(s.id)"
            />
            <svg v-if="s.is_pinned" class="s-pin" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" title="已置顶">
              <path d="M16 3l5 5-3 1-3 6-3-3-6 6 1-5 6-6-3-3 6-1z"/>
            </svg>
            <span class="s-title">{{ s.title }}</span>
            <button
              v-if="!multiSelect"
              type="button"
              class="s-more"
              title="更多操作"
              @click.stop="openMenu(s, $event)"
            >
              <svg viewBox="0 0 24 24" fill="currentColor"><circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/></svg>
            </button>
          </div>
        </template>
        <div v-if="searchOpen && !filteredSessions.length" class="sessions-empty">没有找到匹配的对话</div>
        <div v-else-if="!sessions.length" class="sessions-empty">还没有会话，点「开启新对话」开始</div>
      </div>

      <!-- 多选操作条 -->
      <div v-if="multiSelect" class="multi-bar">
        <button type="button" @click="toggleSelectAll">全选</button>
        <button type="button" @click="batchAction('pin')">置顶</button>
        <button type="button" @click="batchAction('unpin')">取消置顶</button>
        <button type="button" class="danger" @click="batchAction('delete')">删除</button>
        <button type="button" class="cancel" @click="multiSelect = false; selectedIds = []">取消</button>
      </div>

      <!-- 底部：只留用户名，无头像 -->
      <div class="side-foot">
        <span class="name">{{ auth.displayName }}</span>
      </div>
    </aside>

    <!-- 会话菜单：重命名 / 置顶或取消置顶 / 多选 / 删除（无分享） -->
    <div v-if="menuOpenId !== null" class="s-menu" :style="menuStyle" @click.stop>
      <button type="button" @click="renameSession(sessions.find((s) => s.id === menuOpenId)!)">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>
        重命名
      </button>
      <button type="button" @click="togglePin(sessions.find((s) => s.id === menuOpenId)!)">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M16 3l5 5-3 1-3 6-3-3-6 6 1-5 6-6-3-3 6-1z"/></svg>
        {{ sessions.find((s) => s.id === menuOpenId)?.is_pinned ? '取消置顶' : '置顶' }}
      </button>
      <div class="s-menu-sep"></div>
      <button type="button" @click="enterMultiSelect">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/></svg>
        多选
      </button>
      <button type="button" class="danger" @click="removeSession(sessions.find((s) => s.id === menuOpenId)!)">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 10v6M14 10v6"/></svg>
        删除
      </button>
    </div>

    <!-- ============ 右侧对话区 ============ -->
    <section class="chat-main">
      <!-- 顶部只留会话标题，不显示模型名与设置 -->
      <div class="chat-header">
        <div class="chat-title">{{ currentSession?.title || 'AI 学习助手' }}</div>
      </div>

      <div v-if="noChoices" class="model-hint">
        还没有可用的模型——请管理员在「AI模型配置」里添加并启用模型，聊天才能回答。
      </div>
      <div v-if="metaModel?.fallback" class="fallback-banner">
        你选择的模型当前不可用（没启用或 Key 有问题），本轮已回退到「{{ metaModel.source_label }} · {{ metaModel.model }}」。可在输入框重新选择。
      </div>

      <div ref="msgBox" class="msg-box">
        <div v-if="!currentId" class="msg-welcome">
          <h3>{{ greeting }}，今天想聊些什么？</h3>
          <p>可以和我说说你的学习目标、今天的计划，或者随便问点什么</p>
        </div>

        <div v-if="!streaming && !messages.length" class="msg-starters">
          <button v-for="s in starters" :key="s" class="starter-chip" type="button" @click="pickStarter(s)">
            {{ s }}
          </button>
        </div>

        <div v-for="m in messages" :key="m.id" class="msg" :class="m.role === 'user' ? 'user' : 'ai'">
          <div class="bubble">
            <div v-if="m.role === 'assistant'" class="md" v-html="renderMarkdown(m.content)"></div>
            <template v-else>
              <div v-if="(m as any)._images?.length" class="msg-images">
                <img v-for="(im, ii) in (m as any)._images" :key="ii" :src="im" alt="图片" />
              </div>
              <div class="user-text">{{ m.content }}</div>
              <div class="msg-tools user-tools">
                <button type="button" title="复制" @click="copyMsg(m)">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>
                </button>
              </div>
            </template>

            <div v-if="m.role === 'assistant'" class="msg-tools">
              <button type="button" title="复制" @click="copyMsg(m)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>
              </button>
              <button type="button" title="重新生成" @click="retryMsg(m)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-2.6-6.4"/><path d="M21 4v4h-4"/></svg>
              </button>
              <button v-if="failedMsg(m)" type="button" class="retry-text" @click="retryMsg(m)">重试</button>
              <span v-if="m.mode === 'unconfigured'" class="mode-tag">未配置</span>
              <span class="foot">思考强度 · {{ levelLabel }}</span>
            </div>
          </div>
        </div>

        <div v-if="streaming" class="msg ai">
          <div class="bubble">
            <AiLoading v-if="!streamText" :detail="toolStatus || 'AI 正在思考，请稍后'" compact />
            <template v-else>
              <div class="md"><span v-html="renderMarkdown(streamText)"></span><span class="cursor">▌</span></div>
            </template>
          </div>
        </div>
        <div v-if="streamError" class="stream-error">{{ streamError }}</div>
      </div>

      <!-- ============ 输入区：模型名 + 思考强度集中在这里，可拖拽调高 ============ -->
      <div class="composer">
        <!-- 拖拽把手：放在输入框上方正中间，往下拖变矮、往上拖变高 -->
        <div class="grip-wrap">
          <div class="grip" title="拖动调整输入框高度（往下变矮）" @mousedown="onResizeDown">
            <span></span><span></span><span></span>
          </div>
        </div>
        <div class="input-wrap">
          <div class="tools">
            <el-select
              v-model="selectedKey"
              class="model-select"
              size="small"
              :disabled="streaming"
              @change="onModelChange"
            >
              <el-option :label="defaultLabel" :value="DEFAULT_MODEL_KEY" />
              <el-option
                v-for="c in modelsInfo?.items ?? []"
                :key="c.key"
                :label="choiceLabel(c)"
                :value="c.key"
              />
            </el-select>

            <el-dropdown trigger="click" @command="(v: string) => (reasoningLevel = v as typeof reasoningLevel)">
              <button type="button" class="pill think on">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a9 9 0 0 1 9 9 9 9 0 0 1-2.6 6.1L12 15"/><path d="M12 12l4.6-2.4"/><circle cx="12" cy="12" r="1.2" fill="currentColor"/></svg>
                思考强度
                <span class="lvl">{{ levelLabel }} <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><path d="M6 9l6 6 6-6"/></svg></span>
              </button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="low">低 · 更快</el-dropdown-item>
                  <el-dropdown-item command="medium">中 · 均衡</el-dropdown-item>
                  <el-dropdown-item command="high">高 · 更深入</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>

            <span class="hint">拖动上方把手可调整高度</span>
          </div>

          <div v-if="images.length" class="img-dock">
            <div v-for="(im, i) in images" :key="i" class="img-thumb">
              <img :src="im" alt="待发送图片" />
              <button type="button" class="img-del" title="移除" @click="removeImage(i)">×</button>
            </div>
            <span class="img-tip">可直接 Ctrl+V 粘贴截图 · 最多 4 张</span>
          </div>
          <div class="ta-row">
            <input ref="fileInputRef" type="file" accept="image/*" multiple hidden @change="onFilePick" />
            <button type="button" class="img-pick" title="上传图片（或直接粘贴截图）" @click="fileInputRef?.click()">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="M21 15l-5-5L5 21"/></svg>
            </button>
            <textarea
              ref="taRef"
              v-model="input"
              class="ta"
              :style="{ height: inputHeight + 'px' }"
              placeholder="给 AI 发送消息…（可直接 Ctrl+V 粘贴图片）"
              @keydown.enter="onInputEnter"
              @paste="onPaste"
            ></textarea>
            <button v-if="streaming" type="button" class="stop-btn" title="停止生成" @click="stop">■</button>
            <button type="button" class="send" :class="{ off: !canSend }" title="发送" @click="send">
              <svg viewBox="0 0 24 24"><path d="M12 19V5M5.5 11.5 12 5l6.5 6.5"/></svg>
            </button>
          </div>
        </div>
        <div class="box-note">内容仅供学习使用 · AI 只能查询你自己的数据，不会修改任何内容</div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.chat-page {
  display: flex;
  height: 100%;
  max-height: 100%;
  min-height: 0;
  overflow: hidden;
  background: var(--paper-soft);
  color: var(--ink);
  font-family: system-ui, -apple-system, 'Segoe UI', 'Microsoft YaHei', sans-serif;
}

/* ============ 左侧会话列表（DeepSeek 中性风） ============ */
.chat-sessions {
  width: 232px;
  flex: 0 0 232px;
  min-height: 0;
  overflow: hidden;
  background: var(--sidebar);
  border-right: 1px solid var(--line);
  display: flex;
  flex-direction: column;
}
.chat-sessions.collapsed {
  width: 52px;
  flex: 0 0 52px;
  align-items: center;
}
/* 收起态的窄栏图标 */
.rail-icons { display: flex; flex-direction: column; gap: 6px; padding-top: 14px; width: 100%; align-items: center; }
.rail-icon {
  width: 36px; height: 36px; border: none; border-radius: 8px; background: transparent;
  color: var(--t2); cursor: pointer; display: grid; place-items: center;
}
.rail-icon:hover { background: var(--sidebar-active); color: var(--ink); }
.rail-icon svg { width: 17px; height: 17px; }

/* DeepSeek 式顶部：品牌 + 搜索 + 收起 */
.side-top {
  display: flex; align-items: center; justify-content: space-between;
  padding: 12px 12px 6px;
}
.side-brand { font-size: 14px; font-weight: 600; color: var(--ink); padding-left: 4px; }
.side-top-actions { display: flex; align-items: center; gap: 2px; }
.top-icon {
  width: 30px; height: 30px; border: none; border-radius: 7px; background: transparent;
  color: var(--t2); cursor: pointer; display: grid; place-items: center;
}
.top-icon:hover, .top-icon.on { background: var(--sidebar-active); color: var(--ink); }
.top-icon svg { width: 16px; height: 16px; }

/* 历史搜索框 */
.side-search {
  display: flex; align-items: center; gap: 6px;
  margin: 4px 10px 6px; padding: 6px 9px;
  border: 1px solid var(--line); border-radius: 9px; background: var(--paper);
}
.side-search svg { width: 14px; height: 14px; color: var(--t3); flex: none; }
.side-search input {
  flex: 1; min-width: 0; border: none; outline: none; background: transparent;
  font: inherit; font-size: 12.5px; color: var(--ink);
}
.side-search input::placeholder { color: var(--t3); }
.side-search button {
  border: none; background: transparent; color: var(--t3); font-size: 16px;
  line-height: 1; cursor: pointer; padding: 0 2px;
}
.new-chat {
  margin: 4px 10px 6px;
  padding: 9px 12px;
  display: flex;
  align-items: center;
  gap: 8px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--paper);
  color: var(--ink);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.new-chat:hover { border-color: var(--accent-light-5); box-shadow: 0 1px 4px rgba(0, 0, 0, 0.04); }
.new-chat svg { width: 17px; height: 17px; flex: none; }

.sessions-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 16px 2px;
}
.sessions-label { font-size: 11px; color: var(--t3); }
.list-btn {
  width: 24px; height: 24px; border: none; background: transparent; color: var(--t3);
  border-radius: 6px; cursor: pointer; display: grid; place-items: center;
}
.list-btn:hover, .list-btn.on { background: var(--sidebar-active); color: var(--ink); }
.list-btn svg { width: 14px; height: 14px; }
.sessions-list { flex: 1; overflow-y: auto; padding: 4px 8px; }
.s-group-label { font-size: 11px; color: var(--t3); padding: 10px 10px 5px; letter-spacing: 0.05em; }
.s-item {
  display: flex; align-items: center; gap: 6px;
  padding: 8px 10px; border-radius: 8px; cursor: pointer;
}
.s-item:hover { background: var(--sidebar-active); }
.s-item.active { background: var(--sidebar-active); }
.s-item.active .s-title { font-weight: 600; }
.s-title {
  flex: 1; font-size: 13px; color: var(--ink); line-height: 1.4;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.s-pin { width: 12px; height: 12px; flex: none; color: var(--t3); }
.s-check { flex: none; accent-color: var(--ink); cursor: pointer; }
.s-more {
  flex: none; opacity: 0; width: 22px; height: 22px; border-radius: 6px;
  border: none; background: transparent; color: var(--t3); cursor: pointer;
  display: grid; place-items: center;
}
.s-item:hover .s-more, .s-item.active .s-more { opacity: 1; }
.s-more:hover { background: var(--line); color: var(--ink); }
.s-more svg { width: 15px; height: 15px; }
.sessions-empty { padding: 24px 12px; text-align: center; font-size: 13px; color: var(--t3); }

.s-menu {
  position: fixed; z-index: 3000; width: 152px;
  background: var(--paper); border: 1px solid var(--line); border-radius: 12px;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.12), 0 2px 8px rgba(0, 0, 0, 0.06);
  padding: 6px;
}
.s-menu button {
  width: 100%; display: flex; align-items: center; gap: 9px;
  padding: 8px 10px; border: none; background: transparent; border-radius: 8px;
  font: inherit; font-size: 13px; color: var(--ink); cursor: pointer; text-align: left;
}
.s-menu button:hover { background: var(--row-hover); }
.s-menu button svg { width: 15px; height: 15px; color: var(--t2); flex: none; }
.s-menu button.danger, .s-menu button.danger svg { color: var(--danger); }
.s-menu-sep { height: 1px; background: var(--line); margin: 4px 6px; }

.multi-bar {
  display: flex; flex-wrap: wrap; gap: 4px; padding: 8px 12px;
  border-top: 1px solid var(--line); background: var(--paper);
}
.multi-bar button {
  border: 1px solid var(--line); border-radius: 6px; background: var(--paper); color: var(--ink);
  font: inherit; font-size: 12px; padding: 4px 8px; cursor: pointer;
}
.multi-bar button:hover { background: var(--row-hover); }
.multi-bar button.danger { color: var(--danger); }
.multi-bar button.cancel { margin-left: auto; color: var(--t2); }
.side-foot { padding: 12px 16px; border-top: 1px solid var(--line); }
.side-foot .name { font-size: 12.5px; color: var(--t2); }

/* ============ 右侧对话区 ============ */
.chat-main { flex: 1; display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: hidden; background: var(--paper-soft); }
.chat-header {
  flex: none; padding: 14px 28px; border-bottom: 1px solid var(--line);
}
.chat-title { font-size: 15px; font-weight: 600; color: var(--ink); }
.model-hint { padding: 8px 28px 0; font-size: 12px; color: var(--danger); }
.fallback-banner {
  margin: 10px 28px 0; padding: 8px 12px; border: 1px solid var(--danger);
  border-radius: 8px; color: var(--danger); font-size: 13px; background: var(--paper-soft);
}

/* 消息区：弹性压缩，输入框变高时内容跟随上移且始终可滚动，不遮挡、不溢出 */
.msg-box {
  flex: 1 1 0; min-height: 0; overflow-y: auto;
  padding: 20px 6% 16px; display: flex; flex-direction: column; gap: 22px;
}
.msg-box:has(.msg-welcome) { justify-content: center; }
.msg-welcome { text-align: center; flex: none; padding: 10px 0; }
.msg-welcome h3 { font-size: 21px; font-weight: 600; color: var(--ink); margin: 0 0 10px; }
.msg-welcome p { font-size: 13px; color: var(--t2); margin: 0; }
.msg-starters { display: flex; flex-wrap: wrap; justify-content: center; gap: 10px; max-width: 580px; margin: 0 auto; }
.starter-chip {
  padding: 8px 14px; border-radius: 999px; border: 1px solid var(--line);
  background: var(--paper); font: inherit; font-size: 12.5px; color: var(--t2); cursor: pointer;
}
.starter-chip:hover { border-color: var(--accent-light-5); color: var(--ink); background: var(--paper-warm); }

.msg { max-width: 780px; width: 100%; margin: 0 auto; display: flex; flex-direction: column; gap: 10px; }
.msg.user { align-items: flex-end; }
.msg.user .bubble {
  background: var(--paper-sink); border-radius: 14px; padding: 11px 16px;
  font-size: 14px; line-height: 1.8; max-width: 720px;
}
.msg.ai { align-items: flex-start; }
.msg.ai .bubble { max-width: 720px; font-size: 14px; line-height: 1.85; color: var(--ink); overflow-wrap: anywhere; }
/* 与手机端 AI 回答排版保持一致：小节左竖线、分点卡片、段落舒展；数字统一等高无衬线 */
.md { font-variant-numeric: lining-nums tabular-nums; }
.md :deep(p) { margin: 0 0 12px; line-height: 1.9; }
.md :deep(p:last-child) { margin-bottom: 0; }
.md :deep(h1), .md :deep(h2), .md :deep(h3), .md :deep(h4) {
  font-family: var(--font-serif); font-weight: 600; color: var(--ink);
  background: var(--paper-soft); border-left: 3px solid var(--accent);
  border-radius: 6px; padding: 8px 12px; margin: 18px 0 10px; line-height: 1.6;
}
.md :deep(h1) { font-size: 17px; }
.md :deep(h2) { font-size: 15.5px; }
.md :deep(h3) { font-size: 14.5px; }
.md :deep(h4) { font-size: 14px; }
.md > :deep(h1:first-child), .md > :deep(h2:first-child) { margin-top: 0; }
.md :deep(.math-block) { margin: 10px 0; overflow-x: auto; text-align: center; }
.md :deep(.math-inline) { white-space: nowrap; }
.md :deep(ul), .md :deep(ol) { margin: 8px 0 14px; padding-left: 0; list-style: none; display: flex; flex-direction: column; gap: 8px; }
.md :deep(li) {
  margin: 0; padding: 10px 14px; background: var(--paper);
  border: 1px solid var(--line); border-left: 3px solid var(--accent);
  border-radius: 8px; line-height: 1.85; overflow-wrap: anywhere;
}
.md :deep(li p) { margin: 0; }
.md :deep(code) { font-family: Consolas, monospace; font-size: 13px; background: var(--sidebar); border-radius: 5px; padding: 1px 6px; }
.md :deep(pre) { background: var(--sidebar); border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; overflow-x: auto; margin: 10px 0; }
.md :deep(pre code) { background: none; padding: 0; }
.md :deep(blockquote) { margin: 10px 0; padding: 6px 12px; border-left: 3px solid var(--accent); background: var(--paper-soft); color: var(--t2); border-radius: 0 6px 6px 0; }
.md :deep(a) { color: var(--accent); }
.md :deep(hr) { border: none; border-top: 1px solid var(--line); margin: 14px 0; }
.md :deep(table) { border-collapse: collapse; margin: 10px 0; font-size: 13px; display: block; overflow-x: auto; max-width: 100%; }
.md :deep(th), .md :deep(td) { border: 1px solid var(--line); padding: 5px 9px; }

/* 回答下方：只保留复制 / 重新生成，无语音喇叭 */
.msg-tools {
  display: flex; align-items: center; gap: 4px;
  margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--line);
}
.msg-tools button {
  width: 30px; height: 30px; border: none; border-radius: 7px; background: transparent;
  color: var(--t3); cursor: pointer; display: grid; place-items: center;
}
.msg-tools button:hover { background: var(--row-hover); color: var(--ink); }
.msg-tools button svg { width: 15px; height: 15px; }
.msg-tools .retry-text { width: auto; padding: 0 8px; font: inherit; font-size: 12px; }
.msg-tools .foot { margin-left: auto; font-size: 11px; color: var(--t3); }
.msg-tools.user-tools { justify-content: flex-end; margin-top: 4px; padding-top: 4px; border-top: 1px solid var(--line-soft); }
.mode-tag { font-size: 11px; color: var(--danger); margin-left: 4px; }
.tool-status { font-size: 12px; color: var(--t2); margin-bottom: 8px; }
.cursor { color: var(--ink); }
.stream-error {
  max-width: 720px; margin: 0 auto; padding: 10px 14px;
  border: 1px solid var(--danger); border-radius: 8px; color: var(--danger); font-size: 13px;
}

/* ============ 输入区 ============ */
.composer { flex: none; padding: 8px 28px 16px; background: var(--paper-soft); }
/* 把手：输入框上方正中间，一条圆角浅条，内含三道短横线 */
.grip-wrap { display: flex; justify-content: center; margin-bottom: 4px; }
.grip {
  width: 46px; height: 12px; border-radius: 6px; cursor: ns-resize;
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2px;
  opacity: 0.55; transition: opacity 0.14s, background 0.14s;
}
.grip:hover { opacity: 1; background: var(--row-hover); }
.grip span { display: block; width: 22px; height: 2px; border-radius: 1px; background: var(--t3); }
.input-wrap {
  max-width: 900px; margin: 0 auto;
  border: 1px solid var(--line); border-radius: 16px; background: var(--paper);
  padding: 10px 12px 10px 14px; box-shadow: 0 1px 3px rgba(0, 0, 0, 0.04);
  transition: border-color 0.15s, box-shadow 0.15s;
}
.input-wrap:focus-within { border-color: var(--accent-light-5); box-shadow: 0 3px 10px rgba(0, 0, 0, 0.06); }
.tools { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
.model-select { width: 210px; }
.model-select :deep(.el-select__wrapper) {
  border-radius: 9px; background: var(--paper-warm); box-shadow: 0 0 0 1px var(--line) inset;
  min-height: 30px;
}
.pill {
  display: inline-flex; align-items: center; gap: 6px;
  font: inherit; font-size: 12.5px; padding: 5px 10px; border-radius: 9px;
  border: 1px solid var(--line); background: var(--paper); color: var(--t2); cursor: pointer;
}
.pill:hover { border-color: var(--accent-light-5); color: var(--ink); }
.pill svg { width: 13px; height: 13px; }
.pill.think.on { border-color: var(--accent); color: var(--accent); background: var(--accent-soft); }
.pill .lvl { display: inline-flex; align-items: center; gap: 3px; font-weight: 500; }
.pill .lvl svg { width: 10px; height: 10px; }
.hint { font-size: 11px; color: var(--t3); margin-left: auto; }
.img-pick {
  flex: none; width: 34px; height: 34px; border: 1px solid var(--line); border-radius: 9px;
  background: var(--paper-warm); color: var(--t2); cursor: pointer; display: grid; place-items: center;
}
.img-pick:hover { border-color: var(--accent); color: var(--accent); }
.img-pick svg { width: 17px; height: 17px; }
.img-dock { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
.img-thumb { position: relative; width: 58px; height: 58px; border-radius: 8px; overflow: hidden; border: 1px solid var(--line); }
.img-thumb img { width: 100%; height: 100%; object-fit: cover; }
.img-del {
  position: absolute; right: 0; top: 0; width: 18px; height: 18px; border: none; border-radius: 0 0 0 6px;
  background: rgba(0,0,0,0.62); color: #fff; font-size: 13px; line-height: 18px; cursor: pointer; padding: 0;
}
.img-tip { font-size: 11px; color: var(--t3); }
.msg-images { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 6px; }
.msg-images img { max-width: 140px; max-height: 140px; border-radius: 8px; border: 1px solid var(--line); object-fit: cover; }
.ta-row { display: flex; align-items: flex-end; gap: 10px; }
.ta {
  flex: 1; border: none; outline: none; resize: none; background: transparent;
  font: inherit; font-size: 14px; line-height: 1.8; color: var(--ink); min-height: 44px;
}
.ta::placeholder { color: var(--t3); }
.send, .stop-btn {
  flex: none; width: 36px; height: 36px; border-radius: 10px; border: none;
  background: var(--ink); color: var(--paper); cursor: pointer; display: grid; place-items: center;
  font-size: 12px;
}
.send svg { width: 15px; height: 15px; stroke: currentColor; fill: none; stroke-width: 2; }
.send.off { background: var(--accent-light-7); cursor: not-allowed; }
.stop-btn { background: var(--sidebar-active); color: var(--ink); }
.box-note { text-align: center; font-size: 11px; color: var(--t3); margin-top: 9px; }
</style>

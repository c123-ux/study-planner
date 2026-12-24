<script setup lang="ts">
import { useThemePage } from '../../utils/theme'
import { flattenHtml } from '../../utils/htmlParser'
import { computed, nextTick, ref } from 'vue'
import { onLoad, onShow } from '@dcloudio/uni-app'
import { api, chatStream, type ChatMessage, type ChatModelChoice, type ChatSession } from '../../utils/api'
import { renderMd } from '../../utils/markdown'
import AiLoading from '../../components/AiLoading.vue'
const { themeClass } = useThemePage()
const blocks = (s: string) => flattenHtml(s)

const sessions = ref<ChatSession[]>([])
const currentId = ref<number | null>(null)
const messages = ref<ChatMessage[]>([])
const input = ref('')
const sending = ref(false)
const streamText = ref('')
const streamError = ref('')
const toolStatus = ref('')
const images = ref<string[]>([])
let abortTask: { abort: () => void } | null = null
const models = ref<ChatModelChoice[]>([])
const defaultModelKey = ref<string | null>(null)
const selectedModelKey = ref<string>('__default__')
const reasoningLevel = ref<'low' | 'medium' | 'high'>('medium')
const levelLabel = computed(() => ({ low: '低', medium: '中', high: '高' }[reasoningLevel.value]))
const modelIndexes = ref<string[]>([])
const modelIdx = ref(0)

// 历史对话默认收起，像手机版 DeepSeek：点左上角图标展开抽屉
const searchOpen = ref(false)
const searchQuery = ref('')
const sessionsCollapsed = ref(true)
const multiSelect = ref(false)
const selectedIds = ref<number[]>([])
const sessionMenuId = ref<number | null>(null)
const scrollTop = ref(0)

const filteredSessions = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  return q ? sessions.value.filter((s) => s.title.toLowerCase().includes(q)) : sessions.value
})

const sessionGroups = computed(() => {
  const now = new Date()
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const day = 86400000
  const groups: { label: string; items: ChatSession[] }[] = [
    { label: '置顶', items: [] }, { label: '今天', items: [] }, { label: '昨天', items: [] },
    { label: '7 天内', items: [] }, { label: '30 天内', items: [] }, { label: '更早', items: [] },
  ]
  for (const s of filteredSessions.value) {
    if (s.is_pinned) { groups[0].items.push(s); continue }
    const t = new Date(s.updated_at.replace(' ', 'T')).setHours(0, 0, 0, 0)
    if (t >= today) groups[1].items.push(s)
    else if (t >= today - day) groups[2].items.push(s)
    else if (t >= today - 7 * day) groups[3].items.push(s)
    else if (t >= today - 30 * day) groups[4].items.push(s)
    else groups[5].items.push(s)
  }
  return groups.filter((g) => g.items.length > 0)
})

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

async function loadModels() {
  try {
    const info = await api.chatModels()
    // 只列用户自己的个人模型；不出现管理员系统默认
    const mine = (info.items || []).filter((c) => c.source === 'user')
    models.value = mine
    defaultModelKey.value = info.default_key
    const def = mine.find((c) => c.is_default)
    const labels = [
      def ? '跟随默认（' + def.name + '）' : '跟随默认',
      ...mine.map((c) => c.name + (c.is_default ? '（个人默认）' : '')),
    ]
    modelIndexes.value = labels
    modelIdx.value = 0
  } catch { /* 忽略 */ }
}
function apiModelKey(key: string) {
  return key === '__default__' ? null : key
}
async function onModelChange(e: any) {
  modelIdx.value = Number(e.detail.value)
  const key = modelIdx.value === 0 ? '__default__' : models.value[modelIdx.value - 1]?.key || '__default__'
  selectedModelKey.value = key
  if (currentId.value) {
    try {
      await api.setSessionModel(currentId.value, apiModelKey(key))
      await loadSessions(true)
    } catch (e: any) {
      uni.showToast({ title: e?.message || '切换失败', icon: 'none' })
    }
  }
}

async function loadSessions(keepCurrent = true) {
  sessions.value = await api.chatSessions().catch(() => [])
  if (!keepCurrent || !currentId.value || !sessions.value.some((s) => s.id === currentId.value)) {
    if (sessions.value.length) {
      currentId.value = sessions.value[0].id
      await loadMessages()
    } else {
      await newSession()
    }
  }
}
async function loadMessages() {
  if (!currentId.value) return
  messages.value = await api.chatMessages(currentId.value).catch(() => [])
  await nextTick()
  scrollTop.value = 999999
}
async function selectSession(id: number) {
  if (multiSelect.value) {
    const i = selectedIds.value.indexOf(id)
    if (i >= 0) selectedIds.value.splice(i, 1)
    else selectedIds.value.push(id)
    return
  }
  sessionMenuId.value = null
  currentId.value = id
  sessionsCollapsed.value = true
  await loadMessages()
}
async function newSession() {
  multiSelect.value = false
  sessionMenuId.value = null
  sessionsCollapsed.value = true
  try {
    const empty = sessions.value.find((s) => s.title === '新对话' && s.message_count === 0)
    if (empty) {
      currentId.value = empty.id
      messages.value = []
      await loadSessions(true)
      return
    }
    const s = await api.createChatSession('新对话', apiModelKey(selectedModelKey.value))
    currentId.value = s.id
    messages.value = []
    await loadSessions(true)
  } catch (e: any) {
    uni.showToast({ title: e?.message || '新建失败', icon: 'none' })
  }
}
function toggleSearch() {
  sessionsCollapsed.value = false
  searchOpen.value = !searchOpen.value
  if (!searchOpen.value) searchQuery.value = ''
}
function enterMultiSelect() {
  multiSelect.value = true
  selectedIds.value = []
  sessionMenuId.value = null
}
function exitMultiSelect() {
  multiSelect.value = false
  selectedIds.value = []
}
function toggleSelectAll() {
  selectedIds.value = selectedIds.value.length === filteredSessions.value.length
    ? []
    : filteredSessions.value.map((s) => s.id)
}

async function rename(s: ChatSession) {
  sessionMenuId.value = null
  uni.showModal({
    title: '重命名',
    editable: true,
    placeholderText: '给会话起个名字',
    content: s.title,
    success: async (r) => {
      if (!r.confirm || !r.content?.trim()) return
      try {
        await api.renameChatSession(s.id, r.content.trim())
        await loadSessions(true)
      } catch (e: any) { uni.showToast({ title: e?.message || '失败', icon: 'none' }) }
    },
  })
}
async function togglePin(s: ChatSession) {
  sessionMenuId.value = null
  try {
    await api.pinChatSession(s.id, !s.is_pinned)
    await loadSessions(true)
  } catch (e: any) { uni.showToast({ title: e?.message || '失败', icon: 'none' }) }
}
async function remove(s: ChatSession) {
  sessionMenuId.value = null
  uni.showModal({
    title: '删除对话',
    content: '确定删除「' + s.title + '」？',
    confirmColor: 'var(--danger)',
    success: async (r) => {
      if (!r.confirm) return
      try {
        await api.deleteChatSession(s.id)
        if (currentId.value === s.id) currentId.value = null
        await loadSessions(false)
      } catch (e: any) { uni.showToast({ title: e?.message || '失败', icon: 'none' }) }
    },
  })
}
async function batchAction(action: 'delete' | 'pin' | 'unpin') {
  if (!selectedIds.value.length) {
    uni.showToast({ title: '请先选择会话', icon: 'none' })
    return
  }
  const tip = action === 'delete' ? '确定删除所选会话？' : action === 'pin' ? '确定置顶所选会话？' : '确定取消置顶？'
  uni.showModal({
    title: '批量操作',
    content: tip,
    confirmColor: action === 'delete' ? 'var(--danger)' : 'var(--accent)',
    success: async (r) => {
      if (!r.confirm) return
      try {
        await api.batchChatSessions(selectedIds.value, action)
        if (action === 'delete') currentId.value = null
        exitMultiSelect()
        await loadSessions(false)
        uni.showToast({ title: action === 'delete' ? '已删除所选会话' : action === 'pin' ? '已置顶所选会话' : '已取消置顶', icon: 'success' })
      } catch (e: any) { uni.showToast({ title: e?.message || '操作失败', icon: 'none' }) }
    },
  })
}

function copyText(text: string) {
  uni.setClipboardData({
    data: text,
    success: () => uni.showToast({ title: '已复制', icon: 'success' }),
    fail: () => uni.showToast({ title: '复制失败', icon: 'none' }),
  })
}

function chooseImages() {
  if (images.value.length >= 4) {
    uni.showToast({ title: '一轮最多 4 张图片', icon: 'none' })
    return
  }
  uni.chooseImage({
    count: 4 - images.value.length,
    sizeType: ['compressed'],
    sourceType: ['album', 'camera'],
    success: (res) => {
      const paths = res.tempFilePaths || []
      const left = 4 - images.value.length
      paths.slice(0, left).forEach((p) => {
        uni.getFileSystemManager().readFile({
          filePath: p,
          encoding: 'base64',
          success: (r) => {
            const d = String(r.data || '')
            if (d.length > 2_600_000) {
              uni.showToast({ title: '图片太大，请压缩后再发', icon: 'none' })
              return
            }
            images.value.push('data:image/jpeg;base64,' + d)
          },
          fail: () => uni.showToast({ title: '读取图片失败', icon: 'none' }),
        })
      })
    },
  })
}
function removeImage(i: number) {
  images.value.splice(i, 1)
}

async function send(text?: string) {
  const content = (text ?? input.value).trim()
  const imgs = [...images.value]
  if ((!content && !imgs.length) || sending.value) return
  if (!currentId.value) {
    const s = await api.createChatSession((content || '图片提问').slice(0, 20), apiModelKey(selectedModelKey.value))
    currentId.value = s.id
  }
  input.value = ''
  images.value = []
  streamText.value = ''
  streamError.value = ''
  sending.value = true
  toolStatus.value = '正在组织回答…'
  messages.value.push({ id: -Date.now(), role: 'user', content: content || '[图片]' })
  await nextTick()
  scrollTop.value = 999999
  const sid = currentId.value
  await new Promise<void>((resolve) => {
    let settled = false
    const done = () => { if (!settled) { settled = true; resolve() } }
    abortTask = chatStream(
      sid,
      { content: content || '请描述这张图片的内容', reasoning_level: reasoningLevel.value, images: imgs },
      (delta) => {
        streamText.value += delta
        toolStatus.value = ''
        scrollTop.value = 999999
      },
      (msg) => {
        streamError.value = msg
        toolStatus.value = ''
      },
      done,
    )
    setTimeout(done, 180000)
  })
  sending.value = false
  abortTask = null
  if (streamText.value.trim()) {
    messages.value.push({ id: Date.now(), role: 'assistant', content: streamText.value.trim() })
    streamText.value = ''
  }
  await loadMessages()
  await loadSessions(true)
  await nextTick()
  scrollTop.value = 999999
}
function stop() {
  abortTask?.abort()
  abortTask = null
  sending.value = false
  toolStatus.value = ''
  if (streamText.value.trim()) {
    messages.value.push({ id: Date.now(), role: 'assistant', content: streamText.value.trim() })
    streamText.value = ''
  }
}
async function retryMsg(m: ChatMessage) {
  if (sending.value) return
  const idx = messages.value.findIndex((x) => x.id === m.id)
  let lastUser = ''
  for (let i = idx - 1; i >= 0; i--) {
    if (messages.value[i].role === 'user') { lastUser = messages.value[i].content; break }
  }
  if (!lastUser) return
  messages.value = messages.value.slice(0, idx)
  await send(lastUser)
}

onLoad(() => { loadModels() })
onShow(async () => {
  if (!sending.value) await loadSessions(true)
})
</script>

<template>
  <view class="chat-page" :class="themeClass">
    <!-- 顶栏：左图标展开抽屉，右图标搜索 / 新对话 -->
    <view class="bar">
      <view class="icon-btn" @click="sessionsCollapsed = !sessionsCollapsed">
        <image src="/static/icons/sidebar.png" mode="aspectFit" />
      </view>
      <text class="bar-title">AI 助手</text>
      <view class="bar-right">
        <view class="icon-btn" @click="toggleSearch"><image src="/static/icons/search.png" mode="aspectFit" /></view>
        <view class="icon-btn" @click="newSession"><image src="/static/icons/newchat.png" mode="aspectFit" /></view>
      </view>
    </view>

    <view v-if="!sessionsCollapsed" class="drawer-mask" @click="sessionsCollapsed = true"></view>

    <!-- 左侧抽屉：历史对话默认收起 -->
    <view v-if="!sessionsCollapsed" class="drawer" @click.stop>
      <view class="drawer-top">
        <text class="brand">知页</text>
        <view class="bar-right">
          <view class="icon-btn" @click="toggleSearch"><image src="/static/icons/search.png" mode="aspectFit" /></view>
          <view class="icon-btn" @click="sessionsCollapsed = true"><image src="/static/icons/sidebar.png" mode="aspectFit" /></view>
        </view>
      </view>

      <view v-if="searchOpen" class="search-bar">
        <image class="search-ico" src="/static/icons/search.png" mode="aspectFit" />
        <input v-model="searchQuery" placeholder="搜索历史对话" placeholder-class="ph" />
        <text v-if="searchQuery" class="clear" @click="searchQuery = ''">×</text>
      </view>

      <view class="new-chat" @click="newSession">
        <image src="/static/icons/newchat.png" mode="aspectFit" />
        <text>开启新对话</text>
      </view>

      <view class="sessions-head">
        <text>历史对话</text>
        <view class="icon-btn small" :class="{ on: multiSelect }" @click="multiSelect ? exitMultiSelect() : enterMultiSelect()">
          <image src="/static/icons/multi.png" mode="aspectFit" />
        </view>
      </view>

      <view v-if="multiSelect" class="batch-bar">
        <text @click="toggleSelectAll">全选</text>
        <text @click="batchAction('pin')">置顶</text>
        <text @click="batchAction('unpin')">取消置顶</text>
        <text class="danger" @click="batchAction('delete')">删除</text>
      </view>

      <scroll-view scroll-y class="sess-scroll">
        <view v-for="g in sessionGroups" :key="g.label" class="sess-group">
          <view class="group-label">{{ g.label }}</view>
          <view v-for="s in g.items" :key="s.id">
            <view class="sess" :class="{ active: s.id === currentId }">
              <text v-if="multiSelect" class="check" :class="{ on: selectedIds.indexOf(s.id) >= 0 }" @click="selectSession(s.id)">{{ selectedIds.indexOf(s.id) >= 0 ? '✓' : '' }}</text>
              <text class="sess-title" @click="selectSession(s.id)">{{ s.is_pinned ? '已置顶 · ' : '' }}{{ s.title }}</text>
              <text v-if="!multiSelect" class="sess-more" @click="sessionMenuId = sessionMenuId === s.id ? null : s.id">···</text>
            </view>
            <view v-if="sessionMenuId === s.id && !multiSelect" class="sess-menu">
              <text @click="rename(s)">重命名</text>
              <text @click="togglePin(s)">{{ s.is_pinned ? '取消置顶' : '置顶' }}</text>
              <text @click="enterMultiSelect">多选</text>
              <text class="danger" @click="remove(s)">删除</text>
            </view>
          </view>
        </view>
        <view v-if="!sessions.length" class="sess-empty">还没有会话，点「开启新对话」开始</view>
      </scroll-view>
    </view>

    <scroll-view scroll-y class="msg-list" :scroll-top="scrollTop" :scroll-with-animation="true">
      <view v-if="messages.length === 0 && !sending" class="welcome">
        <image class="welcome-logo" src="/static/logo.png" mode="aspectFit" />
        <view class="welcome-title">{{ greeting }}，今天想聊些什么？</view>
        <view class="welcome-sub">可以和我说说你的学习目标、今天的计划，或者随便问点什么</view>
        <view class="starters">
          <text v-for="(s, i) in starters" :key="i" class="starter" @click="send(s)">{{ s }}</text>
        </view>
      </view>

      <view v-for="m in messages" :key="m.id" class="msg" :class="m.role === 'user' ? 'user' : 'ai'">
        <view class="bubble-wrap">
          <view class="bubble">
            <view v-if="m.role === 'assistant'"><view v-for="(b, bi) in blocks(renderMd(m.content))" :key="bi" :style="b.style"><template v-for="(p, pi) in b.parts" :key="pi"><text v-if="p.tag === 'text'" :style="p.style">{{ p.text }}</text><view v-else class="rv-br"></view></template></view></view>
            <text v-else>{{ m.content }}</text>
          </view>
          <view v-if="m.id > 0" class="msg-tools">
            <text class="copy" @click="copyText(m.content)">复制</text>
            <text v-if="m.role === 'assistant'" class="copy" @click="retryMsg(m)">重新生成</text>
            <text v-if="m.role === 'assistant' && m.mode === 'unconfigured'" class="mode-tag">未配置</text>
            <text v-if="m.role === 'assistant'" class="foot">思考强度 · {{ levelLabel }}</text>
          </view>
        </view>
      </view>

      <view v-if="sending" class="msg ai">
        <view class="bubble-wrap">
          <view class="bubble">
            <template v-if="streamText">
              <view ><view v-for="(b, bi) in blocks(renderMd(streamText))" :key="bi" :style="b.style"><template v-for="(p, pi) in b.parts" :key="pi"><text v-if="p.tag === 'text'" :style="p.style">{{ p.text }}</text><view v-else class="rv-br"></view></template></view></view><text class="cursor">▌</text>
            </template>
            <AiLoading v-else :detail="toolStatus || 'AI 正在思考，请稍后'" compact />
          </view>
          <text class="copy" @click="stop">停止生成</text>
        </view>
      </view>
      <view v-if="streamError" class="err">{{ streamError }}</view>
    </scroll-view>

    <!-- 输入区：模型选择与思考强度放在这里 -->
    <view class="composer">
      <view class="composer-opts">
        <picker :range="modelIndexes" :value="modelIdx" @change="onModelChange">
          <text class="opt-chip">模型：{{ modelIndexes[modelIdx] || '跟随默认' }} ▾</text>
        </picker>
        <picker :range="['低', '中', '高']" :value="['low','medium','high'].indexOf(reasoningLevel)" @change="(e:any) => reasoningLevel = ['low','medium','high'][Number(e.detail.value)]">
          <text class="opt-chip">思考强度 · {{ levelLabel }} ▾</text>
        </picker>
      </view>
      <view v-if="images.length" class="img-row">
        <view v-for="(im, i) in images" :key="i" class="img-item">
          <image :src="im" mode="aspectFill" />
          <text class="img-del" @click="removeImage(i)">×</text>
        </view>
      </view>
      <view class="composer-row">
        <view class="img-btn" @click="chooseImages"><image src="/static/icons/image.png" mode="aspectFit" /></view>
        <textarea v-model="input" class="input" placeholder="给 AI 助手发消息…" placeholder-class="ph" :auto-height="true" :maxlength="4000" />
        <button v-if="sending" class="stop" @click="stop">停止</button>
        <button v-else class="send" :disabled="!input.trim() && !images.length" @click="send()">发送</button>
      </view>
    </view>
  </view>
</template>

<style scoped>
.chat-page { height: 100vh; overflow: hidden; display: flex; flex-direction: column; background: var(--bg); }
.bar { flex: none; height: 96rpx; display: flex; justify-content: space-between; align-items: center; padding: 0 20rpx; background: var(--paper); border-bottom: 1rpx solid var(--line); }
.bar-title { font-size: 29rpx; font-weight: 700; color: var(--ink); }
.bar-right { display: flex; gap: 8rpx; }
.icon-btn { width: 64rpx; height: 64rpx; border-radius: 14rpx; display: flex; align-items: center; justify-content: center; }
.icon-btn.small { width: 52rpx; height: 52rpx; }
.icon-btn.on { background: var(--soft); }
.icon-btn image { width: 38rpx; height: 38rpx; }
.icon-btn.small image { width: 32rpx; height: 32rpx; }
.drawer-mask { position: fixed; left: 0; right: 0; top: 0; bottom: 0; background: rgba(61,52,40,0.45); z-index: 90; }
.drawer { position: fixed; left: 0; top: 0; bottom: 0; width: 78%; max-width: 620rpx; background: var(--paper); z-index: 100; padding: 40rpx 24rpx 30rpx; display: flex; flex-direction: column; }
.drawer-top { display: flex; justify-content: space-between; align-items: center; padding-bottom: 16rpx; }
.brand { font-size: 30rpx; font-weight: 700; color: var(--ink); }
.search-bar { display: flex; align-items: center; gap: 12rpx; padding: 12rpx 16rpx; background: var(--bg); border: 1rpx solid var(--line); border-radius: 12rpx; margin-bottom: 14rpx; }
.search-ico { width: 30rpx; height: 30rpx; }
.search-bar input { flex: 1; font-size: 24rpx; }
.clear { font-size: 28rpx; color: var(--t3); }
.new-chat { display: flex; align-items: center; gap: 12rpx; padding: 16rpx 18rpx; background: var(--soft); border-radius: 14rpx; font-size: 25rpx; color: var(--accent); font-weight: 600; margin-bottom: 18rpx; }
.new-chat image { width: 32rpx; height: 32rpx; }
.sessions-head { display: flex; justify-content: space-between; align-items: center; font-size: 22rpx; color: var(--t3); padding-bottom: 8rpx; }
.batch-bar { display: flex; gap: 24rpx; padding: 12rpx 14rpx; background: var(--soft); border-radius: 10rpx; margin-bottom: 10rpx; font-size: 22rpx; color: var(--accent); }
.batch-bar .danger { color: var(--danger); }
.sess-scroll { height: calc(100vh - 420rpx); }
.group-label { font-size: 20rpx; color: var(--t3); padding: 14rpx 0 6rpx; }
.sess { display: flex; align-items: center; gap: 12rpx; padding: 16rpx 10rpx; border-bottom: 1rpx solid var(--line-faint); }
.sess.active { background: var(--soft); border-radius: 10rpx; }
.check { width: 32rpx; height: 32rpx; line-height: 30rpx; text-align: center; border: 1rpx solid var(--accent-7); border-radius: 8rpx; color: var(--accent); }
.check.on { background: var(--accent); color: var(--paper); }
.sess-title { flex: 1; font-size: 24rpx; color: var(--ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sess-more { font-size: 26rpx; color: var(--t3); padding: 0 8rpx; }
.sess-menu { display: flex; gap: 24rpx; padding: 14rpx 16rpx; background: var(--bg); border-radius: 10rpx; margin: 8rpx 0; font-size: 22rpx; color: var(--accent); }
.sess-menu .danger { color: var(--danger); }
.sess-empty { padding: 20rpx 0; font-size: 22rpx; color: var(--t3); }
.msg-list { flex: none; height: calc(100vh - 380rpx); padding: 24rpx 20rpx; }
.welcome { text-align: center; padding: 60rpx 20rpx 30rpx; }
.welcome-logo { width: 130rpx; height: 130rpx; margin: 0 auto 20rpx; display: block; }
.welcome-title { font-size: 34rpx; font-weight: 700; color: var(--ink); }
.welcome-sub { margin-top: 8rpx; font-size: 23rpx; color: var(--t3); }
.starters { margin-top: 30rpx; display: flex; flex-direction: column; gap: 12rpx; align-items: center; }
.starter { padding: 12rpx 24rpx; background: var(--paper); border: 1rpx solid var(--line); border-radius: 16rpx; font-size: 22rpx; color: var(--accent); }
.msg { display: flex; margin-bottom: 24rpx; }
.msg.user { justify-content: flex-end; }
.msg.ai { justify-content: flex-start; }
.bubble-wrap { max-width: 90%; display: flex; flex-direction: column; gap: 6rpx; }
.msg.user .bubble-wrap { align-items: flex-end; }
.bubble { padding: 20rpx 24rpx; border-radius: 18rpx; font-size: 25rpx; line-height: 1.8; white-space: pre-wrap; word-break: break-all; }
.msg.user .bubble { background: var(--accent); color: var(--paper); border-bottom-right-radius: 4rpx; }
.msg.ai .bubble { background: var(--paper); color: var(--ink); border: 1rpx solid var(--line); border-bottom-left-radius: 4rpx; }
.loading-bubble { min-width: 400rpx; }
.msg-tools { display: flex; align-items: center; gap: 20rpx; flex-wrap: wrap; }
.copy { font-size: 20rpx; color: var(--t3); }
.mode-tag { font-size: 19rpx; color: var(--danger); background: var(--danger-soft); padding: 2rpx 10rpx; border-radius: 8rpx; }
.foot { font-size: 19rpx; color: var(--placeholder); }
.err { margin: 10rpx 20rpx; padding: 16rpx 20rpx; background: var(--danger-soft); color: var(--danger); border-radius: 12rpx; font-size: 23rpx; }
.composer { flex: none; background: var(--paper); border-top: 1rpx solid var(--line); padding: 12rpx 20rpx 24rpx; }
.composer-opts { display: flex; justify-content: space-between; gap: 12rpx; margin-bottom: 12rpx; }
.opt-chip { display: inline-block; max-width: 330rpx; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 21rpx; color: var(--accent); background: var(--soft); padding: 8rpx 14rpx; border-radius: 10rpx; }
.img-row { display: flex; flex-wrap: wrap; gap: 12rpx; margin-bottom: 12rpx; }
.img-item { position: relative; width: 108rpx; height: 108rpx; border-radius: 12rpx; overflow: visible; }
.img-item image { width: 100%; height: 100%; border-radius: 12rpx; }
.img-del { position: absolute; right: -8rpx; top: -12rpx; width: 36rpx; height: 36rpx; line-height: 32rpx; text-align: center; border-radius: 50%; background: var(--danger); color: var(--paper); font-size: 24rpx; }
.img-btn { width: 68rpx; height: 68rpx; display: flex; align-items: center; justify-content: center; background: var(--soft); border-radius: 14rpx; flex-shrink: 0; }
.img-btn image { width: 38rpx; height: 38rpx; }
.cursor { color: var(--accent); font-size: 26rpx; }
.composer-row { display: flex; align-items: flex-end; gap: 14rpx; }
.input { flex: 1; min-height: 76rpx; max-height: 240rpx; padding: 16rpx 20rpx; background: var(--bg); border: 1rpx solid var(--line); border-radius: 16rpx; font-size: 26rpx; }
.ph { color: var(--placeholder); }
.send, .stop { width: 126rpx; height: 76rpx; line-height: 76rpx; background: var(--accent); color: var(--paper); border-radius: 16rpx; font-size: 27rpx; }
.stop { background: var(--danger); }
.send[disabled] { opacity: 0.5; }
</style>

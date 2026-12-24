<script setup lang="ts">
import { useThemePage } from '../../utils/theme'
import ThemePicker from '../../components/ThemePicker.vue'
import { flattenHtml } from '../../utils/htmlParser'
import { computed, ref } from 'vue'
import { onHide, onLoad, onPullDownRefresh, onShow, onUnload } from '@dcloudio/uni-app'
import { get, post } from '../../utils/request'
import { getUser, isAdmin, isLoggedIn, logout } from '../../utils/auth'
import { buildMonthCells, formatMinutes, shiftMonth, todayKey, weekdayCn } from '../../utils/date'
import { renderMd } from '../../utils/markdown'
const { themeClass } = useThemePage()
const blocks = (s: string) => flattenHtml(s)

interface Goal {
  id: number
  title: string
  description?: string | null
}
interface Task {
  id: number
  goal_id: number
  day_index: number
  task_date: string | null
  title: string
  content?: string | null
  acceptance?: string | null
  est_minutes: number
  status: string
}
interface Stats {
  total_tasks: number
  done_tasks: number
  percent: number
  streak: number
  today_done: number
  today_total: number
  today_study_seconds: number
  week_study_seconds: number
}
interface CheckinRow {
  checkin_at: string
  task_id: number
  task_title?: string | null
}
interface Advice {
  ok: boolean
  headline: string
  actions: string[]
  note: string
  fingerprint: string
  message?: string
}

const loading = ref(false)
const user = getUser()
const busyTaskId = ref<number | null>(null)
const tasks = ref<Task[]>([])
const goals = ref<Goal[]>([])
const stats = ref<Stats | null>(null)
const checkins = ref<CheckinRow[]>([])

const now = new Date()
const calYear = ref(now.getFullYear())
const calMonth = ref(now.getMonth() + 1)
const cells = computed(() => buildMonthCells(calYear.value, calMonth.value))
const checkedDates = computed(() => checkins.value.map((c) => String(c.checkin_at || '').slice(0, 10)))

const today = todayKey()
const todayText = computed(() => {
  const d = new Date()
  return d.getFullYear() + ' 年 ' + (d.getMonth() + 1) + ' 月 ' + d.getDate() + ' 日 星期' + weekdayCn(d)
})

const goalTitleMap = computed(() => {
  const m = new Map<number, string>()
  goals.value.forEach((g) => m.set(g.id, g.title))
  return m
})

function goalTotal(gid: number) { return tasks.value.filter((t) => t.goal_id === gid).length }
function goalDone(gid: number) { return tasks.value.filter((t) => t.goal_id === gid && t.status === 'done').length }
function goalPercent(gid: number) {
  const total = goalTotal(gid)
  return total ? Math.round(goalDone(gid) / total * 100) : 0
}

/** 按学习顺序推进：每个目标取第一个未完成的任务，不跳过天数 */
const todayTasks = computed<Task[]>(() => {
  const byGoal = new Map<number, Task[]>()
  tasks.value.forEach((t) => {
    const arr = byGoal.get(t.goal_id) || []
    arr.push(t)
    byGoal.set(t.goal_id, arr)
  })
  const out: Task[] = []
  byGoal.forEach((arr) => {
    const sorted = arr.slice().sort((a, b) => a.day_index - b.day_index || a.id - b.id)
    const next = sorted.find((t) => t.status === 'pending')
    if (next) out.push(next)
  })
  return out
})

const behindTasks = computed(() =>
  tasks.value.filter((t) => t.status === 'pending' && t.task_date && t.task_date < today)
    .sort((a, b) => String(a.task_date).localeCompare(String(b.task_date)) || a.day_index - b.day_index)
)

/** 本地规则建议：AI 不可用或加载失败时兜底 */
const ruleSuggestions = computed<string[]>(() => {
  const out: string[] = []
  if (todayTasks.value.length === 0) {
    return ['今天没有排到任务。先去「我的目标」建一个目标并排一份按天计划。']
  }
  if (behindTasks.value.length) {
    const first = behindTasks.value[0]
    out.push('按天数顺序先补「' + (goalTitleMap.value.get(first.goal_id) || '') + '」第 ' + first.day_index + ' 天《' + first.title + '》，不要跳过直接做后面的。')
  }
  const next = todayTasks.value[0]
  out.push('今天先从《' + next.title + '》开始，预计 ' + (next.est_minutes || 60) + ' 分钟，做完点打卡。')
  if (next.content) out.push('这项的内容：' + next.content)
  if (next.acceptance) out.push('验收标准：' + next.acceptance)
  return out
})

// ---------- AI 学习建议（指纹缓存，数据一变立刻重算） ----------
const aiAdvice = ref<Advice | null>(null)
const aiAdviceLoading = ref(false)
const ADVICE_CACHE_KEY = 'studyleaf_daily_advice_'

function adviceCacheKey() {
  return ADVICE_CACHE_KEY + String(getUser()?.id || 0)
}
function readAdviceCache(fp: string): Advice | null {
  try {
    const raw = String(uni.getStorageSync(adviceCacheKey()) || '')
    if (!raw) return null
    const d = JSON.parse(raw) as Advice
    return d && d.ok && d.fingerprint && d.fingerprint === fp ? d : null
  } catch {
    return null
  }
}
function writeAdviceCache(d: Advice) {
  try {
    uni.setStorageSync(adviceCacheKey(), JSON.stringify(d))
  } catch {
    /* 忽略 */
  }
}
function clearAdviceCache() {
  uni.removeStorageSync(adviceCacheKey())
}

const displaySuggestions = computed<string[]>(() => {
  if (aiAdvice.value?.ok && aiAdvice.value.actions.length) return aiAdvice.value.actions
  return ruleSuggestions.value
})

async function loadDailyAdvice() {
  // 已有建议内容时，轮询只静默校验指纹，绝不切回 loading 占位（否则页面会隔几秒跳一下）
  const hasShown = !!aiAdvice.value
  if (!hasShown) aiAdviceLoading.value = true
  try {
    const fpRes = await get<{ fingerprint: string }>('/api/stats/daily-advice/fingerprint')
    const cached = readAdviceCache(fpRes.fingerprint)
    if (cached) {
      if (JSON.stringify(aiAdvice.value) !== JSON.stringify(cached)) aiAdvice.value = cached
      return
    }
    const res = await post<Advice>('/api/stats/daily-advice')
    if (res.ok && res.fingerprint) writeAdviceCache(res)
    else clearAdviceCache()
    aiAdvice.value = res
  } catch {
    clearAdviceCache()
    if (!hasShown) aiAdvice.value = null
  } finally {
    aiAdviceLoading.value = false
  }
}

function confirmLogout() {
  uni.showModal({
    title: '退出登录',
    content: '确定要退出当前账号吗？',
    success: (res) => {
      if (res.confirm) logout()
    },
  })
}

// ---------- 数据加载 ----------
async function reloadAll(silent = false) {
  if (!silent) loading.value = true
  try {
    const start = calYear.value + '-' + String(calMonth.value).padStart(2, '0') + '-01'
    const lastDay = new Date(calYear.value, calMonth.value, 0).getDate()
    const end = calYear.value + '-' + String(calMonth.value).padStart(2, '0') + '-' + String(lastDay).padStart(2, '0')
    const [t, g, s, c] = await Promise.all([
      get<Task[]>('/api/tasks').catch(() => [] as Task[]),
      get<Goal[]>('/api/goals').catch(() => [] as Goal[]),
      get<Stats>('/api/stats/overview').catch(() => null),
      get<CheckinRow[]>('/api/checkins', { start, end, limit: 500 }).catch(() => [] as CheckinRow[]),
    ])
    // 数据没变就不重新赋值，避免每轮静默同步整页重渲染
    const sameJson = (a: any, b: any) => JSON.stringify(a) === JSON.stringify(b)
    if (!sameJson(tasks.value, t)) tasks.value = t
    if (!sameJson(goals.value, g)) goals.value = g
    if (!sameJson(stats.value, s)) stats.value = s
    if (!sameJson(checkins.value, c)) checkins.value = c
  } finally {
    if (!silent) loading.value = false
  }
  loadDailyAdvice()
}

function prevMonth() {
  const r = shiftMonth(calYear.value, calMonth.value, -1)
  calYear.value = r.year
  calMonth.value = r.month
  reloadAll(true)
}
function nextMonth() {
  const r = shiftMonth(calYear.value, calMonth.value, 1)
  calYear.value = r.year
  calMonth.value = r.month
  reloadAll(true)
}
function backToday() {
  const d = new Date()
  calYear.value = d.getFullYear()
  calMonth.value = d.getMonth() + 1
  reloadAll(true)
}

async function doCheckin(task: Task) {
  if (busyTaskId.value !== null) return
  busyTaskId.value = task.id
  try {
    await post('/api/checkins', { task_id: task.id })
    uni.showToast({ title: '打卡成功', icon: 'success' })
    await reloadAll(true)
  } catch (e: any) {
    uni.showToast({ title: e?.message || '打卡失败', icon: 'none' })
  } finally {
    busyTaskId.value = null
  }
}

let syncTimer: ReturnType<typeof setInterval> | null = null
// 首页每次显示都无条件重拉后端最新状态；停留期间每 10 秒静默同步一次学习计时等数据
function startSync() {
  stopSync()
  syncTimer = setInterval(() => {
    if (isLoggedIn() && !isAdmin()) reloadAll(true)
  }, 10000)
}
function stopSync() {
  if (syncTimer) { clearInterval(syncTimer); syncTimer = null }
}
onLoad(() => {
  if (!isLoggedIn()) {
    setTimeout(() => uni.reLaunch({ url: '/pages/login/index' }), 50)
    return
  }
  if (isAdmin()) {
    setTimeout(() => uni.reLaunch({ url: '/pages/admin/index' }), 50)
    return
  }
  reloadAll()
})
onShow(() => {
  if (isAdmin() || !isLoggedIn()) return
  reloadAll(true)
  startSync()
})
onHide(stopSync)
onUnload(stopSync)
onPullDownRefresh(async () => {
  await reloadAll(true)
  uni.stopPullDownRefresh()
})
</script>

<template>
  <scroll-view scroll-y class="page-scroll" :class="themeClass">
  <view class="page">
    <view class="top">
      <view>
        <view class="top-title">知页 StudyLeaf</view>
        <view class="top-date">{{ todayText }}</view>
      </view>
    </view>

    <view class="user-bar">
      <text class="user-name">用户 {{ user?.username }}</text>
      <text class="user-logout" @click="confirmLogout">退出登录</text>
    </view>

    <view class="theme-row">
      <text class="theme-label">外观</text>
      <ThemePicker />
    </view>

    <view class="stat-row">
      <view class="stat-item">
        <text class="stat-num">{{ stats ? stats.percent : 0 }}%</text>
        <text class="stat-lbl">总体完成</text>
      </view>
      <view class="stat-item">
        <text class="stat-num">{{ stats ? stats.streak : 0 }}</text>
        <text class="stat-lbl">连续打卡</text>
      </view>
      <view class="stat-item">
        <text class="stat-num">{{ stats ? formatMinutes(stats.today_study_seconds) : '0 分钟' }}</text>
        <text class="stat-lbl">今日实际学习</text>
      </view>
    </view>

    <view class="card cal-card">
      <view class="cal-head">
        <text class="cal-month" @click="backToday">{{ calYear }} 年 {{ calMonth }} 月</text>
        <view class="cal-nav">
          <text class="nav-btn" @click="prevMonth">上个月</text>
          <text class="nav-btn" @click="backToday">今天</text>
          <text class="nav-btn" @click="nextMonth">下个月</text>
        </view>
      </view>
      <view class="week-row">
        <text v-for="w in ['一','二','三','四','五','六','日']" :key="w" class="week-cell">{{ w }}</text>
      </view>
      <view class="day-grid">
        <view
          v-for="c in cells"
          :key="c.key"
          class="day-cell"
          :class="{
            other: !c.inMonth,
            today: c.isToday,
            checked: checkedDates.indexOf(c.key) >= 0,
          }"
        >
          <text class="day-num">{{ c.day }}</text>
          <view v-if="checkedDates.indexOf(c.key) >= 0" class="day-mark done">已打卡</view>
          <view v-else-if="c.isToday" class="day-mark todo">未打卡</view>
        </view>
      </view>
    </view>

    <view class="card">
      <view class="card-title">
        <text>今日任务</text>
        <text class="card-sub">{{ todayTasks.length ? '还剩 ' + todayTasks.length + ' 项' : '全部完成' }}</text>
      </view>
      <view v-if="todayTasks.length === 0" class="empty">今天没有待完成的任务</view>
      <view v-for="t in todayTasks" :key="t.id" class="task-item">
        <view class="task-top">
          <text class="task-title">{{ t.title }}</text>
          <text class="task-min">{{ t.est_minutes }} 分钟</text>
        </view>
        <view class="task-meta">
          <text class="tag">{{ goalTitleMap.get(t.goal_id) || '目标' }}</text>
          <text class="tag">第 {{ t.day_index }} 天</text>
        </view>
        <view v-if="t.content" class="task-content">{{ t.content }}</view>
        <view v-if="t.acceptance" class="task-accept">验收：{{ t.acceptance }}</view>
        <button class="check-btn" :disabled="busyTaskId !== null" @click="doCheckin(t)">
          {{ busyTaskId === t.id ? '打卡中…' : '完成并打卡' }}
        </button>
      </view>
    </view>

    <view class="card">
      <view class="card-title"><text>功能导航</text></view>
      <view class="nav-grid">
        <view class="nav-item" @click="uni.navigateTo({ url: '/pages/goals/index' })"><text>学习目标</text></view>
        <view class="nav-item" @click="uni.navigateTo({ url: '/pages/materials/index' })"><text>学习资料</text></view>
        <view class="nav-item" @click="uni.switchTab({ url: '/pages/plans/index' })"><text>学习计划</text></view>
        <view class="nav-item" @click="uni.switchTab({ url: '/pages/checkins/index' })"><text>每日任务打卡</text></view>
        <view class="nav-item" @click="uni.switchTab({ url: '/pages/learn/index' })"><text>学习中心</text></view>
        <view class="nav-item" @click="uni.navigateTo({ url: '/pages/reviews/index' })"><text>AI阶段复盘</text></view>
        <view class="nav-item" @click="uni.switchTab({ url: '/pages/chat/index' })"><text>AI 助手</text></view>
        <view class="nav-item" @click="uni.navigateTo({ url: '/pages/models/index' })"><text>AI模型配置</text></view>
        <view class="nav-item" @click="uni.navigateTo({ url: '/pages/logs/index' })"><text>AI调用日志</text></view>
        <view v-if="user?.role === 'admin'" class="nav-item" @click="uni.navigateTo({ url: '/pages/admin/index' })"><text>管理后台</text></view>
      </view>
    </view>

    <view v-if="goals.length" class="card">
      <view class="card-title">
        <text>目标进度</text>
        <text class="card-sub" @click="uni.navigateTo({ url: '/pages/goals/index' })">管理 ›</text>
      </view>
      <view v-for="g in goals" :key="g.id" class="gp-item">
        <view class="gp-top"><text class="gp-title">{{ g.title }}</text><text class="gp-num">{{ goalDone(g.id) }} / {{ goalTotal(g.id) }}</text></view>
        <view class="gp-bar"><view class="gp-fill" :style="{ width: goalPercent(g.id) + '%' }"></view></view>
      </view>
    </view>

    <view class="card ai-card">
      <view class="card-title">
        <text>AI 学习建议</text>
        <text class="card-sub">基于今天的情况</text>
      </view>
      <view v-if="aiAdviceLoading" class="ai-loading">
        <view class="spinner"></view>
        <view class="ai-loading-text">
          <text class="ai-loading-title">正在加载中，请稍后</text>
          <text class="ai-loading-detail">AI 正在分析今天的学习情况</text>
        </view>
      </view>
      <template v-else>
        <view v-if="aiAdvice?.ok && aiAdvice.headline" class="ai-headline"><view v-for="(b, bi) in blocks(renderMd(aiAdvice.headline))" :key="bi" :style="b.style"><template v-for="(p, pi) in b.parts" :key="pi"><text v-if="p.tag === 'text'" :style="p.style">{{ p.text }}</text><view v-else class="rv-br"></view></template></view></view>
        <view v-for="(s, i) in displaySuggestions" :key="i" class="ai-item">
          <view class="ai-text"><view v-for="(b, bi) in blocks(renderMd(s))" :key="bi" :style="b.style"><template v-for="(p, pi) in b.parts" :key="pi"><text v-if="p.tag === 'text'" :style="p.style">{{ p.text }}</text><view v-else class="rv-br"></view></template></view></view>
        </view>
        <view v-if="aiAdvice?.ok && aiAdvice.note && aiAdvice.note !== '无'" class="ai-note">
          <text>提醒：</text>
          <view ><view v-for="(b, bi) in blocks(renderMd(aiAdvice.note))" :key="bi" :style="b.style"><template v-for="(p, pi) in b.parts" :key="pi"><text v-if="p.tag === 'text'" :style="p.style">{{ p.text }}</text><view v-else class="rv-br"></view></template></view></view>
        </view>
      </template>
    </view>

  </view>
  </scroll-view>
</template>

<style scoped>
.page-scroll { height: 100vh; }
.page { min-height: 100vh; padding: 28rpx 24rpx 60rpx; }
.top { display: flex; justify-content: space-between; align-items: center; padding: 8rpx 8rpx 16rpx; }
.theme-row { display: flex; align-items: center; gap: 16rpx; margin: -8rpx 4rpx 20rpx; }
.theme-label { font-size: 22rpx; color: var(--t3); }
.user-bar { display: flex; align-items: center; justify-content: space-between; background: var(--paper); border: 1rpx solid var(--line); border-radius: 18rpx; padding: 16rpx 22rpx; margin-bottom: 20rpx; }
.user-name { font-size: 27rpx; font-weight: 600; color: var(--ink); }
.user-logout { font-size: 23rpx; color: var(--danger); padding: 10rpx 18rpx; border: 1rpx solid var(--danger-line); border-radius: 12rpx; }
.top-title { font-size: 40rpx; font-weight: 700; color: var(--ink); }
.top-date { font-size: 24rpx; color: var(--t2); margin-top: 6rpx; }
.icon-btn {
  padding: 10rpx 22rpx;
  border: 1rpx solid var(--line);
  border-radius: 14rpx;
  background: var(--paper);
  color: var(--accent);
  font-size: 24rpx;
}
.nav-grid { display: flex; flex-wrap: wrap; gap: 12rpx; }
.nav-item { width: calc(33.33% - 8rpx); padding: 18rpx 8rpx; text-align: center; background: var(--bg); border: 1rpx solid var(--line); border-radius: 14rpx; font-size: 23rpx; color: var(--ink); }
.gp-item { margin-top: 14rpx; }
.gp-top { display: flex; justify-content: space-between; font-size: 24rpx; color: var(--ink); }
.gp-num { font-size: 22rpx; color: var(--t3); }
.gp-bar { margin-top: 8rpx; height: 8rpx; background: var(--line-soft); border-radius: 6rpx; overflow: hidden; }
.gp-fill { height: 100%; background: var(--accent); }
.stat-row { display: flex; gap: 14rpx; margin-bottom: 24rpx; }
.stat-item {
  flex: 1;
  background: var(--paper);
  border: 1rpx solid var(--line);
  border-radius: 20rpx;
  padding: 20rpx 16rpx;
  display: flex;
  flex-direction: column;
  align-items: center;
}
.stat-num { font-size: 32rpx; font-weight: 700; color: var(--ink); }
.stat-lbl { font-size: 22rpx; color: var(--t3); margin-top: 6rpx; }
.card {
  background: var(--paper);
  border: 1rpx solid var(--line);
  border-radius: 22rpx;
  padding: 28rpx 24rpx;
  margin-bottom: 24rpx;
}
.card-title {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 30rpx;
  font-weight: 600;
  color: var(--ink);
  margin-bottom: 20rpx;
}
.card-sub { font-size: 22rpx; font-weight: 400; color: var(--t3); }
.empty { font-size: 26rpx; color: var(--t3); padding: 20rpx 0; }
.cal-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20rpx; }
.cal-month { font-size: 30rpx; font-weight: 600; color: var(--ink); }
.cal-nav { display: flex; gap: 12rpx; }
.nav-btn { font-size: 22rpx; color: var(--accent); }
.week-row { display: flex; }
.week-cell { flex: 1; text-align: center; font-size: 22rpx; color: var(--t3); padding-bottom: 12rpx; }
.day-grid { display: flex; flex-wrap: wrap; }
.day-cell {
  width: 14.285%;
  min-height: 96rpx;
  padding: 8rpx 2rpx;
  display: flex;
  flex-direction: column;
  align-items: center;
  border: 1rpx solid var(--line-faint);
  border-radius: 10rpx;
  margin-bottom: 6rpx;
}
.day-cell.other { opacity: 0.35; }
.day-cell.today { border: 2rpx solid var(--accent); background: var(--soft); }
.day-cell.checked { background: var(--done-wash); border-color: var(--done-line); }
.day-num { font-size: 28rpx; color: var(--ink); }
.day-mark { font-size: 18rpx; margin-top: 4rpx; }
.day-mark.done { color: var(--dot-done); }
.day-mark.todo { color: var(--dot-todo); }
.task-item { padding: 20rpx 0; border-top: 1rpx solid var(--line-faint); }
.task-top { display: flex; justify-content: space-between; gap: 12rpx; }
.task-title { flex: 1; font-size: 28rpx; font-weight: 600; color: var(--ink); }
.task-min { font-size: 22rpx; color: var(--t3); }
.task-meta { display: flex; gap: 10rpx; margin-top: 10rpx; }
.tag { font-size: 20rpx; color: var(--accent); background: var(--soft); padding: 4rpx 12rpx; border-radius: 8rpx; }
.task-content { margin-top: 12rpx; font-size: 24rpx; color: var(--t2); line-height: 1.6; }
.task-accept { margin-top: 8rpx; font-size: 22rpx; color: var(--t3); line-height: 1.5; }
.check-btn {
  margin-top: 16rpx;
  width: 100%;
  height: 68rpx;
  line-height: 68rpx;
  background: var(--accent);
  color: var(--paper);
  border-radius: 14rpx;
  font-size: 26rpx;
}
.check-btn[disabled] { opacity: 0.7; }
.ai-headline { font-size: 28rpx; font-weight: 600; color: var(--ink); margin-bottom: 16rpx; line-height: 1.5; }
.ai-item { display: flex; gap: 12rpx; margin-bottom: 14rpx; }
.ai-dot { width: 10rpx; height: 10rpx; border-radius: 50%; background: var(--accent); margin-top: 14rpx; flex-shrink: 0; }
.ai-text { flex: 1; font-size: 25rpx; color: var(--t2); line-height: 1.65; }
.ai-note { margin-top: 16rpx; padding: 14rpx 16rpx; background: var(--soft); border-radius: 12rpx; font-size: 23rpx; color: var(--accent); line-height: 1.6; }
.ai-loading { display: flex; align-items: center; gap: 18rpx; padding: 24rpx 8rpx; }
.spinner {
  width: 36rpx;
  height: 36rpx;
  border: 3rpx solid var(--line);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }
.ai-loading-text { display: flex; flex-direction: column; gap: 4rpx; }
.ai-loading-title { font-size: 26rpx; font-weight: 600; color: var(--ink); }
.ai-loading-detail { font-size: 22rpx; color: var(--t3); }
</style>

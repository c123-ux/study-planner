<script setup lang="ts">
import { useThemePage } from '../../utils/theme'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { onPullDownRefresh, onShow } from '@dcloudio/uni-app'
import { api, type KnowledgePoint, type LearnProgress, type Task, type Timer } from '../../utils/api'
const { themeClass } = useThemePage()

const loading = ref(false)
const points = ref<KnowledgePoint[]>([])
const progress = ref<LearnProgress[]>([])
const goals = ref<any[]>([])
const tasks = ref<Task[]>([])
const summary = ref<any>({})
const timer = ref<Timer | null>(null)
const goalFilter = ref<number | null>(null)
const tick = ref(0)
let interval: any = null

// ---- 倒计时（番茄钟）：基于服务端真实计时秒数，到点自动结束并计入学习时长 ----
const MODE_KEY = 'sp_timer_mode'
const MIN_KEY = 'sp_timer_minutes'
const TARGET_KEY = 'sp_timer_countdown_target'
const timerMode = ref<'up' | 'down'>(uni.getStorageSync(MODE_KEY) === 'down' ? 'down' : 'up')
const targetMinutes = ref(Number(uni.getStorageSync(MIN_KEY)) || 25)
const countdownTarget = ref<number | null>(null)
const finishing = ref(false)
const presetMinutes = [15, 25, 45, 60]
try {
  const saved = Number(uni.getStorageSync(TARGET_KEY))
  if (saved > 0) countdownTarget.value = saved
} catch { /* ignore */ }

function clearCountdown() {
  countdownTarget.value = null
  uni.removeStorageSync(TARGET_KEY)
}
function setCountdownTarget(totalSeconds: number) {
  const target = displaySeconds.value + totalSeconds
  countdownTarget.value = target
  uni.setStorageSync(TARGET_KEY, String(target))
}
function setMode(m: 'up' | 'down') {
  timerMode.value = m
  uni.setStorageSync(MODE_KEY, m)
  // 正在计时时切到倒计时：从当前这一刻起重新计一个完整时长，避免立刻归零
  if (m === 'down' && timer.value && timer.value.status === 'running') {
    setCountdownTarget(targetMinutes.value * 60)
  }
}
function selectMinutes(mins: number) {
  // 上限 24 小时 = 1440 分钟
  if (!mins || mins < 1 || mins > 1440) return
  targetMinutes.value = mins
  uni.setStorageSync(MIN_KEY, String(mins))
  if (timerMode.value === 'down' && timer.value && timer.value.status === 'running') {
    setCountdownTarget(mins * 60)
  }
}
function customMinutes() {
  uni.showModal({
    title: '自定义倒计时',
    content: '请输入分钟数（1～1440，最多 24 小时）',
    editable: true,
    placeholderText: '25',
    success: (r) => {
      if (!r.confirm) return
      const n = Number(String(r.content || '').trim())
      if (!Number.isFinite(n) || n < 1 || n > 1440) {
        uni.showToast({ title: '请输入 1～1440 之间的分钟数（不超过 24 小时）', icon: 'none' })
        return
      }
      selectMinutes(Math.round(n))
    },
  })
}
const remainingSeconds = computed(() => {
  tick.value
  const target = countdownTarget.value
  if (target == null) return targetMinutes.value * 60
  return Math.max(0, target - displaySeconds.value)
})
const shownSeconds = computed(() =>
  timerMode.value === 'down' ? remainingSeconds.value : displaySeconds.value,
)
const countdownProgress = computed(() => {
  const target = countdownTarget.value
  if (target == null || target <= 0) return 0
  return Math.min(100, Math.max(0, Math.round((displaySeconds.value / target) * 100)))
})

const progressMap = computed(() => {
  const m = new Map<number, LearnProgress>()
  progress.value.forEach((p) => m.set(p.knowledge_point_id, p))
  return m
})

const filteredPoints = computed(() =>
  goalFilter.value ? points.value.filter((p) => p.goal_id === goalFilter.value) : points.value,
)

const nextTask = computed(() => {
  const byGoal = new Map<number, Task[]>()
  tasks.value.forEach((t) => {
    const arr = byGoal.get(t.goal_id) || []
    arr.push(t)
    byGoal.set(t.goal_id, arr)
  })
  for (const arr of byGoal.values()) {
    const sorted = arr.slice().sort((a, b) => a.day_index - b.day_index || a.id - b.id)
    const next = sorted.find((t) => t.status === 'pending')
    if (next) return next
  }
  return null
})

function fmtSec(total: number): string {
  const s = Math.max(0, Math.floor(total))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = s % 60
  const p = (n: number) => (n < 10 ? '0' + n : String(n))
  return h > 0 ? h + ':' + p(m) + ':' + p(sec) : p(m) + ':' + p(sec)
}

const displaySeconds = computed(() => {
  tick.value
  if (!timer.value) return 0
  const base = timer.value.accum_seconds || 0
  if (timer.value.status !== 'running') return base
  const started = timer.value.started_at ? Date.parse(timer.value.started_at.replace(' ', 'T')) : Date.now()
  // 服务端时间为准，叠加本地已走秒数
  return base + Math.max(0, Math.floor((Date.now() - started) / 1000))
})

async function load(refresh = false) {
  loading.value = refresh
  try {
    const [p, pr, g, t, su, ti] = await Promise.all([
      api.knowledge().catch(() => []),
      api.learnProgress().catch(() => []),
      api.goals().catch(() => []),
      api.tasks().catch(() => []),
      api.studySummary().catch(() => ({})),
      api.timerCurrent().catch(() => null),
    ])
    points.value = p
    progress.value = pr
    goals.value = g
    tasks.value = t
    summary.value = su
    timer.value = ti
    if (!ti && countdownTarget.value != null) clearCountdown()
  } finally {
    loading.value = refresh
  }
}

async function startTimer() {
  try {
    const res = await api.timerStart({ task_id: nextTask.value?.id || null })
    timer.value = res
    // 倒计时模式下，首次开始或重新开始时设定目标；恢复暂停时沿用原目标
    if (timerMode.value === 'down' && countdownTarget.value == null) {
      setCountdownTarget(targetMinutes.value * 60)
    }
    uni.showToast({ title: timerMode.value === 'down' ? '倒计时开始' : '已开始计时', icon: 'success' })
  } catch (e: any) {
    uni.showToast({ title: e?.message || '开始失败', icon: 'none' })
  }
}
async function pauseTimer() {
  try {
    timer.value = await api.timerPause()
    uni.showToast({ title: '已暂停', icon: 'none' })
  } catch (e: any) {
    uni.showToast({ title: e?.message || '暂停失败', icon: 'none' })
  }
}
async function finishCountdown() {
  if (finishing.value) return
  finishing.value = true
  try {
    await api.timerStop()
    timer.value = null
    const mins = targetMinutes.value
    clearCountdown()
    uni.showModal({
      title: '倒计时结束',
      content: `已完成 ${mins} 分钟专注学习，时长已计入今日实际学习。`,
      showCancel: false,
      confirmText: '知道了',
      confirmColor: 'var(--accent)',
    })
    load()
  } catch (e: any) {
    uni.showToast({ title: e?.message || '结束失败', icon: 'none' })
  } finally {
    finishing.value = false
  }
}
async function stopTimer() {
  try {
    await api.timerStop()
    timer.value = null
    clearCountdown()
    uni.showToast({ title: '已结束并计入实际学习', icon: 'success' })
    load()
  } catch (e: any) {
    uni.showToast({ title: e?.message || '结束失败', icon: 'none' })
  }
}

function openStudy(id: number) {
  uni.navigateTo({ url: '/pages/study/index?id=' + id })
}

onMounted(() => {
  interval = setInterval(() => {
    tick.value++
    // 倒计时归零：自动结束真实计时并计入今日学习时长
    if (
      timerMode.value === 'down' &&
      timer.value &&
      timer.value.status === 'running' &&
      countdownTarget.value != null &&
      remainingSeconds.value <= 0
    ) {
      void finishCountdown()
    }
  }, 1000)
})
onUnmounted(() => {
  if (interval) clearInterval(interval)
})
onShow(() => load())
onPullDownRefresh(async () => {
  await load(true)
  uni.stopPullDownRefresh()
})
</script>

<template>
  <view class="page" :class="themeClass">
    <view class="card timer-card">
      <view class="card-title">
        <text>真实学习计时</text>
        <text class="card-sub">服务端计时为准</text>
      </view>
      <view class="mode-row">
        <text class="mode" :class="{ on: timerMode === 'up' }" @click="setMode('up')">正计时</text>
        <text class="mode" :class="{ on: timerMode === 'down' }" @click="setMode('down')">倒计时</text>
      </view>
      <view v-if="timerMode === 'down'" class="dur-row">
        <text v-for="m in presetMinutes" :key="m" class="dur" :class="{ on: targetMinutes === m }" @click="selectMinutes(m)">{{ m }} 分钟</text>
        <text class="dur" :class="{ on: !presetMinutes.includes(targetMinutes) }" @click="customMinutes">自定义</text>
      </view>
      <view class="timer-num">{{ fmtSec(shownSeconds) }}</view>
      <template v-if="timerMode === 'down'">
        <view class="cd-bar"><view class="cd-fill" :style="{ width: countdownProgress + '%' }"></view></view>
        <view class="cd-tip">{{ timer ? (countdownTarget == null ? '点「继续」开始倒计时' : remainingSeconds === 0 ? '时间到，正在结束计时…' : '专注中 · 还剩 ' + fmtSec(remainingSeconds)) : '选好时长，点「开始倒计时」' }}</view>
      </template>
      <view class="timer-meta">
        <text v-if="timer">{{ timer.label || '正在学习' }}</text>
        <text v-else>未开始计时</text>
        <text>今日 {{ fmtSec(summary.today_seconds || 0) }} · 本周 {{ fmtSec(summary.week_seconds || 0) }}</text>
      </view>
      <view class="timer-btns">
        <button v-if="!timer" class="btn primary" @click="startTimer">{{ timerMode === 'down' ? '开始倒计时' : '开始学习' }}</button>
        <template v-else>
          <button v-if="timer.status === 'running'" class="btn" @click="pauseTimer">暂停</button>
          <button v-else class="btn primary" @click="startTimer">继续</button>
          <button class="btn danger" @click="stopTimer">结束计时</button>
        </template>
      </view>
      <view v-if="nextTask" class="next-task">下一项：{{ nextTask.title }}（{{ nextTask.est_minutes }} 分钟）</view>
    </view>

    <view class="quick-row">
      <view class="quick" @click="uni.switchTab({ url: '/pages/chat/index' })">
        <text class="quick-t">AI 助手</text>
        <text class="quick-s">问概念、要讲解</text>
      </view>
      <view class="quick" @click="uni.navigateTo({ url: '/pages/materials/index' })">
        <text class="quick-t">学习资料</text>
        <text class="quick-s">我的与内置资料</text>
      </view>
    </view>

    <view class="card">
      <view class="card-title">
        <text>知识点（{{ filteredPoints.length }}）</text>
        <text class="card-sub">已掌握 {{ progress.filter((p) => p.status === 'mastered').length }}</text>
      </view>
      <scroll-view v-if="goals.length > 1" scroll-x class="filter-row">
        <text class="filter-chip" :class="{ active: goalFilter === null }" @click="goalFilter = null">全部</text>
        <text v-for="g in goals" :key="g.id" class="filter-chip" :class="{ active: goalFilter === g.id }" @click="goalFilter = g.id">{{ g.title }}</text>
      </scroll-view>
      <view v-if="filteredPoints.length === 0" class="empty">还没有知识点，去「资料库」上传资料后提取，或让 AI 生成计划</view>
      <view v-for="p in filteredPoints" :key="p.id" class="pt-item" @click="openStudy(p.id)">
        <view class="pt-top">
          <text class="pt-title">{{ p.title }}</text>
          <text class="pt-status" :class="progressMap.get(p.id)?.status || 'new'">
            {{ progressMap.get(p.id)?.status === 'mastered' ? '已掌握' : progressMap.get(p.id)?.status === 'learning' ? '学习中' : '未开始' }}
          </text>
        </view>
        <view v-if="p.summary" class="pt-summary">{{ p.summary }}</view>
        <view class="pt-foot">重要度 {{ p.importance }} / 5 · 点开看讲解与自测</view>
      </view>
    </view>
  </view>
</template>

<style scoped>
.page { min-height: 100vh; padding: 24rpx 24rpx 60rpx; }
.card { background: var(--paper); border: 1rpx solid var(--line); border-radius: 22rpx; padding: 26rpx 24rpx; margin-bottom: 22rpx; }
.card-title { display: flex; justify-content: space-between; align-items: center; font-size: 29rpx; font-weight: 600; color: var(--ink); margin-bottom: 18rpx; }
.card-sub { font-size: 22rpx; font-weight: 400; color: var(--t3); }
.timer-card { background: var(--soft); }
.mode-row { display: flex; gap: 12rpx; margin-top: 16rpx; }
.mode { flex: 1; text-align: center; padding: 10rpx 0; font-size: 23rpx; color: var(--t2); background: var(--line-soft); border-radius: 10rpx; }
.mode.on { background: var(--accent); color: var(--paper); font-weight: 600; }
.dur-row { display: flex; gap: 10rpx; flex-wrap: wrap; margin-top: 14rpx; }
.dur { padding: 8rpx 16rpx; font-size: 21rpx; color: var(--t2); background: var(--paper); border: 1rpx solid var(--line); border-radius: 999rpx; }
.dur.on { background: var(--done-wash); color: var(--dot-done); border-color: var(--done-line); font-weight: 600; }
.cd-bar { height: 8rpx; background: var(--line); border-radius: 999rpx; overflow: hidden; margin: 0 6rpx 10rpx; }
.cd-fill { height: 100%; background: var(--accent); border-radius: 999rpx; transition: width 0.5s linear; }
.cd-tip { text-align: center; font-size: 21rpx; color: var(--t2); margin-bottom: 10rpx; }
.timer-num { font-size: 68rpx; font-weight: 700; color: var(--accent); text-align: center; letter-spacing: 2rpx; margin: 10rpx 0 12rpx; }
.timer-meta { display: flex; justify-content: space-between; font-size: 22rpx; color: var(--t2); }
.timer-btns { display: flex; gap: 16rpx; margin-top: 22rpx; }
.btn { flex: 1; height: 74rpx; line-height: 74rpx; text-align: center; background: var(--paper); color: var(--accent); border: 1rpx solid var(--accent-7); border-radius: 14rpx; font-size: 27rpx; }
.btn.primary { background: var(--accent); color: var(--paper); border-color: var(--accent); }
.btn.danger { background: var(--danger); color: var(--paper); border-color: var(--danger); }
.next-task { margin-top: 16rpx; font-size: 22rpx; color: var(--t2); }
.quick-row { display: flex; gap: 16rpx; margin-bottom: 22rpx; }
.quick { flex: 1; background: var(--paper); border: 1rpx solid var(--line); border-radius: 20rpx; padding: 22rpx 24rpx; display: flex; flex-direction: column; gap: 6rpx; }
.quick-t { font-size: 28rpx; font-weight: 600; color: var(--ink); }
.quick-s { font-size: 21rpx; color: var(--t3); }
.filter-row { white-space: nowrap; margin-bottom: 18rpx; }
.filter-chip { display: inline-block; padding: 8rpx 20rpx; margin-right: 12rpx; border: 1rpx solid var(--line); border-radius: 12rpx; font-size: 22rpx; color: var(--t2); background: var(--bg); }
.filter-chip.active { background: var(--accent); color: var(--paper); border-color: var(--accent); }
.empty { font-size: 24rpx; color: var(--t3); padding: 24rpx 0; line-height: 1.6; }
.pt-item { padding: 20rpx 0; border-top: 1rpx solid var(--line-faint); }
.pt-top { display: flex; justify-content: space-between; gap: 12rpx; align-items: center; }
.pt-title { flex: 1; font-size: 27rpx; font-weight: 600; color: var(--ink); }
.pt-status { font-size: 20rpx; padding: 4rpx 12rpx; border-radius: 8rpx; background: var(--soft); color: var(--t2); }
.pt-status.mastered { background: var(--done-wash); color: var(--dot-done); }
.pt-status.learning { background: var(--row-current); color: var(--dot-todo); }
.pt-summary { margin-top: 10rpx; font-size: 23rpx; color: var(--t2); line-height: 1.6; }
.pt-foot { margin-top: 8rpx; font-size: 20rpx; color: var(--t3); }
</style>

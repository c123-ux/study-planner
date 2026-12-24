<script setup lang="ts">
/**
 * 真实学习计时（正计时 / 倒计时番茄钟），桌面端与手机端共用同一后端会话。
 * 倒计时以服务端真实学习秒数为基准，归零自动结束并把时长计入今日实际学习。
 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { studyTimerApi } from '../api'
import type { TimerOut } from '../api/types'
import { useDataSync } from '../utils/dataSync'

const props = withDefaults(
  defineProps<{
    variant?: 'card' | 'compact'
    knowledgePointId?: number | null
    taskId?: number | null
  }>(),
  { variant: 'card', knowledgePointId: null, taskId: null },
)
const emit = defineEmits<{ (e: 'changed'): void }>()

const MODE_KEY = 'sp_timer_mode'
const MIN_KEY = 'sp_timer_minutes'
const TARGET_KEY = 'sp_timer_countdown_target'

const timer = ref<TimerOut | null>(null)
const tick = ref(0)
let handle: number | null = null
const finishing = ref(false)

const timerMode = ref<'up' | 'down'>(localStorage.getItem(MODE_KEY) === 'down' ? 'down' : 'up')
const targetMinutes = ref(Number(localStorage.getItem(MIN_KEY)) || 25)
const countdownTarget = ref<number | null>(null)
const presetMinutes = [15, 25, 45, 60]

try {
  const saved = Number(localStorage.getItem(TARGET_KEY))
  if (saved > 0) countdownTarget.value = saved
} catch { /* ignore */ }

const timerRunning = computed(() => timer.value?.status === 'running')

const elapsedSeconds = computed(() => {
  void tick.value
  const t = timer.value
  if (!t) return 0
  if (t.status !== 'running' || !t.started_at) return t.accum_seconds || 0
  const base = Math.floor((Date.now() - new Date(t.started_at).getTime()) / 1000)
  return (t.accum_seconds || 0) + Math.max(0, Math.min(base, 4 * 3600))
})

const remainingSeconds = computed(() => {
  const target = countdownTarget.value
  if (target == null) return targetMinutes.value * 60
  return Math.max(0, target - elapsedSeconds.value)
})

const shownSeconds = computed(() =>
  timerMode.value === 'down' ? remainingSeconds.value : elapsedSeconds.value,
)

const countdownProgress = computed(() => {
  const target = countdownTarget.value
  if (target == null || target <= 0) return 0
  return Math.min(100, Math.max(0, Math.round((elapsedSeconds.value / target) * 100)))
})

const clockText = computed(() => {
  const s = Math.max(0, Math.floor(shownSeconds.value))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = s % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return h > 0 ? `${pad(h)}:${pad(m)}:${pad(sec)}` : `${pad(m)}:${pad(sec)}`
})

const tipText = computed(() => {
  if (timerMode.value === 'down') {
    if (!timer.value) return '选好时长，点「开始倒计时」'
    if (countdownTarget.value == null) return '点「继续」开始倒计时'
    if (remainingSeconds.value <= 0) return '时间到，正在结束计时…'
    return `专注中 · 还剩 ${clockText.value}`
  }
  return timerRunning.value
    ? '正在计时 · 关掉弹窗也会继续，下次打开自动恢复'
    : timer.value?.status === 'paused'
      ? '已暂停，点「继续」接着计时'
      : '点「开始学习」记录真实投入时间'
})

function clearCountdown() {
  countdownTarget.value = null
  localStorage.removeItem(TARGET_KEY)
}
function setCountdownTarget(totalSeconds: number) {
  const target = elapsedSeconds.value + totalSeconds
  countdownTarget.value = target
  localStorage.setItem(TARGET_KEY, String(target))
}
function setMode(m: 'up' | 'down') {
  timerMode.value = m
  localStorage.setItem(MODE_KEY, m)
  if (m === 'down' && timerRunning.value) setCountdownTarget(targetMinutes.value * 60)
}
function selectMinutes(mins: number) {
  // 上限 24 小时 = 1440 分钟
  if (!mins || mins < 1 || mins > 1440) return
  targetMinutes.value = mins
  localStorage.setItem(MIN_KEY, String(mins))
  if (timerMode.value === 'down' && timerRunning.value) setCountdownTarget(mins * 60)
}
async function customMinutes() {
  try {
    const { value } = await ElMessageBox.prompt('请输入分钟数（1～1440，最多 24 小时）', '自定义倒计时', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      inputPattern: /^\s*\d{1,4}\s*$/,
      inputErrorMessage: '请输入 1～1440 之间的整数（不超过 24 小时）',
    })
    const n = Number(String(value || '').trim())
    if (n >= 1 && n <= 1440) selectMinutes(n)
    else ElMessage.warning('请输入 1～1440 之间的分钟数（不超过 24 小时）')
  } catch { /* 用户取消 */ }
}

function startTicker() {
  if (handle !== null) return
  handle = window.setInterval(() => {
    tick.value += 1
    if (
      timerMode.value === 'down' &&
      timerRunning.value &&
      countdownTarget.value != null &&
      remainingSeconds.value <= 0
    ) {
      void finishCountdown()
    }
  }, 1000)
}
function stopTicker() {
  if (handle !== null) { window.clearInterval(handle); handle = null }
}

async function refreshTimer() {
  try {
    const cur = await studyTimerApi.current()
    timer.value = cur
    if (!cur && countdownTarget.value != null) clearCountdown()
    if (cur?.status === 'running') startTicker()
    else stopTicker()
  } catch {
    timer.value = null
    stopTicker()
  }
}

async function startStudy() {
  const payload = props.knowledgePointId
    ? { knowledge_point_id: props.knowledgePointId }
    : props.taskId
      ? { task_id: props.taskId }
      : null
  if (!payload) {
    ElMessage.warning('请先打开一个知识点或选择任务，再开始计时')
    return
  }
  try {
    const res = await studyTimerApi.start(payload)
    timer.value = res
    if (timerMode.value === 'down' && countdownTarget.value == null) {
      setCountdownTarget(targetMinutes.value * 60)
    }
    startTicker()
    ElMessage.success(timerMode.value === 'down' ? '倒计时开始' : '已开始计时，专注学习吧')
  } catch { /* 拦截器已提示 */ }
}
async function pauseStudy() {
  try {
    timer.value = await studyTimerApi.pause()
    stopTicker()
    ElMessage.info('计时已暂停，可随时继续')
  } catch { /* 拦截器已提示 */ }
}
async function finishCountdown() {
  if (finishing.value) return
  finishing.value = true
  try {
    await studyTimerApi.stop()
    timer.value = null
    const mins = targetMinutes.value
    clearCountdown()
    stopTicker()
    await ElMessageBox.alert(
      `已完成 ${mins} 分钟专注学习，时长已计入今日实际学习。`,
      '倒计时结束',
      { confirmButtonText: '知道了', type: 'success' },
    )
    emit('changed')
    void refreshTimer()
  } catch { /* 拦截器已提示 */ } finally {
    finishing.value = false
  }
}
async function stopStudy() {
  try {
    timer.value = await studyTimerApi.stop()
    clearCountdown()
    stopTicker()
    ElMessage.success('本次学习已结束，时长已计入学习记录')
    emit('changed')
    void refreshTimer()
  } catch { /* 拦截器已提示 */ }
}

onMounted(refreshTimer)
onUnmounted(stopTicker)
useDataSync(() => refreshTimer())
watch(() => props.knowledgePointId, () => { void refreshTimer() })
</script>

<template>
  <section class="timer-widget" :class="[variant, { running: timerRunning }]">
    <div class="tw-head">
      <div class="tw-title">
        <span class="timer-dot"></span>
        <span>真实学习计时</span>
        <span class="tw-sub">服务端计时为准</span>
      </div>
      <div class="mode-row">
        <button type="button" class="mode" :class="{ on: timerMode === 'up' }" @click="setMode('up')">正计时</button>
        <button type="button" class="mode" :class="{ on: timerMode === 'down' }" @click="setMode('down')">倒计时</button>
      </div>
    </div>

    <div v-if="timerMode === 'down'" class="dur-row">
      <button v-for="m in presetMinutes" :key="m" type="button" class="dur" :class="{ on: targetMinutes === m }" @click="selectMinutes(m)">{{ m }} 分钟</button>
      <button type="button" class="dur" :class="{ on: !presetMinutes.includes(targetMinutes) }" @click="customMinutes">自定义</button>
    </div>

    <div class="tw-clock">{{ clockText }}</div>

    <template v-if="timerMode === 'down'">
      <div class="cd-bar"><div class="cd-fill" :style="{ width: countdownProgress + '%' }"></div></div>
      <div class="cd-tip">{{ tipText }}</div>
    </template>
    <div v-else class="cd-tip">{{ tipText }}</div>

    <div class="tw-ops">
      <el-button v-if="!timer" type="primary" size="small" @click="startStudy">
        {{ timerMode === 'down' ? '开始倒计时' : '开始学习' }}
      </el-button>
      <template v-else-if="timer.status === 'running'">
        <el-button size="small" @click="pauseStudy">暂停</el-button>
        <el-button type="primary" size="small" @click="stopStudy">结束</el-button>
      </template>
      <template v-else-if="timer.status === 'paused'">
        <el-button type="primary" size="small" @click="startStudy">继续</el-button>
        <el-button size="small" @click="stopStudy">结束</el-button>
      </template>
      <el-button v-else size="small" @click="startStudy">再学一次</el-button>
    </div>
  </section>
</template>

<style scoped>
.timer-widget {
  border: 1px solid var(--line); border-radius: var(--r-row); background: var(--paper-soft);
  padding: 14px 16px; margin-bottom: 18px;
}
.timer-widget.running { border-color: var(--accent); background: var(--accent-soft); }
.timer-widget.card { padding: 18px 20px; }
.tw-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.tw-title { display: flex; align-items: center; gap: 8px; font-size: 14px; font-weight: 600; color: var(--ink); }
.tw-sub { font-size: 11px; font-weight: 400; color: var(--t3); }
.timer-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--t3); flex: none; }
.timer-widget.running .timer-dot { background: var(--accent); animation: pulse 1.4s infinite; }
@keyframes pulse { 0%,100% { opacity: 1 } 50% { opacity: .3 } }
.mode-row { display: flex; gap: 6px; }
.mode {
  border: 1px solid var(--line); border-radius: 8px; background: var(--paper);
  color: var(--t2); font-size: 12px; padding: 4px 12px; cursor: pointer;
}
.mode.on { background: var(--accent); border-color: var(--accent); color: var(--paper); font-weight: 600; }
.dur-row { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 10px; }
.dur {
  border: 1px solid var(--line); border-radius: 999px; background: var(--paper);
  color: var(--t2); font-size: 11.5px; padding: 3px 11px; cursor: pointer;
}
.dur.on { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); font-weight: 600; }
.tw-clock {
  font-size: 34px; font-weight: 700; color: var(--accent); text-align: center;
  letter-spacing: 2px; font-variant-numeric: lining-nums tabular-nums; margin: 12px 0 8px;
}
.cd-bar { height: 6px; border-radius: 999px; background: var(--line); overflow: hidden; margin: 0 4px 8px; }
.cd-fill { height: 100%; background: var(--accent); border-radius: 999px; transition: width .5s linear; }
.cd-tip { text-align: center; font-size: 12px; color: var(--t3); margin-bottom: 10px; }
.tw-ops { display: flex; justify-content: center; gap: 8px; }
</style>

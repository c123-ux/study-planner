<script setup lang="ts">
import { useThemePage } from '../../utils/theme'
import { computed, ref } from 'vue'
import { onPullDownRefresh, onShow } from '@dcloudio/uni-app'
import { api, type Task } from '../../utils/api'
import { request } from '../../utils/request'
import { todayKey } from '../../utils/date'
const { themeClass } = useThemePage()

const tab = ref<'today' | 'all' | 'records'>('today')
const loading = ref(false)
const tasks = ref<Task[]>([])
const records = ref<any[]>([])
const goals = ref<any[]>([])
const study = ref<any>({ today_seconds: 0 })
const today = todayKey()

const goalMap = computed(() => {
  const m = new Map<number, string>()
  goals.value.forEach((g) => m.set(g.id, g.title))
  return m
})
const checkedIds = computed(() => new Set(records.value.map((r) => r.task_id)))
const todayTasks = computed(() => tasks.value.filter((t) => t.task_date === today))
const shownTasks = computed(() => (tab.value === 'today' ? todayTasks.value : tasks.value))
const estimatedMinutes = computed(() => todayTasks.value.reduce((s, t) => s + (t.est_minutes || 0), 0))
const actualMinutes = computed(() => Math.round((study.value.today_seconds || 0) / 60))
const pendingCount = computed(() => todayTasks.value.filter((t) => !checkedIds.value.has(t.id)).length)

function statusLabel(s: string) {
  return { pending: '待完成', done: '已完成', skipped: '已跳过' }[s] || s
}
function realMin(t: Task) {
  return Math.round(Number(study.value.by_task?.[String(t.id)] || 0) / 60)
}

async function load() {
  loading.value = true
  try {
    const [t, r, g, s] = await Promise.all([
      api.tasks().catch(() => []),
      api.checkins('2020-01-01', '2030-12-31').catch(() => []),
      api.goals().catch(() => []),
      api.studySummary().catch(() => ({})),
    ])
    tasks.value = t
    records.value = r
    goals.value = g
    study.value = s
  } finally {
    loading.value = false
  }
}

async function checkin(t: Task) {
  try {
    await api.checkin(t.id)
    uni.showToast({ title: '打卡成功', icon: 'success' })
    load()
  } catch (e: any) {
    uni.showToast({ title: e?.message || '打卡失败', icon: 'none' })
  }
}
async function undo(t: Task) {
  uni.showModal({
    title: '撤销打卡',
    content: '撤销「' + t.title + '」的打卡？',
    confirmColor: 'var(--danger)',
    success: async (r) => {
      if (!r.confirm) return
      try {
        await request('/api/checkins/by-task/' + t.id, 'DELETE')
        uni.showToast({ title: '已撤销打卡', icon: 'none' })
        load()
      } catch (e: any) { uni.showToast({ title: e?.message || '失败', icon: 'none' }) }
    },
  })
}
async function skip(t: Task) {
  try {
    await api.setTaskStatus(t.id, 'skipped')
    load()
  } catch (e: any) { uni.showToast({ title: e?.message || '失败', icon: 'none' }) }
}

onShow(load)
onPullDownRefresh(async () => { await load(); uni.stopPullDownRefresh() })
</script>

<template>
  <view class="page" :class="themeClass">
    <view class="card focus">
      <view class="focus-title">今日待打卡 {{ pendingCount }} 项 · 预计 {{ estimatedMinutes }} 分钟</view>
      <view class="focus-sub">实际学习 {{ actualMinutes }} 分钟 · 已完成 {{ todayTasks.length - pendingCount }} 项</view>
      <button class="btn" @click="uni.switchTab({ url: '/pages/index/index' })">去首页快速打卡</button>
    </view>

    <view class="tabs">
      <text class="tab" :class="{ on: tab === 'today' }" @click="tab = 'today'">今日任务</text>
      <text class="tab" :class="{ on: tab === 'all' }" @click="tab = 'all'">全部任务</text>
      <text class="tab" :class="{ on: tab === 'records' }" @click="tab = 'records'">打卡记录</text>
    </view>

    <template v-if="tab !== 'records'">
      <view class="card">
        <view class="card-title">{{ tab === 'today' ? '今日任务' : '全部任务' }}<text class="sub">共 {{ shownTasks.length }} 条</text></view>
        <view v-if="!shownTasks.length" class="empty">还没有任务，先去生成学习计划</view>
        <view v-for="t in shownTasks" :key="t.id" class="row">
          <view class="row-top">
            <text class="badge">第 {{ t.day_index }} 天</text>
            <text class="st" :class="t.status">{{ statusLabel(t.status) }}</text>
          </view>
          <view class="title">{{ t.title }}</view>
          <view class="meta">{{ goalMap.get(t.goal_id) || '' }} · {{ t.task_date || '未排期' }} · 预计 {{ t.est_minutes }} 分钟 · 实际 {{ realMin(t) }} 分钟</view>
          <view v-if="checkedIds.has(t.id)" class="note">已打卡</view>
          <view class="ops">
            <template v-if="checkedIds.has(t.id)">
              <text class="link danger" @click="undo(t)">撤销打卡</text>
            </template>
            <template v-else-if="t.status === 'pending'">
              <text class="link" @click="skip(t)">跳过</text>
              <text class="link primary" @click="checkin(t)">打卡</text>
            </template>
          </view>
        </view>
      </view>
    </template>

    <view v-else class="card">
      <view class="card-title">打卡记录<text class="sub">共 {{ records.length }} 条</text></view>
      <view v-if="!records.length" class="empty">还没有打卡记录</view>
      <view v-for="r in records" :key="r.id" class="row">
        <view class="title">{{ r.task_title || '任务 ' + r.task_id }}</view>
        <view class="meta">{{ String(r.checkin_at || '').replace('T', ' ').slice(0, 16) }} · 第 {{ r.day_index || '-' }} 天</view>
      </view>
    </view>
  </view>
</template>

<style scoped>
.page { min-height: 100vh; padding: 24rpx 24rpx 60rpx; }
.card { background: var(--paper); border: 1rpx solid var(--line); border-radius: 22rpx; padding: 24rpx; margin-bottom: 20rpx; }
.focus { background: var(--soft); }
.focus-title { font-size: 28rpx; font-weight: 700; color: var(--ink); }
.focus-sub { font-size: 22rpx; color: var(--t2); margin-top: 8rpx; }
.btn { margin-top: 18rpx; height: 70rpx; line-height: 70rpx; background: var(--accent); color: var(--paper); border-radius: 14rpx; font-size: 25rpx; }
.tabs { display: flex; gap: 32rpx; padding: 8rpx 8rpx 18rpx; }
.tab { font-size: 26rpx; color: var(--t3); }
.tab.on { color: var(--accent); font-weight: 700; }
.card-title { display: flex; justify-content: space-between; font-size: 28rpx; font-weight: 600; color: var(--ink); margin-bottom: 12rpx; }
.sub { font-size: 21rpx; font-weight: 400; color: var(--t3); }
.empty { font-size: 23rpx; color: var(--t3); padding: 20rpx 0; }
.row { padding: 18rpx 0; border-top: 1rpx solid var(--line-faint); }
.row-top { display: flex; justify-content: space-between; align-items: center; }
.badge { font-size: 20rpx; color: var(--accent); background: var(--soft); padding: 4rpx 12rpx; border-radius: 8rpx; }
.st { font-size: 20rpx; color: var(--t3); }
.st.done { color: var(--dot-done); }
.title { font-size: 26rpx; font-weight: 600; color: var(--ink); margin-top: 8rpx; }
.meta { font-size: 20rpx; color: var(--t3); margin-top: 6rpx; }
.note { font-size: 21rpx; color: var(--dot-done); margin-top: 6rpx; }
.ops { display: flex; justify-content: flex-end; gap: 26rpx; margin-top: 10rpx; }
.link { font-size: 23rpx; color: var(--t2); }
.link.primary { color: var(--accent); font-weight: 600; }
.link.danger { color: var(--danger); }
</style>

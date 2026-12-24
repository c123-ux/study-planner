<script setup lang="ts">
import { useThemePage } from '../../utils/theme'
import { flattenHtml } from '../../utils/htmlParser'
import { computed, ref } from 'vue'
import { onPullDownRefresh, onShow } from '@dcloudio/uni-app'
import { api, type Goal, type Plan, type Task } from '../../utils/api'
import { renderMd } from '../../utils/markdown'
import AiLoading from '../../components/AiLoading.vue'
const { themeClass } = useThemePage()
const blocks = (s: string) => flattenHtml(s)

const loading = ref(false)
const goals = ref<Goal[]>([])
const goalIndex = ref(0)
const plans = ref<Plan[]>([])
const activePlan = ref<Plan | null>(null)
const studySeconds = ref({ today_seconds: 0, week_seconds: 0 })
const generating = ref(false)
const genDays = ref(7)
const busyId = ref<number | null>(null)

const currentGoal = computed(() => goals.value[goalIndex.value] || null)

async function load(silent = false) {
  loading.value = !silent
  try {
    goals.value = await api.goals().catch(() => [])
    const picked = Number(uni.getStorageSync('studyleaf_selected_goal') || 0)
    if (picked) {
      const i = goals.value.findIndex((g) => g.id === picked)
      if (i >= 0) goalIndex.value = i
      uni.removeStorageSync('studyleaf_selected_goal')
    }
    if (goalIndex.value >= goals.value.length) goalIndex.value = 0
    await loadPlan()
    studySeconds.value = await api.studySummary().catch(() => ({ today_seconds: 0, week_seconds: 0 }))
  } finally {
    loading.value = false
  }
}

async function loadPlan() {
  const gid = currentGoal.value?.id
  if (!gid) {
    plans.value = []
    activePlan.value = null
    return
  }
  plans.value = await api.plans(gid).catch(() => [])
  if (plans.value.length) {
    activePlan.value = await api.planDetail(plans.value[0].id).catch(() => null)
  } else {
    activePlan.value = null
  }
}

function onGoalChange(e: any) {
  goalIndex.value = Number(e.detail.value)
  loadPlan()
}

async function generate() {
  if (!currentGoal.value || generating.value) return
  generating.value = true
  try {
    const res = await api.generatePlan({ goal_id: currentGoal.value.id, days: genDays.value, replace: true })
    if (res.ok) {
      uni.showToast({ title: '计划已生成', icon: 'success' })
      await loadPlan()
    } else {
      uni.showModal({ title: '生成失败', content: res.message || '请先给目标关联资料', showCancel: false })
    }
  } catch (e: any) {
    uni.showToast({ title: e?.message || '生成失败', icon: 'none' })
  } finally {
    generating.value = false
  }
}

function fmtMin(sec: number) {
  const m = Math.round((sec || 0) / 60)
  return m < 60 ? m + ' 分钟' : Math.floor(m / 60) + ' 小时 ' + (m % 60) + ' 分钟'
}

async function checkin(t: Task) {
  if (busyId.value !== null) return
  busyId.value = t.id
  try {
    await api.checkin(t.id)
    uni.showToast({ title: '打卡成功', icon: 'success' })
    await loadPlan()
  } catch (e: any) {
    uni.showToast({ title: e?.message || '打卡失败', icon: 'none' })
  } finally {
    busyId.value = null
  }
}

async function undo(t: Task) {
  try {
    await api.undoCheckinByTask(t.id)
    uni.showToast({ title: '已撤销打卡', icon: 'none' })
    await loadPlan()
  } catch (e: any) {
    uni.showToast({ title: e?.message || '撤销失败', icon: 'none' })
  }
}

async function skip(t: Task) {
  try {
    await api.setTaskStatus(t.id, 'skipped')
    await loadPlan()
  } catch (e: any) {
    uni.showToast({ title: e?.message || '操作失败', icon: 'none' })
  }
}

onShow(() => load())
onPullDownRefresh(async () => {
  await load(true)
  uni.stopPullDownRefresh()
})
</script>

<template>
  <view class="page" :class="themeClass">
    <view class="card">
      <view class="card-title">
        <text>按天学习计划</text>
        <text class="card-sub" @click="uni.navigateTo({ url: '/pages/goals/index' })">学习目标 ›</text>
      </view>
      <picker v-if="goals.length" mode="selector" :range="goals.map((g) => g.title)" :value="goalIndex" @change="onGoalChange">
        <view class="picker">
          <text>{{ currentGoal?.title }}</text>
          <text class="picker-arrow">切换 ▾</text>
        </view>
      </picker>
      <view v-else class="empty">还没有目标，先去「管理目标」建一个</view>
    </view>

    <view v-if="currentGoal && generating" class="card">
      <AiLoading :detail="'AI 正在排每天的学习任务'" />
    </view>

    <view v-else-if="currentGoal && (!activePlan || !(activePlan.tasks || []).length)" class="card">
      <view class="card-title"><text>还没有学习计划</text></view>
      <view class="hint">AI 会依据这个目标关联的资料，生成每天做什么、怎么做、怎么算完成。</view>
      <view class="gen-row">
        <text>计划天数</text>
        <input v-model.number="genDays" type="number" class="num-input" />
        <button class="btn primary" @click="generate">生成计划</button>
      </view>
    </view>

    <template v-else-if="activePlan">
      <view class="card">
        <view class="overview">
          <view class="ov-title">{{ activePlan.title }}</view>
          <view class="ov-meta">
            共 {{ (activePlan.tasks || []).length }} 天 · 已完成 {{ (activePlan.tasks || []).filter((t) => t.status === 'done').length }} 天
          </view>
          <view class="ov-time">
            <text>预计 {{ (activePlan.tasks || []).reduce((s, t) => s + (t.est_minutes || 0), 0) }} 分钟</text>
            <text>实际 {{ fmtMin(studySeconds.week_seconds) }}（本周）</text>
          </view>
        </view>
        <view class="ov-actions">
          <text @click="uni.navigateTo({ url: '/pages/reviews/index?goal=' + currentGoal?.id })">AI阶段复盘 ›</text>
          <text @click="generate">重新生成 ›</text>
        </view>
      </view>

      <view class="card">
        <view class="card-title"><text>每日任务</text></view>
        <view v-for="t in activePlan.tasks" :key="t.id" class="day-item" :class="{ done: t.status === 'done' }">
          <view class="day-top">
            <text class="day-badge">第 {{ t.day_index }} 天</text>
            <text class="day-status">{{ t.status === 'done' ? '已完成' : t.status === 'skipped' ? '已跳过' : '待完成' }}</text>
          </view>
          <view class="day-title">{{ t.title }}</view>
          <view v-if="t.content" class="day-content"><view v-for="(b, bi) in blocks(renderMd(t.content))" :key="bi" :style="b.style"><template v-for="(p, pi) in b.parts" :key="pi"><text v-if="p.tag === 'text'" :style="p.style">{{ p.text }}</text><view v-else class="rv-br"></view></template></view></view>
          <view v-if="t.acceptance" class="day-accept"><text>验收：</text><view ><view v-for="(b, bi) in blocks(renderMd(t.acceptance))" :key="bi" :style="b.style"><template v-for="(p, pi) in b.parts" :key="pi"><text v-if="p.tag === 'text'" :style="p.style">{{ p.text }}</text><view v-else class="rv-br"></view></template></view></view></view>
          <view class="day-foot">
            <text>预计 {{ t.est_minutes }} 分钟</text>
            <view class="day-btns">
              <text v-if="t.status === 'done'" class="link danger" @click="undo(t)">撤销打卡</text>
              <template v-else-if="t.status === 'pending'">
                <text class="link" @click="skip(t)">跳过</text>
                <text class="link primary" @click="checkin(t)">完成并打卡</text>
              </template>
            </view>
          </view>
        </view>
      </view>
    </template>
  </view>
</template>

<style scoped>
.page { min-height: 100vh; padding: 24rpx 24rpx 60rpx; }
.card { background: var(--paper); border: 1rpx solid var(--line); border-radius: 22rpx; padding: 26rpx 24rpx; margin-bottom: 22rpx; }
.card-title { display: flex; justify-content: space-between; align-items: center; font-size: 29rpx; font-weight: 600; color: var(--ink); margin-bottom: 18rpx; }
.card-sub { font-size: 22rpx; font-weight: 400; color: var(--accent); }
.picker { display: flex; justify-content: space-between; align-items: center; padding: 18rpx 20rpx; background: var(--bg); border: 1rpx solid var(--line); border-radius: 14rpx; font-size: 27rpx; }
.picker-arrow { font-size: 22rpx; color: var(--accent); }
.empty, .hint { font-size: 24rpx; color: var(--t3); line-height: 1.6; }
.gen-row { display: flex; align-items: center; gap: 16rpx; margin-top: 22rpx; font-size: 24rpx; color: var(--t2); }
.num-input { width: 110rpx; height: 68rpx; padding: 0 16rpx; background: var(--bg); border: 1rpx solid var(--line); border-radius: 12rpx; }
.btn { height: 68rpx; line-height: 68rpx; padding: 0 28rpx; border-radius: 14rpx; font-size: 26rpx; }
.btn.primary { background: var(--accent); color: var(--paper); flex: 1; }
.overview { margin-bottom: 16rpx; }
.ov-title { font-size: 30rpx; font-weight: 700; color: var(--ink); }
.ov-meta { font-size: 23rpx; color: var(--t2); margin-top: 8rpx; }
.ov-time { display: flex; justify-content: space-between; margin-top: 12rpx; font-size: 22rpx; color: var(--t3); }
.ov-actions { display: flex; justify-content: space-between; padding-top: 16rpx; border-top: 1rpx solid var(--line-faint); font-size: 23rpx; color: var(--accent); }
.day-item { padding: 20rpx 0; border-top: 1rpx solid var(--line-faint); }
.day-item.done { opacity: 0.65; }
.day-top { display: flex; justify-content: space-between; align-items: center; }
.day-badge { font-size: 21rpx; color: var(--accent); background: var(--soft); padding: 4rpx 14rpx; border-radius: 8rpx; }
.day-status { font-size: 21rpx; color: var(--t3); }
.day-title { font-size: 28rpx; font-weight: 600; color: var(--ink); margin-top: 10rpx; }
.day-content { margin-top: 10rpx; font-size: 23rpx; color: var(--t2); line-height: 1.65; }
.day-accept { margin-top: 8rpx; font-size: 22rpx; color: var(--t3); line-height: 1.55; }
.day-foot { display: flex; justify-content: space-between; align-items: center; margin-top: 12rpx; font-size: 21rpx; color: var(--t3); }
.day-btns { display: flex; gap: 24rpx; }
.link { font-size: 23rpx; color: var(--t2); }
.link.primary { color: var(--accent); font-weight: 600; }
.link.danger { color: var(--danger); }
</style>

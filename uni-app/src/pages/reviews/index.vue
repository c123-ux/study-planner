<script setup lang="ts">
import { useThemePage } from '../../utils/theme'
import { flattenHtml } from '../../utils/htmlParser'
import { ref } from 'vue'
import { onLoad, onPullDownRefresh, onShow } from '@dcloudio/uni-app'
import { api, type Goal, type Review } from '../../utils/api'
import { request } from '../../utils/request'
import { renderMd } from '../../utils/markdown'
import AiLoading from '../../components/AiLoading.vue'
const { themeClass } = useThemePage()
const blocks = (s: string) => flattenHtml(s)

const loading = ref(false)
const goals = ref<Goal[]>([])
const goalIndex = ref(-1)
const reviews = ref<Review[]>([])
const generating = ref(false)
const expanded = ref<number | null>(null)

async function load() {
  loading.value = true
  try {
    goals.value = await api.goals().catch(() => [])
    if (goalIndex.value < 0 && goals.value.length) goalIndex.value = 0
    reviews.value = await api.reviews().catch(() => [])
    if (reviews.value.length && expanded.value === null) expanded.value = reviews.value[0].id
  } finally {
    loading.value = false
  }
}

function onGoalChange(e: any) {
  goalIndex.value = Number(e.detail.value)
}

async function generate() {
  const gid = goals.value[goalIndex.value]?.id
  if (!gid || generating.value) return
  generating.value = true
  try {
    const res = await api.generateReview({ goal_id: gid })
    if (res.ok) {
      uni.showToast({ title: '复盘已生成', icon: 'success' })
      await load()
      if (res.review_id) expanded.value = res.review_id
    } else {
      uni.showToast({ title: res.message || '生成失败', icon: 'none' })
    }
  } catch (e: any) {
    uni.showToast({ title: e?.message || '生成失败', icon: 'none' })
  } finally {
    generating.value = false
  }
}

function toggle(id: number) {
  expanded.value = expanded.value === id ? null : id
}

function remove(r: Review) {
  uni.showModal({
    title: '删除复盘',
    content: '确定删除这条复盘记录？',
    success: async (s) => {
      if (!s.confirm) return
      try {
        await request(`/api/reviews/${r.id}`, 'DELETE')
        await load()
      } catch (e: any) {
        uni.showToast({ title: e?.message || '删除失败', icon: 'none' })
      }
    },
  })
}

onLoad((q: any) => {
  if (q.goal) {
    // 等目标加载后选中对应目标
    setTimeout(() => {
      const i = goals.value.findIndex((g) => g.id === Number(q.goal))
      if (i >= 0) goalIndex.value = i
    }, 300)
  }
})
onShow(load)
onPullDownRefresh(async () => {
  await load()
  uni.stopPullDownRefresh()
})
</script>

<template>
  <view class="page" :class="themeClass">
    <view class="card gen">
      <view class="card-title"><text>生成阶段复盘</text></view>
      <picker v-if="goals.length" mode="selector" :range="goals.map((g) => g.title)" :value="goalIndex" @change="onGoalChange">
        <view class="picker"><text>{{ goals[goalIndex]?.title }}</text><text class="arrow">切换 ▾</text></view>
      </picker>
      <view v-else class="empty">还没有目标，先去「我的目标」建一个</view>
      <button class="btn" :disabled="generating || !goals.length" @click="generate">
        {{ generating ? 'AI 正在复盘…' : '生成阶段复盘' }}
      </button>
    </view>

    <view v-if="generating" class="card"><AiLoading :detail="'AI 正在整理这段时间的打卡数据'" /></view>

    <view v-for="r in reviews" :key="r.id" class="card">
      <view class="rv-head" @click="toggle(r.id)">
        <view>
          <view class="rv-goal">{{ goals.find((g) => g.id === r.goal_id)?.title || '目标 ' + r.goal_id }}</view>
          <view class="rv-period">{{ r.period_start }} 至 {{ r.period_end }}</view>
        </view>
        <view class="rv-right">
          <text class="link" @click.stop="remove(r)">删除</text>
          <text class="arrow">{{ expanded === r.id ? '收起' : '展开' }}</text>
        </view>
      </view>
      <view v-if="expanded === r.id" class="rv-body">
        <view class="sec-label">阶段总结</view>
        <view class="rv-text"><view v-for="(b, bi) in blocks(renderMd(r.content))" :key="bi" :style="b.style"><template v-for="(p, pi) in b.parts" :key="pi"><text v-if="p.tag === 'text'" :style="p.style">{{ p.text }}</text><view v-else class="rv-br"></view></template></view></view>
        <template v-if="r.suggestions">
          <view class="sec-label">改进建议</view>
          <view class="rv-text"><view v-for="(b, bi) in blocks(renderMd(r.suggestions))" :key="bi" :style="b.style"><template v-for="(p, pi) in b.parts" :key="pi"><text v-if="p.tag === 'text'" :style="p.style">{{ p.text }}</text><view v-else class="rv-br"></view></template></view></view>
        </template>
      </view>
    </view>

    <view v-if="!loading && !generating && reviews.length === 0" class="card empty">还没有复盘记录，选一个目标点「AI 生成阶段复盘」</view>
  </view>
</template>

<style scoped>
.page { min-height: 100vh; padding: 24rpx 24rpx 60rpx; }
.card { background: var(--paper); border: 1rpx solid var(--line); border-radius: 22rpx; padding: 26rpx 24rpx; margin-bottom: 20rpx; }
.card-title { font-size: 29rpx; font-weight: 600; color: var(--ink); margin-bottom: 16rpx; }
.picker { display: flex; justify-content: space-between; padding: 18rpx 20rpx; background: var(--bg); border: 1rpx solid var(--line); border-radius: 14rpx; font-size: 26rpx; margin-bottom: 18rpx; }
.arrow { font-size: 22rpx; color: var(--accent); }
.btn { width: 100%; height: 76rpx; line-height: 76rpx; background: var(--accent); color: var(--paper); border-radius: 14rpx; font-size: 27rpx; }
.btn[disabled] { opacity: 0.6; }
.rv-head { display: flex; justify-content: space-between; align-items: center; }
.rv-goal { font-size: 28rpx; font-weight: 600; color: var(--ink); }
.rv-period { font-size: 21rpx; color: var(--t3); margin-top: 6rpx; }
.rv-right { display: flex; align-items: center; gap: 20rpx; }
.link { font-size: 22rpx; color: var(--danger); }
.rv-body { margin-top: 20rpx; padding-top: 16rpx; border-top: 1rpx solid var(--line-faint); }
.sec-label { font-size: 23rpx; font-weight: 600; color: var(--accent); margin: 16rpx 0 8rpx; }
.rv-text { font-size: 24rpx; color: var(--ink); line-height: 1.8; white-space: pre-wrap; }
.empty { font-size: 24rpx; color: var(--t3); line-height: 1.6; }
</style>

<script setup lang="ts">
import { useThemePage } from '../../utils/theme'
import { ref } from 'vue'
import { onPullDownRefresh, onShow } from '@dcloudio/uni-app'
import { api, type Goal } from '../../utils/api'
const { themeClass } = useThemePage()

const loading = ref(false)
const goals = ref<Goal[]>([])
const tasks = ref<any[]>([])
const showCreate = ref(false)
const saving = ref(false)
const form = ref({ title: '', description: '', daily_minutes: 60, start_date: '', end_date: '' })
const today = new Date().toISOString().slice(0, 10)

async function load() {
  loading.value = true
  try {
    const [g, t] = await Promise.all([api.goals().catch(() => []), api.tasks().catch(() => [])])
    goals.value = g
    tasks.value = t
  } finally {
    loading.value = false
  }
}

function countDone(gid: number) {
  const list = tasks.value.filter((t) => t.goal_id === gid)
  return { done: list.filter((t) => t.status === 'done').length, total: list.length }
}

async function create() {
  if (!form.value.title.trim()) {
    uni.showToast({ title: '请填目标名称', icon: 'none' })
    return
  }
  saving.value = true
  try {
    const body: any = {
      title: form.value.title.trim(),
      description: form.value.description.trim() || null,
      daily_minutes: Number(form.value.daily_minutes) || 60,
    }
    if (form.value.start_date) body.start_date = form.value.start_date
    if (form.value.end_date) body.end_date = form.value.end_date
    await api.createGoal(body)
    showCreate.value = false
    form.value = { title: '', description: '', daily_minutes: 60, start_date: '', end_date: '' }
    uni.showToast({ title: '目标已创建', icon: 'success' })
    load()
  } catch (e: any) {
    uni.showToast({ title: e?.message || '创建失败', icon: 'none' })
  } finally {
    saving.value = false
  }
}

function remove(g: Goal) {
  uni.showModal({
    title: '删除目标',
    content: '确定删除「' + g.title + '」？会同时删除它的计划、任务、打卡记录与知识点，且不可恢复。',
    confirmText: '确认删除',
    confirmColor: 'var(--danger)',
    success: async (r) => {
      if (!r.confirm) return
      try {
        await api.deleteGoal(g.id)
        uni.showToast({ title: '已删除', icon: 'success' })
        load()
      } catch (e: any) {
        uni.showToast({ title: e?.message || '删除失败', icon: 'none' })
      }
    },
  })
}

function goPlans(gid: number) {
  uni.setStorageSync('studyleaf_selected_goal', gid)
  uni.switchTab({ url: '/pages/plans/index' })
}

onShow(load)
onPullDownRefresh(async () => {
  await load()
  uni.stopPullDownRefresh()
})
</script>

<template>
  <view class="page" :class="themeClass">
    <view class="head">
      <text class="head-title">学习目标（{{ goals.length }}）</text>
      <text class="head-btn" @click="showCreate = true">+ 新建目标</text>
    </view>

    <view v-if="goals.length === 0" class="card empty">还没有目标。点右上角「新建目标」，再上传资料，就能让 AI 生成按天计划。</view>

    <view v-for="g in goals" :key="g.id" class="card">
      <view class="g-top">
        <text class="g-title">{{ g.title }}</text>
        <text class="g-del" @click="remove(g)">删除</text>
      </view>
      <view v-if="g.description" class="g-desc">{{ g.description }}</view>
      <view class="g-meta">每天 {{ g.daily_minutes }} 分钟 · {{ g.start_date || '未设开始' }} 至 {{ g.end_date || '未设结束' }}</view>
      <view class="g-prog">
        <text class="prog-num">{{ countDone(g.id).done }} / {{ countDone(g.id).total }} 项任务</text>
        <view class="prog-bar"><view class="prog-fill" :style="{ width: (countDone(g.id).total ? Math.round(countDone(g.id).done / countDone(g.id).total * 100) : 0) + '%' }"></view></view>
      </view>
      <view class="g-actions">
        <text class="link" @click="goPlans(g.id)">查看计划与任务 ›</text>
        <text class="link" @click="uni.navigateTo({ url: '/pages/reviews/index?goal=' + g.id })">阶段复盘 ›</text>
      </view>
    </view>

    <view v-if="showCreate" class="mask" @click="showCreate = false">
      <view class="sheet" @click.stop>
        <view class="sheet-head"><text>新建学习目标</text><text class="close" @click="showCreate = false">关闭</text></view>
        <input v-model="form.title" class="s-input" placeholder="例如：Python 从入门到实战" placeholder-class="ph" />
        <textarea v-model="form.description" class="s-text" placeholder="目标说明（可选）" placeholder-class="ph" />
        <view class="row">
          <text>每天投入（分钟）</text>
          <input v-model.number="form.daily_minutes" type="number" class="num" />
        </view>
        <view class="row"><text>开始日期</text><picker mode="date" :value="form.start_date || today" @change="(e:any) => form.start_date = e.detail.value"><text class="pick">{{ form.start_date || '选择' }}</text></picker></view>
        <view class="row"><text>结束日期</text><picker mode="date" :value="form.end_date || today" @change="(e:any) => form.end_date = e.detail.value"><text class="pick">{{ form.end_date || '选择' }}</text></picker></view>
        <button class="s-btn" :disabled="saving" @click="create">{{ saving ? '创建中…' : '创建目标' }}</button>
      </view>
    </view>
  </view>
</template>

<style scoped>
.page { min-height: 100vh; padding: 24rpx 24rpx 60rpx; }
.head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20rpx; }
.head-title { font-size: 32rpx; font-weight: 700; color: var(--ink); }
.head-btn { font-size: 25rpx; color: var(--accent); padding: 10rpx 20rpx; border: 1rpx solid var(--accent-7); border-radius: 12rpx; background: var(--paper); }
.card { background: var(--paper); border: 1rpx solid var(--line); border-radius: 22rpx; padding: 26rpx 24rpx; margin-bottom: 20rpx; }
.empty { font-size: 24rpx; color: var(--t3); line-height: 1.6; }
.g-top { display: flex; justify-content: space-between; align-items: center; gap: 12rpx; }
.g-title { flex: 1; font-size: 29rpx; font-weight: 700; color: var(--ink); }
.g-del { font-size: 22rpx; color: var(--danger); }
.g-desc { margin-top: 10rpx; font-size: 23rpx; color: var(--t2); line-height: 1.6; }
.g-meta { margin-top: 10rpx; font-size: 21rpx; color: var(--t3); }
.g-prog { margin-top: 16rpx; }
.prog-num { font-size: 22rpx; color: var(--accent); }
.prog-bar { margin-top: 8rpx; height: 10rpx; background: var(--line-soft); border-radius: 6rpx; overflow: hidden; }
.prog-fill { height: 100%; background: var(--accent); }
.g-actions { display: flex; justify-content: space-between; margin-top: 16rpx; padding-top: 14rpx; border-top: 1rpx solid var(--line-faint); }
.link { font-size: 23rpx; color: var(--accent); }
.mask { position: fixed; left: 0; right: 0; top: 0; bottom: 0; background: rgba(61,52,40,0.45); display: flex; align-items: flex-end; z-index: 100; }
.sheet { width: 100%; max-height: 86vh; overflow-y: auto; background: var(--paper); border-radius: 28rpx 28rpx 0 0; padding: 32rpx 30rpx 50rpx; }
.sheet-head { display: flex; justify-content: space-between; font-size: 31rpx; font-weight: 700; color: var(--ink); margin-bottom: 22rpx; }
.close { font-size: 24rpx; font-weight: 400; color: var(--accent); }
.s-input, .s-text { width: 100%; background: var(--bg); border: 1rpx solid var(--line); border-radius: 12rpx; padding: 18rpx 20rpx; font-size: 26rpx; margin-bottom: 16rpx; }
.s-input { height: 78rpx; }
.s-text { height: 130rpx; }
.ph { color: var(--placeholder); }
.row { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16rpx; font-size: 24rpx; color: var(--t2); }
.num { width: 140rpx; height: 64rpx; padding: 0 16rpx; background: var(--bg); border: 1rpx solid var(--line); border-radius: 10rpx; }
.pick { color: var(--accent); }
.s-btn { margin-top: 12rpx; width: 100%; height: 82rpx; line-height: 82rpx; background: var(--accent); color: var(--paper); border-radius: 14rpx; font-size: 28rpx; }
</style>

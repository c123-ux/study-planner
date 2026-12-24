<script setup lang="ts">
import { useThemePage } from '../../utils/theme'
import { flattenHtml } from '../../utils/htmlParser'
import { ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { api, type KnowledgePoint } from '../../utils/api'
import { renderMd } from '../../utils/markdown'
import AiLoading from '../../components/AiLoading.vue'
const { themeClass } = useThemePage()
const blocks = (s: string) => flattenHtml(s)

const pointId = ref(0)
const point = ref<KnowledgePoint | null>(null)
const explain = ref<any>(null)
const explaining = ref(false)
const showAnswers = ref<boolean[]>([])
const note = ref('')
const status = ref('')
const saving = ref(false)
const timer = ref<any>(null)

async function load() {
  try {
    const [list, pr, ti] = await Promise.all([
      api.knowledge().catch(() => []),
      api.learnProgress().catch(() => []),
      api.timerCurrent().catch(() => null),
    ])
    point.value = list.find((p) => p.id === pointId.value) || null
    const rec = pr.find((p) => p.knowledge_point_id === pointId.value)
    status.value = rec?.status || ''
    note.value = rec?.note || ''
    timer.value = ti
    if (rec?.last_explain) {
      try { explain.value = JSON.parse(rec.last_explain) } catch { /* ignore */ }
    }
  } catch (e: any) {
    uni.showToast({ title: e?.message || '加载失败', icon: 'none' })
  }
}

async function generate() {
  if (explaining.value) return
  explaining.value = true
  try {
    const res = await api.explain(pointId.value)
    if (res.ok) {
      explain.value = res
      showAnswers.value = []
    } else {
      uni.showToast({ title: res.message || '讲解失败', icon: 'none' })
    }
  } catch (e: any) {
    uni.showToast({ title: e?.message || '讲解失败', icon: 'none' })
  } finally {
    explaining.value = false
  }
}

async function saveProgress(st: 'learning' | 'mastered') {
  if (saving.value) return
  saving.value = true
  try {
    await api.saveLearnProgress({ knowledge_point_id: pointId.value, status: st, note: note.value })
    status.value = st
    uni.showToast({ title: st === 'mastered' ? '已标为掌握' : '已保存进度', icon: 'success' })
  } catch (e: any) {
    uni.showToast({ title: e?.message || '保存失败', icon: 'none' })
  } finally {
    saving.value = false
  }
}

async function toggleTimer() {
  try {
    if (timer.value) {
      await api.timerStop()
      timer.value = null
      uni.showToast({ title: '已结束计时', icon: 'none' })
    } else {
      timer.value = await api.timerStart({ knowledge_point_id: pointId.value })
      uni.showToast({ title: '已开始计时', icon: 'success' })
    }
  } catch (e: any) {
    uni.showToast({ title: e?.message || '操作失败', icon: 'none' })
  }
}

onLoad((q: any) => {
  pointId.value = Number(q.id || 0)
  load()
})
</script>

<template>
  <view class="page" :class="themeClass">
    <template v-if="point">
      <view class="card">
        <view class="title">{{ point.title }}</view>
        <view class="meta">重要度 {{ point.importance }} / 5 · {{ status === 'mastered' ? '已掌握' : status === 'learning' ? '学习中' : '未开始' }}</view>
        <view v-if="point.source_excerpt" class="quote">{{ point.source_excerpt }}</view>
        <view v-if="point.summary" class="summary">{{ point.summary }}</view>
        <button class="btn ghost" @click="toggleTimer">{{ timer ? '结束真实计时' : '开始真实计时' }}</button>
      </view>

      <view class="card">
        <view class="card-title">
          <text>AI 讲解与自测</text>
          <text class="link" @click="generate">{{ explain ? '重新讲解' : '生成讲解' }}</text>
        </view>
        <view v-if="explaining" class="exp-box"><AiLoading :detail="'AI 正在讲解这个知识点并出题'" /></view>
        <view v-else-if="explain" class="exp-box">
          <view class="sec-label">白话讲解</view>
          <view class="exp-text"><view v-for="(b, bi) in blocks(renderMd(explain.explanation))" :key="bi" :style="b.style"><template v-for="(p, pi) in b.parts" :key="pi"><text v-if="p.tag === 'text'" :style="p.style">{{ p.text }}</text><view v-else class="rv-br"></view></template></view></view>
          <template v-if="(explain.examples || []).length">
            <view class="sec-label">举个例子</view>
            <view v-for="(e, i) in explain.examples" :key="i" class="exp-item"><view v-for="(b, bi) in blocks(renderMd((i + 1) + '. ' + e))" :key="bi" :style="b.style"><template v-for="(p, pi) in b.parts" :key="pi"><text v-if="p.tag === 'text'" :style="p.style">{{ p.text }}</text><view v-else class="rv-br"></view></template></view></view>
          </template>
          <template v-if="(explain.quiz || []).length">
            <view class="sec-label">自测一下</view>
            <view v-for="(q, i) in explain.quiz" :key="i" class="quiz">
              <view class="quiz-q"><view v-for="(b, bi) in blocks(renderMd((i + 1) + '. ' + q.question))" :key="bi" :style="b.style"><template v-for="(p, pi) in b.parts" :key="pi"><text v-if="p.tag === 'text'" :style="p.style">{{ p.text }}</text><view v-else class="rv-br"></view></template></view></view>
              <view class="quiz-tools">
                <view v-if="showAnswers[i] && q.hint" class="hint"><view v-for="(b, bi) in blocks(renderMd('提示：' + q.hint))" :key="bi" :style="b.style"><template v-for="(p, pi) in b.parts" :key="pi"><text v-if="p.tag === 'text'" :style="p.style">{{ p.text }}</text><view v-else class="rv-br"></view></template></view></view>
                <text class="link" @click="showAnswers[i] = !showAnswers[i]">{{ showAnswers[i] ? '收起答案' : '查看答案' }}</text>
              </view>
              <view v-if="showAnswers[i]" class="quiz-a"><view v-for="(b, bi) in blocks(renderMd(q.answer))" :key="bi" :style="b.style"><template v-for="(p, pi) in b.parts" :key="pi"><text v-if="p.tag === 'text'" :style="p.style">{{ p.text }}</text><view v-else class="rv-br"></view></template></view></view>
            </view>
          </template>
        </view>
        <view v-else class="empty">点右上角「生成讲解」，让 AI 用大白话讲透这个知识点并出几道自测题。</view>
      </view>

      <view class="card">
        <view class="card-title"><text>我的笔记与进度</text></view>
        <textarea v-model="note" class="note" placeholder="用自己的话写一遍，记得更牢" placeholder-class="ph" />
        <view class="btns">
          <button class="btn" :disabled="saving" @click="saveProgress('learning')">标记学习中</button>
          <button class="btn primary" :disabled="saving" @click="saveProgress('mastered')">标为已掌握</button>
        </view>
      </view>
    </template>
    <view v-else class="card empty">没有找到这个知识点</view>
  </view>
</template>

<style scoped>
.page { min-height: 100vh; padding: 24rpx 24rpx 60rpx; }
.card { background: var(--paper); border: 1rpx solid var(--line); border-radius: 22rpx; padding: 26rpx 24rpx; margin-bottom: 22rpx; }
.title { font-size: 32rpx; font-weight: 700; color: var(--ink); }
.meta { font-size: 22rpx; color: var(--t3); margin-top: 8rpx; }
.quote { margin-top: 18rpx; padding: 16rpx 20rpx; background: var(--bg); border-left: 4rpx solid var(--accent); border-radius: 8rpx; font-size: 23rpx; color: var(--t2); line-height: 1.6; }
.summary { margin-top: 16rpx; font-size: 24rpx; color: var(--ink); line-height: 1.7; }
.card-title { display: flex; justify-content: space-between; align-items: center; font-size: 29rpx; font-weight: 600; color: var(--ink); margin-bottom: 16rpx; }
.link { font-size: 23rpx; color: var(--accent); }
.exp-box { padding-top: 8rpx; }
.sec-label { font-size: 23rpx; font-weight: 600; color: var(--accent); margin: 20rpx 0 10rpx; }
.exp-text, .exp-item { font-size: 24rpx; color: var(--ink); line-height: 1.75; }
.exp-item { margin-bottom: 10rpx; }
.quiz { margin-bottom: 18rpx; padding-top: 12rpx; border-top: 1rpx solid var(--line-faint); }
.quiz-q { font-size: 24rpx; font-weight: 600; color: var(--ink); }
.quiz-tools { display: flex; justify-content: space-between; margin-top: 8rpx; }
.hint { font-size: 21rpx; color: var(--t3); }
.quiz-a { margin-top: 8rpx; padding: 12rpx 16rpx; background: var(--done-wash); border-radius: 10rpx; font-size: 23rpx; color: var(--dot-done); line-height: 1.6; }
.empty { font-size: 24rpx; color: var(--t3); line-height: 1.6; }
.note { width: 100%; height: 160rpx; padding: 18rpx 20rpx; background: var(--bg); border: 1rpx solid var(--line); border-radius: 12rpx; font-size: 24rpx; }
.ph { color: var(--placeholder); }
.btns { display: flex; gap: 16rpx; margin-top: 20rpx; }
.btn { flex: 1; height: 74rpx; line-height: 74rpx; background: var(--paper); color: var(--accent); border: 1rpx solid var(--accent-7); border-radius: 14rpx; font-size: 26rpx; }
.btn.ghost { margin-top: 18rpx; width: 100%; }
.btn.primary { background: var(--accent); color: var(--paper); border-color: var(--accent); }
</style>

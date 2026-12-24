<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useDataSync } from '../utils/dataSync'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { goalApi, statsApi } from '../api'
import type { DeletePreviewOut, GoalOut, StatsOut } from '../api/types'
import PlanTab from '../components/PlanTab.vue'
import MaterialTab from '../components/MaterialTab.vue'
import CheckinTab from '../components/CheckinTab.vue'
import ReviewTab from '../components/ReviewTab.vue'

const route = useRoute()
const router = useRouter()

const goalId = computed(() => Number(route.params.id))
const loading = ref(true)
const goal = ref<GoalOut | null>(null)
const stats = ref<StatsOut | null>(null)
const activeTab = ref('plan')
const tabKey = ref(0)

const statusMeta: Record<string, { label: string; type: 'primary' | 'success' | 'info' }> = {
  active: { label: '进行中', type: 'primary' },
  done: { label: '已完成', type: 'success' },
  archived: { label: '已归档', type: 'info' },
}

const subtitle = computed(() => {
  const g = goal.value
  if (!g) return ''
  const range = g.start_date && g.end_date ? `${g.start_date} → ${g.end_date}` : '未设定起止日期'
  return `${range} · 每天 ${g.daily_minutes} 分钟`
})

async function load(silent = false) {
  if (!silent) loading.value = true
  try {
    goal.value = await goalApi.get(goalId.value)
    stats.value = await statsApi.overview(goalId.value).catch(() => null)
  } catch {
    if (!silent) goal.value = null
  } finally {
    if (!silent) loading.value = false
  }
}

function onChanged() {
  statsApi.overview(goalId.value).then((s) => (stats.value = s)).catch(() => {})
}

async function removeGoal() {
  if (!goal.value) return
  let preview: DeletePreviewOut
  try {
    preview = await goalApi.previewDelete(goal.value.id)
  } catch {
    return
  }
  const w = preview.would_delete || {}
  let text = `删除「${preview.goal_title}」会连带删掉：任务 ${w.task ?? 0} 个、打卡 ${w.checkin ?? 0} 条、复盘 ${w.review ?? 0} 份、资料 ${w.material ?? 0} 份、知识点 ${w.knowledge_point ?? 0} 条、计划 ${w.plan ?? 0} 份。`
  if (preview.checked_in_tasks > 0) {
    text += `\n其中 ${preview.checked_in_tasks} 个任务已经有打卡记录，删掉不可恢复。`
  }
  try {
    await ElMessageBox.confirm(text, '删除前先确认', {
      confirmButtonText: '确认删除',
      cancelButtonText: '再想想',
      type: 'warning',
      customStyle: { whiteSpace: 'pre-line' },
    })
  } catch {
    return
  }
  try {
    await goalApi.remove(goal.value.id)
    ElMessage.success('已删除')
    router.replace('/goals')
  } catch {
    /* ignore */
  }
}

async function markGoalDone() {
  if (!goal.value) return
  const next = goal.value.status === 'done' ? 'active' : 'done'
  try {
    goal.value = await goalApi.update(goal.value.id, { status: next })
    ElMessage.success(next === 'done' ? '目标已标记完成' : '目标已恢复进行中')
  } catch {
    /* ignore */
  }
}

onMounted(() => load())
// 管理员改动了方向/内置资料等：目标详情及四个标签页一起自动刷新
useDataSync(async () => {
  await load(true)
  tabKey.value += 1
})
</script>

<template>
  <div v-loading="loading">
    <template v-if="goal">
      <!-- 顶部 -->
      <div class="detail-head">
        <div class="head-left">
          <el-button text :icon="'ArrowLeft'" class="back-btn" @click="router.push('/goals')">
            返回
          </el-button>
          <div>
            <div class="title-line">
              <h1 class="goal-title">{{ goal.title }}</h1>
              <el-tag :type="statusMeta[goal.status]?.type ?? 'info'" effect="plain" size="small">
                {{ statusMeta[goal.status]?.label ?? goal.status }}
              </el-tag>
            </div>
            <p class="goal-sub">{{ subtitle }}</p>
            <p v-if="goal.description" class="goal-desc">{{ goal.description }}</p>
          </div>
        </div>

        <div class="head-right">
          <div v-if="stats" class="stat-line">
            <span>完成 <b>{{ stats.done_tasks }}</b>/{{ stats.total_tasks }}</span>
            <span class="sep">·</span>
            <span>完成率 <b class="ink">{{ stats.percent }}%</b></span>
            <span class="sep">·</span>
            <span>连续 <b>{{ stats.streak }}</b> 天</span>
          </div>
          <div class="head-btns">
            <el-button size="small" @click="markGoalDone">
              {{ goal.status === 'done' ? '恢复进行中' : '标记完成' }}
            </el-button>
            <el-button size="small" text type="danger" @click="removeGoal">删除目标</el-button>
          </div>
        </div>
      </div>

      <el-progress
        v-if="stats"
        :percentage="stats.percent"
        :stroke-width="5"
        color="var(--accent)"
        :show-text="false"
        class="head-progress"
      />

      <!-- 标签页 -->
      <el-tabs v-model="activeTab" class="detail-tabs">
        <el-tab-pane label="学习计划" name="plan">
          <PlanTab :key="`plan-${tabKey}`" :goal="goal" @changed="onChanged" />
        </el-tab-pane>
        <el-tab-pane label="资料与知识点" name="material">
          <MaterialTab :key="`mat-${tabKey}`" :goal="goal" @changed="onChanged" />
        </el-tab-pane>
        <el-tab-pane label="打卡记录" name="checkin">
          <CheckinTab :key="`ck-${tabKey}`" :goal="goal" @changed="onChanged" />
        </el-tab-pane>
        <el-tab-pane label="AI 复盘" name="review">
          <ReviewTab :key="`rv-${tabKey}`" :goal="goal" @changed="onChanged" />
        </el-tab-pane>
      </el-tabs>
    </template>

    <el-empty v-else-if="!loading" description="目标不存在或已被删除">
      <el-button type="primary" @click="router.push('/goals')">回到我的目标</el-button>
    </el-empty>
  </div>
</template>

<style scoped>
.detail-head {
  display: flex; align-items: flex-start; justify-content: space-between;
  gap: var(--s6); margin-bottom: var(--s3); flex-wrap: wrap;
}
.head-left { display: flex; gap: var(--s2); align-items: flex-start; min-width: 0; }
.back-btn { margin-top: 2px; padding: var(--s1) var(--s2); }
.title-line { display: flex; align-items: center; gap: var(--s2); flex-wrap: wrap; }
.goal-title { font-size: 20px; font-weight: 600; margin: 0; letter-spacing: 0; }
.goal-sub { color: var(--t2); font-size: 14px; margin: var(--s1) 0 0; font-family: var(--font-serif); }
.goal-desc { color: var(--t2); font-size: 14px; margin: var(--s2) 0 0; max-width: 640px; line-height: 1.7; }

.head-right { display: flex; flex-direction: column; align-items: flex-end; gap: var(--s2); }
.stat-line {
  display: flex; align-items: center; gap: var(--s2);
  font-size: 14px; color: var(--t2); font-variant-numeric: tabular-nums;
}
.stat-line b { font-weight: 600; color: var(--ink); }
.stat-line b.ink { color: var(--accent); }
.stat-line .sep { color: var(--line); }
.head-btns { display: flex; gap: var(--s2); }

.head-progress { margin-bottom: var(--s4); }
.detail-tabs :deep(.el-tabs__header) { margin-bottom: var(--s5); }
.detail-tabs :deep(.el-tabs__item) { font-size: 14px; height: 40px; }
.detail-tabs :deep(.el-tabs__item.is-active) { color: var(--accent); font-weight: 600; }
.detail-tabs :deep(.el-tabs__active-bar) { background-color: var(--accent); }
</style>

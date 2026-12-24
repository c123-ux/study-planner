<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { goalApi, knowledgeApi, learnApi, taskApi } from '../api'
import type { GoalOut, KnowledgePointOut, LearnProgressOut, LearnSummaryOut, TaskOut } from '../api/types'
import StudyCard from '../components/StudyCard.vue'
import StudyTimer from '../components/StudyTimer.vue'
import { useDataSync } from '../utils/dataSync'

const router = useRouter()
const route = useRoute()
const loading = ref(true)

const goals = ref<GoalOut[]>([])
const points = ref<KnowledgePointOut[]>([])
const tasks = ref<TaskOut[]>([])
const progress = ref<LearnProgressOut[]>([])
const summary = ref<LearnSummaryOut>({ total_points: 0, mastered_total: 0, mastered_week: 0, learning_total: 0 })

const selectedPoint = ref<KnowledgePointOut | null>(null)
const dialogOpen = ref(false)
const goalFilter = ref<number | null>(null)
const keyword = ref('')

const statusMap = computed(() => new Map(progress.value.map((p) => [p.knowledge_point_id, p.status])))
const studySecondsMap = computed(() => new Map(progress.value.map((p) => [p.knowledge_point_id, p.total_study_seconds ?? 0])))
function studySecondsOf(p: KnowledgePointOut) {
  return studySecondsMap.value.get(p.id) ?? 0
}
const goalName = (id: number) => goals.value.find((g) => g.id === id)?.title ?? `目标 ${id}`

/** 知识点状态三态：未开始 / 学习中 / 已掌握（与统计条口径一致） */
function statusOf(p: KnowledgePointOut) {
  const st = statusMap.value.get(p.id)
  if (st === 'mastered') return 'mastered'
  if (st === 'learning') return 'learning'
  return 'not-started'
}
function statusLabel(st: string) {
  return st === 'mastered' ? '已掌握' : st === 'learning' ? '学习中' : '未开始'
}
/** 有学习记录（生成过讲解）即算已开始，按钮显示「继续学习」 */
function started(p: KnowledgePointOut) {
  return statusMap.value.has(p.id)
}

/** 今天要学的：优先继续学「学习中」的，再按重要程度补未开始的；已掌握的不重复推。
 *  不再依赖任务目标匹配——计划任务与知识点常常挂在不同目标下，旧逻辑会常年空白。 */
const todayPoints = computed(() => {
  const rank = (p: KnowledgePointOut) => {
    const st = statusMap.value.get(p.id)
    if (st === 'mastered') return -1
    if (st === 'learning') return 2
    return 1
  }
  return points.value
    .filter((p) => rank(p) >= 0)
    .sort((a, b) => rank(b) - rank(a) || b.importance - a.importance || a.id - b.id)
    .slice(0, 6)
})

const filteredPoints = computed(() => {
  let list = points.value
  if (goalFilter.value) list = list.filter((p) => p.goal_id === goalFilter.value)
  const kw = keyword.value.trim()
  if (kw) list = list.filter((p) => p.title.includes(kw) || (p.summary || '').includes(kw))
  return list
})

function openStudy(p: KnowledgePointOut) {
  selectedPoint.value = p
  dialogOpen.value = true
}

function askAi(payload: { title: string; note: string }) {
  dialogOpen.value = false
  router.push({
    path: '/chat',
    query: { kp: payload.title, note: payload.note || undefined },
  })
}

const statCounts = computed(() => ({
  total: summary.value.total_points,
  mastered: summary.value.mastered_total,
  learning: summary.value.learning_total,
  notStarted: Math.max(0, summary.value.total_points - summary.value.mastered_total - summary.value.learning_total),
}))

async function load() {
  loading.value = true
  try {
    const [g, p, t, pr, s] = await Promise.all([
      goalApi.list(),
      knowledgeApi.list(),
      taskApi.list().catch(() => [] as TaskOut[]),
      learnApi.progress().catch(() => [] as LearnProgressOut[]),
      learnApi.summary().catch(() => summary.value),
    ])
    goals.value = g
    points.value = p
    tasks.value = t
    progress.value = pr
    summary.value = s
    const gq = Number(route.query.goal)
    if (gq) goalFilter.value = gq
  } catch {
    /* 拦截器已提示 */
  } finally {
    loading.value = false
  }
}

onMounted(load)
useDataSync(() => load())
</script>

<template>
  <div v-loading="loading">
    <div class="sp-page-head">
      <div>
        <h1 class="sp-page-title">学习中心</h1>
        <p class="sp-page-desc">把知识点真正学懂：原文 → 讲解 → 自测 → 笔记 → 掌握</p>
      </div>
      <el-button text @click="router.push('/materials')">去资料与知识点 →</el-button>
    </div>

    <div class="stat-strip">
      <div class="stat"><b>{{ statCounts.total }}</b><span>知识点总数</span></div>
      <div class="stat"><b>{{ statCounts.mastered }}</b><span>已掌握</span></div>
      <div class="stat"><b>{{ statCounts.learning }}</b><span>学习中</span></div>
      <div class="stat"><b>{{ statCounts.notStarted }}</b><span>未开始</span></div>
    </div>

    <StudyTimer
      variant="card"
      :knowledge-point-id="todayPoints[0]?.id ?? null"
      :task-id="tasks.find((t) => t.status === 'pending')?.id ?? null"
      @changed="load"
    />

    <section class="sp-card today-block">
      <div class="sp-card-title">
        <span>今天要学的</span>
        <span class="sp-muted">优先继续学「学习中」的，再按重要程度推荐</span>
      </div>
      <div v-if="todayPoints.length" class="today-list">
          <div v-for="p in todayPoints" :key="p.id" class="today-item">
            <div class="ti-main">
              <span class="ti-title">{{ p.title }}</span>
              <span class="ti-goal">{{ goalName(p.goal_id) }}</span>
              <span v-if="p.summary" class="ti-summary">{{ p.summary }}</span>
            </div>
            <el-button type="primary" size="small" @click="openStudy(p)">
              {{ started(p) ? '继续学习' : '开始学习' }}
            </el-button>
          </div>
      </div>
      <el-empty v-else description="还没有知识点，先去资料库上传资料并提取知识点" :image-size="70">
        <el-button type="primary" @click="router.push('/materials')">去资料库</el-button>
      </el-empty>
    </section>

    <section class="sp-card all-block">
      <div class="sp-card-title"><span>全部知识点</span></div>
      <div class="filters">
        <el-select v-model="goalFilter" placeholder="全部目标" clearable style="width: 260px">
          <el-option v-for="g in goals" :key="g.id" :label="g.title" :value="g.id" />
        </el-select>
        <el-input v-model="keyword" placeholder="搜索知识点" clearable style="width: 240px" :prefix-icon="'Search'" />
      </div>
      <div v-if="filteredPoints.length" class="pt-list">
          <div v-for="p in filteredPoints" :key="p.id" class="pt-row">
            <div class="pt-info">
              <span class="pt-title">{{ p.title }}</span>
              <span class="pt-status" :class="statusOf(p)">
                {{ statusLabel(statusOf(p)) }}
              </span>
              <span v-if="studySecondsOf(p) > 0" class="pt-study-time">已学 {{ Math.floor(studySecondsOf(p) / 60) }} 分钟</span>
              <span v-if="p.summary" class="pt-summary">{{ p.summary }}</span>
            </div>
            <el-button size="small" @click="openStudy(p)">
              {{ started(p) ? '继续学习' : '开始学习' }}
            </el-button>
          </div>
      </div>
      <el-empty v-else description="还没有知识点，先去上传资料并提取" :image-size="70" />
    </section>

    <StudyCard
      v-model="dialogOpen"
      :point="selectedPoint"
      @changed="load"
      @ask="askAi"
    />
  </div>
</template>

<style scoped>
.stat-strip {
  display: grid; grid-template-columns: repeat(4, 1fr);
  background: var(--paper); border: 1px solid var(--line); border-radius: var(--r-card);
  padding: 14px 0; margin-bottom: var(--s4);
}
.stat { position: relative; text-align: center; }
.stat + .stat::before { content: ''; position: absolute; left: 0; top: 4px; bottom: 4px; width: 1px; background: var(--line-soft); }
.stat b { display: block; font-family: var(--font-sans); font-size: 22px; font-weight: 600; line-height: 1.25; color: var(--ink); font-variant-numeric: lining-nums tabular-nums; }
.stat span { font-size: 12px; color: var(--t3); }
.today-block { margin-bottom: var(--s4); }
.today-list { display: flex; flex-direction: column; }
.today-item {
  display: flex; align-items: center; gap: var(--s4);
  padding: 11px 12px; border-bottom: 1px solid var(--line-soft);
  position: relative;
}
.today-item:last-child { border-bottom: none; }
.today-item::before { content: ''; position: absolute; left: 0; top: 0; bottom: 0; width: 2px; background: var(--accent); }
.ti-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.ti-title { font-family: var(--font-serif); font-size: 14px; font-weight: 600; color: var(--ink); }
.ti-goal { font-size: 11px; color: var(--accent); }
.ti-summary { font-size: 12px; color: var(--t2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.filters { display: flex; gap: var(--s3); margin-bottom: var(--s3); flex-wrap: wrap; }
.pt-list { display: flex; flex-direction: column; }
.pt-row {
  display: flex; align-items: center; gap: var(--s4);
  padding: 11px 2px; border-bottom: 1px solid var(--line-soft);
}
.pt-row:last-child { border-bottom: none; }
.pt-info { flex: 1; min-width: 0; display: flex; align-items: center; gap: var(--s2); flex-wrap: wrap; }
.pt-title { font-size: 14px; font-weight: 600; color: var(--ink); }
.pt-status { font-size: 11px; padding: 1px 8px; border-radius: 999px; border: 1px solid var(--line); color: var(--t3); }
.pt-status.mastered { color: var(--dot-done); border-color: var(--dot-done); background: var(--done-wash); }
.pt-status.learning { color: var(--accent); border-color: var(--accent); background: var(--accent-soft); }
.pt-status.not-started { color: var(--t3); border-color: var(--line); background: var(--paper-soft); }
.pt-study-time { font-size: 11px; color: var(--accent); font-variant-numeric: lining-nums tabular-nums; }
.pt-summary { flex-basis: 100%; font-size: 12px; color: var(--t2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
@media (max-width: 760px) { .stat-strip { grid-template-columns: repeat(2, 1fr); } .stat:nth-child(3)::before { display: none; } }
</style>

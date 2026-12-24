<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { goalApi, planApi, studyTimerApi, taskApi } from '../api'
import type { GoalOut, PlanOut, StudySummaryOut, TaskOut, TaskStatus } from '../api/types'
import { useDataSync } from '../utils/dataSync'
import AiLoading from '../components/AiLoading.vue'

const router = useRouter()
const loading = ref(false)
const goals = ref<GoalOut[]>([])
const goalId = ref<number | null>(null)
const plans = ref<PlanOut[]>([])
const activePlanId = ref<number | null>(null)
const tasks = ref<TaskOut[]>([])
const taskFilter = ref<'all' | 'pending' | 'done'>('all')
const generating = ref(false)
const genDays = ref(60)
const genMinutes = ref(90)
const studySummary = ref<StudySummaryOut | null>(null)

/** 每条任务的实际学习分钟（来自真实计时） */
function actualMinutes(taskId: number): number {
  const sec = studySummary.value?.by_task[String(taskId)] ?? 0
  return Math.round(sec / 60)
}

async function loadSummary() {
  studySummary.value = await studyTimerApi.summary(goalId.value).catch(() => null)
}

/** 在本页直接生成计划，生成后原地展示，不跳目标详情 */
async function generateHere() {
  if (goalId.value == null || generating.value) return
  generating.value = true
  try {
    await planApi.generate(goalId.value, genDays.value, null, true)
    ElMessage.success('学习计划已生成')
    await loadPlans()
    await loadSummary()
  } catch {
    /* 拦截器已提示 */
  } finally {
    generating.value = false
  }
}

const todayStr = new Date().toISOString().slice(0, 10)

const activePlan = computed(() => plans.value.find((p) => p.id === activePlanId.value) ?? null)

/** 计划总览：天数、平均时长、完成进度 */
const overview = computed(() => {
  const t = tasks.value
  const total = t.length
  const done = t.filter((x) => x.status === 'done').length
  const minutes = t.reduce((s, x) => s + (x.est_minutes || 0), 0)
  const actual = Math.round((studySummary.value?.total_seconds ?? 0) / 60)
  return {
    total,
    done,
    percent: total ? Math.round((done / total) * 100) : 0,
    avg: total ? Math.round(minutes / total) : 0,
    estimated: minutes,
    actual,
  }
})

const visibleTasks = computed(() => {
  if (taskFilter.value === 'pending') return tasks.value.filter((t) => t.status !== 'done')
  if (taskFilter.value === 'done') return tasks.value.filter((t) => t.status === 'done')
  return tasks.value
})

async function loadGoals() {
  goals.value = await goalApi.list().catch(() => [] as GoalOut[])
  if (goals.value.length && goalId.value == null) {
    goalId.value = goals.value[0].id
    genMinutes.value = goals.value[0].daily_minutes || 90
  } else if (!goals.value.length) {
    plans.value = []
    tasks.value = []
    activePlanId.value = null
  }
}

async function loadPlans() {
  if (goalId.value == null) return
  loading.value = true
  try {
    plans.value = await planApi.list({ goal_id: goalId.value })
    activePlanId.value = plans.value[0]?.id ?? null
    await Promise.all([loadTasks(), loadSummary()])
  } catch {
    plans.value = []
    tasks.value = []
    activePlanId.value = null
  } finally {
    loading.value = false
  }
}

async function loadTasks() {
  if (activePlanId.value == null) {
    tasks.value = []
    return
  }
  tasks.value = await planApi
    .get(activePlanId.value)
    .then((p) => p.tasks)
    .catch(() => [] as TaskOut[])
}

function rowClass({ row }: { row: TaskOut }) {
  const cls: string[] = []
  if (row.task_date === todayStr) cls.push('row-current')
  if (row.status === 'done') cls.push('row-done')
  return cls.join(' ')
}

async function setStatus(row: TaskOut, status: TaskStatus) {
  try {
    await taskApi.setStatus(row.id, status)
    row.status = status
    ElMessage.success(status === 'done' ? '已标记完成' : '已标记跳过')
  } catch {
    /* 拦截器已提示 */
  }
}

watch(goalId, (id) => {
  const g = goals.value.find((x) => x.id === id)
  if (g) genMinutes.value = g.daily_minutes || 90
  void loadPlans()
})
watch(activePlanId, loadTasks)
onMounted(async () => {
  await loadGoals()
  if (goalId.value != null) await loadPlans()
})

useDataSync(async () => {
  await loadGoals()
  if (goalId.value != null) await loadPlans()
})

function statusLabel(s: TaskStatus): string {
  return { pending: '待完成', done: '已完成', skipped: '已跳过' }[s] ?? s
}
</script>

<template>
  <div v-loading="loading">
    <div class="sp-page-head">
      <div>
        <h1 class="sp-page-title">学习计划</h1>
        <p class="sp-page-desc">按目标查看 AI 生成的分日计划、验收方式与完成情况</p>
      </div>
      <div class="head-actions">
        <el-select v-model="goalId" placeholder="选择目标" style="width: 280px" @change="loadPlans">
          <el-option v-for="g in goals" :key="g.id" :label="g.title" :value="g.id" />
        </el-select>
        <el-button @click="router.push('/goals')">管理目标</el-button>
      </div>
    </div>

    <div v-if="!goals.length" class="sp-card">
      <el-empty description="还没有目标，先去创建一个目标">
        <el-button type="primary" @click="router.push('/goals')">去创建目标</el-button>
      </el-empty>
    </div>

    <template v-else>
      <!-- 没有计划：在本页直接生成，不再跳目标详情 -->
      <div v-if="goalId != null && plans.length === 0" class="gen-panel">
        <div class="gen-main">
          <AiLoading v-if="generating" :detail="'AI 正在排每天的学习任务'" />
          <template v-else>
            <b>「{{ goals.find((g) => g.id === goalId)?.title }}」还没有学习计划</b>
            <p>AI 会依据这个目标的资料和知识点，生成一份按天排好的计划，生成后这里直接展示。</p>
            <div class="gen-fields">
              <label>计划天数</label>
              <el-input-number v-model="genDays" :min="1" :max="365" size="small" controls-position="right" />
              <label>每天投入（分钟）</label>
              <el-input-number v-model="genMinutes" :min="10" :max="480" :step="10" size="small" controls-position="right" />
              <el-button type="primary" @click="generateHere">生成学习计划</el-button>
            </div>
          </template>
        </div>
      </div>

      <template v-else>
        <!-- 计划总览 -->
        <div v-if="activePlan" class="overview">
          <div class="ov-main">
            <b class="ov-title">{{ activePlan.title }}</b>
            <span class="ov-sub">
              共 {{ overview.total }} 天 · {{ overview.done }} / {{ overview.total }} 已完成
            </span>
            <span class="time-split">
              <em>预计学习 <b>{{ overview.estimated }}</b> 分钟</em>
              <i></i>
              <em>实际学习 <b>{{ overview.actual }}</b> 分钟</em>
            </span>
          </div>
          <div class="ov-progress">
            <span class="ov-num">{{ overview.percent }}%</span>
            <span class="ov-bar"><i :style="{ width: overview.percent + '%' }" /></span>
          </div>
        </div>

        <!-- 多份计划时切换 -->
        <div v-if="plans.length > 1" class="plan-switch">
          <el-radio-group v-model="activePlanId" @change="loadTasks">
            <el-radio-button v-for="p in plans" :key="p.id" :value="p.id">
              #{{ p.id }} · {{ p.tasks?.length ?? 0 }} 天
            </el-radio-button>
          </el-radio-group>
        </div>

        <div class="sp-card">
          <div class="sp-card-title">
            <span>{{ activePlan?.title }}</span>
            <div class="list-tools">
              <el-radio-group v-model="taskFilter" size="small">
                <el-radio-button value="all">全部 {{ overview.total }}</el-radio-button>
                <el-radio-button value="pending">待完成 {{ overview.total - overview.done }}</el-radio-button>
                <el-radio-button value="done">已完成 {{ overview.done }}</el-radio-button>
              </el-radio-group>
              <el-button size="small" @click="router.push(`/learn?goal=${goalId}`)">去学习</el-button>
            </div>
          </div>

          <el-table :data="visibleTasks" size="default" stripe style="width: 100%" :row-class-name="rowClass">
            <el-table-column label="天数" width="96" align="center">
              <template #default="{ row }">
                <span class="day-cell">D{{ row.day_index }}<i>{{ row.task_date?.slice(5) ?? '—' }}</i></span>
              </template>
            </el-table-column>
            <el-table-column prop="title" label="学习内容" min-width="180" />
            <el-table-column prop="content" label="详情" min-width="220" show-overflow-tooltip>
              <template #default="{ row }">{{ row.content || '—' }}</template>
            </el-table-column>
            <el-table-column prop="acceptance" label="验收方式" min-width="220" show-overflow-tooltip>
              <template #default="{ row }">{{ row.acceptance || '—' }}</template>
            </el-table-column>
            <el-table-column prop="est_minutes" label="预计" width="80" align="center">
              <template #default="{ row }">{{ row.est_minutes }} 分钟</template>
            </el-table-column>
            <el-table-column label="实际" width="80" align="center">
              <template #default="{ row }">
                <span :class="actualMinutes(row.id) > 0 ? 'actual-on' : 'actual-off'">{{ actualMinutes(row.id) }} 分钟</span>
              </template>
            </el-table-column>
            <el-table-column prop="status" label="状态" width="100" align="center">
              <template #default="{ row }">
                <el-tag :type="row.status === 'done' ? 'success' : row.status === 'skipped' ? 'info' : 'warning'" effect="plain" size="small">
                  {{ statusLabel(row.status) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="130" align="center" fixed="right">
              <template #default="{ row }">
                <el-button
                  v-if="row.status !== 'done'"
                  text
                  size="small"
                  type="primary"
                  @click="setStatus(row, 'done')"
                >完成</el-button>
                <el-button v-else text size="small" @click="setStatus(row, 'pending')">恢复</el-button>
                <el-button v-if="row.status !== 'skipped'" text size="small" @click="setStatus(row, 'skipped')">跳过</el-button>
              </template>
            </el-table-column>
          </el-table>

          <el-empty
            v-if="visibleTasks.length === 0"
            :description="taskFilter === 'done' ? '还没有完成的任务' : taskFilter === 'pending' ? '没有待完成的任务' : '这份计划还没有任务'"
            :image-size="70"
          />

          <div class="plan-foot">
            <el-button @click="router.push(`/checkins?goal=${goalId}`)">去打卡</el-button>
            <el-button type="primary" plain @click="router.push(`/goals/${goalId}`)">在目标详情里管理计划</el-button>
          </div>
        </div>
      </template>
    </template>
  </div>
</template>

<script lang="ts">
export default { name: 'PlansView' }
</script>

<style scoped>
.head-actions { display: flex; gap: var(--s2); align-items: center; flex-wrap: wrap; }
.empty-title { font-weight: 600; color: var(--ink); margin: 0 0 4px; }

/* 本页直接生成计划 */
.gen-panel {
  background: var(--accent-soft); border: 1px solid var(--accent);
  border-radius: var(--r-card); padding: 22px 24px; margin-bottom: var(--s4);
}
.gen-main b { font-size: 15px; }
.gen-main p { font-size: 12.5px; color: var(--t2); margin: 6px 0 14px; }
.gen-fields { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.gen-fields label { font-size: 12px; color: var(--t2); }
.time-split { display: flex; align-items: center; gap: 12px; margin-top: 5px; }
.time-split em { font-style: normal; font-size: 12px; color: var(--t2); }
.time-split em b { color: var(--accent); font-size: 14px; font-variant-numeric: lining-nums tabular-nums; }
.time-split i { width: 1px; height: 12px; background: var(--line); }
.actual-on { color: var(--accent); font-weight: 600; }
.actual-off { color: var(--t3); }

/* 计划总览 */
.overview {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--s4);
  flex-wrap: wrap;
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--r-card);
  padding: 16px 20px;
  margin-bottom: var(--s4);
}
.ov-main { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.ov-title { font-family: var(--font-serif); font-size: 16px; font-weight: 600; color: var(--ink); }
.ov-sub { font-size: 12px; color: var(--t3); font-variant-numeric: tabular-nums; }
.ov-progress { display: flex; align-items: center; gap: 10px; }
.ov-num {
  font-family: var(--font-sans);
  font-size: 22px;
  font-weight: 600;
  color: var(--accent);
  font-variant-numeric: lining-nums tabular-nums;
  min-width: 48px;
  text-align: right;
}
.ov-bar { display: block; width: 220px; height: 5px; border-radius: 3px; background: var(--line-soft); overflow: hidden; }
.ov-bar i { display: block; height: 100%; border-radius: 3px; background: var(--accent); }

.plan-switch { margin-bottom: var(--s4); }

.list-tools { display: flex; align-items: center; gap: var(--s3); flex-wrap: wrap; }
.plan-foot { margin-top: var(--s4); display: flex; justify-content: flex-end; gap: var(--s2); }

.day-cell {
  display: flex;
  flex-direction: column;
  align-items: center;
  line-height: 1.4;
  font-family: var(--font-sans);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  font-variant-numeric: lining-nums tabular-nums;
}
.day-cell i { font-style: normal; font-size: 10px; color: var(--t3); font-weight: 400; }

:deep(.row-current) { background: var(--accent-soft) !important; }
:deep(.row-current) td.el-table__cell:first-child { box-shadow: inset 2px 0 0 0 var(--accent); }
:deep(.row-done) .el-table__cell { color: var(--t3); }
@media (max-width: 760px) { .ov-bar { width: 120px; } }
</style>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { checkinApi, goalApi, studyTimerApi, taskApi } from '../api'
import type { CheckinDetailOut, GoalOut, StudySummaryOut, TaskOut } from '../api/types'
import { useDataSync } from '../utils/dataSync'

const router = useRouter()
const loading = ref(false)
const goals = ref<GoalOut[]>([])
const goalId = ref<number | null>(null)
const tasks = ref<TaskOut[]>([])
const records = ref<CheckinDetailOut[]>([])
const checkinNote = ref<Record<number, string>>({})
const busy = ref(0)
const studySummary = ref<StudySummaryOut | null>(null)
const tab = ref<'today' | 'all' | 'records'>('today')

const todayStr = new Date().toISOString().slice(0, 10)
const todayTasks = computed(() => tasks.value.filter((t) => !t.task_date || t.task_date === todayStr))
const estimatedMinutes = computed(() => (tab.value === 'today' ? todayTasks.value : tasks.value).reduce((s, t) => s + (t.est_minutes || 0), 0))
const actualMinutes = computed(() => Math.round((studySummary.value?.total_seconds ?? 0) / 60))
function taskActual(taskId: number) {
  return Math.round((studySummary.value?.by_task[String(taskId)] ?? 0) / 60)
}
function checkedIds() { return new Set(records.value.map((r) => r.task_id)) }

function statusLabel(s: TaskOut['status']) {
  return { pending: '待完成', done: '已完成', skipped: '已跳过' }[s] ?? s
}

async function loadGoals() {
  goals.value = await goalApi.list().catch(() => [] as GoalOut[])
  if (goals.value.length && goalId.value == null) goalId.value = goals.value[0].id
}

async function load() {
  loading.value = true
  try {
    const params = goalId.value ? { goal_id: goalId.value } : undefined
    tasks.value = await taskApi.list(params).catch(() => [] as TaskOut[])
    records.value = await checkinApi
      .list({ ...(goalId.value ? { goal_id: goalId.value } : {}), limit: 500 })
      .catch(() => [] as CheckinDetailOut[])
    studySummary.value = await studyTimerApi.summary(goalId.value).catch(() => null)
  } finally {
    loading.value = false
  }
}

const checkedTaskIds = () => new Set(records.value.map((r) => r.task_id))

async function doCheckin(row: TaskOut) {
  if (checkedTaskIds().has(row.id)) {
    ElMessage.info('这条任务今天已经打过卡了')
    return
  }
  busy.value = row.id
  try {
    await checkinApi.create(row.id, checkinNote.value[row.id]?.trim() || undefined)
    ElMessage.success('打卡成功')
    await load()
  } catch {
    /* 拦截器已提示 */
  } finally {
    busy.value = 0
  }
}

async function undoCheckin(row: CheckinDetailOut) {
  try {
    await ElMessageBox.confirm(`撤销「${row.task_title}」的打卡？`, '撤销打卡', {
      confirmButtonText: '撤销', cancelButtonText: '取消', type: 'warning',
    })
  } catch {
    return
  }
  try {
    await checkinApi.remove(row.id)
    ElMessage.success('已撤销打卡')
    await load()
  } catch {
    /* 拦截器已提示 */
  }
}

function fmt(s: string) {
  return s ? s.replace('T', ' ').slice(0, 16) : '—'
}

onMounted(async () => {
  await loadGoals()
  await load()
})

useDataSync(async () => {
  await loadGoals()
  await load()
})
</script>

<template>
  <div v-loading="loading">
    <div class="sp-page-head">
      <div>
        <h1 class="sp-page-title">每日任务打卡</h1>
        <p class="sp-page-desc">按目标列出学习任务，完成后打卡并记录一句心得。首页也能快速打卡今日任务。</p>
      </div>
      <div class="head-actions">
        <el-select v-model="goalId" placeholder="全部目标" style="width: 240px" @change="load" clearable>
          <el-option v-for="g in goals" :key="g.id" :label="g.title" :value="g.id" />
        </el-select>
        <el-button :icon="'Refresh'" @click="load">刷新</el-button>
        <el-button @click="router.push('/dashboard')">回首页</el-button>
      </div>
    </div>

    <!-- 今日焦点：打开就有内容，预计与实际分开 -->
    <div class="focus-card">
      <div class="focus-date">今天 · {{ new Date().getMonth() + 1 }} 月 {{ new Date().getDate() }} 日</div>
      <div class="focus-info">
        <b>今日待打卡 {{ todayTasks.filter((t) => !checkedIds().has(t.id)).length }} 项 · 预计 {{ estimatedMinutes }} 分钟</b>
        <span>实际学习 {{ actualMinutes }} 分钟 · 已完成 {{ todayTasks.filter((t) => checkedIds().has(t.id)).length }} 项</span>
      </div>
      <el-button type="primary" @click="router.push('/dashboard')">去首页快速打卡</el-button>
    </div>

    <div class="tabs">
      <button :class="{ on: tab === 'today' }" @click="tab = 'today'">今日任务</button>
      <button :class="{ on: tab === 'all' }" @click="tab = 'all'">全部任务</button>
      <button :class="{ on: tab === 'records' }" @click="tab = 'records'">打卡记录</button>
    </div>

    <div v-show="tab !== 'records'" class="sp-card" style="margin-bottom: var(--s5)">
      <div class="sp-card-title">
        <span>{{ tab === 'today' ? '今日任务' : '全部任务' }} <span class="sp-muted">共 {{ (tab === 'today' ? todayTasks : tasks).length }} 条</span></span>
        <span class="sp-muted">预计 {{ estimatedMinutes }} 分钟 · 实际学习 {{ actualMinutes }} 分钟</span>
      </div>
      <el-table :data="tab === 'today' ? todayTasks : tasks" size="default" stripe style="width: 100%">
        <el-table-column prop="day_index" label="天数" width="80" align="center">
          <template #default="{ row }">第 {{ row.day_index }} 天</template>
        </el-table-column>
        <el-table-column prop="task_date" label="日期" width="120">
          <template #default="{ row }">{{ row.task_date || '—' }}</template>
        </el-table-column>
        <el-table-column prop="title" label="任务" min-width="200" />
        <el-table-column prop="est_minutes" label="预计" width="80" align="center">
          <template #default="{ row }">{{ row.est_minutes }} 分钟</template>
        </el-table-column>
        <el-table-column label="实际" width="80" align="center">
          <template #default="{ row }">
            <span :class="taskActual(row.id) > 0 ? 'actual-on' : 'actual-off'">{{ taskActual(row.id) }} 分钟</span>
          </template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="row.status === 'done' ? 'success' : row.status === 'skipped' ? 'info' : 'warning'" effect="plain" size="small">
              {{ statusLabel(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="打卡心得" min-width="200">
          <template #default="{ row }">
            <el-input v-model="checkinNote[row.id]" size="small" placeholder="写一句心得（可选）" maxlength="500" />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-button
              type="primary"
              size="small"
              :loading="busy === row.id"
              :disabled="checkedTaskIds().has(row.id)"
              @click="doCheckin(row)"
            >
              {{ checkedTaskIds().has(row.id) ? '已打卡' : '打卡' }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!loading && (tab === 'today' ? todayTasks : tasks).length === 0" description="还没有任务，先去生成学习计划">
        <el-button type="primary" @click="router.push('/plans')">去生成学习计划</el-button>
      </el-empty>
    </div>

    <div v-show="tab === 'records'" class="sp-card">
      <div class="sp-card-title">打卡记录 <span class="sp-muted">共 {{ records.length }} 条</span></div>
      <el-table :data="records" size="default" stripe style="width: 100%">
        <el-table-column prop="checkin_at" label="打卡时间" width="170">
          <template #default="{ row }">{{ fmt(row.checkin_at) }}</template>
        </el-table-column>
        <el-table-column prop="task_title" label="任务" min-width="220" />
        <el-table-column prop="day_index" label="天数" width="80" align="center">
          <template #default="{ row }">{{ row.day_index != null ? `第 ${row.day_index} 天` : '—' }}</template>
        </el-table-column>
        <el-table-column prop="note" label="心得" min-width="260" show-overflow-tooltip>
          <template #default="{ row }">{{ row.note || '—' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-button link type="danger" size="small" @click="undoCheckin(row)">撤销</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!loading && records.length === 0" description="还没有打卡记录" />
    </div>
  </div>
</template>

<style scoped>
.head-actions { display: flex; gap: var(--s2); align-items: center; flex-wrap: wrap; }
.focus-card {
  display: flex; align-items: center; gap: 18px; flex-wrap: wrap;
  background: var(--accent-soft); border: 1px solid var(--accent);
  border-radius: var(--r-card); padding: 18px 22px; margin-bottom: var(--s4);
}
.focus-date { font-size: 17px; font-weight: 600; color: var(--accent); }
.focus-info { flex: 1; min-width: 220px; }
.focus-info b { display: block; font-size: 14px; margin-bottom: 4px; }
.focus-info span { font-size: 12px; color: var(--t2); }
.tabs { display: flex; gap: 6px; margin-bottom: var(--s4); }
.tabs button {
  border: 1px solid var(--line); background: var(--paper); color: var(--t2);
  border-radius: 8px; padding: 6px 15px; font-size: 12.5px; cursor: pointer;
}
.tabs button.on { background: var(--accent); color: #fff; border-color: var(--accent); }
.actual-on { color: var(--accent); font-weight: 600; }
.actual-off { color: var(--t3); }
</style>

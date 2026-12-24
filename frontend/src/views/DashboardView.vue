<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useDataSync } from '../utils/dataSync'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { checkinApi, goalApi, statsApi, taskApi } from '../api'
import type { DailyAdviceOut } from '../api'
import type { GoalOut, TaskOut } from '../api/types'
import AiLoading from '../components/AiLoading.vue'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const router = useRouter()

const loading = ref(true)
const tasks = ref<TaskOut[]>([])
const goals = ref<GoalOut[]>([])
const todayStudySeconds = ref(0)
const busyTaskId = ref<number | null>(null)
const adviceVisible = ref(false)
const progressVisible = ref(false)
const aiAdvice = ref<DailyAdviceOut | null>(null)
const aiAdviceLoading = ref(false)

/** 按用户隔离缓存；只有输入指纹完全一致才复用，数据一变立刻重算 */
const ADVICE_CACHE_PREFIX = 'studyleaf_daily_advice_'
function adviceCacheKey() {
  return ADVICE_CACHE_PREFIX + String(auth.user?.id ?? 0)
}
function readAdviceCache(fp: string): DailyAdviceOut | null {
  try {
    const raw = localStorage.getItem(adviceCacheKey())
    if (!raw) return null
    const d = JSON.parse(raw) as DailyAdviceOut
    return d && d.ok && d.fingerprint && d.fingerprint === fp ? d : null
  } catch {
    return null
  }
}
function writeAdviceCache(d: DailyAdviceOut) {
  try {
    localStorage.setItem(adviceCacheKey(), JSON.stringify(d))
  } catch {
    /* 浏览器禁用本地存储时忽略 */
  }
}
function clearAdviceCache() {
  try {
    localStorage.removeItem(adviceCacheKey())
  } catch {
    /* 忽略 */
  }
}

async function loadDailyAdvice() {
  aiAdviceLoading.value = true
  try {
    const { fingerprint } = await statsApi.dailyAdviceFingerprint()
    const cached = readAdviceCache(fingerprint)
    if (cached) {
      aiAdvice.value = cached
      return
    }
    const res = await statsApi.dailyAdvice()
    if (res.ok && res.fingerprint) writeAdviceCache(res)
    else clearAdviceCache()
    aiAdvice.value = res
  } catch {
    clearAdviceCache()
    aiAdvice.value = null
  } finally {
    aiAdviceLoading.value = false
  }
}


/** 每个目标自己的详细进度：按天数排好全部任务，标出已完成/未完成 */
const goalProgress = computed(() =>
  goals.value.map((g) => {
    const list = tasks.value
      .filter((t) => t.goal_id === g.id)
      .slice()
      .sort((a, b) => a.day_index - b.day_index || a.id - b.id)
    const done = list.filter((t) => t.status === 'done').length
    const skipped = list.filter((t) => t.status === 'skipped').length
    return {
      goal: g,
      tasks: list,
      done,
      skipped,
      total: list.length,
      percent: list.length ? Math.round((done / list.length) * 100) : 0,
    }
  }),
)

// ---- 整月打卡日历 ----
const now = new Date()
const calYear = ref(now.getFullYear())
const calMonth = ref(now.getMonth() + 1)
const checkedDates = ref<string[]>([])
const calLoading = ref(false)
const WEEK_HEADS = ['一', '二', '三', '四', '五', '六', '日']

function dateKey(d: Date) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
const todayKey = dateKey(now)

async function loadCheckedDates() {
  const y = calYear.value
  const m = calMonth.value
  const first = `${y}-${String(m).padStart(2, '0')}-01`
  const lastDay = new Date(y, m, 0).getDate()
  const last = `${y}-${String(m).padStart(2, '0')}-${String(lastDay).padStart(2, '0')}`
  calLoading.value = true
  try {
    const rows = await checkinApi.list({ start: first, end: last, limit: 500 })
    checkedDates.value = [...new Set(rows.map((r) => String(r.checkin_at || '').slice(0, 10)).filter(Boolean))]
  } catch {
    checkedDates.value = []
  } finally {
    calLoading.value = false
  }
}

function prevMonth() {
  if (calMonth.value === 1) { calYear.value -= 1; calMonth.value = 12 }
  else calMonth.value -= 1
  loadCheckedDates()
}
function nextMonth() {
  if (calMonth.value === 12) { calYear.value += 1; calMonth.value = 1 }
  else calMonth.value += 1
  loadCheckedDates()
}
function thisMonth() {
  const d = new Date()
  calYear.value = d.getFullYear()
  calMonth.value = d.getMonth() + 1
  loadCheckedDates()
}

/** 当月完整月历：周一开头，前后补空格，每格带是否打卡 / 是否今天 */
const calendarCells = computed(() => {
  const y = calYear.value
  const m = calMonth.value
  const firstDay = new Date(y, m - 1, 1)
  const offset = (firstDay.getDay() + 6) % 7
  const days = new Date(y, m, 0).getDate()
  const checked = new Set(checkedDates.value)
  const cells: { key: string; day: number | null; checked: boolean; today: boolean }[] = []
  for (let i = 0; i < offset; i++) {
    cells.push({ key: `pad-${i}`, day: null, checked: false, today: false })
  }
  for (let d = 1; d <= days; d++) {
    const key = `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`
    cells.push({ key, day: d, checked: checked.has(key), today: key === todayKey })
  }
  while (cells.length % 7 !== 0) {
    cells.push({ key: `tail-${cells.length}`, day: null, checked: false, today: false })
  }
  return cells
})
const thisMonthChecked = computed(() =>
  calendarCells.value.filter((c) => c.day !== null && c.checked).length,
)

const todayText = computed(() => {
  const d = new Date()
  const w = ['日', '一', '二', '三', '四', '五', '六'][d.getDay()]
  return `${d.getMonth() + 1} 月 ${d.getDate()} 日 · 星期${w}`
})

const pendingTasks = computed(() => todayTasks.value.filter((t) => t.status !== 'done'))
const doneTasks = computed(() => todayTasks.value.filter((t) => t.status === 'done'))
const allDone = computed(() => tasks.value.length > 0 && pendingTasks.value.length === 0)

const pendingMinutes = computed(() =>
  pendingTasks.value.reduce((sum, t) => sum + (t.est_minutes || 0), 0),
)

// 今日要学的预计时长：只算当前按天数顺序排到的任务，不是全部任务总时长
const todayMinutes = computed(() =>
  todayTasks.value.reduce((sum, t) => sum + (t.est_minutes || 0), 0),
)

const progressPercent = computed(() => {
  if (todayTasks.value.length === 0) return 0
  return Math.round((doneTasks.value.length / todayTasks.value.length) * 100)
})

const goalTitleMap = computed(() => {
  const m = new Map<number, string>()
  goals.value.forEach((g) => m.set(g.id, g.title))
  return m
})

function stateLabel(s: string) {
  if (s === 'done') return '已完成'
  if (s === 'skipped') return '已跳过'
  return '待完成'
}
function stateDot(s: string) {
  if (s === 'done') return 'dot-done'
  if (s === 'skipped') return 'dot-idle'
  return 'dot-todo'
}

/** 今日建议：只看用户「当前这一天」的真实状态，逐条给今天该做的动作，不照抄复盘 */
const suggestions = computed<string[]>(() => {
  const out: string[] = []
  const next = pendingTasks.value[0]

  if (todayTasks.value.length === 0) {
    out.push('今天没有排到任务。先去「我的目标」建一个目标、上传资料，排一份按天计划，明天就有明确入口。')
    return out
  }
  if (isBehind.value && behindGroups.value.length) {
    const g = behindGroups.value[0]
    const first = g.tasks[0]
    out.push(`按天数顺序先补「${g.goalTitle}」第 ${first.day_index} 天《${first.title}》（原定 ${first.task_date?.slice(5) ?? '—'}），别跳过直接做后面的。`)
  }
  if (allDone.value) {
    out.push('今天的 %d 项已经全部打卡完成，按计划推进到位。'.replace('%d', String(todayTasks.value.length)))
    out.push('趁记忆还热，花两分钟写一句今天最大的收获，或去「学习中心」把一个知识点标为已掌握。')
    return out
  }
  if (next) {
    const min = next.est_minutes || 60
    out.push(`今天先从《${next.title}》开始，预计 ${min} 分钟，做完勾选即打卡。`)
    // 完整展示任务内容与验收标准，不截断
    if (next.content) out.push(`这项的内容：${next.content}`)
    if (next.acceptance) out.push(`验收标准：${next.acceptance}`)
  }
  if (pendingTasks.value.length > 1) {
    out.push(`后面还有 ${pendingTasks.value.length - 1} 项、约 ${pendingMinutes.value - (next?.est_minutes || 0)} 分钟，做完当前这项再按顺序接，不要一次全勾。`)
  }
  if (doneTasks.value.length > 0 && !allDone.value) {
    out.push(`今天已完成 ${doneTasks.value.length} / ${todayTasks.value.length} 项，保持这个节奏逐项推进即可。`)
  }
  return out
})

/** 优先展示 AI 生成的当日建议，AI 不可用时退回本地规则建议 */
const displaySuggestions = computed<string[]>(() => {
  if (aiAdvice.value?.ok && aiAdvice.value.actions.length) return aiAdvice.value.actions
  return suggestions.value
})

async function loadAll(silent = false) {
  if (!silent) loading.value = true
  try {
    const [t, g, s] = await Promise.all([
      // 取全部任务，再按学习顺序（天数）算出「现在该做的下一项」，不按日期跳着学
      taskApi.list().catch(() => [] as TaskOut[]),
      goalApi.list().catch(() => [] as GoalOut[]),
      statsApi.overview().catch(() => null),
    ])
    tasks.value = t
    goals.value = g
    todayStudySeconds.value = s?.today_study_seconds ?? 0
  } finally {
    if (!silent) loading.value = false
  }
  loadCheckedDates()
  void loadDailyAdvice()
}

/**
 * 按学习顺序推进：每个目标内按天数排序，取第一个还没完成的任务。
 * 这样 D2、D3 没做时，首页显示的是 D2，而不是跳过天数直接跳到后面的任务。
 */
const todayTasks = computed(() => {
  const byGoal = new Map<number, TaskOut[]>()
  for (const t of tasks.value) {
    const arr = byGoal.get(t.goal_id)
    if (arr) arr.push(t)
    else byGoal.set(t.goal_id, [t])
  }
  const out: TaskOut[] = []
  for (const arr of byGoal.values()) {
    const sorted = arr.slice().sort((a, b) => a.day_index - b.day_index || a.id - b.id)
    const next = sorted.find((t) => t.status === 'pending')
    if (next) out.push(next)
  }
  return out
})

/** 是否有按天数顺序欠下的旧任务（日期已过但还没做） */
const isBehind = computed(() => {
  const today = new Date().toISOString().slice(0, 10)
  return tasks.value.some(
    (t) => t.status === 'pending' && t.task_date && t.task_date < today,
  )
})

/** 欠下提醒：按目标分组，列出每个目标里「应该学但还没做」的欠下任务（按天数排序） */
const behindGroups = computed(() => {
  const today = new Date().toISOString().slice(0, 10)
  const byGoal = new Map<number, TaskOut[]>()
  for (const t of tasks.value) {
    if (t.status === 'pending' && t.task_date && t.task_date < today) {
      const arr = byGoal.get(t.goal_id)
      if (arr) arr.push(t)
      else byGoal.set(t.goal_id, [t])
    }
  }
  return [...byGoal.entries()]
    .map(([goalId, list]) => ({
      goalId,
      goalTitle: goalTitleMap.value.get(goalId) || `目标 ${goalId}`,
      tasks: list.slice().sort((a, b) => a.day_index - b.day_index || a.id - b.id),
    }))
    .filter((g) => g.tasks.length > 0)
})

async function toggleTask(task: TaskOut, checked: boolean) {
  if (busyTaskId.value) return
  busyTaskId.value = task.id
  try {
    if (checked) {
      await checkinApi.create(task.id)
      task.status = 'done'
      ElMessage.success(`「${task.title}」打卡完成`)
    } else {
      await checkinApi.removeByTask(task.id)
      task.status = 'pending'
      ElMessage.info('已撤销打卡')
    }
    loadCheckedDates()
  } catch {
    /* 拦截器已提示 */
  } finally {
    busyTaskId.value = null
  }
}

onMounted(() => loadAll())
// 管理员后台改了用户状态/方向/内置资料等，页面自动拉最新数据
useDataSync(() => loadAll(true))
</script>

<template>
  <div v-loading="loading">
    <div class="sp-page-head">
      <div>
        <h1 class="sp-page-title">今天 · {{ todayText }}</h1>
        <p class="sp-page-desc">
          {{ auth.displayName }} · {{ todayTasks.length }} 个任务 · 预计 {{ todayMinutes }} 分钟 ·
          实际学习 {{ Math.floor(todayStudySeconds / 60) }} 分钟 · 已完成 {{ doneTasks.length }} 个
          <template v-if="isBehind"> · 有按天数欠下的任务，建议先补前面的</template>
        </p>
      </div>
    </div>

    <div class="grid">
      <!-- 欠下提醒：连续几天没学时，点名列出应该学但还没做的目标任务 -->
      <section v-if="behindGroups.length" class="sp-card behind-card">
        <div class="behind-head">
          <el-icon :size="16"><Warning /></el-icon>
          <b>你已经好几天没学习了</b>
          <span class="sp-muted">以下目标有按天数欠下的任务，建议先补齐再往后推</span>
        </div>
        <div v-for="g in behindGroups" :key="g.goalId" class="behind-group">
          <div class="behind-goal" @click="router.push(`/goals/${g.goalId}`)">
            {{ g.goalTitle }}
            <span class="sp-muted">{{ g.tasks.length }} 项欠下</span>
          </div>
          <ul class="behind-list">
            <li v-for="t in g.tasks" :key="t.id" @click="router.push(`/goals/${g.goalId}`)">
              <span class="behind-day">第 {{ t.day_index }} 天</span>
              {{ t.title }}
              <span class="sp-muted">原定 {{ t.task_date?.slice(5) }}</span>
            </li>
          </ul>
        </div>
      </section>

      <!-- 整月打卡日历：打卡的日子打勾，没打卡留空 -->
      <section v-loading="calLoading" class="sp-card cal-card">
        <div class="cal-head">
          <div class="cal-title">
            <span>{{ calYear }} 年 {{ calMonth }} 月</span>
            <span class="sp-muted cal-count">本月打卡 {{ thisMonthChecked }} 天</span>
          </div>
          <div class="cal-ops">
            <el-button text size="small" @click="prevMonth">‹ 上月</el-button>
            <el-button text size="small" @click="thisMonth">本月</el-button>
            <el-button text size="small" @click="nextMonth">下月 ›</el-button>
          </div>
        </div>
        <div class="cal-week">
          <span v-for="w in WEEK_HEADS" :key="w">{{ w }}</span>
        </div>
        <div class="cal-grid">
          <div
            v-for="c in calendarCells"
            :key="c.key"
            class="cal-cell"
            :class="{ 'is-blank': c.day === null, 'is-checked': c.checked, 'is-today': c.today, 'is-missed': c.day !== null && !c.checked && !c.today }"
          >
            <template v-if="c.day !== null">
              <span class="cal-day">{{ c.day }}<em v-if="c.today" class="today-tag">今天</em></span>
              <span v-if="c.checked" class="cal-check"><el-icon :size="13"><Check /></el-icon></span>
              <span v-else class="cal-missed">未打卡</span>
            </template>
          </div>
        </div>
      </section>

      <section class="sp-card main-card">
        <div class="card-head bookmark-line">
          <span>今日任务</span>
          <span class="sp-muted">{{ doneTasks.length }} / {{ todayTasks.length }}</span>
        </div>
        <div class="task-tip sp-muted">勾选任务即打卡完成，取消勾选可撤销</div>

        <div class="prog-row">
          <el-progress
            :percentage="progressPercent"
            :stroke-width="6"
            color="var(--accent)"
            :show-text="false"
            class="prog"
          />
          <span class="prog-num">{{ progressPercent }}%</span>
        </div>

        <div v-if="todayTasks.length === 0" class="empty">
          <el-empty description="今天没有安排任务" :image-size="72">
            <el-button type="primary" @click="router.push('/goals')">去建目标</el-button>
          </el-empty>
        </div>

        <div v-else class="task-list">
          <div v-for="task in todayTasks" :key="task.id" class="task-row">
            <el-checkbox
              :model-value="task.status === 'done'"
              :disabled="busyTaskId === task.id"
              size="large"
              @change="(v: any) => toggleTask(task, !!v)"
            />
            <div class="task-main" @click="router.push(`/goals/${task.goal_id}`)">
              <div class="task-title" :class="{ done: task.status === 'done' }">
                {{ task.title }}
              </div>
              <div class="task-meta">
                <span class="goal-chip">{{ goalTitleMap.get(task.goal_id) || `目标 ${task.goal_id}` }}</span>
                <span v-if="task.content" class="task-desc">{{ task.content }}</span>
              </div>
            </div>
            <div class="task-right">
              <span class="minutes">预计 {{ task.est_minutes }} 分钟</span>
              <span class="state">
                <span class="dot" :class="stateDot(task.status)"></span>
                {{ stateLabel(task.status) }}
              </span>
            </div>
          </div>
        </div>

        <div v-if="todayTasks.length > 0" class="main-footer">
          <span class="footer-note">
            <template v-if="allDone">
              <span class="dot dot-done"></span>
              今天的任务都完成了
            </template>
            <template v-else>
              还剩 {{ pendingTasks.length }} 项 · 约 {{ pendingMinutes }} 分钟
            </template>
          </span>
        </div>
      </section>

      <aside class="side-col">
        <section class="sp-card ai-card click-card" @click="adviceVisible = true">
          <div class="sp-card-title">
            <span>AI 学习建议</span>
            <span class="sp-muted">基于今天的情况 · 点开查看 →</span>
          </div>
          <AiLoading v-if="aiAdviceLoading" :detail="'AI 正在分析今天的学习情况'" compact />
          <template v-else>
            <div v-if="aiAdvice?.ok && aiAdvice.headline" class="ai-headline">{{ aiAdvice.headline }}</div>
            <ul class="ai-list">
              <li v-for="(s, i) in displaySuggestions" :key="i">{{ s }}</li>
            </ul>
          </template>
        </section>

        <section class="sp-card click-card" @click="progressVisible = true">
          <div class="sp-card-title">
            <span>目标进度</span>
            <span class="sp-muted">点开看详情 →</span>
          </div>
          <div v-if="goalProgress.length === 0" class="sp-muted">还没有目标</div>
          <div v-for="gp in goalProgress.slice(0, 4)" :key="gp.goal.id" class="goal-line">
            <div class="goal-line-top">
              <span class="goal-line-title">{{ gp.goal.title }}</span>
              <span class="sp-muted">{{ gp.done }}/{{ gp.total }} · {{ gp.percent }}%</span>
            </div>
            <el-progress :percentage="gp.percent" :stroke-width="4" :show-text="false" color="var(--accent)" />
          </div>
        </section>
      </aside>
    </div>

    <!-- ============ AI 学习建议详情弹窗 ============ -->
    <el-dialog v-model="adviceVisible" title="今日学习建议" width="720px" top="6vh">
      <div class="dlg-sub sp-muted">基于今天 {{ todayText }} 的真实学习状态，仅针对当前情况</div>
      <div class="dlg-block">
        <div class="dlg-label">今天该做什么</div>
        <AiLoading v-if="aiAdviceLoading" :detail="'AI 正在分析今天的学习情况'" />
        <template v-else>
          <div v-if="aiAdvice?.ok && aiAdvice.headline" class="ai-headline">{{ aiAdvice.headline }}</div>
          <ul class="ai-list">
            <li v-for="(s, i) in displaySuggestions" :key="i">{{ s }}</li>
          </ul>
          <div v-if="aiAdvice?.ok && aiAdvice.note && aiAdvice.note !== '无'" class="dlg-task-detail">提醒：{{ aiAdvice.note }}</div>
        </template>
      </div>
      <div class="dlg-block">
        <div class="dlg-label">今日任务清单</div>
        <div v-if="todayTasks.length === 0" class="sp-muted">今天没有排到任务</div>
        <div v-for="t in todayTasks" :key="t.id" class="dlg-task-wrap">
          <div class="dlg-task">
            <span class="dot" :class="stateDot(t.status)"></span>
            <span class="dlg-task-title" :class="{ done: t.status === 'done' }">{{ t.title }}</span>
            <span class="sp-muted">{{ goalTitleMap.get(t.goal_id) }}</span>
            <span class="sp-muted">{{ t.est_minutes }} 分钟</span>
            <span class="sp-muted">{{ stateLabel(t.status) }}</span>
          </div>
          <div v-if="t.content" class="dlg-task-detail">内容：{{ t.content }}</div>
          <div v-if="t.acceptance" class="dlg-task-detail">验收：{{ t.acceptance }}</div>
        </div>
      </div>
      <div v-if="behindGroups.length" class="dlg-block">
        <div class="dlg-label">按天数欠下的任务</div>
        <div v-for="g in behindGroups" :key="g.goalId" class="sp-muted dlg-behind">
          {{ g.goalTitle }}：{{ g.tasks.map((t) => `第${t.day_index}天《${t.title}》`).join('、') }}
        </div>
      </div>
      <template #footer>
        <el-button @click="adviceVisible = false">关闭</el-button>
        <el-button type="primary" @click="adviceVisible = false; router.push('/goals')">去我的目标</el-button>
      </template>
    </el-dialog>

    <!-- ============ 目标进度详情弹窗 ============ -->
    <el-dialog v-model="progressVisible" title="目标进度详情" width="860px" top="5vh">
      <div v-if="goalProgress.length === 0" class="sp-muted">还没有目标，先去「我的目标」建一个吧</div>
      <div v-for="gp in goalProgress" :key="gp.goal.id" class="dlg-goal">
        <div class="dlg-goal-head">
          <div>
            <div class="dlg-goal-title">{{ gp.goal.title }}</div>
            <div class="sp-muted dlg-goal-meta">
              共 {{ gp.total }} 项 · 已完成 {{ gp.done }} 项 · 跳过 {{ gp.skipped }} 项 · 未完成 {{ gp.total - gp.done - gp.skipped }} 项 · {{ gp.goal.daily_minutes }} 分钟/天
            </div>
          </div>
          <div class="dlg-goal-pct">{{ gp.percent }}%</div>
        </div>
        <el-progress :percentage="gp.percent" :stroke-width="7" color="var(--accent)" :show-text="false" />
        <div class="dlg-task-list">
          <div
            v-for="t in gp.tasks"
            :key="t.id"
            class="dlg-task"
            @click="progressVisible = false; router.push(`/goals/${gp.goal.id}`)"
          >
            <span class="dot" :class="stateDot(t.status)"></span>
            <span class="dlg-day">第 {{ t.day_index }} 天</span>
            <span class="dlg-task-title" :class="{ done: t.status === 'done' }">{{ t.title }}</span>
            <span v-if="t.task_date" class="sp-muted">{{ t.task_date.slice(5) }}</span>
            <span class="sp-muted">{{ t.est_minutes }} 分钟</span>
            <span class="sp-muted">{{ stateLabel(t.status) }}</span>
          </div>
          <div v-if="gp.tasks.length === 0" class="sp-muted">这个目标还没有生成任务</div>
        </div>
      </div>
      <template #footer>
        <el-button @click="progressVisible = false">关闭</el-button>
        <el-button type="primary" @click="progressVisible = false; router.push('/goals')">管理全部目标</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 300px;
  gap: var(--s4);
  align-items: start;
}

/* 欠下提醒卡片：横跨整行，位于最顶部 */
.behind-card { grid-column: 1 / -1; margin-bottom: 0; }
.behind-head {
  display: flex; align-items: baseline; gap: var(--s2);
  margin-bottom: var(--s3); flex-wrap: wrap;
}
.behind-head .el-icon { align-self: center; flex: none; color: var(--dot-todo); }
.behind-head b { font-size: 14px; color: var(--ink); }
.behind-head .sp-muted { font-size: 12px; }
.behind-group { padding-left: 24px; }
.behind-group + .behind-group { margin-top: var(--s3); }
.behind-goal {
  display: flex; align-items: center; gap: var(--s2);
  font-size: 13px; font-weight: 600; color: var(--ink);
  margin-bottom: 6px; cursor: pointer;
}
.behind-list { margin: 0; padding-left: 20px; }
.behind-list li {
  display: flex; align-items: center; gap: var(--s2);
  font-size: 12.5px; color: var(--t2); padding: 3px 0; cursor: pointer;
}
.behind-day {
  flex: none;
  font-size: 11px; color: var(--accent);
  border: 1px solid var(--accent); border-radius: 999px; padding: 0 6px;
}

.main-card { display: flex; flex-direction: column; }

.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-left: var(--s3);
  margin-bottom: var(--s3);
  font-family: var(--font-serif);
  font-size: 16px;
  font-weight: 600;
  color: var(--ink);
}

.prog-row { display: flex; align-items: center; gap: var(--s3); margin-bottom: var(--s4); }
.prog { flex: 1; }
.prog-num {
  font-size: 14px;
  color: var(--accent);
  font-variant-numeric: tabular-nums;
  min-width: 40px;
  text-align: right;
  font-weight: 600;
}

.empty { flex: 1; display: flex; align-items: center; justify-content: center; }
.task-list { flex: 1; }

.task-main { flex: 1; min-width: 0; cursor: pointer; }
.task-title { font-size: 14px; margin-bottom: var(--s1); line-height: 1.5; color: var(--ink); }
.task-title.done { color: var(--t3); text-decoration: line-through; }
.task-meta { display: flex; align-items: center; gap: var(--s2); flex-wrap: wrap; }
.goal-chip {
  font-size: 12px; color: var(--t2);
  background: var(--paper-sink);
  padding: 1px 8px; border: 1px solid var(--line);
  border-radius: var(--r-key); white-space: nowrap;
}
.task-desc { font-size: 12px; color: var(--t3); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 420px; }
.task-right { display: flex; align-items: center; gap: var(--s3); flex: none; }
.minutes { font-size: 12px; color: var(--t2); white-space: nowrap; font-variant-numeric: tabular-nums; }
.state { display: flex; align-items: center; gap: var(--s1); font-size: 12px; color: var(--t2); white-space: nowrap; min-width: 58px; }

.main-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--s3);
  margin-top: var(--s4);
  padding-top: var(--s4);
  border-top: 1px solid var(--line);
}
.footer-note { display: inline-flex; align-items: center; gap: var(--s1); font-size: 12px; color: var(--t2); }

.side-col { display: flex; flex-direction: column; gap: var(--s3); }

.ai-text { font-size: 14px; line-height: 1.8; color: var(--t2); margin-bottom: var(--s2); white-space: pre-wrap; }
.ai-headline { font-size: 13.5px; font-weight: 600; line-height: 1.6; color: var(--t1); margin-bottom: 10px; }
.ai-list { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 10px; }
.ai-list li { position: relative; padding-left: 14px; font-size: 13.5px; line-height: 1.75; color: var(--t2); }
.ai-list li::before {
  content: ''; position: absolute; left: 0; top: 9px;
  width: 5px; height: 5px; border-radius: 50%; background: var(--accent);
}
.task-tip { padding-left: var(--s3); font-size: 12px; margin: -6px 0 var(--s3); }

/* ============ 整月打卡日历 ============ */
.cal-card { grid-column: 1 / -1; padding: var(--s5) var(--s6); }
.cal-head { display: flex; align-items: center; justify-content: space-between; gap: var(--s4); margin-bottom: var(--s4); flex-wrap: wrap; }
.cal-title { display: flex; align-items: baseline; gap: var(--s3); }
.cal-title > span:first-child { font-family: var(--font-serif); font-size: 20px; font-weight: 600; color: var(--ink); }
.cal-count { font-size: 12.5px; }
.cal-ops { display: flex; align-items: center; gap: 2px; }
.cal-week, .cal-grid { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 8px; }
.cal-week { margin-bottom: 8px; }
.cal-week span { text-align: center; font-size: 12px; color: var(--t3); letter-spacing: 0.06em; padding: 4px 0; }
.cal-cell {
  position: relative;
  height: 74px;
  border: 1px solid var(--line);
  border-radius: var(--r-row, 8px);
  background: var(--paper);
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}
.cal-cell.is-blank { background: transparent; border-color: transparent; }
.cal-cell.is-checked { background: var(--done-wash, var(--accent-soft)); border-color: var(--dot-done, var(--accent)); }
/* 今天：强调色底 + 粗边 + 「今天」角标，一眼可见 */
.cal-cell.is-today {
  background: var(--accent-soft);
  border: 2px solid var(--accent);
  box-shadow: inset 0 0 0 1px var(--paper);
}
.cal-day { display: flex; align-items: center; gap: 6px; font-size: 14px; font-variant-numeric: tabular-nums; color: var(--ink); font-weight: 500; }
.cal-cell.is-today .cal-day { color: var(--accent); font-weight: 600; }
.today-tag {
  font-style: normal; font-size: 10.5px; font-weight: 600;
  padding: 1px 6px; border-radius: 999px;
  background: var(--accent); color: var(--paper);
}
.cal-check {
  align-self: flex-end;
  width: 22px; height: 22px; border-radius: 50%;
  background: var(--dot-done, var(--accent)); color: var(--paper);
  display: grid; place-items: center;
}
.cal-missed {
  align-self: flex-end;
  font-size: 11px; color: var(--t3);
}

/* 可点开的卡片与前台弹窗内容 */
.click-card { cursor: pointer; transition: border-color 0.15s, background 0.15s; }
.click-card:hover { border-color: var(--accent-light-5); background: var(--paper-warm); }
.dlg-sub { font-size: 12.5px; margin-bottom: 18px; }
.dlg-block { margin-bottom: 20px; }
.dlg-label {
  font-size: 13px; font-weight: 600; color: var(--ink);
  padding-left: 10px; border-left: 3px solid var(--accent); margin-bottom: 12px;
}
.dlg-task {
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  padding: 9px 10px; border-bottom: 1px solid var(--line-soft);
  font-size: 13px; color: var(--t2);
}
.dlg-task:last-child { border-bottom: none; }
.dlg-task-title { flex: 1; min-width: 160px; color: var(--ink); }
.dlg-task-title.done { color: var(--t3); text-decoration: line-through; }
.dlg-behind { font-size: 13px; line-height: 1.8; padding: 4px 0; }
.dlg-goal { padding: 16px 0; border-bottom: 1px solid var(--line); }
.dlg-goal:last-child { border-bottom: none; padding-bottom: 0; }
.dlg-goal-head { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--s3); margin-bottom: 10px; }
.dlg-goal-title { font-size: 15px; font-weight: 600; color: var(--ink); }
.dlg-goal-meta { font-size: 12px; margin-top: 4px; }
.dlg-goal-pct { font-size: 22px; font-weight: 600; color: var(--accent); font-variant-numeric: tabular-nums; }
.dlg-task-list { margin-top: 12px; border: 1px solid var(--line-soft); border-radius: var(--r-row, 8px); overflow: hidden; }
.dlg-task-list .dlg-task { cursor: pointer; }
.dlg-task-list .dlg-task:hover { background: var(--row-hover); }
.dlg-task-wrap { border-bottom: 1px solid var(--line-soft); }
.dlg-task-wrap:last-child { border-bottom: none; }
.dlg-task-wrap .dlg-task { border-bottom: none; }
.dlg-task-detail { padding: 0 10px 10px 28px; font-size: 12.5px; line-height: 1.75; color: var(--t3); }
.dlg-day { flex: none; color: var(--t3); font-size: 12px; }

.goal-line { padding: var(--s2) 0; cursor: pointer; border-bottom: 1px solid var(--line-soft); }
.goal-line:last-child { border-bottom: none; padding-bottom: 0; }
.goal-line-top { display: flex; justify-content: space-between; align-items: center; gap: var(--s2); margin-bottom: 6px; }
.goal-line-title { flex: 1; min-width: 0; font-size: 14px; color: var(--ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.goal-line-top .sp-muted { white-space: nowrap; flex: none; }

@media (max-width: 1080px) { .grid { grid-template-columns: 1fr; } }
</style>

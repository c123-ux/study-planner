<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useDataSync } from '../utils/dataSync'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules, type UploadFile } from 'element-plus'
import { dictApi, goalApi, materialApi, statsApi, taskApi, type GoalPayload } from '../api'
import type { DeletePreviewOut, DirectionOut, GoalOut, GoalStatus, StatsOut, TaskOut } from '../api/types'

const router = useRouter()
const loading = ref(true)
const allGoals = ref<GoalOut[]>([])
const tasks = ref<TaskOut[]>([])
const overview = ref<StatsOut | null>(null)
const directions = ref<DirectionOut[]>([])

const activeTab = ref<'active' | 'done' | 'all'>('active')
const sortBy = ref<'recent' | 'deadline' | 'progress'>('recent')
const SORT_LABELS: Record<string, string> = {
  recent: '按最近更新',
  deadline: '按截止日期',
  progress: '按进度',
}
const today = ref(fmtDay(new Date()))

const dialogVisible = ref(false)
const submitting = ref(false)
const editingId = ref<number | null>(null)
const formRef = ref<FormInstance>()
const form = reactive({
  title: '',
  description: '',
  acceptance: '',
  dateRange: [] as string[],
  daily_minutes: 60,
  direction_id: null as number | null,
  direction_name: '',
  status: 'active' as GoalStatus,
  weekdays: [] as number[],  // 1-7；空数组 = 每天
})

// 新建时可随目标一起上传的资料（创建成功后再上传到该目标下）
const pendingFiles = ref<UploadFile[]>([])
const uploadRef = ref()
const ACCEPT_TYPES = '.pdf,.docx,.txt,.md,.markdown'

const rules: FormRules = {
  title: [
    { required: true, message: '给目标起个名字', trigger: 'blur' },
    { min: 1, max: 200, message: '1-200 个字符', trigger: 'blur' },
  ],
  daily_minutes: [{ required: true, message: '填每天能投入的分钟数', trigger: 'change' }],
}

const WEEK_LABELS = ['一', '二', '三', '四', '五', '六', '日']
function toggleWeekday(day: number) {
  const i = form.weekdays.indexOf(day)
  if (i >= 0) form.weekdays.splice(i, 1)
  else form.weekdays.push(day)
}

// ---------- 日期小工具（统一按本地日期算，避免 UTC 偏移） ----------
function pad2(n: number) {
  return String(n).padStart(2, '0')
}
function fmtDay(d: Date) {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`
}
function parseDay(s: string) {
  const [y, m, d] = s.split('-').map(Number)
  return new Date(y || 1970, (m || 1) - 1, d || 1)
}
function diffDays(a: Date, b: Date) {
  return Math.round((b.getTime() - a.getTime()) / 86400000)
}
const WEEK_CN = ['星期日', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六']
const todayLabel = computed(() => {
  const d = parseDay(today.value)
  return `${d.getMonth() + 1} 月 ${d.getDate()} 日 · ${WEEK_CN[d.getDay()]}`
})

// ---------- 目标列表页的派生数据 ----------
const statusLabel: Record<string, string> = { active: '进行中', done: '已完成', archived: '已归档' }

const counts = computed(() => ({
  active: allGoals.value.filter((g) => g.status === 'active').length,
  done: allGoals.value.filter((g) => g.status === 'done').length,
}))

/** 每个目标的任务完成情况：从任务列表一次算出来，不再逐个目标发请求 */
const progressMap = computed(() => {
  const m = new Map<number, { total: number; done: number; percent: number }>()
  for (const t of tasks.value) {
    let p = m.get(t.goal_id)
    if (!p) {
      p = { total: 0, done: 0, percent: 0 }
      m.set(t.goal_id, p)
    }
    p.total++
    if (t.status === 'done') p.done++
  }
  for (const p of m.values()) p.percent = p.total ? Math.round((p.done / p.total) * 100) : 0
  return m
})

const archivedIds = computed(
  () => new Set(allGoals.value.filter((g) => g.status === 'archived').map((g) => g.id)),
)

/** 当前标签页 + 排序后的目标 */
const goals = computed(() => {
  const list =
    activeTab.value === 'all'
      ? [...allGoals.value]
      : allGoals.value.filter((g) => g.status === activeTab.value)
  const pm = progressMap.value
  if (sortBy.value === 'deadline') {
    list.sort((a, b) => (a.end_date || '9999-99-99').localeCompare(b.end_date || '9999-99-99'))
  } else if (sortBy.value === 'progress') {
    list.sort((a, b) => (pm.get(b.id)?.percent ?? 0) - (pm.get(a.id)?.percent ?? 0))
  } else {
    list.sort((a, b) => (b.created_at || '').localeCompare(a.created_at || '') || b.id - a.id)
  }
  return list
})

/** 今天要做的：task_date == 今天，或没排日期的老任务；归档目标不出现 */
const todayList = computed(() =>
  tasks.value
    .filter((t) => (!t.task_date || t.task_date === today.value) && !archivedIds.value.has(t.goal_id))
    .sort(
      (a, b) =>
        Number(b.status === 'done') - Number(a.status === 'done') || a.day_index - b.day_index,
    ),
)

const goalTitleMap = computed(() => new Map(allGoals.value.map((g) => [g.id, g.title])))
function goalTitle(id: number) {
  return goalTitleMap.value.get(id) ?? ''
}

/** 每个目标「下一步该做的那一个任务」：优先今天，其次最近的未来任务 */
const nextTaskMap = computed(() => {
  const m = new Map<number, TaskOut>()
  const rank = (x: TaskOut) => (x.task_date === today.value ? '0' : x.task_date ? `1${x.task_date}` : '2')
  for (const t of tasks.value) {
    if (t.status !== 'pending' || archivedIds.value.has(t.goal_id)) continue
    const cur = m.get(t.goal_id)
    if (!cur || rank(t) < rank(cur)) m.set(t.goal_id, t)
  }
  return m
})
function nextLabel(t: TaskOut) {
  if (!t.task_date || t.task_date === today.value) return '今天：'
  return `下一步 ${t.task_date.slice(5)}：`
}
function nextText(g: GoalOut) {
  const t = nextTaskMap.value.get(g.id)
  return t ? `${nextLabel(t)}${t.title}` : ''
}
function setSort(v: string | number | object) {
  if (v === 'recent' || v === 'deadline' || v === 'progress') sortBy.value = v
}

/** 本周真实学习时长：来自学习计时的累计秒数，不是任务的预计分钟 */
const weekMinutes = computed(() => Math.round((overview.value?.week_study_seconds ?? 0) / 60))

/** 卡片上的「D9 / D28 · 还剩 19 天」；没填起止日期就用任务数 */
function dayInfo(g: GoalOut) {
  if (g.start_date && g.end_date) {
    const s = parseDay(g.start_date)
    const e = parseDay(g.end_date)
    const t = parseDay(today.value)
    const total = Math.max(1, diffDays(s, e) + 1)
    const toStart = diffDays(t, s)
    if (toStart > 0) return `共 ${total} 天 · ${toStart} 天后开始`
    const remain = diffDays(t, e)
    if (remain < 0) return `已超期 ${-remain} 天`
    const elapsed = Math.min(total, diffDays(s, t) + 1)
    return `D${elapsed} / D${total} · 还剩 ${remain} 天`
  }
  const p = progressMap.value.get(g.id)
  if (p && p.total) return `任务 ${p.done} / ${p.total}`
  return '还没有排期'
}
function shortRange(g: GoalOut) {
  if (g.start_date && g.end_date) return `${g.start_date.slice(5)} → ${g.end_date.slice(5)}`
  if (g.start_date) return `${g.start_date.slice(5)} 起`
  if (g.end_date) return `至 ${g.end_date.slice(5)}`
  return ''
}
function progressOf(g: GoalOut) {
  return progressMap.value.get(g.id) ?? { total: 0, done: 0, percent: 0 }
}

const completingId = ref<number | null>(null)
async function completeTask(t: TaskOut) {
  if (t.status === 'done' || completingId.value != null) return
  completingId.value = t.id
  try {
    await taskApi.setStatus(t.id, 'done')
    ElMessage.success('已打卡')
    await load(true)
  } catch {
    /* 拦截器已提示 */
  } finally {
    completingId.value = null
  }
}

async function load(silent = false) {
  if (!silent) loading.value = true
  today.value = fmtDay(new Date())
  try {
    const [g, d, t, o] = await Promise.all([
      goalApi.list(),
      dictApi.directions().catch(() => [] as DirectionOut[]),
      taskApi.list().catch(() => [] as TaskOut[]),
      statsApi.overview().catch(() => null as StatsOut | null),
    ])
    allGoals.value = g
    directions.value = d
    tasks.value = t
    overview.value = o
    // 管理员停用/删除了当前选中的方向时，把筛选值清空，避免停留在失效项上
    if (form.direction_id != null && !d.some((x) => x.id === form.direction_id)) {
      form.direction_id = null
    }
  } catch {
    if (!silent) {
      allGoals.value = []
      tasks.value = []
      overview.value = null
    }
  } finally {
    if (!silent) loading.value = false
  }
}

function openCreate() {
  editingId.value = null
  form.title = ''
  form.description = ''
  form.acceptance = ''
  form.dateRange = []
  form.daily_minutes = 60
  form.direction_id = null
  form.direction_name = ''
  form.status = 'active'
  form.weekdays = []
  pendingFiles.value = []
  uploadRef.value?.clearFiles()
  dialogVisible.value = true
}

function openEdit(g: GoalOut) {
  editingId.value = g.id
  form.title = g.title
  form.description = g.description ?? ''
  form.acceptance = g.acceptance ?? ''
  form.dateRange = g.start_date && g.end_date ? [g.start_date, g.end_date] : []
  form.daily_minutes = g.daily_minutes
  form.direction_id = g.direction_id
  form.direction_name = g.direction_name ?? ''
  form.weekdays = (g.weekdays || '').split(',').filter(Boolean).map(Number)
  form.status = g.status
  pendingFiles.value = []
  dialogVisible.value = true
}

async function submit() {
  if (!formRef.value) return
  const ok = await formRef.value.validate().catch(() => false)
  if (!ok) return

  const payload: GoalPayload = {
    title: form.title.trim(),
    description: form.description.trim() || null,
    acceptance: form.acceptance.trim() || null,
    start_date: form.dateRange?.[0] ?? null,
    end_date: form.dateRange?.[1] ?? null,
    daily_minutes: form.daily_minutes,
    direction_id: form.direction_id,
    direction_name: form.direction_name.trim() || null,
    weekdays: form.weekdays.length ? [...form.weekdays].sort((a, b) => a - b).join(',') : null,
    status: form.status,
  }

  submitting.value = true
  try {
    if (editingId.value) {
      await goalApi.update(editingId.value, payload)
      ElMessage.success('目标已更新')
    } else {
      const g = await goalApi.create(payload)
      // 新建时带的资料：目标建好后再逐个上传，失败只提示、不阻断
      const files = pendingFiles.value.map((f) => f.raw).filter(Boolean) as File[]
      let uploaded = 0
      for (const f of files) {
        try {
          await materialApi.upload(g.id, f)
          uploaded++
        } catch {
          /* 单个文件失败已由拦截器提示 */
        }
      }
      ElMessage.success(
        files.length
          ? `目标创建成功，已上传 ${uploaded}/${files.length} 份资料`
          : '目标创建成功',
      )
      dialogVisible.value = false
      router.push(`/goals/${g.id}`)
      return
    }
    dialogVisible.value = false
    await load()
  } catch {
    /* 拦截器已提示 */
  } finally {
    submitting.value = false
  }
}

function previewText(p: DeletePreviewOut) {
  const w = p.would_delete || {}
  const parts = [
    `任务 ${w.task ?? 0} 个`,
    `打卡记录 ${w.checkin ?? 0} 条`,
    `复盘 ${w.review ?? 0} 份`,
    `资料 ${w.material ?? 0} 份`,
    `知识点 ${w.knowledge_point ?? 0} 条`,
    `计划 ${w.plan ?? 0} 份`,
  ]
  let text = `删除「${p.goal_title}」会连带删掉：${parts.join('、')}。`
  if (p.checked_in_tasks > 0) {
    text += `\n其中 ${p.checked_in_tasks} 个任务已经有打卡记录，删掉不可恢复。`
  }
  return text
}

async function removeGoal(g: GoalOut) {
  let preview: DeletePreviewOut
  try {
    preview = await goalApi.previewDelete(g.id)
  } catch {
    return
  }

  try {
    await ElMessageBox.confirm(previewText(preview), '删除前先确认', {
      confirmButtonText: '确认删除',
      cancelButtonText: '再想想',
      type: 'warning',
      customStyle: { whiteSpace: 'pre-line' },
    })
  } catch {
    return
  }

  try {
    const res = await goalApi.remove(g.id)
    ElMessage.success(res.message || '已删除')
    await load()
  } catch {
    /* 拦截器已提示 */
  }
}

async function quickStatus(g: GoalOut, status: GoalStatus) {
  try {
    await goalApi.update(g.id, { status })
    ElMessage.success('状态已更新')
    await load()
  } catch {
    /* ignore */
  }
}

onMounted(() => load())
useDataSync(() => load(true))
</script>

<template>
  <div v-loading="loading">
    <div class="sp-page-head">
      <div>
        <h1 class="sp-page-title">我的目标</h1>
        <p class="sp-page-desc">每个目标是一条完整的学习链路：资料 → 知识点 → 计划 → 打卡 → 复盘</p>
      </div>
      <div class="head-actions">
        <el-button type="primary" :icon="'Plus'" @click="openCreate">新建目标</el-button>
      </div>
    </div>

    <el-empty v-if="!loading && allGoals.length === 0" description="还没有学习目标">
      <el-button type="primary" @click="openCreate">建第一个目标</el-button>
    </el-empty>

    <template v-else>
      <!-- 统计条 -->
      <div class="stat-strip">
        <div class="stat"><b>{{ counts.active }}</b><span>进行中</span></div>
        <div class="stat"><b>{{ counts.done }}</b><span>已完成</span></div>
        <div class="stat"><b>{{ overview?.streak ?? 0 }}</b><span>连续打卡 · 天</span></div>
        <div class="stat"><b>{{ weekMinutes }}</b><span>本周实际学习 · 分钟</span></div>
      </div>

      <!-- 今天要做的 -->
      <div v-if="todayList.length" class="today-panel">
        <div class="today-head">
          <b>今天要做的</b>
          <span>{{ todayLabel }}</span>
        </div>
        <div
          v-for="t in todayList.slice(0, 4)"
          :key="t.id"
          class="today-row"
          :class="t.status === 'done' ? 'is-done' : 'is-pending'"
        >
          <button
            type="button"
            class="tick"
            :class="{ on: t.status === 'done' }"
            :disabled="t.status === 'done' || completingId === t.id"
            :title="t.status === 'done' ? '已完成' : '点一下完成并打卡'"
            @click="completeTask(t)"
          >
            <svg v-if="t.status === 'done'" viewBox="0 0 16 16"><path d="M3.5 8.4l3 3 6-6.4" /></svg>
          </button>
          <span class="t-title" :class="{ done: t.status === 'done' }">{{ t.title }}</span>
          <span class="t-goal">{{ goalTitle(t.goal_id) }}</span>
          <router-link class="t-go" :to="`/goals/${t.goal_id}`">
            {{ t.status === 'done' ? '已完成' : '去打卡 →' }}
          </router-link>
        </div>
        <div v-if="todayList.length > 4" class="today-more">还有 {{ todayList.length - 4 }} 项今天的任务</div>
      </div>

      <!-- 分组切换 + 排序 -->
      <div class="list-tabs">
        <button type="button" class="tab" :class="{ on: activeTab === 'active' }" @click="activeTab = 'active'">
          进行中 {{ counts.active }}
        </button>
        <button type="button" class="tab" :class="{ on: activeTab === 'done' }" @click="activeTab = 'done'">
          已完成 {{ counts.done }}
        </button>
        <button type="button" class="tab" :class="{ on: activeTab === 'all' }" @click="activeTab = 'all'">
          全部 {{ allGoals.length }}
        </button>
        <el-dropdown class="sort-dd" trigger="click" @command="setSort">
          <span class="sort-btn">{{ SORT_LABELS[sortBy] }} <el-icon><ArrowDown /></el-icon></span>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="recent">按最近更新</el-dropdown-item>
              <el-dropdown-item command="deadline">按截止日期</el-dropdown-item>
              <el-dropdown-item command="progress">按进度</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>

      <div v-if="goals.length === 0" class="tab-empty">
        <p>
          {{ activeTab === 'active' ? '没有进行中的目标' : activeTab === 'done' ? '还没有完成的目标' : '这个分组里还没有目标' }}
        </p>
        <el-button v-if="activeTab === 'active' && counts.done > 0" text type="primary" @click="activeTab = 'all'">
          查看全部目标
        </el-button>
      </div>

      <div v-else class="goal-grid">
        <div
          v-for="g in goals"
          :key="g.id"
          class="sp-card goal-card"
          :class="{ 'is-active': g.status === 'active' }"
          @click="router.push(`/goals/${g.id}`)"
        >
          <div class="goal-head">
            <span class="goal-title">{{ g.title }}</span>
            <span class="status-pill" :class="g.status">{{ statusLabel[g.status] ?? g.status }}</span>
          </div>

          <p class="goal-desc">{{ g.description || g.acceptance || '还没有写描述' }}</p>

          <div class="goal-progress">
            <b>{{ progressOf(g).percent }}%</b>
            <span class="pbar"><i :style="{ width: progressOf(g).percent + '%' }" /></span>
            <span class="pmeta">{{ dayInfo(g) }}</span>
          </div>

          <div
            v-if="nextTaskMap.get(g.id)"
            class="goal-next"
            @click.stop="router.push(`/goals/${g.id}`)"
          >
            <span class="next-text">{{ nextText(g) }}</span>
            <span class="next-go">去看 →</span>
          </div>

          <div class="goal-foot" @click.stop>
            <span class="goal-facts">
              <span v-if="g.direction_name" class="fact">{{ g.direction_name }}</span>
              <span class="fact">{{ g.daily_minutes }} 分钟/天</span>
              <span v-if="shortRange(g)" class="fact">{{ shortRange(g) }}</span>
            </span>
            <span class="goal-acts">
              <el-button text circle size="small" :icon="'Edit'" title="编辑" @click="openEdit(g)" />
              <el-button
                v-if="g.status !== 'done'"
                text
                circle
                size="small"
                :icon="'Check'"
                title="标记完成"
                @click="quickStatus(g, 'done')"
              />
              <el-button
                v-else
                text
                circle
                size="small"
                :icon="'Refresh'"
                title="恢复进行中"
                @click="quickStatus(g, 'active')"
              />
              <el-button text circle size="small" type="danger" :icon="'Delete'" title="删除" @click="removeGoal(g)" />
            </span>
          </div>
        </div>

        <!-- 新建引导卡 -->
        <div class="new-card" role="button" tabindex="0" @click="openCreate" @keyup.enter="openCreate">
          <span class="new-plus">＋</span>
          <b>再建一个目标</b>
          <span class="new-hint">从一份资料开始，自动拆成每天的任务</span>
        </div>
      </div>
    </template>

    <!-- 新建 / 编辑：单栏表单，占满弹窗宽度 -->
    <el-dialog
      v-model="dialogVisible"
      width="720px"
      class="goal-dialog"
      destroy-on-close
    >
      <template #header>
        <div class="gd-head">
          <h3 class="gd-title">{{ editingId ? '编辑目标' : '新建学习目标' }}</h3>
          <p class="gd-sub">先说清要去哪，剩下的交给计划</p>
        </div>
      </template>
      <div class="gd-grid">
        <!-- ===== 左：表单 ===== -->
        <el-form ref="formRef" :model="form" :rules="rules" label-position="top" class="gd-form">
          <el-form-item label="目标名称" prop="title">
            <el-input
              v-model="form.title"
              placeholder="例如：两个月啃完《深入理解计算机系统》"
              maxlength="200"
              show-word-limit
            />
          </el-form-item>

          <el-form-item label="完成标准（可选）">
            <el-input
              v-model="form.acceptance"
              type="textarea"
              :rows="2"
              maxlength="2000"
              placeholder="能独立看懂 CSAPP 第 1-6 章，并做完课后习题"
            />
            <div class="gd-field-hint">写清“怎样才算完成”，计划才有终点
              <span class="gd-chips">
                <button type="button" @click="form.acceptance = '能复述核心概念'">能复述概念</button>
                <button type="button" @click="form.acceptance = '能独立完成课后练习'">做完习题</button>
                <button type="button" @click="form.acceptance = '能不看资料写出示例代码'">能写出代码</button>
              </span>
            </div>
          </el-form-item>

          <el-form-item label="学习资料（可选，支持 PDF / Word / TXT / MD）">
            <el-upload
              ref="uploadRef"
              v-model:file-list="pendingFiles"
              :auto-upload="false"
              :accept="ACCEPT_TYPES"
              multiple
              drag
              class="gd-upload"
            >
              <el-icon class="gd-upload-icon"><UploadFilled /></el-icon>
              <div class="gd-upload-text">把资料拖到这里，或<em>点击选择文件</em></div>
              <div class="gd-upload-hint">创建目标后自动上传到该目标下，单个文件不超过 20MB</div>
            </el-upload>
          </el-form-item>

          <div class="gd-two">
            <el-form-item label="学习方向（可选）">
              <el-input
                v-model="form.direction_name"
                placeholder="可直接填写，例如：计算机科学"
                maxlength="64"
                clearable
              >
                <template #suffix>
                  <el-dropdown trigger="click" @command="(id: number) => { form.direction_id = id; const d = directions.find(x => x.id === id); if (d) form.direction_name = d.name }">
                    <span class="gd-dir-pick">常用 <el-icon><ArrowDown /></el-icon></span>
                    <template #dropdown>
                      <el-dropdown-menu>
                        <el-dropdown-item v-for="d in directions" :key="d.id" :command="d.id">
                          {{ d.name }}
                        </el-dropdown-item>
                      </el-dropdown-menu>
                    </template>
                  </el-dropdown>
                </template>
              </el-input>
            </el-form-item>
            <el-form-item label="起止日期（可选）">
              <el-date-picker
                v-model="form.dateRange"
                type="daterange"
                value-format="YYYY-MM-DD"
                start-placeholder="开始"
                end-placeholder="结束"
                style="width: 100%"
              />
            </el-form-item>
          </div>

          <el-form-item v-if="editingId" label="状态">
            <el-radio-group v-model="form.status">
              <el-radio value="active">进行中</el-radio>
              <el-radio value="done">已完成</el-radio>
              <el-radio value="archived">已归档</el-radio>
            </el-radio-group>
          </el-form-item>

          <el-form-item label="每天能投入多少分钟" prop="daily_minutes">
            <el-slider v-model="form.daily_minutes" :min="10" :max="480" :step="10" show-input />
          </el-form-item>

          <el-form-item label="每周哪几天学">
            <div class="gd-week">
              <button
                v-for="(lb, i) in WEEK_LABELS"
                :key="lb"
                type="button"
                class="gd-day"
                :class="{ on: form.weekdays.includes(i + 1) }"
                @click="toggleWeekday(i + 1)"
              >{{ lb }}</button>
            </div>
            <span class="gd-week-hint">不选 = 每天学；选了之后计划只排在选中的日子</span>
          </el-form-item>

          <el-form-item label="描述（可选）">
            <el-input
              v-model="form.description"
              type="textarea"
              :rows="3"
              placeholder="为什么学这个？学到什么程度算完成？"
            />
          </el-form-item>
        </el-form>

      </div>
      <template #footer>
        <span class="gd-foot-hint">先建目标，再绑定资料，系统会自动拆任务</span>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">
          {{ editingId ? '保存' : '创建' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.head-actions { display: flex; gap: var(--s2); align-items: center; }

/* ---------- 顶部统计条 ---------- */
.stat-strip {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--r-card);
  padding: 14px 0;
  margin-bottom: var(--s4);
}
.stat { position: relative; text-align: center; }
.stat + .stat::before {
  content: '';
  position: absolute;
  left: 0; top: 4px; bottom: 4px;
  width: 1px;
  background: var(--line-soft);
}
.stat b {
  display: block;
  font-family: var(--font-serif);
  font-size: 22px;
  font-weight: 600;
  line-height: 1.25;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.stat span { font-size: 12px; color: var(--t3); }

/* ---------- 今天要做的 ---------- */
.today-panel {
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--r-card);
  margin-bottom: var(--s4);
  overflow: hidden;
}
.today-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  padding: 11px 16px;
  border-bottom: 1px solid var(--line-soft);
}
.today-head b { font-family: var(--font-serif); font-size: 14px; font-weight: 600; color: var(--ink); }
.today-head span { font-size: 12px; color: var(--t3); }

.today-row {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 16px;
  border-bottom: 1px solid var(--line-soft);
  font-size: 13px;
  color: var(--t2);
}
.today-row:last-of-type { border-bottom: none; }
.today-row.is-pending { background: var(--accent-soft); color: var(--ink); }
.today-row.is-pending::before {
  content: '';
  position: absolute;
  left: 0; top: 0; bottom: 0;
  width: 2px;
  background: var(--accent);
}
.tick {
  width: 16px; height: 16px;
  flex: none;
  padding: 0;
  border-radius: 50%;
  border: 1px solid var(--accent);
  background: transparent;
  display: grid;
  place-items: center;
  cursor: pointer;
  transition: background var(--dur) var(--ease);
}
.tick:hover:not(:disabled) { background: var(--accent-soft); }
.tick:disabled { cursor: default; }
.tick.on { background: var(--dot-done); border-color: var(--dot-done); }
.tick svg {
  width: 10px; height: 10px;
  fill: none;
  stroke: var(--paper);
  stroke-width: 2.2;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.t-title { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.t-title.done { color: var(--t3); text-decoration: line-through; }
.t-goal {
  max-width: 190px;
  font-size: 11px;
  color: var(--t3);
  border: 1px solid var(--line);
  border-radius: 999px;
  padding: 1px 8px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.t-go { margin-left: auto; flex: none; font-size: 12px; color: var(--accent); text-decoration: none; white-space: nowrap; }
.t-go:hover { text-decoration: underline; }
.today-more { padding: 8px 16px; font-size: 12px; color: var(--t3); border-top: 1px solid var(--line-soft); }

/* ---------- 分组切换 + 排序 ---------- */
.list-tabs {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-bottom: var(--s3);
  border-bottom: 1px solid var(--line);
}
.tab {
  border: none;
  background: transparent;
  padding: 8px 12px;
  margin-bottom: -1px;
  border-bottom: 2px solid transparent;
  font-family: var(--font-sans);
  font-size: 13px;
  color: var(--t3);
  cursor: pointer;
  transition: color var(--dur) var(--ease);
}
.tab:hover { color: var(--ink); }
.tab.on { color: var(--accent); border-bottom-color: var(--accent); font-weight: 600; }
.sort-dd { margin-left: auto; }
.sort-btn {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 6px 2px;
  font-size: 12px;
  color: var(--t3);
  cursor: pointer;
  outline: none;
}
.sort-btn:hover { color: var(--accent); }
.tab-empty {
  padding: 36px 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  color: var(--t3);
  font-size: 13px;
}
.tab-empty p { margin: 0; }

/* ---------- 目标卡片 ---------- */
.goal-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
  gap: var(--s4);
}
.goal-card {
  position: relative;
  display: flex;
  flex-direction: column;
  padding: var(--s4) var(--s5);
  cursor: pointer;
  transition: border-color var(--dur) var(--ease), background var(--dur) var(--ease);
}
.goal-card:hover { border-color: var(--accent); background: var(--paper-warm); }
.goal-card.is-active::before {
  content: '';
  position: absolute;
  left: 0; top: 14px; bottom: 14px;
  width: 2px;
  border-radius: 1px;
  background: var(--accent);
}

.goal-head { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--s2); margin-bottom: 6px; }
.goal-title {
  font-family: var(--font-serif);
  font-size: 16px;
  font-weight: 600;
  line-height: 1.45;
  color: var(--ink);
}
.status-pill {
  flex: none;
  margin-top: 3px;
  padding: 1px 9px;
  font-size: 11px;
  line-height: 1.5;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--paper);
  color: var(--t2);
  white-space: nowrap;
}
.status-pill.active { color: var(--accent); border-color: var(--accent); background: var(--accent-soft); }
.status-pill.done { color: var(--dot-done); border-color: var(--dot-done); background: var(--done-wash); }

.goal-desc {
  color: var(--t2);
  font-size: 13px;
  line-height: 1.65;
  margin: 0 0 12px;
  min-height: 42px;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.goal-progress {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
  font-size: 12px;
  color: var(--t3);
}
.goal-progress b {
  min-width: 32px;
  font-family: var(--font-sans);
  font-size: 12px;
  font-weight: 600;
  color: var(--accent);
  font-variant-numeric: tabular-nums;
}
.pbar { flex: 1; height: 5px; border-radius: 3px; background: var(--line-soft); overflow: hidden; }
.pbar i { display: block; height: 100%; border-radius: 3px; background: var(--accent); transition: width 300ms var(--ease); }
.pmeta { white-space: nowrap; font-variant-numeric: tabular-nums; }

.goal-next {
  position: relative;
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
  padding: 7px 10px;
  border-radius: var(--r-row);
  background: var(--accent-soft);
  font-size: 12px;
  color: var(--ink);
  cursor: pointer;
}
.goal-next::before {
  content: '';
  position: absolute;
  left: 0; top: 0; bottom: 0;
  width: 2px;
  border-radius: 1px;
  background: var(--accent);
}
.next-text { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.next-go { flex: none; color: var(--accent); }

.goal-foot {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: auto;
  padding-top: 10px;
  border-top: 1px solid var(--line-soft);
}
.goal-facts {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--t3);
  overflow: hidden;
}
.fact { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.fact + .fact::before { content: '·'; margin-right: 8px; color: var(--rule-soft); }
.goal-acts { flex: none; display: flex; align-items: center; }
.goal-acts :deep(.el-button) { padding: 5px; margin-left: 0; height: auto; font-size: 12px; }
.goal-acts :deep(.el-button + .el-button) { margin-left: 2px; }
.goal-acts :deep(.el-button .el-icon) { font-size: 14px; }

/* ---------- 新建引导卡 ---------- */
.new-card {
  min-height: 188px;
  padding: var(--s5);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  text-align: center;
  border: 1px dashed var(--line);
  border-radius: var(--r-card);
  cursor: pointer;
  transition: border-color var(--dur) var(--ease), background var(--dur) var(--ease);
}
.new-card:hover { border-color: var(--accent); background: var(--paper-warm); }
.new-plus {
  width: 30px; height: 30px;
  margin-bottom: 2px;
  display: grid;
  place-items: center;
  border: 1px dashed var(--accent);
  border-radius: 9px;
  color: var(--accent);
  font-size: 18px;
  line-height: 1;
}
.new-card b { font-family: var(--font-serif); font-size: 13px; font-weight: 600; color: var(--t2); }
.new-hint { font-size: 12px; color: var(--t3); }

@media (max-width: 760px) {
  .stat-strip { grid-template-columns: repeat(2, 1fr); row-gap: 12px; }
  .stat:nth-child(3)::before { display: none; }
  .goal-grid { grid-template-columns: 1fr; }
  .t-goal { display: none; }
}

/* ---------- 新建目标弹窗：左表单 + 右预览 ---------- */
/* 弹窗容器本身的样式在文件末尾的非 scoped 块里：
   el-dialog 被 teleport 到 body，scoped 的 data-v 属性对不上它的根元素。 */
.gd-head { padding-right: 32px; }
.gd-title { margin: 0; font-family: var(--font-serif); font-size: 20px; font-weight: 600; color: var(--ink); }
.gd-sub { margin: 4px 0 0; font-size: 12.5px; color: var(--t3); }
.gd-grid {
  display: block;
}
.gd-form { min-width: 0; }
.gd-two { display: grid; grid-template-columns: 1fr 1fr; gap: 0 var(--s4); }
/* 两列并排时标签长度不同：统一标签高度并让标签单行省略，输入框才能水平对齐 */
.gd-two :deep(.el-form-item__label) {
  height: 24px;
  line-height: 24px;
  padding-bottom: 4px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.gd-field-hint { width: 100%; font-size: 11.5px; color: var(--t3); margin-top: 2px; }
.gd-chips { display: inline-flex; gap: 6px; margin-left: 8px; }
.gd-chips button {
  border: 1px solid var(--line); background: var(--paper);
  color: var(--t2); font-size: 11px; padding: 1px 8px;
  border-radius: 999px; cursor: pointer;
}
.gd-chips button:hover { border-color: var(--accent); color: var(--accent); }

/* 上传区：拖拽区沿用主题色 */
.gd-upload { width: 100%; }
.gd-upload :deep(.el-upload-dragger) {
  padding: 18px 12px;
  background: var(--paper-soft);
  border: 1px dashed var(--line);
  border-radius: var(--r-row);
}
.gd-upload :deep(.el-upload-dragger:hover) { border-color: var(--accent); }
.gd-upload-icon { font-size: 26px; color: var(--accent); margin-bottom: 6px; }
.gd-upload-text { font-size: 13px; color: var(--t2); }
.gd-upload-text em { font-style: normal; color: var(--accent); font-weight: 600; }
.gd-upload-hint { font-size: 11.5px; color: var(--t3); margin-top: 4px; }

.gd-dir-pick {
  display: inline-flex; align-items: center; gap: 2px;
  font-size: 12px; color: var(--t3); cursor: pointer; padding-left: 6px;
}
.gd-dir-pick:hover { color: var(--accent); }

/* 每周哪几天学 */
.gd-week { display: flex; gap: 8px; flex-wrap: wrap; }
.gd-day {
  width: 38px; height: 38px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--paper);
  color: var(--t2);
  font-family: var(--font-sans);
  font-size: 14px;
  cursor: pointer;
  transition: all var(--dur) var(--ease);
}
.gd-day:hover { border-color: var(--accent); color: var(--accent); }
.gd-day.on {
  background: var(--accent);
  border-color: var(--accent);
  color: var(--paper);
  font-weight: 600;
}
.gd-week-hint { display: block; font-size: 11.5px; color: var(--t3); margin-top: 6px; }

/* 右侧预览 */
.gd-preview {
  min-width: 0;
  /* 通高侧栏：底部延伸出内容区，像模板里那整列米色面板 */
  background: var(--paper-soft);
  border-left: 1px solid var(--line);
  border-radius: 0;
  padding: var(--s4) var(--s5);
  align-self: stretch;
  margin: 0 calc(-1 * var(--gd-pad-x)) calc(-1 * var(--s3)) 0;
}
.gd-preview-title {
  display: flex; align-items: center; gap: 8px;
  font-family: var(--font-serif); font-weight: 600; font-size: 15px; color: var(--ink);
}
.gd-preview-bar { width: 3px; height: 14px; border-radius: 2px; background: var(--accent); }
.gd-preview-sub { font-size: 12px; color: var(--t3); margin: 4px 0 var(--s4); }

.gd-stats {
  display: grid; grid-template-columns: repeat(3, 1fr);
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--r-row);
  overflow: hidden;
  margin-bottom: var(--s4);
}
.gd-stat {
  padding: 10px 6px; text-align: center;
  border-right: 1px solid var(--line-soft);
  display: flex; flex-direction: column; align-items: center; gap: 2px;
}
.gd-stat:last-child { border-right: none; }
/* 统计数字：统一用无衬线等宽数字，避免衬线字形忽大忽小、歪斜 */
.gd-stat b {
  display: block;
  min-width: 3ch;
  height: 27px;
  font-family: var(--font-sans);
  font-size: 21px;
  font-weight: 600;
  line-height: 27px;
  letter-spacing: 0;
  text-align: center;
  color: var(--ink);
  font-variant-numeric: lining-nums tabular-nums;
  font-feature-settings: 'lnum' 1, 'tnum' 1;
}
.gd-stat span { font-size: 11px; color: var(--t3); font-variant-numeric: tabular-nums; }

.gd-preview-sheet {
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--r-row);
  overflow: hidden;
  margin-bottom: var(--s5);
}
.gd-preview-row {
  position: relative;
  display: flex; align-items: center; gap: 10px;
  padding: 9px 12px;
  border-bottom: 1px solid var(--line-soft);
  font-size: 12.5px; color: var(--t2);
}
.gd-preview-day {
  width: 24px; flex: none;
  font-family: var(--font-sans);
  font-size: 12px;
  color: var(--t3);
  font-variant-numeric: lining-nums tabular-nums;
  font-feature-settings: 'lnum' 1, 'tnum' 1;
}
.gd-preview-text { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.gd-preview-row.is-today { background: var(--accent-soft); color: var(--ink); font-weight: 500; }
.gd-preview-row.is-today::before {
  content: ''; position: absolute; left: 0; top: 7px; bottom: 7px;
  width: 2px; border-radius: 1px; background: var(--accent);
}
.gd-preview-row.is-today .gd-preview-day { color: var(--accent); font-weight: 600; }
.gd-preview-tag {
  font-size: 11px; color: var(--accent);
  border: 1px solid var(--accent); border-radius: 999px; padding: 0 8px;
}
.gd-preview-foot {
  padding: 8px 12px; font-size: 11.5px; color: var(--t3);
  display: flex; align-items: center; gap: 6px;
}
.gd-preview-foot::before { content: ''; width: 6px; height: 6px; border-radius: 50%; background: var(--dot-done); }

.gd-mile-title {
  font-size: 12px; font-weight: 600; color: var(--t2);
  letter-spacing: 0.06em; margin-bottom: var(--s2);
}
.gd-mile {
  display: flex; gap: 10px; align-items: flex-start;
  padding: 6px 0;
}
.gd-mile-dot {
  width: 8px; height: 8px; flex: none; margin-top: 6px;
  border-radius: 50%; border: 1.5px solid var(--accent); background: var(--paper);
}
.gd-mile b { display: block; font-size: 12.5px; font-weight: 500; color: var(--ink); }
.gd-mile span { font-size: 11.5px; color: var(--t3); }

.goal-dialog :deep(.el-dialog__footer) {
  display: flex; align-items: center; gap: var(--s2);
}
.gd-foot-hint { margin-right: auto; font-size: 12px; color: var(--t3); }

@media (max-width: 820px) {
  .gd-grid { grid-template-columns: 1fr; }
  .gd-preview { display: none; }
}
</style>

<!-- 非 scoped：el-dialog 被 teleport 到 body，必须用全局选择器才能命中 -->
<style>
/* 弹窗容器：圆角面板，内容区留白，弹窗内部滚动（不把整页撑出去），页脚固定 */
.goal-dialog {
  --gd-pad-x: 28px;
  border-radius: 18px !important;
  overflow: hidden;
  /* 覆盖 Element Plus 默认的 15vh 上边距：保证整窗不超出视口，页脚始终可见 */
  margin: 32px auto !important;
  max-height: calc(100vh - 64px);
  display: flex;
  flex-direction: column;
}
.goal-dialog .el-dialog__header {
  padding: 22px var(--gd-pad-x) 12px;
  margin: 0;
  border-bottom: none;
}
.goal-dialog .el-dialog__headerbtn { top: 16px; right: 16px; }
.goal-dialog .el-dialog__body {
  padding: 0 var(--gd-pad-x) 12px;
  overflow-y: auto;
  flex: 1;
  min-height: 0;
}
.goal-dialog .el-dialog__footer {
  padding: 14px var(--gd-pad-x) 18px;
  border-top: 1px solid var(--line-soft);
  display: flex;
  align-items: center;
  gap: var(--s2);
  flex: none;
}
</style>

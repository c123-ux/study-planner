<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { materialApi, planApi, taskApi } from '../api'
import type { GoalOut, MaterialOut, PlanOut, TaskOut } from '../api/types'
import AiLoading from './AiLoading.vue'

const props = defineProps<{ goal: GoalOut }>()
const emit = defineEmits<{ (e: 'changed'): void }>()
const router = useRouter()

const loading = ref(true)
const generating = ref(false)
const genError = ref('')
const plans = ref<PlanOut[]>([])
const tasks = ref<TaskOut[]>([])
const materials = ref<MaterialOut[]>([])
const activePlanId = ref<number | null>(null)

const genForm = ref({
  days: 7,
  start_date: '' as string,
  replace: true,
})

const todayStr = new Date().toISOString().slice(0, 10)

const currentPlan = computed(() => plans.value.find((p) => p.id === activePlanId.value) ?? null)

const daysInGoal = computed(() => {
  const g = props.goal
  if (!g.start_date || !g.end_date) return 0
  const a = new Date(g.start_date + 'T00:00:00').getTime()
  const b = new Date(g.end_date + 'T00:00:00').getTime()
  if (Number.isNaN(a) || Number.isNaN(b)) return 0
  return Math.max(0, Math.round((b - a) / 86400000) + 1)
})

function rowClass({ row }: { row: TaskOut }) {
  const cls: string[] = []
  if (row.task_date === todayStr) cls.push('row-current')
  if (row.status === 'done') cls.push('row-done')
  return cls.join(' ')
}

function statusTag(s: string) {
  if (s === 'done') return { dot: 'dot-done', text: '已完成' }
  if (s === 'skipped') return { dot: 'dot-idle', text: '已跳过' }
  return { dot: 'dot-todo', text: '待完成' }
}

async function load() {
  loading.value = true
  try {
    const [p, m] = await Promise.all([
      planApi.list({ goal_id: props.goal.id }).catch(() => [] as PlanOut[]),
      materialApi.list({ goal_id: props.goal.id }).catch(() => [] as MaterialOut[]),
    ])
    plans.value = p
    materials.value = m
    if (p.length > 0) {
      const keep = p.find((x) => x.id === activePlanId.value)
      activePlanId.value = (keep ?? p[0]).id
      await loadTasks()
    } else {
      activePlanId.value = null
      tasks.value = []
    }
  } finally {
    loading.value = false
  }
}

async function loadTasks() {
  if (!activePlanId.value) {
    tasks.value = []
    return
  }
  tasks.value = await taskApi
    .list({ plan_id: activePlanId.value })
    .catch(() => [] as TaskOut[])
}

async function switchPlan(id: number) {
  activePlanId.value = id
  await loadTasks()
}

async function generate() {
  if (generating.value) return  // 防连点：请求还在飞时直接忽略第二次点击
  if (materials.value.length === 0) {
    ElMessage.warning('先去「资料与知识点」上传一份资料，AI 才有东西可依据')
    return
  }
  if (tasks.value.some((t) => t.status === 'done') && genForm.value.replace) {
    try {
      await ElMessageBox.confirm(
        '重新生成会替换掉当前计划里没有打卡记录的任务。已经打过卡的任务会保留。继续吗？',
        '重新生成计划',
        { confirmButtonText: '继续生成', cancelButtonText: '取消', type: 'warning' },
      )
    } catch {
      return
    }
  }

  generating.value = true
  genError.value = ''
  try {
    const res = await planApi.generate(
      props.goal.id,
      genForm.value.days,
      genForm.value.start_date || null,
      genForm.value.replace,
    )
    if (res.ok) {
      ElMessage.success(res.message || `已生成 ${res.task_count} 个任务`)
      if (res.mode === 'mock') {
        ElMessage.info('当前未配置 DeepSeek Key，这份计划是演示数据；配上 Key 后重新生成即为真实结果')
      }
      if (res.dropped > 0) {
        ElMessage.warning(`有 ${res.dropped} 条数据格式不合格被丢弃`)
      }
      if (res.plan_id) activePlanId.value = res.plan_id
      await load()
      emit('changed')
    } else {
      genError.value = res.message || '生成失败'
      ElMessage.error(genError.value)
    }
  } catch {
    genError.value = '请求失败或连接中断，请确认后端服务正常后重试'
    /* 拦截器已提示 */
  } finally {
    generating.value = false
  }
}

async function markDone(row: TaskOut) {
  try {
    if (row.status === 'done') {
      await taskApi.setStatus(row.id, 'pending')
      row.status = 'pending'
    } else {
      await taskApi.setStatus(row.id, 'done')
      row.status = 'done'
    }
    emit('changed')
  } catch {
    /* ignore */
  }
}

onMounted(load)
defineExpose({ reload: load })
</script>

<template>
  <div v-loading="loading">
    <!-- 生成控制条 -->
    <div class="gen-bar">
      <div class="gen-fields">
        <span class="gen-label">计划天数</span>
        <el-input-number v-model="genForm.days" :min="1" :max="60" size="default" style="width: 110px" />
        <span class="gen-label">开始日期</span>
        <el-date-picker
          v-model="genForm.start_date"
          type="date"
          value-format="YYYY-MM-DD"
          placeholder="默认今天"
          style="width: 150px"
        />
        <el-checkbox v-model="genForm.replace">替换旧计划</el-checkbox>
        <span v-if="daysInGoal > 0" class="sp-muted">目标跨度为 {{ daysInGoal }} 天</span>
      </div>
      <div class="gen-btns">
        <el-button size="default" @click="router.push(`/learn?goal=${props.goal.id}`)">去学习</el-button>
        <el-button type="primary" :loading="generating" :icon="'MagicStick'" @click="generate">
          {{ generating ? 'AI 正在排计划…' : 'AI 生成按天计划' }}
        </el-button>
      </div>
    </div>

    <!-- 生成失败时把原因留在页面上，不只是一闪而过的提示 -->
    <div v-if="genError" class="gen-error">
      <b>这次没有生成成功</b>
      <span class="gen-error-msg">{{ genError }}</span>
      <span class="gen-error-hint">可以先把模型的「推理等级」调低，或换一个更快的模型，再点一次生成。</span>
    </div>

    <!-- 多份计划时切换 -->
    <div v-if="plans.length > 1" class="plan-switch">
      <span class="sp-muted">历史计划：</span>
      <el-radio-group :model-value="activePlanId" size="small" @change="(v: any) => switchPlan(Number(v))">
        <el-radio-button v-for="p in plans" :key="p.id" :value="p.id">
          #{{ p.id }} · {{ p.tasks?.length ?? 0 }} 天
        </el-radio-button>
      </el-radio-group>
    </div>

    <AiLoading v-if="generating" :detail="'AI 正在排每天的学习任务'" />

    <el-empty
      v-else-if="!loading && tasks.length === 0"
      description="还没有计划，点上面的按钮让 AI 生成"
      :image-size="90"
    />

    <template v-else-if="!generating">
      <el-table
        :data="tasks"
        :row-class-name="rowClass"
        :border="false"
        style="width: 100%"
      >
        <el-table-column label="天数" width="88" align="center">
          <template #default="{ row }">
            <div class="day-cell">
              <span class="day-num" :class="{ 'is-today': row.task_date === todayStr }">D{{ row.day_index }}</span>
              <span class="day-date">{{ row.task_date?.slice(5) ?? '—' }}</span>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="学习内容" min-width="300">
          <template #default="{ row }">
            <div class="content-cell">
              <div class="content-title">
                {{ row.title }}
                <span v-if="row.task_date === todayStr" class="today-mark">今天</span>
              </div>
              <div v-if="row.content" class="content-body">{{ row.content }}</div>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="验收方式" min-width="220">
          <template #default="{ row }">
            <span class="acceptance">{{ row.acceptance || '—' }}</span>
          </template>
        </el-table-column>

        <el-table-column label="时长" width="90" align="center">
          <template #default="{ row }">
            <span class="sp-sub">{{ row.est_minutes }} 分钟</span>
          </template>
        </el-table-column>

        <el-table-column label="状态" width="120" align="center">
          <template #default="{ row }">
            <span class="state">
              <span class="dot" :class="statusTag(row.status).dot"></span>
              {{ statusTag(row.status).text }}
            </span>
          </template>
        </el-table-column>

        <el-table-column label="操作" width="96" align="center">
          <template #default="{ row }">
            <el-button text size="small" type="primary" @click="markDone(row)">
              {{ row.status === 'done' ? '撤销' : '完成' }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <!-- AI 依据的资料 -->
      <div class="basis-block">
        <div class="basis-title">
          <el-icon><InfoFilled /></el-icon>
          <span>AI 依据的资料</span>
        </div>
        <div v-if="materials.length === 0" class="sp-muted">
          这份计划生成时还没有上传资料。
        </div>
        <ul v-else class="basis-list">
          <li v-for="m in materials" :key="m.id">
            <el-icon class="file-ico"><Document /></el-icon>
            <span class="basis-name">{{ m.filename }}</span>
            <span class="sp-muted">
              {{ m.file_type.toUpperCase() }} · {{ (m.text_length || 0).toLocaleString() }} 字
            </span>
          </li>
        </ul>
        <div class="basis-note sp-muted">
          这份计划依据以上资料生成于 {{ currentPlan?.created_at?.replace('T', ' ') ?? '—' }}。
          资料更新后可以点「AI 生成按天计划」重新排。
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.gen-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--s4);
  padding: var(--s3) var(--s4);
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: var(--r-row);
  margin-bottom: var(--s3);
  flex-wrap: wrap;
}
.gen-fields {
  display: flex;
  align-items: center;
  gap: var(--s3);
  flex-wrap: wrap;
}
.gen-label {
  font-size: 14px;
  color: var(--sp-text-2);
}
.gen-btns { display: flex; gap: var(--s2); flex: none; }

/* 生成失败：错误留在页面上，避免用户以为「转完圈就没了」 */
.gen-error {
  display: flex;
  flex-direction: column;
  gap: 3px;
  margin: 0 0 var(--s3);
  padding: 10px 14px;
  border: 1px solid var(--line);
  border-left: 3px solid var(--danger);
  border-radius: var(--r-row);
  background: var(--paper);
  font-size: 13px;
  color: var(--t2);
}
.gen-error b { color: var(--danger); font-weight: 600; }
.gen-error-msg { color: var(--ink); }
.gen-error-hint { font-size: 12px; color: var(--t3); }

.plan-switch {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

.day-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.day-num {
  font-weight: 500;
  font-size: 14px;
  color: var(--t2);
  font-variant-numeric: tabular-nums;
}
.day-num.is-today {
  color: var(--ink);
  font-weight: 600;
}
.day-date {
  font-size: 12px;
  color: var(--sp-text-3);
}

.content-cell {
  padding: 4px 0;
}
.content-title {
  font-size: 14px;
  font-weight: 500;
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 3px;
}
.today-mark {
  font-size: 12px;
  color: var(--accent);
  border: 1px solid var(--accent-soft);
  background: var(--accent-soft);
  border-radius: var(--r-key);
  padding: 0 8px;
  line-height: 18px;
}
.state {
  display: inline-flex;
  align-items: center;
  gap: var(--s1);
  font-size: 12px;
  color: var(--t2);
}
.content-body {
  font-size: 12px;
  color: var(--sp-text-3);
  line-height: 1.6;
}
.acceptance {
  font-size: 12px;
  color: var(--sp-text-2);
  line-height: 1.6;
}

.basis-block {
  margin-top: var(--s4);
  border: 1px solid var(--line);
  border-radius: var(--r-row);
  padding: var(--s3) var(--s4);
  background: var(--paper);
}
.basis-title {
  display: flex;
  align-items: center;
  gap: var(--s2);
  font-size: 14px;
  font-weight: 600;
  color: var(--sp-text-2);
  margin-bottom: 10px;
}
.basis-list {
  list-style: none;
  padding: 0;
  margin: 0 0 10px;
}
.basis-list li {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: var(--s1) 0;
  font-size: 12px;
}
.file-ico {
  color: var(--sp-blue);
  font-size: 14px;
}
.basis-name {
  color: var(--sp-text);
  max-width: 420px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.basis-note {
  line-height: 1.75;
  padding-top: var(--s2);
  border-top: 1px solid var(--line-soft);
}
</style>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useDataSync } from '../utils/dataSync'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { goalApi, reviewApi } from '../api'
import type { GoalOut, ReviewOut } from '../api/types'
import ReviewBody from '../components/ReviewBody.vue'
import AiLoading from '../components/AiLoading.vue'

const router = useRouter()
const loading = ref(true)
const generating = ref(false)
const goals = ref<GoalOut[]>([])
const reviews = ref<ReviewOut[]>([])
const genGoal = ref<number | ''>('')
const period = ref<string[]>([])
const extraNote = ref('')
const expanded = ref<number | null>(null)

const goalMap = computed(() => {
  const m = new Map<number, GoalOut>()
  goals.value.forEach((g) => m.set(g.id, g))
  return m
})

const shown = computed(() => reviews.value)

async function load() {
  loading.value = true
  try {
    const [g, r] = await Promise.all([
      goalApi.list().catch(() => [] as GoalOut[]),
      reviewApi.list().catch(() => [] as ReviewOut[]),
    ])
    goals.value = g
    reviews.value = r
    if (genGoal.value === '' && g.length > 0) genGoal.value = g[0].id
    if (r.length > 0 && expanded.value === null) expanded.value = r[0].id
  } finally {
    loading.value = false
  }
}

async function generate() {
  if (generating.value) return  // 防连点：请求还在飞时直接忽略第二次点击
  if (genGoal.value === '') {
    ElMessage.warning('先选一个目标')
    return
  }
  generating.value = true
  try {
    const res = await reviewApi.generate(
      Number(genGoal.value),
      period.value?.[0],
      period.value?.[1],
      extraNote.value.trim() || undefined,
    )
    if (res.ok) {
      ElMessage.success(res.message || '复盘已生成')
      extraNote.value = ''
      period.value = []
      await load()
    } else {
      ElMessage.error(res.message || '生成失败')
    }
  } catch {
    /* ignore */
  } finally {
    generating.value = false
  }
}

async function remove(r: ReviewOut) {
  try {
    await ElMessageBox.confirm('删除这份复盘？', '删除复盘', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await reviewApi.remove(r.id)
    reviews.value = reviews.value.filter((x) => x.id !== r.id)
    ElMessage.success('已删除')
  } catch {
    /* ignore */
  }
}

function toggle(id: number) {
  expanded.value = expanded.value === id ? null : id
}

onMounted(() => load())
useDataSync(() => load())
</script>

<template>
  <div v-loading="loading">
    <div class="sp-page-head">
      <div>
        <h1 class="sp-page-title">AI 复盘</h1>
        <p class="sp-page-desc">AI 会读你这段的打卡数据，告诉你节奏哪里对、哪里该调</p>
      </div>
    </div>

    <div class="gen-bar">
      <div class="gen-fields">
        <span class="gen-label">目标</span>
        <el-select v-model="genGoal" placeholder="选择目标" style="width: 190px">
          <el-option v-for="g in goals" :key="g.id" :label="g.title" :value="g.id" />
        </el-select>
        <el-date-picker
          v-model="period"
          type="daterange"
          value-format="YYYY-MM-DD"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          style="width: 260px"
        />
        <el-input
          v-model="extraNote"
          placeholder="补充说明（可选）"
          style="width: 200px"
          maxlength="200"
        />
      </div>
      <el-button type="primary" :loading="generating" :icon="'MagicStick'" @click="generate">
        {{ generating ? 'AI 正在复盘…' : '生成阶段复盘' }}
      </el-button>
    </div>

    <AiLoading v-if="generating" :detail="'AI 正在整理这段时间的打卡数据'" />

    <template v-else>
      <el-empty v-if="!loading && shown.length === 0" description="还没有复盘记录">
        <el-button v-if="goals.length === 0" type="primary" @click="router.push('/goals')">
          先去建一个目标
        </el-button>
      </el-empty>

      <div v-for="r in shown" :key="r.id" class="rv-card">
      <div class="rv-head" @click="toggle(r.id)">
        <div class="rv-left">
          <span class="rv-goal" @click.stop="router.push(`/goals/${r.goal_id}`)">
            {{ goalMap.get(r.goal_id)?.title ?? `目标 ${r.goal_id}` }}
          </span>
          <span class="rv-period">
            <el-icon><Calendar /></el-icon>
            {{ r.period_start }} → {{ r.period_end }}
          </span>
        </div>
        <div class="rv-right">
          <span class="sp-muted">{{ r.created_at?.replace('T', ' ').slice(0, 16) }}</span>
          <el-button text size="small" type="danger" @click.stop="remove(r)">删除</el-button>
          <el-icon class="rv-arrow" :class="{ open: expanded === r.id }"><ArrowDown /></el-icon>
        </div>
      </div>
      <div v-show="expanded === r.id" class="rv-body">
        <div class="rv-section">
          <div class="rv-label">阶段总结</div>
          <ReviewBody :content="r.content" />
        </div>
        <div v-if="r.suggestions" class="rv-section">
          <div class="rv-label">改进建议</div>
          <div class="rv-text suggestions">{{ r.suggestions }}</div>
        </div>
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
  margin-bottom: var(--s4);
  flex-wrap: wrap;
}
.gen-fields {
  display: flex;
  align-items: center;
  gap: var(--s2);
  flex-wrap: wrap;
}
.gen-gap { margin-left: var(--s3); }
.gen-label {
  font-size: 14px;
  color: var(--t2);
}

.rv-card {
  border: 1px solid var(--line);
  border-radius: var(--r-card);
  margin-bottom: var(--s3);
  overflow: hidden;
  background: var(--paper);
}
.rv-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--s3) var(--s4);
  cursor: pointer;
}
.rv-head:hover {
  background: var(--paper-soft);
}
.rv-left {
  display: flex;
  align-items: center;
  gap: var(--s3);
  min-width: 0;
}
.rv-goal {
  font-size: 14px;
  font-weight: 500;
  color: var(--t1);
  max-width: 320px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rv-period {
  display: flex;
  align-items: center;
  gap: var(--s1);
  font-size: 12px;
  color: var(--t3);
  font-variant-numeric: tabular-nums;
}
.rv-right {
  display: flex;
  align-items: center;
  gap: var(--s2);
}
.rv-arrow {
  transition: transform var(--dur) var(--ease);
  color: var(--t3);
  font-size: 12px;
}
.rv-arrow.open {
  transform: rotate(180deg);
}

.rv-body {
  padding: var(--s1) var(--s4) var(--s4);
  border-top: 1px solid var(--line-soft);
}
.rv-section {
  margin-top: var(--s3);
}
.rv-label {
  font-size: 12px;
  font-weight: 500;
  color: var(--t3);
  margin-bottom: 6px;
}
.rv-text {
  font-size: 14px;
  line-height: 1.9;
  color: var(--t1);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.rv-text.suggestions {
  padding-left: var(--s3);
  border-left: 2px solid var(--dot-todo);
  color: var(--t1);
}
</style>

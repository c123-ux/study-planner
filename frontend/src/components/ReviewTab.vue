<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { learnApi, reviewApi } from '../api'
import type { GoalOut, LearnSummaryOut, ReviewOut } from '../api/types'
import ReviewBody from './ReviewBody.vue'
import AiLoading from './AiLoading.vue'

const props = defineProps<{ goal: GoalOut }>()
const emit = defineEmits<{ (e: 'changed'): void }>()

const loading = ref(true)
const generating = ref(false)
const reviews = ref<ReviewOut[]>([])
const expanded = ref<number | null>(null)
const learnSummary = ref<LearnSummaryOut | null>(null)

const period = ref<string[]>([])
const extraNote = ref('')

async function load() {
  loading.value = true
  try {
    reviews.value = await reviewApi
      .list({ goal_id: props.goal.id })
      .catch(() => [] as ReviewOut[])
    learnSummary.value = await learnApi.summary().catch(() => null)
    if (reviews.value.length > 0 && expanded.value === null) {
      expanded.value = reviews.value[0].id
    }
  } finally {
    loading.value = false
  }
}

async function generate() {
  generating.value = true
  try {
    const res = await reviewApi.generate(
      props.goal.id,
      period.value?.[0],
      period.value?.[1],
      extraNote.value.trim() || undefined,
    )
    if (res.ok) {
      ElMessage.success(res.message || '复盘已生成')
      extraNote.value = ''
      period.value = []
      await load()
      emit('changed')
    } else {
      ElMessage.error(res.message || '复盘生成失败')
    }
  } catch {
    /* 拦截器已提示 */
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

onMounted(load)
defineExpose({ reload: load })
</script>

<template>
  <div v-loading="loading">
    <div class="gen-bar">
      <div class="gen-fields">
        <span class="gen-label">复盘区间</span>
        <el-date-picker
          v-model="period"
          type="daterange"
          value-format="YYYY-MM-DD"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          style="width: 300px"
        />
        <el-input
          v-model="extraNote"
          placeholder="补充说明（可选）"
          style="width: 260px"
          maxlength="200"
        />
      </div>
      <el-button type="primary" :loading="generating" :icon="'MagicStick'" @click="generate">
        {{ generating ? 'AI 正在复盘…' : 'AI 生成阶段复盘' }}
      </el-button>
    </div>

    <div v-if="learnSummary" class="learn-brief">
      <i class="dot dot-done" />
      本周新掌握 {{ learnSummary.mastered_week }} 个知识点 · 累计掌握 {{ learnSummary.mastered_total }} / {{ learnSummary.total_points }}
    </div>

    <AiLoading v-if="generating" :detail="'AI 正在整理这段时间的打卡数据'" />

    <template v-else>
      <el-empty v-if="reviews.length === 0" description="还没有复盘记录" :image-size="80" />

      <div v-for="r in reviews" :key="r.id" class="rv-card">
      <div class="rv-head" @click="toggle(r.id)">
        <div class="rv-period">
          <el-icon><Calendar /></el-icon>
          <span>{{ r.period_start }} → {{ r.period_end }}</span>
        </div>
        <div class="rv-head-right">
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
.rv-period {
  display: flex;
  align-items: center;
  gap: var(--s1);
  font-size: 14px;
  color: var(--t1);
  font-variant-numeric: tabular-nums;
}
.rv-head-right {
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

.learn-brief {
  display: flex; align-items: center; gap: 8px;
  margin-bottom: var(--s3); padding: 9px 12px;
  background: var(--paper); border: 1px solid var(--line);
  border-radius: var(--r-row); font-size: 12px; color: var(--t2);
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

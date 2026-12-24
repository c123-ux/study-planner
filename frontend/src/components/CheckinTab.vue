<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { checkinApi } from '../api'
import type { CheckinDetailOut, GoalOut } from '../api/types'

const props = defineProps<{ goal: GoalOut }>()
const emit = defineEmits<{ (e: 'changed'): void }>()

const loading = ref(true)
const rows = ref<CheckinDetailOut[]>([])

const totalMinutes = computed(() => rows.value.length)

function fmt(s: string) {
  return s ? s.replace('T', ' ').slice(0, 16) : '—'
}

async function load() {
  loading.value = true
  try {
    rows.value = await checkinApi
      .list({ goal_id: props.goal.id, limit: 500 })
      .catch(() => [] as CheckinDetailOut[])
  } finally {
    loading.value = false
  }
}

async function remove(row: CheckinDetailOut) {
  try {
    await ElMessageBox.confirm(
      `撤销「${row.task_title}」的打卡？撤销后任务会回到待完成状态。`,
      '撤销打卡',
      { confirmButtonText: '撤销', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  try {
    await checkinApi.remove(row.id)
    ElMessage.success('已撤销')
    await load()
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
    <div class="summary-line">
      <span class="sp-sub">共 {{ totalMinutes }} 次打卡</span>
    </div>

    <el-empty v-if="rows.length === 0" description="还没有打卡记录" :image-size="80" />

    <el-table v-else :data="rows" :border="false" :stripe="false" style="width: 100%">
      <el-table-column label="打卡时间" width="160">
        <template #default="{ row }">{{ fmt(row.checkin_at) }}</template>
      </el-table-column>
      <el-table-column label="第几天" width="90" align="center">
        <template #default="{ row }">
          <el-tag size="small" effect="plain">D{{ row.day_index ?? '—' }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="任务" min-width="260" prop="task_title" />
      <el-table-column label="备注" min-width="200">
        <template #default="{ row }">
          <span :class="{ 'sp-muted': !row.note }">{{ row.note || '—' }}</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="90" align="center">
        <template #default="{ row }">
          <el-button text size="small" type="danger" @click="remove(row)">撤销</el-button>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<style scoped>
.summary-line {
  margin-bottom: 12px;
}
</style>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { adminApi } from '../api'
import type { AdminOverviewOut } from '../api/types'

const router = useRouter()
const loading = ref(true)
const data = ref<AdminOverviewOut | null>(null)

const taskRate = computed(() => {
  if (!data.value || data.value.tasks_total === 0) return 0
  return Math.round((data.value.tasks_done / data.value.tasks_total) * 100)
})
const aiOkRate = computed(() => {
  if (!data.value || data.value.ai_logs_total === 0) return 0
  return Math.round((data.value.ai_logs_success / data.value.ai_logs_total) * 100)
})

async function load() {
  loading.value = true
  try {
    data.value = await adminApi.overview()
  } catch {
    /* 拦截器统一提示 */
  } finally {
    loading.value = false
  }
}

onMounted(load)

const shortcuts = [
  { path: '/admin/users', title: '用户管理', desc: '查看全部用户，启用或停用账号' },
  { path: '/admin/builtin', title: '系统内置资料', desc: '上传、编辑、删除平台公共资料' },
  { path: '/admin/categories', title: '资料分类管理', desc: '维护资料分类' },
  { path: '/admin/directions', title: '学习方向管理', desc: '维护可选学习方向' },
  { path: '/admin/prompts', title: 'Prompt 模板管理', desc: '维护各场景 AI 提示词' },
  { path: '/admin/logs', title: 'AI 调用日志', desc: '查看全站 AI 调用记录与成功率' },
]
</script>

<template>
  <div v-loading="loading">
    <div class="sp-page-head">
      <div>
        <h1 class="sp-page-title">数据概览</h1>
        <p class="sp-page-desc">全站用户与学习数据统计（只读）</p>
      </div>
      <el-button text :icon="'Refresh'" @click="load">刷新</el-button>
    </div>

    <template v-if="data">
      <div class="stat-grid">
        <div class="sp-card stat-card">
          <div class="stat-label">注册用户</div>
          <div class="stat-value">{{ data.users_total }}</div>
          <div class="stat-sub">管理员 {{ data.users_admin }} · 普通用户 {{ data.users_student }} · 启用 {{ data.users_active }}</div>
        </div>
        <div class="sp-card stat-card">
          <div class="stat-label">学习目标</div>
          <div class="stat-value">{{ data.goals_total }}</div>
          <div class="stat-sub">进行中 {{ data.goals_active }}</div>
        </div>
        <div class="sp-card stat-card">
          <div class="stat-label">系统内置资料</div>
          <div class="stat-value">{{ data.builtin_materials_total }}</div>
          <div class="stat-sub">被关联使用 {{ data.builtin_links_total }} 次</div>
        </div>
        <div class="sp-card stat-card">
          <div class="stat-label">用户上传资料</div>
          <div class="stat-value">{{ data.materials_total }}</div>
          <div class="stat-sub">知识点 {{ data.knowledge_points_total }} 个</div>
        </div>
        <div class="sp-card stat-card">
          <div class="stat-label">学习任务</div>
          <div class="stat-value">{{ data.tasks_total }}</div>
          <div class="stat-sub">已完成 {{ data.tasks_done }}（{{ taskRate }}%）</div>
        </div>
        <div class="sp-card stat-card">
          <div class="stat-label">打卡 / 复盘</div>
          <div class="stat-value">{{ data.checkins_total }} / {{ data.reviews_total }}</div>
          <div class="stat-sub">学习计划 {{ data.plans_total }} 份</div>
        </div>
        <div class="sp-card stat-card">
          <div class="stat-label">AI 调用日志</div>
          <div class="stat-value">{{ data.ai_logs_total }}</div>
          <div class="stat-sub">成功 {{ data.ai_logs_success }}（{{ aiOkRate }}%）</div>
        </div>
        <div class="sp-card stat-card">
          <div class="stat-label">配置项</div>
          <div class="stat-value">{{ data.directions_total }} / {{ data.categories_total }} / {{ data.prompts_total }}</div>
          <div class="stat-sub">学习方向 / 资料分类 / Prompt 模板</div>
        </div>
      </div>

      <div class="sp-card shortcut-card">
        <div class="sp-card-title"><span>快捷入口</span></div>
        <div class="shortcut-grid">
          <div v-for="s in shortcuts" :key="s.path" class="shortcut" @click="router.push(s.path)">
            <div class="shortcut-title">{{ s.title }}</div>
            <div class="sp-muted">{{ s.desc }}</div>
          </div>
        </div>
      </div>
    </template>

    <el-empty v-else-if="!loading" description="暂无统计数据" />
  </div>
</template>

<style scoped>
.stat-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: var(--s4);
  margin-bottom: var(--s4);
}
.stat-card { padding: var(--s4); }
.stat-label { font-size: 13px; color: var(--t2); margin-bottom: var(--s2); }
.stat-value { font-size: 28px; font-weight: 600; color: var(--ink); line-height: 1.2; }
.stat-sub { font-size: 12px; color: var(--t3); margin-top: var(--s2); }
.shortcut-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: var(--s3);
}
.shortcut {
  padding: var(--s3);
  border: 1px solid var(--line);
  border-radius: var(--r-row);
  cursor: pointer;
  transition: border-color var(--dur) var(--ease);
}
.shortcut:hover { border-color: var(--accent); }
.shortcut-title { font-weight: 600; color: var(--ink); margin-bottom: 4px; }
</style>

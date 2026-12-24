<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { notifyDataChanged } from '../utils/dataSync'
import { adminApi } from '../api'
import type { AdminUserOut } from '../api/types'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const loading = ref(true)
const rows = ref<AdminUserOut[]>([])
const keyword = ref('')
const roleFilter = ref('')

async function load() {
  loading.value = true
  try {
    const params: Record<string, string> = {}
    if (keyword.value.trim()) params.keyword = keyword.value.trim()
    if (roleFilter.value) params.role = roleFilter.value
    rows.value = await adminApi.listUsers(params)
  } catch {
    rows.value = []
  } finally {
    loading.value = false
  }
}

async function toggle(row: AdminUserOut) {
  const next = !row.is_active
  try {
    await ElMessageBox.confirm(
      `${next ? '启用' : '停用'}用户「${row.username}」？${next ? '' : '停用后该用户将无法登录。'}`,
      next ? '启用用户' : '停用用户',
      { confirmButtonText: '确定', cancelButtonText: '取消', type: next ? 'info' : 'warning' },
    )
  } catch {
    return
  }
  try {
    await adminApi.setUserActive(row.id, next)
    ElMessage.success(next ? '已启用' : '已停用')
    void notifyDataChanged()
    await load()
  } catch {
    /* 拦截器已提示 */
  }
}

onMounted(load)
</script>

<template>
  <div v-loading="loading">
    <div class="sp-page-head">
      <div>
        <h1 class="sp-page-title">用户信息管理</h1>
        <p class="sp-page-desc">查看全部账号，启用或停用用户。停用后该用户立即无法登录，当前登录的自己不能停用。</p>
      </div>
      <div class="head-actions">
        <el-input v-model="keyword" placeholder="搜索用户名" clearable style="width: 180px" @keyup.enter="load" />
        <el-select v-model="roleFilter" placeholder="全部角色" clearable style="width: 120px" @change="load">
          <el-option label="管理员" value="admin" />
          <el-option label="普通用户" value="user" />
        </el-select>
        <el-button :icon="'Search'" @click="load">查询</el-button>
      </div>
    </div>

    <div class="sp-card">
      <el-table :data="rows" size="default" stripe style="width: 100%">
        <el-table-column prop="id" label="#" width="60" />
        <el-table-column prop="username" label="用户名" min-width="160">
          <template #default="{ row }">
            <span>{{ row.username }}</span>
            <el-tag v-if="row.id === auth.user?.id" size="small" type="warning" effect="plain" style="margin-left: 6px">我</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="role" label="角色" width="110">
          <template #default="{ row }">
            <el-tag :type="row.role === 'admin' ? 'warning' : 'info'" effect="plain" size="small">
              {{ row.role === 'admin' ? '管理员' : '普通用户' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="is_active" label="状态" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="row.is_active ? 'success' : 'danger'" effect="plain" size="small">
              {{ row.is_active ? '启用' : '已停用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" label="注册时间" width="180">
          <template #default="{ row }">{{ row.created_at?.replace('T', ' ').slice(0, 19) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="140" fixed="right">
          <template #default="{ row }">
            <el-button
              link
              size="small"
              :type="row.is_active ? 'danger' : 'primary'"
              :disabled="row.id === auth.user?.id"
              @click="toggle(row)"
            >
              {{ row.id === auth.user?.id ? '当前账号' : (row.is_active ? '停用' : '启用') }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!loading && rows.length === 0" description="没有匹配的用户" />
    </div>
  </div>
</template>

<style scoped>
.head-actions { display: flex; gap: var(--s2); align-items: center; flex-wrap: wrap; }
</style>

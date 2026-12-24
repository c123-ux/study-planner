<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { notifyDataChanged } from '../utils/dataSync'
import { adminApi } from '../api'
import type { MaterialCategoryIn, MaterialCategoryOut, RowStatus } from '../api/types'

const loading = ref(true)
const rows = ref<MaterialCategoryOut[]>([])
const keyword = ref('')
const filterStatus = ref<RowStatus | ''>('')

const dialogVisible = ref(false)
const submitting = ref(false)
const editingId = ref<number | null>(null)
const formRef = ref<FormInstance>()
const form = reactive<MaterialCategoryIn>({
  name: '', color: '#8B6F47', sort_order: 0, status: 'enabled', description: null,
})

const rules: FormRules = {
  name: [{ required: true, message: '请填分类名称', trigger: 'blur' }],
}

async function load() {
  loading.value = true
  try {
    const params: Record<string, string> = {}
    if (keyword.value.trim()) params.keyword = keyword.value.trim()
    if (filterStatus.value) params.status = filterStatus.value
    rows.value = await adminApi.listCategories(params)
  } catch {
    rows.value = []
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editingId.value = null
  Object.assign(form, { name: '', color: '#8B6F47', sort_order: 0, status: 'enabled', description: null })
  dialogVisible.value = true
}

function openEdit(row: MaterialCategoryOut) {
  editingId.value = row.id
  Object.assign(form, {
    name: row.name, color: row.color ?? '#8B6F47', sort_order: row.sort_order,
    status: row.status, description: row.description,
  })
  dialogVisible.value = true
}

async function submit() {
  if (!formRef.value) return
  if (!(await formRef.value.validate().catch(() => false))) return
  submitting.value = true
  try {
    const payload: MaterialCategoryIn = {
      ...form,
      name: form.name.trim(),
      color: form.color?.trim() || null,
      description: form.description?.trim() || null,
    }
    if (editingId.value) {
      await adminApi.updateCategory(editingId.value, payload)
      ElMessage.success('资料分类已更新')
      void notifyDataChanged()
    } else {
      await adminApi.createCategory(payload)
      ElMessage.success('资料分类已创建')
      void notifyDataChanged()
    }
    dialogVisible.value = false
    await load()
  } catch {
    /* 拦截器已提示 */
  } finally {
    submitting.value = false
  }
}

async function remove(row: MaterialCategoryOut) {
  try {
    await ElMessageBox.confirm(`删除资料分类「${row.name}」？此操作不可恢复。`, '确认删除', {
      confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning',
    })
  } catch {
    return
  }
  try {
    await adminApi.deleteCategory(row.id)
    ElMessage.success('已删除')
    void notifyDataChanged()
    await load()
  } catch {
    /* 拦截器已提示 */
  }
}

async function toggle(row: MaterialCategoryOut) {
  const next: RowStatus = row.status === 'enabled' ? 'disabled' : 'enabled'
  try {
    await adminApi.updateCategory(row.id, {
      name: row.name, color: row.color, sort_order: row.sort_order,
      status: next, description: row.description,
    })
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
        <h1 class="sp-page-title">资料分类管理</h1>
        <p class="sp-page-desc">配置资料库使用的分类，支持标识颜色、排序与启停。</p>
      </div>
      <div class="head-actions">
        <el-input v-model="keyword" placeholder="搜索分类名称" clearable style="width: 180px" @keyup.enter="load" />
        <el-select v-model="filterStatus" placeholder="全部状态" clearable style="width: 120px" @change="load">
          <el-option label="启用" value="enabled" />
          <el-option label="停用" value="disabled" />
        </el-select>
        <el-button :icon="'Search'" @click="load">查询</el-button>
        <el-button type="primary" :icon="'Plus'" @click="openCreate">新增分类</el-button>
      </div>
    </div>

    <div class="sp-card">
      <el-table :data="rows" size="default" stripe style="width: 100%">
        <el-table-column prop="name" label="分类名称" min-width="150" />
        <el-table-column prop="color" label="标识颜色" width="110" align="center">
          <template #default="{ row }">
            <span v-if="row.color" class="color-chip" :style="{ background: row.color }"></span>
            <span v-else class="sp-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column prop="sort_order" label="排序" width="70" align="center" />
        <el-table-column prop="status" label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="row.status === 'enabled' ? 'success' : 'info'" effect="plain" size="small">
              {{ row.status === 'enabled' ? '启用' : '停用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="description" label="分类说明" min-width="240" show-overflow-tooltip>
          <template #default="{ row }">{{ row.description || '—' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="160" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button link size="small" @click="toggle(row)">{{ row.status === 'enabled' ? '停用' : '启用' }}</el-button>
            <el-button link type="danger" size="small" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!loading && rows.length === 0" description="没有资料分类，点右上角新增" />
    </div>

    <el-dialog v-model="dialogVisible" :title="editingId ? '编辑资料分类' : '新增资料分类'" width="520px" destroy-on-close>
      <el-form ref="formRef" :model="form" :rules="rules" label-position="top">
        <el-form-item label="分类名称" prop="name">
          <el-input v-model="form.name" placeholder="例如：课程讲义" maxlength="64" />
        </el-form-item>
        <el-form-item label="标识颜色">
          <el-color-picker v-model="form.color" />
          <span class="sp-muted" style="margin-left: var(--s2)">用于资料库里的小色块</span>
        </el-form-item>
        <el-form-item label="排序">
          <el-input-number v-model="form.sort_order" :min="0" :max="99999" />
        </el-form-item>
        <el-form-item label="状态">
          <el-radio-group v-model="form.status">
            <el-radio value="enabled">启用</el-radio>
            <el-radio value="disabled">停用</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="分类说明">
          <el-input v-model="form.description" type="textarea" :rows="3" maxlength="2000" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">{{ editingId ? '保存' : '创建' }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.head-actions { display: flex; gap: var(--s2); align-items: center; flex-wrap: wrap; }
.color-chip { display: inline-block; width: 28px; height: 14px; border-radius: var(--r-key); border: 1px solid var(--line); }
</style>

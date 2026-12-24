<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { notifyDataChanged } from '../utils/dataSync'
import { adminApi } from '../api'
import type { PromptTemplateIn, PromptTemplateOut, RowStatus } from '../api/types'

const loading = ref(true)
const rows = ref<PromptTemplateOut[]>([])
const keyword = ref('')
const filterScene = ref('')

const dialogVisible = ref(false)
const detailVisible = ref(false)
const detailRow = ref<PromptTemplateOut | null>(null)
const submitting = ref(false)
const editingId = ref<number | null>(null)
const formRef = ref<FormInstance>()
const form = reactive<PromptTemplateIn>({
  name: '', code: '', scene: null, variables: null, content: '', status: 'enabled', remark: null,
})

const rules: FormRules = {
  name: [{ required: true, message: '请填模板名称', trigger: 'blur' }],
  code: [{ required: true, message: '请填模板编码', trigger: 'blur' }],
  content: [{ required: true, message: '请填 Prompt 内容', trigger: 'blur' }],
}

async function load() {
  loading.value = true
  try {
    const params: Record<string, string> = {}
    if (keyword.value.trim()) params.keyword = keyword.value.trim()
    if (filterScene.value) params.scene = filterScene.value
    rows.value = await adminApi.listPrompts(params)
  } catch {
    rows.value = []
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editingId.value = null
  Object.assign(form, { name: '', code: '', scene: null, variables: null, content: '', status: 'enabled', remark: null })
  dialogVisible.value = true
}

function openEdit(row: PromptTemplateOut) {
  editingId.value = row.id
  Object.assign(form, {
    name: row.name, code: row.code, scene: row.scene, variables: row.variables,
    content: row.content, status: row.status, remark: row.remark,
  })
  dialogVisible.value = true
}

function openDetail(row: PromptTemplateOut) {
  detailRow.value = row
  detailVisible.value = true
}

async function submit() {
  if (!formRef.value) return
  if (!(await formRef.value.validate().catch(() => false))) return
  submitting.value = true
  try {
    const payload: PromptTemplateIn = {
      ...form,
      name: form.name.trim(), code: form.code.trim(),
      scene: form.scene?.trim() || null, variables: form.variables?.trim() || null,
      content: form.content.trim(), remark: form.remark?.trim() || null,
    }
    if (editingId.value) {
      await adminApi.updatePrompt(editingId.value, payload)
      ElMessage.success('Prompt 模板已更新，AI 调用立即生效')
      void notifyDataChanged()
    } else {
      await adminApi.createPrompt(payload)
      ElMessage.success('Prompt 模板已创建')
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

async function remove(row: PromptTemplateOut) {
  try {
    await ElMessageBox.confirm(`删除 Prompt 模板「${row.name}」？`, '确认删除', {
      confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning',
    })
  } catch {
    return
  }
  try {
    await adminApi.deletePrompt(row.id)
    ElMessage.success('已删除')
    void notifyDataChanged()
    await load()
  } catch {
    /* 拦截器已提示 */
  }
}

async function toggle(row: PromptTemplateOut) {
  const next: RowStatus = row.status === 'enabled' ? 'disabled' : 'enabled'
  try {
    await adminApi.updatePrompt(row.id, {
      name: row.name, code: row.code, scene: row.scene, variables: row.variables,
      content: row.content, status: next, remark: row.remark,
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
        <h1 class="sp-page-title">Prompt 模板管理</h1>
        <p class="sp-page-desc">AI 对话、每日建议、知识点提取、计划生成、阶段复盘、知识点讲解的提示词都在这里，改完立即生效。支持 &#123;today&#125;、&#123;goalTitle&#125;、&#123;taskRecords&#125; 等变量。</p>
      </div>
      <div class="head-actions">
        <el-input v-model="keyword" placeholder="搜索名称 / 编码" clearable style="width: 170px" @keyup.enter="load" />
        <el-input v-model="filterScene" placeholder="适用场景" clearable style="width: 140px" @keyup.enter="load" />
        <el-button :icon="'Search'" @click="load">查询</el-button>
        <el-button type="primary" :icon="'Plus'" @click="openCreate">新增模板</el-button>
      </div>
    </div>

    <div class="sp-card">
      <el-table :data="rows" size="default" stripe style="width: 100%">
        <el-table-column prop="name" label="模板名称" min-width="150" />
        <el-table-column prop="code" label="模板编码" width="170">
          <template #default="{ row }"><code>{{ row.code }}</code></template>
        </el-table-column>
        <el-table-column prop="scene" label="适用场景" width="130">
          <template #default="{ row }">{{ row.scene || '—' }}</template>
        </el-table-column>
        <el-table-column prop="variables" label="变量说明" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">{{ row.variables || '—' }}</template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="row.status === 'enabled' ? 'success' : 'info'" effect="plain" size="small">
              {{ row.status === 'enabled' ? '启用' : '停用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openDetail(row)">查看</el-button>
            <el-button link size="small" @click="openEdit(row)">编辑</el-button>
            <el-button link size="small" @click="toggle(row)">{{ row.status === 'enabled' ? '停用' : '启用' }}</el-button>
            <el-button link type="danger" size="small" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!loading && rows.length === 0" description="没有 Prompt 模板，点右上角新增" />
    </div>

    <el-dialog v-model="dialogVisible" :title="editingId ? '编辑 Prompt 模板' : '新增 Prompt 模板'" width="720px" destroy-on-close>
      <el-form ref="formRef" :model="form" :rules="rules" label-position="top">
        <el-form-item label="模板名称" prop="name">
          <el-input v-model="form.name" placeholder="例如：阶段复盘教练" maxlength="64" />
        </el-form-item>
        <el-form-item label="模板编码" prop="code">
          <el-input v-model="form.code" placeholder="例如：STUDY_REVIEW（唯一，业务按它取用）" maxlength="64" />
        </el-form-item>
        <el-form-item label="适用场景">
          <el-input v-model="form.scene" placeholder="例如：复盘（可选）" maxlength="64" />
        </el-form-item>
        <el-form-item label="变量说明">
          <el-input v-model="form.variables" placeholder="例如：&#123;goalTitle&#125; 目标名，&#123;taskRecords&#125; 任务记录" maxlength="2000" />
        </el-form-item>
        <el-form-item label="Prompt 内容" prop="content">
          <el-input v-model="form.content" type="textarea" :rows="10" maxlength="20000" show-word-limit />
        </el-form-item>
        <el-form-item label="状态">
          <el-radio-group v-model="form.status">
            <el-radio value="enabled">启用</el-radio>
            <el-radio value="disabled">停用</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="2" maxlength="2000" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">{{ editingId ? '保存' : '创建' }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="detailVisible" :title="detailRow ? `Prompt：${detailRow.name}` : 'Prompt 详情'" width="720px">
      <div v-if="detailRow">
        <p class="sp-muted">编码：<code>{{ detailRow.code }}</code>　场景：{{ detailRow.scene || '—' }}</p>
        <p class="sp-muted">变量：{{ detailRow.variables || '—' }}</p>
        <pre class="prompt-body">{{ detailRow.content }}</pre>
      </div>
    </el-dialog>
  </div>
</template>

<style scoped>
.head-actions { display: flex; gap: var(--s2); align-items: center; flex-wrap: wrap; }
.prompt-body {
  background: var(--paper-soft); border: 1px solid var(--line); border-radius: var(--r-row);
  padding: var(--s4); font-family: var(--font-sans); font-size: 13px; line-height: 1.8;
  white-space: pre-wrap; word-break: break-word; color: var(--ink); margin: var(--s3) 0 0;
  max-height: 420px; overflow-y: auto;
}
</style>

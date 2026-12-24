<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox, type UploadFile } from 'element-plus'
import { notifyDataChanged } from '../utils/dataSync'
import DocumentPreview from '../components/DocumentPreview.vue'
import AiLoading from '../components/AiLoading.vue'
import { adminApi, dictApi } from '../api'
import type { BuiltinMaterialOut, MaterialCategoryOut } from '../api/types'

const loading = ref(true)
const keyword = ref('')
const rows = ref<BuiltinMaterialOut[]>([])
const page = ref(1)
const pageSize = ref(20)
const pagedRows = computed(() => rows.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))
const categories = ref<MaterialCategoryOut[]>([])

// 上传
const uploadVisible = ref(false)
const uploading = ref(false)
const upFile = ref<File | null>(null)
const upForm = reactive<{ title: string; description: string; category_id: number | '' }>({
  title: '',
  description: '',
  category_id: '',
})

// 查看
const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = reactive<{
  title: string
  description: string
  filename: string
  category_name: string
  content_text: string
}>({ title: '', description: '', filename: '', category_name: '', content_text: '' })

// 编辑
const editVisible = ref(false)
const saving = ref(false)
const editForm = reactive<{ id: number; title: string; description: string; category_id: number | '' }>({
  id: 0,
  title: '',
  description: '',
  category_id: '',
  })

async function load() {
  loading.value = true
  try {
    const [list, cats] = await Promise.all([
      adminApi.listBuiltin({ keyword: keyword.value.trim() || undefined }),
      dictApi.categories().catch(() => [] as MaterialCategoryOut[]),
    ])
    rows.value = list
    page.value = 1
    categories.value = cats
  } catch {
    /* 拦截器统一提示 */
  } finally {
    loading.value = false
  }
}

function openUpload() {
  upForm.title = ''
  upForm.description = ''
  upForm.category_id = ''
  upFile.value = null
  uploadVisible.value = true
}

function onFileChange(file: UploadFile) {
  const raw = file.raw as File | undefined
  if (!raw) return
  if (!/\.(pdf|docx|txt|md|markdown)$/i.test(raw.name)) {
    ElMessage.error('只支持 PDF / Word(.docx) / TXT / MD')
    return
  }
  if (raw.size > 20 * 1024 * 1024) {
    ElMessage.error('文件不能超过 20MB')
    return
  }
  upFile.value = raw
  if (!upForm.title.trim()) {
    upForm.title = raw.name.replace(/\.[^.]+$/, '')
  }
}

async function submitUpload() {
  if (!upForm.title.trim()) {
    ElMessage.warning('请填写资料标题')
    return
  }
  if (!upFile.value) {
    ElMessage.warning('请选择要上传的文件')
    return
  }
  uploading.value = true
  try {
    await adminApi.uploadBuiltin(
      upFile.value,
      upForm.title.trim(),
      upForm.description.trim() || undefined,
      upForm.category_id === '' ? null : Number(upForm.category_id),
    )
    ElMessage.success('内置资料已上传并解析')
    void notifyDataChanged()
    uploadVisible.value = false
    await load()
  } catch {
    /* 拦截器统一提示 */
  } finally {
    uploading.value = false
  }
}

async function openDetail(row: BuiltinMaterialOut) {
  detailVisible.value = true
  detailLoading.value = true
  detail.title = row.title
  detail.description = ''
  detail.filename = row.filename
  detail.category_name = row.category_name || ''
  detail.content_text = ''
  try {
    const d = await adminApi.getBuiltin(row.id)
    detail.description = d.description || ''
    detail.category_name = d.category_name || ''
    detail.content_text = d.content_text || '（这份资料没有解析出文本）'
  } catch {
    /* 拦截器统一提示 */
  } finally {
    detailLoading.value = false
  }
}

function openEdit(row: BuiltinMaterialOut) {
  editForm.id = row.id
  editForm.title = row.title
  editForm.description = row.description || ''
  editForm.category_id = row.category_id ?? ''
  editVisible.value = true
}

async function submitEdit() {
  if (!editForm.title.trim()) {
    ElMessage.warning('标题不能为空')
    return
  }
  saving.value = true
  try {
    await adminApi.updateBuiltin(editForm.id, {
      title: editForm.title.trim(),
      description: editForm.description.trim() || null,
      category_id: editForm.category_id === '' ? null : Number(editForm.category_id),
    })
    ElMessage.success('已保存')
    void notifyDataChanged()
    editVisible.value = false
    await load()
  } catch {
    /* 拦截器统一提示 */
  } finally {
    saving.value = false
  }
}

async function remove(row: BuiltinMaterialOut) {
  try {
    await ElMessageBox.confirm(
      `删除内置资料「${row.title}」？\n已关联用户的目标会自动解除关联，由它提取的知识点也会一并删除。`,
      '删除内置资料',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  try {
    const res = await adminApi.deleteBuiltin(row.id)
    ElMessage.success(`已删除（解除关联 ${res.removed_links ?? 0} 条，清理知识点 ${res.removed_knowledge_points ?? 0} 条）`)
    void notifyDataChanged()
    await load()
  } catch {
    /* 拦截器统一提示 */
  }
}

onMounted(load)
</script>

<template>
  <div v-loading="loading">
    <div class="sp-page-head">
      <div>
        <h1 class="sp-page-title">系统内置资料</h1>
        <p class="sp-page-desc">平台公共学习资料，普通用户可只读查看并关联到自己的目标，不能修改和删除</p>
      </div>
      <el-button type="primary" :icon="'Upload'" @click="openUpload">上传内置资料</el-button>
    </div>

    <div class="toolbar">
      <el-input
        v-model="keyword"
        placeholder="搜索标题或文件名"
        clearable
        style="width: 260px"
        @keyup.enter="load"
        @clear="load"
      />
      <el-button @click="load">搜索</el-button>
    </div>

    <div class="sp-card">
      <el-table :data="pagedRows" style="width: 100%">
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column label="标题" min-width="200">
          <template #default="{ row }">
            <div class="title-cell">{{ row.title }}</div>
            <div v-if="row.description" class="sp-muted desc-cell">{{ row.description }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="filename" label="文件名" min-width="130" show-overflow-tooltip />
        <el-table-column label="类型" width="80" align="center">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">{{ row.file_type.toUpperCase() }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="分类" width="90" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.category_name" size="small" effect="plain" type="warning">{{ row.category_name }}</el-tag>
            <span v-else class="sp-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="字数" width="80" align="right">
          <template #default="{ row }">{{ (row.text_length || 0).toLocaleString() }}</template>
        </el-table-column>
        <el-table-column label="关联数" width="70" align="center">
          <template #default="{ row }">{{ row.linked_count }}</template>
        </el-table-column>
        <el-table-column label="上传时间" width="130">
          <template #default="{ row }">
            <span class="sp-muted">{{ row.created_at?.replace('T', ' ').slice(0, 16) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="150" align="center">
          <template #default="{ row }">
            <el-button text size="small" @click="openDetail(row)">查看</el-button>
            <el-button text size="small" @click="openEdit(row)">编辑</el-button>
            <el-button text size="small" type="danger" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div class="pager" v-if="rows.length > pageSize">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="rows.length"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          background
        />
      </div>
    </div>

    <!-- 上传弹窗 -->
    <el-dialog v-model="uploadVisible" title="上传系统内置资料" width="560px">
      <AiLoading v-if="uploading" :detail="'正在解析资料并提取知识点'" />
      <el-form v-else label-width="88px">
        <el-form-item label="资料标题" required>
          <el-input v-model="upForm.title" placeholder="例如：Python 面向对象核心笔记" maxlength="255" />
        </el-form-item>
        <el-form-item label="资料说明">
          <el-input v-model="upForm.description" type="textarea" :rows="2" maxlength="2000" placeholder="这份资料讲了什么（可选）" />
        </el-form-item>
        <el-form-item label="资料分类">
          <el-select v-model="upForm.category_id" placeholder="不分类" clearable style="width: 100%">
            <el-option v-for="c in categories" :key="c.id" :label="c.name" :value="c.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="文件" required>
          <el-upload
            :auto-upload="false"
            :show-file-list="false"
            :on-change="onFileChange"
            accept=".pdf,.docx,.txt,.md,.markdown"
          >
            <el-button :icon="'FolderOpened'">选择文件</el-button>
          </el-upload>
          <div class="file-picked">
            <span v-if="upFile">{{ upFile.name }}（{{ (upFile.size / 1024).toFixed(1) }} KB）</span>
            <span v-else class="sp-muted">支持 PDF / Word(.docx) / TXT / MD，单个不超过 20MB</span>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="uploadVisible = false">取消</el-button>
        <el-button type="primary" :loading="uploading" @click="submitUpload">上传并解析</el-button>
      </template>
    </el-dialog>

    <!-- 查看弹窗 -->
    <el-dialog v-model="detailVisible" :title="detail.title" width="820px" class="builtin-detail-dialog" top="6vh">
      <div v-loading="detailLoading" class="detail-body">
        <div class="detail-meta">
          <span>文件：{{ detail.filename }}</span>
          <span v-if="detail.category_name">分类：{{ detail.category_name }}</span>
        </div>
        <p v-if="detail.description" class="sp-muted detail-desc">{{ detail.description }}</p>
        <DocumentPreview :text="detail.content_text || ''" />
      </div>
    </el-dialog>

    <!-- 编辑弹窗 -->
    <el-dialog v-model="editVisible" title="编辑内置资料" width="540px">
      <el-form label-width="88px">
        <el-form-item label="资料标题" required>
          <el-input v-model="editForm.title" maxlength="255" />
        </el-form-item>
        <el-form-item label="资料说明">
          <el-input v-model="editForm.description" type="textarea" :rows="3" maxlength="2000" />
        </el-form-item>
        <el-form-item label="资料分类">
          <el-select v-model="editForm.category_id" placeholder="不分类" clearable style="width: 100%">
            <el-option v-for="c in categories" :key="c.id" :label="c.name" :value="c.id" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitEdit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  gap: var(--s2);
  margin-bottom: var(--s4);
}
.title-cell { color: var(--t1); font-weight: 500; }
.desc-cell { font-size: 12px; margin-top: 2px; }
:deep(.el-table__cell .cell) { white-space: nowrap; }
:deep(.el-table__cell.el-table__cell--fixed-right) { z-index: 1; }
.file-picked { margin-left: var(--s2); font-size: 13px; color: var(--t2); }
.detail-meta { display: flex; gap: var(--s4); font-size: 13px; color: var(--t2); margin-bottom: var(--s2); }
.detail-desc { margin: 0 0 var(--s3); }
.text-preview {
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  font-size: 14px;
  line-height: 1.85;
  max-height: 60vh;
  overflow-y: auto;
  background: var(--paper-soft);
  border: 1px solid var(--line);
  border-radius: var(--r-row);
  padding: var(--s3);
  margin: 0;
}
</style>

<!-- 非 scoped：el-dialog teleport 到 body，必须全局选择器 -->
<style>
.builtin-detail-dialog {
  max-height: 88vh;
  display: flex;
  flex-direction: column;
}
.builtin-detail-dialog .el-dialog__header {
  flex: none;
  padding: 16px 20px 12px;
  border-bottom: 1px solid var(--line);
}
.builtin-detail-dialog .el-dialog__body {
  flex: 1;
  min-height: 0;
  overflow: hidden;
  padding: 14px 20px 20px;
}
.builtin-detail-dialog .detail-body {
  height: 100%;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.builtin-detail-dialog .detail-body .doc-scroll {
  flex: 1;
  min-height: 0;
  max-height: none;
  overflow-y: auto;
}
.builtin-detail-dialog .doc-scroll {
  max-height: calc(88vh - 130px) !important;
  overflow-y: auto !important;
}
</style>

<style scoped>
.pager { display: flex; justify-content: flex-end; padding: var(--s4) 0 0; }
</style>

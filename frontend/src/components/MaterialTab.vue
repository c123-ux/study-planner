<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import DocumentPreview from './DocumentPreview.vue'
import StudyCard from './StudyCard.vue'
import AiLoading from './AiLoading.vue'
import { builtinApi, knowledgeApi, learnApi, materialApi } from '../api'
import type { BuiltinMaterialUserOut, GoalOut, LearnProgressOut, KnowledgePointOut, MaterialOut } from '../api/types'

const props = defineProps<{ goal: GoalOut }>()
const emit = defineEmits<{ (e: 'changed'): void }>()
const router = useRouter()

const studyPoint = ref<KnowledgePointOut | null>(null)
const studyOpen = ref(false)
function openStudy(p: KnowledgePointOut) {
  studyPoint.value = p
  studyOpen.value = true
}
function askFromStudy(payload: { title: string; note: string }) {
  studyOpen.value = false
  router.push({
    path: '/chat',
    query: { kp: payload.title, note: payload.note || undefined },
  })
}

const loading = ref(true)
const uploading = ref(false)
const extracting = ref(false)
const studyProgress = ref<LearnProgressOut[]>([])
const materials = ref<MaterialOut[]>([])
const builtins = ref<BuiltinMaterialUserOut[]>([])
const points = ref<KnowledgePointOut[]>([])
const previewVisible = ref(false)
const previewText = ref('')
const previewName = ref('')
const keyword = ref('')

const filteredPoints = computed(() => {
  const k = keyword.value.trim()
  if (!k) return points.value
  return points.value.filter(
    (p) => p.title.includes(k) || (p.summary ?? '').includes(k) || (p.source_excerpt ?? '').includes(k),
  )
})

const importanceText = (n: number) => ['', '很低', '较低', '一般', '重要', '核心'][n] ?? '一般'

async function load() {
  loading.value = true
  try {
    const [m, p, b, pr] = await Promise.all([
      materialApi.list({ goal_id: props.goal.id }).catch(() => [] as MaterialOut[]),
      knowledgeApi.list({ goal_id: props.goal.id }).catch(() => [] as KnowledgePointOut[]),
      builtinApi.list({ goal_id: props.goal.id, linked_goal_id: props.goal.id, page_size: 100 })
        .then((r) => r.items)
        .catch(() => [] as BuiltinMaterialUserOut[]),
      learnApi.progress().catch(() => [] as LearnProgressOut[]),
    ])
    materials.value = m
    points.value = p
    // 只展示已关联到这个目标的内置资料（普通用户只读，只能取消关联）
    builtins.value = b.filter((x) => x.linked)
    // 学习进度：存在记录即视为已开始学习，按钮显示「继续学习」
    studyProgress.value = pr.filter((x) => p.some((pt) => pt.id === x.knowledge_point_id))
  } finally {
    loading.value = false
  }
}

/** 这个知识点是否已经开始学习（有进度记录即算） */
function started(id: number) {
  return studyProgress.value.some((x) => x.knowledge_point_id === id)
}

async function doUpload(file: File) {
  uploading.value = true
  try {
    await materialApi.upload(props.goal.id, file)
    ElMessage.success(`「${file.name}」上传并解析成功`)
    await load()
    emit('changed')
  } catch {
    /* 拦截器已提示 */
  } finally {
    uploading.value = false
  }
}

function beforeUpload(file: File) {
  const okExt = /\.(pdf|docx|txt|md|markdown)$/i.test(file.name)
  if (!okExt) {
    ElMessage.error('只支持 PDF / Word(.docx) / TXT / MD')
    return false
  }
  if (file.size > 20 * 1024 * 1024) {
    ElMessage.error('文件不能超过 20MB')
    return false
  }
  doUpload(file)
  return false // 阻止 el-upload 自己发请求
}

// 单个资料 AI 提取：只提这一份，不清掉目标下其它知识点
const extractingMatId = ref<number | null>(null)
async function extractOne(m: MaterialOut) {
  if (extracting.value || extractingMatId.value !== null) return
  if (!m.parsed) {
    ElMessage.warning('这份资料还没有解析成功，不能提取知识点')
    return
  }
  const exist = points.value.filter((p) => p.material_id === m.id).length
  if (exist > 0) {
    try {
      await ElMessageBox.confirm(
        `这份资料已提取过 ${exist} 个知识点，继续会在后面追加新提取的（不会删除已有）。继续吗？`,
        '再次提取这份资料',
        { confirmButtonText: '继续提取', cancelButtonText: '取消', type: 'warning' },
      )
    } catch { return }
  }
  extractingMatId.value = m.id
  try {
    const res = await knowledgeApi.extract(props.goal.id, m.id, false)
    if (res.ok) {
      if (res.dropped > 0) ElMessage.warning(`有 ${res.dropped} 条格式不合格被丢弃`)
      await load()
      emit('changed')
      ElMessageBox.confirm(
        `已从「${m.filename}」提取 ${res.saved} 个知识点，已在下方「知识点」列表显示，也可以到「学习中心」查看。`,
        '提取成功',
        { confirmButtonText: '去学习中心查看', cancelButtonText: '留在这里', type: 'success' },
      )
        .then(() => router.push('/learn'))
        .catch(() => { /* 留在当前页 */ })
    } else {
      ElMessage.error(res.message || '提取失败')
    }
  } catch {
    /* 拦截器已提示 */
  } finally {
    extractingMatId.value = null
  }
}

async function extract() {
  if (extracting.value) return  // 防连点：请求还在飞时直接忽略第二次点击
  if (materials.value.length === 0 && builtins.value.length === 0) {
    ElMessage.warning('先上传资料，或到资料库把系统内置资料关联到这个目标')
    return
  }
  if (points.value.length > 0) {
    try {
      await ElMessageBox.confirm(
        '重新提取会替换掉这个目标现有的全部知识点。继续吗？',
        '重新提取知识点',
        { confirmButtonText: '继续提取', cancelButtonText: '取消', type: 'warning' },
      )
    } catch {
      return
    }
  }
  extracting.value = true
  try {
    const res = await knowledgeApi.extract(props.goal.id, null, true)
    if (res.ok) {
      if (res.dropped > 0) ElMessage.warning(`有 ${res.dropped} 条格式不合格被丢弃`)
      await load()
      emit('changed')
      ElMessageBox.confirm(
        `已提取 ${res.saved} 个知识点，已在下方「知识点」列表显示，也可以到「学习中心」查看。`,
        '提取成功',
        { confirmButtonText: '去学习中心查看', cancelButtonText: '留在这里', type: 'success' },
      )
        .then(() => router.push('/learn'))
        .catch(() => { /* 留在当前页 */ })
    } else {
      ElMessage.error(res.message || '提取失败')
    }
  } catch {
    /* 拦截器已提示 */
  } finally {
    extracting.value = false
  }
}

async function removeMaterial(m: MaterialOut) {
  try {
    await ElMessageBox.confirm(`删除资料「${m.filename}」？`, '删除资料', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await materialApi.remove(m.id)
    ElMessage.success('已删除')
    await load()
    emit('changed')
  } catch {
    /* ignore */
  }
}

async function showText(m: MaterialOut) {
  try {
    const d = await materialApi.get(m.id)
    previewName.value = d.filename
    previewText.value = d.content_text || '（这份资料没有解析出文本）'
    previewVisible.value = true
  } catch {
    /* ignore */
  }
}

async function showBuiltinText(b: BuiltinMaterialUserOut) {
  try {
    const d = await builtinApi.get(b.id)
    previewName.value = d.title
    previewText.value = d.content_text || '（这份资料没有解析出文本）'
    previewVisible.value = true
  } catch {
    /* 拦截器统一提示 */
  }
}

async function unlinkBuiltin(b: BuiltinMaterialUserOut) {
  try {
    await ElMessageBox.confirm(`把内置资料「${b.title}」从当前目标取消关联？`, '取消关联', {
      confirmButtonText: '取消关联',
      cancelButtonText: '返回',
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await builtinApi.unlink(b.id, props.goal.id)
    ElMessage.success('已取消关联')
    await load()
    emit('changed')
  } catch {
    /* 拦截器统一提示 */
  }
}

async function removePoint(p: KnowledgePointOut) {
  try {
    await knowledgeApi.remove(p.id)
    points.value = points.value.filter((x) => x.id !== p.id)
    ElMessage.success('已删除')
  } catch {
    /* ignore */
  }
}

onMounted(load)
defineExpose({ reload: load })
</script>

<template>
  <div v-loading="loading">
    <!-- 上传区 -->
    <el-upload
      drag
      :show-file-list="false"
      :before-upload="beforeUpload"
      accept=".pdf,.docx,.txt,.md,.markdown"
      class="uploader"
    >
      <div class="up-inner" v-loading="uploading">
        <el-icon class="up-ico"><UploadFilled /></el-icon>
        <div class="up-title">把资料拖到这里，或点击选择文件</div>
        <div class="up-hint">支持 PDF / Word(.docx) / TXT / MD，单个不超过 20MB</div>
      </div>
    </el-upload>

    <div class="two-col">
      <!-- 资料 -->
      <section class="sp-card">
        <div class="sp-card-title">
          <span>资料（{{ materials.length + builtins.length }}）</span>
        </div>
        <el-empty v-if="materials.length === 0 && builtins.length === 0" description="还没有上传资料，或到资料库关联系统内置资料" :image-size="70" />
        <div v-for="b in builtins" :key="'b' + b.id" class="mat-row">
          <el-icon class="mat-ico"><Collection /></el-icon>
          <div class="mat-main">
            <div class="mat-name" :title="b.title">{{ b.title }}</div>
            <div class="sp-muted">
              系统内置资料 · {{ b.file_type?.toUpperCase() }} · {{ (b.text_length || 0).toLocaleString() }} 字
            </div>
          </div>
          <el-tag size="small" type="info" effect="plain">只读</el-tag>
          <el-button text size="small" @click="showBuiltinText(b)">查看</el-button>
          <el-button text size="small" @click="unlinkBuiltin(b)">取消关联</el-button>
        </div>
        <div v-for="m in materials" :key="m.id" class="mat-row">
          <el-icon class="mat-ico"><Document /></el-icon>
          <div class="mat-main">
            <div class="mat-name" :title="m.filename">{{ m.filename }}</div>
            <div class="sp-muted">
              {{ m.file_type.toUpperCase() }} · {{ (m.text_length || 0).toLocaleString() }} 字 ·
              {{ m.created_at?.replace('T', ' ').slice(0, 16) }}
            </div>
          </div>
          <el-tag size="small" :type="m.parsed ? 'success' : 'info'" effect="plain">
            {{ m.parsed ? '已解析' : '未解析' }}
          </el-tag>
          <el-button text size="small" @click="showText(m)">查看</el-button>
          <el-button
            text
            size="small"
            type="primary"
            :loading="extractingMatId === m.id"
            :disabled="!m.parsed || (extractingMatId !== null && extractingMatId !== m.id)"
            @click="extractOne(m)"
          >AI 提取</el-button>
          <el-button text size="small" type="danger" @click="removeMaterial(m)">删除</el-button>
        </div>
      </section>

      <!-- 知识点 -->
      <section class="sp-card">
        <div class="sp-card-title">
          <span>知识点（{{ points.length }}）</span>
          <el-button
            type="primary"
            size="small"
            :loading="extracting"
            :icon="'MagicStick'"
            @click="extract"
          >
            {{ extracting ? 'AI 提取中…' : 'AI 提取知识点' }}
          </el-button>
        </div>

        <el-input
          v-if="points.length > 0"
          v-model="keyword"
          placeholder="搜索知识点"
          size="small"
          clearable
          :prefix-icon="'Search'"
          class="pt-search"
        />

        <AiLoading v-if="extracting" :detail="'AI 正在从资料里提取知识点'" />

        <template v-else>
          <el-empty v-if="points.length === 0" description="上传资料后点右上角提取知识点" :image-size="70" />

          <div class="pt-list">
          <div v-for="p in filteredPoints" :key="p.id" class="pt-item">
            <div class="pt-head">
              <span class="pt-title">{{ p.title }}</span>
              <span class="imp" :title="`重要度 ${importanceText(p.importance)}`">
                <i v-for="i in 5" :key="i" :class="{ on: i <= (p.importance || 3) }"></i>
              </span>
              <span class="imp-text">{{ importanceText(p.importance) }}</span>
              <el-button text size="small" type="primary" @click="openStudy(p)">
                {{ started(p.id) ? '继续学习' : '开始学习' }}
              </el-button>
              <el-button text size="small" class="pt-del" @click="removePoint(p)">
                <el-icon><Close /></el-icon>
              </el-button>
            </div>
            <div v-if="p.summary" class="pt-summary">{{ p.summary }}</div>
            <div v-if="p.source_excerpt" class="pt-quote">“{{ p.source_excerpt }}”</div>
          </div>
          </div>
        </template>
      </section>
    </div>

    <el-dialog v-model="previewVisible" :title="previewName" width="820px">
      <DocumentPreview :text="previewText" />
    </el-dialog>

    <StudyCard
      v-model="studyOpen"
      :point="studyPoint"
      @changed="load"
      @ask="askFromStudy"
    />
  </div>
</template>

<style scoped>
.uploader {
  margin-bottom: var(--s4);
}
.uploader :deep(.el-upload) {
  width: 100%;
}
.uploader :deep(.el-upload-dragger) {
  width: 100%;
  border-radius: var(--r-card);
  border: 1px dashed var(--line);
  background: var(--paper);
  padding: var(--s5) var(--s4);
}
.uploader :deep(.el-upload-dragger:hover) {
  border-color: var(--accent);
  background: var(--paper-warm);
}
.up-inner {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--s1);
}
.up-ico {
  font-size: 20px;
  color: var(--t3);
}
.up-title {
  font-size: 14px;
  color: var(--t1);
}
.up-hint {
  font-size: 12px;
  color: var(--sp-text-3);
}

.two-col {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--s4);
  align-items: start;
}

.mat-row {
  display: flex;
  align-items: center;
  gap: var(--s2);
  padding: var(--s2) 0;
  border-bottom: 1px solid var(--line-soft);
}
.mat-row:last-child {
  border-bottom: none;
}
.mat-ico {
  color: var(--t3);
  flex: none;
}
.mat-main {
  flex: 1;
  min-width: 0;
}
.mat-name {
  font-size: 14px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  margin-bottom: 2px;
}

.pt-search {
  margin-bottom: var(--s3);
}
.pt-list {
  max-height: 460px;
  overflow-y: auto;
  padding-right: var(--s1);
}
.pt-item {
  padding: var(--s3) 0;
  border-bottom: 1px solid var(--line-soft);
}
.pt-item:last-child { border-bottom: none; }
.pt-head {
  display: flex;
  align-items: center;
  gap: var(--s2);
}
.pt-title {
  flex: 1;
  min-width: 0;
  font-size: 14px;
  font-weight: 500;
  color: var(--t1);
}
.pt-del {
  color: var(--t3);
  padding: 0 2px;
}
.pt-summary {
  font-size: 12px;
  color: var(--t2);
  line-height: 1.7;
  margin-top: 6px;
}
.pt-quote {
  font-size: 12px;
  color: var(--t3);
  line-height: 1.6;
  margin-top: 6px;
  padding-left: var(--s2);
  border-left: 2px solid var(--line);
}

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

@media (max-width: 1100px) {
  .two-col { grid-template-columns: 1fr; }
}
.imp-text {
  font-size: 12px;
  color: var(--t3);
}
</style>

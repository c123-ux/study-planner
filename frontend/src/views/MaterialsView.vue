<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useDataSync } from '../utils/dataSync'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import DocumentPreview from '../components/DocumentPreview.vue'
import AiLoading from '../components/AiLoading.vue'
import { builtinApi, dictApi, goalApi, knowledgeApi, materialApi } from '../api'
import type { BuiltinMaterialUserOut, GoalOut, KnowledgePointOut, MaterialCategoryOut, MaterialOut } from '../api/types'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const router = useRouter()
const loading = ref(true)
const uploading = ref(false)
const goals = ref<GoalOut[]>([])
const materials = ref<MaterialOut[]>([])
const points = ref<KnowledgePointOut[]>([])
const categories = ref<MaterialCategoryOut[]>([])
const filterGoal = ref<number | ''>('')
const targetGoal = ref<number | ''>('')
const targetCategory = ref<number | ''>('')
const keyword = ref('')
// 点「查找」后锁定的筛选条件
const searched = ref(false)
const searchCond = ref<{ goal: number | ''; uploadGoal: number | ''; category: number | ''; keyword: string }>({
  goal: '', uploadGoal: '', category: '', keyword: '',
})
function doSearch() {
  searchCond.value = {
    goal: filterGoal.value,
    uploadGoal: targetGoal.value,
    category: targetCategory.value,
    keyword: keyword.value.trim(),
  }
  searched.value = true
}
function clearSearch() {
  filterGoal.value = ''
  targetGoal.value = ''
  targetCategory.value = ''
  keyword.value = ''
  searched.value = false
}
// 单个资料 AI 提取：只提这一份，不清掉目标下其它知识点
const extractingId = ref<number | null>(null)
async function extractOne(m: MaterialOut) {
  if (extractingId.value !== null) return
  extractingId.value = m.id
  try {
    const res = await knowledgeApi.extract(m.goal_id, m.id, false)
    if (res.ok) {
      await load(true)
      ElMessageBox.confirm(
        `已从「${m.filename}」提取 ${res.saved} 个知识点。\n可以在「学习中心」看，也可以进目标详情的「资料与知识点」查看。`,
        '提取成功',
        { confirmButtonText: '去学习中心查看', cancelButtonText: '留在这里', type: 'success' },
      )
        .then(() => router.push('/learn'))
        .catch(() => { /* 留在当前页 */ })
    } else {
      ElMessage.warning(res.message || '提取失败')
    }
  } catch (e: any) {
    ElMessage.error(e?.message || 'AI 提取失败')
  } finally {
    extractingId.value = null
  }
}

const previewVisible = ref(false)
const previewText = ref('')
const previewName = ref('')

// 系统内置资料：普通用户只读查看、可关联到自己的目标（不能修改/删除）
const builtins = ref<BuiltinMaterialUserOut[]>([])
const builtinsTotal = ref(0)
const builtinKeyword = ref('')
const builtinPage = ref(1)
const builtinPageSize = 20
const linkVisible = ref(false)
const linkTarget = ref<number | ''>('')
const linkRow = ref<BuiltinMaterialUserOut | null>(null)

const shownBuiltins = computed(() => {
  if (filterGoal.value === '') return builtins.value
  return builtins.value.filter((b) => b.linked_goal_ids.includes(Number(filterGoal.value)))
})

const goalMap = computed(() => {
  const m = new Map<number, GoalOut>()
  goals.value.forEach((g) => m.set(g.id, g))
  return m
})

const pointCount = computed(() => {
  const m = new Map<number, number>()
  points.value.forEach((p) => m.set(p.goal_id, (m.get(p.goal_id) ?? 0) + 1))
  return m
})

const shown = computed(() => {
  if (!searched.value) return materials.value
  const c = searchCond.value
  const kw = c.keyword.toLowerCase()
  return materials.value.filter((m) => {
    if (c.goal !== '' && m.goal_id !== c.goal) return false
    if (c.uploadGoal !== '' && m.goal_id !== c.uploadGoal) return false
    if (c.category !== '' && m.category_id !== c.category) return false
    if (kw) {
      const hay = `${m.filename || ''} ${m.category_name || ''} ${goalMap.value.get(m.goal_id)?.title || ''}`.toLowerCase()
      if (!hay.includes(kw)) return false
    }
    return true
  })
})

const grouped = computed(() => {
  const map = new Map<number, MaterialOut[]>()
  shown.value.forEach((m) => {
    const arr = map.get(m.goal_id) ?? []
    arr.push(m)
    map.set(m.goal_id, arr)
  })
  return Array.from(map.entries()).map(([gid, list]) => ({
    goal: goalMap.value.get(gid),
    goalId: gid,
    list,
  }))
})

async function load(silent = false) {
  if (!silent) loading.value = true
  try {
    const [g, m, p, c, b] = await Promise.all([
      goalApi.list().catch(() => [] as GoalOut[]),
      materialApi.list().catch(() => [] as MaterialOut[]),
      knowledgeApi.list().catch(() => [] as KnowledgePointOut[]),
      dictApi.categories().catch(() => [] as MaterialCategoryOut[]),
      // 内置资料只给管理员分页加载，普通用户由 AI 在后台检索，不必拉列表
      auth.isAdmin
        ? builtinApi.list({
            keyword: builtinKeyword.value || undefined,
            page: builtinPage.value,
            page_size: builtinPageSize,
          }).catch(() => ({ items: [] as BuiltinMaterialUserOut[], total: 0, page: 1, page_size: builtinPageSize }))
        : Promise.resolve({ items: [] as BuiltinMaterialUserOut[], total: 0, page: 1, page_size: builtinPageSize }),
    ])
    goals.value = g
    materials.value = m
    points.value = p
    categories.value = c
    builtins.value = b.items
    builtinsTotal.value = b.total
    if (targetGoal.value === '' && g.length > 0) targetGoal.value = g[0].id
    // 管理员停用/删除了分类：清掉已失效的选中值
    if (targetCategory.value !== '' && !c.some((x) => x.id === targetCategory.value)) {
      targetCategory.value = ''
    }
    // 管理员下架了当前正在关联的内置资料：关掉关联框，避免提交到不存在的资料
    if (linkRow.value && !b.items.some((x) => x.id === linkRow.value!.id)) {
      linkVisible.value = false
      linkRow.value = null
    }
  } finally {
    if (!silent) loading.value = false
  }
}

function beforeUpload(file: File) {
  if (targetGoal.value === '') {
    ElMessage.warning('先选一个目标，资料要挂在目标下面')
    return false
  }
  if (!/\.(pdf|docx|txt|md|markdown)$/i.test(file.name)) {
    ElMessage.error('只支持 PDF / Word(.docx) / TXT / MD')
    return false
  }
  if (file.size > 20 * 1024 * 1024) {
    ElMessage.error('文件不能超过 20MB')
    return false
  }
  doUpload(file)
  return false
}

async function doUpload(file: File) {
  uploading.value = true
  try {
    await materialApi.upload(
      Number(targetGoal.value),
      file,
      targetCategory.value === '' ? null : Number(targetCategory.value),
    )
    ElMessage.success(`「${file.name}」上传并解析成功`)
    await load()
  } catch {
    /* ignore */
  } finally {
    uploading.value = false
  }
}

async function showText(m: MaterialOut) {
  try {
    const d = await materialApi.get(m.id)
    previewName.value = d.filename
    previewText.value = d.content_text || '（没有解析出文本）'
    previewVisible.value = true
  } catch {
    /* ignore */
  }
}

async function remove(m: MaterialOut) {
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
  } catch {
    /* ignore */
  }
}

function openLink(b: BuiltinMaterialUserOut) {
  if (goals.value.length === 0) {
    ElMessage.warning('先去建一个学习目标，再把内置资料关联过去')
    return
  }
  linkRow.value = b
  linkTarget.value =
    filterGoal.value !== ''
      ? filterGoal.value
      : targetGoal.value !== ''
        ? targetGoal.value
        : goals.value[0].id
  linkVisible.value = true
}

async function submitLink() {
  if (!linkRow.value || linkTarget.value === '') return
  try {
    await builtinApi.link(linkRow.value.id, Number(linkTarget.value))
    ElMessage.success(`已关联到「${goalMap.value.get(Number(linkTarget.value))?.title ?? '目标'}」`)
    linkVisible.value = false
    await load()
  } catch {
    /* 拦截器统一提示 */
  }
}

async function unlinkBuiltin(b: BuiltinMaterialUserOut, goalId: number) {
  try {
    await ElMessageBox.confirm(
      `把「${b.title}」从目标「${goalMap.value.get(goalId)?.title ?? goalId}」取消关联？`,
      '取消关联',
      { confirmButtonText: '取消关联', cancelButtonText: '返回', type: 'warning' },
    )
  } catch {
    return
  }
  try {
    await builtinApi.unlink(b.id, goalId)
    ElMessage.success('已取消关联')
    await load()
  } catch {
    /* 拦截器统一提示 */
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

onMounted(() => load())
useDataSync(() => load(true))
</script>

<template>
  <div v-loading="loading">
    <div class="sp-page-head">
      <div>
        <h1 class="sp-page-title">资料库</h1>
        <p class="sp-page-desc">所有目标的学习资料集中在这里，AI 提取知识点时会读它们</p>
      </div>
    </div>

    <!-- 上传条 -->
    <div class="up-bar">
      <div class="up-bar-left">
        <span class="gen-label">只看</span>
        <el-select v-model="filterGoal" placeholder="全部目标" clearable filterable style="width: 180px">
          <el-option v-for="g in goals" :key="g.id" :label="g.title" :value="g.id" />
        </el-select>
        <span class="gen-label up-bar-gap">上传到</span>
        <el-select v-model="targetGoal" placeholder="选择目标" filterable style="width: 180px">
          <el-option v-for="g in goals" :key="g.id" :label="g.title" :value="g.id" />
        </el-select>
        <span class="gen-label up-bar-gap">分类</span>
        <el-select v-model="targetCategory" placeholder="不分类" clearable filterable style="width: 150px">
          <el-option v-for="c in categories" :key="c.id" :label="c.name" :value="c.id" />
        </el-select>
        <el-input
          v-model="keyword"
          placeholder="输入文件名 / 分类 / 目标关键词"
          clearable
          style="width: 220px"
          @keyup.enter="doSearch"
        />
      </div>
      <div class="up-bar-right">
        <el-button :icon="'Search'" @click="doSearch">查找</el-button>
        <el-upload
          :show-file-list="false"
          :before-upload="beforeUpload"
          accept=".pdf,.docx,.txt,.md,.markdown"
        >
          <el-button type="primary" :loading="uploading" :icon="'Upload'">选择文件上传</el-button>
        </el-upload>
      </div>
    </div>

    <AiLoading v-if="uploading" :detail="'正在解析资料并提取知识点'" />

    <el-empty v-else-if="!loading && shown.length === 0" :description="searched ? '没有找到符合条件的资料' : '还没有资料'">
      <el-button v-if="searched" @click="clearSearch">清除查找条件</el-button>
      <el-button v-if="goals.length === 0" type="primary" @click="router.push('/goals')">
        先去建一个目标
      </el-button>
    </el-empty>

    <div v-for="group in (uploading ? [] : grouped)" :key="group.goalId" class="sp-card group-card">
      <div class="sp-card-title">
        <span class="group-title" @click="router.push(`/goals/${group.goalId}`)">
          {{ group.goal?.title ?? `目标 ${group.goalId}` }}
          <el-icon class="link-ico"><ArrowRight /></el-icon>
        </span>
        <span class="sp-muted">{{ group.list.length }} 份资料 · {{ pointCount.get(group.goalId) ?? 0 }} 个知识点</span>
      </div>

      <el-table :data="group.list" style="width: 100%" size="small">
        <el-table-column label="文件名" min-width="240">
          <template #default="{ row }">
            <div class="file-cell">
              <el-icon><Document /></el-icon>
              <span class="file-name">{{ row.filename }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="类型" width="80" align="center">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">{{ row.file_type.toUpperCase() }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="分类" width="100" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.category_name" size="small" effect="plain" type="warning">{{ row.category_name }}</el-tag>
            <span v-else class="sp-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="文本长度" width="110" align="right">
          <template #default="{ row }">
            <span class="sp-sub">{{ (row.text_length || 0).toLocaleString() }} 字</span>
          </template>
        </el-table-column>
        <el-table-column label="上传时间" width="150">
          <template #default="{ row }">
            <span class="sp-muted">{{ row.created_at?.replace('T', ' ').slice(0, 16) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="230" align="center">
          <template #default="{ row }">
            <el-button text size="small" @click="showText(row)">查看</el-button>
            <el-button
              text
              size="small"
              type="primary"
              :loading="extractingId === row.id"
              :disabled="!row.parsed || (extractingId !== null && extractingId !== row.id)"
              @click="extractOne(row)"
            >
              AI 提取
            </el-button>
            <el-button text size="small" type="danger" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 系统内置资料：仅管理员可见；普通用户由 AI 在后台检索，不在资料库展示 -->
    <div v-if="auth.isAdmin" class="sp-card group-card builtin-card">
      <div class="sp-card-title">
        <span>系统内置资料（{{ builtinsTotal.toLocaleString() }}）</span>
        <span class="sp-muted">平台提供的公共资料，只读；关联到目标后，AI 提取知识点和生成计划时会一起读取</span>
      </div>
      <div class="builtin-tools">
        <el-input v-model="builtinKeyword" placeholder="搜索标题、文件名或说明" clearable size="small" style="max-width: 280px" @keyup.enter="builtinPage = 1; load(true)" @clear="builtinPage = 1; load(true)" />
        <el-button size="small" @click="builtinPage = 1; load(true)">搜索</el-button>
        <span class="sp-muted">第 {{ builtinPage }} / {{ Math.max(1, Math.ceil(builtinsTotal / builtinPageSize)) }} 页</span>
        <el-button size="small" :disabled="builtinPage <= 1" @click="builtinPage--; load(true)">上一页</el-button>
        <el-button size="small" :disabled="builtinPage * builtinPageSize >= builtinsTotal" @click="builtinPage++; load(true)">下一页</el-button>
      </div>
      <el-empty v-if="shownBuiltins.length === 0" description="暂无内置资料（由管理员在后台维护）" :image-size="70" />
      <el-table v-else :data="shownBuiltins" style="width: 100%" size="small">
        <el-table-column label="标题" min-width="220">
          <template #default="{ row }">
            <div class="file-cell">
              <el-icon><Collection /></el-icon>
              <span class="file-name">{{ row.title }}</span>
            </div>
            <div v-if="row.description" class="sp-muted builtin-desc">{{ row.description }}</div>
          </template>
        </el-table-column>
        <el-table-column label="类型" width="80" align="center">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">{{ row.file_type.toUpperCase() }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="分类" width="100" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.category_name" size="small" effect="plain" type="warning">{{ row.category_name }}</el-tag>
            <span v-else class="sp-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="字数" width="90" align="right">
          <template #default="{ row }">
            <span class="sp-sub">{{ (row.text_length || 0).toLocaleString() }} 字</span>
          </template>
        </el-table-column>
        <el-table-column label="已关联目标" min-width="180">
          <template #default="{ row }">
            <span v-if="row.linked_goal_ids.length === 0" class="sp-muted">未关联</span>
            <el-tag
              v-for="gid in row.linked_goal_ids"
              :key="gid"
              size="small"
              type="success"
              effect="plain"
              closable
              class="linked-tag"
              @close="unlinkBuiltin(row, gid)"
            >
              {{ goalMap.get(gid)?.title ?? `目标 ${gid}` }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="150" align="center">
          <template #default="{ row }">
            <el-button text size="small" @click="showBuiltinText(row)">查看</el-button>
            <el-button text size="small" type="primary" @click="openLink(row)">关联到目标</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 关联到目标弹窗 -->
    <el-dialog v-model="linkVisible" title="关联系统内置资料到目标" width="460px">
      <div v-if="linkRow" class="link-dialog">
        <p class="link-dialog-name">「{{ linkRow.title }}」</p>
        <el-select v-model="linkTarget" placeholder="选择目标" style="width: 100%">
          <el-option v-for="g in goals" :key="g.id" :label="g.title" :value="g.id" />
        </el-select>
        <p class="sp-muted link-dialog-hint">
          关联后不会复制文件：AI 提取知识点、生成计划时会把这份内置资料一起读进去；取消关联不会删除内置资料本身。
        </p>
      </div>
      <template #footer>
        <el-button @click="linkVisible = false">取消</el-button>
        <el-button type="primary" @click="submitLink">关联</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="previewVisible" :title="previewName" width="1100px" top="3vh" class="doc-dialog">
      <DocumentPreview :text="previewText" />
    </el-dialog>
  </div>
</template>

<style scoped>
.up-bar {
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
.up-bar-left {
  display: flex;
  align-items: center;
  gap: var(--s2);
  flex-wrap: wrap;
}
.up-bar-right { display: flex; align-items: center; gap: var(--s2); flex: none; }
.up-bar-gap {
  margin-left: var(--s3);
}
.gen-label {
  font-size: 14px;
  color: var(--t2);
}

.group-card {
  margin-bottom: var(--s3);
}
.group-title {
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.group-title:hover {
  color: var(--ink);
}
.link-ico {
  font-size: 12px;
  color: var(--t3);
}

.file-cell {
  display: flex;
  align-items: center;
  gap: var(--s1);
  color: var(--t3);
}
.file-name {
  color: var(--t1);
  font-size: 14px;
}

.builtin-card { margin-top: var(--s5); }
.builtin-tools { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 0 0 12px; }
.builtin-desc { font-size: 12px; margin: 2px 0 0 22px; }
.linked-tag { margin: 2px 4px 2px 0; }
.link-dialog-name { margin: 0 0 var(--s3); font-weight: 600; color: var(--ink); }
.link-dialog-hint { font-size: 12px; margin: var(--s3) 0 0; line-height: 1.7; }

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

<script setup lang="ts">
import { useThemePage } from '../../utils/theme'
import { computed, ref } from 'vue'
import { onPullDownRefresh, onShow } from '@dcloudio/uni-app'
import { get, post, put, request } from '../../utils/request'
import { getUser, logout } from '../../utils/auth'
import { renderDocument } from '../../utils/markdown'
import { flattenHtml } from '../../utils/htmlParser'
import AiLoading from '../../components/AiLoading.vue'
const { themeClass } = useThemePage()

const user = getUser()
const tabs = ['数据概览', '用户管理', '系统内置资料', '资料分类管理', '学习方向管理', 'Prompt 模板管理', 'AI 调用日志']
const tab = ref(0)
const loading = ref(false)
const overview = ref<any>({})
const users = ref<any[]>([])
const builtins = ref<any[]>([])
const categories = ref<any[]>([])
const directions = ref<any[]>([])
const prompts = ref<any[]>([])
const logs = ref<any[]>([])
const newName = ref('')
const promptDetail = ref<any>(null)

// 系统内置资料：搜索 + 分页 + 查看/修改/删除
const kw = ref('')
const page = ref(1)
const pageSize = 10
const filteredBuiltins = computed(() => {
  const q = kw.value.trim().toLowerCase()
  return q ? builtins.value.filter((b) => (b.title || '').toLowerCase().includes(q) || (b.filename || '').toLowerCase().includes(q)) : builtins.value
})
const totalPages = computed(() => Math.max(1, Math.ceil(filteredBuiltins.value.length / pageSize)))
const pageBuiltins = computed(() => filteredBuiltins.value.slice((page.value - 1) * pageSize, page.value * pageSize))
const detailModal = ref<any>(null)
const detailBlocks = computed(() => flattenHtml(renderDocument(detailModal.value?.content_text || '')))
const editModal = ref<any>(null)
const editForm = ref({ title: '', description: '', category_id: '' as number | '' })
const catNames = computed(() => categories.value.map((c) => c.name))
const catIdx = computed(() => {
  const id = editForm.value.category_id
  return id === '' ? -1 : categories.value.findIndex((c) => c.id === id)
})

function doLogout() {
  uni.showModal({ title: '退出登录', content: '确定要退出当前账号吗？', success: (r) => { if (r.confirm) logout() } })
}

async function load() {
  loading.value = true
  try {
    const [o, u, b, c, d, p, l] = await Promise.all([
      get<any>('/api/admin/overview').catch(() => ({})),
      get<any[]>('/api/admin/users').catch(() => []),
      get<any[]>('/api/admin/builtin-materials').catch(() => []),
      get<any[]>('/api/admin/material-categories').catch(() => []),
      get<any[]>('/api/admin/directions').catch(() => []),
      get<any[]>('/api/admin/prompts').catch(() => []),
      get<any[]>('/api/admin/ai-logs').catch(() => []),
    ])
    overview.value = o; users.value = u; builtins.value = b
    categories.value = c; directions.value = d; prompts.value = p; logs.value = l
    if (page.value > totalPages.value) page.value = 1
  } finally { loading.value = false }
}

// 数据概览中文卡片（1:1 对齐桌面端）
const statCards = computed(() => {
  const o = overview.value || {}
  const n = (v: any) => Number(v ?? 0)
  const rate = (a: number, b: number) => b > 0 ? Math.round((a / b) * 100) : 0
  return [
    { label: '注册用户', value: n(o.users_total), sub: `管理员 ${n(o.users_admin)} · 普通用户 ${n(o.users_student)} · 启用 ${n(o.users_active)}` },
    { label: '学习目标', value: n(o.goals_total), sub: `进行中 ${n(o.goals_active)}` },
    { label: '系统内置资料', value: n(o.builtin_materials_total), sub: `被关联使用 ${n(o.builtin_links_total)} 次` },
    { label: '用户上传资料', value: n(o.materials_total), sub: `知识点 ${n(o.knowledge_points_total)} 个` },
    { label: '学习任务', value: n(o.tasks_total), sub: `已完成 ${n(o.tasks_done)}（${rate(n(o.tasks_done), n(o.tasks_total))}%）` },
    { label: '打卡 / 复盘', value: `${n(o.checkins_total)} / ${n(o.reviews_total)}`, sub: `学习计划 ${n(o.plans_total)} 份` },
    { label: 'AI 调用日志', value: n(o.ai_logs_total), sub: `成功 ${n(o.ai_logs_success)}（${rate(n(o.ai_logs_success), n(o.ai_logs_total))}%）` },
    { label: '配置项', value: `${n(o.directions_total)} / ${n(o.categories_total)} / ${n(o.prompts_total)}`, sub: '学习方向 / 资料分类 / Prompt 模板' },
  ]
})

async function addDict(kind: 'material-categories' | 'directions') {
  const name = newName.value.trim()
  if (!name) { uni.showToast({ title: '请输入名称', icon: 'none' }); return }
  try {
    if (kind === 'material-categories') await post('/api/admin/material-categories', { name })
    else await post('/api/admin/directions', { name, stage: '自定义', sort_order: 99 })
    newName.value = ''
    uni.showToast({ title: '已新增', icon: 'success' })
    load()
  } catch (e: any) { uni.showToast({ title: e?.message || '失败', icon: 'none' }) }
}
async function delDict(kind: 'material-categories' | 'directions', id: number) {
  uni.showModal({
    title: '删除', content: '确定删除这一项？', confirmColor: 'var(--danger)',
    success: async (r) => {
      if (!r.confirm) return
      try { await request('/api/admin/' + kind + '/' + id, 'DELETE'); load() }
      catch (e: any) { uni.showToast({ title: e?.message || '失败', icon: 'none' }) }
    },
  })
}
async function toggleUser(u: any) {
  try { await put('/api/admin/users/' + u.id + '/active', { is_active: !u.is_active }); load() }
  catch (e: any) { uni.showToast({ title: e?.message || '失败', icon: 'none' }) }
}

// 内置资料：查看 / 修改 / 删除
async function openBuiltin(b: any) {
  try {
    const d = await get<any>('/api/admin/builtin-materials/' + b.id)
    detailModal.value = d
  } catch (e: any) { uni.showToast({ title: e?.message || '读取失败', icon: 'none' }) }
}
function openEdit(b: any) {
  editModal.value = b
  editForm.value = { title: b.title || '', description: b.description || '', category_id: b.category_id ?? '' }
}
function onCatChange(e: any) {
  const i = Number(e.detail.value)
  editForm.value.category_id = i === 0 ? '' : categories.value[i - 1]?.id ?? ''
}
async function submitEdit() {
  if (!editForm.value.title.trim()) { uni.showToast({ title: '标题不能为空', icon: 'none' }); return }
  try {
    await put('/api/admin/builtin-materials/' + editModal.value.id, {
      title: editForm.value.title.trim(), description: editForm.value.description.trim(),
      category_id: editForm.value.category_id === '' ? null : editForm.value.category_id,
    })
    editModal.value = null
    uni.showToast({ title: '已保存', icon: 'success' })
    load()
  } catch (e: any) { uni.showToast({ title: e?.message || '保存失败', icon: 'none' }) }
}
function delBuiltin(b: any) {
  uni.showModal({
    title: '删除内置资料',
    content: `确定删除「${b.title}」？关联它的目标会自动解除关联，由它提取的知识点也会一并删除。`,
    confirmColor: 'var(--danger)',
    success: async (r) => {
      if (!r.confirm) return
      try { await request('/api/admin/builtin-materials/' + b.id, 'DELETE'); uni.showToast({ title: '已删除', icon: 'success' }); load() }
      catch (e: any) { uni.showToast({ title: e?.message || '删除失败', icon: 'none' }) }
    },
  })
}

onShow(load)
onPullDownRefresh(async () => { await load(); uni.stopPullDownRefresh() })
</script>

<template>
  <view class="page" :class="themeClass">
    <view class="user-bar">
      <text class="user-name">用户 {{ user?.username }} · 管理后台</text>
      <text class="user-logout" @click="doLogout">退出登录</text>
    </view>
    <view class="tabs">
      <text v-for="(t, i) in tabs" :key="t" class="tab" :class="{ on: tab === i }" @click="tab = i">{{ t }}</text>
    </view>

    <view v-if="loading" class="card"><AiLoading :detail="'正在读取后台数据'" compact /></view>

    <template v-else>
      <!-- 数据概览：中文卡片，1:1 对齐桌面端 -->
      <view v-if="tab === 0">
        <view class="card-title">数据概览</view>
        <view class="stat-grid">
          <view v-for="s in statCards" :key="s.label" class="stat-card">
            <text class="stat-label">{{ s.label }}</text>
            <text class="stat-value">{{ s.value }}</text>
            <text class="stat-sub">{{ s.sub }}</text>
          </view>
        </view>
        <view class="card">
          <view class="card-title">快捷入口</view>
          <view class="shortcuts">
            <text @click="tab = 1">用户管理</text>
            <text @click="tab = 2">系统内置资料</text>
            <text @click="tab = 3">资料分类管理</text>
            <text @click="tab = 4">学习方向管理</text>
            <text @click="tab = 5">Prompt 模板管理</text>
            <text @click="tab = 6">AI 调用日志</text>
          </view>
        </view>
      </view>

      <!-- 用户管理 -->
      <view v-else-if="tab === 1">
        <view v-for="u in users" :key="u.id" class="card">
          <view class="top"><text class="name">{{ u.username }}</text><text class="tag">{{ u.role === 'admin' ? '管理员' : '普通用户' }}</text></view>
          <view class="meta">ID {{ u.id }} · {{ u.is_active ? '已启用' : '已停用' }}</view>
          <view class="ops"><text class="link" @click="toggleUser(u)">{{ u.is_active ? '停用账号' : '启用账号' }}</text></view>
        </view>
      </view>

      <!-- 系统内置资料：搜索 + 分页 + 查看/修改/删除 -->
      <view v-else-if="tab === 2">
        <view class="card search-row">
          <input v-model="kw" placeholder="搜索标题或文件名" placeholder-class="ph" @confirm="page = 1" />
          <text class="search-btn" @click="page = 1">搜索</text>
        </view>
        <view class="card meta">共 {{ builtins.length }} 份系统内置资料{{ kw ? `，筛选出 ${filteredBuiltins.length} 份` : '' }} · 第 {{ page }} / {{ totalPages }} 页</view>
        <view v-for="b in pageBuiltins" :key="b.id" class="card">
          <view class="name">{{ b.title }}</view>
          <view class="meta">{{ b.category_name || '未分类' }} · {{ String(b.file_type || '').toUpperCase() }} · {{ b.text_length || 0 }} 字 · 关联 {{ b.linked_count || 0 }} 次</view>
          <view class="meta file">{{ b.filename }}</view>
          <view class="ops">
            <text class="link" @click="openBuiltin(b)">查看</text>
            <text class="link" @click="openEdit(b)">修改</text>
            <text class="link danger" @click="delBuiltin(b)">删除</text>
          </view>
        </view>
        <view v-if="filteredBuiltins.length" class="pager">
          <view class="pg-btn" :class="{ off: page <= 1 }" @click="page > 1 && page--">上一页</view>
          <text class="pg-num">第 {{ page }} / {{ totalPages }} 页</text>
          <view class="pg-btn" :class="{ off: page >= totalPages }" @click="page < totalPages && page++">下一页</view>
        </view>
      </view>

      <!-- 资料分类管理 -->
      <view v-else-if="tab === 3">
        <view class="card add-row"><input v-model="newName" placeholder="新增资料分类名称" placeholder-class="ph" /><button @click="addDict('material-categories')">新增</button></view>
        <view v-for="c in categories" :key="c.id" class="card">
          <view class="top"><text class="name">{{ c.name }}</text><text class="link danger" @click="delDict('material-categories', c.id)">删除</text></view>
        </view>
      </view>

      <!-- 学习方向管理 -->
      <view v-else-if="tab === 4">
        <view class="card add-row"><input v-model="newName" placeholder="新增学习方向名称" placeholder-class="ph" /><button @click="addDict('directions')">新增</button></view>
        <view v-for="d in directions" :key="d.id" class="card">
          <view class="top"><text class="name">{{ d.name }}</text><text class="link danger" @click="delDict('directions', d.id)">删除</text></view>
          <view class="meta">{{ d.stage || '自定义' }}{{ d.description ? ' · ' + d.description : '' }}</view>
        </view>
      </view>

      <!-- Prompt 模板管理 -->
      <view v-else-if="tab === 5">
        <view v-for="p in prompts" :key="p.id" class="card">
          <view class="top"><text class="name">{{ p.name }}</text><text class="tag">{{ p.status === 'enabled' ? '启用' : '停用' }}</text></view>
          <view class="meta">编码 {{ p.code }} · 场景 {{ p.scene }}</view>
          <view class="ops"><text class="link" @click="promptDetail = p">查看 Prompt 正文</text></view>
        </view>
      </view>

      <!-- AI 调用日志（管理员：只显状态与报错，分页） -->
      <view v-else>
        <view v-for="l in logs.filter((x) => x.business_type !== 'model_test').slice(0, 100)" :key="l.id" class="card">
          <view class="top"><text class="name">{{ l.business_type === 'chat' ? 'AI 对话' : l.business_type === 'daily_advice' ? '每日建议' : l.business_type === 'review' ? '阶段复盘' : l.business_type }}</text><text class="tag" :class="l.status === 'failed' ? 'bad' : ''">{{ l.status === 'success' ? '成功' : '失败' }}</text></view>
          <view class="meta">{{ l.model_name || '未记录模型' }} · {{ l.duration_ms || 0 }} 毫秒 · {{ String(l.created_at || '').replace('T', ' ').slice(0, 19) }}</view>
          <view v-if="l.status !== 'success' && l.error" class="err-box">{{ l.error }}</view>
        </view>
      </view>
    </template>

    <!-- 内置资料查看 -->
    <view v-if="detailModal" class="mask" @click="detailModal = null">
      <view class="detail" @click.stop>
        <view class="sheet-head"><text>{{ detailModal.title }}</text><text class="link" @click="detailModal = null">关闭</text></view>
        <view class="meta">{{ detailModal.category_name || '未分类' }} · {{ detailModal.text_length || 0 }} 字 · 关联 {{ detailModal.linked_count || 0 }} 次</view>
        <scroll-view scroll-y class="detail-body">
          <view class="doc-page">
            <view v-for="(b, i) in detailBlocks" :key="i" :style="b.style">
              <template v-for="(p, j) in b.parts" :key="j">
                <view v-if="p.tag === 'br'" class="rv-br"></view>
                <text v-else :style="p.style">{{ p.text }}</text>
              </template>
            </view>
          </view>
        </scroll-view>
      </view>
    </view>

    <!-- 内置资料修改 -->
    <view v-if="editModal" class="mask" @click="editModal = null">
      <view class="detail short" @click.stop>
        <view class="sheet-head"><text>修改资料</text><text class="link" @click="editModal = null">关闭</text></view>
        <text class="form-lbl">标题</text>
        <input v-model="editForm.title" class="input" placeholder="资料标题" placeholder-class="ph" />
        <text class="form-lbl">说明</text>
        <input v-model="editForm.description" class="input" placeholder="资料说明（可选）" placeholder-class="ph" />
        <text class="form-lbl">分类</text>
        <picker :range="['未分类', ...catNames]" :value="catIdx < 0 ? 0 : catIdx + 1" @change="onCatChange">
          <text class="pick">{{ catIdx < 0 ? '未分类 ▾' : (catNames[catIdx] || '未分类') + ' ▾' }}</text>
        </picker>
        <button class="save" @click="submitEdit">保存修改</button>
      </view>
    </view>

    <!-- Prompt 正文 -->
    <view v-if="promptDetail" class="mask" @click="promptDetail = null">
      <view class="detail" @click.stop>
        <view class="sheet-head"><text>{{ promptDetail.name }}</text><text class="link" @click="promptDetail = null">关闭</text></view>
        <scroll-view scroll-y class="detail-body"><text class="detail-text">{{ promptDetail.content }}</text></scroll-view>
      </view>
    </view>
  </view>
</template>

<style scoped>
.page { min-height: 100vh; padding: 20rpx 24rpx 60rpx; }
.user-bar { display: flex; align-items: center; justify-content: space-between; gap: 12rpx; background: var(--paper); border: 1rpx solid var(--line); border-radius: 18rpx; padding: 14rpx 20rpx; margin-bottom: 16rpx; }
.user-name { flex: 1; font-size: 26rpx; font-weight: 700; color: var(--ink); }
.user-logout { font-size: 22rpx; color: var(--danger); padding: 8rpx 14rpx; border: 1rpx solid var(--danger-line); border-radius: 10rpx; }
.tabs { display: flex; flex-wrap: wrap; gap: 10rpx; margin-bottom: 18rpx; }
.tab { padding: 12rpx 18rpx; background: var(--paper); border: 1rpx solid var(--line); border-radius: 12rpx; font-size: 22rpx; color: var(--t2); }
.tab.on { background: var(--accent); color: var(--paper); border-color: var(--accent); }
.card { background: var(--paper); border: 1rpx solid var(--line); border-radius: 20rpx; padding: 22rpx; margin-bottom: 16rpx; }
.card-title { font-size: 28rpx; font-weight: 700; color: var(--ink); margin: 4rpx 0 14rpx; }
.stat-grid { display: flex; flex-wrap: wrap; gap: 12rpx; }
.stat-card { width: calc(50% - 6rpx); background: var(--paper); border: 1rpx solid var(--line); border-radius: 18rpx; padding: 20rpx; display: flex; flex-direction: column; }
.stat-label { font-size: 22rpx; color: var(--t2); }
.stat-value { font-size: 40rpx; font-weight: 700; color: var(--accent); margin: 8rpx 0 6rpx; }
.stat-sub { font-size: 19rpx; color: var(--t3); line-height: 1.5; }
.shortcuts { display: flex; flex-wrap: wrap; gap: 12rpx; }
.shortcuts text { padding: 12rpx 18rpx; background: var(--soft); border-radius: 10rpx; font-size: 22rpx; color: var(--accent); }
.top { display: flex; justify-content: space-between; align-items: center; gap: 12rpx; }
.name { font-size: 26rpx; font-weight: 600; color: var(--ink); }
.tag { font-size: 20rpx; color: var(--accent); background: var(--soft); padding: 4rpx 12rpx; border-radius: 8rpx; }
.tag.bad { color: var(--danger); background: var(--danger-soft); }
.meta { margin-top: 8rpx; font-size: 21rpx; color: var(--t3); line-height: 1.6; }
.meta.file { word-break: break-all; }
.ops { display: flex; justify-content: flex-end; gap: 26rpx; margin-top: 12rpx; padding-top: 10rpx; border-top: 1rpx solid var(--line-faint); }
.link { font-size: 22rpx; color: var(--accent); }
.link.danger { color: var(--danger); }
.err-box { margin-top: 12rpx; padding: 12rpx 14rpx; background: var(--danger-soft); border-radius: 10rpx; font-size: 21rpx; color: var(--danger); word-break: break-all; }
.add-row, .search-row { display: flex; gap: 12rpx; align-items: center; }
.add-row input, .search-row input { flex: 1; height: 68rpx; padding: 0 16rpx; background: var(--bg); border: 1rpx solid var(--line); border-radius: 12rpx; font-size: 24rpx; }
.add-row button { height: 68rpx; line-height: 68rpx; padding: 0 26rpx; background: var(--accent); color: var(--paper); border-radius: 12rpx; font-size: 24rpx; }
.search-btn { padding: 14rpx 22rpx; background: var(--accent); color: var(--paper); border-radius: 12rpx; font-size: 22rpx; }
.ph { color: var(--placeholder); }
.pager { display: flex; align-items: center; justify-content: space-between; gap: 16rpx; padding: 6rpx 8rpx 20rpx; }
.pg-btn { padding: 14rpx 28rpx; background: var(--paper); border: 1rpx solid var(--line); border-radius: 12rpx; font-size: 23rpx; color: var(--accent); }
.pg-btn.off { opacity: 0.4; }
.pg-num { font-size: 22rpx; color: var(--t2); }
.mask { position: fixed; left: 0; right: 0; top: 0; bottom: 0; background: rgba(61,52,40,0.45); display: flex; align-items: flex-end; z-index: 100; }
.detail { width: 100%; height: 86vh; background: var(--paper); border-radius: 28rpx 28rpx 0 0; padding: 30rpx; display: flex; flex-direction: column; }
.detail.short { height: auto; }
.sheet-head { display: flex; justify-content: space-between; align-items: center; font-size: 29rpx; font-weight: 700; color: var(--ink); margin-bottom: 16rpx; }
.detail-body { flex: none; height: 68vh; }
.doc-page { background: var(--paper); border: 1rpx solid var(--line); border-radius: 12rpx; padding: 36rpx 28rpx; }
.rv-br { height: 16rpx; }
.detail-text { font-size: 23rpx; color: var(--ink); line-height: 1.8; white-space: pre-wrap; }
.input { width: 100%; height: 74rpx; padding: 0 18rpx; margin: 10rpx 0; background: var(--bg); border: 1rpx solid var(--line); border-radius: 12rpx; font-size: 25rpx; }
.form-lbl { font-size: 23rpx; color: var(--t2); margin-top: 10rpx; }
.pick { display: block; padding: 16rpx 18rpx; background: var(--bg); border: 1rpx solid var(--line); border-radius: 12rpx; font-size: 24rpx; color: var(--ink); margin: 10rpx 0 20rpx; }
.save { width: 100%; height: 76rpx; line-height: 76rpx; background: var(--accent); color: var(--paper); border-radius: 14rpx; font-size: 26rpx; }
</style>

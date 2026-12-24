<script setup lang="ts">
import { useThemePage } from '../../utils/theme'
import { flattenHtml } from '../../utils/htmlParser'
import { computed, ref } from 'vue'
import { onPullDownRefresh, onShow } from '@dcloudio/uni-app'
import { api, type BuiltinMaterial, type Goal, type Material } from '../../utils/api'
import { getBaseUrl } from '../../utils/config'
import { getToken, getUser } from '../../utils/auth'
import { request } from '../../utils/request'
import { renderDocument } from '../../utils/markdown'
import AiLoading from '../../components/AiLoading.vue'
const { themeClass } = useThemePage()
const blocks = (s: string) => flattenHtml(s)

const user = getUser()
const tab = ref<'mine' | 'builtin'>('mine')
const loading = ref(false)
const materials = ref<Material[]>([])
const myKeyword = ref('')
const filteredMaterials = computed(() => {
  const kw = myKeyword.value.trim().toLowerCase()
  if (!kw) return materials.value
  return materials.value.filter((m) =>
    `${m.filename || ''} ${m.file_type || ''} ${m.category_name || ''}`.toLowerCase().includes(kw),
  )
})
const extractingId = ref<number | null>(null)
const builtins = ref<BuiltinMaterial[]>([])
const builtinsTotal = ref(0)
const builtinKeyword = ref('')
const builtinPage = ref(1)
const builtinPageSize = 20
const goals = ref<Goal[]>([])
const goalIndex = ref(0)
const uploading = ref(false)
const extracting = ref(false)
const detailVisible = ref(false)
const detailTitle = ref('')
const detailText = ref('')
// 提取成功提示：用页面内自绘弹层，不依赖 uni.showModal
const extractResult = ref('')
function closeExtractResult() { extractResult.value = '' }
function goLearnFromResult() {
  extractResult.value = ''
  uni.switchTab({ url: '/pages/learn/index' })
}

async function load() {
  loading.value = true
  try {
    const [m, g] = await Promise.all([
      api.materials().catch(() => []),
      api.goals().catch(() => []),
    ])
    materials.value = m
    goals.value = g
    if (tab.value === 'builtin' && user?.role === 'admin') await loadBuiltins()
  } finally {
    loading.value = false
  }
}

async function loadBuiltins() {
  try {
    const r = await api.builtins({
      keyword: builtinKeyword.value || undefined,
      page: builtinPage.value,
      page_size: builtinPageSize,
    })
    builtins.value = r?.items || []
    builtinsTotal.value = r?.total || 0
  } catch {
    builtins.value = []
    builtinsTotal.value = 0
  }
}

function switchTab(t: 'mine' | 'builtin') {
  tab.value = t
  if (t === 'builtin') {
    builtinPage.value = 1
    loadBuiltins()
  }
}

async function viewMine(m: Material) {
  detailTitle.value = m.filename
  detailText.value = '正在读取…'
  detailVisible.value = true
  try {
    const d = await api.materialDetail(m.id)
    detailText.value = renderDocument(d.content_text || '')
  } catch (e: any) {
    detailText.value = e?.message || '读取失败'
  }
}

async function viewBuiltin(b: BuiltinMaterial) {
  detailTitle.value = b.title
  detailText.value = '正在读取…'
  detailVisible.value = true
  try {
    const d = await api.builtinDetail(b.id)
    detailText.value = renderDocument(d.content_text || '')
  } catch (e: any) {
    detailText.value = e?.message || '读取失败'
  }
}

function chooseFile() {
  if (!goals.value.length) {
    uni.showToast({ title: '请先创建一个目标', icon: 'none' })
    return
  }
  uni.chooseMessageFile({
    count: 1,
    type: 'file',
    extension: ['pdf', 'docx', 'txt', 'md', 'markdown'],
    success: (res) => {
      const f = res.tempFiles[0]
      if (!f) return
      const lower = (f.name || '').toLowerCase()
      if (!/\.(pdf|docx|txt|md|markdown)$/.test(lower)) {
        uni.showToast({ title: '仅支持 PDF、Word、TXT、MD', icon: 'none' })
        return
      }
      if ((f.size || 0) > 20 * 1024 * 1024) {
        uni.showToast({ title: '单个文件不能超过 20MB', icon: 'none' })
        return
      }
      uploadFile(f as any)
    },
  })
}

function uploadFile(f: { name: string; path: string }) {
  uploading.value = true
  uni.uploadFile({
    url: getBaseUrl() + '/api/materials/upload',
    filePath: f.path,
    name: 'file',
    header: { Authorization: 'Bearer ' + getToken() },
    formData: { goal_id: String(goals.value[goalIndex.value].id) },
    success: (res) => {
      if (res.statusCode >= 200 && res.statusCode < 300) {
        uni.showToast({ title: '上传并解析成功', icon: 'success' })
        load()
      } else {
        let msg = '上传失败'
        try { msg = JSON.parse(res.data).detail || msg } catch { /* ignore */ }
        uni.showToast({ title: msg, icon: 'none' })
      }
    },
    fail: (err) => {
      uni.showToast({ title: err.errMsg || '上传失败', icon: 'none' })
    },
    complete: () => { uploading.value = false },
  })
}

async function extract() {
  const gid = goals.value[goalIndex.value]?.id
  if (!gid || extracting.value) return
  extracting.value = true
  try {
    const res = await api.extractKnowledge(gid)
    if (res.ok) {
      extractResult.value = `已提取 ${res.saved} 个知识点，可到「学习中心」查看。`
      load()
    } else {
      uni.showToast({ title: res.message || '提取失败', icon: 'none' })
    }
  } catch (e: any) {
    uni.showToast({ title: e?.message || '提取失败', icon: 'none' })
  } finally {
    extracting.value = false
  }
}

// 单个资料 AI 提取：只提这一份，不清掉目标下其它知识点
async function extractOne(m: Material) {
  if (extracting.value || extractingId.value !== null) return
  if (!m.parsed) {
    uni.showToast({ title: '这份资料还没有解析成功', icon: 'none' })
    return
  }
  const gid = m.goal_id || goals.value[goalIndex.value]?.id
  if (!gid) {
    uni.showToast({ title: '请先建一个目标', icon: 'none' })
    return
  }
  extractingId.value = m.id
  try {
    const res = await api.extractKnowledge(gid, m.id)
    if (res?.ok) {
      extractResult.value = `已从「${m.filename}」提取 ${res.saved} 个知识点，可到「学习中心」查看。`
      load()
    } else {
      uni.showToast({ title: res?.message || '提取失败', icon: 'none' })
    }
  } catch (e: any) {
    uni.showToast({ title: e?.message || '提取失败', icon: 'none' })
  } finally {
    extractingId.value = null
  }
}

async function remove(m: Material) {
  uni.showModal({
    title: '删除资料',
    content: '确定删除「' + m.filename + '」？',
    success: async (r) => {
      if (!r.confirm) return
      try {
        await request(`/api/materials/${m.id}`, 'DELETE')
        load()
      } catch (e: any) {
        uni.showToast({ title: e?.message || '删除失败', icon: 'none' })
      }
    },
  })
}

async function linkBuiltin(b: BuiltinMaterial) {
  const gid = goals.value[goalIndex.value]?.id
  if (!gid) {
    uni.showToast({ title: '请先建一个目标', icon: 'none' })
    return
  }
  try {
    await api.linkBuiltin(b.id, gid)
    uni.showToast({ title: '已关联到当前目标', icon: 'success' })
    load()
  } catch (e: any) {
    uni.showToast({ title: e?.message || '关联失败', icon: 'none' })
  }
}

onShow(load)
onPullDownRefresh(async () => {
  await load()
  uni.stopPullDownRefresh()
})
</script>

<template>
  <view class="page" :class="themeClass">
    <view class="tabs">
      <text class="tab" :class="{ active: tab === 'mine' }" @click="tab = 'mine'">我的资料（{{ materials.length }}）</text>
      <text v-if="user?.role === 'admin'" class="tab" :class="{ active: tab === 'builtin' }" @click="switchTab('builtin')">系统内置资料（{{ builtinsTotal }}）</text>
    </view>

    <view v-if="uploading" class="card"><AiLoading :detail="'正在解析资料并提取知识点'" /></view>
    <view v-else-if="extracting" class="card"><AiLoading :detail="'AI 正在从资料里提取知识点'" /></view>

    <template v-else-if="tab === 'mine'">
      <view class="card bar">
        <view class="bar-row">
          <text class="lbl">所属目标</text>
          <picker v-if="goals.length" mode="selector" :range="goals.map((g) => g.title)" :value="goalIndex" @change="(e:any) => goalIndex = Number(e.detail.value)">
            <text class="pick">{{ goals[goalIndex]?.title }} ▾</text>
          </picker>
          <text v-else class="lbl">暂无目标</text>
        </view>
        <view class="bar-btns">
          <button class="btn" @click="chooseFile">+ 上传资料</button>
          <button class="btn primary" @click="extract">AI 提取知识点</button>
        </view>
        <view class="builtin-tools">
          <input v-model="myKeyword" class="search" placeholder="输入文件名 / 类型 / 分类关键词查找" confirm-type="search" />
          <text v-if="myKeyword" class="btn small" @click="myKeyword = ''">清除</text>
        </view>
      </view>

      <view v-if="materials.length === 0" class="card empty">还没有资料。上传 PDF / Word / TXT / MD 后，就能提取知识点、生成计划。</view>
      <view v-else-if="filteredMaterials.length === 0" class="card empty">没有找到符合条件的资料，换个关键词试试。</view>
      <view v-for="m in filteredMaterials" :key="m.id" class="card item">
        <view class="item-top">
          <text class="fname">{{ m.filename }}</text>
          <text class="tag">{{ m.parsed ? '已解析' : '未解析' }}</text>
        </view>
        <view class="meta">{{ m.file_type?.toUpperCase() }} · {{ (m.text_length || 0).toLocaleString() }} 字 · {{ m.category_name || '未分类' }}</view>
        <view class="ops">
          <text class="link" @click="viewMine(m)">查看正文</text>
          <text v-if="m.parsed" class="link" @click="extractOne(m)">{{ extractingId === m.id ? 'AI 提取中…' : 'AI 提取' }}</text>
          <text class="link danger" @click="remove(m)">删除</text>
        </view>
      </view>
    </template>

    <template v-else>
      <view class="card bar">
        <view class="bar-row"><text class="lbl">关联到目标</text><picker v-if="goals.length" mode="selector" :range="goals.map((g) => g.title)" :value="goalIndex" @change="(e:any) => goalIndex = Number(e.detail.value)"><text class="pick">{{ goals[goalIndex]?.title }} ▾</text></picker></view>
        <view class="hint">系统内置资料只读，AI 回答时会检索；关联到目标后，生成计划和提取知识点也会一起参考。</view>
        <view class="builtin-tools">
          <input v-model="builtinKeyword" class="search" placeholder="搜索标题、文件名或说明" confirm-type="search" @confirm="builtinPage = 1; loadBuiltins()" />
          <text class="btn small" @click="builtinPage = 1; loadBuiltins()">搜索</text>
        </view>
      </view>
      <view v-for="b in builtins" :key="b.id" class="card item">
        <view class="item-top"><text class="fname">{{ b.title }}</text><text class="tag">{{ b.file_type?.toUpperCase() }}</text></view>
        <view v-if="b.description" class="desc">{{ b.description }}</view>
        <view class="ops">
          <text class="link" @click="viewBuiltin(b)">查看正文</text>
          <text class="link" @click="linkBuiltin(b)">关联到目标</text>
        </view>
      </view>
      <view class="card pager">
        <text class="page-info">共 {{ builtinsTotal }} 份 · 第 {{ builtinPage }} / {{ Math.max(1, Math.ceil(builtinsTotal / builtinPageSize)) }} 页</text>
        <view class="page-btns">
          <text class="btn small" :class="{ off: builtinPage <= 1 }" @click="builtinPage > 1 && (builtinPage--, loadBuiltins())">上一页</text>
          <text class="btn small" :class="{ off: builtinPage * builtinPageSize >= builtinsTotal }" @click="builtinPage * builtinPageSize < builtinsTotal && (builtinPage++, loadBuiltins())">下一页</text>
        </view>
      </view>
    </template>

    <view v-if="detailVisible" class="mask" @click="detailVisible = false">
      <view class="detail" @click.stop>
        <view class="detail-head"><text class="detail-title">{{ detailTitle }}</text><text class="close" @click="detailVisible = false">关闭</text></view>
        <scroll-view scroll-y class="detail-body">
          <view class="doc-page"><view ><view v-for="(b, bi) in blocks(detailText)" :key="bi" :style="b.style"><template v-for="(p, pi) in b.parts" :key="pi"><text v-if="p.tag === 'text'" :style="p.style">{{ p.text }}</text><view v-else class="rv-br"></view></template></view></view></view>
        </scroll-view>
      </view>
    </view>

    <!-- 提取成功弹层 -->
    <view v-if="extractResult" class="mask center" @click="closeExtractResult">
      <view class="result-card" @click.stop>
        <text class="result-title">提取成功</text>
        <text class="result-text">{{ extractResult }}</text>
        <view class="result-btns">
          <button class="btn" @click="closeExtractResult">留在这里</button>
          <button class="btn primary" @click="goLearnFromResult">去学习中心</button>
        </view>
      </view>
    </view>
  </view>
</template>

<style scoped>
.page { min-height: 100vh; padding: 20rpx 24rpx 60rpx; }
.tabs { display: flex; gap: 40rpx; padding: 12rpx 8rpx 20rpx; }
.tab { font-size: 28rpx; color: var(--t3); }
.tab.active { color: var(--accent); font-weight: 700; }
.card { background: var(--paper); border: 1rpx solid var(--line); border-radius: 22rpx; padding: 24rpx; margin-bottom: 18rpx; }
.bar-row { display: flex; justify-content: space-between; align-items: center; font-size: 24rpx; color: var(--t2); }
.lbl { color: var(--t2); }
.pick { color: var(--accent); }
.bar-btns { display: flex; gap: 14rpx; margin-top: 20rpx; }
.btn { flex: 1; height: 72rpx; line-height: 72rpx; background: var(--accent-soft); color: var(--accent); border-radius: 14rpx; font-size: 25rpx; }
.btn.primary { background: var(--accent); color: var(--paper); }
.btn.small { flex: none; padding: 0 20rpx; height: 56rpx; line-height: 56rpx; font-size: 22rpx; }
.btn.off { opacity: 0.45; }
.builtin-tools { display: flex; align-items: center; gap: 14rpx; margin-top: 18rpx; }
.search { flex: 1; height: 56rpx; padding: 0 18rpx; background: var(--paper-sink); border: 1rpx solid var(--line); border-radius: 12rpx; font-size: 22rpx; color: var(--ink); }
.pager { display: flex; align-items: center; justify-content: space-between; gap: 12rpx; }
.page-info { font-size: 21rpx; color: var(--t3); }
.page-btns { display: flex; gap: 12rpx; }
.hint { margin-top: 14rpx; font-size: 21rpx; color: var(--t3); line-height: 1.6; }
.empty { font-size: 24rpx; color: var(--t3); line-height: 1.6; }
.item-top { display: flex; justify-content: space-between; gap: 12rpx; align-items: center; }
.fname { flex: 1; font-size: 27rpx; font-weight: 600; color: var(--ink); word-break: break-all; }
.tag { font-size: 20rpx; color: var(--dot-done); background: var(--done-wash); padding: 4rpx 12rpx; border-radius: 8rpx; }
.meta { margin-top: 8rpx; font-size: 21rpx; color: var(--t3); }
.desc { margin-top: 10rpx; font-size: 22rpx; color: var(--t2); line-height: 1.6; }
.ops { display: flex; gap: 28rpx; margin-top: 14rpx; padding-top: 12rpx; border-top: 1rpx solid var(--line-faint); }
.link { font-size: 23rpx; color: var(--accent); }
.link.danger { color: var(--danger); }
.mask { position: fixed; left: 0; right: 0; top: 0; bottom: 0; background: rgba(61,52,40,0.45); z-index: 100; display: flex; align-items: flex-end; }
.detail { width: 100%; height: 88vh; background: var(--paper); border-radius: 28rpx 28rpx 0 0; padding: 30rpx 28rpx; display: flex; flex-direction: column; }
.detail-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 18rpx; }
.detail-title { flex: 1; font-size: 29rpx; font-weight: 700; color: var(--ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.close { font-size: 24rpx; color: var(--accent); }
.detail-body { flex: none; height: 68vh; padding: 4rpx 12rpx; }
.doc-page { background: var(--paper); border: 1rpx solid var(--line); border-radius: 12rpx; padding: 44rpx 36rpx 56rpx; box-shadow: 0 12rpx 26rpx -22rpx rgba(61,52,40,0.45); }
.mask.center { align-items: center; justify-content: center; padding: 0 60rpx; }
.result-card { width: 100%; background: var(--paper); border-radius: 24rpx; padding: 44rpx 36rpx 34rpx; }
.result-title { display: block; font-size: 34rpx; font-weight: 700; color: var(--ink); text-align: center; margin-bottom: 20rpx; }
.result-text { display: block; font-size: 26rpx; color: var(--t2); line-height: 1.7; text-align: center; }
.result-btns { display: flex; gap: 18rpx; margin-top: 34rpx; }
.result-btns .btn { height: 78rpx; line-height: 78rpx; font-size: 27rpx; }
</style>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { adminApi } from '../api'
import type { AICallLogOut, AILogStats } from '../api/types'
import { useAuthStore } from '../stores/auth'

const loading = ref(true)
const rows = ref<AICallLogOut[]>([])
const stats = ref<AILogStats | null>(null)
const businessType = ref('')
const statusFilter = ref('')
const limit = ref(200)
const rangeDays = ref(7)
const auth = useAuthStore()

const detailVisible = ref(false)
const detailRow = ref<AICallLogOut | null>(null)

async function load() {
  loading.value = true
  try {
    const params: Record<string, string | number> = { limit: limit.value }
    if (businessType.value) params.business_type = businessType.value
    if (statusFilter.value) params.status = statusFilter.value
    rows.value = await adminApi.listLogs(params)
    stats.value = await adminApi.logStats()
  } catch {
    rows.value = []
  } finally {
    loading.value = false
  }
}

function openDetail(row: AICallLogOut) {
  detailRow.value = row
  detailVisible.value = true
}

async function remove(row: AICallLogOut) {
  try {
    await ElMessageBox.confirm(`删除这条 AI 调用日志（编号 ${row.id}）？`, '确认删除', {
      confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning',
    })
  } catch {
    return
  }
  try {
    await adminApi.deleteLog(row.id)
    ElMessage.success('已删除')
    await load()
  } catch {
    /* 拦截器已提示 */
  }
}

function typeLabel(t: string) {
  return { knowledge_extract: '知识点提取', plan_generate: '计划生成', review: '阶段复盘', model_test: '连接测试' }[t] ?? t
}

function modeLabel(row: AICallLogOut) {
  return row.mode === 'mock' ? '演示模式' : '真实调用'
}
function modeTip(row: AICallLogOut) {
  return row.mode === 'mock'
    ? '演示模式：没有调用真实大模型，由内置示例数据生成，用于没配 API Key 时体验流程；Token 数为按字数估算。'
    : '真实调用：实际请求了所配置的大模型接口，Token 数取自接口返回的 usage 字段。'
}

function fmtTokens(n: number | null | undefined): string {
  const v = n ?? 0
  if (v >= 1e8) return (v / 1e8).toFixed(1) + ' 亿'
  if (v >= 1e4) return (v / 1e4).toFixed(1) + ' 万'
  return String(v)
}

/** 历史日志里提示词可能存了字面 \n 转义，展示时还原成真实换行 */
function showText(s: string | null | undefined): string {
  return (s ?? '').replace(/\\r/g, '').replace(/\\n/g, '\n').replace(/\\t/g, '\t')
}

async function copyText(s: string | null | undefined) {
  try {
    await navigator.clipboard.writeText(showText(s))
    ElMessage.success('已复制到剪贴板')
  } catch {
    ElMessage.warning('复制失败，请手动选中文字复制')
  }
}

function localDate(d: Date): string {
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${d.getFullYear()}-${m}-${day}`
}

function fillDays(n: number): { date: string; tokens: number; calls: number }[] {
  const map = new Map((stats.value?.daily ?? []).map(d => [d.date, d]))
  const out: { date: string; tokens: number; calls: number }[] = []
  const today = new Date()
  for (let i = n - 1; i >= 0; i--) {
    const d = new Date(today)
    d.setDate(d.getDate() - i)
    const key = localDate(d)
    out.push(map.get(key) ?? { date: key, tokens: 0, calls: 0 })
  }
  return out
}

const trend = computed(() => fillDays(rangeDays.value))
const trendMax = computed(() => Math.max(1, ...trend.value.map(d => d.tokens)))
const trendPoints = computed(() => {
  const n = trend.value.length
  return trend.value.map((d, i) => {
    const x = 46 + (n > 1 ? (i * 584) / (n - 1) : 292)
    // 上下留足空间，曲线起伏更明显，不会贴成一条扁线
    const y = 336 - (d.tokens / trendMax.value) * 306
    return { x, y, ...d }
  })
})
/** X 轴日期标签：每天都标出来；点太多时抽稀，但首尾一定保留 */
const trendLabels = computed(() => {
  const pts = trendPoints.value
  const n = pts.length
  const step = n <= 8 ? 1 : n <= 16 ? 2 : 4
  return pts.filter((_, i) => i % step === 0 || i === n - 1)
})
/** 平滑曲线：相邻点之间用水平中点做贝塞尔控制点，贴近 ZCode 那种圆润走势 */
function smoothPath(pts: { x: number; y: number }[]): string {
  if (!pts.length) return ''
  if (pts.length === 1) return `M ${pts[0].x.toFixed(1)},${pts[0].y.toFixed(1)}`
  let d = `M ${pts[0].x.toFixed(1)},${pts[0].y.toFixed(1)}`
  for (let i = 1; i < pts.length; i++) {
    const a = pts[i - 1]
    const b = pts[i]
    const cx = (a.x + b.x) / 2
    d += ` C ${cx.toFixed(1)},${a.y.toFixed(1)} ${cx.toFixed(1)},${b.y.toFixed(1)} ${b.x.toFixed(1)},${b.y.toFixed(1)}`
  }
  return d
}
const trendLine = computed(() => smoothPath(trendPoints.value))
const trendArea = computed(() => {
  const pts = trendPoints.value
  if (!pts.length) return ''
  return `${smoothPath(pts)} L ${pts[pts.length - 1].x.toFixed(1)},336 L ${pts[0].x.toFixed(1)},336 Z`
})
const modelColors = ['#185FA5', '#0F6E56', '#BA7517', '#7048A8', '#B4485C', '#3A7D8C']
/** 有 token 用量的模型才进图例，按用量降序（后端已排序，这里兜底） */
const usedModels = computed(() =>
  (stats.value?.by_model ?? [])
    .filter(m => m.tokens > 0)
    .sort((a, b) => b.tokens - a.tokens),
)
const modelLegend = computed(() => usedModels.value.slice(0, 5))

/** 模型 → 固定颜色：图例、趋势提示、饼图都用同一套，避免同一模型三种颜色 */
function modelColor(name: string): string {
  const list = stats.value?.by_model ?? []
  const i = list.findIndex(m => m.model === name)
  return modelColors[(i < 0 ? 0 : i) % modelColors.length]
}

// ---- 趋势图悬停：鼠标移到哪天，就浮出当天每个模型各花了多少 token ----
const hoverIndex = ref(-1)
const hoverDay = computed(() => (hoverIndex.value >= 0 ? trend.value[hoverIndex.value] : null))
const hoverModels = computed(() => {
  const date = hoverDay.value?.date
  if (!date) return []
  const list = (stats.value?.daily_by_model ?? []).find(d => d.date === date)?.models ?? []
  // 有 token 的排前面，0 token 的（服务商没回 usage）垫底但不丢
  return [...list].sort((a, b) => b.tokens - a.tokens)
})
/** 提示框横向位置：跟着悬停那天的点走，并夹在容器内，避免贴边被裁掉 */
const tipStyle = computed(() => {
  const n = trend.value.length
  if (hoverIndex.value < 0 || n === 0) return { left: '50%', transform: 'translateX(-50%)' }
  const x = 46 + (n > 1 ? (hoverIndex.value * 584) / (n - 1) : 292)
  const pct = (x / 640) * 100
  // 靠左贴边：左对齐；靠右贴边：右对齐；中间：居中
  if (pct < 22) return { left: '0', transform: 'none' }
  if (pct > 78) return { right: '0', left: 'auto', transform: 'none' }
  return { left: `${pct}%`, transform: 'translateX(-50%)' }
})

/** 提示框里这天的摘要：token 为 0 但确实有调用时，如实说明是「未记录用量」而不是「没有记录」 */
const hoverSummary = computed(() => {
  const d = hoverDay.value
  if (!d) return ''
  const head = `${d.date} · ${fmtTokens(d.tokens)} tokens / ${d.calls} 次`
  if (d.tokens === 0 && d.calls > 0) return `${head}（服务商未返回用量）`
  return head
})

function onTrendMove(ev: MouseEvent) {
  const svg = ev.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  const n = trend.value.length
  if (n === 0 || rect.width === 0) {
    hoverIndex.value = -1
    return
  }
  // 鼠标像素 → viewBox 坐标（viewBox 宽 640，折线画在 46~630 之间）
  const x = ((ev.clientX - rect.left) / rect.width) * 640
  const idx = n > 1 ? Math.round(((x - 46) / 584) * (n - 1)) : 0
  hoverIndex.value = Math.min(n - 1, Math.max(0, idx))
}
function onTrendLeave() {
  hoverIndex.value = -1
}

// ---- 模型用量环形图：按模型 token 占比画 SVG 圆弧 ----
const DONUT_C = 2 * Math.PI * 60
const donut = computed(() => {
  // 口径：分母 = 全部模型的 token 合计；前 6 名以外的合并成「其他」，
  // 保证所有扇区加起来正好 100%，不会因为截断丢掉份额。
  const list = usedModels.value
  const total = list.reduce((s, m) => s + m.tokens, 0)
  if (total <= 0) return []
  const head = list.slice(0, 6)
  const rest = list.slice(6)
  const rows = [...head]
  if (rest.length) {
    rows.push({
      model: `其他 ${rest.length} 个模型`,
      tokens: rest.reduce((s, m) => s + m.tokens, 0),
      calls: rest.reduce((s, m) => s + m.calls, 0),
    })
  }
  let acc = 0
  return rows.map((m, i) => {
    const frac = m.tokens / total
    const seg = {
      ...m,
      color: m.model.startsWith('其他') ? '#9AA5B1' : modelColors[i % modelColors.length],
      frac,
      start: acc,
      pct: Math.round(frac * 1000) / 10,
    }
    acc += frac
    return seg
  })
})

onMounted(load)
</script>

<template>
  <div v-loading="loading">
    <div class="sp-page-head">
      <div>
        <h1 class="sp-page-title">AI 调用日志</h1>
        <p class="sp-page-desc">
          {{ auth.isAdmin ? '全站' : '你自己的' }}每一次 AI 调用：使用类型、状态、模型、提示词原文、返回原文、耗时与失败原因；上方为用量统计。
        </p>
      </div>
      <div class="head-actions">
        <el-select v-model="businessType" placeholder="全部类型" clearable style="width: 150px" @change="load">
          <el-option label="知识点提取" value="knowledge_extract" />
          <el-option label="计划生成" value="plan_generate" />
          <el-option label="阶段复盘" value="review" />
          <el-option label="连接测试" value="model_test" />
        </el-select>
        <el-select v-model="statusFilter" placeholder="全部状态" clearable style="width: 120px" @change="load">
          <el-option label="成功" value="success" />
          <el-option label="失败" value="failed" />
        </el-select>
      </div>
    </div>

    <div class="stat-row">
      <div class="sp-card stat-card">
        <div class="stat-num">{{ stats?.total ?? 0 }}</div>
        <div class="sp-muted">总调用</div>
      </div>
      <div class="sp-card stat-card">
        <div class="stat-num" style="color: var(--dot-done)">{{ stats?.success ?? 0 }}</div>
        <div class="sp-muted">成功</div>
      </div>
      <div class="sp-card stat-card">
        <div class="stat-num" style="color: var(--dot-todo)">{{ stats?.failed ?? 0 }}</div>
        <div class="sp-muted">失败</div>
      </div>
      <div class="sp-card stat-card">
        <div class="stat-num">{{ stats?.avg_duration_ms ?? 0 }}<span class="stat-unit">ms</span></div>
        <div class="sp-muted">平均耗时</div>
      </div>
    </div>

    <!-- 用量统计（参照 ZCode 用量页） -->
    <div class="sp-card usage-card">
      <div class="usage-head">
        <span class="usage-title">使用统计</span>
        <el-tag size="small" effect="plain">应用用量</el-tag>
      </div>

      <div class="usage-metrics">
        <div class="metric">
          <div class="metric-num">{{ fmtTokens(stats?.total_tokens) }}</div>
          <div class="sp-muted">累计 Token 数</div>
        </div>
        <div class="metric">
          <div class="metric-num">{{ fmtTokens(stats?.peak_day_tokens) }}</div>
          <div class="sp-muted">峰值 Token 数（单日）</div>
        </div>
        <div class="metric">
          <div class="metric-num">{{ stats?.success_rate ?? 0 }}<span class="stat-unit">%</span></div>
          <div class="sp-muted">调用成功率</div>
        </div>
        <div class="metric">
          <div class="metric-num">{{ stats?.current_streak_days ?? 0 }}<span class="stat-unit">天</span></div>
          <div class="sp-muted">当前连续天数</div>
        </div>
        <div class="metric">
          <div class="metric-num">{{ stats?.longest_streak_days ?? 0 }}<span class="stat-unit">天</span></div>
          <div class="sp-muted">最长连续天数</div>
        </div>
      </div>

      <div class="usage-sub usage-range">
        <span>时间范围</span>
        <span class="range-btns">
          <el-button size="small" :type="rangeDays === 7 ? 'primary' : 'default'" @click="rangeDays = 7">近 7 日</el-button>
          <el-button size="small" :type="rangeDays === 30 ? 'primary' : 'default'" @click="rangeDays = 30">近 30 日</el-button>
        </span>
      </div>

      <div class="usage-sub">每日 Token 趋势图</div>
      <div class="legend">
        <span v-for="(m, i) in modelLegend" :key="m.model" class="legend-item">
          <i class="legend-dot" :style="{ background: modelColors[i % modelColors.length] }" />
          {{ m.model }}（{{ fmtTokens(m.tokens) }} tokens / {{ m.calls }} 次）
        </span>
        <span v-if="!modelLegend.length" class="sp-muted">暂无调用数据</span>
      </div>
      <div class="trend-wrap">
        <svg class="trend-svg" viewBox="0 0 640 380" preserveAspectRatio="none" @mousemove="onTrendMove" @mouseleave="onTrendLeave">
          <defs>
            <linearGradient id="trendFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#185FA5" stop-opacity="0.28" />
              <stop offset="100%" stop-color="#185FA5" stop-opacity="0.02" />
            </linearGradient>
          </defs>
          <line x1="46" y1="40" x2="630" y2="40" class="grid-line" />
          <line x1="46" y1="185" x2="630" y2="185" class="grid-line" />
          <line x1="46" y1="330" x2="630" y2="330" class="grid-line" />
          <path :d="trendArea" class="trend-area" />
          <path :d="trendLine" class="trend-line" fill="none" />
          <line
            v-if="hoverDay && trendPoints[hoverIndex]"
            :x1="trendPoints[hoverIndex].x" y1="30"
            :x2="trendPoints[hoverIndex].x" y2="336"
            class="hover-line"
          />
          <circle
            v-for="(p, i) in trendPoints" :key="p.date"
            :cx="p.x" :cy="p.y" :r="i === hoverIndex ? 5.5 : 3"
            class="trend-dot"
          />
          <text
            v-for="(p, i) in trendLabels"
            :key="'d' + p.date"
            :x="p.x"
            y="368"
            :text-anchor="i === 0 ? 'start' : i === trendLabels.length - 1 ? 'end' : 'middle'"
            class="axis-text"
          >{{ p.date.slice(5) }}</text>
        </svg>
        <div v-if="hoverDay" class="trend-tip" :style="tipStyle">
          <div class="trend-tip-date">{{ hoverSummary }}</div>
          <div v-for="m in hoverModels" :key="m.model" class="trend-tip-row">
            <i class="legend-dot" :style="{ background: modelColor(m.model) }" />
            <span class="trend-tip-name">{{ m.model }}</span>
            <span class="trend-tip-val">{{ fmtTokens(m.tokens) }} · {{ m.calls }} 次</span>
          </div>
          <div v-if="!hoverModels.length" class="trend-tip-empty">当天没有调用记录</div>
        </div>
      </div>

      <div class="usage-sub">模型用量</div>
      <div class="donut-row">
        <svg class="donut-svg" viewBox="0 0 160 160">
          <circle cx="80" cy="80" r="60" class="donut-bg" />
          <g transform="rotate(-90 80 80)">
                                <circle
                                  v-for="d in donut" :key="d.model"
              cx="80" cy="80" r="60" class="donut-seg"
                                  :stroke="d.color"
                                  :stroke-dasharray="`${Math.max(d.frac * DONUT_C - 2, 0.5)} ${DONUT_C}`"
                                  :stroke-dashoffset="-d.start * DONUT_C"
                                />
          </g>
          <text x="80" y="78" text-anchor="middle" class="donut-center-num">{{ fmtTokens(stats?.total_tokens) }}</text>
          <text x="80" y="96" text-anchor="middle" class="donut-center-label">tokens</text>
        </svg>
        <div class="donut-legend">
          <div v-for="d in donut" :key="d.model" class="donut-legend-row">
            <i class="legend-dot" :style="{ background: d.color }" />
            <span class="donut-legend-name">{{ d.model }}</span>
            <span class="donut-legend-pct">{{ d.pct }}%</span>
            <span class="sp-muted donut-legend-val">{{ fmtTokens(d.tokens) }} tokens · {{ d.calls }} 次</span>
          </div>
          <div v-if="!donut.length" class="sp-muted">暂无调用数据</div>
        </div>
      </div>
    </div>

    <div class="sp-card">
      <el-table :data="rows" size="default" stripe style="width: 100%">
        <el-table-column prop="id" width="80">
          <template #header>
            <el-tooltip placement="top" content="数据库自增编号：每发生一次 AI 调用自动加 1，全局唯一、不重复，不是随机数；删除日志后编号不回收。">
              <span class="th-help">编号</span>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column prop="business_type" label="使用类型" width="130">
          <template #default="{ row }">{{ typeLabel(row.business_type) }}</template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="row.status === 'success' ? 'success' : 'danger'" effect="plain" size="small">
              {{ row.status === 'success' ? '成功' : '失败' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="model_name" label="模型" min-width="140" show-overflow-tooltip>
          <template #default="{ row }">{{ row.model_name || '—' }}</template>
        </el-table-column>
        <el-table-column prop="mode" label="模式" width="110">
          <template #default="{ row }">
            <el-tooltip placement="top" :content="modeTip(row)">
              <el-tag :type="row.mode === 'mock' ? 'warning' : 'success'" effect="plain" size="small">
                {{ modeLabel(row) }}
              </el-tag>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column label="Token 用量" width="120" align="center">
          <template #default="{ row }">
            <el-tooltip placement="top" :content="`输入 ${row.prompt_tokens ?? 0} / 输出 ${row.completion_tokens ?? 0}${row.mode === 'mock' ? '（演示模式为估算）' : ''}`">
              <span>{{ fmtTokens(row.total_tokens) }}</span>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column prop="duration_ms" label="耗时" width="90" align="center">
          <template #default="{ row }">{{ row.duration_ms ?? 0 }} ms</template>
        </el-table-column>
        <el-table-column label="失败原因" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.error" class="err-text">{{ row.error }}</span>
            <span v-else class="sp-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" label="调用时间" width="170">
          <template #default="{ row }">{{ row.created_at?.replace('T', ' ').slice(0, 19) }}</template>
        </el-table-column>
        <el-table-column label="操作" :width="auth.isAdmin ? 140 : 80" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openDetail(row)">详情</el-button>
            <el-button v-if="auth.isAdmin" link type="danger" size="small" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!loading && rows.length === 0" description="还没有 AI 调用记录" />
    </div>

    <el-dialog v-model="detailVisible" title="AI 调用详情" width="820px">
      <template v-if="detailRow">
        <div class="log-meta">
          <span>使用类型：<b>{{ typeLabel(detailRow.business_type) }}</b></span>
          <span>状态：<b>{{ detailRow.status === 'success' ? '成功' : '失败' }}</b></span>
          <span>模型：<b>{{ detailRow.model_name || '—' }}</b></span>
          <span>模式：<b>{{ modeLabel(detailRow) }}</b></span>
          <span>耗时：<b>{{ detailRow.duration_ms ?? 0 }} ms</b></span>
        </div>
        <div class="log-meta">
          <span>输入 Token：<b>{{ detailRow.prompt_tokens ?? '—' }}</b></span>
          <span>输出 Token：<b>{{ detailRow.completion_tokens ?? '—' }}</b></span>
          <span>合计 Token：<b>{{ detailRow.total_tokens ?? '—' }}</b></span>
          <span v-if="detailRow.mode === 'mock'" class="sp-muted">（演示模式为按字数估算）</span>
        </div>
        <div class="log-block">
          <div class="log-label">
            <span>提示词原文</span>
            <el-button link type="primary" size="small" @click="copyText(detailRow.prompt)">复制</el-button>
          </div>
          <pre class="log-body">{{ showText(detailRow.prompt) || '（无）' }}</pre>
        </div>
        <div class="log-block">
          <div class="log-label">
            <span>模型返回原文</span>
            <el-button link type="primary" size="small" @click="copyText(detailRow.response)">复制</el-button>
          </div>
          <pre class="log-body">{{ showText(detailRow.response) || '（无）' }}</pre>
        </div>
        <div v-if="detailRow.error" class="log-block">
          <div class="log-label"><span>失败原因</span></div>
          <pre class="log-body error-body">{{ detailRow.error }}</pre>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.head-actions { display: flex; gap: var(--s2); align-items: center; flex-wrap: wrap; }
.stat-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: var(--s4); margin-bottom: var(--s4); }
.stat-card { text-align: center; padding: var(--s4); }
.stat-num { font-size: 28px; font-family: var(--font-sans); color: var(--ink); }
.stat-unit { font-size: 14px; color: var(--t2); margin-left: 2px; }
.usage-card { margin-bottom: var(--s4); padding: var(--s4) var(--s5); }
.usage-head { display: flex; align-items: center; gap: var(--s3); margin-bottom: var(--s4); }
.usage-title { font-family: var(--font-serif); font-size: 20px; font-weight: 700; color: var(--ink); }
.usage-metrics {
  display: grid; grid-template-columns: repeat(5, 1fr); gap: var(--s3);
  background: var(--paper-soft); border: 1px solid var(--line); border-radius: var(--r-row);
  padding: var(--s4) var(--s3); text-align: center;
}
.metric + .metric { border-left: 1px solid var(--line); }
.metric-num { font-size: 22px; font-weight: 600; color: var(--ink); }
.usage-note { font-size: 12px; margin: var(--s2) 0 0; }
.usage-sub { font-family: var(--font-serif); font-weight: 600; font-size: 14px; margin: var(--s4) 0 var(--s2); display: flex; align-items: center; gap: var(--s3); }
.usage-hint { font-family: var(--font-sans); font-weight: 400; font-size: 12px; }
.usage-range { justify-content: space-between; }
.range-btns { display: flex; gap: var(--s1); }
.legend { display: flex; flex-wrap: wrap; gap: var(--s4); font-size: 12px; color: var(--t2); margin-bottom: var(--s2); }
.legend-item { display: inline-flex; align-items: center; gap: 6px; }
.legend-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex: none; }
.trend-wrap { position: relative; }
.trend-svg { width: 100%; height: 440px; display: block; cursor: crosshair; }
.grid-line { stroke: var(--line); stroke-dasharray: 3 3; stroke-width: 1; }
.axis-text { font-size: 10px; fill: var(--t2); }
.trend-area { fill: url(#trendFill); stroke: none; }
.trend-line { fill: none; stroke: #185fa5; stroke-width: 2.5; stroke-linecap: round; stroke-linejoin: round; }
.trend-dot { fill: var(--accent); stroke: var(--paper); stroke-width: 1.5; transition: r 0.1s; }
.hover-line { stroke: #185fa5; stroke-width: 1; stroke-dasharray: 3 3; opacity: 0.5; }
.trend-tip {
  position: absolute; top: 4px; max-width: calc(100% - 8px);
  background: var(--paper); border: 1px solid var(--line); border-radius: var(--r-row);
  box-shadow: 0 4px 14px rgba(20, 30, 40, 0.12);
  padding: 8px 12px; font-size: 12px; min-width: 180px; pointer-events: none; z-index: 3;
  box-sizing: border-box;
}
.trend-tip-date { font-weight: 600; color: var(--ink); margin-bottom: 4px; }
.trend-tip-row { display: flex; align-items: center; gap: 6px; line-height: 20px; white-space: nowrap; }
.trend-tip-name { color: var(--ink); min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.trend-tip-val { margin-left: auto; color: var(--t2); flex: none; font-variant-numeric: tabular-nums; }
.trend-tip-empty { color: var(--t2); }
.donut-row { display: flex; align-items: center; gap: var(--s5); flex-wrap: wrap; padding: var(--s3) 0 var(--s2); }
.donut-svg { width: 180px; height: 180px; flex: none; }
.donut-bg { fill: none; stroke: var(--paper-soft); stroke-width: 22; }
.donut-seg { fill: none; stroke-width: 22; transition: opacity 0.15s; }
.donut-seg:hover { opacity: 0.8; }
.donut-center-num { font-size: 17px; font-weight: 700; fill: var(--ink); }
.donut-center-label { font-size: 10px; fill: var(--t2); }
.donut-legend { flex: 1; min-width: 280px; display: flex; flex-direction: column; }
.donut-legend-row { display: flex; align-items: center; gap: 8px; padding: 6px 0; border-bottom: 1px dashed var(--line); font-size: 13px; }
.donut-legend-row:last-child { border-bottom: none; }
.donut-legend-name { color: var(--ink); }
.donut-legend-pct { margin-left: auto; font-weight: 600; color: var(--ink); }
.donut-legend-val { font-size: 12px; min-width: 130px; text-align: right; }
.donut-legend-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.donut-legend-pct { min-width: 52px; text-align: right; font-variant-numeric: tabular-nums; }
.th-help { border-bottom: 1px dashed var(--t2); cursor: help; }
.log-meta { display: flex; flex-wrap: wrap; gap: var(--s4); font-size: 13px; color: var(--t2); margin-bottom: var(--s3); }
.log-meta b { color: var(--ink); }
.log-block { margin-bottom: var(--s4); }
.log-label { font-family: var(--font-serif); font-weight: 600; font-size: 14px; margin-bottom: var(--s2); display: flex; align-items: center; justify-content: space-between; }
.log-body {
  background: var(--paper-soft); border: 1px solid var(--line); border-radius: var(--r-row);
  padding: var(--s3); font-family: var(--font-sans); font-size: 12px; line-height: 1.7;
  white-space: pre-wrap; word-break: break-word; color: var(--ink); margin: 0;
  max-height: 420px; overflow-y: auto;
}
.error-body { color: var(--dot-todo); }
.err-text { color: var(--dot-todo); font-size: 12px; }
@media (max-width: 900px) {
  .stat-row { grid-template-columns: repeat(2, 1fr); }
  .usage-metrics { grid-template-columns: repeat(2, 1fr); }
  .metric + .metric { border-left: none; }
}
</style>

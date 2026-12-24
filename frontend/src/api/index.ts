import http, { TOKEN_KEY, USER_KEY } from './client'
import type {
  AICallLogOut,
  AILogStats,
  AIModelConfigIn,
  AIModelTestPayload,
  AIModelConfigOut,
  AdminOverviewOut,
  AdminUserOut,
  BuiltinMaterialDetailOut,
  BuiltinMaterialOut,
  BuiltinMaterialUserOut,
  ChatMessageOut,
  ChatSessionOut,
  CheckinDetailOut,
  CheckinOut,
  DeletePreviewOut,
  DiskScanResult,
  DirectionIn,
  DirectionOut,
  ExtractOut,
  GoalOut,
  GoalStatus,
  KnowledgePointOut,
  LearnExplainOut,
  LearnProgressOut,
  LearnSummaryOut,
  LocalScanResult,
  MaterialCategoryIn,
  MaterialCategoryOut,
  MaterialDetailOut,
  MaterialOut,
  PlanGenerateOut,
  PlanOut,
  PromptTemplateIn,
  StudySummaryOut,
  TimerOut,
  PromptTemplateOut,
  ReviewGenerateOut,
  ReviewOut,
  StartEnginePayload,
  StartEngineResult,
  StatsOut,
  TaskOut,
  TaskStatus,
  TokenOut,
  UserModelConfigIn,
  UserModelConfigOut,
  UserModelTestPayload,
  UserModelTestResult,
  EffectiveModel,
  VendorPreset,
  UserOut,
} from './types'

// ---------- 认证 ----------
export const authApi = {
  register: (username: string, password: string) =>
    http.post<UserOut>('/api/auth/register', { username, password }).then((r) => r.data),
  login: (username: string, password: string) =>
    http.post<TokenOut>('/api/auth/login', { username, password }).then((r) => r.data),
  me: () => http.get<UserOut>('/api/auth/me').then((r) => r.data),
}

// ---------- 目标 ----------
export interface GoalPayload {
  title?: string
  description?: string | null
  acceptance?: string | null
  start_date?: string | null
  end_date?: string | null
  daily_minutes?: number
  direction_id?: number | null
  direction_name?: string | null
  weekdays?: string | null
  status?: GoalStatus
}

export const goalApi = {
  list: (params?: { status?: GoalStatus; scope?: string }) =>
    http.get<GoalOut[]>('/api/goals', { params }).then((r) => r.data),
  create: (payload: GoalPayload) =>
    http.post<GoalOut>('/api/goals', payload).then((r) => r.data),
  get: (id: number) => http.get<GoalOut>(`/api/goals/${id}`).then((r) => r.data),
  update: (id: number, payload: GoalPayload) =>
    http.put<GoalOut>(`/api/goals/${id}`, payload).then((r) => r.data),
  previewDelete: (id: number) =>
    http
      .delete<DeletePreviewOut>(`/api/goals/${id}`, { params: { preview: true } })
      .then((r) => r.data),
  remove: (id: number) =>
    http
      .delete<DeletePreviewOut>(`/api/goals/${id}`, { params: { preview: false } })
      .then((r) => r.data),
}

// ---------- 字典下拉（公开只读，仅启用项） ----------
export const dictApi = {
  directions: () =>
    http.get<DirectionOut[]>('/api/dicts/directions').then((r) => r.data),
  categories: () =>
    http.get<MaterialCategoryOut[]>('/api/dicts/material-categories').then((r) => r.data),
}

// ---------- 资料 ----------
export const materialApi = {
  upload: (goalId: number, file: File, categoryId?: number | null) => {
    const fd = new FormData()
    fd.append('goal_id', String(goalId))
    if (categoryId != null) fd.append('category_id', String(categoryId))
    fd.append('file', file)
    return http
      .post<MaterialOut>('/api/materials/upload', fd, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      .then((r) => r.data)
  },
  list: (params?: { goal_id?: number; scope?: string }) =>
    http.get<MaterialOut[]>('/api/materials', { params }).then((r) => r.data),
  get: (id: number) =>
    http.get<MaterialDetailOut>(`/api/materials/${id}`).then((r) => r.data),
  remove: (id: number) => http.delete(`/api/materials/${id}`).then((r) => r.data),
}

// ---------- 知识点 ----------
export const knowledgeApi = {
  extract: (goalId: number, materialId?: number | null, replace = true, builtinMaterialId?: number | null) =>
    http
      .post<ExtractOut>('/api/knowledge/extract', {
        goal_id: goalId,
        material_id: materialId ?? null,
        builtin_material_id: builtinMaterialId ?? null,
        replace,
      })
      .then((r) => r.data),
  list: (params?: { goal_id?: number; material_id?: number; scope?: string }) =>
    http.get<KnowledgePointOut[]>('/api/knowledge', { params }).then((r) => r.data),
  remove: (id: number) => http.delete(`/api/knowledge/${id}`).then((r) => r.data),
}

// ---------- 学习环节 ----------
export const learnApi = {
  progress: () => http.get<LearnProgressOut[]>('/api/learn/progress').then((r) => r.data),
  saveProgress: (payload: {
    knowledge_point_id: number
    status: 'learning' | 'mastered'
    note?: string | null
  }) => http.post<LearnProgressOut>('/api/learn/progress', payload).then((r) => r.data),
  summary: () => http.get<LearnSummaryOut>('/api/learn/summary').then((r) => r.data),
  explain: (knowledgePointId: number) =>
    http.post<LearnExplainOut>('/api/learn/explain', { knowledge_point_id: knowledgePointId }).then((r) => r.data),
}

// ---------- 真实学习计时 ----------
export const studyTimerApi = {
  summary: (goalId?: number | null) =>
    http.get<StudySummaryOut>('/api/study/summary', { params: goalId ? { goal_id: goalId } : {} }).then((r) => r.data),
  current: () => http.get<TimerOut | null>('/api/study/timer/current').then((r) => r.data),
  start: (payload: { task_id?: number | null; knowledge_point_id?: number | null }) =>
    http.post<TimerOut>('/api/study/timer/start', payload).then((r) => r.data),
  pause: () => http.post<TimerOut | null>('/api/study/timer/pause').then((r) => r.data),
  stop: () => http.post<TimerOut | null>('/api/study/timer/stop').then((r) => r.data),
}

// ---------- 计划 ----------
export const planApi = {
  generate: (goalId: number, days: number, startDate?: string | null, replace = true) =>
    http
      .post<PlanGenerateOut>('/api/plans/generate', {
        goal_id: goalId,
        days,
        start_date: startDate ?? null,
        replace,
      })
      .then((r) => r.data),
  list: (params?: { goal_id?: number; scope?: string }) =>
    http.get<PlanOut[]>('/api/plans', { params }).then((r) => r.data),
  get: (id: number) => http.get<PlanOut>(`/api/plans/${id}`).then((r) => r.data),
  remove: (id: number) => http.delete(`/api/plans/${id}`).then((r) => r.data),
}

// ---------- 任务 ----------
export const taskApi = {
  list: (params?: {
    goal_id?: number
    plan_id?: number
    task_date?: string
    status?: TaskStatus
    scope?: string
  }) => http.get<TaskOut[]>('/api/tasks', { params }).then((r) => r.data),
  today: (goalId?: number) =>
    http
      .get<TaskOut[]>('/api/tasks/today', { params: goalId ? { goal_id: goalId } : {} })
      .then((r) => r.data),
  get: (id: number) => http.get<TaskOut>(`/api/tasks/${id}`).then((r) => r.data),
  setStatus: (id: number, status: TaskStatus) =>
    http.put<TaskOut>(`/api/tasks/${id}/status`, { status }).then((r) => r.data),
}

// ---------- 打卡 ----------
export const checkinApi = {
  create: (taskId: number, note?: string) =>
    http
      .post<CheckinOut>('/api/checkins', { task_id: taskId, note: note ?? null })
      .then((r) => r.data),
  list: (params?: {
    goal_id?: number
    start?: string
    end?: string
    limit?: number
    scope?: string
  }) => http.get<CheckinDetailOut[]>('/api/checkins', { params }).then((r) => r.data),
  remove: (id: number) => http.delete(`/api/checkins/${id}`).then((r) => r.data),
  removeByTask: (taskId: number) =>
    http.delete(`/api/checkins/by-task/${taskId}`).then((r) => r.data),
}

// ---------- 进度 ----------
export interface DailyAdviceOut {
  ok: boolean
  headline: string
  actions: string[]
  note: string
  mode: string
  message: string
  fingerprint: string
}

export const statsApi = {
  overview: (goalId?: number) =>
    http
      .get<StatsOut>('/api/stats/overview', { params: goalId ? { goal_id: goalId } : {} })
      .then((r) => r.data),
  dailyAdviceFingerprint: () =>
    http.get<{ fingerprint: string }>('/api/stats/daily-advice/fingerprint').then((r) => r.data),
  dailyAdvice: () =>
    http.post<DailyAdviceOut>('/api/stats/daily-advice').then((r) => r.data),
}

// ---------- 复盘 ----------
export const reviewApi = {
  generate: (goalId: number, periodStart?: string, periodEnd?: string, extraNote?: string) =>
    http
      .post<ReviewGenerateOut>('/api/reviews/generate', {
        goal_id: goalId,
        period_start: periodStart ?? null,
        period_end: periodEnd ?? null,
        extra_note: extraNote ?? null,
      })
      .then((r) => r.data),
  list: (params?: { goal_id?: number; scope?: string }) =>
    http.get<ReviewOut[]>('/api/reviews', { params }).then((r) => r.data),
  get: (id: number) => http.get<ReviewOut>(`/api/reviews/${id}`).then((r) => r.data),
  remove: (id: number) => http.delete(`/api/reviews/${id}`).then((r) => r.data),
}

// ---------- 系统内置资料（普通用户：只读 + 关联到自己的目标） ----------
export interface BuiltinListOut {
  items: BuiltinMaterialUserOut[]
  total: number
  page: number
  page_size: number
}

export const builtinApi = {
  list: (opts: {
    goal_id?: number | null
    linked_goal_id?: number | null
    keyword?: string
    category_id?: number | null
    page?: number
    page_size?: number
  } = {}) =>
    http
      .get<BuiltinListOut>('/api/builtin-materials', { params: opts })
      .then((r) => r.data),
  get: (id: number) =>
    http.get<BuiltinMaterialDetailOut>(`/api/builtin-materials/${id}`).then((r) => r.data),
  link: (id: number, goalId: number) =>
    http.post(`/api/builtin-materials/${id}/link`, { goal_id: goalId }).then((r) => r.data),
  unlink: (id: number, goalId: number) =>
    http
      .delete(`/api/builtin-materials/${id}/link`, { params: { goal_id: goalId } })
      .then((r) => r.data),
}

// ---------- 管理配置（仅管理员，越权由后端 404） ----------
export const adminApi = {
  // 数据概览
  overview: () => http.get<AdminOverviewOut>('/api/admin/overview').then((r) => r.data),

  // 系统内置资料（仅管理员可增删改，普通用户看不到这些接口）
  listBuiltin: (params?: { keyword?: string }) =>
    http.get<BuiltinMaterialOut[]>('/api/admin/builtin-materials', { params }).then((r) => r.data),
  getBuiltin: (id: number) =>
    http.get<BuiltinMaterialDetailOut>(`/api/admin/builtin-materials/${id}`).then((r) => r.data),
  uploadBuiltin: (file: File, title: string, description?: string, categoryId?: number | null) => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('title', title)
    if (description) fd.append('description', description)
    if (categoryId != null) fd.append('category_id', String(categoryId))
    return http
      .post<BuiltinMaterialOut>('/api/admin/builtin-materials/upload', fd, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      .then((r) => r.data)
  },
  updateBuiltin: (
    id: number,
    payload: { title?: string; description?: string | null; category_id?: number | null },
  ) =>
    http
      .put<BuiltinMaterialOut>(`/api/admin/builtin-materials/${id}`, payload)
      .then((r) => r.data),
  deleteBuiltin: (id: number) =>
    http.delete(`/api/admin/builtin-materials/${id}`).then((r) => r.data),

  // 学习方向
  listDirections: (params?: { status?: string; keyword?: string }) =>
    http.get<DirectionOut[]>('/api/admin/directions', { params }).then((r) => r.data),
  createDirection: (payload: DirectionIn) =>
    http.post<DirectionOut>('/api/admin/directions', payload).then((r) => r.data),
  updateDirection: (id: number, payload: DirectionIn) =>
    http.put<DirectionOut>(`/api/admin/directions/${id}`, payload).then((r) => r.data),
  deleteDirection: (id: number) =>
    http.delete(`/api/admin/directions/${id}`).then((r) => r.data),

  // 资料分类
  listCategories: (params?: { status?: string; keyword?: string }) =>
    http.get<MaterialCategoryOut[]>('/api/admin/material-categories', { params }).then((r) => r.data),
  createCategory: (payload: MaterialCategoryIn) =>
    http.post<MaterialCategoryOut>('/api/admin/material-categories', payload).then((r) => r.data),
  updateCategory: (id: number, payload: MaterialCategoryIn) =>
    http.put<MaterialCategoryOut>(`/api/admin/material-categories/${id}`, payload).then((r) => r.data),
  deleteCategory: (id: number) =>
    http.delete(`/api/admin/material-categories/${id}`).then((r) => r.data),

  // AI 模型配置
  listModels: () =>
    http.get<AIModelConfigOut[]>('/api/admin/ai-models').then((r) => r.data),
  createModel: (payload: AIModelConfigIn) =>
    http.post<AIModelConfigOut>('/api/admin/ai-models', payload).then((r) => r.data),
  updateModel: (id: number, payload: AIModelConfigIn) =>
    http.put<AIModelConfigOut>(`/api/admin/ai-models/${id}`, payload).then((r) => r.data),
  deleteModel: (id: number) =>
    http.delete(`/api/admin/ai-models/${id}`).then((r) => r.data),
  testModel: (payload: AIModelTestPayload) =>
    http.post<UserModelTestResult>('/api/admin/ai-models/test', payload).then((r) => r.data),
  /** 一键设为系统默认（启用 + 默认，同刻只有一条）；停用或 Key 不健康后端会 409 */
  setModelDefault: (id: number) =>
    http.post<AIModelConfigOut>(`/api/admin/ai-models/${id}/default`).then((r) => r.data),
  /** 扫描本机已部署的模型（Ollama / LM Studio / llama.cpp / vLLM 等） */
  scanLocalModels: () =>
    http.get<LocalScanResult>('/api/admin/ai-models/local-scan').then((r) => r.data),
  /** 扫描磁盘上所有渠道的模型文件（Ollama / HuggingFace / 魔塔 / 散落权重） */
  scanDiskModels: () =>
    http.get<DiskScanResult>('/api/admin/ai-models/disk-models').then((r) => r.data),
  /** 一键启动本地推理引擎并列出可配置的模型 */
  startEngine: (payload: StartEnginePayload) =>
    http.post<StartEngineResult>('/api/admin/ai-models/start-engine', payload).then((r) => r.data),

  // Prompt 模板
  listPrompts: (params?: { status?: string; scene?: string; keyword?: string }) =>
    http.get<PromptTemplateOut[]>('/api/admin/prompts', { params }).then((r) => r.data),
  createPrompt: (payload: PromptTemplateIn) =>
    http.post<PromptTemplateOut>('/api/admin/prompts', payload).then((r) => r.data),
  updatePrompt: (id: number, payload: PromptTemplateIn) =>
    http.put<PromptTemplateOut>(`/api/admin/prompts/${id}`, payload).then((r) => r.data),
  deletePrompt: (id: number) =>
    http.delete(`/api/admin/prompts/${id}`).then((r) => r.data),

  // AI 调用日志
  listLogs: (params?: { business_type?: string; status?: string; model_name?: string; user_id?: number; limit?: number }) =>
    http.get<AICallLogOut[]>('/api/admin/ai-logs', { params }).then((r) => r.data),
  logStats: () =>
    http.get<AILogStats>('/api/admin/ai-logs/stats').then((r) => r.data),
  deleteLog: (id: number) =>
    http.delete(`/api/admin/ai-logs/${id}`).then((r) => r.data),

  // 用户信息管理
  listUsers: (params?: { role?: string; keyword?: string }) =>
    http.get<AdminUserOut[]>('/api/admin/users', { params }).then((r) => r.data),
  setUserActive: (id: number, isActive: boolean) =>
    http.put<AdminUserOut>(`/api/admin/users/${id}/active`, { is_active: isActive }).then((r) => r.data),
}

// ---------- 用户个人模型配置（按 Token 隔离，优先于全局） ----------
export const userModelApi = {
  list: () => http.get<UserModelConfigOut[]>('/api/user-models').then((r) => r.data),
  create: (payload: UserModelConfigIn) =>
    http.post<UserModelConfigOut>('/api/user-models', payload).then((r) => r.data),
  update: (id: number, payload: Partial<UserModelConfigIn>) =>
    http.put<UserModelConfigOut>(`/api/user-models/${id}`, payload).then((r) => r.data),
  remove: (id: number) => http.delete(`/api/user-models/${id}`).then((r) => r.data),
  setDefault: (id: number) =>
    http.post<UserModelConfigOut>(`/api/user-models/${id}/default`).then((r) => r.data),
  clearKey: (id: number) =>
    http
      .put<UserModelConfigOut>(`/api/user-models/${id}`, { clear_api_key: true })
      .then((r) => r.data),
  test: (payload: UserModelTestPayload) =>
    http.post<UserModelTestResult>('/api/user-models/test', payload).then((r) => r.data),
  effective: () =>
    http.get<EffectiveModel>('/api/user-models/effective').then((r) => r.data),
  vendors: () =>
    http.get<VendorPreset[]>('/api/user-models/vendors').then((r) => r.data),
}

// ---------- 持久化聊天（第四阶段） ----------
export const chatApi = {
  listSessions: () => http.get<ChatSessionOut[]>('/api/chat/sessions').then((r) => r.data),
  createSession: (title?: string, modelKey?: string | null) =>
    http
      .post<ChatSessionOut>('/api/chat/sessions', { title: title ?? null, model_key: modelKey ?? null })
      .then((r) => r.data),
  renameSession: (id: number, title: string) =>
    http.patch<ChatSessionOut>(`/api/chat/sessions/${id}`, { title }).then((r) => r.data),
  deleteSession: (id: number) => http.delete(`/api/chat/sessions/${id}`).then((r) => r.data),
  setSessionPin: (id: number, isPinned: boolean) =>
    http.put<ChatSessionOut>(`/api/chat/sessions/${id}/pin`, { is_pinned: isPinned }).then((r) => r.data),
  batchSessions: (ids: number[], action: 'delete' | 'pin' | 'unpin') =>
    http.post<{ action: string; ids: number[] }>('/api/chat/sessions/batch', { ids, action }).then((r) => r.data),
  listMessages: (sessionId: number) =>
    http.get<ChatMessageOut[]>(`/api/chat/sessions/${sessionId}/messages`).then((r) => r.data),
  /** 可用模型列表（后端算好：健康个人 + 健康系统 + 可用环境变量） */
  listModels: () => http.get<import('./types').ChatModelsOut>('/api/chat/models').then((r) => r.data),
  /** 给会话换模型，后续发送都用它 */
  setSessionModel: (id: number, modelKey: string | null) =>
    http
      .put<ChatSessionOut>(`/api/chat/sessions/${id}/model`, { model_key: modelKey })
      .then((r) => r.data),

  /**
   * SSE 流式发消息。用原生 fetch + ReadableStream，自己解析 data: 帧。
   * onEvent 每帧回调；返回 AbortController 供取消（断线/用户点停止）。
   *
   * 可靠性约定：
   * - 帧分隔兼容 \n\n 与 \r\n\r\n（代理/中间件可能改写换行）
   * - 流结束时缓冲区里的残帧也会被解析，不丢最后一帧
   * - 401 清 Token 并跳登录页
   * - 用户主动取消静默处理，不弹错误
   * - 流意外结束且没收到 persisted 时，补一个 persisted 让界面退出「生成中」
   */
  streamMessage(
    sessionId: number,
    content: string,
    onEvent: (event: import('./types').ChatEvent) => void,
    modelKey?: string | null,
    reasoningLevel?: 'low' | 'medium' | 'high' | null,
    images?: string[],
  ): AbortController {
    const controller = new AbortController()
    const token = sessionStorage.getItem(TOKEN_KEY)
    let sawPersisted = false
    const emit = (ev: import('./types').ChatEvent) => {
      if (ev.type === 'persisted') sawPersisted = true
      onEvent(ev)
    }

    fetch(`/api/chat/sessions/${sessionId}/messages/stream`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({
        content,
        model_key: modelKey ?? null,
        reasoning_level: reasoningLevel ?? null,
        images: images && images.length ? images : [],
      }),
      signal: controller.signal,
    })
      .then(async (resp) => {
        if (resp.status === 401) {
          sessionStorage.removeItem(TOKEN_KEY)
          sessionStorage.removeItem(USER_KEY)
          if (!location.hash.includes('/login')) location.hash = '#/login'
          emit({ type: 'error', message: '登录已过期，请重新登录', mode: 'error' })
          return
        }
        if (!resp.ok || !resp.body) {
          let detail = `请求失败（${resp.status}）`
          try {
            const data = await resp.json()
            if (typeof data?.detail === 'string') detail = data.detail
          } catch {
            /* 非 JSON 响应，保留状态码文案 */
          }
          emit({ type: 'error', message: detail, mode: 'error' })
          return
        }
        const reader = resp.body.getReader()
        const decoder = new TextDecoder('utf-8')
        let buffer = ''
        while (true) {
          const { done, value } = await reader.read()
          if (done) break
          buffer += decoder.decode(value, { stream: true })
          buffer = parseSseBuffer(buffer, emit)
        }
        // 流结束：解码器收尾 + 解析残留帧（最后一帧可能没有结尾空行）
        buffer += decoder.decode()
        buffer = parseSseBuffer(buffer, emit)
        if (buffer.trim()) parseSseBuffer(buffer + '\n\n', emit)
        if (!sawPersisted) emit({ type: 'persisted', message_id: null, mode: 'error' })
      })
      .catch((err) => {
        if (err?.name === 'AbortError') {
          // 用户主动取消：后端会落 mode=cancelled，界面已由 stop() 复位，这里静默
          return
        }
        emit({ type: 'error', message: '连接中断，请重试', mode: 'error' })
        if (!sawPersisted) emit({ type: 'persisted', message_id: null, mode: 'error' })
      })
    return controller
  },
}

/**
 * 从缓冲区切出所有完整 SSE 帧并回调，返回剩余未成帧的字符串。
 * 纯函数，便于单测；兼容 \n\n 与 \r\n\r\n。
 */
export function parseSseBuffer(
  buffer: string,
  onEvent: (event: import('./types').ChatEvent) => void,
): string {
  let rest = buffer
  while (true) {
    const lf = rest.indexOf('\n\n')
    const crlf = rest.indexOf('\r\n\r\n')
    if (lf === -1 && crlf === -1) break
    let idx = -1
    let sep = 2
    if (crlf !== -1 && (lf === -1 || crlf < lf)) {
      idx = crlf
      sep = 4
    } else {
      idx = lf
      sep = 2
    }
    const frame = rest.slice(0, idx)
    rest = rest.slice(idx + sep)
    // 一帧可能有多行 data:，按 SSE 规范用换行拼接
    const dataLines = frame
      .split(/\r?\n/)
      .filter((l) => l.startsWith('data:'))
      .map((l) => l.slice(5).replace(/^ /, ''))
    if (!dataLines.length) continue
    const payload = dataLines.join('\n').trim()
    if (!payload || payload === '[DONE]') continue
    try {
      onEvent(JSON.parse(payload) as import('./types').ChatEvent)
    } catch {
      // 单帧坏掉不影响整条流
    }
  }
  return rest
}

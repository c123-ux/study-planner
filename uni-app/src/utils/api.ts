import { get, post, put, request } from './request'
import { getBaseUrl } from './config'
// #ifdef MP-WEIXIN
declare const wx: any
// #endif

export interface Goal {
  id: number
  title: string
  description?: string | null
  acceptance?: string | null
  start_date?: string | null
  end_date?: string | null
  daily_minutes: number
  status?: string
  created_at?: string
}
export interface Task {
  id: number
  plan_id: number
  goal_id: number
  day_index: number
  task_date: string | null
  title: string
  content?: string | null
  acceptance?: string | null
  est_minutes: number
  status: string
}
export interface Plan {
  id: number
  goal_id: number
  title: string
  days?: number
  created_at?: string
  tasks?: Task[]
}
export interface KnowledgePoint {
  id: number
  goal_id: number
  material_id?: number | null
  title: string
  summary?: string | null
  importance: number
  source_excerpt?: string | null
}
export interface LearnProgress {
  knowledge_point_id: number
  status: string
  last_explain?: string | null
  note?: string | null
}
export interface Timer {
  id: number
  status: string
  started_at: string
  accum_seconds: number
  goal_id?: number | null
  task_id?: number | null
}
export interface StudySummary {
  today_seconds: number
  week_seconds: number
  total_seconds?: number
}
export interface Material {
  id: number
  goal_id?: number | null
  filename: string
  file_type: string
  text_length?: number
  parsed?: boolean
  category_name?: string | null
  content_text?: string | null
  created_at?: string
}
export interface BuiltinMaterial {
  id: number
  title: string
  filename: string
  file_type: string
  description?: string | null
  content_text?: string | null
  linked_goal_ids?: number[]
}
export interface Review {
  id: number
  goal_id: number
  period_start: string
  period_end: string
  content: string
  suggestions?: string | null
  created_at: string
}
export interface ChatSession {
  id: number
  title: string
  model_key?: string | null
  is_pinned: boolean
  message_count: number
  created_at: string
  updated_at: string
}
export interface ChatModelChoice {
  key: string
  label: string
  name: string
  model: string
  source_label: string
  available?: boolean
}
export interface ChatModelsOut {
  items: ChatModelChoice[]
  default_key: string | null
}
export interface ChatMessage {
  id: number
  role: string
  content: string
  mode?: string
  created_at?: string
}
export interface UserModel {
  id: number
  name: string
  provider: string
  model: string
  base_url: string
  api_key_masked?: string
  is_default?: boolean
  status?: string
}
export interface Stats {
  total_tasks: number
  done_tasks: number
  percent: number
  streak: number
  today_done: number
  today_total: number
  today_study_seconds: number
  week_study_seconds: number
}
export interface Advice {
  ok: boolean
  headline: string
  actions: string[]
  note: string
  fingerprint: string
  message?: string
}

export const api = {
  register: (username: string, password: string) =>
    post('/api/auth/register', { username, password }),
  me: () => get<any>('/api/auth/me'),

  goals: () => get<Goal[]>('/api/goals'),
  createGoal: (body: any) => post<Goal>('/api/goals', body),
  deleteGoal: (id: number) => request(`/api/goals/${id}`, 'DELETE'),

  tasks: () => get<Task[]>('/api/tasks'),
  setTaskStatus: (id: number, status: string) =>
    put<Task>(`/api/tasks/${id}/status`, { status }),
  checkin: (taskId: number) => post('/api/checkins', { task_id: taskId }),
  checkins: (start: string, end: string) =>
    get<any[]>('/api/checkins', { start, end, limit: 500 }),
  undoCheckinByTask: (taskId: number) =>
    request(`/api/checkins/by-task/${taskId}`, 'DELETE'),
  stats: () => get<Stats>('/api/stats/overview'),
  adviceFingerprint: () => get<{ fingerprint: string }>('/api/stats/daily-advice/fingerprint'),
  dailyAdvice: () => post<Advice>('/api/stats/daily-advice'),

  plans: (goalId?: number) =>
    get<Plan[]>('/api/plans', goalId ? { goal_id: goalId } : {}),
  planDetail: (id: number) => get<Plan>(`/api/plans/${id}`),
  generatePlan: (body: any) => post<any>('/api/plans/generate', body),

  knowledge: (goalId?: number) =>
    get<KnowledgePoint[]>('/api/knowledge', goalId ? { goal_id: goalId } : {}),
  extractKnowledge: (goalId: number, materialId?: number | null) =>
    post<any>('/api/knowledge/extract', {
      goal_id: goalId,
      material_id: materialId ?? null,
      replace: false,
    }),
  learnProgress: () => get<LearnProgress[]>('/api/learn/progress'),
  saveLearnProgress: (body: any) => post<LearnProgress>('/api/learn/progress', body),
  learnSummary: () => get<any>('/api/learn/summary'),
  explain: (pointId: number) => post<any>('/api/learn/explain', { knowledge_point_id: pointId }),

  timerCurrent: () => get<Timer | null>('/api/study/timer/current'),
  timerStart: (body: any) => post<Timer>('/api/study/timer/start', body),
  timerPause: () => post<Timer | null>('/api/study/timer/pause'),
  timerStop: () => post<Timer | null>('/api/study/timer/stop'),
  studySummary: (goalId?: number) =>
    get<StudySummary>('/api/study/summary', goalId ? { goal_id: goalId } : {}),

  materials: () => get<Material[]>('/api/materials'),
  materialDetail: (id: number) => get<Material>(`/api/materials/${id}`),
  builtins: (params?: { keyword?: string; page?: number; page_size?: number }) =>
    get<{ items: BuiltinMaterial[]; total: number; page: number; page_size: number }>(
      '/api/builtin-materials',
      params || { page: 1, page_size: 20 },
    ),
  builtinDetail: (id: number) => get<BuiltinMaterial>(`/api/builtin-materials/${id}`),
  linkBuiltin: (id: number, goalId: number) =>
    post(`/api/builtin-materials/${id}/link`, { goal_id: goalId }),

  reviews: (goalId?: number) =>
    get<Review[]>('/api/reviews', goalId ? { goal_id: goalId } : {}),
  generateReview: (body: any) => post<any>('/api/reviews/generate', body),

  chatSessions: () => get<ChatSession[]>('/api/chat/sessions'),
  chatModels: () => get<ChatModelsOut>('/api/chat/models'),
  createChatSession: (title = '新对话', model_key?: string | null) =>
    post<ChatSession>('/api/chat/sessions', { title, model_key: model_key || null }),
  setSessionModel: (id: number, model_key: string | null) =>
    put<ChatSession>(`/api/chat/sessions/${id}/model`, { model_key }),
  renameChatSession: (id: number, title: string) =>
    request<ChatSession>(`/api/chat/sessions/${id}`, 'PATCH', { title }),
  pinChatSession: (id: number, is_pinned: boolean) =>
    put<ChatSession>(`/api/chat/sessions/${id}/pin`, { is_pinned }),
  batchChatSessions: (ids: number[], action: 'delete' | 'pin' | 'unpin') =>
    post('/api/chat/sessions/batch', { ids, action }),
  chatMessages: (id: number) => get<ChatMessage[]>(`/api/chat/sessions/${id}/messages`),
  chatSend: (id: number, content: string, reasoning_level?: string, images?: string[]) =>
    post<{ ok: boolean; content: string; message: string; mode: string }>(
      `/api/chat/sessions/${id}/messages/send`, { content, reasoning_level, images },
    ),
  deleteChatSession: (id: number) => request(`/api/chat/sessions/${id}`, 'DELETE'),

  myModels: () => get<UserModel[]>('/api/user-models'),
  createMyModel: (body: any) => post<UserModel>('/api/user-models', body),
  deleteMyModel: (id: number) => request(`/api/user-models/${id}`, 'DELETE'),
  setMyModelDefault: (id: number) => post(`/api/user-models/${id}/default`),
}

/** 微信端真流式聊天：复用后端 SSE 接口，逐帧回调增量文字，返回 abort 句柄 */
export function chatStream(
  sessionId: number,
  payload: { content: string; reasoning_level?: string; images?: string[] },
  onDelta: (text: string) => void,
  onError?: (message: string) => void,
  onDone?: () => void,
): { abort: () => void } {
  // #ifdef MP-WEIXIN
  const token = String(uni.getStorageSync('studyleaf_token') || '')
  let buffer = ''
  const task = wx.request({
    url: getBaseUrl() + `/api/chat/sessions/${sessionId}/messages/stream`,
    method: 'POST',
    data: payload,
    header: {
      'Content-Type': 'application/json',
      Authorization: token ? 'Bearer ' + token : '',
    },
    enableChunked: true,
    responseType: 'text',
    success: () => { onDone?.() },
    fail: (err: any) => {
      onError?.(err?.errMsg || '网络异常')
      onDone?.()
    },
  })
  task.onChunkReceived((res: any) => {
    let chunk = ''
    try {
      chunk = new TextDecoder('utf-8').decode(res.data)
    } catch {
      chunk = String.fromCharCode(...new Uint8Array(res.data))
    }
    buffer += chunk
    const parts = buffer.split('\n\n')
    buffer = parts.pop() || ''
    for (const part of parts) {
      const line = part.split('\n').find((l) => l.startsWith('data:'))
      if (!line) continue
      try {
        const frame = JSON.parse(line.slice(5).trim())
        if (frame.type === 'delta') onDelta(String(frame.content || ''))
        else if (frame.type === 'error') onError?.(String(frame.message || '生成失败'))
      } catch { /* 忽略半包 */ }
    }
  })
  return { abort: () => { try { task.abort() } catch { /* ignore */ } } }
  // #endif
  // #ifndef MP-WEIXIN
  api.chatSend(sessionId, payload.content, payload.reasoning_level, payload.images).then((r) => {
    if (r.ok) onDelta(r.content)
    else onError?.(r.message)
    onDone?.()
  }).catch((e) => { onError?.(e?.message); onDone?.() })
  return { abort: () => {} }
  // #endif
}

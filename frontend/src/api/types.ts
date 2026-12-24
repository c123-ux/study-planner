// 与后端 Pydantic 模型一一对应的类型定义

export interface UserOut {
  id: number
  username: string
  role: 'admin' | 'user'
  created_at: string
}

export interface TokenOut {
  access_token: string
  token_type: string
  user: UserOut
}

export type GoalStatus = 'active' | 'done' | 'archived'

export interface GoalOut {
  id: number
  user_id: number
  title: string
  description: string | null
  acceptance: string | null
  start_date: string | null
  end_date: string | null
  daily_minutes: number
  direction_id: number | null
  direction_name: string | null
  weekdays: string | null
  status: GoalStatus
  created_at: string
}

export interface MaterialOut {
  id: number
  user_id: number
  goal_id: number
  category_id: number | null
  category_name: string | null
  filename: string
  file_type: string
  parsed: boolean
  created_at: string
  text_length: number
}

export interface MaterialDetailOut extends MaterialOut {
  content_text: string | null
}

export interface KnowledgePointOut {
  id: number
  user_id: number
  material_id: number | null
  builtin_material_id?: number | null
  goal_id: number
  title: string
  summary: string | null
  importance: number
  source_excerpt: string | null
  created_at: string
  source_name?: string | null
}

// ---------- 学习环节 ----------
export interface LearnProgressOut {
  id: number
  knowledge_point_id: number
  status: 'learning' | 'mastered'
  note: string | null
  last_explain: string | null
  last_explain_at: string | null
  last_review_at: string | null
  total_study_seconds?: number
  updated_at: string
}

export interface StudySummaryOut {
  total_seconds: number
  today_seconds: number
  week_seconds: number
  by_task: Record<string, number>
  by_knowledge_point: Record<string, number>
}

export interface TimerOut {
  id: number
  task_id: number | null
  knowledge_point_id: number | null
  status: 'running' | 'paused' | 'done'
  started_at: string | null
  accum_seconds: number
  elapsed_seconds: number
  label: string
}

export interface LearnSummaryOut {
  total_points: number
  mastered_total: number
  mastered_week: number
  learning_total: number
}

export interface LearnExplainOut {
  ok: boolean
  message: string
  mode: string
  explanation: string
  examples: string[]
  quiz: { question: string; answer: string; hint: string }[]
}

// ---------- 系统内置资料（管理员维护，普通用户只读可关联） ----------
export interface BuiltinMaterialOut {
  id: number
  title: string
  description: string | null
  filename: string
  file_type: string
  parsed: boolean
  category_id: number | null
  category_name: string | null
  created_at: string
  updated_at: string | null
  text_length: number
  linked_count: number
}

export interface BuiltinMaterialDetailOut extends BuiltinMaterialOut {
  content_text: string | null
}

export interface BuiltinMaterialUserOut {
  id: number
  title: string
  description: string | null
  filename: string
  file_type: string
  category_id: number | null
  category_name: string | null
  created_at: string
  text_length: number
  linked: boolean
  linked_goal_ids: number[]
}

export interface AdminOverviewOut {
  users_total: number
  users_active: number
  users_admin: number
  users_student: number
  goals_total: number
  goals_active: number
  materials_total: number
  builtin_materials_total: number
  builtin_links_total: number
  knowledge_points_total: number
  plans_total: number
  tasks_total: number
  tasks_done: number
  checkins_total: number
  reviews_total: number
  ai_logs_total: number
  ai_logs_success: number
  directions_total: number
  categories_total: number
  prompts_total: number
}

export interface ExtractOut {
  ok: boolean
  mode: string
  saved: number
  dropped: number
  message: string
  dropped_reasons: string[]
}

export type TaskStatus = 'pending' | 'done' | 'skipped'

export interface TaskOut {
  id: number
  plan_id: number
  goal_id: number
  user_id: number
  day_index: number
  task_date: string | null
  title: string
  content: string | null
  acceptance: string | null
  est_minutes: number
  status: TaskStatus
  created_at: string
}

export interface PlanOut {
  id: number
  user_id: number
  goal_id: number
  title: string
  source_summary: string | null
  created_at: string
  tasks: TaskOut[]
}

export interface PlanGenerateOut {
  ok: boolean
  mode: string
  plan_id: number | null
  task_count: number
  days: number
  message: string
  dropped: number
  dropped_reasons: string[]
}

export interface CheckinOut {
  id: number
  task_id: number
  user_id: number
  checkin_at: string
  note: string | null
}

export interface CheckinDetailOut extends CheckinOut {
  task_title: string
  day_index: number | null
  goal_id: number
}

export interface DayDot {
  date: string
  weekday: string
  checked: boolean
  is_today: boolean
}

export interface StatsOut {
  total_tasks: number
  done_tasks: number
  skipped_tasks: number
  pending_tasks: number
  percent: number
  streak: number
  today_done: number
  today_total: number
  today_study_seconds?: number
  week_study_seconds?: number
  week: DayDot[]
}

export interface ReviewOut {
  id: number
  user_id: number
  goal_id: number
  period_start: string
  period_end: string
  content: string
  suggestions: string | null
  created_at: string
}

export interface ReviewGenerateOut {
  ok: boolean
  mode: string
  review_id: number | null
  message: string
}

export interface DeletePreviewOut {
  goal_id: number
  goal_title: string
  would_delete: Record<string, number>
  checked_in_tasks: number
  deleted: boolean
  message: string
}

// ---------------- 管理配置（课程94） ----------------
export type RowStatus = 'enabled' | 'disabled'

export interface DirectionOut {
  id: number
  name: string
  code: string
  stage: string | null
  sort_order: number
  status: RowStatus
  description: string | null
  created_at: string
}
export interface DirectionIn {
  name: string
  code: string
  stage?: string | null
  sort_order?: number
  status?: RowStatus
  description?: string | null
}

export interface MaterialCategoryOut {
  id: number
  name: string
  color: string | null
  sort_order: number
  status: RowStatus
  description: string | null
  created_at: string
}
export interface MaterialCategoryIn {
  name: string
  color?: string | null
  sort_order?: number
  status?: RowStatus
  description?: string | null
}

export interface AIModelConfigOut {
  id: number
  name: string
  provider: string | null
  model: string
  base_url: string | null
  api_key_masked: string
  /** missing / ok / plaintext / damaged / unsupported；后两种表示 Key 解不开，需要重新输入 */
  key_state?: string
  temperature: number
  max_tokens: number
  context_length: number
  supports_vision?: boolean
  reasoning_level?: 'low' | 'medium' | 'high'
  status: RowStatus
  is_default: boolean
  /** 状态启用且明确设为默认：真正会被用到的管理员系统默认 */
  is_system_default?: boolean
  remark: string | null
  created_at: string
}
export interface AIModelConfigIn {
  name: string
  provider?: string | null
  model: string
  base_url?: string | null
  api_key?: string | null
  temperature?: number
  max_tokens?: number
  context_length?: number
  supports_vision?: boolean
  reasoning_level?: 'low' | 'medium' | 'high'
  status?: RowStatus
  is_default?: boolean
  remark?: string | null
}
/** 扫描到的一个本地模型 */
export interface LocalModel {
  id: string
  /** 服务端给的中文显示名，没有就是空串 */
  display: string
  /** 模型厂商（来自 owned_by / vendor，已美化成可读名，如 OpenCode Zen Free） */
  vendor: string
  /** 这个模型一次能吃下的上下文长度（token），服务没给就是 0 */
  context_length: number
  /** 这个模型单次最多能输出多少 token，服务没给就是 0 */
  max_output: number
}
/** 扫描本机已部署的模型：一个本地推理服务 + 它提供的模型列表 */
export interface LocalModelService {
  port: number
  pid?: number
  source: string
  /** openai = OpenAI 兼容接口，ollama = Ollama 原生接口，locked 的是空串 */
  style: string
  base_url: string
  provider: string
  /** 服务上一共有多少个模型 */
  total: number
  models: LocalModel[]
  /** true = 服务在跑，但要 API Key 才能列模型 */
  needs_key: boolean
  /** local = 本地部署（权重在本机跑）；proxy = 本机代理（转发云端）；other = 其他本机服务 */
  kind?: 'local' | 'proxy' | 'other'
  /** 分类的中文说明，如「本地部署」「本机代理（转发云端）」 */
  kind_label?: string
}
/** 已安装但当前未启动的本地推理引擎 */
export interface InstalledEngine {
  name: string
  hint: string
}
export interface LocalScanResult {
  found: LocalModelService[]       // 兼容旧版：所有服务的合集
  locked: LocalModelService[]
  /** 本地部署服务（模型权重在本机跑） */
  local: LocalModelService[]
  /** 本机代理服务（进程在本机、模型走云端，如 magpie） */
  proxy: LocalModelService[]
  /** 其他本机服务 */
  other: LocalModelService[]
  /** 本机已安装的本地推理引擎 */
  installed: InstalledEngine[]
  /** 已安装但未在运行/未监听到模型的引擎 */
  stopped: InstalledEngine[]
  ports_scanned: number
  message: string
}

// ---------------- 磁盘模型文件扫描 + 一键启动引擎 ----------------
/** 磁盘上扫描到的一个模型文件/模型库条目 */
export interface DiskModel {
  id: string
  /** 来源渠道：Ollama / HuggingFace / ModelScope（魔塔）/ 本地权重文件 */
  channel: string
  /** 模型目录或权重文件在本机的绝对路径 */
  path: string
  /** 权重文件总字节数 */
  size_bytes: number
  /** 权重文件个数 */
  files: number
  /** 是否找到真正的权重文件（没有就只是残留配置，不能跑） */
  usable: boolean
  /** 推荐用的推理引擎 */
  engine: string
}
/** 一个渠道下的模型分组 */
export interface DiskModelGroup {
  channel: string
  models: DiskModel[]
}
/** 磁盘模型扫描结果 */
export interface DiskScanResult {
  groups: DiskModelGroup[]
  total: number
  usable: number
  message: string
}
/** 一键启动引擎的请求 */
export interface StartEnginePayload {
  engine: string
  model_id: string
}
/** 一键启动引擎的结果：启动成功后列出可选模型 */
export interface StartEngineResult {
  ok: boolean
  engine: string
  base_url: string
  provider: string
  models: LocalModel[]
  selected: LocalModel | null
  message: string
}

/** 测试连通性：id 表示「Key 留空时沿用这条系统配置已保存的 Key」 */
export interface AIModelTestPayload extends AIModelConfigIn {
  id?: number
}

// ---------------- 用户个人模型配置（用户隔离，优先级高于全局） ----------------
/** 这份配置此刻的角色：使用中（当前生效）/ 备用（已启用但不在使用）/ 已停用 */
export type ModelUsage = 'in_use' | 'standby' | 'disabled'
/** 已保存 Key 的可用状态（后端 key_state）；damaged、unsupported 表示无法解密，需要重新输入 */
export type SavedKeyState = 'missing' | 'ok' | 'plaintext' | 'damaged' | 'unsupported'

export interface UserApiKeyInfo {
  configured: boolean
  masked: string
  state?: SavedKeyState
}
export interface UserModelConfigOut {
  id: number
  name: string
  provider: string | null
  model: string
  base_url: string | null
  api_key: UserApiKeyInfo
  api_key_masked: string
  temperature: number
  max_tokens: number
  supports_vision?: boolean
  reasoning_level?: 'low' | 'medium' | 'high'
  status: RowStatus
  is_active: boolean
  is_default: boolean
  /** 以后端给的为准：in_use / standby / disabled */
  usage?: ModelUsage
  usage_label?: string
  /** 这次保存顺带取消了「使用中」（停用使用中的配置时会这样） */
  cleared_default?: boolean
  note: string | null
  remark: string | null
  created_at: string
}
export interface UserModelConfigIn {
  name: string
  provider?: string | null
  model: string
  base_url?: string | null
  api_key?: string | null
  clear_api_key?: boolean
  temperature?: number
  max_tokens?: number
  supports_vision?: boolean
  reasoning_level?: 'low' | 'medium' | 'high'
  is_active?: boolean
  status?: RowStatus
  is_default?: boolean
  note?: string | null
  remark?: string | null
}
export interface UserModelTestResult {
  ok: boolean
  mode: string
  message: string
  /** 失败归类：auth / quota / not_found / rate_limit / network / timeout / bad_request / server… */
  category?: string
  model?: string | null
  /** 实际请求的完整端点，用来核对地址有没有拼错 */
  endpoint?: string | null
  latency_ms?: number
  replied?: boolean
}

/** 服务商快捷预设：只在用户主动点选后填入表单 */
export interface VendorPreset {
  id: string
  label: string
  provider: string
  base_url: string
  endpoint: string
  models: string[]
  note: string
}

/** 测试连接只提交这些字段；id 表示「Key 留空时用这条配置已保存的 Key」 */
export interface UserModelTestPayload {
  id?: number
  name: string
  provider?: string | null
  model: string
  base_url?: string | null
  api_key?: string | null
  temperature?: number
  max_tokens?: number
  supports_vision?: boolean
  reasoning_level?: 'low' | 'medium' | 'high'
}

/** 当前实际生效的模型：来源与名称全部由后端算好，前端只展示 */
export interface EffectiveModel {
  /** user 个人默认 / db 管理员系统默认 / env 环境变量 */
  source: string
  source_label: string
  config_id: number | null
  name: string
  provider: string | null
  model: string
  base_url: string
  configured: boolean
  available: boolean
  note: string
  /** 生效配置已保存 Key 的状态：ok / missing / damaged / unsupported */
  key_state?: string | null
  /** none / key_missing / key_damaged / key_unsupported / base_missing */
  problem?: string
  keystore?: KeystoreInfo
}

/** Key 在本机的保存方式：系统加密（Windows DPAPI）或开发模式的未加密明文 */
export interface KeystoreInfo {
  mode: string
  label: string
  encrypted: boolean
}

export interface PromptTemplateOut {
  id: number
  name: string
  code: string
  scene: string | null
  variables: string | null
  content: string
  status: RowStatus
  remark: string | null
  created_at: string
}
export interface PromptTemplateIn {
  name: string
  code: string
  scene?: string | null
  variables?: string | null
  content: string
  status?: RowStatus
  remark?: string | null
}

export interface AICallLogOut {
  id: number
  user_id: number | null
  goal_id: number | null
  business_type: string
  status: string
  model_name: string | null
  mode: string | null
  prompt: string | null
  response: string | null
  error: string | null
  duration_ms: number | null
  prompt_tokens: number | null
  completion_tokens: number | null
  total_tokens: number | null
  created_at: string
}
export interface AILogStats {
  total: number
  success: number
  failed: number
  by_type: Record<string, number>
  avg_duration_ms: number
  success_rate: number
  total_tokens: number
  peak_day_tokens: number
  current_streak_days: number
  longest_streak_days: number
  daily: { date: string; tokens: number; calls: number }[]
  /** 按日 × 模型拆开的用量，趋势图悬停提示用 */
  daily_by_model?: { date: string; models: { model: string; tokens: number; calls: number }[] }[]
  by_model: { model: string; tokens: number; calls: number }[]
}

export interface AdminUserOut {
  id: number
  username: string
  role: string
  is_active: boolean
  created_at: string
}

// ---------------- 持久化聊天（第四阶段） ----------------
export interface ChatSessionOut {
  id: number
  title: string
  created_at: string
  updated_at: string
  message_count: number
  model_key: string | null
  is_pinned: boolean
}

export interface ChatMessageOut {
  id: number
  session_id: number
  role: 'user' | 'assistant'
  content: string
  mode: string
  tool_calls: string | null
  created_at: string
  model_name: string | null
}

/** 聊天模型选择：后端算好给前端展示，前端不许自己猜哪个能用 */
export interface ChatModelChoice {
  key: string
  name: string
  provider: string | null
  model: string
  base_url: string | null
  source: 'user' | 'db' | 'env'
  source_label: string
  is_default: boolean
  key_state: string
  supports_vision?: boolean
}

export interface ChatModelsOut {
  items: ChatModelChoice[]
  default_key: string | null
  env_fallback: { label: string; usable: boolean; reason: string | null } | null
}

export type ChatEvent =
  | {
      type: 'meta'
      session_id: number
      user_message_id: number
      mode: string
      model?: {
        key: string | null
        requested: string | null
        name: string | null
        model: string | null
        source: string
        source_label: string
        fallback: boolean
      }
    }
  | { type: 'delta'; content: string }
  | { type: 'tool'; name: string; ok: boolean; result: string }
  | { type: 'done'; mode: string; content: string }
  | { type: 'error'; message: string; mode: string }
  | { type: 'persisted'; message_id: number | null; mode: string }

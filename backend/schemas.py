"""Pydantic v2 请求/响应模型。

三条硬规矩：
1. 响应模型永远不回 password_hash。
2. 请求模型永远不接受 user_id / userId —— 身份只从 Token 里拿，防越权。
3. 字段长度和 models.py 的 String(n) 保持一致，别让数据库报错。
"""

import datetime as dt
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

# 「谁在使用中」的标签规则只写在 ai_client 一处（与 resolve_model_config 共用），
# 这里只引用，保证列表标签和实际解析永远是同一套判断。
from ai_client import USAGE_LABELS, personal_usage

# 2-32 位：中文、字母、数字、下划线、短横线
USERNAME_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fa5]{2,32}$")

GOAL_STATUS = {"active", "done", "archived"}


# ---------------- 用户 ----------------
class RegisterIn(BaseModel):
    username: str = Field(min_length=2, max_length=32, description="登录名")
    password: str = Field(min_length=6, max_length=64, description="至少 6 位")

    @field_validator("username")
    @classmethod
    def _check_username(cls, v: str) -> str:
        v = v.strip()
        if not USERNAME_RE.match(v):
            raise ValueError("用户名只能是 2-32 位中文、字母、数字、下划线或短横线")
        return v


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    """绝不含 password_hash。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    role: str
    is_active: bool = True
    created_at: dt.datetime


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---------------- 目标 ----------------
class GoalCreateIn(BaseModel):
    title: str = Field(min_length=1, max_length=200, description="目标标题")
    description: str | None = Field(default=None, max_length=2000)
    acceptance: str | None = Field(default=None, max_length=2000, description="完成标准")
    start_date: dt.date | None = None
    end_date: dt.date | None = None
    daily_minutes: int = Field(default=60, ge=1, le=1440, description="每天计划学习分钟数")
    direction_id: int | None = Field(default=None, ge=1, description="学习方向 id（可选，须启用）")
    direction_name: str | None = Field(default=None, max_length=64, description="学习方向名称（自由填写）")
    weekdays: str | None = Field(default=None, max_length=20, pattern=r"^[1-7](,[1-7])*$", description="学习日 1-7 逗号分隔，空=每天")

    @field_validator("title")
    @classmethod
    def _check_title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("目标标题不能为空")
        return v

    @field_validator("end_date")
    @classmethod
    def _check_dates(cls, v: dt.date | None, info) -> dt.date | None:
        start = info.data.get("start_date")
        if v is not None and start is not None and v < start:
            raise ValueError("结束日期不能早于开始日期")
        return v


class GoalUpdateIn(BaseModel):
    """只改传上来的字段，没传的保持原样。"""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    acceptance: str | None = Field(default=None, max_length=2000, description="完成标准")
    start_date: dt.date | None = None
    end_date: dt.date | None = None
    daily_minutes: int | None = Field(default=None, ge=1, le=1440)
    status: str | None = None
    direction_id: int | None = Field(default=None, ge=1, description="学习方向 id（可选，须启用）")
    direction_name: str | None = Field(default=None, max_length=64, description="学习方向名称（自由填写）")
    weekdays: str | None = Field(default=None, max_length=20, pattern=r"^[1-7](,[1-7])*$", description="学习日 1-7 逗号分隔，空=每天")

    @field_validator("title")
    @classmethod
    def _check_title(cls, v: str | None) -> str | None:
        if v is not None:
            v = v.strip()
            if not v:
                raise ValueError("目标标题不能为空")
        return v

    @field_validator("status")
    @classmethod
    def _check_status(cls, v: str | None) -> str | None:
        if v is not None and v not in GOAL_STATUS:
            raise ValueError(f"status 只能是 {sorted(GOAL_STATUS)}")
        return v


class GoalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    title: str
    description: str | None
    acceptance: str | None = None
    start_date: dt.date | None
    end_date: dt.date | None
    daily_minutes: int
    status: str
    direction_id: int | None = None
    direction_name: str | None = None
    weekdays: str | None = None
    created_at: dt.datetime


# ---------------- 资料 ----------------
class MaterialOut(BaseModel):
    """列表/详情用。不回 content_text（可能几十万字），要正文走单独接口。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    goal_id: int
    filename: str
    file_type: str
    parsed: bool
    category_id: int | None = None
    category_name: str | None = None
    created_at: dt.datetime
    text_length: int = 0


class MaterialDetailOut(MaterialOut):
    content_text: str | None = None


# ---------------- 系统内置资料（管理员维护，普通用户只读关联） ----------------
class BuiltinMaterialOut(BaseModel):
    id: int
    title: str
    description: str | None = None
    filename: str
    file_type: str
    parsed: bool
    category_id: int | None = None
    category_name: str | None = None
    created_at: dt.datetime
    updated_at: dt.datetime | None = None
    text_length: int = 0
    linked_count: int = 0


class BuiltinMaterialDetailOut(BuiltinMaterialOut):
    content_text: str | None = None


class BuiltinMaterialUpdateIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    category_id: int | None = None


class BuiltinLinkIn(BaseModel):
    goal_id: int


class BuiltinMaterialUserOut(BaseModel):
    """普通用户视角：不暴露服务器落盘路径和管理员信息。"""

    id: int
    title: str
    description: str | None = None
    filename: str
    file_type: str
    category_id: int | None = None
    category_name: str | None = None
    created_at: dt.datetime
    text_length: int = 0
    linked: bool = Field(default=False, description="是否已关联到查询参数指定的目标")
    linked_goal_ids: list[int] = Field(default_factory=list, description="当前用户已关联的目标 id")


class AdminOverviewOut(BaseModel):
    users_total: int = 0
    users_active: int = 0
    users_admin: int = 0
    users_student: int = 0
    goals_total: int = 0
    goals_active: int = 0
    materials_total: int = 0
    builtin_materials_total: int = 0
    builtin_links_total: int = 0
    knowledge_points_total: int = 0
    plans_total: int = 0
    tasks_total: int = 0
    tasks_done: int = 0
    checkins_total: int = 0
    reviews_total: int = 0
    ai_logs_total: int = 0
    ai_logs_success: int = 0
    directions_total: int = 0
    categories_total: int = 0
    prompts_total: int = 0


# ---------------- 知识点 ----------------
class KnowledgePointOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    goal_id: int
    material_id: int | None = None
    builtin_material_id: int | None = None
    title: str
    summary: str | None
    importance: int
    source_excerpt: str | None
    created_at: dt.datetime
    source_name: str | None = Field(default=None, description="来源于哪份资料（用户资料文件名或内置资料标题）")


class LearnProgressIn(BaseModel):
    knowledge_point_id: int
    status: str = Field(default="learning", description="learning / mastered")
    note: str | None = Field(default=None, max_length=4000)

    @field_validator("status")
    @classmethod
    def _status_ok(cls, v: str) -> str:
        if v not in {"learning", "mastered"}:
            raise ValueError("status 只能是 learning 或 mastered")
        return v


class LearnProgressOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    knowledge_point_id: int
    status: str
    note: str | None
    last_explain: str | None = None
    last_explain_at: dt.datetime | None = None
    last_review_at: dt.datetime | None
    total_study_seconds: int = 0
    updated_at: dt.datetime


class TimerStartIn(BaseModel):
    task_id: int | None = None
    knowledge_point_id: int | None = None


class StudySummaryOut(BaseModel):
    total_seconds: int = 0
    today_seconds: int = 0
    week_seconds: int = 0
    by_task: dict[str, int] = Field(default_factory=dict)
    by_knowledge_point: dict[str, int] = Field(default_factory=dict)


class TimerOut(BaseModel):
    id: int
    task_id: int | None
    knowledge_point_id: int | None
    status: str
    started_at: dt.datetime | None
    accum_seconds: int
    elapsed_seconds: int = 0
    label: str = ""


class LearnExplainIn(BaseModel):
    knowledge_point_id: int


class LearnExplainOut(BaseModel):
    ok: bool
    message: str = ""
    mode: str = ""
    explanation: str = ""
    examples: list[str] = Field(default_factory=list)
    quiz: list[dict[str, str]] = Field(default_factory=list)


class LearnSummaryOut(BaseModel):
    total_points: int
    mastered_total: int
    mastered_week: int
    learning_total: int


class KnowledgePointAI(BaseModel):
    """模型单条输出的校验模型。任何一条不合格就丢掉，不污染数据库。"""

    title: str = Field(min_length=1, max_length=255)
    summary: str = Field(default="", max_length=2000)
    importance: int = Field(default=3, ge=1, le=5)
    source_excerpt: str = Field(default="", max_length=1000)

    @field_validator("title")
    @classmethod
    def _title_ok(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("标题不能为空")
        return v

    @field_validator("summary", "source_excerpt")
    @classmethod
    def _trim(cls, v: str) -> str:
        return (v or "").strip()

    @field_validator("importance", mode="before")
    @classmethod
    def _coerce_importance(cls, v):
        """模型有时给 "4"、有时给 "高"，统一往 1-5 整数上靠。"""
        if isinstance(v, str):
            s = v.strip()
            mapping = {"很高": 5, "高": 4, "中": 3, "低": 2, "很低": 1}
            if s in mapping:
                return mapping[s]
            try:
                return int(float(s))
            except ValueError:
                return 3
        try:
            return int(v)
        except (TypeError, ValueError):
            return 3


class ExtractIn(BaseModel):
    goal_id: int
    material_id: int | None = Field(default=None, description="只提某一份用户资料；不传则用该目标下全部已解析资料")
    builtin_material_id: int | None = Field(default=None, description="只提某一份已关联的系统内置资料")
    replace: bool = Field(default=False, description="true 先清掉该目标已有知识点再写")


class ExtractOut(BaseModel):
    ok: bool
    mode: str = Field(description="real / mock")
    saved: int
    dropped: int
    message: str
    dropped_reasons: list[str] = Field(default_factory=list)


# ---------------- 计划与任务 ----------------
class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    plan_id: int
    goal_id: int
    user_id: int
    day_index: int
    task_date: dt.date | None
    title: str
    content: str | None
    acceptance: str | None
    est_minutes: int
    status: str
    created_at: dt.datetime


class PlanBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    goal_id: int
    title: str
    source_summary: str | None
    created_at: dt.datetime


class PlanOut(PlanBrief):
    tasks: list[TaskOut] = Field(default_factory=list)


class DayAI(BaseModel):
    """模型单天输出的校验模型。"""

    day_index: int = Field(ge=1, le=365)
    title: str = Field(min_length=1, max_length=255)
    content: str = Field(default="", max_length=4000)
    acceptance: str = Field(default="", max_length=2000)
    est_minutes: int = Field(default=30, ge=5, le=600)

    @field_validator("title")
    @classmethod
    def _title_ok(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("任务标题不能为空")
        return v

    @field_validator("est_minutes", mode="before")
    @classmethod
    def _coerce_minutes(cls, v):
        """模型常给 "60分钟" / "1.5小时" / "45"，统一往整数分钟上靠。

        注意：必须用正则取数字，不能只挑 isdigit() 的字符 ——
        那样 "1.5小时" 会被读成 15 小时。
        """
        if isinstance(v, str):
            s = v.strip()
            m = re.search(r"\d+(?:\.\d+)?", s)
            if not m:
                return 30
            num = float(m.group(0))
            if "小时" in s or re.search(r"\bh\b|hour", s, re.I):
                num *= 60
            return int(round(num))
        try:
            return int(v)
        except (TypeError, ValueError):
            return 30


class PlanGenerateIn(BaseModel):
    goal_id: int
    days: int | None = Field(default=None, ge=1, le=60, description="不传则按目标起止日期算，默认 7 天")
    start_date: dt.date | None = Field(default=None, description="不传则用目标开始日期，再不行用今天")
    replace: bool = Field(default=True, description="true 时清掉该目标下没有打卡记录的旧计划")


class PlanGenerateOut(BaseModel):
    ok: bool
    mode: str
    plan_id: int | None = None
    task_count: int = 0
    days: int = 0
    message: str
    dropped: int = 0
    dropped_reasons: list[str] = Field(default_factory=list)


class TaskUpdateIn(BaseModel):
    status: str = Field(description="pending / done / skipped")

    @field_validator("status")
    @classmethod
    def _status_ok(cls, v: str) -> str:
        v = (v or "").strip().lower()
        if v not in {"pending", "done", "skipped"}:
            raise ValueError("status 只能是 pending / done / skipped")
        return v


# ---------------- 打卡 ----------------
class CheckinIn(BaseModel):
    task_id: int
    note: str | None = Field(default=None, max_length=2000)


class CheckinOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    task_id: int
    user_id: int
    checkin_at: dt.datetime
    note: str | None


class CheckinDetailOut(CheckinOut):
    """带任务信息，前端打卡记录列表直接能用。"""

    task_title: str | None = None
    day_index: int | None = None
    goal_id: int | None = None


# ---------------- 统计 ----------------
class DayDot(BaseModel):
    date: dt.date
    weekday: str
    checked: bool
    is_today: bool


class StatsOut(BaseModel):
    total_tasks: int
    done_tasks: int
    skipped_tasks: int
    pending_tasks: int
    percent: float = Field(description="完成百分比，0-100，保留一位小数")
    streak: int = Field(description="连续打卡天数")
    today_done: int
    today_total: int
    today_study_seconds: int = 0
    week_study_seconds: int = 0
    week: list[DayDot] = Field(default_factory=list)


# ---------------- 复盘 ----------------
class ReviewIn(BaseModel):
    goal_id: int
    period_start: dt.date | None = None
    period_end: dt.date | None = None
    extra_note: str | None = Field(default=None, max_length=2000, description="用户补充说明，可选")


class ReviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    goal_id: int
    period_start: dt.date | None
    period_end: dt.date | None
    content: str | None
    suggestions: str | None
    created_at: dt.datetime


class ReviewAI(BaseModel):
    """模型复盘的校验模型。两个字段都必须有实质内容。"""

    content: str = Field(min_length=1, max_length=8000)
    suggestions: str = Field(min_length=1, max_length=8000)

    @field_validator("content", "suggestions")
    @classmethod
    def _trim(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("内容不能为空")
        return v


class ReviewGenerateOut(BaseModel):
    ok: bool
    mode: str
    review_id: int | None = None
    message: str


# ---------------- 删除目标预览 ----------------
class DeletePreviewOut(BaseModel):
    goal_id: int
    goal_title: str
    would_delete: dict[str, int]
    checked_in_tasks: int = Field(description="其中有打卡记录的任务数，单独标出来")
    deleted: bool = False
    message: str


# ============================================================
# 课程94新增：管理配置与可观测模块
# ============================================================

class DirectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    code: str = Field(min_length=1, max_length=32)
    stage: str | None = Field(default=None, max_length=32)
    sort_order: int = Field(default=0, ge=0, le=99999)
    status: str = Field(default="enabled", pattern=r"^(enabled|disabled)$")
    description: str | None = Field(default=None, max_length=2000)


class DirectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    code: str
    stage: str | None
    sort_order: int
    status: str
    description: str | None
    created_at: dt.datetime


class MaterialCategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    color: str | None = Field(default=None, max_length=16)
    sort_order: int = Field(default=0, ge=0, le=99999)
    status: str = Field(default="enabled", pattern=r"^(enabled|disabled)$")
    description: str | None = Field(default=None, max_length=2000)


class MaterialCategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    color: str | None
    sort_order: int
    status: str
    description: str | None
    created_at: dt.datetime


class AIModelConfigIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    provider: str | None = Field(default=None, max_length=32)
    model: str = Field(min_length=1, max_length=64)
    base_url: str | None = Field(default=None, max_length=255)
    api_key: str | None = Field(default=None, max_length=255)
    temperature: float = Field(default=0.3, ge=0, le=2)
    max_tokens: int = Field(default=4096, ge=64, le=128000)
    context_length: int = Field(default=32768, ge=1024, le=2000000)
    supports_vision: bool = False
    reasoning_level: str = Field(default="medium", pattern=r"^(low|medium|high)$")
    status: str = Field(default="enabled", pattern=r"^(enabled|disabled)$")
    is_default: bool = False
    remark: str | None = Field(default=None, max_length=2000)


# 对外统一的「已配置 Key」占位：固定八个星号，不含任何真实字符
MASK_PLACEHOLDER = "********"


class AIModelTestIn(AIModelConfigIn):
    """测试连通性：id 表示「Key 留空时用这条系统配置已保存的 Key」（与个人配置同一规则）。"""

    id: int | None = Field(default=None, ge=1)


class AIModelConfigOut(BaseModel):
    """输出时 Key 打码，绝不回传完整密钥。"""

    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    provider: str | None
    model: str
    base_url: str | None
    api_key_masked: str = ""
    # missing / ok / plaintext / damaged / unsupported；damaged、unsupported 表示需要重新输入
    key_state: str = "missing"
    temperature: float
    max_tokens: int
    context_length: int = 32768
    supports_vision: bool = False
    reasoning_level: str = "medium"
    status: str
    is_default: bool
    # 真正会被用到的系统默认：状态启用 + 明确设为默认（与 ai_client 的选取条件一致）
    is_system_default: bool = False
    remark: str | None
    created_at: dt.datetime

    @staticmethod
    def from_model(row, raw_key: str | None = None) -> "AIModelConfigOut":
        key = row.api_key or ""
        # 不回显任何真实片段（首尾字符也算片段），只给「已配置」的固定占位
        masked = MASK_PLACEHOLDER if key else ""
        return AIModelConfigOut(
            id=row.id, name=row.name, provider=row.provider, model=row.model,
            base_url=row.base_url, api_key_masked=masked,
            key_state=key_state_of(key, raw_key),
            temperature=row.temperature,
            max_tokens=row.max_tokens,
            context_length=getattr(row, "context_length", None) or 32768,
            supports_vision=bool(getattr(row, "supports_vision", False)),
            reasoning_level=getattr(row, "reasoning_level", None) or "medium",
            status=row.status, is_default=row.is_default,
            is_system_default=(row.status == "enabled" and bool(row.is_default)),
            remark=row.remark, created_at=row.created_at,
        )


class PromptTemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    code: str = Field(min_length=1, max_length=64)
    scene: str | None = Field(default=None, max_length=64)
    variables: str | None = Field(default=None, max_length=2000)
    content: str = Field(min_length=1, max_length=20000)
    status: str = Field(default="enabled", pattern=r"^(enabled|disabled)$")
    remark: str | None = Field(default=None, max_length=2000)


class PromptTemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    code: str
    scene: str | None
    variables: str | None
    content: str
    status: str
    remark: str | None
    created_at: dt.datetime


class AICallLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int | None
    goal_id: int | None
    business_type: str
    status: str
    model_name: str | None
    mode: str | None
    prompt: str | None
    response: str | None
    error: str | None
    duration_ms: int | None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    created_at: dt.datetime


class AdminUserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    role: str
    is_active: bool
    created_at: dt.datetime


class AdminUserSetActiveIn(BaseModel):
    is_active: bool


# ============================================================
# 第四阶段新增：持久化聊天
# ============================================================

class ChatSessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    created_at: dt.datetime
    updated_at: dt.datetime
    message_count: int = 0
    # 会话选定的模型键（user:N / db:N / env）；None = 跟随默认解析链
    model_key: str | None = None
    is_pinned: bool = False


class ChatSetPinIn(BaseModel):
    is_pinned: bool = True


class ChatBatchIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=200)
    action: str = Field(pattern="^(delete|pin|unpin)$")


class ChatMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    session_id: int
    role: str
    content: str
    mode: str
    tool_calls: str | None = None
    # 生成这条消息用的模型显示名（如「zhipu · GLM-4.6V-Flash」），给消息脚注用
    model_name: str | None = None
    created_at: dt.datetime


class ChatSessionCreateIn(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    # 新会话可以直接选定模型；不填就跟随默认解析链
    model_key: str | None = Field(default=None, max_length=40)


class ChatModelChoiceOut(BaseModel):
    """聊天「模型选择器」里的一项。只含安全元信息，绝不带 Key。"""

    key: str  # user:N / db:N / env
    name: str
    provider: str = ""
    model: str = ""
    base_url: str = ""
    source: str  # user / db / env
    source_label: str = ""
    is_default: bool = False
    key_state: str = "ok"
    supports_vision: bool = False


class ChatModelsOut(BaseModel):
    """GET /api/chat/models 的返回。default_key=None 表示默认链没有可用模型。"""

    items: list[ChatModelChoiceOut] = []
    default_key: str | None = None


class ChatSetModelIn(BaseModel):
    """设置会话用哪个模型。model_key 传 null 表示「跟随默认」。"""

    model_key: str | None = Field(default=None, max_length=40)


class ChatRenameIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)

    @field_validator("title")
    @classmethod
    def _check(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("会话标题不能为空")
        return v


class ChatSendIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000, description="用户这轮说的话")
    # 本轮临时换模型：填了就持久化到会话（后续轮继续用它），不填沿用会话已有选择
    model_key: str | None = Field(default=None, max_length=40)
    # 本轮临时指定推理等级：不填沿用模型配置里的默认等级；填了只影响这一轮
    reasoning_level: str | None = Field(default=None, pattern=r"^(low|medium|high)$")
    # 随消息附带的图片（data:image/...;base64,...），仅图片，不支持文档
    images: list[str] | None = Field(default=None, max_length=4)

    @field_validator("content")
    @classmethod
    def _check(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("消息内容不能为空")
        return v


# ============================================================
# 重点一：用户个人模型配置（普通用户自助管理）
# api_key 对外只暴露 {configured, masked}，绝不回明文。
# ============================================================

# 与 ai_client.PLACEHOLDER_KEYS 语义一致：这些值视为「没有有效 Key」
USER_KEY_PLACEHOLDERS = {"", "__FILL_ME__", "your-key-here", "sk-xxx"}


def mask_api_key(key: str | None, state: str | None = None) -> dict:
    """把 Key 转成对外安全的 {configured, masked, state}，绝不返回明文。

    state：ok 可用 / missing 没填 / plaintext 未加密（仅开发模式或历史数据）/
    damaged 解不开 / unsupported 不认识的加密格式。后两者界面要提示「需要重新输入」。
    """
    k = (key or "").strip()
    configured = k not in USER_KEY_PLACEHOLDERS
    if not configured:
        return {"configured": False, "masked": "", "state": state if state in ("damaged", "unsupported") else "missing"}
    # 只给「有没有 Key」的信号。首尾字符也算 Key 片段，所以不再回显前 3 位和后 4 位
    masked = MASK_PLACEHOLDER
    return {"configured": True, "masked": masked, "state": state or "ok"}


def key_state_of(plain_key: str | None, raw_key: str | None = None) -> str:
    """Key 的状态码。raw_key 是库里的原始值（不给也能算，只是分不出「解不开」）。"""
    import keyvault

    if raw_key is not None:
        return keyvault.inspect(raw_key)[1]
    k = (plain_key or "").strip()
    if k in USER_KEY_PLACEHOLDERS:
        return "missing"
    return "ok"


class ApiKeyState(BaseModel):
    configured: bool
    masked: str
    state: str = "missing"


class UserModelConfigOut(BaseModel):
    """列表/详情输出。api_key 是 {configured, masked, state} 对象，绝不含明文。"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    name: str
    provider: str | None
    base_url: str | None
    model: str
    api_key: ApiKeyState
    temperature: float
    max_tokens: int
    context_length: int = 32768
    supports_vision: bool = False
    reasoning_level: str = "medium"
    is_default: bool
    is_active: bool
    note: str | None
    created_at: dt.datetime
    updated_at: dt.datetime
    # 前端兼容字段（与 lead 约定）：api_key_masked / status / remark
    api_key_masked: str = ""
    status: str = "enabled"
    remark: str | None = None
    # 后端算好的身份标签，界面直接显示，不自己猜
    usage: str = "disabled"
    usage_label: str = "已停用"
    # 仅「停用/启用」接口有意义：这次操作是否顺带取消了「使用中」
    cleared_default: bool = False

    @staticmethod
    def from_model(row, raw_key: str | None = None) -> "UserModelConfigOut":
        """raw_key：库里的原始值（可选），用来识别「密文解不开 / 格式不认识」。"""
        state_code = key_state_of(row.api_key, raw_key)
        state = mask_api_key(row.api_key, state_code)
        usage = personal_usage(row.is_active, row.is_default)
        return UserModelConfigOut(
            id=row.id, user_id=row.user_id, name=row.name, provider=row.provider,
            base_url=row.base_url, model=row.model,
            api_key=ApiKeyState(**state),
            api_key_masked=state["masked"],
            temperature=row.temperature, max_tokens=row.max_tokens,
            context_length=getattr(row, "context_length", None) or 32768,
            supports_vision=bool(getattr(row, "supports_vision", False)),
            reasoning_level=getattr(row, "reasoning_level", None) or "medium",
            is_default=row.is_default, is_active=row.is_active,
            status="enabled" if row.is_active else "disabled",
            note=row.note, remark=row.note,
            created_at=row.created_at, updated_at=row.updated_at,
            usage=usage, usage_label=USAGE_LABELS[usage],
        )


class UserModelConfigIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    provider: str | None = Field(default=None, max_length=32)
    model: str = Field(min_length=1, max_length=64)
    base_url: str | None = Field(default=None, max_length=255)
    api_key: str | None = Field(default=None, max_length=255)
    temperature: float = Field(default=0.3, ge=0, le=2)
    max_tokens: int = Field(default=4096, ge=64, le=128000)
    context_length: int = Field(default=32768, ge=1024, le=2000000)
    supports_vision: bool = False
    reasoning_level: str = Field(default="medium", pattern=r"^(low|medium|high)$")
    is_default: bool = False
    is_active: bool = True
    note: str | None = Field(default=None, max_length=2000)
    # 前端兼容别名：status("enabled"/"disabled") → is_active；remark → note
    status: str | None = Field(default=None, max_length=16)
    remark: str | None = Field(default=None, max_length=2000)


class UserModelConfigUpdateIn(BaseModel):
    """只改传上来的字段；api_key 留空/null=保留旧值，clear_api_key=true 才清除。"""
    name: str | None = Field(default=None, min_length=1, max_length=64)
    provider: str | None = Field(default=None, max_length=32)
    model: str | None = Field(default=None, min_length=1, max_length=64)
    base_url: str | None = Field(default=None, max_length=255)
    api_key: str | None = Field(default=None, max_length=255)
    clear_api_key: bool = False
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=64, le=128000)
    context_length: int | None = Field(default=None, ge=1024, le=2000000)
    supports_vision: bool | None = None
    reasoning_level: str | None = Field(default=None, pattern=r"^(low|medium|high)$")
    is_default: bool | None = None
    is_active: bool | None = None
    note: str | None = Field(default=None, max_length=2000)
    # 前端兼容别名
    status: str | None = Field(default=None, max_length=16)
    remark: str | None = Field(default=None, max_length=2000)


class UserModelTestIn(BaseModel):
    """测试未保存配置；id 用于编辑时 api_key 为空取已存 Key（限当前用户）。"""
    id: int | None = Field(default=None, ge=1)
    name: str = Field(min_length=1, max_length=64)
    provider: str | None = Field(default=None, max_length=32)
    model: str = Field(min_length=1, max_length=64)
    base_url: str | None = Field(default=None, max_length=255)
    api_key: str | None = Field(default=None, max_length=255)
    temperature: float = Field(default=0.3, ge=0, le=2)
    max_tokens: int = Field(default=4096, ge=64, le=128000)
    context_length: int = Field(default=32768, ge=1024, le=2000000)
    supports_vision: bool = False
    reasoning_level: str = Field(default="medium", pattern=r"^(low|medium|high)$")


class UserModelTestOut(BaseModel):
    ok: bool
    mode: str = Field(description="real / unconfigured")
    message: str
    # 下面这些只用于界面展示和事后排查：全是归类后的结论，不含 Key
    category: str = ""
    model: str | None = None
    endpoint: str | None = None
    latency_ms: int = 0
    replied: bool = False


class VendorPresetOut(BaseModel):
    """服务商快捷预设：只在前端由用户主动点选后填入表单，后端从不预选。"""

    id: str
    label: str
    provider: str
    base_url: str
    endpoint: str
    models: list[str]
    note: str = ""


class KeystoreOut(BaseModel):
    """Key 的存储方式（给界面状态用，不含任何 Key）。"""

    mode: str = Field(description="dpapi / plaintext-dev")
    label: str
    encrypted: bool


class EffectiveModelOut(BaseModel):
    """当前实际生效的模型（后端统一计算，前端只展示）。"""

    source: str = Field(description="user / db / env")
    source_label: str
    config_id: int | None = Field(default=None, description="仅来源为个人默认时有值")
    name: str
    provider: str | None = None
    model: str
    base_url: str
    configured: bool = Field(description="是否有可用的 API Key")
    available: bool
    key_state: str | None = Field(
        default=None,
        description="ok / missing / plaintext / damaged / unsupported；后两者需要重新输入",
    )
    problem: str = Field(
        description="none / key_missing / key_damaged / key_unsupported / base_missing",
    )
    note: str
    keystore: KeystoreOut




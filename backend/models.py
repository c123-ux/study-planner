"""8 张业务表的 SQLAlchemy 2.0 模型，表名统一前缀 sp_。

关系链：
    user → goal → material / knowledge_point → plan → task → checkin → review

删除目标时从叶子往根删（应用层显式执行，便于先预览条数）：
    review → checkin → task → plan → knowledge_point → material → goal

外键统一 ondelete="CASCADE" 作为数据库层兜底，应用层仍按上面的顺序删。
"""

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from database import Base
from keyvault import ProtectedText


class User(Base):
    """用户。role: admin / user。"""

    __tablename__ = "sp_user"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True, comment="登录名，唯一"
    )
    password_hash: Mapped[str] = mapped_column(
        String(255), nullable=False, comment="bcrypt 哈希，绝不存明文"
    )
    role: Mapped[str] = mapped_column(
        String(16), nullable=False, default="user", comment="admin / user"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1", comment="启用/停用"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class Goal(Base):
    """学习目标，整条数据链的根。"""

    __tablename__ = "sp_goal"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("sp_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    acceptance: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="完成标准：怎样才算学会"
    )
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    daily_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=60, comment="每日可投入分钟数"
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="active", comment="active / done / archived"
    )
    # 用户自填的学习方向（自由文本）。管理员维护的字典仍可用 direction_id 关联。
    direction_name: Mapped[str | None] = mapped_column(
        String(64), nullable=True, comment="学习方向名称（用户自由填写）"
    )
    # 每周哪几天学：1-7（周一到周日）逗号分隔；空 = 每天。排期会跳过非学习日。
    weekdays: Mapped[str | None] = mapped_column(
        String(20), nullable=True, comment="学习日（1-7 逗号分隔，空=每天）"
    )
    direction_id: Mapped[int | None] = mapped_column(
        ForeignKey("sp_direction.id", ondelete="RESTRICT", name="fk_sp_goal_direction"),
        nullable=True, index=True, comment="学习方向（可选，兼容旧数据）",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class Material(Base):
    """上传的学习资料。content_text 存解析出来的全文。"""

    __tablename__ = "sp_material"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("sp_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    goal_id: Mapped[int] = mapped_column(
        ForeignKey("sp_goal.id", ondelete="CASCADE"), nullable=False, index=True
    )
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("sp_material_category.id", ondelete="RESTRICT", name="fk_sp_material_category"),
        nullable=True, index=True, comment="资料分类（可选，兼容旧数据）",
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False, comment="用户上传时的原始文件名")
    file_type: Mapped[str] = mapped_column(
        String(16), nullable=False, comment="pdf / docx / txt / md"
    )
    file_path: Mapped[str] = mapped_column(String(500), nullable=False, comment="服务器落盘路径")
    content_text: Mapped[str | None] = mapped_column(LONGTEXT, nullable=True, comment="解析出的纯文本")
    parsed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, comment="是否已解析成功"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class KnowledgePoint(Base):
    """AI 从资料里提取的知识点。"""

    __tablename__ = "sp_knowledge_point"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("sp_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # 知识点来源可以是「用户自己上传的资料」，也可以是「系统内置资料」（管理员维护）；
    # 两者至少有一个，纯内置资料提取时 material_id 为 NULL。
    material_id: Mapped[int | None] = mapped_column(
        ForeignKey("sp_material.id", ondelete="CASCADE"), nullable=True, index=True
    )
    builtin_material_id: Mapped[int | None] = mapped_column(
        ForeignKey("sp_builtin_material.id", ondelete="CASCADE"),
        nullable=True, index=True, comment="来源系统内置资料（可选）",
    )
    goal_id: Mapped[int] = mapped_column(
        ForeignKey("sp_goal.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True, comment="一句话说明")
    importance: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3, comment="重要度 1-5"
    )
    source_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True, comment="资料原文出处")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class KnowledgeProgress(Base):
    """用户对某个知识点的学习进度：学习中 / 已掌握。"""

    __tablename__ = "sp_knowledge_progress"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("sp_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    knowledge_point_id: Mapped[int] = mapped_column(
        ForeignKey("sp_knowledge_point.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="learning", comment="learning / mastered"
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True, comment="自己的学习笔记")
    last_explain: Mapped[str | None] = mapped_column(
        LONGTEXT, nullable=True, comment="最近一次 AI 讲解快照（JSON）"
    )
    last_explain_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, comment="最近一次生成讲解的时间"
    )
    last_review_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    total_study_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0"),
        comment="累计真实学习秒数（来自计时会话）",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class StudySession(Base):
    """真实学习计时会话：开始 / 暂停 / 继续 / 结束，以服务端时间为准。"""

    __tablename__ = "sp_study_session"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("sp_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("sp_task.id", ondelete="SET NULL"), nullable=True
    )
    knowledge_point_id: Mapped[int | None] = mapped_column(
        ForeignKey("sp_knowledge_point.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="running", comment="running / paused / done"
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, comment="本段计时开始时间，暂停后清空"
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, comment="结束时间"
    )
    accum_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0"),
        comment="已累计的有效学习秒数（不含当前正在跑的这段）",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # 同一用户可以对同一知识点多次学习（每次生成一条会话），不能加唯一约束
    __table_args__ = (
        Index("ix_sp_study_session_user_kp", "user_id", "knowledge_point_id"),
    )


class Plan(Base):
    """一次 AI 生成的学习计划（任务的容器）。"""

    __tablename__ = "sp_plan"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("sp_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    goal_id: Mapped[int] = mapped_column(
        ForeignKey("sp_goal.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    source_summary: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="生成本计划时依据的资料/知识点摘要"
    )
    ai_model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class Task(Base):
    """按天拆出来的学习任务。day_index 从 1 开始。"""

    __tablename__ = "sp_task"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        ForeignKey("sp_plan.id", ondelete="CASCADE"), nullable=False, index=True
    )
    goal_id: Mapped[int] = mapped_column(
        ForeignKey("sp_goal.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("sp_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    day_index: Mapped[int] = mapped_column(Integer, nullable=False, comment="第几天，从 1 开始")
    task_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    content: Mapped[str | None] = mapped_column(Text, nullable=True, comment="学什么")
    acceptance: Mapped[str | None] = mapped_column(Text, nullable=True, comment="怎么算学会（验收方式）")
    est_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=30, comment="预计分钟"
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", comment="pending / done / skipped"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class Checkin(Base):
    """任务打卡记录。"""

    __tablename__ = "sp_checkin"
    # 一个任务只能有一条打卡：应用层先查，数据库唯一索引兜底，并发也刷不出两条
    __table_args__ = (
        UniqueConstraint("task_id", name="uq_sp_checkin_task"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("sp_task.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("sp_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    checkin_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True, comment="打卡备注")


class Review(Base):
    """AI 阶段复盘。"""

    __tablename__ = "sp_review"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("sp_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    goal_id: Mapped[int] = mapped_column(
        ForeignKey("sp_goal.id", ondelete="CASCADE"), nullable=False, index=True
    )
    period_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True, comment="复盘正文")
    suggestions: Mapped[str | None] = mapped_column(Text, nullable=True, comment="下一步建议")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


# ============================================================
# 课程94新增：管理配置与可观测模块（5 张表）
# 全部沿用 sp_ 前缀，Base.metadata.create_all 会自动建表。
# ============================================================


class Direction(Base):
    """学习方向（管理员维护，用户建目标时选）。"""

    __tablename__ = "sp_direction"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="方向名称")
    code: Mapped[str] = mapped_column(
        String(32), nullable=False, unique=True, index=True, comment="方向编码"
    )
    stage: Mapped[str | None] = mapped_column(String(32), nullable=True, comment="阶段")
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0", comment="排序"
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="enabled", server_default="enabled",
        comment="enabled/disabled",
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True, comment="说明")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class MaterialCategory(Base):
    """资料分类（管理员维护）。"""

    __tablename__ = "sp_material_category"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="分类名称")
    color: Mapped[str | None] = mapped_column(
        String(16), nullable=True, comment="标识颜色，如 #185FA5"
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0", comment="排序"
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="enabled", server_default="enabled",
        comment="enabled/disabled",
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True, comment="分类说明")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class AIModelConfig(Base):
    """AI 模型配置（管理员维护，AI 调用从这里读，环境变量兜底）。"""

    __tablename__ = "sp_ai_model_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="配置名称")
    provider: Mapped[str | None] = mapped_column(String(32), nullable=True, comment="服务商")
    model: Mapped[str] = mapped_column(String(64), nullable=False, comment="模型名")
    base_url: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="接口地址")
    # Windows DPAPI 加密存储（见 keyvault.ProtectedText）；业务代码读到的仍是明文，对外只回打码
    api_key: Mapped[str | None] = mapped_column(
        ProtectedText, nullable=True, comment="密钥（DPAPI 加密存储，接口只回打码）"
    )
    temperature: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.3, server_default="0.3", comment="温度"
    )
    max_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=4096, server_default="4096", comment="最大输出Token"
    )
    context_length: Mapped[int] = mapped_column(
        Integer, nullable=False, default=32768, server_default="32768",
        comment="上下文长度（token 上限，用于裁剪历史消息）",
    )
    supports_vision: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否支持图片输入"
    )
    reasoning_level: Mapped[str] = mapped_column(
        String(16), nullable=False, default="medium", server_default="medium",
        comment="推理等级：low/medium/high",
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="enabled", server_default="enabled",
        comment="enabled/disabled",
    )
    is_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否启用为默认"
    )
    remark: Mapped[str | None] = mapped_column(Text, nullable=True, comment="备注")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class PromptTemplate(Base):
    """Prompt 模板（管理员维护，AI 按编码取用）。"""

    __tablename__ = "sp_prompt_template"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="模板名称")
    code: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True, comment="模板编码"
    )
    scene: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="适用场景")
    variables: Mapped[str | None] = mapped_column(Text, nullable=True, comment="变量说明")
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="Prompt 正文")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="enabled", server_default="enabled",
        comment="enabled/disabled",
    )
    remark: Mapped[str | None] = mapped_column(Text, nullable=True, comment="备注")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class AICallLog(Base):
    """AI 调用日志（可观测底座）。"""

    __tablename__ = "sp_ai_call_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    goal_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    business_type: Mapped[str] = mapped_column(
        String(32), nullable=False, index=True, comment="knowledge_extract/plan_generate/review"
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, index=True, comment="success/failed"
    )
    model_name: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="模型名")
    mode: Mapped[str | None] = mapped_column(String(16), nullable=True, comment="real/mock")
    prompt: Mapped[str | None] = mapped_column(Text, nullable=True, comment="提示词原文")
    response: Mapped[str | None] = mapped_column(Text, nullable=True, comment="模型返回原文")
    error: Mapped[str | None] = mapped_column(Text, nullable=True, comment="失败原因")
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="耗时毫秒")
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="输入token（真实调用读API usage，演示模式为估算）")
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="输出token")
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="token合计")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), index=True
    )


# ============================================================
# 第四阶段新增：持久化聊天（会话 + 消息）
# 严格按 user_id 归属；create_all 自动建表，老库不受影响。
# ============================================================


class ChatSession(Base):
    """聊天会话。一个用户多个会话，关掉 exe 再打开仍在。"""

    __tablename__ = "sp_chat_session"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("sp_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(
        String(120), nullable=False, default="新对话", comment="会话标题（取首条消息前缀）"
    )
    model_key: Mapped[str | None] = mapped_column(
        String(40), nullable=True,
        comment="会话选用的模型键（user:N/db:N/env），NULL=用默认解析链",
    )
    is_pinned: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0"),
        comment="是否置顶会话",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now(), index=True
    )


class ChatMessage(Base):
    """聊天消息。role=user/assistant；tool_calls 存受限工具调用记录（JSON 文本）。"""

    __tablename__ = "sp_chat_message"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("sp_chat_session.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("sp_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False, comment="user/assistant")
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="消息正文")
    mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="real", comment="real/unconfigured（不伪造真实回答）"
    )
    tool_calls: Mapped[str | None] = mapped_column(Text, nullable=True, comment="本条消息的工具调用记录 JSON")
    model_name: Mapped[str | None] = mapped_column(
        String(160), nullable=True, comment="生成这条消息用的模型显示名（如 zhipu · GLM-4.6V-Flash）"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), index=True
    )


# ============================================================
# 重点一：用户个人模型配置（普通用户自助管理，严格按 user_id 归属）
# create_all 自动建表；api_key 经 Windows DPAPI 加密入库（keyvault.ProtectedText），
# 任何对外接口都只回「已配置 + 打码」。
# ============================================================


class UserModelConfig(Base):
    """用户个人 AI 模型配置。A 看不到也改不到 B 的配置。"""

    __tablename__ = "sp_user_model_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("sp_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="配置名称")
    provider: Mapped[str | None] = mapped_column(String(32), nullable=True, comment="服务商")
    base_url: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="接口地址")
    model: Mapped[str] = mapped_column(String(64), nullable=False, comment="模型名")
    api_key: Mapped[str | None] = mapped_column(
        ProtectedText, nullable=True, comment="密钥（DPAPI 加密存储，接口只回打码）"
    )
    temperature: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.3, server_default="0.3", comment="温度"
    )
    max_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=4096, server_default="4096", comment="最大输出Token"
    )
    context_length: Mapped[int] = mapped_column(
        Integer, nullable=False, default=32768, server_default="32768",
        comment="上下文长度（token 上限，用于裁剪历史消息）",
    )
    supports_vision: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否支持图片输入"
    )
    reasoning_level: Mapped[str] = mapped_column(
        String(16), nullable=False, default="medium", server_default="medium",
        comment="推理等级：low/medium/high",
    )
    is_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否个人默认"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1", comment="启用/停用"
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True, comment="备注")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


# ============================================================
# 系统内置资料：管理员维护（增/改/删/上传），普通用户只读查看，
# 可把内置资料「关联」到自己的学习目标，供 AI 提取知识点/生成计划时一并使用。
# ============================================================


class BuiltinMaterial(Base):
    """系统内置资料（管理员维护的文件型资料，与用户私有资料物理隔离）。"""

    __tablename__ = "sp_builtin_material"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, comment="展示标题")
    description: Mapped[str | None] = mapped_column(Text, nullable=True, comment="资料说明")
    filename: Mapped[str] = mapped_column(String(255), nullable=False, comment="上传时的原始文件名")
    file_type: Mapped[str] = mapped_column(String(16), nullable=False, comment="pdf / docx / txt / md")
    file_path: Mapped[str] = mapped_column(String(500), nullable=False, comment="服务器落盘路径")
    content_text: Mapped[str | None] = mapped_column(LONGTEXT, nullable=True, comment="解析出的纯文本")
    parsed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, comment="是否已解析成功"
    )
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("sp_material_category.id", ondelete="RESTRICT", name="fk_sp_builtin_category"),
        nullable=True, index=True, comment="资料分类（可选）",
    )
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("sp_user.id", ondelete="SET NULL"), nullable=True, comment="上传的管理员 id"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class GoalBuiltinMaterial(Base):
    """普通用户把系统内置资料关联到自己的某个学习目标（多对多关联表）。"""

    __tablename__ = "sp_goal_builtin_material"
    __table_args__ = (
        UniqueConstraint("goal_id", "builtin_material_id", name="uq_goal_builtin_material"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    goal_id: Mapped[int] = mapped_column(
        ForeignKey("sp_goal.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("sp_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    builtin_material_id: Mapped[int] = mapped_column(
        ForeignKey("sp_builtin_material.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

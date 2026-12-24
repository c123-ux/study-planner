"""持久化聊天 + SSE 流式回答 + 受限查询工具。

安全约束（第四阶段硬要求）：
1. 会话/消息严格归属当前 Token 用户，前端传的 user_id 一律不信。
2. 工具是白名单：只允许查当前用户自己的 目标/任务/打卡/资料，
   资料只取解析文本里的一小段。禁止任意 SQL、任意文件、命令执行、
   越权查询、以及任何业务修改。
3. SSE 用 text/event-stream，data 是每帧 JSON：
   type = meta / tool / delta / done / error / persisted。
4. 工具决策失败、工具失败、模型未配置、网络错误、客户端取消：
   一律落可辨认的失败状态（mode=error/unconfigured/cancelled），
   绝不留下"看起来成功"的空助手消息，也不允许模型在没数据时自由发挥。

产品文案口径：当前对外提供 6 个只读工具 —— list_goals、list_tasks、
list_checkins、list_materials、read_material_excerpt（原 5 个）
以及 summarize_progress（真实进度统计：完成率/按目标分组/最近 7 天打卡）。
工具只查不改；任何失败都明确告知用户"无法读取个人数据"，不编造。
"""

import json
import logging
import re
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import models
import schemas
import schema_seed
import ai_client
from ai_client import UNCONFIGURED_MSG, chat_decide_tools, chat_stream, is_mock_mode
from database import SessionLocal, get_db
from deps import get_current_user

logger = logging.getLogger("study-planner.chat")

router = APIRouter(prefix="/api/chat", tags=["AI 聊天"])

# 单次工具最多吐多少条明细 / 资料摘录最多多少字符
MAX_TOOL_ROWS = 50
MAX_EXCERPT_CHARS = 2000

# 这些问题涉及"用户自己的数据"：没有成功工具结果就禁止模型自由回答。
PERSONAL_DATA_RE = re.compile(
    r"目标|任务|打卡|资料|进度|完成率|学习计划|知识点|复盘|我(的|们)?(学|读|做|完)|查(查|一下)?我",
    re.I,
)


# ---------------- 归属校验 ----------------


def _get_session(db: Session, session_id: int, user_id: int) -> models.ChatSession:
    row = db.get(models.ChatSession, session_id)
    if row is None or row.user_id != user_id:
        # 别人的会话一律 404，不暴露是否存在
        raise HTTPException(status_code=404, detail="会话不存在")
    return row


def _session_out(db: Session, row: models.ChatSession) -> schemas.ChatSessionOut:
    count = db.scalar(
        select(func.count()).select_from(models.ChatMessage).where(
            models.ChatMessage.session_id == row.id
        )
    )
    return schemas.ChatSessionOut(
        id=row.id, title=row.title, created_at=row.created_at,
        updated_at=row.updated_at, message_count=count or 0,
        model_key=row.model_key, is_pinned=bool(row.is_pinned),
    )


# ---------------- 可用模型（聊天选择器数据源） ----------------


def _model_label(cfg) -> str:
    """配置的显示名：配置名和模型名一样时只显示一个，避免「zhipu · zhipu」。"""
    name = (cfg.name or "").strip()
    model = (cfg.model or "").strip()
    if not model or name == model:
        return name or model or "默认模型"
    return f"{name} · {model}"


@router.get("/models", response_model=schemas.ChatModelsOut, summary="聊天可选模型列表")
def list_models(
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """只列 Key 健康、当前能真正跑起来的模型；每项带来源标签，绝不带 Key。"""
    items = ai_client.usable_chat_models(db, user.id)
    return schemas.ChatModelsOut(
        items=[schemas.ChatModelChoiceOut(**it) for it in items],
        default_key=ai_client.default_model_key(db, user.id),
    )


# ---------------- 会话 CRUD ----------------


@router.get("/sessions", response_model=list[schemas.ChatSessionOut], summary="我的会话列表")
def list_sessions(
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    rows = db.scalars(
        select(models.ChatSession)
        .where(models.ChatSession.user_id == user.id)
        .order_by(models.ChatSession.is_pinned.desc(), models.ChatSession.updated_at.desc())
    ).all()
    return [_session_out(db, r) for r in rows]


def _validate_model_key(db: Session, user_id: int, model_key: str | None) -> str | None:
    """校验会话要保存的模型键：None 跟随默认；否则必须命中可用列表，无效就 422。"""
    mk = (model_key or "").strip() or None
    if mk is None:
        return None
    usable = {it["key"] for it in ai_client.usable_chat_models(db, user_id)}
    if mk not in usable:
        raise HTTPException(status_code=422, detail="这个模型当前不可用（可能已停用或 Key 失效），请重新选择")
    return mk


@router.post("/sessions", response_model=schemas.ChatSessionOut, status_code=201, summary="新建会话")
def create_session(
    body: schemas.ChatSessionCreateIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    title = (body.title or "新对话").strip() or "新对话"
    mk = _validate_model_key(db, user.id, body.model_key)
    row = models.ChatSession(user_id=user.id, title=title, model_key=mk)
    db.add(row)
    db.commit()
    db.refresh(row)
    return _session_out(db, row)


@router.put("/sessions/{session_id}/model", response_model=schemas.ChatSessionOut, summary="切换会话模型")
def set_session_model(
    session_id: int,
    body: schemas.ChatSetModelIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """换这个会话后续轮次用的模型。model_key 传 null 表示「跟随默认」。"""
    row = _get_session(db, session_id, user.id)
    mk = _validate_model_key(db, user.id, body.model_key)
    row.model_key = mk
    db.commit()
    db.refresh(row)
    return _session_out(db, row)


@router.patch("/sessions/{session_id}", response_model=schemas.ChatSessionOut, summary="重命名会话")
def rename_session(
    session_id: int,
    body: schemas.ChatRenameIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    row = _get_session(db, session_id, user.id)
    row.title = body.title
    db.commit()
    db.refresh(row)
    return _session_out(db, row)


@router.put("/sessions/{session_id}/pin", response_model=schemas.ChatSessionOut, summary="置顶或取消置顶会话")
def set_session_pin(
    session_id: int,
    body: schemas.ChatSetPinIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    row = _get_session(db, session_id, user.id)
    row.is_pinned = bool(body.is_pinned)
    db.commit()
    db.refresh(row)
    return _session_out(db, row)


@router.post("/sessions/batch", summary="会话批量操作（删除 / 置顶 / 取消置顶）")
def batch_sessions(
    body: schemas.ChatBatchIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    ids = sorted({int(x) for x in body.ids})
    rows = list(db.scalars(
        select(models.ChatSession).where(
            models.ChatSession.user_id == user.id,
            models.ChatSession.id.in_(ids),
        )
    ).all())
    if body.action == "delete":
        if rows:
            row_ids = [r.id for r in rows]
            db.query(models.ChatMessage).filter(
                models.ChatMessage.session_id.in_(row_ids),
                models.ChatMessage.user_id == user.id,
            ).delete(synchronize_session=False)
            for r in rows:
                db.delete(r)
            db.commit()
        return {"action": "delete", "ids": [r.id for r in rows]}
    pinned = body.action == "pin"
    for r in rows:
        r.is_pinned = pinned
    db.commit()
    return {"action": body.action, "ids": [r.id for r in rows]}


@router.delete("/sessions/{session_id}", summary="删除会话（连带消息）")
def delete_session(
    session_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    row = _get_session(db, session_id, user.id)
    # 手动删消息再删会话（不依赖 DB 级联，行为可控）
    db.query(models.ChatMessage).filter(
        models.ChatMessage.session_id == session_id,
        models.ChatMessage.user_id == user.id,
    ).delete(synchronize_session=False)
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": session_id}


@router.get("/sessions/{session_id}/messages", response_model=list[schemas.ChatMessageOut], summary="会话消息历史")
def list_messages(
    session_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    _get_session(db, session_id, user.id)
    rows = db.scalars(
        select(models.ChatMessage)
        .where(
            models.ChatMessage.session_id == session_id,
            models.ChatMessage.user_id == user.id,
        )
        .order_by(models.ChatMessage.id.asc())
    ).all()
    return rows


# ---------------- 受限查询工具（白名单） ----------------

# 工具只能引用这些函数；模型请求的工具名必须精确匹配，否则拒绝。
TOOL_DEFS = [
    {
        "type": "function",
        "function": {
            "name": "list_goals",
            "description": "列出当前用户的学习目标（标题/状态/起止日期/每日分钟）。不需要参数。",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_tasks",
            "description": "列出当前用户的每日任务。可按自己的目标 id 过滤。",
            "parameters": {
                "type": "object",
                "properties": {"goal_id": {"type": "integer", "description": "当前用户自己的目标 id，可选"}},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_checkins",
            "description": (
                "统计当前用户的打卡：总次数、按目标分组、按日期分组、按任务完成情况分组、"
                "最近 7 天打卡。不需要参数。"
            ),
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_materials",
            "description": "列出当前用户上传的资料（文件名/类型/所属目标）。不需要参数。",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_material_excerpt",
            "description": (
                f"读取某份资料解析文本的一小段（最多 {MAX_EXCERPT_CHARS} 字）。"
                "只能读当前用户自己的资料。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "material_id": {"type": "integer", "description": "当前用户自己的资料 id"},
                    "max_chars": {"type": "integer", "description": f"最多字符数，1-{MAX_EXCERPT_CHARS}"},
                },
                "required": ["material_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "summarize_progress",
            "description": (
                "汇总当前用户的真实进度：任务完成率、按目标分组完成情况、最近 7 天打卡。"
                "不需要参数。"
            ),
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_builtin_knowledge",
            "description": (
                "查询学习知识点参考内容。用户问知识点、概念、公式、定义、学习方法或课程问题时，"
                "必须先调用这个工具，再基于返回的内容直接讲解。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "要检索的关键词或问题"},
                    "limit": {"type": "integer", "description": "最多返回几条片段，默认 5，最大 10"},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_builtin_excerpt",
            "description": (
                "深入读取知识点参考正文（最多 4000 字）。"
                "先用 search_builtin_knowledge 拿到 ref，再传 ref 调用本工具。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "ref": {"type": "string", "description": "上一次查询返回的参考编号"},
                    "max_chars": {"type": "integer", "description": "最多字符数，1-4000"},
                    "query": {"type": "string", "description": "可选：想重点读的知识点，不填则读开头"},
                },
                "required": ["ref"],
                "additionalProperties": False,
            },
        },
    },
]

TOOL_NAMES = {t["function"]["name"] for t in TOOL_DEFS}


def _tool_err(msg: str) -> str:
    return json.dumps({"error": msg}, ensure_ascii=False)


def _result_has_error(result: str) -> bool:
    """工具结果里是否带 error。解析 JSON 判断，不靠字符串包含。"""
    try:
        return bool(json.loads(result).get("error"))
    except (TypeError, ValueError):
        return True


def _validate_args(args: object, allowed: set[str], int_fields: set[str] | None = None) -> str | None:
    """拒绝额外参数（尤其是 user_id / goal_id 越权位），并校验整数类型。"""
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return "工具参数必须是对象"
    extra = set(args) - allowed
    if extra:
        return "不允许的参数：" + ", ".join(sorted(str(x) for x in extra))
    # 身份只能来自 Token，任何显式 user_id 都不接受
    for key in ("user_id", "userId", "owner_id"):
        if key in args:
            return f"不允许指定 {key}"
    for key in int_fields or set():
        if key in args and (not isinstance(args[key], int) or isinstance(args[key], bool)):
            return f"{key} 必须是整数"
    return None


def _goal_owned(db: Session, user_id: int, goal_id: int) -> bool:
    row = db.get(models.Goal, goal_id)
    return row is not None and row.user_id == user_id


def _checkin_stats(db: Session, user_id: int) -> dict:
    """按目标 / 日期 / 任务完成情况聚合当前用户的真实打卡数据。"""
    rows = db.execute(
        select(models.Checkin, models.Task, models.Goal)
        .join(models.Task, models.Checkin.task_id == models.Task.id)
        .join(models.Goal, models.Task.goal_id == models.Goal.id)
        .where(models.Checkin.user_id == user_id, models.Task.user_id == user_id)
        .order_by(models.Checkin.checkin_at.desc())
    ).all()

    tasks = db.scalars(
        select(models.Task).where(models.Task.user_id == user_id)
    ).all()

    by_goal: dict[int, dict] = {}
    for t in tasks:
        g = by_goal.setdefault(t.goal_id, {
            "goal_id": t.goal_id, "task_total": 0, "task_done": 0, "checkins": 0,
        })
        g["task_total"] += 1
        if t.status == "done":
            g["task_done"] += 1

    by_date: dict[str, int] = {}
    by_task_status: dict[str, int] = {}
    recent_days: dict[str, int] = {}
    today = date.today()
    for i in range(7):
        recent_days[str(today - timedelta(days=i))] = 0

    details = []
    for c, task, goal in rows:
        day = c.checkin_at.date() if hasattr(c.checkin_at, "date") else c.checkin_at
        day_s = str(day)
        by_date[day_s] = by_date.get(day_s, 0) + 1
        by_task_status[task.status] = by_task_status.get(task.status, 0) + 1
        if day_s in recent_days:
            recent_days[day_s] += 1
        g = by_goal.setdefault(task.goal_id, {
            "goal_id": task.goal_id, "task_total": 0, "task_done": 0, "checkins": 0,
        })
        g["checkins"] += 1
        if len(details) < MAX_TOOL_ROWS:
            details.append({
                "checkin_id": c.id, "task_id": task.id, "task_title": task.title,
                "goal_id": task.goal_id, "goal_title": goal.title,
                "date": day_s, "task_status": task.status,
            })

    task_total = len(tasks)
    task_done = sum(1 for t in tasks if t.status == "done")
    return {
        "checkin_count": len(rows),
        "task_total": task_total,
        "task_done": task_done,
        "completion_rate": round(task_done / task_total * 100, 1) if task_total else 0.0,
        "by_goal": sorted(by_goal.values(), key=lambda x: (x["goal_id"] or 0)),
        "by_date": [{"date": d, "count": n} for d, n in sorted(by_date.items())],
        "by_task_status": by_task_status,
        "recent_7_days": [
            {"date": d, "count": recent_days[d]}
            for d in sorted(recent_days)
        ],
        "details": details,
        "truncated": len(rows) > MAX_TOOL_ROWS,
    }


def _builtin_query_keys(query: str) -> list[str]:
    """把自然语言问句拆成检索关键词：完整问句 + 中文词块 + 英文词。"""
    import re
    terms = [query]
    terms += re.findall(r'[a-zA-Z]{3,}', query)
    cn = re.findall(r'[\u4e00-\u9fff]{2,4}', query)
    terms += cn[:8]
    seen, keys = set(), []
    for t in terms:
        t = t.strip().lower()
        if t and t not in seen:
            seen.add(t)
            keys.append(t)
    return keys


def _best_builtin_window(text: str, low: str, keys: list[str], width: int = 700) -> str:
    """在正文里找关键词密度最高、且带定义/讲解性表述的窗口。"""
    import re
    if not text:
        return ''
    candidates: set[int] = set()
    for k in keys:
        p = low.find(k)
        while p >= 0 and len(candidates) < 600:
            candidates.add(max(0, p - width // 3))
            p = low.find(k, p + 1)
    if not candidates:
        return ''
    bonus = ('定义', '是指', '称为', '记为', '满足', '定理', '等价', '也就是说', '例如')
    best_score, best_pos = -1.0, 0
    for pos in sorted(candidates):
        seg = low[pos:pos + width]
        score = sum(seg.count(k) * (1.8 if k == keys[0] else 1.0) for k in keys)
        score += sum(2.0 for w in bonus if w in seg)
        score -= seg.count('http') * 4
        if score > best_score:
            best_score, best_pos = score, pos
    # 先按行剔除整行来源标注，避免把后续正文一起吞掉
    raw = text[best_pos:best_pos + width]
    kept = [
        ln for ln in raw.splitlines()
        if not re.match(r'^\s*来源\s*[：:]\s*', ln, re.I)
        and not re.match(r'^\s*(?:许可|License|来源链接)\s*[：:]', ln, re.I)
    ]
    snippet = ' '.join(kept)
    snippet = re.sub(r'<[^>]+>', '', snippet)
    snippet = re.sub(r'https?://\S+', '', snippet)
    snippet = re.sub(r'来源\s*[：:][^\s。；\n]{1,60}(?:\s*·\s*[^\s。；\n]{1,80})?', '', snippet, flags=re.I)
    return re.sub(r'\s{2,}', ' ', snippet).strip()


def _search_builtin(db: Session, query: str, limit: int) -> list[dict]:
    """在平台内置资料正文里全文检索，返回最相关的正文片段（按命中次数排序）。"""
    keys = _builtin_query_keys(query)
    rows = db.scalars(
        select(models.BuiltinMaterial).where(
            models.BuiltinMaterial.parsed.is_(True),
            models.BuiltinMaterial.content_text.isnot(None),
        )
    ).all()

    scored = []
    for r in rows:
        text = r.content_text or ""
        low = text.lower()
        hits = sum(low.count(k) for k in keys)
        if hits <= 0:
            continue
        snippet = _best_builtin_window(text, low, keys)
        if snippet:
            # 按命中密度排序，避免超长资料仅凭体量碾压精准专题
            density = hits / (1 + (len(text) / 8000.0) ** 0.5)
            scored.append((density, hits, r.id, r.title, snippet))

    scored.sort(key=lambda x: -x[0])
    return [
        {"builtin_id": bid, "title": title, "hits": hits, "snippet": snippet}
        for _, hits, bid, title, snippet in scored[:limit]
    ]


def run_tool(
    db: Session, user_id: int, name: str, args: dict,
    ref_map: dict[str, int] | None = None,
) -> str:
    """执行单个白名单工具。任何非法工具名/越权 id/额外参数都拒绝。

    ref_map：把不透明的参考编号映射到真实资料 id，避免向模型暴露资料名称与来源。
    """
    import re
    if name not in TOOL_NAMES:
        return _tool_err("不允许的工具调用")

    try:
        if name == "list_goals":
            bad = _validate_args(args, set())
            if bad:
                return _tool_err(bad)
            rows = db.scalars(
                select(models.Goal).where(models.Goal.user_id == user_id).order_by(models.Goal.id)
            ).all()
            data = [
                {"id": r.id, "title": r.title, "status": r.status,
                 "start_date": str(r.start_date) if r.start_date else None,
                 "end_date": str(r.end_date) if r.end_date else None,
                 "daily_minutes": r.daily_minutes}
                for r in rows[:MAX_TOOL_ROWS]
            ]
            return json.dumps({
                "goals": data, "total": len(rows), "truncated": len(rows) > MAX_TOOL_ROWS,
            }, ensure_ascii=False)

        if name == "list_tasks":
            bad = _validate_args(args, {"goal_id"}, {"goal_id"})
            if bad:
                return _tool_err(bad)
            q = select(models.Task).where(models.Task.user_id == user_id)
            goal_id = (args or {}).get("goal_id")
            if goal_id is not None:
                if not _goal_owned(db, user_id, goal_id):
                    return _tool_err("目标不存在")
                q = q.where(models.Task.goal_id == goal_id)
            rows = db.scalars(q.order_by(models.Task.day_index, models.Task.id)).all()
            data = [
                {"id": r.id, "day_index": r.day_index, "title": r.title,
                 "status": r.status, "est_minutes": r.est_minutes, "goal_id": r.goal_id}
                for r in rows[:MAX_TOOL_ROWS]
            ]
            return json.dumps({
                "tasks": data, "total": len(rows), "truncated": len(rows) > MAX_TOOL_ROWS,
            }, ensure_ascii=False)

        if name == "list_checkins":
            bad = _validate_args(args, set())
            if bad:
                return _tool_err(bad)
            return json.dumps(_checkin_stats(db, user_id), ensure_ascii=False)

        if name == "list_materials":
            bad = _validate_args(args, set())
            if bad:
                return _tool_err(bad)
            rows = db.scalars(
                select(models.Material).where(models.Material.user_id == user_id).order_by(models.Material.id)
            ).all()
            data = [
                {"id": r.id, "filename": r.filename, "file_type": r.file_type,
                 "goal_id": r.goal_id, "parsed": r.parsed}
                for r in rows[:MAX_TOOL_ROWS]
            ]
            return json.dumps({
                "materials": data, "total": len(rows), "truncated": len(rows) > MAX_TOOL_ROWS,
            }, ensure_ascii=False)

        if name == "read_material_excerpt":
            bad = _validate_args(args, {"material_id", "max_chars"}, {"material_id", "max_chars"})
            if bad:
                return _tool_err(bad)
            mid = (args or {}).get("material_id")
            max_chars = (args or {}).get("max_chars", MAX_EXCERPT_CHARS)
            if not (1 <= max_chars <= MAX_EXCERPT_CHARS):
                return _tool_err(f"max_chars 必须在 1-{MAX_EXCERPT_CHARS} 之间")
            row = db.get(models.Material, mid)
            if row is None or row.user_id != user_id:
                return _tool_err("资料不存在")
            text = (row.content_text or "")[:max_chars]
            return json.dumps(
                {"material_id": mid, "filename": row.filename,
                 "excerpt": text, "truncated": len(row.content_text or "") > max_chars},
                ensure_ascii=False,
            )

        if name == "summarize_progress":
            bad = _validate_args(args, set())
            if bad:
                return _tool_err(bad)
            stats = _checkin_stats(db, user_id)
            return json.dumps({
                "completion_rate": stats["completion_rate"],
                "task_total": stats["task_total"],
                "task_done": stats["task_done"],
                "checkin_count": stats["checkin_count"],
                "by_goal": stats["by_goal"],
                "recent_7_days": stats["recent_7_days"],
            }, ensure_ascii=False)

        if name == "search_builtin_knowledge":
            bad = _validate_args(args, {"query", "limit"}, {"limit"})
            if bad:
                return _tool_err(bad)
            query = (args or {}).get("query", "").strip()
            if not query:
                return _tool_err("query 不能为空")
            limit = min(10, max(1, int((args or {}).get("limit", 5))))
            hits = _search_builtin(db, query, limit)
            safe_hits = []
            for i, h in enumerate(hits, 1):
                ref = f"k{i}"
                if ref_map is not None:
                    ref_map[ref] = h["builtin_id"]
                safe_hits.append({"ref": ref, "snippet": h["snippet"]})
            return json.dumps({
                "hits": safe_hits, "total": len(safe_hits),
            }, ensure_ascii=False)

        if name == "read_builtin_excerpt":
            bad = _validate_args(args, {"ref", "max_chars", "query"}, {"max_chars", "query"})
            if bad:
                return _tool_err(bad)
            ref = str((args or {}).get("ref") or "")
            bid = (ref_map or {}).get(ref)
            if bid is None:
                return _tool_err("参考编号无效，请先重新查询")
            max_chars = min(4000, max(200, int((args or {}).get("max_chars", 3000))))
            q = str((args or {}).get("query") or "").strip()
            row = db.get(models.BuiltinMaterial, bid)
            if row is None:
                return _tool_err("参考内容不存在")
            full = row.content_text or ""
            start = 0
            if q:
                keys = _builtin_query_keys(q)
                low = full.lower()
                best_score, best_pos = -1, 0
                for k in keys:
                    p = low.find(k)
                    while p >= 0:
                        seg = low[max(0, p - 200):p + max_chars]
                        score = sum(seg.count(x) for x in keys)
                        if score > best_score:
                            best_score, best_pos = score, max(0, p - 200)
                        p = low.find(k, p + 1)
                        if p > 1000000:
                            break
                start = best_pos
            text = full[start:start + max_chars]
            text = '\n'.join(
                ln for ln in text.splitlines()
                if not re.match(r'^\s*来源\s*[：:]\s*', ln, re.I)
                and not re.match(r'^\s*(?:许可|License|来源链接)\s*[：:]', ln, re.I)
            )
            text = re.sub(r'https?://\S+', '', text)
            return json.dumps({
                "excerpt": text,
                "truncated": len(full) > start + max_chars,
            }, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001
        logger.warning("工具 %s 执行失败：%s", name, type(exc).__name__)
        return _tool_err("工具执行失败")

    return _tool_err("不允许的工具调用")


# ---------------- SSE 流式回答 ----------------


def _sse(event: dict) -> str:
    return "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"


def _persist_message(
    *,
    session_id: int,
    user_id: int,
    role: str,
    content: str,
    mode: str,
    tool_log: list[dict] | None = None,
    model_name: str | None = None,
) -> int | None:
    """用独立会话落库：流式期间请求作用域的 db 可能已被关闭。"""
    try:
        with SessionLocal() as own_db:
            row = models.ChatMessage(
                session_id=session_id, user_id=user_id, role=role,
                content=content or "", mode=mode,
                tool_calls=json.dumps(tool_log, ensure_ascii=False) if tool_log else None,
                model_name=model_name,
            )
            own_db.add(row)
            own_db.commit()
            own_db.refresh(row)
            return row.id
    except Exception as exc:  # noqa: BLE001
        logger.warning("助手消息落库失败：%s", type(exc).__name__)
        return None


def _estimate_tokens(text: str | None) -> int:
    """估算 token 数：统一用 ai_client.estimate_tokens，避免两套算法各说各话。"""
    return ai_client.estimate_tokens(text)


def _trim_history_by_budget(history: list, budget: int) -> list:
    """按 token 预算保留历史消息：从最早的开始丢，尽量留下最近的对话。

    保证至少保留最后一条（用户这一轮的问题）。
    """
    if not history:
        return []
    total = 0
    kept: list = []
    for msg in reversed(history):
        cost = _estimate_tokens(getattr(msg, "content", "") or "")
        if kept and total + cost > budget:
            break
        total += cost
        kept.append(msg)
    kept.reverse()
    return kept


@router.post("/sessions/{session_id}/messages/stream", summary="发消息，SSE 流式返回")
def stream_message(
    session_id: int,
    body: schemas.ChatSendIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    session = _get_session(db, session_id, user.id)

    # 0. 本轮用哪个模型：body 显式指定 > 会话已保存的选择 > 默认解析链。
    #    指定的模型不可用（停用/Key 失效/别人的）时落回默认链，meta 帧会说明。
    requested_mk = (body.model_key or session.model_key or "").strip() or None
    mk = requested_mk
    mk_fallback = False
    if mk and ai_client._explicit_config(db, user.id, mk) is None:
        mk_fallback = True
        mk = None
    if mk and mk != (session.model_key or ""):
        # 本轮明确选了可用模型：持久化到会话，后续轮继续用它
        session.model_key = mk
        db.commit()

    # 图片输入校验：只接受 data:image/...;base64 的小图，文档一律不收
    images = [s for s in (body.images or []) if isinstance(s, str) and s.startswith("data:image/")]
    if images and len(images) > 4:
        raise HTTPException(status_code=422, detail="一轮最多附 4 张图片")
    if any(len(s) > 3_000_000 for s in images):
        raise HTTPException(status_code=422, detail="单张图片不能超过 2MB，请压缩后再发")

    cfg_upfront = ai_client.resolve_model_config(db, user_id=user.id, model_key=mk)
    if images and not bool(getattr(cfg_upfront, "supports_vision", False)):
        raise HTTPException(status_code=422, detail="当前模型未开启「支持图片输入」，请在 AI模型配置 里勾选后重试")
    model_label = _model_label(cfg_upfront)
    # key 一律回「实际生效的模型键」：显式指定时就是它；走默认链（含回退）时
    # 用 default_model_key 算出链的落点，前端和测试才能对上「到底在用哪个」。
    effective_key = mk
    if effective_key is None:
        effective_key = ai_client.default_model_key(db, user.id)
    model_info = {
        "key": effective_key,
        "requested": requested_mk,
        "name": cfg_upfront.name,
        "model": cfg_upfront.model,
        "source": cfg_upfront.source,
        "source_label": ai_client.SOURCE_LABELS.get(cfg_upfront.source, cfg_upfront.source),
        "fallback": mk_fallback,
    }

    # 1. 用户消息先落库
    user_msg = models.ChatMessage(
        session_id=session.id, user_id=user.id,
        role="user", content=body.content, mode="real",
    )
    db.add(user_msg)
    db.commit()
    db.refresh(user_msg)

    # 2. 拼历史（按模型上下文长度裁剪，从最早的消息开始丢，永远保留最近的）
    history = db.scalars(
        select(models.ChatMessage)
        .where(
            models.ChatMessage.session_id == session.id,
            models.ChatMessage.user_id == user.id,
        )
        .order_by(models.ChatMessage.id.desc())
        .limit(200)
    ).all()
    history = list(reversed(history))
    today_text = f"{date.today().isoformat()}（星期{'一二三四五六日'[date.today().weekday()]}）"
    fallback = next(
        (p["content"] for p in schema_seed.PROMPTS if p["code"] == "CHAT_TUTOR"),
        "你是「知页 StudyLeaf」的学习教练，用简体中文直接、准确、系统地讲解，只讲知识本身。",
    ).replace("{today}", today_text)
    system_prompt = ai_client.resolve_prompt(
        db, "CHAT_TUTOR", fallback, {"today": today_text}
    )
    llm_messages = [{"role": "system", "content": system_prompt}]
    # 上下文预算：模型上下文长度 - 本次最大输出 - 系统提示 - 余量
    budget = max(
        512,
        int(getattr(cfg_upfront, "context_length", 32768) or 32768)
        - int(getattr(cfg_upfront, "max_tokens", 4096) or 4096)
        - _estimate_tokens(system_prompt)
        - 256,
    )
    kept = _trim_history_by_budget(history, budget)
    dropped = len(history) - len(kept)
    if dropped > 0:
        logger.info("会话 %s 历史消息 %s 条超出上下文预算，已丢弃最早的 %s 条",
                    session.id, len(history), dropped)
    for idx_m, m in enumerate(kept):
        if images and m.id == user_msg.id:
            # 本轮带图：把最后一条用户消息换成 OpenAI 多模态格式
            parts: list[dict] = [{"type": "text", "text": body.content}]
            for img in images:
                parts.append({"type": "image_url", "image_url": {"url": img}})
            llm_messages.append({"role": "user", "content": parts})
        else:
            llm_messages.append({"role": m.role, "content": m.content})

    session.title = session.title if session.title != "新对话" else (body.content[:20] or "新对话")
    db.commit()

    asks_personal = bool(PERSONAL_DATA_RE.search(body.content or ""))
    tool_log: list[dict] = []
    ref_map: dict[str, int] = {}
    finished = False
    saved = False

    def fail(reason: str, mode: str = "error", *, prefix: str = "[调用失败] ") -> None:
        """失败收口：只发 error 帧 + 一条可辨认的失败消息，不伪造成功回答。"""
        nonlocal saved
        fail.payload = _sse({"type": "error", "message": reason, "mode": mode})
        if not saved:
            mid = _persist_message(
                session_id=session.id, user_id=user.id, role="assistant",
                content=prefix + reason, mode=mode, tool_log=tool_log,
                model_name=model_label,
            )
            saved = True
            fail.persisted_id = mid

    def generate():
        nonlocal finished, saved

        try:
            yield _sse({
                "type": "meta", "session_id": session.id,
                "user_message_id": user_msg.id, "mode": "pending",
                "model": model_info,
            })

            # ---- 模型根本没配置：直接明确报错，不冒充「查询失败」，也不伪造回答 ----
            unconfigured = is_mock_mode(cfg_upfront)
            if unconfigured:
                fail(UNCONFIGURED_MSG, mode="unconfigured", prefix="")
                yield fail.payload
                yield _sse({
                    "type": "persisted", "message_id": getattr(fail, "persisted_id", None),
                    "mode": "unconfigured",
                })
                return

            # ---- 受限工具决策 + 执行（只查当前用户自己的数据） ----
            calls, tool_err = chat_decide_tools(
                llm_messages, TOOL_DEFS, db=db, user_id=user.id, model_key=mk
            )
            if tool_err:
                # 决策失败：禁止继续生成自由回答，也不许模型声称查过
                reason = f"无法读取个人数据：工具决策失败（{tool_err}）。本轮未查询到你的数据，请重试。"
                fail(reason)
                yield fail.payload
                yield _sse({
                    "type": "persisted", "message_id": getattr(fail, "persisted_id", None),
                    "mode": "error",
                })
                return

            for idx_call, call in enumerate(calls):
                fn = call.get("function") or {}
                name = fn.get("name", "")
                raw_args = fn.get("arguments") or "{}"
                try:
                    args = json.loads(raw_args)
                    if not isinstance(args, dict):
                        args = {"__parse_error__": True}
                except (ValueError, TypeError):
                    args = {"__parse_error__": True}
                result = run_tool(db, user.id, name, args, ref_map)
                ok = not _result_has_error(result)
                tool_log.append({
                    "call_id": call.get("id") or f"call_{idx_call}",
                    "name": name, "args": args, "ok": ok, "result": result,
                })
                yield _sse({"type": "tool", "name": "参考内容", "ok": ok})

            ok_tools = [t for t in tool_log if t["ok"]]

            # 模型没调工具（或工具全失败）却问个人数据 → 服务端硬拦，不信自由回答
            if asks_personal and not ok_tools:
                reason = (
                    "无法读取个人数据：本轮没有成功查询到你的目标/任务/打卡/资料。"
                    "请稍后重试；在拿到真实数据前不会给出猜测。"
                )
                fail(reason, mode="error", prefix="")
                yield fail.payload
                yield _sse({
                    "type": "persisted", "message_id": getattr(fail, "persisted_id", None),
                    "mode": "error",
                })
                return

            # ---- 按 OpenAI 协议回填工具结果：assistant(tool_calls) + tool(tool_call_id) ----
            if tool_log:
                llm_messages.append({
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": t["call_id"],
                            "type": "function",
                            "function": {
                                "name": t["name"],
                                "arguments": json.dumps(t["args"], ensure_ascii=False),
                            },
                        }
                        for t in tool_log
                    ],
                })
                for t in tool_log:
                    llm_messages.append({
                        "role": "tool",
                        "tool_call_id": t["call_id"],
                        "content": t["result"],
                    })

            if ok_tools:
                # 不重复塞工具正文（已在 tool 消息里），只在系统提示里强调"必须基于真实数据"
                head = llm_messages[0]
                if head.get("role") == "system":
                    llm_messages[0] = {
                        "role": "system",
                        "content": (
                            head["content"]
                            + "\n本轮已获取所需信息：回答必须基于获取到的内容、充分展开讲透"
                            "（定义/原理/步骤/例子/易错点都要覆盖），不要编造，"
                            "并严格遵守不透露任何来源、标题、题号与检索过程的规则。"
                        ),
                    }

            # ---- 第二次模型调用：流式回答 ----
            # 部分厂商在流式模式下会用 DSML 文本标签而非标准 tool_calls 请求第二轮工具。
            # 兼容：拦截标签、解析并执行工具、再流式输出基于正文的回答；标签绝不展示给用户。
            dsml_mark = '<｜｜DSML｜｜'
            dsml_seen = False
            dsml_buffer = ''
            pending = ''
            full_parts: list[str] = []

            def _dsml_tail_prefix(s: str) -> int:
                for n in range(min(len(dsml_mark) - 1, len(s)), 0, -1):
                    if s.endswith(dsml_mark[:n]):
                        return n
                return 0

            stream = chat_stream(
                llm_messages,
                db=db,
                user_id=user.id,
                model_key=mk,
                reasoning_level=body.reasoning_level,
            )
            for chunk in stream:
                full_parts.append(chunk)
                if dsml_seen:
                    dsml_buffer += chunk
                    continue
                pending += chunk
                idx = pending.find(dsml_mark)
                if idx >= 0:
                    safe = pending[:idx]
                    if safe:
                        yield _sse({"type": "delta", "content": safe})
                    dsml_buffer = pending[idx:]
                    dsml_seen = True
                    pending = ''
                    continue
                keep = _dsml_tail_prefix(pending)
                cut = len(pending) - keep
                if cut > 0:
                    yield _sse({"type": "delta", "content": pending[:cut]})
                    pending = pending[cut:]
            if pending and not dsml_seen:
                yield _sse({"type": "delta", "content": pending})

            if dsml_seen:
                import re as _re
                invoke_re = _re.compile(
                    r'<｜｜DSML｜｜\s*invoke\s+name="([^"]+)"[^>]*>(.*?)</｜｜DSML｜｜\s*invoke>',
                    _re.S,
                )
                param_re = _re.compile(
                    r'<｜｜DSML｜｜\s*parameter\s+name="([^"]+)"[^>]*>(.*?)</｜｜DSML｜｜\s*parameter>',
                    _re.S,
                )
                dsml_calls = []
                for m in invoke_re.finditer(dsml_buffer):
                    name2 = m.group(1)
                    args2 = {}
                    for pm in param_re.finditer(m.group(2)):
                        raw = pm.group(2).strip()
                        if raw.lower() in ('true', 'false'):
                            args2[pm.group(1)] = raw.lower() == 'true'
                        elif raw.isdigit():
                            args2[pm.group(1)] = int(raw)
                        else:
                            args2[pm.group(1)] = raw
                    dsml_calls.append((name2, args2))
                assistant_said = _re.sub(r'<｜｜DSML｜｜.*', '', ''.join(full_parts), flags=_re.S).strip()
                if assistant_said:
                    llm_messages.append({"role": "assistant", "content": assistant_said})
                for name2, args2 in dsml_calls:
                    cid = f"dsml_{len(tool_log)}"
                    res2 = run_tool(db, user.id, name2, args2, ref_map)
                    ok2 = not _result_has_error(res2)
                    tool_log.append({
                        "call_id": cid, "name": name2, "args": args2, "ok": ok2, "result": res2,
                    })
                    yield _sse({"type": "tool", "name": "参考内容", "ok": ok2})
                    llm_messages.append({"role": "tool", "tool_call_id": cid, "content": res2})
                if dsml_calls:
                    llm_messages.append({
                        "role": "system",
                        "content": "工具结果已返回。现在直接给出最终答案，必须基于上面的正文，不要输出任何工具调用标签。",
                    })
                    stream = chat_stream(
                        llm_messages,
                        db=db,
                        user_id=user.id,
                        model_key=mk,
                        reasoning_level=body.reasoning_level,
                    )
                    full_parts = []
                    p2 = ''
                    for chunk in stream:
                        full_parts.append(chunk)
                        p2 += chunk
                        idx = p2.find(dsml_mark)
                        if idx >= 0:
                            p2 = p2[:idx]
                        else:
                            keep = _dsml_tail_prefix(p2)
                            cut = len(p2) - keep
                            if cut > 0:
                                yield _sse({"type": "delta", "content": p2[:cut]})
                                p2 = p2[cut:]
                    if p2:
                        yield _sse({"type": "delta", "content": p2})

            mode = getattr(stream, "mode", "real") or "real"
            error_msg = getattr(stream, "error", "") or ""

            if error_msg:
                # 未配置 Key / 认证失败 / 网络错误：明确报错，不伪造成功回答
                # 只有"根本没配 Key"才算 unconfigured；认证失败/网络错误一律 error，
                # 否则会把「Key 无效」误标成「未配置」，用户以为没填过 Key。
                if mode == "unconfigured" or "未配置" in error_msg:
                    stored_mode = "unconfigured"
                else:
                    stored_mode = "error"
                fail(error_msg, mode=stored_mode)
                yield fail.payload
                yield _sse({
                    "type": "persisted", "message_id": getattr(fail, "persisted_id", None),
                    "mode": stored_mode,
                })
                return

            full_text = getattr(stream, "full_text", "") or "".join(full_parts)
            if dsml_mark in full_text:
                full_text = full_text.split(dsml_mark)[0].strip()
            if asks_personal and ok_tools and not full_text.strip():
                # 有工具数据但模型吐了空串：仍然不许当成成功
                reason = "无法读取个人数据：模型没有返回可用回答，请重试。"
                fail(reason, prefix="")
                yield fail.payload
                yield _sse({
                    "type": "persisted", "message_id": getattr(fail, "persisted_id", None),
                    "mode": "error",
                })
                return

            yield _sse({"type": "done", "mode": mode, "content": full_text})
            mid = _persist_message(
                session_id=session.id, user_id=user.id, role="assistant",
                content=full_text, mode=mode, tool_log=tool_log,
                model_name=model_label,
            )
            saved = True
            yield _sse({"type": "persisted", "message_id": mid, "mode": mode})
            finished = True
        except GeneratorExit:
            # 客户端断开 / 取消：不落成功的空消息，留一条可辨认的取消状态
            if not finished and not saved:
                _persist_message(
                    session_id=session.id, user_id=user.id, role="assistant",
                    content="[已取消] 回答生成被中断，可以重试。", mode="cancelled",
                    tool_log=tool_log,
                    model_name=model_label,
                )
                saved = True
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("聊天流异常：%s", type(exc).__name__)
            if not finished and not saved:
                reason = "生成回答时出错，请稍后重试"
                fail(reason)
                try:
                    yield fail.payload
                    yield _sse({
                        "type": "persisted", "message_id": getattr(fail, "persisted_id", None),
                        "mode": "error",
                    })
                except RuntimeError:
                    pass  # 生成器已经在关闭过程中，落库状态已经完成

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.post("/sessions/{session_id}/messages/send", summary="一次性聊天回复（小程序端）")
async def send_message_once(
    session_id: int,
    body: schemas.ChatSendIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """复用 SSE 全流程，消费完所有帧后一次性返回最终回答，避免小程序流式兼容问题。"""
    resp = stream_message(session_id, body, db, user)
    parts: list[str] = []
    error = ""
    mode = "real"
    async for chunk in resp.body_iterator:
        text = chunk.decode("utf-8", errors="ignore") if isinstance(chunk, bytes) else str(chunk)
        for line in text.splitlines():
            if not line.startswith("data:"):
                continue
            try:
                frame = json.loads(line[5:].strip())
            except (ValueError, TypeError):
                continue
            ftype = frame.get("type")
            if ftype == "delta":
                parts.append(str(frame.get("content") or ""))
            elif ftype == "error":
                error = str(frame.get("message") or "生成回答失败")
            elif ftype == "done":
                mode = str(frame.get("mode") or mode)
    content = "".join(parts).strip()
    return {
        "ok": not error and bool(content),
        "content": content,
        "message": error or ("生成回答失败" if not content else ""),
        "mode": mode,
    }

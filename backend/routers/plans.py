"""AI 按天生成学习计划。

关键约束（技术难点 1 的延伸）：
- 模型返回裁 JSON → 逐天用 DayAI 校验 → 只落库合格的。
- 任何一步失败都返回 ok=false 的 200 响应，不写半截计划进库。
- 计划落库前先算好 task_date，前端表格直接能用。

replace 的语义：只清「一条打卡都没有」的旧计划。
有打卡记录的旧计划保留 —— 那是用户真实学习历史，不能因为重新生成就抹掉。
"""

import logging
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

import ai_client
import models
from config import settings
from database import get_db
from deps import get_current_user, own_user_ids
from guard import InflightGuard
from schemas import DayAI, PlanBrief, PlanGenerateIn, PlanGenerateOut, PlanOut, TaskOut

logger = logging.getLogger("study-planner.plan")

router = APIRouter(prefix="/api/plans", tags=["5-学习计划"])

MAX_DAYS = 60
MAX_KNOWLEDGE_IN_PROMPT = 40

SYSTEM_PROMPT = """你是一位严格的学习规划师，负责把知识点拆成可以每天执行的任务。

硬性要求：
1. 只输出 JSON 对象，不要输出任何解释、前言、markdown 围栏。
2. 结构必须是：
   {"title": "计划标题",
    "days": [
      {"day_index": 1,
       "title": "第1天任务名（不超过 30 字）",
       "content": "今天具体做什么，可操作的动作",
       "acceptance": "怎么算今天学会了（可验证的标准）",
       "est_minutes": 60}
    ]}
3. days 数组长度必须正好等于用户要求的天数，day_index 从 1 连续递增。
4. 任务要由浅入深，前面的天打基础，后面的天做整合。
5. acceptance 必须可验证，不要写"理解了""掌握了"这种没法检查的话。
6. est_minutes 是整数分钟，控制在 15 到 180 之间。"""


def _load_goal(db: Session, goal_id: int, user: models.User) -> models.Goal:
    goal = db.get(models.Goal, goal_id)
    if goal is None:
        raise HTTPException(status_code=404, detail="目标不存在")
    allowed = own_user_ids(db, user)
    if allowed is not None and goal.user_id not in allowed:
        raise HTTPException(status_code=404, detail="目标不存在")
    return goal


def _resolve_days(goal: models.Goal, body: PlanGenerateIn) -> int:
    """天数优先级：请求指定 > 目标起止日期 > 默认 7。"""
    if body.days:
        return min(body.days, MAX_DAYS)
    if goal.start_date and goal.end_date:
        span = (goal.end_date - goal.start_date).days + 1
        if span >= 1:
            return min(span, MAX_DAYS)
    return 7


def _resolve_start(goal: models.Goal, body: PlanGenerateIn) -> date:
    return body.start_date or goal.start_date or date.today()


def _build_context(db: Session, goal: models.Goal) -> tuple[str, str]:
    """返回 (喂给模型的上下文, 写进 plan.source_summary 的摘要)。"""
    points = list(
        db.scalars(
            select(models.KnowledgePoint)
            .where(models.KnowledgePoint.goal_id == goal.id)
            .order_by(models.KnowledgePoint.importance.desc(), models.KnowledgePoint.id.asc())
            .limit(MAX_KNOWLEDGE_IN_PROMPT)
        ).all()
    )
    materials = list(
        db.scalars(
            select(models.Material).where(
                models.Material.goal_id == goal.id,
                models.Material.user_id == goal.user_id,
                models.Material.parsed.is_(True),
            )
        ).all()
    )
    # 普通用户关联到本目标的系统内置资料（只读使用）
    builtins = list(
        db.scalars(
            select(models.BuiltinMaterial)
            .join(
                models.GoalBuiltinMaterial,
                models.GoalBuiltinMaterial.builtin_material_id == models.BuiltinMaterial.id,
            )
            .where(
                models.GoalBuiltinMaterial.goal_id == goal.id,
                models.GoalBuiltinMaterial.user_id == goal.user_id,
                models.BuiltinMaterial.parsed.is_(True),
            )
            .order_by(models.BuiltinMaterial.id.asc())
        ).all()
    )
    material_count = len(materials) + len(builtins)

    lines = []
    if points:
        lines.append("已提取的知识点（按重要性排序）：")
        for p in points:
            tag = f"[重要度{p.importance}]"
            lines.append(f"- {tag} {p.title}：{p.summary or '（无说明）'}")
    else:
        # 没提知识点就直接用资料开头，保证模型有东西可依
        lines.append("（该目标还没提取知识点，以下是资料原文摘要）")
        used = 0
        for m in materials:
            if used >= 60000:
                break
            # 与知识点提取同一套裁剪：保头保尾、段落边界断开
            piece = ai_client.budget_text(m.content_text or "", 60000 - used)
            lines.append(f"### {m.filename}\n{piece}")
            used += len(piece)
        for b in builtins:
            if used >= 60000:
                break
            piece = ai_client.budget_text(b.content_text or "", 60000 - used)
            lines.append(f"### 系统内置资料：{b.title}\n{piece}")
            used += len(piece)

    ctx = "\n".join(lines) if lines else "（该目标下还没有任何资料）"
    summary = (
        f"依据 {len(points)} 个知识点、{material_count} 份资料生成"
        if points
        else f"依据 {material_count} 份资料原文生成"
    )
    return ctx, summary


@router.post("/generate", response_model=PlanGenerateOut, summary="AI 生成按天计划")
def generate_plan(
    body: PlanGenerateIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    # 防连点：一次生成可能要一分钟，连点两下会生成两份、扣两次费用
    with InflightGuard(f"plan:{user.id}:{body.goal_id}"):
        return _generate_plan(body, db, user)


def _generate_plan(body: PlanGenerateIn, db: Session, user: models.User) -> PlanGenerateOut:
    goal = _load_goal(db, body.goal_id, user)

    # 至少得有资料（自己的资料 或 已关联的系统内置资料），否则生成出来的东西纯属编造
    has_material = db.scalar(
        select(models.Material.id)
        .where(
            models.Material.goal_id == goal.id,
            models.Material.user_id == goal.user_id,
            models.Material.parsed.is_(True),
        )
        .limit(1)
    )
    if not has_material:
        has_material = db.scalar(
            select(models.GoalBuiltinMaterial.id)
            .join(
                models.BuiltinMaterial,
                models.BuiltinMaterial.id == models.GoalBuiltinMaterial.builtin_material_id,
            )
            .where(
                models.GoalBuiltinMaterial.goal_id == goal.id,
                models.GoalBuiltinMaterial.user_id == goal.user_id,
                models.BuiltinMaterial.parsed.is_(True),
            )
            .limit(1)
        )
    if not has_material:
        raise HTTPException(
            status_code=400,
            detail="这个目标下还没有已解析的资料，请先上传资料或关联系统内置资料再生成计划",
        )

    days = _resolve_days(goal, body)
    start = _resolve_start(goal, body)
    context, source_summary = _build_context(db, goal)

    user_prompt = (
        f"学习目标：{goal.title}\n"
        f"目标说明：{goal.description or '（无）'}\n"
        f"每天可投入：{goal.daily_minutes} 分钟\n"
        f"计划天数：{days} 天\n"
        f"开始日期：{start.isoformat()}\n\n"
        f"{context}\n\n"
        f"请生成正好 {days} 天的学习计划 JSON。"
    )

    result = ai_client.ask_json(
        SYSTEM_PROMPT,
        user_prompt,
        mock_factory=ai_client.plan_mock(goal.title, days),
        db=db,
        prompt_code=ai_client.PROMPT_CODES["plan"],
        business_type="plan_generate",
        prompt_variables={"goalTitle": goal.title},
        user_id=user.id,
        goal_id=goal.id,
    )

    if not result.ok:
        logger.warning("计划生成失败：%s", result.error)
        return PlanGenerateOut(
            ok=False, mode=result.mode, message=f"AI 返回的内容无法使用：{result.error}"
        )

    data = result.data
    if not isinstance(data, dict):
        return PlanGenerateOut(ok=False, mode=result.mode, message="AI 返回的不是 JSON 对象，已放弃本次生成")

    raw_days = data.get("days")
    if not isinstance(raw_days, list) or not raw_days:
        return PlanGenerateOut(ok=False, mode=result.mode, message="AI 返回里没有 days 数组，已放弃本次生成")

    # 逐天校验
    good: list[DayAI] = []
    reasons: list[str] = []
    seen: set[int] = set()
    for idx, item in enumerate(raw_days[:MAX_DAYS], start=1):
        if not isinstance(item, dict):
            reasons.append(f"第 {idx} 条不是对象，已丢弃")
            continue
        try:
            day = DayAI.model_validate(item)
        except ValidationError as exc:
            first = exc.errors()[0]
            field = ".".join(str(x) for x in first.get("loc", []))
            reasons.append(f"第 {idx} 天 {field} 不合格（{first.get('msg', '')}），已丢弃")
            continue
        if day.day_index in seen:
            reasons.append(f"第 {idx} 天 day_index={day.day_index} 重复，已丢弃")
            continue
        seen.add(day.day_index)
        good.append(day)

    good.sort(key=lambda d: d.day_index)
    dropped = len(raw_days[:MAX_DAYS]) - len(good)

    if not good:
        return PlanGenerateOut(
            ok=False,
            mode=result.mode,
            message="AI 给的每一天都不合格，库里没有写入任何计划",
            dropped=dropped,
            dropped_reasons=reasons[:10],
        )

    # 有空洞（比如只给了 1、3、5 天）就重排成连续的 1..N，保证前端表格不跳号
    gaps = [d.day_index for d in good] != list(range(1, len(good) + 1))
    if gaps:
        reasons.append("AI 给的 day_index 不连续，已按顺序重排为 1..N")
        for i, d in enumerate(good, start=1):
            d.day_index = i

    plan_title = str(data.get("title") or f"{goal.title} · {len(good)} 天计划").strip()[:200]

    # replace：只清没有打卡记录的旧计划
    if body.replace:
        old_plans = list(db.scalars(select(models.Plan).where(models.Plan.goal_id == goal.id)).all())
        for p in old_plans:
            has_checkin = db.scalar(
                select(models.Checkin.id)
                .join(models.Task, models.Task.id == models.Checkin.task_id)
                .where(models.Task.plan_id == p.id)
                .limit(1)
            )
            if has_checkin:
                logger.info("旧计划 %s 有打卡记录，保留", p.id)
                continue
            db.delete(p)
        db.flush()

    plan = models.Plan(
        user_id=user.id,
        goal_id=goal.id,
        title=plan_title,
        source_summary=source_summary,
        ai_model=("mock" if result.mode == "mock" else settings.deepseek_model),
    )
    db.add(plan)
    db.flush()  # 拿到 plan.id

    # 学习日：目标设了「每周哪几天学」时，任务只落在这些天，其余日期顺延跳过。
    study_days = {int(x) for x in (goal.weekdays or "").split(",") if x.strip()}

    def task_date_for(day_index: int) -> date:
        if not study_days:
            return start + timedelta(days=day_index - 1)
        cur = start
        remaining = day_index
        while True:
            if cur.isoweekday() in study_days:
                remaining -= 1
                if remaining == 0:
                    return cur
            cur += timedelta(days=1)

    for d in good:
        db.add(
            models.Task(
                plan_id=plan.id,
                goal_id=goal.id,
                user_id=user.id,
                day_index=d.day_index,
                task_date=task_date_for(d.day_index),
                title=d.title,
                content=d.content or None,
                acceptance=d.acceptance or None,
                est_minutes=d.est_minutes,
                status="pending",
            )
        )
    db.commit()
    db.refresh(plan)

    logger.info("计划入库 plan=%s 天数=%d 丢弃=%d mode=%s", plan.id, len(good), dropped, result.mode)
    return PlanGenerateOut(
        ok=True,
        mode=result.mode,
        plan_id=plan.id,
        task_count=len(good),
        days=len(good),
        message=f"已生成 {len(good)} 天计划" + (f"，丢弃 {dropped} 条不合格数据" if dropped else ""),
        dropped=dropped,
        dropped_reasons=reasons[:10],
    )


@router.get("", response_model=list[PlanBrief], summary="计划列表")
def list_plans(
    goal_id: int | None = Query(default=None),
    scope: str = Query(default="mine", description="仅管理员可用 all"),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    allowed = own_user_ids(db, user, scope)
    stmt = select(models.Plan).order_by(models.Plan.id.desc())
    if allowed is not None:
        stmt = stmt.where(models.Plan.user_id.in_(allowed))
    if goal_id is not None:
        stmt = stmt.where(models.Plan.goal_id == goal_id)
    return list(db.scalars(stmt).all())


@router.get("/{plan_id}", response_model=PlanOut, summary="计划详情（含按天任务）")
def get_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    plan = db.get(models.Plan, plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="计划不存在")
    allowed = own_user_ids(db, user)
    if allowed is not None and plan.user_id not in allowed:
        raise HTTPException(status_code=404, detail="计划不存在")

    tasks = list(
        db.scalars(
            select(models.Task)
            .where(models.Task.plan_id == plan.id)
            .order_by(models.Task.day_index.asc(), models.Task.id.asc())
        ).all()
    )
    return PlanOut(
        id=plan.id,
        user_id=plan.user_id,
        goal_id=plan.goal_id,
        title=plan.title,
        source_summary=plan.source_summary,
        created_at=plan.created_at,
        tasks=[TaskOut.model_validate(t) for t in tasks],
    )


@router.delete("/{plan_id}", summary="删除计划（连带任务与打卡）")
def delete_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    plan = db.get(models.Plan, plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="计划不存在")
    allowed = own_user_ids(db, user)
    if allowed is not None and plan.user_id not in allowed:
        raise HTTPException(status_code=404, detail="计划不存在")
    db.delete(plan)
    db.commit()
    return {"deleted": True, "plan_id": plan_id}

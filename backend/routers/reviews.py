"""AI 阶段复盘（第 5 步）。

复盘不靠模型瞎猜：先把这段时间的真实打卡数据算成事实清单，
再让模型基于事实写总结和建议。模型返回仍然走 JSON 裁剪 + Pydantic 校验。
"""

import logging
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

import ai_client
import models
from database import get_db
from deps import get_current_user, own_user_ids
from guard import InflightGuard
from routers.stats import calc_streak, checked_dates
from schemas import ReviewAI, ReviewGenerateOut, ReviewIn, ReviewOut

logger = logging.getLogger("study-planner.review")

router = APIRouter(prefix="/api/reviews", tags=["8-复盘"])

SYSTEM_PROMPT = """你是一位务实、不灌鸡汤的学习教练，负责给学员写阶段复盘。

复盘必须对照学员的真实学习记录，逐条说，不许泛泛而谈：
1. 只输出 JSON 对象，不要输出任何解释、前言、markdown 围栏。
2. 结构必须是：
   {"content": "阶段复盘正文（Markdown 格式）",
    "suggestions": "接下来具体怎么调整（3条以内，每条一句话，要能立刻执行）"}
3. content 必须按 Markdown 排版，分小节、逐条列出，结构固定为：
   ## 本阶段做了什么
   - 第 1 条：点了学员完成的任务（第几天、任务名、做了什么、验收情况）
   - 第 2 条：点了学员在 AI 助手里问/学了什么
   ## 本阶段掌握了什么
   - 逐条点名已掌握的知识点；没有就直说没有
   ## 卡在哪里
   - 逐条点名未完成的任务、断档的日期、没达到的验收标准，点名说，不用「进度偏慢」这种笼统话
   ## 下一步
   - 一条一条列出来，每条对应上面指出的问题
4. content 必须引用事实清单里出现的任务名称、知识点名称、AI 提问内容、日期。没有的事实一律不许编，没有可写的内容就直说没有。
5. 禁止使用「总体」「整体表现」「节奏健康」这类不含具体信息的套话，也不许写「你很努力」这类没有依据的空话。
6. suggestions 不要写「坚持就是胜利」这种废话，要写「把第 3 天的任务拆成两个 30 分钟」这种对应具体问题的动作，每条一行、前面加序号。
7. 排版硬性要求：每个小节标题独占一行，每条要点独占一行并以「- 」开头，小节之间空一行；严禁把多个小节或多条要点挤在同一段落里，手机端必须能一眼看清分点。"""


def _load_goal(db: Session, goal_id: int, user: models.User) -> models.Goal:
    goal = db.get(models.Goal, goal_id)
    if goal is None:
        raise HTTPException(status_code=404, detail="目标不存在")
    allowed = own_user_ids(db, user)
    if allowed is not None and goal.user_id not in allowed:
        raise HTTPException(status_code=404, detail="目标不存在")
    return goal


@router.post("/generate", response_model=ReviewGenerateOut, summary="AI 生成阶段复盘")
def generate_review(
    body: ReviewIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    # 防连点：复盘同样是一次慢调用，重复提交只会重复烧钱
    with InflightGuard(f"review:{user.id}:{body.goal_id}"):
        return _generate_review(body, db, user)


def _generate_review(body: ReviewIn, db: Session, user: models.User) -> ReviewGenerateOut:
    goal = _load_goal(db, body.goal_id, user)

    end = body.period_end or date.today()
    start = body.period_start or (end - timedelta(days=6))
    if start > end:
        raise HTTPException(status_code=400, detail="开始日期不能晚于结束日期")

    # ---- 用真实数据算出事实清单 ----
    tasks = list(
        db.scalars(select(models.Task).where(models.Task.goal_id == goal.id)).all()
    )
    if not tasks:
        raise HTTPException(status_code=400, detail="这个目标还没有学习计划，先生成计划再来复盘")

    total = len(tasks)
    done = sum(1 for t in tasks if t.status == "done")
    skipped = sum(1 for t in tasks if t.status == "skipped")
    percent = round(done / total * 100, 1) if total else 0.0

    checkins = list(
        db.scalars(
            select(models.Checkin)
            .join(models.Task, models.Task.id == models.Checkin.task_id)
            .where(
                models.Task.goal_id == goal.id,
                models.Checkin.checkin_at >= datetime.combine(start, datetime.min.time()),
                models.Checkin.checkin_at <= datetime.combine(end, datetime.max.time()),
            )
            .order_by(models.Checkin.checkin_at.asc())
        ).all()
    )
    checked_days = sorted({c.checkin_at.date() for c in checkins})
    streak = calc_streak(checked_dates(db, user.id), end)

    notes = [c.note for c in checkins if c.note]

    # ---- 区间内任务明细：复盘必须逐条对照这些内容 ----
    period_tasks = [t for t in tasks if not t.task_date or start <= t.task_date <= end]
    if not period_tasks:
        period_tasks = tasks  # 区间内没排日期就退化为全部任务
    done_tasks = [t for t in period_tasks if t.status == 'done']
    pending_tasks = [t for t in period_tasks if t.status == 'pending']
    skipped_tasks = [t for t in period_tasks if t.status == 'skipped']

    def _tname(t: models.Task) -> str:
        return t.title or '（无任务名）'

    # 知识点：按进度状态查，让复盘能点名到具体知识点
    progress_rows = list(
        db.execute(
            select(models.KnowledgeProgress, models.KnowledgePoint)
            .join(
                models.KnowledgePoint,
                models.KnowledgePoint.id == models.KnowledgeProgress.knowledge_point_id,
            )
            .where(
                models.KnowledgeProgress.user_id == user.id,
                models.KnowledgePoint.goal_id == goal.id,
            )
            .order_by(models.KnowledgeProgress.status.asc())
        ).all()
    )
    mastered_names = [p.title for (pg, p) in progress_rows if pg.status == 'mastered']
    learning_names = [p.title for (pg, p) in progress_rows if pg.status == 'learning']

    # ---- 事实清单：编号拼装，模型逐条读 ----
    facts: list[str] = [
        f"目标：{goal.title}",
        f"目标说明：{goal.description or '（无）'}",
        f"复盘区间：{start.isoformat()} 到 {end.isoformat()}",
        f"区间内任务：共 {len(period_tasks)} 个，已完成 {len(done_tasks)} 个，"
        f"未完成 {len(pending_tasks)} 个，跳过 {len(skipped_tasks)} 个",
        f"区间内打卡 {len(checkins)} 次，覆盖 {len(checked_days)} 天："
        + ("、".join(d.isoformat() for d in checked_days) if checked_days else "无"),
        f"当前连续打卡 {streak} 天",
    ]

    if done_tasks:
        lines = []
        for t in done_tasks[:12]:
            lines.append(
                f"- 已完成：第 {t.day_index} 天《{_tname(t)}》"
                f"（内容：{(t.content or '无')[:80]}"
                f"；验收：{(t.acceptance or '无')[:60]}）"
            )
        facts.append("本阶段已完成的任务明细：\n" + "\n".join(lines))
    else:
        facts.append("本阶段没有已完成的任务")

    if pending_tasks:
        lines = [
            f"- 未完成：第 {t.day_index} 天《{_tname(t)}》"
            + (f"（原定 {t.task_date.isoformat()}）" if t.task_date else "")
            for t in pending_tasks[:12]
        ]
        facts.append("本阶段还挂着没做的任务：\n" + "\n".join(lines))

    if skipped_tasks:
        lines = [
            f"- 已跳过：第 {t.day_index} 天《{_tname(t)}》"
            for t in skipped_tasks[:12]
        ]
        facts.append("本阶段被跳过的任务：\n" + "\n".join(lines))

    if mastered_names:
        facts.append("已掌握的知识点：" + "、".join(mastered_names[:15]))
    if learning_names:
        facts.append("正在学习的知识点：" + "、".join(learning_names[:15]))
    if not mastered_names and not learning_names:
        facts.append("本阶段没有已掌握或在学习中的知识点记录")

    # 真实学习计时：区间内已结束的计时会话，点名学了什么、各花了多少分钟
    study_rows = list(db.scalars(
        select(models.StudySession).where(
            models.StudySession.user_id == user.id,
            models.StudySession.status == "done",
            models.StudySession.ended_at >= datetime.combine(start, datetime.min.time()),
            models.StudySession.ended_at <= datetime.combine(end, datetime.max.time()),
        ).order_by(models.StudySession.ended_at.asc())
    ).all())
    if study_rows:
        total_min = round(sum(r.accum_seconds for r in study_rows) / 60, 1)
        detail = []
        for r in study_rows[:12]:
            name = "自由学习"
            if r.knowledge_point_id:
                kp = db.get(models.KnowledgePoint, r.knowledge_point_id)
                if kp: name = kp.title
            elif r.task_id:
                tk = db.get(models.Task, r.task_id)
                if tk: name = tk.title
            detail.append(f"《{name}》{round(r.accum_seconds / 60, 1)} 分钟")
        facts.append(f"本阶段真实学习计时共 {total_min} 分钟：" + "、".join(detail))
    else:
        facts.append("本阶段没有真实学习计时记录（没有点过开始学习）")

    if notes:
        facts.append("学员打卡备注：" + "；".join(notes[:10]))
    if body.extra_note:
        facts.append(f"学员补充：{body.extra_note}")

    # ---- AI 助手交流：学员在区间内向 AI 提出的问题与收到的答复，也纳入复盘 ----
    chat_sessions = list(
        db.scalars(
            select(models.ChatSession)
            .where(
                models.ChatSession.user_id == user.id,
                models.ChatSession.updated_at >= datetime.combine(start, datetime.min.time()),
            )
            .order_by(models.ChatSession.updated_at.asc())
        ).all()
    )
    chat_lines: list[str] = []
    for s in chat_sessions[:5]:
        msgs = list(
            db.scalars(
                select(models.ChatMessage)
                .where(
                    models.ChatMessage.session_id == s.id,
                    models.ChatMessage.created_at >= datetime.combine(start, datetime.min.time()),
                    models.ChatMessage.created_at <= datetime.combine(end, datetime.max.time()),
                )
                .order_by(models.ChatMessage.created_at.asc())
            ).all()
        )
        users_msgs = [m for m in msgs if m.role == 'user' and m.content.strip()]
        for m in users_msgs[:3]:
            chat_lines.append(
                f"- 会话「{(s.title or '新对话')[:20]}」：学员提问「{m.content.strip()[:80]}」"
            )
    if chat_lines:
        facts.append("学员在 AI 助手中的学习交流：\n" + "\n".join(chat_lines))
    else:
        facts.append("本阶段学员没有在 AI 助手中提问交流")

    user_prompt = "\n".join(facts) + "\n\n请基于以上事实，逐条对照写复盘 JSON。"

    result = ai_client.ask_json(
        SYSTEM_PROMPT,
        user_prompt,
        mock_factory=ai_client.review_mock(goal.title, done, total, streak),
        db=db,
        prompt_code=ai_client.PROMPT_CODES["review"],
        business_type="review",
        prompt_variables={
            "goalTitle": goal.title,
            "taskRecords": "\\n".join(facts),
        },
        user_id=user.id,
        goal_id=goal.id,
    )

    if not result.ok:
        logger.warning("复盘生成失败：%s", result.error)
        return ReviewGenerateOut(
            ok=False, mode=result.mode, message=f"AI 返回的内容无法使用：{result.error}"
        )

    data = result.data
    if not isinstance(data, dict):
        return ReviewGenerateOut(ok=False, mode=result.mode, message="AI 返回的不是 JSON 对象，已放弃")

    try:
        parsed = ReviewAI.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        field = ".".join(str(x) for x in first.get("loc", []))
        return ReviewGenerateOut(
            ok=False,
            mode=result.mode,
            message=f"AI 返回的复盘不合格（{field}：{first.get('msg', '')}），没有写入数据库",
        )

    review = models.Review(
        user_id=user.id,
        goal_id=goal.id,
        period_start=start,
        period_end=end,
        content=parsed.content,
        suggestions=parsed.suggestions,
    )
    db.add(review)
    db.commit()
    db.refresh(review)

    logger.info("复盘入库 review=%s goal=%s mode=%s", review.id, goal.id, result.mode)
    return ReviewGenerateOut(
        ok=True, mode=result.mode, review_id=review.id, message=f"复盘已生成（{start} 到 {end}）"
    )


@router.get("", response_model=list[ReviewOut], summary="复盘列表")
def list_reviews(
    goal_id: int | None = Query(default=None),
    scope: str = Query(default="mine", description="仅管理员可用 all"),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    allowed = own_user_ids(db, user, scope)
    stmt = select(models.Review).order_by(models.Review.id.desc())
    if allowed is not None:
        stmt = stmt.where(models.Review.user_id.in_(allowed))
    if goal_id is not None:
        stmt = stmt.where(models.Review.goal_id == goal_id)
    return list(db.scalars(stmt).all())


@router.get("/{review_id}", response_model=ReviewOut, summary="复盘详情")
def get_review(
    review_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    r = db.get(models.Review, review_id)
    if r is None:
        raise HTTPException(status_code=404, detail="复盘不存在")
    allowed = own_user_ids(db, user)
    if allowed is not None and r.user_id not in allowed:
        raise HTTPException(status_code=404, detail="复盘不存在")
    return r


@router.delete("/{review_id}", summary="删除复盘")
def delete_review(
    review_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    r = db.get(models.Review, review_id)
    if r is None:
        raise HTTPException(status_code=404, detail="复盘不存在")
    allowed = own_user_ids(db, user)
    if allowed is not None and r.user_id not in allowed:
        raise HTTPException(status_code=404, detail="复盘不存在")
    db.delete(r)
    db.commit()
    return {"deleted": True, "review_id": review_id}

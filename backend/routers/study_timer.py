"""真实学习计时：开始 / 暂停 / 继续 / 结束 / 查询当前，全部以服务端时间为准。"""
import logging
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

import models
import schemas
from database import get_db
from deps import get_current_user

logger = logging.getLogger("study-planner.timer")
router = APIRouter(prefix="/api/study", tags=["学习计时"])

MAX_IDLE_SECONDS = 24 * 3600  # 24 小时自动结算，与自定义倒计时上限（1440 分钟）一致


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


def _elapsed(row: models.StudySession, now: datetime) -> int:
    """当前这段正在跑的时间（秒）。"""
    if row.status != "running" or not row.started_at:
        return 0
    delta = int((now - row.started_at).total_seconds())
    return max(0, min(delta, MAX_IDLE_SECONDS))


def _label(db: Session, row: models.StudySession) -> str:
    if row.knowledge_point_id:
        p = db.get(models.KnowledgePoint, row.knowledge_point_id)
        if p:
            return p.title
    if row.task_id:
        t = db.get(models.Task, row.task_id)
        if t:
            return t.title
    return "自由学习"


def _out(db: Session, row: models.StudySession, now: datetime) -> schemas.TimerOut:
    return schemas.TimerOut(
        id=row.id, task_id=row.task_id, knowledge_point_id=row.knowledge_point_id,
        status=row.status, started_at=row.started_at,
        accum_seconds=row.accum_seconds,
        elapsed_seconds=row.accum_seconds + _elapsed(row, now),
        label=_label(db, row),
    )


def _running_row(db: Session, user_id: int) -> models.StudySession | None:
    return db.scalar(
        select(models.StudySession)
        .where(models.StudySession.user_id == user_id, models.StudySession.status == "running")
        .order_by(models.StudySession.id.desc())
    )


def _settle(db: Session, row: models.StudySession, now: datetime, done: bool = False) -> int:
    """结算当前正在跑的这段，返回累计秒数。"""
    if row.status == "running" and row.started_at:
        row.accum_seconds += _elapsed(row, now)
        row.started_at = None
    row.status = "done" if done else "paused"
    if done:
        row.ended_at = now
    return row.accum_seconds


def _flush_progress(db: Session, row: models.StudySession, total_seconds: int) -> None:
    """结束计时时把时长累加到对应知识点的学习进度。"""
    if not row.knowledge_point_id or total_seconds <= 0:
        return
    prog = db.scalar(
        select(models.KnowledgeProgress).where(
            models.KnowledgeProgress.user_id == row.user_id,
            models.KnowledgeProgress.knowledge_point_id == row.knowledge_point_id,
        )
    )
    if not prog:
        prog = models.KnowledgeProgress(
            user_id=row.user_id, knowledge_point_id=row.knowledge_point_id,
            status="learning", total_study_seconds=total_seconds,
        )
        db.add(prog)
    else:
        prog.total_study_seconds = (prog.total_study_seconds or 0) + total_seconds
    db.flush()


@router.get("/summary", response_model=schemas.StudySummaryOut, summary="真实学习时长汇总（可按目标筛选）")
def study_summary(
    goal_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    week_end = monday + timedelta(days=7)
    rows = list(db.scalars(
        select(models.StudySession).where(
            models.StudySession.user_id == user.id,
            models.StudySession.status == "done",
            models.StudySession.ended_at != None,
        )
    ).all())
    total = today_sec = week_sec = 0
    by_task: dict[str, int] = {}
    by_kp: dict[str, int] = {}
    for r in rows:
        sec = int(r.accum_seconds or 0)
        if not sec:
            continue
        # 按目标过滤：任务归属目标，或知识点归属目标
        if goal_id is not None:
            gid = None
            if r.task_id:
                t = db.get(models.Task, r.task_id)
                gid = t.goal_id if t else None
            elif r.knowledge_point_id:
                k = db.get(models.KnowledgePoint, r.knowledge_point_id)
                gid = k.goal_id if k else None
            if gid != goal_id:
                continue
        total += sec
        if r.task_id:
            key = str(r.task_id)
            by_task[key] = by_task.get(key, 0) + sec
        if r.knowledge_point_id:
            key = str(r.knowledge_point_id)
            by_kp[key] = by_kp.get(key, 0) + sec
        if r.ended_at:
            d = r.ended_at.date() if isinstance(r.ended_at, datetime) else r.ended_at
            if d == today:
                today_sec += sec
            if monday <= d < week_end:
                week_sec += sec
    return schemas.StudySummaryOut(
        total_seconds=total, today_seconds=today_sec, week_seconds=week_sec,
        by_task=by_task, by_knowledge_point=by_kp,
    )


@router.get("/timer/current", response_model=schemas.TimerOut | None, summary="获取当前进行中的计时")
def current_timer(
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    now = _now()
    row = _running_row(db, user.id)
    return _out(db, row, now) if row else None


@router.post("/timer/start", response_model=schemas.TimerOut, summary="开始/切换学习计时")
def start_timer(
    body: schemas.TimerStartIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    if not body.task_id and not body.knowledge_point_id:
        raise HTTPException(status_code=422, detail="请指定任务或知识点")
    if body.task_id and not db.get(models.Task, body.task_id):
        raise HTTPException(status_code=404, detail="任务不存在")
    if body.knowledge_point_id and not db.get(models.KnowledgePoint, body.knowledge_point_id):
        raise HTTPException(status_code=404, detail="知识点不存在")

    now = _now()
    # 同一用户只允许一个 running；已有则先结算
    old = _running_row(db, user.id)
    if old:
        _settle(db, old, now, done=True)
        _flush_progress(db, old, old.accum_seconds)

    # 复用同一个对象（暂停后继续）或新建
    row = db.scalar(
        select(models.StudySession).where(
            models.StudySession.user_id == user.id,
            models.StudySession.task_id == body.task_id,
            models.StudySession.knowledge_point_id == body.knowledge_point_id,
            models.StudySession.status.in_(["paused", "running"]),
        ).order_by(models.StudySession.id.desc())
    )
    if row:
        row.status = "running"
        row.started_at = now
        row.ended_at = None
    else:
        row = models.StudySession(
            user_id=user.id, task_id=body.task_id, knowledge_point_id=body.knowledge_point_id,
            status="running", started_at=now, accum_seconds=0,
        )
        db.add(row)
    db.commit()
    db.refresh(row)
    return _out(db, row, now)


@router.post("/timer/pause", response_model=schemas.TimerOut | None, summary="暂停计时")
def pause_timer(
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    now = _now()
    row = _running_row(db, user.id)
    if not row:
        return None
    _settle(db, row, now, done=False)
    db.commit()
    db.refresh(row)
    return _out(db, row, now)


@router.post("/timer/stop", response_model=schemas.TimerOut | None, summary="结束计时并累计时长")
def stop_timer(
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    now = _now()
    row = _running_row(db, user.id)
    if not row:
        # 没有 running 时，把最近一条 paused 的也结算为 done
        row = db.scalar(
            select(models.StudySession)
            .where(models.StudySession.user_id == user.id, models.StudySession.status == "paused")
            .order_by(models.StudySession.id.desc())
        )
        if not row:
            return None
    total = _settle(db, row, now, done=True)
    _flush_progress(db, row, total)
    db.commit()
    db.refresh(row)
    return _out(db, row, now)

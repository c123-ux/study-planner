"""打卡（第 5 步）。

一条规则贯穿全局：一个任务只能有一条打卡记录。
重复打卡返回 409，避免「连续天数」被同一任务刷出来。
"""

import logging
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import models
from database import get_db
from deps import get_current_user, own_user_ids
from schemas import CheckinDetailOut, CheckinIn, CheckinOut

logger = logging.getLogger("study-planner.checkin")

router = APIRouter(prefix="/api/checkins", tags=["6-打卡"])


def _load_task(db: Session, task_id: int, user: models.User) -> models.Task:
    t = db.get(models.Task, task_id)
    if t is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    allowed = own_user_ids(db, user)
    if allowed is not None and t.user_id not in allowed:
        raise HTTPException(status_code=404, detail="任务不存在")
    return t


@router.post("", response_model=CheckinOut, status_code=201, summary="打卡")
def create_checkin(
    body: CheckinIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """打卡 = 写一条 checkin + 把任务置 done。两步在同一个事务里。"""
    task = _load_task(db, body.task_id, user)

    existing = db.scalar(
        select(models.Checkin).where(
            models.Checkin.task_id == task.id, models.Checkin.user_id == task.user_id
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail=f"这个任务在 {existing.checkin_at:%Y-%m-%d %H:%M} 已经打过卡了，不要重复打",
        )

    checkin = models.Checkin(
        task_id=task.id,
        user_id=task.user_id,
        note=(body.note or "").strip() or None,
    )
    task.status = "done"
    db.add(checkin)
    try:
        db.commit()
    except IntegrityError:
        # 并发下另一个请求刚插了同一条打卡：唯一索引兜底，这里回滚并给出同样的 409
        db.rollback()
        raise HTTPException(status_code=409, detail="这个任务已经打过卡了，不要重复打") from None
    db.refresh(checkin)

    logger.info("打卡 task=%s user=%s", task.id, user.id)
    return checkin


@router.get("", response_model=list[CheckinDetailOut], summary="打卡记录")
def list_checkins(
    goal_id: int | None = Query(default=None),
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    scope: str = Query(default="mine", description="仅管理员可用 all"),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    allowed = own_user_ids(db, user, scope)
    stmt = (
        select(models.Checkin, models.Task)
        .join(models.Task, models.Task.id == models.Checkin.task_id)
        .order_by(models.Checkin.checkin_at.desc())
        .limit(limit)
    )
    if allowed is not None:
        stmt = stmt.where(models.Checkin.user_id.in_(allowed))
    if goal_id is not None:
        stmt = stmt.where(models.Task.goal_id == goal_id)
    if start is not None:
        stmt = stmt.where(models.Checkin.checkin_at >= datetime.combine(start, datetime.min.time()))
    if end is not None:
        stmt = stmt.where(models.Checkin.checkin_at <= datetime.combine(end, datetime.max.time()))

    out = []
    for checkin, task in db.execute(stmt).all():
        out.append(
            CheckinDetailOut(
                id=checkin.id,
                task_id=checkin.task_id,
                user_id=checkin.user_id,
                checkin_at=checkin.checkin_at,
                note=checkin.note,
                task_title=task.title,
                day_index=task.day_index,
                goal_id=task.goal_id,
            )
        )
    return out


@router.delete("/{checkin_id}", summary="撤销打卡")
def delete_checkin(
    checkin_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    c = db.get(models.Checkin, checkin_id)
    if c is None:
        raise HTTPException(status_code=404, detail="打卡记录不存在")
    allowed = own_user_ids(db, user)
    if allowed is not None and c.user_id not in allowed:
        raise HTTPException(status_code=404, detail="打卡记录不存在")

    # 撤销打卡，任务回到待办
    task = db.get(models.Task, c.task_id)
    if task is not None:
        task.status = "pending"

    db.delete(c)
    db.commit()
    return {"deleted": True, "checkin_id": checkin_id}


@router.delete("/by-task/{task_id}", summary="按任务撤销打卡")
def delete_checkin_by_task(
    task_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    task = _load_task(db, task_id, user)
    c = db.scalar(
        select(models.Checkin).where(
            models.Checkin.task_id == task.id, models.Checkin.user_id == task.user_id
        )
    )
    if c is None:
        raise HTTPException(status_code=404, detail="这个任务还没有打卡记录")
    task.status = "pending"
    db.delete(c)
    db.commit()
    return {"deleted": True, "task_id": task_id}

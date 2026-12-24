"""任务查询与状态修改（第 4 步）。

打卡动作在 routers/checkins.py（第 5 步），这里只负责「看」和「改状态」。
改状态到 done 时也会补一条打卡记录，保证进度统计口径统一 ——
否则用户从任务表直接勾完成，连续打卡天数就统计不到。
"""

import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import models
from database import get_db
from deps import get_current_user, own_user_ids
from schemas import TaskOut, TaskUpdateIn

logger = logging.getLogger("study-planner.task")

router = APIRouter(prefix="/api/tasks", tags=["5-学习计划"])


def _load_task(db: Session, task_id: int, user: models.User) -> models.Task:
    t = db.get(models.Task, task_id)
    if t is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    allowed = own_user_ids(db, user)
    if allowed is not None and t.user_id not in allowed:
        raise HTTPException(status_code=404, detail="任务不存在")
    return t


@router.get("", response_model=list[TaskOut], summary="任务列表")
def list_tasks(
    goal_id: int | None = Query(default=None),
    plan_id: int | None = Query(default=None),
    task_date: date | None = Query(default=None, description="只看某一天"),
    status: str | None = Query(default=None, description="pending / done / skipped"),
    scope: str = Query(default="mine", description="仅管理员可用 all"),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    allowed = own_user_ids(db, user, scope)
    stmt = select(models.Task).order_by(models.Task.day_index.asc(), models.Task.id.asc())
    if allowed is not None:
        stmt = stmt.where(models.Task.user_id.in_(allowed))
    if goal_id is not None:
        stmt = stmt.where(models.Task.goal_id == goal_id)
    if plan_id is not None:
        stmt = stmt.where(models.Task.plan_id == plan_id)
    if task_date is not None:
        stmt = stmt.where(models.Task.task_date == task_date)
    if status is not None:
        if status not in {"pending", "done", "skipped"}:
            raise HTTPException(status_code=400, detail="status 只能是 pending / done / skipped")
        stmt = stmt.where(models.Task.status == status)
    return list(db.scalars(stmt).all())


@router.get("/today", response_model=list[TaskOut], summary="今日任务")
def today_tasks(
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """今天该做的：task_date == 今天；没有日期的任务（老数据）也带出来。"""
    today = date.today()
    stmt = (
        select(models.Task)
        .where(
            models.Task.user_id == user.id,
            (models.Task.task_date == today) | (models.Task.task_date.is_(None)),
        )
        .order_by(models.Task.day_index.asc(), models.Task.id.asc())
    )
    return list(db.scalars(stmt).all())


@router.get("/{task_id}", response_model=TaskOut, summary="任务详情")
def get_task(
    task_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    return _load_task(db, task_id, user)


@router.put("/{task_id}/status", response_model=TaskOut, summary="修改任务状态")
def update_task_status(
    task_id: int,
    body: TaskUpdateIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """done → 顺带补一条打卡；改回 pending/skipped → 删掉这条任务今天的打卡。"""
    task = _load_task(db, task_id, user)
    task.status = body.status

    existing = db.scalar(
        select(models.Checkin).where(
            models.Checkin.task_id == task.id, models.Checkin.user_id == task.user_id
        )
    )

    if body.status == "done" and existing is None:
        db.add(models.Checkin(task_id=task.id, user_id=task.user_id, note="从任务表直接标记完成"))
        try:
            db.commit()
        except IntegrityError:
            # 并发下打卡接口刚插了一条：唯一索引兜底，状态已经是 done，不重复插
            db.rollback()
    elif body.status != "done" and existing is not None:
        db.delete(existing)
        db.commit()
    else:
        db.commit()
    db.refresh(task)
    return task

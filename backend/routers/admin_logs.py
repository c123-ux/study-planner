"""AI 调用日志：列表 / 统计 / 删除（从 admin.py 拆出）。

权限口径（唯一真源）：
- 普通用户只能看、只能删自己的日志；
- 管理员看全部，可用 user_id 筛选，可删任何一条。
"""

from __future__ import annotations

from datetime import date as _date, timedelta as _td

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import models
from database import get_db
from deps import get_current_user
from schemas import AICallLogOut

router = APIRouter(prefix="/api/admin", tags=["9-管理配置"])


def _get_or_404(db: Session, model, row_id: int, label: str):
    row = db.get(model, row_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"{label}不存在")
    return row



@router.get("/ai-logs", response_model=list[AICallLogOut], summary="AI 调用日志列表")
def list_ai_logs(
    business_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
    model_name: str | None = Query(default=None),
    user_id: int | None = Query(default=None, description="仅管理员有效：按用户过滤；普通用户只能看自己"),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """普通用户只返回自己的日志；管理员看全部，可用 user_id 过滤。"""
    stmt = select(models.AICallLog)
    if user.role != "admin":
        stmt = stmt.where(models.AICallLog.user_id == user.id)
    elif user_id is not None:
        stmt = stmt.where(models.AICallLog.user_id == user_id)
    if business_type:
        stmt = stmt.where(models.AICallLog.business_type == business_type)
    if status:
        stmt = stmt.where(models.AICallLog.status == status)
    if model_name:
        stmt = stmt.where(models.AICallLog.model_name.like(f"%{model_name}%"))
    stmt = stmt.order_by(models.AICallLog.id.desc()).limit(limit)
    return list(db.scalars(stmt).all())


@router.get("/ai-logs/stats", summary="AI 调用统计")
def ai_log_stats(
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """统计口径与列表一致：普通用户只统计自己的，管理员统计全部。"""
    mine = [] if user.role == "admin" else [models.AICallLog.user_id == user.id]

    total = db.scalar(select(func.count(models.AICallLog.id)).where(*mine)) or 0
    success = db.scalar(
        select(func.count(models.AICallLog.id))
        .where(models.AICallLog.status == "success", *mine)
    ) or 0
    failed = total - success
    by_type = dict(db.execute(
        select(models.AICallLog.business_type, func.count(models.AICallLog.id))
        .where(*mine)
        .group_by(models.AICallLog.business_type)
    ).all())
    avg_ms = db.scalar(select(func.avg(models.AICallLog.duration_ms)).where(*mine)) or 0

    # ---- 用量统计（参照 ZCode 用量页）：token 合计/峰值/连续天数/每日趋势 ----
    from datetime import date as _date, timedelta as _td

    total_tokens = int(db.scalar(
        select(func.coalesce(func.sum(models.AICallLog.total_tokens), 0)).where(*mine)
    ) or 0)
    daily_rows = db.execute(
        select(
            func.date(models.AICallLog.created_at),
            func.coalesce(func.sum(models.AICallLog.total_tokens), 0),
            func.count(models.AICallLog.id),
        ).where(*mine)
        .group_by(func.date(models.AICallLog.created_at))
        .order_by(func.date(models.AICallLog.created_at))
    ).all()
    daily = [{"date": str(r[0]), "tokens": int(r[1]), "calls": int(r[2])} for r in daily_rows]
    peak_day_tokens = max((d["tokens"] for d in daily), default=0)
    day_set = {d["date"] for d in daily}
    cur = 0
    cursor = _date.today()
    while cursor.isoformat() in day_set:
        cur += 1
        cursor -= _td(days=1)
    longest = run = 0
    prev = None
    for d in sorted(day_set):
        dd = _date.fromisoformat(d)
        run = run + 1 if prev is not None and (dd - prev).days == 1 else 1
        longest = max(longest, run)
        prev = dd
    by_model_rows = db.execute(
        select(
            models.AICallLog.model_name,
            func.coalesce(func.sum(models.AICallLog.total_tokens), 0),
            func.count(models.AICallLog.id),
        ).where(*mine).group_by(models.AICallLog.model_name)
        # 按 token 用量从大到小排：前端饼图/图例取前几名，排序错了就会把 0 用量的模型排前面
        .order_by(func.coalesce(func.sum(models.AICallLog.total_tokens), 0).desc())
    ).all()
    # 按日 × 模型拆开的用量：前端趋势图悬停时显示「当天每个模型各用了多少」
    daily_model_rows = db.execute(
        select(
            func.date(models.AICallLog.created_at),
            models.AICallLog.model_name,
            func.coalesce(func.sum(models.AICallLog.total_tokens), 0),
            func.count(models.AICallLog.id),
        ).where(*mine)
        .group_by(func.date(models.AICallLog.created_at), models.AICallLog.model_name)
        .order_by(func.date(models.AICallLog.created_at))
    ).all()
    daily_by_model: dict[str, list[dict]] = {}
    for day, mname, mtokens, mcalls in daily_model_rows:
        daily_by_model.setdefault(str(day), []).append({
            "model": mname or "未知模型",
            "tokens": int(mtokens),
            "calls": int(mcalls),
        })
    return {
        "total": total, "success": success, "failed": failed,
        "by_type": by_type, "avg_duration_ms": round(float(avg_ms), 1),
        "success_rate": round(success / total * 100, 1) if total else 0.0,
        "total_tokens": total_tokens,
        "peak_day_tokens": peak_day_tokens,
        "current_streak_days": cur,
        "longest_streak_days": longest,
        "daily": daily[-120:],
        "daily_by_model": [
            {"date": d, "models": daily_by_model[d]}
            for d in sorted(daily_by_model)[-120:]
        ],
        "by_model": [
            {"model": m or "未知模型", "tokens": int(t), "calls": int(c)}
            for m, t, c in by_model_rows
        ],
    }


@router.delete("/ai-logs/{row_id}", summary="删除单条 AI 日志")
def delete_ai_log(
    row_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """普通用户只能删自己的；管理员可以删任何一条。别人的日志对普通用户一律 404。"""
    row = _get_or_404(db, models.AICallLog, row_id, "AI 调用日志")
    if user.role != "admin" and row.user_id != user.id:
        raise HTTPException(status_code=404, detail="AI 调用日志不存在")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": row_id}


@router.get("/ai-logs/{row_id}", response_model=AICallLogOut, summary="单条 AI 日志详情")
def get_ai_log(
    row_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """与列表同口径：普通用户拿别人的日志一律 404，管理员可看任何一条。"""
    row = _get_or_404(db, models.AICallLog, row_id, "AI 调用日志")
    if user.role != "admin" and row.user_id != user.id:
        raise HTTPException(status_code=404, detail="AI 调用日志不存在")
    return row




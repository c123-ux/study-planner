"""系统内置资料——普通用户端（只读查看 + 关联到自己的学习目标）。

- 普通用户只能查看、关联、取消关联；不能上传/编辑/删除（那些只在 /api/admin 下）。
- 关联后，AI 提取知识点、生成计划时会自动把该内置资料的正文一起喂给模型。
- 所有归属校验只看 Token 身份：目标必须属于当前普通用户。
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import models
from database import get_db
from deps import get_current_user, own_user_ids
from schemas import (
    BuiltinLinkIn,
    BuiltinMaterialDetailOut,
    BuiltinMaterialUserOut,
)

logger = logging.getLogger("study-planner.builtin")

router = APIRouter(prefix="/api/builtin-materials", tags=["3-资料"])


def _own_goal(db: Session, goal_id: int, user: models.User) -> models.Goal:
    goal = db.get(models.Goal, goal_id)
    if goal is None:
        raise HTTPException(status_code=404, detail="目标不存在")
    allowed = own_user_ids(db, user)
    if allowed is not None and goal.user_id not in allowed:
        raise HTTPException(status_code=404, detail="目标不存在")
    return goal


def _category_name(db: Session, category_id: int | None, cat_map: dict[int, str] | None = None) -> str | None:
    if category_id is None:
        return None
    if cat_map is not None:
        return cat_map.get(category_id)
    cat = db.get(models.MaterialCategory, category_id)
    return cat.name if cat else None


def _user_out(
    row,
    db: Session,
    linked_goal_ids: list[int],
    goal_id: int | None = None,
    cat_map: dict[int, str] | None = None,
) -> BuiltinMaterialUserOut:
    # 列表查询用 SQL 的 CHAR_LENGTH 算字数，避免把正文大字段从数据库拉出来
    text_length = getattr(row, "text_len", None)
    if text_length is None:
        text_length = len(getattr(row, "content_text", "") or "")
    return BuiltinMaterialUserOut(
        id=row.id,
        title=row.title,
        description=row.description,
        filename=row.filename,
        file_type=row.file_type,
        category_id=row.category_id,
        category_name=_category_name(db, row.category_id, cat_map),
        created_at=row.created_at,
        text_length=int(text_length),
        linked=goal_id is not None and goal_id in linked_goal_ids,
        linked_goal_ids=linked_goal_ids,
    )


@router.get("", summary="系统内置资料列表（只读，分页）")
def list_builtin_user(
    goal_id: int | None = Query(default=None, description="传入目标 id 时，返回每份资料是否已关联到该目标"),
    keyword: str | None = Query(default=None, description="按标题/文件名/说明搜索"),
    category_id: int | None = Query(default=None, description="按分类筛选"),
    linked_goal_id: int | None = Query(default=None, description="只返回已关联到该目标的资料"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    if goal_id is not None:
        _own_goal(db, goal_id, user)
    if linked_goal_id is not None:
        _own_goal(db, linked_goal_id, user)

    # 分类名一次查全，消灭逐行 db.get 的 N+1 查询
    cat_map = {c.id: c.name for c in db.scalars(select(models.MaterialCategory)).all()}

    # 只暴露属于当前用户的目标 id，绝不下发别人的
    own_goal_ids = set(
        db.scalars(select(models.Goal.id).where(models.Goal.user_id == user.id)).all()
    )
    links = list(
        db.scalars(
            select(models.GoalBuiltinMaterial).where(
                models.GoalBuiltinMaterial.user_id == user.id,
                models.GoalBuiltinMaterial.goal_id.in_(own_goal_ids) if own_goal_ids else False,
            )
        ).all()
    )
    by_builtin: dict[int, list[int]] = {}
    for link in links:
        by_builtin.setdefault(link.builtin_material_id, []).append(link.goal_id)

    base = select(
        models.BuiltinMaterial.id,
        models.BuiltinMaterial.title,
        models.BuiltinMaterial.description,
        models.BuiltinMaterial.filename,
        models.BuiltinMaterial.file_type,
        models.BuiltinMaterial.category_id,
        models.BuiltinMaterial.created_at,
        func.char_length(models.BuiltinMaterial.content_text).label("text_len"),
    ).where(models.BuiltinMaterial.parsed.is_(True))

    if keyword and keyword.strip():
        kw = "%" + keyword.strip() + "%"
        base = base.where(
            models.BuiltinMaterial.title.like(kw)
            | models.BuiltinMaterial.filename.like(kw)
            | models.BuiltinMaterial.description.like(kw)
        )
    if category_id is not None:
        base = base.where(models.BuiltinMaterial.category_id == category_id)
    if linked_goal_id is not None:
        linked_ids = {
            bid for bid, gids in by_builtin.items() if linked_goal_id in gids
        }
        if not linked_ids:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        base = base.where(models.BuiltinMaterial.id.in_(linked_ids))

    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = list(
        db.execute(
            base.order_by(models.BuiltinMaterial.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    out = [
        _user_out(row, db, by_builtin.get(row.id, []), goal_id, cat_map)
        for row in rows
    ]
    return {"items": out, "total": total, "page": page, "page_size": page_size}


@router.get("/{bid}", response_model=BuiltinMaterialDetailOut, summary="系统内置资料详情（含正文，只读）")
def get_builtin_user(
    bid: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    row = db.get(models.BuiltinMaterial, bid)
    if row is None or not row.parsed:
        raise HTTPException(status_code=404, detail="系统内置资料不存在")
    linked_count = (
        db.query(models.GoalBuiltinMaterial)
        .filter(models.GoalBuiltinMaterial.builtin_material_id == bid, models.GoalBuiltinMaterial.user_id == user.id)
        .count()
    )
    return BuiltinMaterialDetailOut(
        id=row.id,
        title=row.title,
        description=row.description,
        filename=row.filename,
        file_type=row.file_type,
        parsed=row.parsed,
        category_id=row.category_id,
        category_name=_category_name(db, row.category_id),
        created_at=row.created_at,
        updated_at=row.updated_at,
        text_length=len(row.content_text or ""),
        linked_count=linked_count,
        content_text=row.content_text,
    )


@router.post("/{bid}/link", summary="把系统内置资料关联到我的学习目标（只读使用）")
def link_builtin(
    bid: int,
    body: BuiltinLinkIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    goal = _own_goal(db, body.goal_id, user)
    row = db.get(models.BuiltinMaterial, bid)
    if row is None or not row.parsed:
        raise HTTPException(status_code=404, detail="系统内置资料不存在")

    exists = db.scalar(
        select(models.GoalBuiltinMaterial.id).where(
            models.GoalBuiltinMaterial.goal_id == goal.id,
            models.GoalBuiltinMaterial.builtin_material_id == bid,
        )
    )
    if exists is None:
        db.add(
            models.GoalBuiltinMaterial(
                goal_id=goal.id, user_id=user.id, builtin_material_id=bid
            )
        )
        db.commit()
    logger.info("关联内置资料 user=%s goal=%s builtin=%s", user.id, goal.id, bid)
    return {"linked": True, "goal_id": goal.id, "builtin_material_id": bid}


@router.delete("/{bid}/link", summary="取消系统内置资料与我的目标的关联")
def unlink_builtin(
    bid: int,
    goal_id: int = Query(..., description="目标 id"),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    goal = _own_goal(db, goal_id, user)
    n = (
        db.query(models.GoalBuiltinMaterial)
        .filter(
            models.GoalBuiltinMaterial.goal_id == goal.id,
            models.GoalBuiltinMaterial.builtin_material_id == bid,
            models.GoalBuiltinMaterial.user_id == user.id,
        )
        .delete(synchronize_session=False)
    )
    db.commit()
    return {"linked": False, "goal_id": goal.id, "builtin_material_id": bid, "removed": n}

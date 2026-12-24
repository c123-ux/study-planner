"""全局数据版本（轻量实时同步）。

管理员在后台对「用户启用状态 / 学习方向 / 资料分类 / Prompt 模板 / 系统内置资料 / 内置资料关联」
做的任何改动都会改变这里的指纹。前端定时轮询这个指纹，一旦变化就自动重新拉取当前页面数据，
不需要用户手动刷新页面；账号被停用时这里返回 401，前端会立即退回登录页。
"""

from __future__ import annotations

from hashlib import sha1

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

import models
from database import get_db
from deps import get_current_user

router = APIRouter(prefix="/api/sync", tags=["系统同步"])


def _feed(h, db: Session, model, cols: list) -> None:
    h.update(model.__tablename__.encode("utf-8"))
    rows = db.execute(select(*cols)).all()
    # 排序后再哈希，保证数据库返回顺序不同也不会误报版本变化
    for token in sorted(repr(tuple(r)) for r in rows):
        h.update(token.encode("utf-8", "replace"))


@router.get("/version", summary="全局数据版本指纹（前端轮询自动同步用）")
def data_version(
    _: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    h = sha1()
    # 只包含管理员后台可修改、且普通用户页面会展示/依赖的数据，避免 AI 日志等高频写入造成无谓刷新
    _feed(h, db, models.User, [
        models.User.id, models.User.username, models.User.role, models.User.is_active,
    ])
    _feed(h, db, models.Direction, [
        models.Direction.id, models.Direction.name, models.Direction.code,
        models.Direction.stage, models.Direction.sort_order,
        models.Direction.status, models.Direction.description,
    ])
    _feed(h, db, models.MaterialCategory, [
        models.MaterialCategory.id, models.MaterialCategory.name,
        models.MaterialCategory.color, models.MaterialCategory.sort_order,
        models.MaterialCategory.status, models.MaterialCategory.description,
    ])
    _feed(h, db, models.PromptTemplate, [
        models.PromptTemplate.id, models.PromptTemplate.name,
        models.PromptTemplate.code, models.PromptTemplate.scene,
        models.PromptTemplate.variables, models.PromptTemplate.content,
        models.PromptTemplate.status, models.PromptTemplate.remark,
    ])
    _feed(h, db, models.BuiltinMaterial, [
        models.BuiltinMaterial.id, models.BuiltinMaterial.title,
        models.BuiltinMaterial.description, models.BuiltinMaterial.filename,
        models.BuiltinMaterial.file_type, models.BuiltinMaterial.category_id,
        models.BuiltinMaterial.updated_at,
    ])
    _feed(h, db, models.GoalBuiltinMaterial, [
        models.GoalBuiltinMaterial.id, models.GoalBuiltinMaterial.goal_id,
        models.GoalBuiltinMaterial.user_id, models.GoalBuiltinMaterial.builtin_material_id,
    ])
    return {"version": h.hexdigest()}

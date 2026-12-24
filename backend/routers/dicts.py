"""字典下拉接口（第二阶段：学习方向 / 资料分类联动）。

设计要点：
- 只返回 status=enabled 的项，停用的字典项不出现在任何用户下拉里。
- 任何登录用户可读（get_current_user），但不需要管理员权限——普通用户建目标/传资料时要选。
- 复用 DirectionOut / MaterialCategoryOut，不引入新 schema，前端类型也直接沿用。
- 排序按 sort_order,id，保证下拉顺序稳定。
"""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

import models
from database import get_db
from deps import get_current_user
from schemas import DirectionOut, MaterialCategoryOut

router = APIRouter(prefix="/api/dicts", tags=["2b-字典下拉"])


@router.get(
    "/directions",
    response_model=list[DirectionOut],
    summary="启用的学习方向（建目标下拉用）",
)
def enabled_directions(
    _: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[models.Direction]:
    return list(
        db.scalars(
            select(models.Direction)
            .where(models.Direction.status == "enabled")
            .order_by(models.Direction.sort_order, models.Direction.id)
        )
    )


@router.get(
    "/material-categories",
    response_model=list[MaterialCategoryOut],
    summary="启用的资料分类（上传资料下拉用）",
)
def enabled_categories(
    _: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[models.MaterialCategory]:
    return list(
        db.scalars(
            select(models.MaterialCategory)
            .where(models.MaterialCategory.status == "enabled")
            .order_by(models.MaterialCategory.sort_order, models.MaterialCategory.id)
        )
    )

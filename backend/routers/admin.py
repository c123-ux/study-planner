"""课程94：管理员配置与可观测模块。

6 组接口：
1. 学习方向管理   /api/admin/directions
2. 资料分类管理   /api/admin/material-categories
3. AI 模型配置    /api/admin/ai-models
4. Prompt 模板    /api/admin/prompts
5. AI 调用日志    /api/admin/ai-logs
6. 用户信息管理   /api/admin/users

越权防护：全部依赖 require_admin，普通用户一律 404（不暴露接口存在）。
所有 CRUD 只认 Token 身份，请求体里没有 userId 这种可伪造参数。
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

import models
from database import get_db
from deps import get_current_user, require_admin
from schemas import (
    AdminOverviewOut,
    AdminUserOut,
    AdminUserSetActiveIn,
    DirectionIn,
    DirectionOut,
    MaterialCategoryIn,
    MaterialCategoryOut,
    PromptTemplateIn,
    PromptTemplateOut,
)

logger = logging.getLogger("study-planner.admin")

router = APIRouter(prefix="/api/admin", tags=["9-管理配置"])

# 本机模型扫描（admin_local）、系统模型配置（admin_models）、AI 日志（admin_logs）
# 拆在同目录的独立模块里，由 main.py 直接挂载，统一走 /api/admin 前缀。


def _get_or_404(db: Session, model, row_id: int, label: str):
    row = db.get(model, row_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"{label}不存在")
    return row


def _unique_conflict(db: Session, model, field, value: str, exclude_id: int | None, label: str):
    stmt = select(model).where(field == value)
    if exclude_id is not None:
        stmt = stmt.where(model.id != exclude_id)
    if db.scalar(stmt) is not None:
        raise HTTPException(status_code=409, detail=f"{label}「{value}」已存在")


def _apply(row, body, fields: list[str]) -> None:
    data = body.model_dump()
    for key in fields:
        setattr(row, key, data.get(key))


def _reject_if_referenced(db: Session, model, column, row_id: int, label: str, action: str) -> None:
    """字典项被业务数据引用时，禁止删除/停用，避免悬空关联或误删用户数据。

    已有目标/资料可能引用该字典项。硬删除会让外键置 NULL（丢分类信息），
    停用会让前端下拉选不到但老数据仍挂着——两种情况都要先告诉管理员有多少条引用，
    由他决定而不是静默破坏数据。
    """
    count = db.scalar(select(func.count()).select_from(model).where(column == row_id))
    if count and count > 0:
        raise HTTPException(
            status_code=409,
            detail=f"该{label}已被 {count} 条业务数据引用，不能{action}。请先修改或删除关联数据。",
        )


# ---------------- 1. 学习方向 ----------------

_DIR_FIELDS = ["name", "code", "stage", "sort_order", "status", "description"]


@router.get("/directions", response_model=list[DirectionOut], summary="学习方向列表")
def list_directions(
    status: str | None = Query(default=None, description="enabled/disabled 过滤"),
    keyword: str | None = Query(default=None, description="名称/编码模糊搜索"),
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    stmt = select(models.Direction)
    if status:
        stmt = stmt.where(models.Direction.status == status)
    if keyword:
        kw = f"%{keyword}%"
        stmt = stmt.where(
            or_(models.Direction.name.like(kw), models.Direction.code.like(kw))
        )
    stmt = stmt.order_by(models.Direction.sort_order.asc(), models.Direction.id.asc())
    return list(db.scalars(stmt).all())


@router.post("/directions", response_model=DirectionOut, status_code=201, summary="新增学习方向")
def create_direction(
    body: DirectionIn,
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    _unique_conflict(db, models.Direction, models.Direction.code, body.code.strip(), None, "方向编码")
    row = models.Direction(**body.model_dump())
    row.code = row.code.strip()
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.put("/directions/{row_id}", response_model=DirectionOut, summary="编辑学习方向")
def update_direction(
    row_id: int, body: DirectionIn,
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    row = _get_or_404(db, models.Direction, row_id, "学习方向")
    _unique_conflict(db, models.Direction, models.Direction.code, body.code.strip(), row_id, "方向编码")
    # 从启用改停用：若已有目标引用，拒绝，避免下拉选不到但老数据还挂着
    if body.status == "disabled" and row.status == "enabled":
        _reject_if_referenced(
            db, models.Goal, models.Goal.direction_id, row_id, "学习方向", "停用"
        )
    _apply(row, body, _DIR_FIELDS)
    row.code = row.code.strip()
    db.commit()
    db.refresh(row)
    return row


@router.delete("/directions/{row_id}", summary="删除学习方向")
def delete_direction(
    row_id: int,
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    row = _get_or_404(db, models.Direction, row_id, "学习方向")
    _reject_if_referenced(db, models.Goal, models.Goal.direction_id, row_id, "学习方向", "删除")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": row_id}


# ---------------- 2. 资料分类 ----------------

_CAT_FIELDS = ["name", "color", "sort_order", "status", "description"]


@router.get("/material-categories", response_model=list[MaterialCategoryOut], summary="资料分类列表")
def list_categories(
    status: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    stmt = select(models.MaterialCategory)
    if status:
        stmt = stmt.where(models.MaterialCategory.status == status)
    if keyword:
        stmt = stmt.where(models.MaterialCategory.name.like(f"%{keyword}%"))
    stmt = stmt.order_by(models.MaterialCategory.sort_order.asc(), models.MaterialCategory.id.asc())
    return list(db.scalars(stmt).all())


@router.post("/material-categories", response_model=MaterialCategoryOut, status_code=201, summary="新增资料分类")
def create_category(
    body: MaterialCategoryIn,
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    row = models.MaterialCategory(**body.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.put("/material-categories/{row_id}", response_model=MaterialCategoryOut, summary="编辑资料分类")
def update_category(
    row_id: int, body: MaterialCategoryIn,
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    row = _get_or_404(db, models.MaterialCategory, row_id, "资料分类")
    # 从启用改停用：若已有资料引用，拒绝
    if body.status == "disabled" and row.status == "enabled":
        _reject_if_referenced(
            db, models.Material, models.Material.category_id, row_id, "资料分类", "停用"
        )
    _apply(row, body, _CAT_FIELDS)
    db.commit()
    db.refresh(row)
    return row


@router.delete("/material-categories/{row_id}", summary="删除资料分类")
def delete_category(
    row_id: int,
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    row = _get_or_404(db, models.MaterialCategory, row_id, "资料分类")
    _reject_if_referenced(db, models.Material, models.Material.category_id, row_id, "资料分类", "删除")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": row_id}


# ---------------- 本机已部署模型扫描 ----------------
# 不写死端口：先用 netstat 列出本机所有正在监听的 TCP 端口，再逐个探测模型列表接口。
# 这样不管是 Ollama / LM Studio / llama.cpp / vLLM，还是别的自建推理服务，只要在本机跑着就能扫出来。

@router.get("/prompts", response_model=list[PromptTemplateOut], summary="Prompt 模板列表")
def list_prompts(
    scene: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    stmt = select(models.PromptTemplate)
    if scene:
        stmt = stmt.where(models.PromptTemplate.scene == scene)
    if keyword:
        kw = f"%{keyword}%"
        stmt = stmt.where(
            or_(models.PromptTemplate.name.like(kw), models.PromptTemplate.code.like(kw))
        )
    stmt = stmt.order_by(models.PromptTemplate.id.asc())
    return list(db.scalars(stmt).all())


@router.post("/prompts", response_model=PromptTemplateOut, status_code=201, summary="新增 Prompt 模板")
def create_prompt(
    body: PromptTemplateIn,
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    _unique_conflict(db, models.PromptTemplate, models.PromptTemplate.code, body.code.strip(), None, "模板编码")
    row = models.PromptTemplate(**body.model_dump())
    row.code = row.code.strip()
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.put("/prompts/{row_id}", response_model=PromptTemplateOut, summary="编辑 Prompt 模板")
def update_prompt(
    row_id: int, body: PromptTemplateIn,
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    row = _get_or_404(db, models.PromptTemplate, row_id, "Prompt 模板")
    _unique_conflict(db, models.PromptTemplate, models.PromptTemplate.code, body.code.strip(), row_id, "模板编码")
    _apply(row, body, _PROMPT_FIELDS)
    row.code = row.code.strip()
    db.commit()
    db.refresh(row)
    return row


@router.delete("/prompts/{row_id}", summary="删除 Prompt 模板")
def delete_prompt(
    row_id: int,
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    row = _get_or_404(db, models.PromptTemplate, row_id, "Prompt 模板")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": row_id}


# ---------------- 5. AI 调用日志 ----------------
# ---------------- 6. 用户信息管理 ----------------

@router.get("/users", response_model=list[AdminUserOut], summary="用户列表")
def list_users(
    keyword: str | None = Query(default=None),
    role: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    stmt = select(models.User)
    if keyword:
        stmt = stmt.where(models.User.username.like(f"%{keyword}%"))
    if role:
        stmt = stmt.where(models.User.role == role)
    stmt = stmt.order_by(models.User.id.asc())
    return list(db.scalars(stmt).all())


@router.put("/users/{user_id}/active", response_model=AdminUserOut, summary="启用/停用用户")
def set_user_active(
    user_id: int, body: AdminUserSetActiveIn,
    db: Session = Depends(get_db),
    admin: models.User = Depends(require_admin),
):
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="不能停用当前登录的自己")
    row = _get_or_404(db, models.User, user_id, "用户")
    row.is_active = body.is_active
    db.commit()
    db.refresh(row)
    logger.info("管理员 %s %s 用户 id=%s", admin.id,
                "启用" if body.is_active else "停用", user_id)
    return row


@router.get("/overview", response_model=AdminOverviewOut, summary="管理后台数据概览")
def admin_overview(
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    """全站数据的只读统计，管理员登录后首屏用。"""
    def cnt(model, *where):
        return db.scalar(select(func.count(model.id)).where(*where)) or 0

    return AdminOverviewOut(
        users_total=cnt(models.User),
        users_active=cnt(models.User, models.User.is_active.is_(True)),
        users_admin=cnt(models.User, models.User.role == "admin"),
        users_student=cnt(models.User, models.User.role != "admin"),
        goals_total=cnt(models.Goal),
        goals_active=cnt(models.Goal, models.Goal.status == "active"),
        materials_total=cnt(models.Material),
        builtin_materials_total=cnt(models.BuiltinMaterial),
        builtin_links_total=cnt(models.GoalBuiltinMaterial),
        knowledge_points_total=cnt(models.KnowledgePoint),
        plans_total=cnt(models.Plan),
        tasks_total=cnt(models.Task),
        tasks_done=cnt(models.Task, models.Task.status == "done"),
        checkins_total=cnt(models.Checkin),
        reviews_total=cnt(models.Review),
        ai_logs_total=cnt(models.AICallLog),
        ai_logs_success=cnt(models.AICallLog, models.AICallLog.status == "success"),
        directions_total=cnt(models.Direction),
        categories_total=cnt(models.MaterialCategory),
        prompts_total=cnt(models.PromptTemplate),
    )


_PROMPT_FIELDS = ["name", "code", "scene", "variables", "content", "status", "remark"]

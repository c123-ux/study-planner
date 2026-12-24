"""学习目标增删改查。

权限铁律（对应用户要求 5）：
- 查询范围由后端按 Token 身份决定：普通用户永远只看到自己；admin 可看全部。
- 单条读写都要先按 id 取，再校验归属，不属于本人一律 404（不是 403，
  免得别人靠状态码猜哪些 id 存在）。
"""

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

import models
from config import settings
from database import get_db
from deps import get_current_user, own_user_ids
from schemas import DeletePreviewOut, GoalCreateIn, GoalOut, GoalUpdateIn

logger = logging.getLogger("study-planner.goal")

router = APIRouter(prefix="/api/goals", tags=["2-学习目标"])


def _load_owned_goal(db: Session, goal_id: int, user: models.User) -> models.Goal:
    """取一条目标并确认当前用户有权碰它。无权/不存在都回 404。"""
    goal = db.get(models.Goal, goal_id)
    if goal is None:
        raise HTTPException(status_code=404, detail="目标不存在")

    allowed = own_user_ids(db, user)
    if allowed is not None and goal.user_id not in allowed:
        # 别人的目标：说"不存在"，不泄露它到底存不存在
        raise HTTPException(status_code=404, detail="目标不存在")
    return goal


def _validate_direction(db: Session, direction_id: int | None) -> None:
    """服务端校验学习方向：提交的值必须存在且 enabled。

    前端传的字典项一律不信，这里按 id 查库；None 表示不指定（兼容旧数据）。
    """
    if direction_id is None:
        return
    direction = db.get(models.Direction, direction_id)
    if direction is None or direction.status != "enabled":
        raise HTTPException(status_code=422, detail="学习方向不存在或已停用，请重新选择")


def _normalize_weekdays(raw: str | None) -> str | None:
    """把 "3,1,3" 归一成 "1,3"；7 天全选或空都当作「每天」存 NULL。"""
    if raw is None:
        return None
    days = sorted({int(x) for x in raw.split(",") if x.strip()})
    if not days or len(days) >= 7:
        return None
    return ",".join(str(d) for d in days)


def _with_direction_name(db: Session, goal: models.Goal) -> dict:
    """把 ORM 对象转成带 direction_name 的字典，供 GoalOut 序列化。

    direction_name 是展示名：优先用户自填的名称，其次字典项名称。
    """
    data = {
        "id": goal.id,
        "user_id": goal.user_id,
        "title": goal.title,
        "description": goal.description,
        "acceptance": goal.acceptance,
        "start_date": goal.start_date,
        "end_date": goal.end_date,
        "daily_minutes": goal.daily_minutes,
        "status": goal.status,
        "direction_id": goal.direction_id,
        "direction_name": goal.direction_name,
        "weekdays": goal.weekdays,
        "created_at": goal.created_at,
    }
    if not data["direction_name"] and goal.direction_id is not None:
        direction = db.get(models.Direction, goal.direction_id)
        data["direction_name"] = direction.name if direction else None
    return data


@router.get("", response_model=list[GoalOut], summary="我的目标列表")
def list_goals(
    status_filter: str | None = Query(default=None, alias="status", description="active/done/archived"),
    scope: str = Query(default="mine", description="仅管理员可用 all 查看全部目标"),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """普通用户只会返回自己的；admin 传 scope=all 才返回全部。"""
    allowed = own_user_ids(db, user, scope)

    stmt = select(models.Goal).order_by(models.Goal.created_at.desc(), models.Goal.id.desc())
    if allowed is not None:
        stmt = stmt.where(models.Goal.user_id.in_(allowed))
    if status_filter is not None:
        stmt = stmt.where(models.Goal.status == status_filter)

    return [_with_direction_name(db, g) for g in db.scalars(stmt).all()]


@router.post(
    "",
    response_model=GoalOut,
    status_code=status.HTTP_201_CREATED,
    summary="新建学习目标",
)
def create_goal(body: GoalCreateIn, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    """user_id 一律取 Token 里的人，前端传了也不认。"""
    if body.start_date and body.end_date and body.end_date < body.start_date:
        raise HTTPException(status_code=422, detail="结束日期不能早于开始日期")
    _validate_direction(db, body.direction_id)

    goal = models.Goal(
        user_id=user.id,
        title=body.title,
        description=body.description,
        acceptance=(body.acceptance or "").strip() or None,
        start_date=body.start_date,
        end_date=body.end_date,
        daily_minutes=body.daily_minutes,
        status="active",
        direction_id=body.direction_id,
        direction_name=(body.direction_name or "").strip() or None,
        weekdays=_normalize_weekdays(body.weekdays),
    )
    db.add(goal)
    db.commit()
    db.refresh(goal)
    logger.info("新建目标 id=%s user_id=%s direction_id=%s", goal.id, user.id, goal.direction_id)
    return _with_direction_name(db, goal)


@router.get("/{goal_id}", response_model=GoalOut, summary="目标详情")
def get_goal(goal_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    return _with_direction_name(db, _load_owned_goal(db, goal_id, user))


@router.put("/{goal_id}", response_model=GoalOut, summary="修改目标")
def update_goal(
    goal_id: int,
    body: GoalUpdateIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    goal = _load_owned_goal(db, goal_id, user)

    data = body.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=422, detail="没有要修改的字段")

    start = data.get("start_date", goal.start_date)
    end = data.get("end_date", goal.end_date)
    if start and end and end < start:
        raise HTTPException(status_code=422, detail="结束日期不能早于开始日期")
    if "direction_id" in data:
        _validate_direction(db, data["direction_id"])
    if "direction_name" in data:
        data["direction_name"] = (data["direction_name"] or "").strip() or None
    if "acceptance" in data:
        data["acceptance"] = (data["acceptance"] or "").strip() or None
    if "weekdays" in data:
        data["weekdays"] = _normalize_weekdays(data["weekdays"])

    for field, value in data.items():
        setattr(goal, field, value)

    db.commit()
    db.refresh(goal)
    logger.info("修改目标 id=%s 字段=%s", goal.id, list(data))
    return _with_direction_name(db, goal)


@router.delete("/{goal_id}", response_model=DeletePreviewOut, summary="删除目标（先预览再删）")
def delete_goal(
    goal_id: int,
    preview: bool = Query(default=False, description="true 只统计不删除"),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """删除目标 = 拆掉整条链。

    两步走：
    1. preview=true 只返回会连带删掉多少条，其中「有打卡记录的任务数」单独标出来，
       让用户看清会丢多少真实学习记录。
    2. preview=false 按叶子到根的顺序显式删除：
       review → checkin → task → plan → knowledge_point → material → goal

    为什么不用只靠外键 CASCADE：CASCADE 是数据库层兜底，
    显式逐层删能在应用层留下准确的日志，也方便以后加软删除。
    """
    goal = _load_owned_goal(db, goal_id, user)

    task_ids = [
        t for (t,) in db.query(models.Task.id).filter(models.Task.goal_id == goal_id).all()
    ]

    counts = {
        "goal": 1,
        "review": db.query(models.Review).filter(models.Review.goal_id == goal_id).count(),
        "checkin": (
            db.query(models.Checkin).filter(models.Checkin.task_id.in_(task_ids)).count()
            if task_ids
            else 0
        ),
        "task": len(task_ids),
        "plan": db.query(models.Plan).filter(models.Plan.goal_id == goal_id).count(),
        "knowledge_point": db.query(models.KnowledgePoint)
        .filter(models.KnowledgePoint.goal_id == goal_id)
        .count(),
        "material": db.query(models.Material).filter(models.Material.goal_id == goal_id).count(),
        # 只是「关联关系」，不删除系统内置资料本身
        "builtin_link": db.query(models.GoalBuiltinMaterial)
        .filter(models.GoalBuiltinMaterial.goal_id == goal_id)
        .count(),
    }

    # 有打卡记录的任务数 —— 这是用户真正会心疼的数据
    checked_in_tasks = (
        db.query(models.Checkin.task_id)
        .filter(models.Checkin.task_id.in_(task_ids))
        .distinct()
        .count()
        if task_ids
        else 0
    )

    if preview:
        return DeletePreviewOut(
            goal_id=goal_id,
            goal_title=goal.title,
            would_delete=counts,
            checked_in_tasks=checked_in_tasks,
            deleted=False,
            message=(
                f"删除「{goal.title}」会连带删掉 {counts['task']} 个任务、"
                f"{counts['checkin']} 条打卡、{counts['review']} 份复盘、"
                f"{counts['material']} 份资料、{counts['knowledge_point']} 个知识点、"
                f"{counts['plan']} 个计划。其中 {checked_in_tasks} 个任务有打卡记录，删了不可恢复。"
            ),
        )

    # ---- 真正删除：叶子 → 根 ----
    deleted = {"review": 0, "checkin": 0, "task": 0, "plan": 0, "knowledge_point": 0, "material": 0, "builtin_link": 0}

    n = db.query(models.Review).filter(models.Review.goal_id == goal_id).delete(synchronize_session=False)
    deleted["review"] = n

    # 只删「目标-内置资料」关联，内置资料本身归管理员，绝不动
    n = (
        db.query(models.GoalBuiltinMaterial)
        .filter(models.GoalBuiltinMaterial.goal_id == goal_id)
        .delete(synchronize_session=False)
    )
    deleted["builtin_link"] = n

    if task_ids:
        n = (
            db.query(models.Checkin)
            .filter(models.Checkin.task_id.in_(task_ids))
            .delete(synchronize_session=False)
        )
        deleted["checkin"] = n

    n = db.query(models.Task).filter(models.Task.goal_id == goal_id).delete(synchronize_session=False)
    deleted["task"] = n

    n = db.query(models.Plan).filter(models.Plan.goal_id == goal_id).delete(synchronize_session=False)
    deleted["plan"] = n

    n = (
        db.query(models.KnowledgePoint)
        .filter(models.KnowledgePoint.goal_id == goal_id)
        .delete(synchronize_session=False)
    )
    deleted["knowledge_point"] = n

    # 资料文件先收集，等数据库删除**提交成功之后**再删磁盘：
    # 反过来的话，中途崩溃会留下「记录还在、文件没了」的半截状态。
    # （上一段的批量 delete 语句是立即执行的，这里查资料时链上子表已删干净。）
    materials = db.query(models.Material).filter(models.Material.goal_id == goal_id).all()
    file_paths = [m.file_path for m in materials if (m.file_path or "").strip()]

    n = (
        db.query(models.Material)
        .filter(models.Material.goal_id == goal_id)
        .delete(synchronize_session=False)
    )
    deleted["material"] = n

    goal_title = goal.title
    db.delete(goal)
    db.commit()

    # 数据库已落地：再清磁盘文件，删不掉只记日志，不影响结果
    upload_root = Path(settings.upload_dir)
    try:
        upload_root_resolved = upload_root.resolve()
    except OSError:
        upload_root_resolved = None
    for target in file_paths:
        try:
            path = Path(target)
            inside = path.parent == upload_root or (
                upload_root_resolved is not None and upload_root_resolved in path.resolve().parents
            )
            if not inside:
                logger.warning("资料文件不在上传目录内，跳过不删：%s", target)
                continue
            path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("删资料文件失败 %s：%s", target, type(exc).__name__)

    logger.info("删除目标 id=%s 实际删除=%s", goal_id, deleted)
    return DeletePreviewOut(
        goal_id=goal_id,
        goal_title=goal_title,
        would_delete=deleted,
        checked_in_tasks=checked_in_tasks,
        deleted=True,
        message=(
            f"已按叶子到根删除：复盘 {deleted['review']}、打卡 {deleted['checkin']}、"
            f"任务 {deleted['task']}、计划 {deleted['plan']}、知识点 {deleted['knowledge_point']}、"
            f"资料 {deleted['material']}、目标 1"
        ),
    )

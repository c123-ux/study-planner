"""AI 提取知识点。

关键约束（对应技术难点 1）：
- 模型返回先裁 ```json 围栏 → json.loads → Pydantic 逐条校验。
- 单条不合格只丢那一条，接口照常返回 200，并告知丢了几条、为什么。
- 整体解析失败（模型胡说八道）返回 ok=false 的 200 响应，不抛 500，
  也绝不把残缺数据写进库。
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

import ai_client
import models
from database import get_db
from deps import get_current_user, own_user_ids
from guard import InflightGuard
from schemas import ExtractIn, ExtractOut, KnowledgePointAI, KnowledgePointOut

logger = logging.getLogger("study-planner.knowledge")

router = APIRouter(prefix="/api/knowledge", tags=["4-知识点"])

# 一次喂给模型的原文上限，太长会烧 token 也会超上下文。
# 80000 字符约 4 万 token：绝大多数模型的上下文都装得下，
# 且不再只喂前 1.2 万字（那等于长资料的后半本白传）。
MAX_CONTEXT_CHARS = 80000
MAX_POINTS_PER_CALL = 30

SYSTEM_PROMPT = """你是一位擅长拆解学习材料的中文教研员。
你的任务：从用户给出的学习资料里，提炼出可以直接拿去排学习计划的知识点。

硬性要求：
1. 只输出 JSON 数组，不要输出任何解释、前言、markdown 围栏。
2. 数组里每个元素必须是这个结构：
   {"title": "知识点名称（不超过 30 字）",
    "summary": "两三句话说明它是什么、为什么重要",
    "importance": 1到5的整数（5 最重要）,
    "source_excerpt": "原文里能支撑这个知识点的片段，不超过 100 字"}
3. 提炼 5 到 15 个知识点，按重要性从高到低排列。
4. 不要编造资料里没有的内容。"""


def _load_goal(db: Session, goal_id: int, user: models.User) -> models.Goal:
    goal = db.get(models.Goal, goal_id)
    if goal is None:
        raise HTTPException(status_code=404, detail="目标不存在")
    allowed = own_user_ids(db, user)
    if allowed is not None and goal.user_id not in allowed:
        raise HTTPException(status_code=404, detail="目标不存在")
    return goal


@router.post("/extract", response_model=ExtractOut, summary="AI 提取知识点")
def extract_knowledge(
    body: ExtractIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """读资料 → 问模型 → 校验 → 落库。任何一步失败都给可读原因，不崩。"""
    # 防连点：同一用户对同一目标的提取在第一个没跑完前直接 409，不重复烧 token
    with InflightGuard(f"knowledge:{user.id}:{body.goal_id}"):
        return _extract_knowledge(body, db, user)


def _extract_knowledge(body: ExtractIn, db: Session, user: models.User) -> ExtractOut:
    goal = _load_goal(db, body.goal_id, user)

    # 指定了资料：那份资料必须存在、属于这个目标、且已解析（否则明确 404，不回误导性的 400）
    target_material: models.Material | None = None
    if body.material_id is not None:
        target_material = db.scalar(
            select(models.Material).where(
                models.Material.id == body.material_id,
                models.Material.goal_id == goal.id,
                models.Material.user_id == user.id,
                models.Material.parsed.is_(True),
            )
        )
        if target_material is None:
            raise HTTPException(status_code=404, detail="资料不存在或未解析成功")

    # 指定了系统内置资料：只能用它（须已关联到当前目标，普通用户只读不能改）
    target_builtin: models.BuiltinMaterial | None = None
    if body.builtin_material_id is not None:
        linked = db.scalar(
            select(models.GoalBuiltinMaterial.id).where(
                models.GoalBuiltinMaterial.goal_id == goal.id,
                models.GoalBuiltinMaterial.user_id == user.id,
                models.GoalBuiltinMaterial.builtin_material_id == body.builtin_material_id,
            )
        )
        if linked is None:
            raise HTTPException(status_code=404, detail="系统内置资料不存在或尚未关联到这个目标")
        target_builtin = db.get(models.BuiltinMaterial, body.builtin_material_id)
        if target_builtin is None or not target_builtin.parsed:
            raise HTTPException(status_code=404, detail="系统内置资料不存在或未解析成功")

    # 1. 收集要喂给模型的资料：用户自己的资料 + 已关联到该目标的系统内置资料
    stmt = select(models.Material).where(
        models.Material.goal_id == goal.id,
        models.Material.user_id == user.id,
        models.Material.parsed.is_(True),
    )
    if target_material is not None:
        stmt = stmt.where(models.Material.id == target_material.id)
    materials = list(db.scalars(stmt).all())

    builtins: list[models.BuiltinMaterial] = []
    if target_builtin is not None:
        materials = []
        builtins = [target_builtin]
    elif target_material is None:
        builtins = list(
            db.scalars(
                select(models.BuiltinMaterial)
                .join(
                    models.GoalBuiltinMaterial,
                    models.GoalBuiltinMaterial.builtin_material_id == models.BuiltinMaterial.id,
                )
                .where(
                    models.GoalBuiltinMaterial.goal_id == goal.id,
                    models.GoalBuiltinMaterial.user_id == user.id,
                    models.BuiltinMaterial.parsed.is_(True),
                )
                .order_by(models.BuiltinMaterial.id.asc())
            ).all()
        )

    if not materials and not builtins:
        raise HTTPException(
            status_code=400,
            detail="这个目标下还没有可用的已解析资料，请先上传资料或关联系统内置资料再提取知识点",
        )

    # 2. 拼上下文（用户资料优先，剩余预算给内置资料）
    chunks = []
    used = 0
    for m in materials:
        text = m.content_text or ""
        remain = MAX_CONTEXT_CHARS - used
        if remain <= 0:
            break
        # 每份资料按剩余预算做「保头保尾、段落边界断开」的裁剪，
        # 而不是硬砍：长资料的开头和结论都不丢。
        piece = ai_client.budget_text(text, remain)
        chunks.append(f"### 资料：{m.filename}\n{piece}")
        used += len(piece)
    for b in builtins:
        remain = MAX_CONTEXT_CHARS - used
        if remain <= 0:
            break
        piece = ai_client.budget_text(b.content_text or "", remain)
        chunks.append(f"### 系统内置资料：{b.title}\n{piece}")
        used += len(piece)

    context = "\n\n".join(chunks)
    first_name = materials[0].filename if materials else builtins[0].title
    user_prompt = (
        f"学习目标：{goal.title}\n"
        f"目标说明：{goal.description or '（无）'}\n\n"
        f"以下是资料原文：\n\n{context}\n\n"
        "请按要求输出知识点 JSON 数组。"
    )

    # 3. 调模型（没 Key 走 mock）
    result = ai_client.ask_json(
        SYSTEM_PROMPT,
        user_prompt,
        mock_factory=ai_client.knowledge_mock(first_name),
        db=db,
        prompt_code=ai_client.PROMPT_CODES["knowledge"],
        business_type="knowledge_extract",
        user_id=user.id,
        goal_id=goal.id,
    )

    if not result.ok:
        # 接口不崩：返回 200 + ok=false，前端按这个提示用户
        logger.warning("知识点提取失败：%s", result.error)
        return ExtractOut(
            ok=False,
            mode=result.mode,
            saved=0,
            dropped=0,
            message=f"AI 返回的内容无法使用：{result.error}",
        )

    data = result.data
    if isinstance(data, dict):
        # 有的模型会包一层 {"points": [...]}
        for key in ("points", "knowledge_points", "data", "items"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
    if not isinstance(data, list):
        return ExtractOut(
            ok=False,
            mode=result.mode,
            saved=0,
            dropped=0,
            message="AI 返回的不是 JSON 数组，已放弃本次提取",
        )

    # 4. 逐条校验，坏数据只丢自己
    good: list[KnowledgePointAI] = []
    reasons: list[str] = []
    for idx, item in enumerate(data[:MAX_POINTS_PER_CALL], start=1):
        if not isinstance(item, dict):
            reasons.append(f"第 {idx} 条不是对象，已丢弃")
            continue
        try:
            good.append(KnowledgePointAI.model_validate(item))
        except ValidationError as exc:
            first = exc.errors()[0]
            field = ".".join(str(x) for x in first.get("loc", []))
            reasons.append(f"第 {idx} 条 {field} 不合格（{first.get('msg', '')}），已丢弃")

    dropped = len(data[:MAX_POINTS_PER_CALL]) - len(good)
    if dropped:
        logger.info("知识点丢弃 %d 条：%s", dropped, reasons[:5])

    if not good:
        return ExtractOut(
            ok=False,
            mode=result.mode,
            saved=0,
            dropped=dropped,
            message="AI 给的每一条都不合格，已全部丢弃，库里没有写入任何数据",
            dropped_reasons=reasons[:10],
        )

    # 5. 落库
    if body.replace:
        old = db.scalars(
            select(models.KnowledgePoint).where(models.KnowledgePoint.goal_id == goal.id)
        ).all()
        for p in old:
            db.delete(p)
        db.flush()

    material_id = target_material.id if target_material is not None else (materials[0].id if materials else None)
    builtin_material_id = target_builtin.id if target_builtin is not None else (
        builtins[0].id if (builtins and not materials) else None
    )
    for p in good:
        db.add(
            models.KnowledgePoint(
                user_id=user.id,
                material_id=material_id,
                builtin_material_id=builtin_material_id,
                goal_id=goal.id,
                title=p.title,
                summary=p.summary or None,
                importance=p.importance,
                source_excerpt=p.source_excerpt or None,
            )
        )
    db.commit()

    logger.info("知识点入库 %d 条（丢弃 %d）goal=%s mode=%s", len(good), dropped, goal.id, result.mode)
    return ExtractOut(
        ok=True,
        mode=result.mode,
        saved=len(good),
        dropped=dropped,
        message=f"成功写入 {len(good)} 条知识点"
        + (f"，丢弃 {dropped} 条不合格数据" if dropped else ""),
        dropped_reasons=reasons[:10],
    )


@router.get("", response_model=list[KnowledgePointOut], summary="知识点列表")
def list_knowledge(
    goal_id: int | None = Query(default=None, description="按目标过滤"),
    material_id: int | None = Query(default=None, description="按资料过滤"),
    scope: str = Query(default="mine", description="仅管理员可用 all"),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    allowed = own_user_ids(db, user, scope)
    stmt = select(models.KnowledgePoint).order_by(
        models.KnowledgePoint.importance.desc(), models.KnowledgePoint.id.asc()
    )
    if allowed is not None:
        stmt = stmt.where(models.KnowledgePoint.user_id.in_(allowed))
    if goal_id is not None:
        stmt = stmt.where(models.KnowledgePoint.goal_id == goal_id)
    if material_id is not None:
        stmt = stmt.where(models.KnowledgePoint.material_id == material_id)
    rows = list(db.scalars(stmt).all())
    out: list[KnowledgePointOut] = []
    for p in rows:
        item = KnowledgePointOut.model_validate(p)
        if p.material_id is not None:
            m = db.get(models.Material, p.material_id)
            item.source_name = m.filename if m else None
        elif p.builtin_material_id is not None:
            b = db.get(models.BuiltinMaterial, p.builtin_material_id)
            item.source_name = b.title if b else None
        out.append(item)
    return out


@router.delete("/{point_id}", summary="删除知识点")
def delete_knowledge(
    point_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    p = db.get(models.KnowledgePoint, point_id)
    if p is None:
        raise HTTPException(status_code=404, detail="知识点不存在")
    allowed = own_user_ids(db, user)
    if allowed is not None and p.user_id not in allowed:
        raise HTTPException(status_code=404, detail="知识点不存在")
    db.delete(p)
    db.commit()
    return {"deleted": True, "point_id": point_id}

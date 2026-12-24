"""学习环节：知识点学习进度 + AI 讲解与自测。

设计约束：
- 讲解只基于该知识点本身（标题/摘要/原文摘录），不凭空扩展资料外的内容。
- AI 调用复用现有模型配置与调用日志；没有 Key 时走 mock，界面会标明。
- 进度按 (用户, 知识点) 唯一，重复标记只更新，不产生新行。
"""

import json
import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

import ai_client
import models
from database import get_db
from deps import get_current_user
from schemas import (
    LearnExplainIn,
    LearnExplainOut,
    LearnProgressIn,
    LearnProgressOut,
    LearnSummaryOut,
)

logger = logging.getLogger("study-planner.learn")

router = APIRouter(prefix="/api/learn", tags=["学习"])

SYSTEM_PROMPT = """你是一位耐心的中文老师，负责把**指定的一个知识点**讲透给自学者听。

当前要讲解的知识点就是用户给出的那一个，这是本次讲解唯一允许的主题。

硬性要求：
1. 只输出 JSON 对象，不要输出任何解释、前言、markdown 围栏。
2. 结构必须是：
   {"explanation": "白话讲解",
    "examples": ["一个具体例子", "第二个例子"],
    "quiz": [{"question": "检验是否真的理解的问题", "answer": "参考答案", "hint": "答题提示"}]}
3. 绝对主题纪律：
   - explanation 只讲这个知识点本身：它是什么（大白话定义）、为什么重要、怎么理解、怎么入手练习。
   - explanation 开头第一句必须点名这个知识点的名称，让学员知道在讲什么。
   - 严禁讲这个知识点以外的任何内容，包括但不限于其他知识点、职业规划、学习方法、行业背景。题目是讲装饰器，就只讲装饰器，不许跑题。
   - 假设学员是零基础小白：从最基础的概念开始逐步讲透，说人话，不用抽象术语堆砌，必要时用生活类比。
4. examples 给 1-3 条，全部围绕这个知识点本身举例。
5. quiz 给 2-3 题，全部围绕这个知识点提问。
6. 只能基于给出的知识点内容讲解，不要编造资料里没有的事实；不确定就说不确定。
7. explanation 必须分点排版：用短段落分「它是什么 / 为什么重要 / 怎么理解 / 怎么练」四块，每块标题独占一行，要点每条单独一行并以「- 」开头，块与块之间空一行，严禁挤成一整段。"""


def _load_point(db: Session, point_id: int, user: models.User) -> models.KnowledgePoint:
    p = db.get(models.KnowledgePoint, point_id)
    if p is None or p.user_id != user.id:
        raise HTTPException(status_code=404, detail="知识点不存在")
    return p


def _progress_row(db: Session, point_id: int, user: models.User) -> models.KnowledgeProgress | None:
    return db.scalar(
        select(models.KnowledgeProgress).where(
            models.KnowledgeProgress.user_id == user.id,
            models.KnowledgeProgress.knowledge_point_id == point_id,
        )
    )


@router.get("/progress", response_model=list[LearnProgressOut], summary="我的学习进度")
def list_progress(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    return list(
        db.scalars(
            select(models.KnowledgeProgress)
            .where(models.KnowledgeProgress.user_id == user.id)
            .order_by(models.KnowledgeProgress.updated_at.desc())
        ).all()
    )


@router.post("/progress", response_model=LearnProgressOut, summary="保存知识点学习进度")
def save_progress(
    body: LearnProgressIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    _load_point(db, body.knowledge_point_id, user)
    row = _progress_row(db, body.knowledge_point_id, user)
    if row is None:
        row = models.KnowledgeProgress(
            user_id=user.id,
            knowledge_point_id=body.knowledge_point_id,
            status=body.status,
            note=body.note,
            last_review_at=datetime.now() if body.status == "mastered" else None,
        )
        db.add(row)
    else:
        row.status = body.status
        if body.note is not None:
            row.note = body.note
        if body.status == "mastered":
            row.last_review_at = datetime.now()
    db.commit()
    db.refresh(row)
    return row


@router.get("/summary", response_model=LearnSummaryOut, summary="学习概览")
def learn_summary(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    total_points = len(list(db.scalars(
        select(models.KnowledgePoint.id).where(models.KnowledgePoint.user_id == user.id)
    ).all()))

    rows = list(db.scalars(
        select(models.KnowledgeProgress)
        .where(models.KnowledgeProgress.user_id == user.id)
    ).all())
    mastered = [r for r in rows if r.status == "mastered"]
    now = datetime.now()
    monday = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    week = sum(1 for r in mastered if r.last_review_at and r.last_review_at >= monday)
    return LearnSummaryOut(
        total_points=total_points,
        mastered_total=len(mastered),
        mastered_week=week,
        learning_total=sum(1 for r in rows if r.status == "learning"),
    )


@router.post("/explain", response_model=LearnExplainOut, summary="AI 讲解知识点并出题")
def explain_point(
    body: LearnExplainIn,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    point = _load_point(db, body.knowledge_point_id, user)
    prompt = (
        f"知识点名称：{point.title}\n"
        f"一句话说明：{point.summary or '（无）'}\n"
        f"资料原文摘录：{(point.source_excerpt or '')[:1200] or '（无）'}\n\n"
        "请按系统要求输出讲解、例子和自测题。"
    )
    mock = lambda: {
        "explanation": f"「{point.title}」{point.summary or '是这份资料里的一个关键概念。'}（演示讲解：配置真实模型后会给出更完整的讲解）",
        "examples": ["结合资料里的例子，先自己复述一遍，再对照原文检查。"],
        "quiz": [{"question": "用自己的话说说这个知识点讲的是什么？", "answer": point.summary or "见资料原文", "hint": "先说它是什么，再说为什么重要。"}],
    }
    result = ai_client.ask_json(
        SYSTEM_PROMPT,
        prompt,
        mock,
        db=db,
        prompt_code="LEARN_EXPLAIN",
        business_type="learn_explain",
        prompt_variables={"pointTitle": point.title},
        user_id=user.id,
        goal_id=point.goal_id,
    )
    if not result.ok or not isinstance(result.data, dict):
        return LearnExplainOut(ok=False, message=result.error or "AI 返回的内容无法使用", mode=result.mode)
    data = result.data
    explanation = str(data.get("explanation") or "").strip()
    if not explanation:
        return LearnExplainOut(ok=False, message="AI 没有给出讲解内容", mode=result.mode)
    examples = [str(x).strip() for x in (data.get("examples") or []) if str(x).strip()][:3]
    quiz = []
    for q in (data.get("quiz") or [])[:3]:
        if not isinstance(q, dict):
            continue
        question = str(q.get("question") or "").strip()
        if not question:
            continue
        quiz.append({
            "question": question,
            "answer": str(q.get("answer") or "").strip(),
            "hint": str(q.get("hint") or "").strip(),
        })

    # 讲解快照落库：下次再开学习卡时可以直接恢复，不用重新生成
    snapshot = json.dumps(
        {"explanation": explanation, "examples": examples, "quiz": quiz},
        ensure_ascii=False,
    )
    row = _progress_row(db, point.id, user)
    if row is None:
        row = models.KnowledgeProgress(user_id=user.id, knowledge_point_id=point.id, status="learning")
        db.add(row)
    row.last_explain = snapshot
    row.last_explain_at = datetime.now()
    db.commit()

    return LearnExplainOut(
        ok=True, mode=result.mode, explanation=explanation, examples=examples, quiz=quiz
    )

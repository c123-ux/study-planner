"""系统级 AI 模型配置（从 admin.py 拆出）：仅管理员可用。

安全边界：这里的每条接口都操作系统级配置（含管理员保存的 API Key），
因此全部 require_admin；普通用户的自助配置走 /api/user-models。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import literal_column, select
from sqlalchemy.exc import StatementError
from sqlalchemy.orm import Session

import ai_client
import keyvault
import models
import netclient
from database import get_db
from deps import require_admin
from routers import user_models
from schemas import AIModelConfigIn, AIModelConfigOut, AIModelTestIn

logger = logging.getLogger("study-planner.admin")

router = APIRouter(prefix="/api/admin", tags=["9-管理配置"])


def _get_or_404(db: Session, model, row_id: int, label: str):
    row = db.get(model, row_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"{label}不存在")
    return row


def _commit_model(db: Session, what: str) -> None:
    try:
        db.commit()
    except StatementError as exc:
        db.rollback()
        key_exc = keyvault.find_key_error(exc)
        if key_exc is not None:
            raise HTTPException(status_code=422, detail=key_exc.message) from None
        raise HTTPException(status_code=422, detail=f"{what}保存失败：数据格式不对") from None


# ---------------- 3. AI 模型配置 ----------------

_MODEL_FIELDS = ["name", "provider", "model", "base_url", "api_key",
                 "temperature", "max_tokens", "context_length", "supports_vision",
                 "reasoning_level", "status", "is_default", "remark"]


def _commit_model(db: Session, what: str) -> None:
    """提交系统级配置；系统密钥加密不可用时拒绝保存 Key（不落明文）。"""
    try:
        db.commit()
    except StatementError as exc:
        db.rollback()
        cause = keyvault.find_key_error(exc)
        if cause is not None:
            logger.error("%s失败：系统密钥加密不可用（%s），已拒绝写入", what, cause.category)
            raise HTTPException(status_code=503, detail=cause.message) from None
        raise


@router.get("/ai-models", response_model=list[AIModelConfigOut], summary="AI 模型配置列表")
def list_ai_models(
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    rows = list(db.scalars(
        select(models.AIModelConfig).order_by(
            models.AIModelConfig.is_default.desc(), models.AIModelConfig.id.asc()
        )
    ).all())
    # 读一遍库里原始值，只为判断 Key 是否还解得开（解不开的要标「需要重新输入」）
    raw_keys = dict(db.execute(
        select(models.AIModelConfig.id, literal_column("api_key")).select_from(models.AIModelConfig)
    ).all())
    return [AIModelConfigOut.from_model(r, raw_key=raw_keys.get(r.id)) for r in rows]


@router.post("/ai-models", response_model=AIModelConfigOut, status_code=201, summary="新增 AI 模型配置")
def create_ai_model(
    body: AIModelConfigIn,
    db: Session = Depends(get_db),
    admin: models.User = Depends(require_admin),
):
    data = body.model_dump()
    # 与个人配置同一条规则：「设为默认」即启用；同一次提交里「设为默认 + 停用」按停用处理并取消默认
    data["is_default"] = bool(body.is_default) and body.status == "enabled"
    if data["is_default"]:
        db.query(models.AIModelConfig).update({models.AIModelConfig.is_default: False})
    row = models.AIModelConfig(**data)
    db.add(row)
    _commit_model(db, "新增 AI 模型配置")
    db.refresh(row)
    logger.info("用户 %s 新增 AI 模型配置 id=%s", admin.id, row.id)
    return AIModelConfigOut.from_model(row)


@router.put("/ai-models/{row_id}", response_model=AIModelConfigOut, summary="编辑 AI 模型配置")
def update_ai_model(
    row_id: int, body: AIModelConfigIn,
    db: Session = Depends(get_db),
    admin: models.User = Depends(require_admin),
):
    row = _get_or_404(db, models.AIModelConfig, row_id, "AI 模型配置")
    data = body.model_dump()
    # api_key 传空串表示「保持原 Key 不变」：整列不碰（库里存的是密文，读出来解不开时
    # 更不能拿读出的空值回写，否则会把「需要重新输入」的记录抹成空）
    data.pop("api_key", None)
    if (body.api_key or "").strip():
        data["api_key"] = body.api_key
    # 同一条规则：「设为默认」即启用；「设为默认 + 停用」按停用处理并取消默认
    data["is_default"] = bool(body.is_default) and body.status == "enabled"
    if data["is_default"]:
        db.query(models.AIModelConfig).update({models.AIModelConfig.is_default: False})
    for key in _MODEL_FIELDS:
        if key == "api_key" and key not in data:
            continue
        setattr(row, key, data.get(key))
    _commit_model(db, "修改 AI 模型配置")
    db.refresh(row)
    logger.info("用户 %s 修改 AI 模型配置 id=%s", admin.id, row_id)
    return AIModelConfigOut.from_model(row)


@router.post("/ai-models/{row_id}/default", response_model=AIModelConfigOut, summary="一键设为系统默认")
def set_ai_model_default(
    row_id: int,
    db: Session = Depends(get_db),
    admin: models.User = Depends(require_admin),
):
    """把这条系统配置一键变成「启用 + 系统默认」（同刻只有一条默认）。

    停用的或 Key 不健康的配置拒绝设默认（409），避免用户设完聊天还是 401。
    """
    row = _get_or_404(db, models.AIModelConfig, row_id, "AI 模型配置")
    if row.status != "enabled":
        raise HTTPException(status_code=409, detail="请先启用这条配置，再设为系统默认")
    state = keyvault.key_state(ai_client._raw_key(db, models.AIModelConfig, row.id))
    if state in (keyvault.STATE_DAMAGED, keyvault.STATE_UNSUPPORTED, keyvault.STATE_EMPTY):
        raise HTTPException(status_code=409, detail="这条配置还没有可用的 API Key，请先编辑并保存 Key，再设为系统默认")
    db.query(models.AIModelConfig).update({models.AIModelConfig.is_default: False})
    row.status = "enabled"
    row.is_default = True
    _commit_model(db, "设置系统默认 AI 模型")
    db.refresh(row)
    logger.info("用户 %s 把 AI 模型配置 id=%s 设为系统默认", admin.id, row_id)
    return AIModelConfigOut.from_model(row)


@router.delete("/ai-models/{row_id}", summary="删除 AI 模型配置")
def delete_ai_model(
    row_id: int,
    db: Session = Depends(get_db),
    _admin: models.User = Depends(require_admin),
):
    row = _get_or_404(db, models.AIModelConfig, row_id, "AI 模型配置")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": row_id}


@router.post("/ai-models/test", summary="测试 AI 模型连通性")
def test_ai_model(
    body: AIModelTestIn,
    db: Session = Depends(get_db),
    admin: models.User = Depends(require_admin),
):
    """不落库，直接用传来的参数发一条最小请求；带 id 且 Key 留空时，沿用这条系统配置已保存的 Key。"""
    api_key = (body.api_key or "").strip()
    base_url = (body.base_url or "").strip()
    key_from = "本次填写的 Key"
    if body.id is not None and not api_key:
        row = _get_or_404(db, models.AIModelConfig, body.id, "AI 模型配置")
        state = keyvault.key_state(ai_client._raw_key(db, models.AIModelConfig, body.id))
        if state in (keyvault.STATE_DAMAGED, keyvault.STATE_UNSUPPORTED):
            return {"ok": False, "mode": "unconfigured", "category": "key_unreadable",
                    "message": "这条配置保存的 Key 无法解密（可能是更换了 Windows 账户或数据被改动），"
                               "请编辑并重新输入 API Key 后再测试"}
        api_key = (row.api_key or "").strip()
        base_url = base_url or (row.base_url or "").strip()
        key_from = "已保存的 Key"
    cfg = ai_client.ModelRuntimeConfig(
        base_url, body.model, api_key, float(body.temperature), int(body.max_tokens), body.name, "admin",
    )
    if ai_client.is_mock_mode(cfg):
        return {"ok": False, "mode": "mock", "category": "no_key",
                "message": "没有有效 Key，无法真实测试连接（不会用 mock 冒充成功）"}
    if not base_url:
        return {"ok": False, "mode": "unconfigured", "category": "no_base_url",
                "message": "还没有填写接口地址，请先填好再测试"}
    # 与管理端一致：只允许 http(s) 且只连本机或公网地址，防止被当成内网探针
    try:
        netclient.require_safe_outbound_url(base_url)
    except netclient.UnsafeOutboundURLError as exc:
        return {"ok": False, "mode": "unconfigured", "category": "unsafe_url", "message": str(exc)}
    # 各家厂商的地址写法、参数差异、报错归类都由 ai_client 统一处理
    result = ai_client.probe_model(cfg, key_from=key_from)
    user_models._log_model_test(db, admin.id, result)
    return {"ok": result.ok, "mode": "real", "message": result.message, "category": result.category,
            "model": result.model, "endpoint": result.endpoint, "latency_ms": result.latency_ms,
            "replied": result.replied}




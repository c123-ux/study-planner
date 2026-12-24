"""用户个人模型配置（普通用户自助管理，严格按 user_id 隔离）。

要点：
1. 每条查询/修改都带 user_id = 当前 Token 用户，A 绝对看不到 B 的配置。
2. api_key 读回只回打码对象，明文只在写请求里出现一次，绝不进日志/提示词/异常。
3. 「谁在实际生效」只有一条规则（写在 ai_client.resolve_model_config）：
   已启用且明确设为默认的个人配置 > 管理员系统默认 > 环境变量。
   仅启用、没设默认的配置只是「备用」，不会悄悄接管；新增第一条也不会自动设为默认。
4. 停用「使用中」的配置 = 明确取消使用：默认标记一起清掉；重新启用后需要再点一次
   「设为使用中」。这样任何时刻一个用户最多只有一条个人默认。
5. 系统密钥加密不可用时拒绝保存 Key（不落明文），并给出看得懂的提示。
6. 为兼容前端，同一套 handler 同时挂 /api/user-models（需求原文）和
   /api/my-models（lead 前端约定）两个前缀。
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import literal_column, select
from sqlalchemy.exc import StatementError
from sqlalchemy.orm import Session

import ai_client
import keyvault
import models
import netclient
from ai_client import (
    ModelRuntimeConfig,
    build_chat_completions_url,
    describe_effective_model,
    is_mock_mode,
)
from database import get_db
from deps import get_current_user
from schemas import (
    EffectiveModelOut,
    UserModelConfigIn,
    UserModelConfigOut,
    UserModelConfigUpdateIn,
    UserModelTestIn,
    UserModelTestOut,
    VendorPresetOut,
)

logger = logging.getLogger("study-planner.user-models")

router = APIRouter(tags=["用户个人模型配置"])

_KEY_UNREADABLE = (
    "这条配置里保存的 Key 无法解密（可能是更换了 Windows 账户或数据被改动），"
    "请编辑配置并重新输入 API Key 后再测试"
)


# ---------------- 内部工具 ----------------


def _own(db: Session, user_id: int, cfg_id: int) -> models.UserModelConfig:
    """只取当前用户自己的配置；不存在/别人的一律 404，不泄露存在性。"""
    row = db.scalar(
        select(models.UserModelConfig).where(
            models.UserModelConfig.id == cfg_id,
            models.UserModelConfig.user_id == user_id,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="配置不存在")
    return row


def _raw_keys(db: Session, user_id: int) -> dict[int, str | None]:
    """绕过自动解密，取当前用户各行 api_key 的「库内原值」。

    只用来判断每条 Key 的健康状态（正常 / 需要重新输入），值本身不出这个函数。
    """
    rows = db.execute(
        select(
            models.UserModelConfig.id,
            literal_column("api_key"),
        )
        .select_from(models.UserModelConfig)
        .where(models.UserModelConfig.user_id == user_id)
    ).all()
    return {rid: raw for rid, raw in rows}


def _clear_others_default(db: Session, user_id: int, keep_id: int | None = None) -> None:
    """同一用户其他配置的 is_default 归零；个人级唯一。"""
    stmt = select(models.UserModelConfig).where(
        models.UserModelConfig.user_id == user_id,
        models.UserModelConfig.is_default.is_(True),
    )
    if keep_id is not None:
        stmt = stmt.where(models.UserModelConfig.id != keep_id)
    for other in db.scalars(stmt).all():
        other.is_default = False


def _active_from_payload(is_active, status_value):
    """status("enabled"/"disabled") 与 is_active 两种写法兼容。"""
    if status_value is not None:
        return str(status_value).lower() in {"enabled", "active", "1", "true", "on"}
    return is_active


def _missing_for_use(base_url: str | None, has_key: bool) -> list[str]:
    """设为「使用中」前的必要条件：地址和 Key 都得有，否则设了也用不了。"""
    missing = []
    if not (base_url or "").strip():
        missing.append("接口地址")
    if not has_key:
        missing.append("API Key")
    return missing


def _require_usable(base_url: str | None, has_key: bool) -> None:
    missing = _missing_for_use(base_url, has_key)
    if missing:
        raise HTTPException(
            status_code=422,
            detail="设为「使用中」前请先填写：" + "、".join(missing),
        )


def _commit(db: Session) -> None:
    """提交；系统密钥加密不可用时拒绝保存（不落明文），给用户看得懂的提示。"""
    try:
        db.commit()
    except StatementError as exc:
        db.rollback()
        cause = keyvault.find_key_error(exc)
        if cause is not None:
            logger.error("保存个人模型配置失败：系统密钥加密不可用（%s），已拒绝写入", cause.category)
            raise HTTPException(status_code=503, detail=cause.message) from None
        raise


# ---------------- handler（普通函数，下面注册到两个前缀） ----------------


def list_my_models(user=Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(models.UserModelConfig)
        .where(models.UserModelConfig.user_id == user.id)
        .order_by(models.UserModelConfig.is_default.desc(), models.UserModelConfig.id.asc())
    ).all()
    raws = _raw_keys(db, user.id)
    return [UserModelConfigOut.from_model(row, raw_key=raws.get(row.id)) for row in rows]


def create_my_model(
    body: UserModelConfigIn,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    note = body.note if body.note is not None else body.remark
    # 「保存后设为当前使用」只认用户主动勾选；是第一条也不会自动勾上
    want_default = bool(body.is_default)
    # 使用中隐含启用；没设默认时才看「启用」开关
    active = True if want_default else bool(_active_from_payload(body.is_active, body.status))
    api_key = (body.api_key or "").strip()
    if want_default:
        _require_usable(body.base_url, bool(api_key))
        _clear_others_default(db, user.id)

    row = models.UserModelConfig(
        user_id=user.id,
        name=body.name.strip(),
        provider=body.provider,
        base_url=body.base_url,
        model=body.model.strip(),
        api_key=api_key or None,
        temperature=body.temperature,
        max_tokens=body.max_tokens,
        context_length=body.context_length,
        supports_vision=body.supports_vision,
        reasoning_level=body.reasoning_level,
        is_default=want_default,
        is_active=active,
        note=note,
    )
    db.add(row)
    _commit(db)
    db.refresh(row)
    logger.info("用户 %s 创建个人模型配置 id=%s（Key 不打日志）", user.id, row.id)
    return UserModelConfigOut.from_model(row, raw_key=_raw_keys(db, user.id).get(row.id))


def update_my_model(
    id: int,
    body: UserModelConfigUpdateIn,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _own(db, user.id, id)
    data = body.model_dump(exclude_unset=True)

    # api_key 三态：clear_api_key=true→清除；传了非空→覆盖；留空/null/不传→保留旧值
    if data.get("clear_api_key"):
        row.api_key = None
    elif "api_key" in data and (data.get("api_key") or "").strip():
        row.api_key = data["api_key"].strip()

    for field in ("name", "provider", "base_url", "model", "temperature", "max_tokens", "context_length", "supports_vision", "reasoning_level"):
        if field in data and data[field] is not None:
            setattr(row, field, data[field])
    if "note" in data and data["note"] is not None:
        row.note = data["note"]
    if "remark" in data and data["remark"] is not None:
        row.note = data["remark"]

    was_default = bool(row.is_default)
    # 使用中 / 启用 两个开关的最终状态
    want_default = was_default
    if "is_default" in data and data["is_default"] is not None:
        want_default = bool(data["is_default"])
    want_active = bool(row.is_active)
    if "is_active" in data and data["is_active"] is not None:
        want_active = bool(data["is_active"])
    if "status" in data and data["status"] is not None:
        want_active = _active_from_payload(None, data["status"])

    if want_default and not want_active:
        # 停用「使用中」的配置 = 明确取消使用：默认标记一起清掉，回退到系统默认
        want_default = False

    if want_default and not _missing_for_use(row.base_url, bool(row.api_key)):
        want_active = True
    elif want_default:
        # 配置不再可用（清掉了 Key、清空了地址）：不能继续「使用中」，自动退回并回退到系统默认；
        # 只有这次请求里明确勾了「设为当前使用」才报错让用户先补齐
        if "is_default" in data and data["is_default"]:
            _require_usable(row.base_url, bool(row.api_key))
        want_default = False

    row.is_default = want_default
    row.is_active = bool(want_active)
    if want_default:
        _clear_others_default(db, user.id, keep_id=id)

    _commit(db)
    db.refresh(row)
    logger.info("用户 %s 更新个人模型配置 id=%s（Key 不打日志）", user.id, id)
    out = UserModelConfigOut.from_model(row, raw_key=_raw_keys(db, user.id).get(row.id))
    # 这次保存是否取消了「使用中」：前端据此提示「已取消使用，现在用的是……」
    out.cleared_default = was_default and not want_default
    return out


def delete_my_model(
    id: int,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _own(db, user.id, id)
    db.delete(row)
    _commit(db)
    logger.info("用户 %s 删除个人模型配置 id=%s", user.id, id)
    return {"ok": True}


def set_my_default(
    id: int,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """「设为使用中」：唯一的显式入口；设完立刻启用，其他配置退回备用。"""
    row = _own(db, user.id, id)
    _require_usable(row.base_url, bool(row.api_key))
    _clear_others_default(db, user.id, keep_id=id)
    row.is_default = True
    row.is_active = True
    _commit(db)
    db.refresh(row)
    return UserModelConfigOut.from_model(row, raw_key=_raw_keys(db, user.id).get(row.id))


def toggle_my_model(
    id: int,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """启用/停用。停用「使用中」的那条时顺带取消使用（cleared_default=true）。"""
    row = _own(db, user.id, id)
    was_default = bool(row.is_default)
    row.is_active = not bool(row.is_active)
    cleared_default = False
    if was_default and not row.is_active:
        row.is_default = False
        cleared_default = True
    _commit(db)
    db.refresh(row)
    logger.info("用户 %s %s个人模型配置 id=%s", user.id, "启用" if row.is_active else "停用", id)
    out = UserModelConfigOut.from_model(row, raw_key=_raw_keys(db, user.id).get(row.id))
    out.cleared_default = cleared_default
    return out


def _log_model_test(db: Session, user_id: int | None, result: "ai_client.ProbeResult") -> None:
    """每一次「测试连接」都记进调用日志，事后能查到当时失败在哪一类。只记归类结论，不含 Key。"""
    try:
        db.add(
            models.AICallLog(
                user_id=user_id,
                goal_id=None,
                business_type="model_test",
                status="success" if result.ok else "failed",
                model_name=(result.model or "")[:64] or None,
                mode="real",
                prompt=None,
                response=None,
                error=None if result.ok else (result.message or "")[:300],
                duration_ms=result.latency_ms,
            )
        )
        db.commit()
    except Exception as exc:  # noqa: BLE001 - 日志写不进去不能影响测试结果
        db.rollback()
        logger.warning("模型测试日志写入失败（%s）", type(exc).__name__)


def test_my_model(
    body: UserModelTestIn,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """用表单里未保存的值真实 POST 一次 chat/completions。

    取 Key 的规则（顺序固定，前端不需要也不允许自己补 Key）：
    1. 表单里填了 api_key → 用表单里的（新增草稿、换 Key 都走这条）。
    2. 表单没填但带 id → 用该 id 在当前用户下已存的 Key（越权取不到，404）。
    3. 两者都没有 → 明确回 unconfigured，绝不用 mock 冒充成功。
    已存 Key 解不开时同样明确失败：密文本身绝不会被当成 Key 发给任何接口。
    任何异常文本都不回显 Key（只记归类后的中文结论）。
    """
    api_key = (body.api_key or "").strip()
    key_from = "form"
    if not api_key and body.id is not None:
        saved = _own(db, user.id, body.id)
        state = keyvault.key_state(ai_client._raw_key(db, models.UserModelConfig, body.id))
        if state in (keyvault.STATE_DAMAGED, keyvault.STATE_UNSUPPORTED):
            return UserModelTestOut(ok=False, mode="unconfigured", message=_KEY_UNREADABLE)
        api_key = (saved.api_key or "").strip()
        key_from = "saved"

    if keyvault.is_protected(api_key):
        # 正常流程走不到这里；万一把密文当 Key 提交，也只按不可用处理
        return UserModelTestOut(ok=False, mode="unconfigured", message=_KEY_UNREADABLE)

    cfg = ModelRuntimeConfig(
        body.base_url,
        body.model,
        api_key,
        body.temperature,
        body.max_tokens,
        body.name,
        "user",
        getattr(body, "context_length", 32768) or 32768,
    )
    if is_mock_mode(cfg):
        message = (
            "这条配置里没有可用的 API Key，无法真实测试连接（不会用 mock 冒充成功）"
            if key_from == "saved"
            else "还没有可用的 API Key：新增配置请填写，编辑已有配置可留空沿用已保存的 Key"
        )
        return UserModelTestOut(ok=False, mode="unconfigured", message=message, category="no_key")

    if not (body.base_url or "").strip():
        # 地址为空绝不回退到任何默认服务：Key 只发给用户自己填的地址
        return UserModelTestOut(
            ok=False, mode="unconfigured", category="no_base_url",
            message="还没有填写接口地址，请先填好再测试",
        )

    # 只允许连本机或公网地址：file:// 之类的协议、localhost 之外的私有网段一律拒绝
    try:
        netclient.require_safe_outbound_url(body.base_url)
    except netclient.UnsafeOutboundURLError as exc:
        return UserModelTestOut(ok=False, mode="unconfigured", category="unsafe_url", message=str(exc))

    # 真实请求由 ai_client 统一完成：各家厂商的地址写法、参数差异、报错归类都在那里处理
    result = ai_client.probe_model(
        cfg, key_from="已保存的 Key" if key_from == "saved" else "本次填写的 Key"
    )
    _log_model_test(db, user.id, result)
    return UserModelTestOut(
        ok=result.ok,
        mode="real",
        message=result.message,
        category=result.category,
        model=result.model,
        endpoint=result.endpoint,
        latency_ms=result.latency_ms,
        replied=result.replied,
    )


def list_vendors(user=Depends(get_current_user)):
    """服务商快捷预设（智谱、DeepSeek、通义千问、Kimi…）。只是填表辅助，不替用户做选择。"""
    return ai_client.vendor_presets()


def effective_model(
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """当前这条 Token 实际会用哪个模型——来源、名称、模型名、Key 是否就绪，全由后端算。"""
    return EffectiveModelOut(**describe_effective_model(db, user.id))


# ---------------- 注册到两个前缀（需求原文 + 前端约定） ----------------


def _register(r: APIRouter, prefix: str) -> None:
    r.add_api_route(
        f"{prefix}", list_my_models, methods=["GET"],
        response_model=list[UserModelConfigOut], summary="我的模型配置列表（api_key 只回打码）",
    )
    r.add_api_route(
        f"{prefix}/test", test_my_model, methods=["POST"],
        response_model=UserModelTestOut, summary="用未保存的表单值真实测试连接",
    )
    r.add_api_route(
        f"{prefix}/vendors", list_vendors, methods=["GET"],
        response_model=list[VendorPresetOut], summary="服务商快捷预设（只用于填表）",
    )
    r.add_api_route(
        f"{prefix}/effective", effective_model, methods=["GET"],
        response_model=EffectiveModelOut, summary="当前实际生效的模型（后端统一计算）",
    )
    r.add_api_route(
        f"{prefix}", create_my_model, methods=["POST"],
        response_model=UserModelConfigOut, status_code=status.HTTP_201_CREATED,
        summary="新增个人模型配置（第一条也不会自动设为使用中）",
    )
    r.add_api_route(
        f"{prefix}/{{id}}", update_my_model, methods=["PUT"],
        response_model=UserModelConfigOut, summary="更新个人模型配置（api_key 留空=保留）",
    )
    r.add_api_route(
        f"{prefix}/{{id}}", delete_my_model, methods=["DELETE"], summary="删除个人模型配置",
    )
    r.add_api_route(
        f"{prefix}/{{id}}/default", set_my_default, methods=["POST"],
        response_model=UserModelConfigOut, summary="设为使用中（个人默认）",
    )
    r.add_api_route(
        f"{prefix}/{{id}}/toggle", toggle_my_model, methods=["POST"],
        response_model=UserModelConfigOut, summary="启用/停用个人配置（停用使用中的配置会取消使用）",
    )


_register(router, "/api/user-models")
_register(router, "/api/my-models")

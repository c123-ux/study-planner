"""OpenAI 兼容接口调用层（DeepSeek、智谱、通义千问、Kimi 等各家都接同一个 /chat/completions）。

本文件解决三件事：
1. 有 Key 就真调，没 Key 就走 mock —— 让整条链路在没有 Key 时也能跑通验收。
2. 模型返回的 JSON 常被 ```json 围栏和解释文字包着，这里统一裁出 JSON 主体。
3. 解析失败不抛到接口层，返回结构化失败，由业务层决定降级策略。

禁止事项：绝不把 API Key 打进日志。
"""

import json
import logging
import re
import time
from dataclasses import dataclass

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from config import settings
import netclient
from netclient import make_client

logger = logging.getLogger("study-planner.ai")

# Prompt 模板编码：业务层按这个编码从 sp_prompt_template 取模板。
PROMPT_CODES = {
    "knowledge": "KNOWLEDGE_EXTRACT",
    "plan": "PLAN_GENERATE",
    "review": "STUDY_REVIEW",
    "learn": "LEARN_EXPLAIN",
}

# 没有 Key 或 Key 还是占位符 → 走 mock
PLACEHOLDER_KEYS = {"", "__FILL_ME__", "your-key-here", "sk-xxx"}

# 可重试的失败：限流、上游抖动。400/401/404 这类重试也没用，不重试。
_RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504}
_MAX_RETRIES = 2
_RETRY_BASE_DELAY = 1.0  # 秒；指数退避 1s → 2s


def _retry_after_seconds(resp: httpx.Response) -> float | None:
    """服务商给了 Retry-After 就按它等（最多 10 秒），没给就返回 None 走指数退避。"""
    raw = (resp.headers.get("retry-after") or "").strip()
    if not raw:
        return None
    try:
        return max(0.0, min(float(raw), 10.0))
    except ValueError:
        return None


def build_chat_completions_url(base_url: str | None) -> str:
    """把任意写法的 base_url 规范成 .../chat/completions，绝不重复拼接。

    覆盖三种常见写法：
    - https://x/v1                     -> https://x/v1/chat/completions
    - https://x/v1/                    -> https://x/v1/chat/completions
    - https://x/v1/chat/completions    -> 原样返回
    """
    url = (base_url or settings.deepseek_base_url or "").strip().rstrip("/")
    if not url:
        url = settings.deepseek_base_url.rstrip("/")
    if "://" not in url:
        url = "https://" + url  # 漏写协议时按 https 处理，用户不必自己补
    if url.endswith("/chat/completions"):
        return url
    return url + "/chat/completions"


def is_mock_mode(cfg: ModelRuntimeConfig | None = None) -> bool:
    """没配 Key 就 mock。前端/自测都能靠这个字段判断当前是哪种模式。

    传 cfg 时按 DB 里的 Key 判断，管理员在页面上填了 Key 就立刻切真调。
    """
    key = (cfg.api_key if cfg is not None else settings.deepseek_api_key or "").strip()
    return key in PLACEHOLDER_KEYS


class AIResult:
    """AI 调用结果。ok=False 时 error 里是给人看的中文原因。"""

    __slots__ = ("ok", "data", "error", "raw", "mode")

    def __init__(self, ok: bool, data=None, error: str = "", raw: str = "", mode: str = "real"):
        self.ok = ok
        self.data = data
        self.error = error
        self.raw = raw
        self.mode = mode

    def __repr__(self) -> str:  # 方便自测打印
        return f"<AIResult ok={self.ok} mode={self.mode} err={self.error[:40]!r}>"


# ---------------- JSON 裁剪 ----------------

_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.S)


def extract_json_text(text: str) -> str:
    """从模型返回里裁出 JSON 主体。

    处理顺序：
    1. 有 ```json ... ``` 围栏 → 取围栏里的内容（可能有多个，取最长的那个）。
    2. 没有围栏 → 从第一个 { 或 [ 开始，到最后一个 } 或 ] 结束。
    3. 都失败 → 原样返回，交给 json.loads 报错。
    """
    if not text:
        return ""

    s = text.strip()

    blocks = _FENCE_RE.findall(s)
    if blocks:
        # 有的模型会先输出一段废话再给围栏，取最长的块最稳
        s = max(blocks, key=len).strip()

    # 兜底：去掉 JSON 前后的自然语言
    starts = [i for i in (s.find("{"), s.find("[")) if i != -1]
    if not starts:
        return s
    start = min(starts)

    end_brace = s.rfind("}")
    end_bracket = s.rfind("]")
    end = max(end_brace, end_bracket)
    if end == -1 or end < start:
        return s[start:]

    return s[start : end + 1]


def _repair_json_common_issues(body: str) -> str:
    """修模型最常见的两种 JSON 坏习惯：对象尾部多余逗号、把 JSON 包成字符串。"""
    fixed = re.sub(r",\s*([}\]])", r"\1", body)
    # 有的模型会把整个 JSON 再包一层字符串："{\"a\": 1}"
    if fixed.startswith('"') and fixed.endswith('"'):
        try:
            inner = json.loads(fixed)
            if isinstance(inner, str) and inner.strip()[:1] in ("{", "["):
                fixed = inner
        except json.JSONDecodeError:
            pass
    return fixed


def parse_json_response(text: str) -> tuple[bool, object, str]:
    """裁剪 + json.loads，失败时尝试常见修复。返回 (是否成功, 数据, 错误说明)。"""
    body = extract_json_text(text)
    if not body:
        return False, None, "模型返回为空"
    try:
        return True, json.loads(body), ""
    except json.JSONDecodeError as exc:
        repaired = _repair_json_common_issues(body)
        if repaired != body:
            try:
                return True, json.loads(repaired), ""
            except json.JSONDecodeError:
                pass
        # 把出错位置附近的内容带出来，方便排查是哪段坏了
        snippet = body[max(0, exc.pos - 60) : exc.pos + 60].replace("\n", " ")
        return False, None, f"JSON 解析失败（{exc.msg} @ {exc.pos}）：…{snippet}…"


def estimate_tokens(text: str | None) -> int:
    """估算一段文本的 token 数（全项目唯一实现）。

    中文按「一个字约 1 token」，其余按「约 3 字符 1 token」，取较大的那个，
    宁可高估也不让请求超出模型上下文。只用于日志/预算，不用于计费。
    """
    if not text:
        return 0
    cjk = 0
    for ch in text:
        o = ord(ch)
        if 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0x3000 <= o <= 0x303F or 0xFF00 <= o <= 0xFFEF:
            cjk += 1
    other = len(text) - cjk
    return max(cjk, (other + 2) // 3) + 8


def truncate_for_log(text: str | None, limit: int) -> str | None:
    """按字符上限截断并标注总长度，让日志里能看出「被截了」。"""
    if text is None:
        return None
    if len(text) <= limit:
        return text
    return text[:limit] + f"…（已截断，原长 {len(text)} 字符）"


def budget_text(text: str, budget_chars: int) -> str:
    """把长文本裁到预算内，尽量在段落/句子的边界断开，不把一句话切一半。

    用于「资料原文喂给模型」的场景：长资料不再是硬砍前 N 字，
    而是按完整段落装进预算，开头和结尾都保留（开头通常是概述，结尾常有总结）。
    """
    text = text or ""
    if len(text) <= budget_chars or budget_chars <= 0:
        return text
    head_budget = int(budget_chars * 0.6)
    tail_budget = budget_chars - head_budget - 14  # 14 留给中间省略标记
    head = text[:head_budget]
    tail = text[-tail_budget:] if tail_budget > 0 else ""
    # 头部在最后一个段落/句号处收尾
    for sep in ("\n\n", "\n", "。", "；", "，"):
        idx = head.rfind(sep)
        if idx > head_budget // 2:
            head = head[: idx + len(sep)]
            break
    # 尾部从第一个段落/句号处开头
    if tail:
        for sep in ("\n\n", "\n", "。", "；"):
            idx = tail.find(sep)
            if 0 <= idx < tail_budget // 2:
                tail = tail[idx + len(sep):]
                break
    return f"{head}\n…（中间省略 {len(text) - len(head) - len(tail)} 字符）…\n{tail}"


_SECRET_PATTERNS = (
    # sk-xxxx / Bearer xxx / api_key=xxx 这类常见 Key 形态
    re.compile(r"(?i)\b(sk-[A-Za-z0-9_\-]{12,})"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{12,}"),
    re.compile(r"(?i)((?:api[_-]?key|token|secret|password)\s*[=:]\s*[\"']?)([^\s\"',]{8,})"),
)


def redact_secrets(text: str | None) -> str | None:
    """把文本里疑似 Key / Token 的片段打码，写日志前统一过一遍。"""
    if not text:
        return text
    out = text
    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 2:
            out = pattern.sub(lambda m: m.group(1) + "***", out)
        else:
            out = pattern.sub("***", out)
    return out


# ---------------- 真实调用 ----------------


class ModelRuntimeConfig:
    """一次调用实际使用的模型参数。环境变量兜底，DB 配置优先。"""

    __slots__ = ("base_url", "model", "api_key", "temperature", "max_tokens", "name",
                 "source", "context_length", "supports_vision")

    def __init__(self, base_url, model, api_key, temperature, max_tokens, name, source,
                 context_length=32768, supports_vision=False):
        self.base_url = base_url
        self.model = model
        self.api_key = api_key
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.name = name
        self.source = source  # db / env
        # 上下文长度（token 上限）：聊天时用来算历史消息能留多少
        self.context_length = context_length or 32768
        # 是否支持图片输入（多模态）：聊天层据此校验并构造 image_url 消息
        self.supports_vision = bool(supports_vision)


def _env_config() -> ModelRuntimeConfig:
    return ModelRuntimeConfig(
        settings.deepseek_base_url,
        settings.deepseek_model,
        settings.deepseek_api_key,
        0.3,
        4096,
        settings.deepseek_model,
        "env",
    )


def _personal_default_stmt(models, user_id: int):
    """「个人默认」= 已启用 + 明确设为默认。两个条件缺一不可。"""
    return (
        select(models.UserModelConfig)
        .where(
            models.UserModelConfig.user_id == user_id,
            models.UserModelConfig.is_active.is_(True),
            models.UserModelConfig.is_default.is_(True),
        )
        .order_by(models.UserModelConfig.id.asc())
    )


def _system_default_stmt(models):
    """「管理员系统默认」= 状态启用 + 明确设为默认。与个人默认同一条规则。"""
    return (
        select(models.AIModelConfig)
        .where(
            models.AIModelConfig.status == "enabled",
            models.AIModelConfig.is_default.is_(True),
        )
        .order_by(models.AIModelConfig.id.asc())
    )


def _key_usable_raw(db: Session, model, row_id: int) -> bool:
    """按库内原值判断一行配置的 Key 是否真的能用（ok / 开发模式明文）。"""
    import keyvault

    raw = _raw_key(db, model, row_id)
    if not raw:
        return False
    return keyvault.key_state(raw) not in (
        keyvault.STATE_DAMAGED,
        keyvault.STATE_UNSUPPORTED,
        keyvault.STATE_EMPTY,
    )


def _explicit_config(
    db: Session, user_id: int | None, model_key: str
) -> ModelRuntimeConfig | None:
    """把「会话里选的模型键」翻译成一次调用真正用的配置。

    user:N → 本人已启用的个人配置；db:N → 已启用的管理员配置；env → 环境变量。
    任何不可用（停用 / Key 不健康 / 地址缺失 / 不是本人的）都返回 None，
    由 resolve_model_config 落回默认链——绝不让一次聊天因为选错模型而失败。
    """
    import keyvault
    import models  # 延迟导入，避免潜在循环

    if model_key == "env":
        cfg = _env_config()
        return cfg if cfg.api_key not in PLACEHOLDER_KEYS else None

    if model_key.startswith("user:"):
        if user_id is None:
            return None
        try:
            row_id = int(model_key[len("user:"):])
        except ValueError:
            return None
        mine = db.scalar(
            select(models.UserModelConfig).where(
                models.UserModelConfig.id == row_id,
                models.UserModelConfig.user_id == user_id,
                models.UserModelConfig.is_active.is_(True),
            )
        )
        if mine is None:
            return None
        base = (mine.base_url or "").strip()
        if not base or not _key_usable_raw(db, models.UserModelConfig, mine.id):
            return None
        return ModelRuntimeConfig(
            base,
            mine.model or settings.deepseek_model,
            # 地址已校验非空：Key 只发给用户自己填的服务商
            mine.api_key,
            float(mine.temperature) if mine.temperature is not None else 0.3,
            int(mine.max_tokens) if mine.max_tokens else 4096,
            mine.name or mine.model,
            "user",
            int(getattr(mine, "context_length", None) or 32768),
            bool(getattr(mine, "supports_vision", False)),
        )

    if model_key.startswith("db:"):
        try:
            row_id = int(model_key[len("db:"):])
        except ValueError:
            return None
        cfg = db.scalar(
            select(models.AIModelConfig).where(
                models.AIModelConfig.id == row_id,
                models.AIModelConfig.status == "enabled",
            )
        )
        if cfg is None:
            return None
        base = (cfg.base_url or "").strip()
        if not base or not _key_usable_raw(db, models.AIModelConfig, cfg.id):
            return None
        return ModelRuntimeConfig(
            base,
            cfg.model or settings.deepseek_model,
            cfg.api_key,
            float(cfg.temperature) if cfg.temperature is not None else 0.3,
            int(cfg.max_tokens) if cfg.max_tokens else 4096,
            cfg.name or cfg.model,
            "db",
            int(getattr(cfg, "context_length", None) or 32768),
            bool(getattr(cfg, "supports_vision", False)),
        )

    return None


def usable_chat_models(db: Session | None, user_id: int | None) -> list[dict]:
    """聊天界面「模型选择器」的数据源：Key 健康、当前能真正跑起来的模型。

    个人启用配置与系统启用配置都会列进来（user:N / db:N），外加环境变量（env）。
    只回安全元信息，绝不回 Key 明文/片段/密文。每项：
        key / name / provider / model / base_url / source / source_label /
        is_default / key_state
    """
    import keyvault
    import models  # 延迟导入

    items: list[dict] = []
    if db is None:
        return items
    try:
        if user_id is not None:
            rows = db.scalars(
                select(models.UserModelConfig)
                .where(
                    models.UserModelConfig.user_id == user_id,
                    models.UserModelConfig.is_active.is_(True),
                )
                .order_by(
                    models.UserModelConfig.is_default.desc(),
                    models.UserModelConfig.id.asc(),
                )
            ).all()
            for row in rows:
                base = (row.base_url or "").strip()
                raw = _raw_key(db, models.UserModelConfig, row.id)
                state = keyvault.key_state(raw) if raw else keyvault.STATE_EMPTY
                if not base or state in (
                    keyvault.STATE_DAMAGED,
                    keyvault.STATE_UNSUPPORTED,
                    keyvault.STATE_EMPTY,
                ):
                    continue  # 不健康的配置不进选择器，省得用户选了就 401
                items.append(
                    {
                        "key": f"user:{row.id}",
                        "name": row.name or row.model,
                        "provider": row.provider or "",
                        "model": row.model or "",
                        "base_url": base,
                        "source": "user",
                        "source_label": SOURCE_LABELS["user"],
                        "is_default": bool(row.is_default),
                        "key_state": state,
                        "supports_vision": bool(getattr(row, "supports_vision", False)),
                    }
                )

        sys_rows = db.scalars(
            select(models.AIModelConfig)
            .where(models.AIModelConfig.status == "enabled")
            .order_by(
                models.AIModelConfig.is_default.desc(),
                models.AIModelConfig.id.asc(),
            )
        ).all()
        for row in sys_rows:
            base = (row.base_url or "").strip()
            raw = _raw_key(db, models.AIModelConfig, row.id)
            state = keyvault.key_state(raw) if raw else keyvault.STATE_EMPTY
            if not base or state in (
                keyvault.STATE_DAMAGED,
                keyvault.STATE_UNSUPPORTED,
                keyvault.STATE_EMPTY,
            ):
                continue
            items.append(
                {
                    "key": f"db:{row.id}",
                    "name": row.name or row.model,
                    "provider": row.provider or "",
                    "model": row.model or "",
                    "base_url": base,
                    "source": "db",
                    "source_label": SOURCE_LABELS["db"],
                    "is_default": bool(row.is_default),
                    "key_state": state,
                    "supports_vision": bool(getattr(row, "supports_vision", False)),
                }
            )

        env_cfg = _env_config()
        if env_cfg.api_key not in PLACEHOLDER_KEYS:
            items.append(
                {
                    "key": "env",
                    "name": "环境变量配置",
                    "provider": "env",
                    "model": env_cfg.model or "",
                    "base_url": env_cfg.base_url,
                    "source": "env",
                    "source_label": SOURCE_LABELS["env"],
                    "is_default": False,
                    "key_state": keyvault.STATE_OK,
                    "supports_vision": False,
                }
            )
    except Exception as exc:  # noqa: BLE001 选择器读取失败不能拖垮聊天
        logger.warning("读可用模型列表失败：%s", type(exc).__name__)
    return items


def default_model_key(db: Session | None, user_id: int | None) -> str | None:
    """与 resolve_model_config 同一条链：算出当前默认会落在哪个键上。

    返回 None 表示默认链最终落在环境变量，而环境变量也没有可用 Key
    （整条链都不可用，聊天应提示先去配置模型）。
    """
    if db is None:
        return None
    try:
        import models  # 延迟导入

        if user_id is not None:
            mine = db.scalar(_personal_default_stmt(models, user_id))
            if (
                mine is not None
                and (mine.base_url or "").strip()
                and _key_usable_raw(db, models.UserModelConfig, mine.id)
            ):
                return f"user:{mine.id}"
        cfg = db.scalar(_system_default_stmt(models))
        if (
            cfg is not None
            and (cfg.base_url or "").strip()
            and _key_usable_raw(db, models.AIModelConfig, cfg.id)
        ):
            return f"db:{cfg.id}"
        env_cfg = _env_config()
        if env_cfg.api_key not in PLACEHOLDER_KEYS:
            return "env"
    except Exception as exc:  # noqa: BLE001
        logger.warning("算默认模型键失败：%s", type(exc).__name__)
    return None


def resolve_model_config(
    db: Session | None = None,
    user_id: int | None = None,
    model_key: str | None = None,
) -> ModelRuntimeConfig:
    """选一次调用真正用的配置。

    优先级（每一步都必须是「明确设为默认」，不存在「第一条自动生效」）：
        会话指定（model_key：user:N / db:N / env，聊天界面按会话选择）
        > 个人默认（已启用 + 设为使用中）
        > 管理员系统默认（启用 + 设为默认）
        > 环境变量。
    - 会话指定的配置不可用（停用 / Key 不健康 / 不属于该用户）时落回默认链；
      聊天层会在 meta 帧里说明实际用了哪个，绝不悄悄用错账号的 Key。
    - 只是「已启用」但没设为默认的个人配置属于备用，只有在被会话明确选中时才会用。
    - 每次调用都重新查库（不缓存）——改完立刻生效，不重启。
    - source 字段：user / db / env，方便日志和测试区分来源。
    """
    if db is None:
        return _env_config()
    key = (model_key or "").strip()
    try:
        if key:
            picked = _explicit_config(db, user_id, key)
            if picked is not None:
                return picked

        import models  # 延迟导入，避免 ai_client ↔ models 潜在循环

        # 1) 用户个人默认
        if user_id is not None:
            mine = db.scalar(_personal_default_stmt(models, user_id))
            if mine is not None:
                # 个人配置一旦在使用就是用户的明确选择：没填 Key 就按「未配置」处理，
                # 不再偷偷借用管理员/环境变量的 Key（否则用户以为自己用的是自己的账号）。
                base = (mine.base_url or "").strip()
                return ModelRuntimeConfig(
                    base or settings.deepseek_base_url,
                    mine.model or settings.deepseek_model,
                    # 没填接口地址时也不带 Key 出门：绝不把用户的 Key 发往它没指定的服务
                    mine.api_key if base else "",
                    float(mine.temperature) if mine.temperature is not None else 0.3,
                    int(mine.max_tokens) if mine.max_tokens else 4096,
                    mine.name or mine.model,
                    "user",
                    int(getattr(mine, "context_length", None) or 32768),
                    bool(getattr(mine, "supports_vision", False)),
                )

        # 2) 管理员系统默认
        cfg = db.scalar(_system_default_stmt(models))
        if cfg is None:
            return _env_config()
        return ModelRuntimeConfig(
            cfg.base_url or settings.deepseek_base_url,
            cfg.model or settings.deepseek_model,
            cfg.api_key or settings.deepseek_api_key,
            float(cfg.temperature) if cfg.temperature is not None else 0.3,
            int(cfg.max_tokens) if cfg.max_tokens else 4096,
            cfg.name or cfg.model,
            "db",
            int(getattr(cfg, "context_length", None) or 32768),
            bool(getattr(cfg, "supports_vision", False)),
        )
    except Exception as exc:  # noqa: BLE001  配置读取失败不能让业务崩
        logger.warning("读 AI 模型配置失败，回退环境变量：%s", type(exc).__name__)
        return _env_config()


SOURCE_LABELS = {
    "user": "个人默认",
    "db": "管理员系统默认",
    "env": "环境变量",
}

USAGE_LABELS = {
    "in_use": "使用中",
    "standby": "备用",
    "disabled": "已停用",
}


def personal_usage(is_active: bool | None, is_default: bool | None) -> str:
    """一条个人配置在列表里的身份——与 resolve_model_config 的选取条件同一条规则。

    in_use：已启用 + 明确设为默认（当前确实在用）；
    standby：已启用但不是默认（备用，不在使用）；
    disabled：已停用。
    """
    if is_active and is_default:
        return "in_use"
    return "standby" if is_active else "disabled"


def _raw_key(db: Session, model, row_id: int) -> str | None:
    """读库里的原始值（不经过列类型解密），只用来判断 Key 的状态，绝不返回给前端。"""
    from sqlalchemy import literal_column

    return db.execute(
        select(literal_column("api_key"))
        .select_from(model)
        .where(literal_column("id") == row_id)
    ).scalar()


def _key_problem(state: str, has_key: bool, base: str) -> tuple[str, str]:
    """→ (key_state, problem)。problem 是给界面用的稳定代码，note 是给人看的说明。"""
    import keyvault

    if state in (keyvault.STATE_DAMAGED, keyvault.STATE_UNSUPPORTED):
        return state, f"key_{state}"
    if not has_key:
        return "missing", "key_missing"
    return state, ("none" if base else "base_missing")


_PROBLEM_NOTES = {
    "key_missing": "还没有填写可用的 API Key，AI 功能暂不可用",
    "key_damaged": "保存的 Key 无法解密（可能是换了 Windows 账户或数据被改动），请编辑并重新输入 API Key",
    "key_unsupported": "保存的 Key 用的是当前版本不认识的加密格式，请重新输入 API Key",
    "base_missing": "还没有填写接口地址，补上后才能使用",
}


def describe_effective_model(db: Session | None, user_id: int | None) -> dict:
    """回答「现在到底在用哪个模型」——由后端算，前端不许自己猜。

    只回安全元信息：配置名、服务商、模型名、接口地址、来源、Key 是否已配置（布尔）、
    Key 状态码、问题码。绝不回 Key 明文、片段或密文。
    选取顺序与 resolve_model_config 完全一致（共用同一条查询）。
    """
    import keyvault

    cfg = resolve_model_config(db, user_id=user_id)
    key = (cfg.api_key or "").strip()
    provider = None
    config_id = None
    base = (cfg.base_url or "").strip()
    state = keyvault.STATE_OK if key else keyvault.STATE_EMPTY

    if db is not None:
        try:
            import models

            row = None
            if cfg.source == "user" and user_id is not None:
                row = db.scalar(_personal_default_stmt(models, user_id))
                if row is not None:
                    config_id = row.id
                    # 展示用用户自己填的地址：没填就是没填，不拿系统地址冒充
                    base = (row.base_url or "").strip()
            elif cfg.source == "db":
                row = db.scalar(_system_default_stmt(models))
            if row is not None:
                provider = row.provider
                # 看库里原始值：损坏/不认识的密文要明确告诉用户「需要重新输入」，
                # 同时保证密文本身不会被当成 Key 发出去
                plain, state = keyvault.inspect(_raw_key(db, type(row), row.id))
                if plain.strip() or state in (keyvault.STATE_DAMAGED, keyvault.STATE_UNSUPPORTED):
                    key = plain.strip()
                # 行里没有可用 Key 时保持 resolve 的取值（管理员配置缺 Key 时沿用环境变量 Key）
        except Exception as exc:  # noqa: BLE001  查询失败只影响展示，不影响调用
            logger.warning("读取模型来源详情失败：%s", type(exc).__name__)

    has_key = key not in PLACEHOLDER_KEYS
    key_state, problem = _key_problem(state, has_key, base)

    if cfg.source == "user":
        note = f"正在使用你设为「使用中」的个人模型「{cfg.name}」"
    elif cfg.source == "db":
        note = ("你没有设为「使用中」的个人模型，正在使用管理员设置的默认模型"
                f"「{cfg.name}」；把某条个人配置「设为使用中」即可切换")
    else:
        note = "管理员还没有设置系统默认模型，正在使用环境变量里的兜底配置"

    if problem != "none":
        tail = _PROBLEM_NOTES[problem]
        if cfg.source == "user":
            note = f"「{cfg.name}」是你的个人默认，但{tail}"
        elif cfg.source == "db":
            note = f"正在回退到管理员的默认模型「{cfg.name}」，它{tail}"
        else:  # env
            note = f"还没有可用的模型（没有使用中的个人模型，管理员也没有设置系统默认）：{tail}"

    return {
        "source": cfg.source,
        "source_label": SOURCE_LABELS.get(cfg.source, cfg.source),
        "config_id": config_id,
        "name": cfg.name,
        "provider": provider,
        "model": cfg.model,
        "base_url": build_chat_completions_url(base) if base else "",
        "configured": has_key,
        "available": has_key and bool(base),
        "key_state": key_state,
        "problem": problem,
        "note": note,
        "keystore": keyvault.keystore_mode(),
    }


def resolve_prompt(db: Session | None, code: str, fallback: str, variables: dict | None = None) -> str:
    """按编码读 Prompt 模板并替换 {var} 占位符；表里没有就用代码里的兜底模板。"""
    text = fallback
    if db is not None:
        try:
            import models  # 延迟导入

            row = db.scalar(
                select(models.PromptTemplate).where(
                    models.PromptTemplate.code == code,
                    models.PromptTemplate.status == "enabled",
                )
            )
            if row is not None and row.content:
                text = row.content
        except Exception as exc:  # noqa: BLE001
            logger.warning("读 Prompt 模板 %s 失败，用内置模板：%s", code, exc)
    if variables:
        for key, value in variables.items():
            text = text.replace("{" + key + "}", str(value if value is not None else ""))
    return text


def _write_call_log(
    db: Session | None,
    *,
    business_type: str,
    status: str,
    model_name: str | None,
    mode: str,
    prompt: str,
    response: str | None,
    error: str | None,
    duration_ms: int,
    user_id: int | None = None,
    goal_id: int | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    total_tokens: int | None = None,
) -> None:
    """日志写失败只警告，绝不影响业务结果。

    隐私边界：默认只存元数据 + 脱敏后的短摘要，完整提示词/返回原文不落库。
    AI_LOG_FULL_TEXT=1 时才存全文（仅限本机排障）。
    """
    if db is None:
        return
    full_text = bool(getattr(settings, "ai_log_full_text", False))
    prompt_limit = 20000 if full_text else 300
    try:
        import models  # 延迟导入

        db.add(
            models.AICallLog(
                user_id=user_id,
                goal_id=goal_id,
                business_type=business_type,
                status=status,
                model_name=model_name,
                mode=mode,
                prompt=truncate_for_log(redact_secrets(prompt), prompt_limit),
                response=truncate_for_log(redact_secrets(response), prompt_limit) or None,
                error=truncate_for_log(redact_secrets(error), 2000) or None,
                duration_ms=duration_ms,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
            )
        )
        db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("写 AI 调用日志失败：%s", exc)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass


def _prune_ai_call_logs(db: Session | None) -> None:
    """按保留期清理调用日志（AI_LOG_RETENTION_DAYS，默认 90 天；0 = 不清理）。

    每个进程每小时最多清理一次：每次调用都 DELETE 一遍纯属浪费。
    """
    global _last_prune_at
    days = int(getattr(settings, "ai_log_retention_days", 90) or 0)
    if days <= 0:
        return
    now = time.time()
    if now - _last_prune_at < 3600:
        return
    _last_prune_at = now
    from database import SessionLocal  # 延迟导入，避免循环依赖

    own = db is None
    session = db or SessionLocal()
    try:
        import datetime as _dt

        import models  # 延迟导入

        cutoff = _dt.datetime.now() - _dt.timedelta(days=days)
        n = session.query(models.AICallLog).filter(
            models.AICallLog.created_at < cutoff
        ).delete(synchronize_session=False)
        session.commit()
        if n:
            logger.info("已清理 %s 条超过 %s 天的 AI 调用日志", n, days)
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        logger.warning("清理 AI 调用日志失败：%s", exc)
    finally:
        if own:
            session.close()


_last_prune_at = 0.0


# ---------------- 各家厂商适配 ----------------
# 任何「OpenAI 兼容」的服务商都走同一个 /chat/completions，差别只在接口地址、模型名和参数习惯。
# 下面这张表只做两件事：①让用户在表单里点一下就填好地址；②出错时给出指向性的提示。
# 不替用户预选服务商，这里也不存任何 Key。模型名是示例，以服务商控制台为准，可以随手改。

VENDOR_PRESETS: list[dict] = [
    {
        "id": "zhipu", "label": "智谱 AI", "provider": "zhipu",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "models": ["glm-4.6", "glm-4.5-air", "glm-4.5-flash"],
        "note": "GLM 系列。接口地址是 /api/paas/v4，不是 /v1",
    },
    {
        "id": "deepseek", "label": "DeepSeek", "provider": "deepseek",
        "base_url": "https://api.deepseek.com",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "note": "deepseek-reasoner 是思考型模型，出结果较慢",
    },
    {
        "id": "qwen", "label": "通义千问", "provider": "dashscope",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "models": ["qwen-plus", "qwen3-max", "qwen-flash"],
        "note": "阿里云百炼的 OpenAI 兼容地址",
    },
    {
        "id": "kimi", "label": "Kimi", "provider": "moonshot",
        "base_url": "https://api.moonshot.cn/v1",
        "models": ["kimi-latest", "moonshot-v1-8k"],
        "note": "月之暗面。思考型模型出结果较慢",
    },
    {
        "id": "doubao", "label": "豆包", "provider": "volcengine",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "models": ["doubao-seed-1-6-250615", "doubao-seed-1-6-flash-250615"],
        "note": "火山方舟。模型名也可以填接入点 ID（ep- 开头）",
    },
    {
        "id": "siliconflow", "label": "硅基流动", "provider": "siliconflow",
        "base_url": "https://api.siliconflow.cn/v1",
        "models": ["Qwen/Qwen3-8B", "deepseek-ai/DeepSeek-V3", "zai-org/GLM-4.5"],
        "note": "聚合多家开源模型，一个 Key 可以切换多个模型",
    },
    {
        "id": "qianfan", "label": "百度千帆", "provider": "qianfan",
        "base_url": "https://qianfan.baidubce.com/v2",
        "models": ["ernie-4.5-turbo-128k", "ernie-4.5-turbo-32k", "ernie-speed-128k"],
        "note": "文心系列。接口地址是 /v2",
    },
    {
        "id": "hunyuan", "label": "腾讯混元", "provider": "tencent",
        "base_url": "https://api.hunyuan.cloud.tencent.com/v1",
        "models": ["hunyuan-turbos-latest"],
        "note": "腾讯云",
    },
    {
        "id": "minimax", "label": "MiniMax", "provider": "minimax",
        "base_url": "https://api.minimaxi.com/v1",
        "models": ["MiniMax-M2"],
        "note": "接口地址是 /v1",
    },
    {
        # 「自定义模型」= 兼容 OpenAI 格式的任意服务（本地推理、聚合平台、公司内部网关…）
        "id": "custom", "label": "自定义模型", "provider": "custom",
        "base_url": "",
        "models": [],
        "note": "兼容 OpenAI 格式：填自己的接口地址和模型名",
    },
]


def vendor_presets() -> list[dict]:
    """给表单用的服务商清单（深拷贝，附带规范化后的完整接口地址）。"""
    out = []
    for preset in VENDOR_PRESETS:
        item = {k: (list(v) if isinstance(v, list) else v) for k, v in preset.items()}
        # 自定义模型没有固定地址：接口地址由用户自己填
        item["endpoint"] = build_chat_completions_url(preset["base_url"]) if preset["base_url"] else ""
        out.append(item)
    return out


def _url_host(url: str) -> str:
    try:
        return httpx.URL(url).host or url
    except Exception:  # noqa: BLE001
        return url


def _hint_for_host(host: str) -> str:
    for preset in VENDOR_PRESETS:
        if not preset["base_url"]:
            continue
        if httpx.URL(preset["base_url"]).host == host:
            return f"{preset['label']} 的接口地址应填 {preset['base_url']}"
    return (
        "多数服务商的接口地址以 /v1 结尾"
        "（智谱是 /api/paas/v4，通义千问是 /compatible-mode/v1，百度千帆是 /v2）"
    )


# 出错时从上游报错里只认这些关键词。有的服务商会把 Key 片段写进报错原文，所以原文绝不回显。
_MODEL_RE = re.compile(r"model\b[^.]{0,80}\b(not found|not exist|does not exist|invalid|unknown|not support)")
_PARAM_WORDS = (
    "unsupported", "unknown parameter", "unrecognized", "not supported", "unexpected keyword",
    "invalid_request", "extra inputs", "temperature", "max_tokens", "参数",
)
_QUOTA_WORDS = ("insufficient", "balance", "quota", "余额", "arrear", "欠费", "额度")
_LIMIT_WORDS = ("rate limit", "too many", "频率", "concurrency", "限流", "throttl")
_AUTH_WORDS = ("authentication", "unauthorized", "api key", "apikey", "api_key", "认证", "密钥", "invalid token")
_PATH_WORDS = ("cannot post", "no route", "route not", "not found", "404")


def _upstream_keywords(text: str, auth_only: bool = False) -> str:
    """只返回归类后的中文提示；认不出来就返回空串。

    auth_only=True 时不去猜模型名和参数：上游在认证失败的报错里常顺带提到它们，容易误导。
    """
    blob = (text or "").lower()
    if not auth_only and _MODEL_RE.search(blob):
        return "模型名不对，这个服务商没有叫这个名字的模型"
    for words, hint in (
        ((), "服务商不接受某个参数，例如温度、最大 Token") if auth_only else (_PARAM_WORDS, "服务商不接受某个参数，例如温度、最大 Token"),
        (_QUOTA_WORDS, "账号余额或额度不足"),
        (_LIMIT_WORDS, "请求太频繁，触发了限流"),
        (_AUTH_WORDS, "Key 不对、已过期，或者没有开通这个模型"),
        (_PATH_WORDS, "这个路径上没有接口，接口地址不对"),
    ):
        if any(w in blob for w in words):
            return hint
    return ""


def _proxy_tail() -> str:
    """连不上时的补充提示：有系统代理就点名，提醒用户检查代理软件。不含任何凭证。"""
    summary = netclient.proxy_summary()
    return f"；检测到系统代理（{summary}），连不上时先确认代理软件是否在运行" if summary else ""


def explain_status(status_code: int, resp_text: str, url: str) -> tuple[str, str]:
    """把上游状态码翻译成用户看得懂的结论。返回 (类别, 文案)。绝不回显上游原文。"""
    code = status_code
    hint = _upstream_keywords(resp_text or "", auth_only=code in (401, 403))
    if hint:
        hint = "。服务商提示：" + hint
    if code == 400:
        return "bad_request", (
            f"服务商拒绝了这次请求（400）{hint}。"
            "可以先把温度改回 0.3、最大 Token 保持 4096，并核对模型名"
        )
    if code == 401:
        return "auth", f"AI 接口认证失败（401）：API Key 不对或已过期，到服务商控制台重新复制一次{hint}"
    if code == 402:
        return "quota", f"账号余额或额度不足（402）：到服务商处充值{hint}"
    if code == 403:
        return "forbidden", f"这把 Key 没有权限（403）：确认已经开通这个模型，或账号、地区不受限{hint}"
    if code == 404:
        return "not_found", (
            f"接口地址不对（404）：实际请求的是 {url}。"
            f"{_hint_for_host(_url_host(url))}；也检查模型名是否写对"
        )
    if code in (408, 504):
        return "timeout", f"服务商响应超时（{code}）：稍后再试，或换一个更快的模型"
    if code == 413:
        return "too_long", "发送的内容太长（413）：换上下文更长的模型，或减少资料"
    if code == 429:
        return "rate_limit", f"请求太频繁或并发超限（429）：触发限流，稍后再试{hint}"
    if code >= 500:
        return "server", f"服务商自己的接口出错了（{code}），稍后再试{hint}"
    return "http", f"接口返回 {code}{hint}"


def _headers(cfg: ModelRuntimeConfig) -> dict:
    headers = {"Content-Type": "application/json"}
    # 没 Key（本机推理服务常见）就不发 Authorization 头：有的服务见到空 Bearer 会直接 401
    if (cfg.api_key or "").strip():
        headers["Authorization"] = f"Bearer {cfg.api_key}"
    return headers


def _message_content(resp: httpx.Response, url: str) -> tuple[str | None, str]:
    """从 200 响应里取正文。

    返回 (正文, 问题说明)：
    - ("正文", "")         正常
    - ("", "说明")         接口通了、模型有响应，但这次没有写出正文
    - (None, "原因")       格式不对或上游在 200 里报了错
    """
    try:
        data = resp.json()
    except ValueError:
        return None, (
            f"AI 返回格式异常：接口返回的不是 JSON。"
            f"检查接口地址是不是填成了网页地址（实际请求：{url}）"
        )
    if not isinstance(data, dict):
        return None, "AI 返回格式异常：返回的不是预期的结构"
    if data.get("error") and not data.get("choices"):
        hint = _upstream_keywords(json.dumps(data["error"], ensure_ascii=False))
        return None, "服务商返回了错误：" + (hint or "请在服务商控制台查看原因")
    choices = data.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        return None, "AI 返回格式异常：接口通了，但没有返回任何结果（choices 为空）"
    choice = choices[0]
    msg = choice.get("message") or {}
    content = msg.get("content")
    if isinstance(content, list):
        content = "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    text = str(content or "").strip()
    if text:
        return text, ""
    if choice.get("finish_reason") == "length":
        return "", (
            "模型把输出额度（最大 Token）全花在思考上了，没有写出正文。"
            "把「最大 Token」调大，或换一个非思考型模型"
        )
    if msg.get("reasoning_content") or msg.get("reasoning"):
        return "", "这次模型只输出了思考过程、没有写正文（思考型模型常见）：把「最大 Token」调大再试"
    return "", "模型返回了空内容：换个模型名再试"


def _post_with_fallback(client: httpx.Client, url: str, payload: dict, headers: dict) -> tuple[httpx.Response, bool]:
    """400 时去掉 temperature / max_tokens / reasoning_effort 再试一次。

    不少模型（尤其是思考型）不接受这几个参数。返回 (响应, 是否改用了默认参数)。
    流式请求同理：400 时调用方会去掉同样的参数重发。
    """
    resp = client.post(url, json=payload, headers=headers)
    if resp.status_code != 400:
        return resp, False
    minimal = {
        k: v for k, v in payload.items() if k not in ("temperature", "max_tokens", "reasoning_effort")
    }
    retry = client.post(url, json=minimal, headers=headers)
    return retry, retry.status_code < 400


@dataclass(slots=True)
class ProbeResult:
    """「测试连接」的结果。endpoint / model 是实际请求的地址和模型，不含任何 Key。"""

    ok: bool
    category: str
    message: str
    model: str = ""
    endpoint: str = ""
    latency_ms: int = 0
    replied: bool = False


def probe_model(cfg: ModelRuntimeConfig, *, key_from: str = "", timeout: float = 60.0) -> ProbeResult:
    """真实请求一次 /chat/completions，判断这组「地址 + 模型名 + Key」能不能用。

    判定口径：接口回 200 且带 choices 就算连通（认证、地址、模型名都对）；
    正文为空单独标成 empty（思考型模型常见），不算失败也不冒充有内容。
    """
    url = build_chat_completions_url(cfg.base_url)
    used = f"（{key_from}）" if key_from else ""
    started = time.perf_counter()

    def done(ok: bool, category: str, message: str, replied: bool = False) -> ProbeResult:
        return ProbeResult(ok, category, message, cfg.model, url,
                           int((time.perf_counter() - started) * 1000), replied)

    payload: dict = {
        "model": cfg.model,
        "messages": [{"role": "user", "content": "请只回复两个字：收到"}],
        "temperature": cfg.temperature,
        "max_tokens": cfg.max_tokens,
        "stream": False,
    }
    # 这两家的思考型模型可以关掉思考，测试时快很多；不接受这个参数也没关系，下面有回退
    host = _url_host(url)
    if host == "open.bigmodel.cn":
        payload["thinking"] = {"type": "disabled"}
    elif host == "dashscope.aliyuncs.com":
        payload["enable_thinking"] = False

    try:
        with make_client(timeout=timeout) as client:
            resp, _ = _post_with_fallback(client, url, payload, _headers(cfg))
    except httpx.TimeoutException:
        return done(False, "timeout", (
            f"连接失败{used}：连接超时（{int(timeout)} 秒），{host} 没有在规定时间内回应。"
            "思考型模型可能较慢，稍后重试"
        ))
    except httpx.HTTPError as exc:
        return done(False, "network", (
            f"网络请求失败（{type(exc).__name__}）：连不上 {host}，"
            f"检查接口地址和网络{_proxy_tail()}"
        ))

    if resp.status_code >= 400:
        category, message = explain_status(resp.status_code, resp.text, url)
        return done(False, category, f"连接失败{used}：{message}")

    content, issue = _message_content(resp, url)
    if content is None:
        return done(False, "format", f"连接失败{used}：{issue}")
    if content:
        return done(True, "ok", (
            f"连接成功{used}：模型 {cfg.model} 正常响应，回复「{content[:12]}」"
        ), replied=True)
    return done(True, "empty", (
        f"连接成功{used}：模型 {cfg.model} 有响应，地址、Key、模型名都对；{issue}"
    ))


def _chat(
    system: str,
    user: str,
    temperature: float = 0.3,
    max_tokens: int = 4096,
    cfg: ModelRuntimeConfig | None = None,
) -> tuple[bool, str, str, dict]:
    """调一次 chat/completions，可重试错误自动指数退避。返回 (成功, 正文, 错误, usage)。"""
    cfg = cfg or _env_config()
    url = build_chat_completions_url(cfg.base_url)
    payload = {
        "model": cfg.model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": cfg.temperature,
        "max_tokens": cfg.max_tokens,
        "stream": False,
    }

    dropped = False
    resp: httpx.Response | None = None
    attempts = 1 + _MAX_RETRIES
    for attempt in range(attempts):
        try:
            with make_client(timeout=120) as client:
                resp, dropped = _post_with_fallback(client, url, payload, _headers(cfg))
        except httpx.TimeoutException:
            if attempt < attempts - 1:
                time.sleep(_RETRY_BASE_DELAY * (2 ** attempt))
                continue
            return False, "", "调用 AI 超时（120 秒）：思考型模型出结果慢，可以稍后重试或换一个更快的模型", {}
        except httpx.HTTPError as exc:
            # 只记异常类型，不记 headers（里面有 Key）
            if attempt < attempts - 1:
                time.sleep(_RETRY_BASE_DELAY * (2 ** attempt))
                continue
            return False, "", (
                f"网络请求失败（{type(exc).__name__}）：连不上 {_url_host(url)}，"
                f"检查接口地址和网络{_proxy_tail()}"
            ), {}

        if resp.status_code in _RETRYABLE_STATUS and attempt < attempts - 1:
            wait = _retry_after_seconds(resp) or _RETRY_BASE_DELAY * (2 ** attempt)
            logger.info("模型返回 %s，%.1f 秒后重试（第 %s 次）",
                        resp.status_code, wait, attempt + 1)
            time.sleep(wait)
            continue
        break

    assert resp is not None
    if resp.status_code >= 400:
        return False, "", explain_status(resp.status_code, resp.text, url)[1], {}

    content, issue = _message_content(resp, url)
    if not content:
        return False, "", issue, {}
    # 真实用量以服务商返回的 usage 为准（OpenAI 兼容接口都有这三个字段）
    usage: dict = {}
    try:
        u = resp.json().get("usage") or {}
        usage = {
            k: int(u[k])
            for k in ("prompt_tokens", "completion_tokens", "total_tokens")
            if isinstance(u.get(k), (int, float))
        }
    except (ValueError, TypeError, AttributeError):
        usage = {}
    if dropped:
        logger.info("模型 %s 不接受 temperature/max_tokens，已改用默认参数", cfg.model)
    return True, content, "", usage


# ---------------- mock 数据 ----------------
# 没有 Key 时用这些假数据把链路跑通；真实调用代码一行不少。


def _estimate_tokens(text: str) -> int:
    """演示模式没有真实 API usage，按字符数粗估（中文约一字一 token 的一半计）。"""
    return estimate_tokens(text)


def _mock_knowledge_points(material_name: str, count: int = 5) -> list[dict]:
    templates = [
        ("核心概念与定义",
         "本资料里最基础的术语和它解决的问题边界。先用自己的话说清它是什么，再举一个资料里的例子，"
         "最后说明它不适用的场景，避免后面把概念用错地方。"),
        ("环境搭建与依赖安装",
         "把本资料依赖的运行环境在本机装好，并逐项验证版本号与资料要求一致。"
         "记录每条安装命令和验证输出，后面遇到环境问题能按这份记录复现和定位。"),
        ("最小可运行示例",
         "照着资料写出一个能跑起来的最小例子，看懂每一行在做什么。跑通后改一个参数观察结果变化，"
         "用这个变化验证自己真的理解了执行流程，而不是抄了一遍代码。"),
        ("常见错误与排查",
         "认出三类典型报错：环境缺失、参数误用、理解偏差。每类记一条真实报错信息和对应的排查路径，"
         "知道先看哪个日志、搜哪个关键词，出错时不慌。"),
        ("与已有知识的联系",
         "说清这块内容和你已掌握的部分怎么衔接：复用了哪些旧知识、扩展了哪些、哪里和旧理解冲突。"
         "把衔接写成一段话，它是后面记忆和迁移的锚点。"),
    ]
    out = []
    for i, (title, summary) in enumerate(templates[:count], start=1):
        out.append(
            {
                "title": title,
                "summary": summary,
                "importance": 5 if i == 1 else max(2, 6 - i),
                "source_excerpt": f"《{material_name}》· 第 {i} 节（支撑片段见原文对应段落）",
            }
        )
    return out


_MOCK_PHASES = [
    ("通读与标记",
     "把这一部分通读一遍，看不懂的地方用问号标出来，中途不要停下来查。读完后数一下标记："
     "超过五处说明难度偏高，拆成两天学；少于三处说明可以明天直接进入精读。"),
    ("精读与笔记",
     "回头精读标记处，逐个查资料弄懂，用自己的话写三行笔记：是什么、为什么、怎么用。"
     "不许抄原文；写完读一遍，读着磕绊的地方就是还没懂的地方，重写。"),
    ("动手练习",
     "照着示例敲一遍，确认输出和资料一致；然后关掉资料凭记忆重写一次。卡住的地方就是真实盲点："
     "记下来，回资料对照后再写一遍，直到能脱稿跑通。"),
    ("复述与自查",
     "不看资料，把今天的要点像给别人讲课一样讲一遍，录下来。回听时标出讲不出和讲错的地方，"
     "这些就是明天要先补的内容，比重新通读一遍更省时间。"),
    ("串联与输出",
     "把这块内容接到上一块上：写一段话说明上一块解决什么问题、这一块补了什么、两者在一个完整例子里"
     "怎么配合。写不出来就回去看两块的开头小结，再写。"),
    ("查漏与提问",
     "把仍然含糊的地方列成问题清单，能自己答的先答并把答案写在旁边；答不上的标红，"
     "明天查资料或问人。问题清单比笔记更值钱：它是下一轮学习的入口。"),
    ("小结与归档",
     "用五句话总结这一部分：解决什么问题、核心方法、常见坑、与旧知识的联系、下一步练什么。"
     "存进笔记并设提醒下周回看一遍，遗忘曲线在第一周最陡。"),
]


def _mock_plan(goal_title: str, days: int = 7) -> dict:
    plan = {
        "title": f"{goal_title} · 分日学习计划",
        "days": [],
    }
    for d in range(1, days + 1):
        phase, content = _MOCK_PHASES[(d - 1) % len(_MOCK_PHASES)]
        plan["days"].append(
            {
                "day_index": d,
                "title": f"{phase}（第 {d} 天）",
                "content": content,
                "acceptance": (
                    f"验收：能不看资料完成「{phase}」这一步的产出（笔记/录音/可运行代码任一），"
                    "并写一句自评说明哪里达标、哪里还差；达不到就标记未完成，明天补做。"
                ),
                "est_minutes": 45 + (d % 3) * 15,
            }
        )
    return plan


def _mock_review(goal_title: str, done: int, total: int, streak: int) -> dict:
    pct = round(done / total * 100) if total else 0
    return {
        "content": (
            f"《{goal_title}》阶段数据：任务共 {total} 项，已完成 {done} 项，完成率 {pct}%，"
            f"当前连续打卡 {streak} 天。"
            f"从完成率看，{'整体节奏健康，任务量与可用时间匹配' if pct >= 60 else '进度偏慢，需要检查是任务量偏大还是时间被切碎'}；"
            f"从连续天数看，{'打卡习惯已初步形成，保持当前节奏即可' if streak >= 3 else '打卡仍有断档，习惯尚未稳定，建议固定每天同一时段学习'}。"
            "以上判断全部基于给定记录，未记录的情况不做推测。"
        ),
        "suggestions": (
            "1) 把超过 60 分钟的任务拆成两个 30 分钟子任务，先完成第一个，降低启动阻力；"
            "2) 每次打卡后立刻写一句复盘（学了什么、卡在哪），比周末补记有效；"
            "3) 卡壳超过 15 分钟先记录问题再跳过，第二天集中解决记录下来的问题；"
            "4) 每周日花 10 分钟看完成率，连续两周低于 60% 就把每日任务量减三分之一。"
        ),
    }


# ---------------- 对外统一入口 ----------------


def ask_json(
    system: str,
    user: str,
    mock_factory=None,
    *,
    db: Session | None = None,
    prompt_code: str | None = None,
    business_type: str = "ai_call",
    prompt_variables: dict | None = None,
    user_id: int | None = None,
    goal_id: int | None = None,
) -> AIResult:
    """要模型返回 JSON。mock_factory 是没 Key 时生成假数据的函数。

    课程94改造：
    - db 传进来时会从 sp_ai_model_config / sp_prompt_template 读配置（改完立即生效）。
    - prompt_code 命中模板表就用模板正文替换业务层写死的 system（变量占位符也替换）。
    - 每次调用都落一条 sp_ai_call_log，失败也有记录。
    老调用（位置参数 system/user/mock_factory）完全兼容。
    """
    cfg = resolve_model_config(db, user_id=user_id)
    effective_system = (
        resolve_prompt(db, prompt_code, system, prompt_variables)
        if prompt_code
        else system
    )
    started = time.perf_counter()
    mock = is_mock_mode(cfg)
    prompt_text = f"[SYSTEM]\n{effective_system}\n\n[USER]\n{user}"

    def _finish(result: AIResult, usage: dict | None = None) -> AIResult:
        raw = result.raw
        if not raw and result.ok and result.data is not None:
            try:
                raw = json.dumps(result.data, ensure_ascii=False)
            except (TypeError, ValueError):
                raw = ""
        u = dict(usage or {})
        if not u and result.ok:
            # 服务商没返回 usage（本机推理服务、部分代理都这样）：按字符估算。
            # 否则「调用成功了却 0 token」会把趋势图和模型用量图带偏。
            pt = _estimate_tokens(prompt_text)
            ct = _estimate_tokens(raw)
            u = {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}
        _write_call_log(
            db,
            business_type=business_type,
            status="success" if result.ok else "failed",
            model_name=cfg.model,
            mode=result.mode,
            prompt=prompt_text,
            response=raw,
            error=result.error or None,
            duration_ms=int((time.perf_counter() - started) * 1000),
            user_id=user_id,
            goal_id=goal_id,
            prompt_tokens=u.get("prompt_tokens"),
            completion_tokens=u.get("completion_tokens"),
            total_tokens=u.get("total_tokens"),
        )
        _prune_ai_call_logs(db)
        return result

    if mock:
        if mock_factory is None:
            return _finish(AIResult(False, error="mock 模式缺少假数据构造器", mode="mock"))
        try:
            data = mock_factory()
        except Exception as exc:  # noqa: BLE001
            return _finish(AIResult(False, error=f"mock 数据生成失败：{exc}", mode="mock"))
        return _finish(
            AIResult(True, data=data, raw=json.dumps(data, ensure_ascii=False), mode="mock")
        )

    # 解析失败重试一次：模型偶发输出坏 JSON，重问一次大多能好。
    # 网络/限流层的重试在 _chat 里，这里只补「格式不合格」这一类。
    last = AIResult(False, error="未发起调用", mode="real")
    for _attempt in range(2):
        ok, content, err, usage = _chat(effective_system, user, cfg=cfg)
        if not ok:
            return _finish(AIResult(False, error=err, mode="real"), usage)
        parsed_ok, data, parse_err = parse_json_response(content)
        if parsed_ok:
            return _finish(AIResult(True, data=data, raw=content, mode="real"), usage)
        logger.warning("AI 返回的 JSON 无法解析：%s", parse_err)
        last = _finish(AIResult(False, error=parse_err, raw=content, mode="real"), usage)
    return last


def knowledge_mock(material_name: str):
    return lambda: _mock_knowledge_points(material_name)


def plan_mock(goal_title: str, days: int = 7):
    return lambda: _mock_plan(goal_title, days)


def review_mock(goal_title: str, done: int, total: int, streak: int):
    return lambda: _mock_review(goal_title, done, total, streak)


# ============================================================
# 第四阶段新增：流式聊天（SSE）
# 有 Key 就真调 OpenAI 兼容接口逐字吐；没 Key 明确返回 unconfigured，
# 绝不把 mock 假数据伪装成真实回答。
# ============================================================

UNCONFIGURED_MSG = (
    "AI 模型尚未配置：请先在「AI 模型配置」里启用一个已填写 API Key 的模型，"
    "或由管理员通过环境变量安全注入凭证后再对话。"
)


def chat_decide_tools(
    messages: list[dict],
    tools: list[dict],
    *,
    db: Session | None = None,
    user_id: int | None = None,
    model_key: str | None = None,
) -> tuple[list[dict], str]:
    """非流式调用一次，让模型决定要不要调工具。

    返回 (tool_calls, error)。tool_calls 每项形如
    {"id":..., "function":{"name":..., "arguments":"{...}"}}。
    unconfigured 直接返回 ([], "")，不伪造工具调用。
    model_key：会话选定的模型键（user:N / db:N / env），与 chat_stream 同源。
    """
    cfg = resolve_model_config(db, user_id=user_id, model_key=model_key)
    if is_mock_mode(cfg):
        return [], ""

    url = build_chat_completions_url(cfg.base_url)
    payload = {
        "model": cfg.model,
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        "temperature": 0,
        "max_tokens": max(1024, min(cfg.max_tokens, 2048)),  # 思考型模型需要更多额度
        "stream": False,
    }
    headers = _headers(cfg)
    try:
        with make_client(timeout=120) as client:
            resp, _ = _post_with_fallback(client, url, payload, headers)
    except httpx.TimeoutException:
        return [], "工具决策超时（120 秒）：思考型模型出结果慢，稍后重试"
    except httpx.HTTPError as exc:
        return [], f"工具决策网络失败：{type(exc).__name__}"
    if resp.status_code >= 400:
        return [], "工具决策失败：" + explain_status(resp.status_code, resp.text, url)[1]
    try:
        msg = resp.json()["choices"][0]["message"]
        calls = msg.get("tool_calls") or []
        return calls, ""
    except (KeyError, IndexError, ValueError, TypeError):
        return [], ""


def chat_stream(
    messages: list[dict],
    *,
    db: Session | None = None,
    user_id: int | None = None,
    model_key: str | None = None,
    reasoning_level: str | None = None,
):
    """生成器：逐段 yield 文本片段。返回 (mode, final_text)。

    用方式：
        gen = chat_stream(msgs, db=db, user_id=uid, model_key="user:5")
        for chunk in gen: ...        # chunk 是增量文本
        mode, full = gen.mode, gen.full_text   # 生成器结束时读结果

    为了让调用方在流式结束后拿到 mode/full，返回一个带属性的生成器对象。
    model_key：会话选定的模型键，与 chat_decide_tools 同源；解析失败落回默认链。
    """
    cfg = resolve_model_config(db, user_id=user_id, model_key=model_key)
    if is_mock_mode(cfg):
        # 不伪造：明确吐出未配置提示，让前端显示错误状态
        gen = _unconfigured_stream(UNCONFIGURED_MSG)
        return gen

    url = build_chat_completions_url(cfg.base_url)
    payload = {
        "model": cfg.model,
        "messages": messages,
        "temperature": cfg.temperature,
        "max_tokens": cfg.max_tokens,
        "stream": True,
    }
    # 本轮显式指定推理等级时随请求下发；不支持的厂商会在 400 降级里去掉它重试
    if reasoning_level:
        payload["reasoning_effort"] = reasoning_level
    headers = _headers(cfg)
    return _real_stream(url, payload, headers, cfg)


class _StreamResult:
    """带结果属性的生成器包装。迭代产出增量文本，结束后可读 mode/full_text。"""

    def __init__(self, chunks, mode: str):
        self._chunks = chunks
        self.mode = mode
        self.full_text = ""
        self.error = ""

    def __iter__(self):
        parts = []
        for piece in self._chunks:
            if isinstance(piece, tuple):  # (ok, text_or_error)
                ok, val = piece
                if not ok:
                    self.error = val
                    break
                parts.append(val)
                yield val
            else:
                parts.append(piece)
                yield piece
        self.full_text = "".join(parts)


def _unconfigured_stream(msg: str) -> _StreamResult:
    def chunks():
        yield (False, msg)  # ok=False → 前端当错误处理，不当真实回答
    return _StreamResult(chunks(), mode="unconfigured")


def _real_stream(url: str, payload: dict, headers: dict, cfg) -> _StreamResult:
    def chunks():
        parts: list[str] = []
        try:
            with make_client(timeout=120) as client:
                ctx = client.stream("POST", url, json=payload, headers=headers)
                resp = ctx.__enter__()
                try:
                    if resp.status_code == 400:
                        # 有的模型不接受 temperature / max_tokens / reasoning_effort：去掉后重发一次
                        resp.read()
                        ctx.__exit__(None, None, None)
                        minimal = {
                            k: v
                            for k, v in payload.items()
                            if k not in ("temperature", "max_tokens", "reasoning_effort")
                        }
                        ctx = client.stream("POST", url, json=minimal, headers=headers)
                        resp = ctx.__enter__()
                    if resp.status_code >= 400:
                        body = resp.read()
                        yield (
                            False,
                            "连接 AI 失败："
                            + explain_status(resp.status_code, body.decode("utf-8", "replace"), url)[1],
                        )
                        return
                    for line in resp.iter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if raw == "[DONE]":
                            break
                        try:
                            obj = json.loads(raw)
                        except ValueError:
                            continue
                        if not isinstance(obj, dict):
                            continue
                        if obj.get("error") and not obj.get("choices"):
                            hint = _upstream_keywords(json.dumps(obj["error"], ensure_ascii=False))
                            yield False, "服务商返回了错误：" + (hint or "请在服务商控制台查看原因")
                            return
                        try:
                            delta = obj["choices"][0]["delta"].get("content") or ""
                        except (KeyError, IndexError, AttributeError, TypeError):
                            continue  # 只有 usage 的收尾帧、没有 delta 的帧都跳过
                        if delta:
                            parts.append(delta)
                            yield delta
                finally:
                    ctx.__exit__(None, None, None)
        except httpx.TimeoutException:
            yield False, "调用 AI 超时（120 秒）：思考型模型出结果慢，请稍后重试"
            return
        except httpx.HTTPError as exc:
            yield False, f"网络请求失败（{type(exc).__name__}）：连不上 {_url_host(url)}，检查接口地址和网络{_proxy_tail()}"
            return
        if not parts:
            yield False, (
                "模型这次没有输出正文：思考型模型可能把输出额度用在了思考上，"
                "把「最大 Token」调大再试"
            )

    return _StreamResult(chunks(), mode="real")

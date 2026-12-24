"""API Key 落库保护。

Key 进库只有两种形态，没有第三种，也没有任何静默回退：
1. Windows DPAPI 密文（``enc:v1:`` 开头）——正式运行时的唯一形态；
2. 「开发模式」显式打开时的明文（KEYSTORE_DEV_PLAINTEXT=1）。

规则：
- 正式运行：DPAPI 加密失败就**拒绝保存**，接口返回可读的错误，明文绝不落库。
- 非 Windows 开发环境：默认同样拒绝保存 Key；只有显式打开开发模式才允许明文入库，
  此时启动日志和界面状态都会标明「本地密钥未加密」。
- 解密失败 / 不认识的 ``enc:`` 版本：一律按「不可用 Key」处理——读出来是空串，
  并带上状态（damaged / unsupported）让界面提示重新输入；密文本身绝不会被当成
  Key 发给上游。

保护边界（如实说明）：DPAPI 绑定当前 Windows 用户。同一个用户身份下运行的其他
程序同样可以调用 DPAPI 解密，所以这层保护解决的是「数据库文件被拷走后密文打不开」，
不是防本机入侵的万能机制。

存储形态：``enc:v1:<base64(DPAPI blob)>``
"""

from __future__ import annotations

import base64
import ctypes
import logging
import sys
from ctypes import wintypes

logger = logging.getLogger("study-planner.keyvault")

PREFIX = "enc:v1:"          # 当前密文版本
ANY_PREFIX = "enc:"         # 任何版本的密文都以它开头：见到就绝不当明文用
_ENTROPY = b"StudyLeaf:model-key:v1"   # 附加熵：别的程序即使会调 DPAPI 也拼不出这把锁
_CRYPTPROTECT_UI_FORBIDDEN = 0x1       # 失败时绝不弹系统对话框

# Key 状态（对外接口里的 key_state / api_key.state）
STATE_EMPTY = "empty"            # 没填
STATE_OK = "ok"                  # 已加密且能正常解密
STATE_PLAINTEXT = "plaintext"    # 明文（仅开发模式，或尚未升级的历史数据）
STATE_DAMAGED = "damaged"        # 密文解不开（换了 Windows 账户 / 数据被改动）
STATE_UNSUPPORTED = "unsupported"  # enc: 开头但不是认识的版本

# 开发模式开关：默认关闭。启动时由 main.py 按 settings.keystore_dev_plaintext 设置。
_dev_plaintext = False


class KeyProtectError(RuntimeError):
    """Key 加密不可用：拒绝保存。message 与 category 都不含任何 Key 内容。"""

    def __init__(self, message: str = "系统密钥加密不可用，API Key 没有保存", category: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.category = category


def set_dev_plaintext(enabled: bool) -> None:
    """只在启动时调用一次（测试里也会用），决定本进程是否允许明文入库。"""
    global _dev_plaintext
    _dev_plaintext = bool(enabled)


def find_key_error(exc: BaseException | None) -> KeyProtectError | None:
    """从一次失败的提交里找出 KeyProtectError（SQLAlchemy 会把它包在 StatementError 里）。

    沿 orig / __cause__ / __context__ 向里找；找不到返回 None，调用方按普通数据库错误处理。
    """
    seen: set[int] = set()
    cur = exc
    while cur is not None and id(cur) not in seen:
        if isinstance(cur, KeyProtectError):
            return cur
        seen.add(id(cur))
        cur = getattr(cur, "orig", None) or cur.__cause__ or cur.__context__
    return None


def dev_plaintext_enabled() -> bool:
    return _dev_plaintext


def keystore_mode() -> dict:
    """给启动日志和界面状态用的安全摘要，不含任何 Key。"""
    if _dev_plaintext:
        return {"mode": "plaintext-dev", "encrypted": False,
                "label": "本地密钥未加密（开发模式）"}
    return {"mode": "dpapi", "encrypted": True,
            "label": "系统加密（Windows DPAPI）"}


# ---------------------------------------------------------------- DPAPI 调用

class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, *, protect: bool) -> bytes:
    """调用 crypt32 的 CryptProtectData / CryptUnprotectData，带应用级附加熵 _ENTROPY。

    这段调用方式（结构体布局、参数表、附加熵）是库里已有密文的既定格式：
    改动任何一处，旧密文就解不开。改动前必须跑 selftest_step16 的「与既有密文互通」检查。
    不可用或失败一律抛 OSError，由上层决定怎么处理。
    """
    if sys.platform != "win32":
        raise OSError("DPAPI 仅 Windows 可用")

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    def blob(raw: bytes) -> tuple[_Blob, ctypes.Array]:
        buf = ctypes.create_string_buffer(raw, len(raw))
        return _Blob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    in_blob, in_buf = blob(data)
    ent_blob, ent_buf = blob(_ENTROPY)
    out_blob = _Blob()

    if protect:
        fn = crypt32.CryptProtectData
        fn.argtypes = [
            ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob),
            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob),
        ]
    else:
        fn = crypt32.CryptUnprotectData
        fn.argtypes = [
            ctypes.POINTER(_Blob), ctypes.POINTER(ctypes.c_wchar_p), ctypes.POINTER(_Blob),
            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob),
        ]
    fn.restype = wintypes.BOOL

    if not fn(
        ctypes.byref(in_blob), None, ctypes.byref(ent_blob), None, None,
        _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
    ):
        raise ctypes.WinError(ctypes.get_last_error())

    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)
        del in_buf, ent_buf


# ---------------------------------------------------------------- 读写入口

def is_protected(stored: str | None) -> bool:
    """库里这个值是不是密文（任何版本）。"""
    return bool(stored) and str(stored).startswith(ANY_PREFIX)


def protect(plain: str) -> str:
    """明文 → 可入库的值。

    - 开发模式：原样返回（调用方负责在日志和界面标明「本地密钥未加密」）。
    - 否则：DPAPI 加密；失败抛 KeyProtectError，**绝不返回明文**。
    """
    text = (plain or "").strip()
    if not text:
        return text
    if _dev_plaintext:
        return text
    try:
        blob = _dpapi(text.encode("utf-8"), protect=True)
    except OSError as exc:
        category = type(exc).__name__
        logger.error("API Key 加密失败（%s），拒绝保存", category)
        raise KeyProtectError(
            "系统密钥加密不可用，API Key 没有保存。请确认是用当前 Windows 账户正常启动软件后重试。",
            category=category,
        ) from None
    return PREFIX + base64.b64encode(blob).decode("ascii")


def inspect(stored: str | None) -> tuple[str, str]:
    """库里的值 → (可用明文, 状态)。

    绝不把密文当 Key：damaged / unsupported / empty 一律返回空串。
    """
    if stored is None:
        return "", STATE_EMPTY
    text = str(stored)
    if text == "":
        return "", STATE_EMPTY
    if not text.startswith(ANY_PREFIX):
        # 明文：开发模式写入的，或还没被启动迁移升级的历史数据
        return text, STATE_PLAINTEXT
    if not text.startswith(PREFIX):
        return "", STATE_UNSUPPORTED
    try:
        blob = base64.b64decode(text[len(PREFIX):], validate=True)
        plain = _dpapi(blob, protect=False).decode("utf-8")
    except (OSError, ValueError, UnicodeDecodeError):
        return "", STATE_DAMAGED
    if not plain:
        return "", STATE_DAMAGED
    return plain, STATE_OK


def key_state(stored: str | None) -> str:
    """只看状态，不带出明文。"""
    return inspect(stored)[1]


def unprotect(stored: str | None) -> str:
    """库里的值 → 明文；解不开返回空串（调用方按「未配置 Key」处理，不会拿去发请求）。"""
    plain, state = inspect(stored)
    if state in (STATE_DAMAGED, STATE_UNSUPPORTED):
        logger.warning(
            "API Key 不可用（%s），该配置需要重新输入 Key；密文不会发给任何接口", state
        )
        return ""
    return plain


# ---------------------------------------------------------------- SQLAlchemy 列类型

from sqlalchemy import Text, TypeDecorator  # noqa: E402


class ProtectedText(TypeDecorator):
    """text 列：写入前加密，读出时解密。

    绑定参数时加密失败会抛 KeyProtectError（SQLAlchemy 会包成 StatementError，
    engine 已开 hide_parameters，异常文本里不会带出明文），由接口层回滚并给出提示。
    """

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return protect(str(value))

    def process_result_value(self, value, dialect):
        return unprotect(value)

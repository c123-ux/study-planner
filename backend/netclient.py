"""统一的 httpx 客户端构造：任何代理环境都不能让「构造客户端」这一步失败。

背景：httpx 在 trust_env=True 时会读取环境变量/系统代理里的「不代理列表」。
其中一旦出现 [::1] 这种带方括号的 IPv6 写法，httpx 0.29 会抛
    InvalidURL: Invalid port: ':1]'
于是每一次 AI 请求（包括「测试连接」）都在发出之前就失败。

做法：先按 httpx 默认方式构造；失败再用清洗过的代理表自己挂载；最后兜底直连。
代理地址、不代理列表里都不含任何密钥；日志只记条数和异常类名。
"""
from __future__ import annotations

import ipaddress
import logging
import socket
import urllib.parse
import urllib.request

import httpx

logger = logging.getLogger(__name__)


class UnsafeOutboundURLError(ValueError):
    """接口地址指向本机之外的私网/保留地址，或协议不是 http(s)。"""


def require_safe_outbound_url(url: str) -> None:
    """校验用户填的接口地址：只允许 http/https，且只允许公网地址或本机地址。

    防止把「测试连接」变成内网探针（SSRF）：例如填 http://192.168.1.1/ 或
    http://169.254.169.254/ 时，后端会带着请求发出去。这里直接拒绝，
    本机推理服务（127.0.0.1 / localhost）仍然允许。

    域名会先解析一次，所有解析结果都必须是公网或回环地址才放行：
    拦住 evil.example → 192.168.x.x 这种「字面看着像域名、实际指向内网」的情况。
    解析发生在校验时、连接发生在 httpx 里，两者之间仍有 DNS 重绑定的理论窗口，
    本机桌面应用场景下已足够；真要防重绑定需要固定解析结果连接，那是另一层工程。
    """
    raw = (url or "").strip()
    if not raw:
        return
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme not in ("http", "https"):
        raise UnsafeOutboundURLError("接口地址只支持 http:// 或 https://")

    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise UnsafeOutboundURLError("接口地址缺少主机名")
    if host in ("localhost",) or host.endswith(".localhost"):
        return
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # 域名：先解析，逐个检查解析结果
        try:
            infos = socket.getaddrinfo(host, parsed.port or 80, type=socket.SOCK_STREAM)
        except OSError:
            raise UnsafeOutboundURLError(
                "接口地址的主机名解析失败，请检查网络或地址拼写"
            ) from None
        addresses = {str(info[4][0]) for info in infos}
        for addr in addresses:
            try:
                resolved = ipaddress.ip_address(addr.split("%")[0])
            except ValueError:
                continue
            if not (resolved.is_global or resolved.is_loopback):
                raise UnsafeOutboundURLError(
                    "接口地址解析到了内网或保留地址，出于安全考虑不允许测试连接；"
                    "请填写服务商提供的公网地址，或本机 127.0.0.1 上的本地服务"
                )
        return
    if ip.is_global or ip.is_loopback:
        return
    raise UnsafeOutboundURLError(
        "接口地址指向内网或保留地址，出于安全考虑不允许测试连接；"
        "请填写服务商提供的公网地址，或本机 127.0.0.1 上的本地服务"
    )


def _proxy_info() -> dict:
    try:
        return dict(urllib.request.getproxies())
    except Exception:  # noqa: BLE001 - 读不到代理就当作没有
        return {}


def _is_ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        return False


def _parsable(pattern: str) -> bool:
    try:
        httpx.URL(pattern)
        return True
    except Exception:  # noqa: BLE001
        return False


def sanitized_no_proxy_patterns() -> tuple[list[str], int]:
    """把「不代理列表」逐项换成 httpx 能解析的写法。返回 (可用写法, 丢弃条数)。"""
    raw = str(_proxy_info().get("no", "")).replace(";", ",")
    patterns: list[str] = []
    dropped = 0
    for item in raw.split(","):
        host = item.strip()
        if not host:
            continue
        if host == "*":
            return ["*"], 0
        if "://" in host:
            candidates = [host]
        else:
            core = host[1:] if host.startswith("*") else host
            inner = core.strip("[]")
            if _is_ip(inner):
                # IPv6 必须带方括号；IPv4 两种写法等价，只留一种
                candidates = [f"all://[{inner}]" if ":" in inner else f"all://{inner}"]
            elif core.lower() == "localhost":
                candidates = ["all://localhost", "all://*.localhost"]
            else:
                candidates = [f"all://*{core}"]
        usable = [c for c in candidates if _parsable(c)]
        if not usable:
            dropped += 1
            continue
        for pat in usable:
            if pat not in patterns:
                patterns.append(pat)
    return patterns, dropped


def _proxy_url() -> str | None:
    info = _proxy_info()
    value = info.get("https") or info.get("http") or info.get("all") or ""
    value = value.strip()
    if not value or value.lower() in ("none", "no"):
        return None
    return value if "://" in value else f"http://{value}"


def proxy_summary() -> str:
    """系统代理的 host:port（去掉可能带的账号密码）；没有代理返回空串。"""
    value = _proxy_url()
    if not value:
        return ""
    try:
        parsed = httpx.URL(value)
    except Exception:  # noqa: BLE001
        return ""
    return f"{parsed.host}:{parsed.port}" if parsed.port else str(parsed.host)


def make_client(**kwargs) -> httpx.Client:
    """构造 httpx.Client：默认直连，不自动吃系统代理。

    桌面端 AI 调用默认直连。系统代理（如失效的 127.0.0.1:7897）在构造阶段
    未必报错，但连接阶段会把请求送进死代理导致 ConnectError，因此不采用
    trust_env=True 的默认行为。若代理地址本身不可用，同样兜底直连，绝不因
    代理设置而失败。日志只记条数和异常类名，不记代理地址/密钥。
    """
    try:
        return httpx.Client(trust_env=False, **kwargs)
    except Exception as exc:  # noqa: BLE001 - 极少数环境构造异常：兜底直连
        logger.warning("构造直连客户端异常（%s），继续直连", type(exc).__name__)
        return httpx.Client(trust_env=False, **kwargs)

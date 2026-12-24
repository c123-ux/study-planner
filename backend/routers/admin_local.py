"""本机模型服务扫描与引擎启动（从 admin.py 拆出）。

只读 127.0.0.1 的监听端口，识别其中的推理服务；启动引擎只拉起本机已安装的
Ollama 进程。不访问外网、不读任何凭证。

路由前缀仍挂在 /api/admin 下，由 admin.py include 进来。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import models
from deps import require_admin

router = APIRouter(prefix="/api/admin", tags=["9-管理配置"])


class StartEngineIn(BaseModel):
    engine: str          # ollama
    model_id: str = ""   # 可选：启动后要选中的模型（Ollama 模型名）

_SCAN_PATHS: list[tuple[str, str]] = [
    ("/v1/models", "openai"),      # OpenAI 兼容（LM Studio / vLLM / llama.cpp / 自建网关）
    ("/api/tags", "ollama"),       # Ollama 原生
    ("/api/v0/models", "openai"),  # LM Studio 新版原生接口
    ("/api/v1/models", "openai"),  # 部分自建服务的挂载前缀
    ("/models", "openai"),
]

# 本项目自己占用的端口，扫描时跳过，免得把自己的后端/桌面壳当成模型服务
_SELF_PORTS = {8000, 8756}

# 端口 -> 常见软件名，只为了让结果显示得好看一点，认不出来就用「本地模型服务 :端口」
_KNOWN_PORT_NAMES = {
    11434: "Ollama",
    1234: "LM Studio",
    1235: "LM Studio",
    8080: "llama.cpp / vLLM / Open WebUI",
    8081: "LocalAI",
    1337: "Jan / GPT4All",
    4891: "GPT4All",
    9997: "llama.cpp",
    5000: "Text-Generation-WebUI",
    5001: "Text-Generation-WebUI",
    8001: "vLLM",
    7860: "Open WebUI / Gradio",
    3000: "Open WebUI",
    11435: "Ollama",
}

# 一个服务最多回传多少个模型（有的网关能列出几百上千个，全传给前端会卡）
_MAX_MODELS_PER_SERVICE = 2000

# 进程名里出现这些字样，说明模型权重在本机跑（真正的本地部署）
_LOCAL_DEPLOY_PROCS = (
    "ollama", "llama", "llama.cpp", "llama-cpp", "llamafile",
    "lm studio", "lmstudio", "vllm", "localai",
    "jan", "gpt4all", "text-generation", "textgen",
    "koboldcpp", "kobold", "tabby", "mlc-llm", "mlc",
    "tensorrt", "triton", "open webui", "webui",
)
# 进程名里出现这些字样，说明是转发到云端的本机代理/网关（不是本地部署）
_PROXY_PROCS = (
    "magpie", "workbuddy", "claude code", "codex", "copilot",
    "cursor", "trae", "opencode", "kilo", "devin", "aider",
    "cline", "roo code",
)

# 常见本地推理引擎：检测「已安装但没启动」，给用户明确提示（只读注册表卸载项）
_INSTALLED_ENGINE_KEYS = (
    ("ollama", "Ollama", "启动后监听 11434，可运行本地模型"),
    ("lm studio", "LM Studio", "开启本地服务器后监听 1234"),
    ("llama", "llama.cpp", "以 server 模式启动后监听 8080/9997"),
    ("gpt4all", "GPT4All", "本地聊天客户端"),
    ("jan", "Jan", "本地 AI 客户端"),
    ("vllm", "vLLM", "以 serve 启动后监听 8000/8001"),
    ("localai", "LocalAI", "启动后监听 8081"),
    ("text-generation", "Text Generation WebUI", "启动后监听 5000"),
    ("kobold", "KoboldCpp", "本地推理服务"),
    ("open webui", "Open WebUI", "启动后监听 3000/7860"),
)


def _classify_service(port: int, proc: str) -> tuple[str, str]:
    """把扫到的服务分成三类：本地部署 / 本机代理 / 其他本机服务。

    返回 (kind, kind_label)。本地部署＝模型权重在本机跑；本机代理＝进程在本机，
    但模型其实在云端（比如 WorkBuddy 的 magpie 网关）。
    """
    if port in _KNOWN_PORT_NAMES:
        return "local", "本地部署"
    low = (proc or "").lower()
    if any(k in low for k in _LOCAL_DEPLOY_PROCS):
        return "local", "本地部署"
    if any(k in low for k in _PROXY_PROCS):
        return "proxy", "本机代理（转发云端）"
    return "other", "其他本机服务"


def _installed_engines() -> list[dict]:
    """只读注册表，列出「已安装」的本地推理引擎（含是否正在监听）。

    不读任何凭证、不启动进程、不改系统。目的是告诉用户：本机装了 Ollama 之类，
    但服务没启动时扫描不到模型——给出明确提示，而不是让用户以为扫描坏了。
    """
    import subprocess

    found: dict[str, dict] = {}
    try:
        out = subprocess.run(
            ["reg", "query", r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
             "/s"],
            capture_output=True, text=True, timeout=15,
            encoding="utf-8", errors="ignore",
        ).stdout
    except Exception:  # noqa: BLE001
        out = ""
    try:
        out += subprocess.run(
            ["reg", "query", r"HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
             "/s"],
            capture_output=True, text=True, timeout=15,
            encoding="utf-8", errors="ignore",
        ).stdout
    except Exception:  # noqa: BLE001
        pass
    blob = out.lower()
    # 注册表之外再兜底：便携版/绿色版不写注册表，只查注册表会漏报，
    # 用户明明装了 Ollama 却看不到「一键启动」。目录、缓存、PATH 任一命中就算装了。
    home = os.path.expanduser("~")
    localapp = os.environ.get("LOCALAPPDATA", "")
    path_hints = {
        "ollama": [
            os.path.join(home, ".ollama"),
            os.path.join(localapp, "Programs", "Ollama"),
            shutil.which("ollama") or "",
            shutil.which("ollama.exe") or "",
        ],
        "lm studio": [
            os.path.join(home, ".lmstudio"),
            os.path.join(localapp, "LM-Studio"),
        ],
    }
    for key, paths in path_hints.items():
        if any(p and os.path.exists(p) for p in paths):
            blob += f" {key}"
    for key, label, hint in _INSTALLED_ENGINE_KEYS:
        if key in blob:
            found[label] = {"name": label, "hint": hint}
    return list(found.values())


# 返回体里出现这些字样，说明这个服务在，只是要 API Key
_KEY_ERROR_HINTS = (
    "invalid_api_key",
    "authentication_error",
    "invalid api key",
    "missing or invalid api key",
    "api key",
)


def _as_int(value: object) -> int:
    """把可能是字符串/浮点的数字字段转成正整数，转不了就是 0。"""
    try:
        n = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
    return n if n > 0 else 0


def _listening_ports() -> dict[int, int]:
    """列出本机正在监听的 TCP 端口（只保留本地可连的地址，1024 以上）。

    返回 {端口: 占用它的进程 PID}，认不出 PID 就是 0。
    """
    import re
    import subprocess

    try:
        out = subprocess.run(
            ["netstat", "-ano", "-p", "TCP"],
            capture_output=True,
            text=True,
            timeout=20,
            encoding="utf-8",
            errors="ignore",
        ).stdout
    except Exception:  # noqa: BLE001
        return {}
    ports: dict[int, int] = {}
    for line in out.splitlines():
        if "LISTENING" not in line.upper():
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        local = parts[1]
        if not (local.startswith("127.") or local.startswith("0.0.0.0")
                or local.startswith("[::]") or local.startswith("[::1]")):
            continue
        m = re.search(r":(\d+)$", local)
        if not m:
            continue
        port = int(m.group(1))
        if not (1024 <= port <= 65535):
            continue
        pid = 0
        if parts[-1].isdigit():
            pid = int(parts[-1])
        ports.setdefault(port, pid)
    return ports


def _process_name(pid: int) -> str:
    """把 PID 换成进程名（magpie.exe 之类），查不到就返回空串。"""
    if pid <= 0:
        return ""
    import subprocess

    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=10,
            encoding="utf-8",
            errors="ignore",
        ).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""
    if not out or out.lower().startswith("info:"):
        return ""
    first = out.splitlines()[0]
    cells = [c.strip().strip('"') for c in first.split('","')]
    return cells[0] if cells else ""


# owned_by / vendor 原始标识 -> 友好厂商名（仿 DSH「模型名 · 厂商」）
_VENDOR_LABELS = {
    "openrouter": "OpenRouter",
    "opencode-zen": "OpenCode Zen",
    "opencode-zen-free": "OpenCode Zen Free",
    "scnet": "SCNet",
    "scnet-plugin": "SCNet Plugin",
    "kilo": "Kilo Code",
    "nvidia": "NVIDIA",
    "ollama-cloud": "Ollama Cloud",
    "ollama": "Ollama",
    "cherryin": "腾讯云",
    "copilot": "GitHub Copilot",
    "devin": "Devin",
    "workbuddy": "WorkBuddy",
    "workbuddy-ai": "WorkBuddy AI",
    "trae-cn": "Trae CN",
    "trae-global": "Trae Global",
    "doubao": "豆包",
    "doubao-work": "豆包",
    "qwenwork": "通义千问",
    "grok": "xAI Grok",
    "mistral": "Mistral",
    "gemini-web": "Google Gemini",
    "minimax-code": "MiniMax",
    "meoo": "Meoo",
    "deepseek": "DeepSeek",
    "zhipu": "智谱",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "kimi": "Kimi",
    "glm": "智谱",
    "local": "本地部署",
}


def _pretty_vendor(raw: object) -> str:
    """把厂商原始标识美化成可读名；没见过的按连字符分词首字母大写。"""
    text = str(raw or "").strip()
    if not text:
        return ""
    if text in _VENDOR_LABELS:
        return _VENDOR_LABELS[text]
    low = text.lower()
    if low in _VENDOR_LABELS:
        return _VENDOR_LABELS[low]
    # 纯数字/乱码标识（如 77625、ai）原样保留，避免乱翻译
    parts = [p for p in text.replace("_", "-").split("-") if p]
    if len(parts) == 1 and not parts[0].isalpha():
        return text
    return " ".join(p[:1].upper() + p[1:] for p in parts)


def _parse_local_models(payload: object, style: str) -> list[dict]:
    """把各种服务的返回体统一成 [{id, display, vendor, context_length, max_output}]。

    OpenAI 兼容：{"data": [{"id": "...", "owned_by": "opencode-zen", ...}]}
    Ollama：{"models": [{"name": "...", "details": {"context_length": ...}}]}
    """
    rows: list[dict] = []
    if not isinstance(payload, dict):
        return rows
    items = payload.get("models") if style == "ollama" else payload.get("data")
    if items is None:
        items = payload.get("models")
    for item in items or []:
        if isinstance(item, str):
            rows.append({"id": item, "display": "", "vendor": "",
                         "context_length": 0, "max_output": 0})
            continue
        if not isinstance(item, dict):
            continue
        name = item.get("id") or item.get("name") or item.get("model")
        if not name:
            continue
        details = item.get("details") if isinstance(item.get("details"), dict) else {}
        ctx = (item.get("context_length") or item.get("context_window")
               or item.get("max_input_tokens") or item.get("max_model_len")
               or details.get("context_length") or 0)
        out_tokens = (item.get("max_output_tokens")
                      or item.get("max_completion_tokens") or 0)
        # 厂商：优先 owned_by / vendor / details.vendor / provider
        vendor_raw = (item.get("owned_by") or item.get("vendor")
                      or details.get("vendor") or item.get("provider") or "")
        rows.append({
            "id": str(name),
            "display": str(item.get("display_name") or item.get("magpie_label") or ""),
            "vendor": _pretty_vendor(vendor_raw),
            "context_length": _as_int(ctx),
            "max_output": _as_int(out_tokens),
        })
    # 去重且保持顺序
    seen: set[str] = set()
    uniq: list[dict] = []
    for row in rows:
        if row["id"] in seen:
            continue
        seen.add(row["id"])
        uniq.append(row)
    return uniq


def _probe_port(client: httpx.Client, port: int) -> dict | None:
    """探测一个端口上有没有模型列表接口。

    返回 None 表示这个端口不是模型服务（连不上 / 不是 HTTP / 没有模型列表）。
    """
    base = f"http://127.0.0.1:{port}"
    needs_key = False
    for path, style in _SCAN_PATHS:
        try:
            resp = client.get(base + path)
        except Exception:  # noqa: BLE001
            # 连不上、超时或协议不对：这个端口压根不是 HTTP JSON 服务，换端口
            return None
        if resp.status_code in (401, 403):
            body = resp.text[:400].lower()
            if any(hint in body for hint in _KEY_ERROR_HINTS):
                needs_key = True
            continue
        if resp.status_code >= 400:
            continue
        try:
            payload = resp.json()  # 注意：必须完整读取，不能截断响应体
        except Exception:  # noqa: BLE001
            continue
        rows = _parse_local_models(payload, style)
        if not rows:
            continue
        return {
            "port": port,
            "source": _KNOWN_PORT_NAMES.get(port, f"本地模型服务 :{port}"),
            "style": style,
            # OpenAI 兼容的服务，配置时用带 /v1 的地址
            "base_url": base + "/v1" if style == "openai" else base,
            "provider": "自定义模型",
            "total": len(rows),
            "models": rows[:_MAX_MODELS_PER_SERVICE],
            "needs_key": False,
        }
    if needs_key:
        return {
            "port": port,
            "source": _KNOWN_PORT_NAMES.get(port, f"本地服务 :{port}"),
            "style": "",
            "base_url": base + "/v1",
            "provider": "自定义模型",
            "total": 0,
            "models": [],
            "needs_key": True,
        }
    return None


# ---------------------------------------------------------------------------
# 磁盘模型文件扫描 + 一键启动引擎
# 覆盖渠道：HuggingFace 缓存、ModelScope（魔塔）缓存、Ollama 模型库、
#           散落的 .gguf / .safetensors 权重文件。只读扫描，不改任何文件。
# ---------------------------------------------------------------------------

# 真正的模型权重后缀（只有这些才算「能跑的模型」，config.json 之类不算）
_WEIGHT_EXTS = (".gguf", ".safetensors", ".bin", ".pt", ".pth", ".onnx")
# 权重文件大小下限：小于 1MB 的基本是占位/残留，不算真模型
_MIN_WEIGHT_BYTES = 1024 * 1024


def _dir_size_fast(path: str, cap: int = 4) -> int:
    """快速估算目录里权重文件的总大小（只看顶层权重文件，避免深度遍历拖慢）。"""
    total = 0
    try:
        with os.scandir(path) as it:
            for e in it:
                if e.is_file() and e.name.lower().endswith(_WEIGHT_EXTS):
                    try:
                        total += e.stat().st_size
                    except OSError:
                        pass
    except OSError:
        pass
    return total


def _find_weights(path: str, max_depth: int = 2) -> list[tuple[str, int]]:
    """在目录里找权重文件（限深度，返回 [(绝对路径, 字节数)]）。"""
    out: list[tuple[str, int]] = []
    root = path.rstrip("\\/")

    def walk(cur: str, depth: int) -> None:
        if depth > max_depth or len(out) >= 200:
            return
        try:
            with os.scandir(cur) as it:
                entries = list(it)
        except OSError:
            return
        for e in entries:
            try:
                if e.is_file():
                    if e.name.lower().endswith(_WEIGHT_EXTS):
                        sz = e.stat().st_size
                        if sz >= _MIN_WEIGHT_BYTES:
                            out.append((e.path, sz))
                elif e.is_dir() and not e.name.startswith("."):
                    walk(e.path, depth + 1)
            except OSError:
                continue

    walk(root, 0)
    return out


def _scan_hf_cache() -> list[dict]:
    """扫 HuggingFace 缓存：models--<org>--<name>/snapshots/<sha>/ 下的权重。"""
    roots = []
    for env_name in ("HF_HOME", "HUGGINGFACE_HUB_CACHE"):
        v = os.environ.get(env_name, "")
        if v:
            roots.append(os.path.join(v, "hub") if env_name == "HF_HOME" else v)
    home = os.path.expanduser("~")
    roots.append(os.path.join(home, ".cache", "huggingface", "hub"))
    roots.append("D:/dev-cache/huggingface/hub")
    roots.append("E:/dev-cache/huggingface/hub")

    result: list[dict] = []
    seen: set[str] = set()
    for root in roots:
        if not os.path.isdir(root):
            continue
        try:
            entries = list(os.scandir(root))
        except OSError:
            continue
        for e in entries:
            if not e.is_dir() or not e.name.startswith("models--"):
                continue
            model_id = e.name[len("models--"):].replace("--", "/")
            if model_id in seen:
                continue
            weights = _find_weights(e.path, max_depth=3)
            # 没有真权重（只有 config/图片）的就算残留，标注出来但不列为可用
            size = sum(sz for _, sz in weights)
            seen.add(model_id)
            result.append({
                "id": model_id,
                "channel": "HuggingFace",
                "path": e.path,
                "size_bytes": size,
                "files": len(weights),
                "usable": bool(weights),
                "engine": "llama.cpp / vLLM / Transformers",
            })
    return result


def _scan_modelscope_cache() -> list[dict]:
    """扫魔塔 ModelScope 缓存：<org>/<name>/ 下的权重。"""
    roots = []
    for env_name in ("MODELSCOPE_CACHE", "MODELSCOPE_HOME"):
        v = os.environ.get(env_name, "")
        if v:
            roots.append(os.path.join(v, "models") if env_name == "MODELSCOPE_CACHE" else v)
    home = os.path.expanduser("~")
    roots.append(os.path.join(home, ".cache", "modelscope", "hub", "models"))
    roots.append(os.path.join(home, ".modelscope", "hub", "models"))
    roots.append("D:/dev-cache/modelscope/hub/models")
    roots.append("E:/dev-cache/modelscope/hub/models")

    result: list[dict] = []
    seen: set[str] = set()
    for root in roots:
        if not os.path.isdir(root):
            continue
        # 两级：org/name
        try:
            orgs = list(os.scandir(root))
        except OSError:
            continue
        for org in orgs:
            if not org.is_dir() or org.name.startswith("."):
                continue
            try:
                names = list(os.scandir(org.path))
            except OSError:
                continue
            for name_dir in names:
                if not name_dir.is_dir() or name_dir.name.startswith("."):
                    continue
                model_id = f"{org.name}/{name_dir.name}"
                if model_id in seen:
                    continue
                weights = _find_weights(name_dir.path, max_depth=2)
                size = sum(sz for _, sz in weights)
                seen.add(model_id)
                result.append({
                    "id": model_id,
                    "channel": "ModelScope（魔塔）",
                    "path": name_dir.path,
                    "size_bytes": size,
                    "files": len(weights),
                    "usable": bool(weights),
                    "engine": "llama.cpp / vLLM / Transformers",
                })
    return result


def _scan_ollama_library() -> list[dict]:
    """扫 Ollama 本地模型库：读 manifests 得到已 pull 的模型名与大小。"""
    roots = []
    v = os.environ.get("OLLAMA_MODELS", "")
    if v:
        roots.append(v)
    home = os.path.expanduser("~")
    roots.append(os.path.join(home, ".ollama", "models"))
    roots.append("E:/dev-cache/ollama/models")

    result: list[dict] = []
    seen: set[str] = set()
    for root in roots:
        manifest_root = os.path.join(root, "manifests")
        if not os.path.isdir(manifest_root):
            continue
        for cur, _dirs, files in os.walk(manifest_root):
            for f in files:
                fp = os.path.join(cur, f)
                try:
                    with open(fp, "r", encoding="utf-8", errors="ignore") as fh:
                        manifest = json.load(fh)
                except (OSError, ValueError):
                    continue
                rel = os.path.relpath(fp, manifest_root).replace("\\", "/")
                model_id = rel.rsplit("/", 1)[0] + ":" + f if "/" in rel else f
                if model_id in seen:
                    continue
                seen.add(model_id)
                size = sum(int(l.get("size", 0)) for l in manifest.get("layers", [])
                           if isinstance(l, dict))
                result.append({
                    "id": model_id,
                    "channel": "Ollama",
                    "path": root,
                    "size_bytes": size,
                    "files": len(manifest.get("layers", [])),
                    "usable": size > 0,
                    "engine": "Ollama",
                })
    return result


def _scan_loose_weights() -> list[dict]:
    """扫常见目录下的散落 .gguf / .safetensors 权重文件。"""
    home = os.path.expanduser("~")
    roots = [
        os.path.join(home, "Downloads"),
        os.path.join(home, "Desktop"),
        "D:/models", "D:/模型", "D:/AI大模型", "D:/dev-cache",
        "E:/models", "E:/模型", "E:/dev-cache",
    ]
    result: list[dict] = []
    seen: set[str] = set()
    for root in roots:
        if not os.path.isdir(root):
            continue
        for fp, sz in _find_weights(root, max_depth=2):
            key = fp.lower()
            if key in seen:
                continue
            seen.add(key)
            result.append({
                "id": os.path.basename(fp),
                "channel": "本地权重文件",
                "path": fp,
                "size_bytes": sz,
                "files": 1,
                "usable": True,
                "engine": "llama.cpp / LM Studio",
            })
    return result


class StartEngineIn(BaseModel):
    engine: str          # ollama
    model_id: str = ""   # 可选：启动后要选中的模型（Ollama 模型名）


@router.get("/ai-models/disk-models", summary="扫描磁盘上所有渠道的本地模型文件")
def scan_disk_models(
    _admin: models.User = Depends(require_admin),
):
    """只读扫描 HuggingFace / 魔塔 / Ollama / 散落权重文件，列出本机已下载的模型。"""
    groups = [
        ("Ollama 模型库", _scan_ollama_library()),
        ("HuggingFace 缓存", _scan_hf_cache()),
        ("ModelScope（魔塔）缓存", _scan_modelscope_cache()),
        ("散落权重文件", _scan_loose_weights()),
    ]
    usable = sum(1 for _, items in groups for m in items if m["usable"])
    total = sum(len(items) for _, items in groups)
    return {
        "groups": [{"channel": ch, "models": items} for ch, items in groups],
        "total": total,
        "usable": usable,
        "message": (
            f"扫描了 Ollama / HuggingFace / 魔塔 / 散落权重文件，"
            f"共找到 {total} 条模型记录，其中 {usable} 条有可用权重文件。"
        ),
    }


def _ollama_exe() -> str:
    """找 ollama.exe：先 PATH，再常见安装目录。"""
    p = shutil.which("ollama.exe") or shutil.which("ollama")
    if p:
        return p
    for c in (r"D:/AI大模型/Ollama/ollama.exe",
              r"C:/Program Files/Ollama/ollama.exe",
              os.path.expanduser("~/.local/bin/ollama.exe")):
        if os.path.isfile(c):
            return c
    return ""


def _port_open(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


@router.post("/ai-models/start-engine", summary="一键启动本地推理引擎")
def start_engine(
    body: StartEngineIn,
    _admin: models.User = Depends(require_admin),
):
    """启动本机已安装的推理引擎（当前支持 Ollama），返回可配置的地址与模型列表。"""
    engine = (body.engine or "").strip().lower()
    if engine != "ollama":
        raise HTTPException(status_code=400, detail="当前一键启动仅支持 Ollama；其它引擎请手动启动后点「扫描本机模型」")

    exe = _ollama_exe()
    if not exe:
        raise HTTPException(status_code=404, detail="没找到 ollama.exe，请先安装 Ollama")

    # 已经跑着就直接列模型，不重复启动
    if not _port_open(11434):
        try:
            subprocess.Popen([exe, "serve"], close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL,
                             creationflags=0x00000008)  # DETACHED_PROCESS
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"启动 Ollama 失败：{exc}")
        for _ in range(40):
            if _port_open(11434):
                break
            time.sleep(0.5)
    if not _port_open(11434):
        raise HTTPException(status_code=500, detail="Ollama 已启动命令但 11434 端口迟迟未就绪，请稍后重试")

    models_list: list[dict] = []
    try:
        r = httpx.get("http://127.0.0.1:11434/api/tags", timeout=8.0, trust_env=False)
        if r.status_code == 200:
            models_list = _parse_local_models(r.json(), "ollama")
    except Exception:  # noqa: BLE001
        pass

    selected = next((m for m in models_list if m["id"] == body.model_id), None)
    return {
        "ok": True,
        "engine": "Ollama",
        "base_url": "http://127.0.0.1:11434",
        "provider": "Ollama",
        "models": models_list,
        "selected": selected,
        "message": (
            f"Ollama 已就绪，本机有 {len(models_list)} 个模型。"
            if models_list else
            "Ollama 已启动，但本机模型库是空的。请先执行 ollama pull <模型名> 下载模型。"
        ),
    }


@router.get("/ai-models/local-scan", summary="扫描本机已部署的模型")
def scan_local_models(
    _admin: models.User = Depends(require_admin),
):
    """枚举本机所有正在监听的端口，找出其中提供模型列表的推理服务。

    只访问 127.0.0.1，不发到外网；单个端口探测失败只跳过，不报错。
    """
    port_pids = _listening_ports()
    ports = sorted(p for p in port_pids if p not in _SELF_PORTS)
    results: list[dict] = []
    if ports:
        timeout = httpx.Timeout(connect=1.0, read=6.0, write=1.0, pool=1.0)
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            with ThreadPoolExecutor(max_workers=24) as pool:
                results = [r for r in pool.map(lambda p: _probe_port(client, p), ports)
                           if r is not None]

    # 端口认不出软件名时，补上占用它的进程名，并标注它是本地部署还是本机代理
    for row in results:
        proc = ("" if row["port"] in _KNOWN_PORT_NAMES
                else _process_name(port_pids.get(row["port"], 0)))
        kind, kind_label = _classify_service(row["port"], proc)
        row["kind"] = kind
        row["kind_label"] = kind_label
        if proc:
            row["source"] = f"{row['source']}（{proc}）"
        row["pid"] = port_pids.get(row["port"], 0)

    found = sorted([r for r in results if not r["needs_key"]],
                   key=lambda r: (-r["total"], r["port"]))
    locked = sorted([r for r in results if r["needs_key"]], key=lambda r: r["port"])

    # 按类别拆成两个独立分组：本地部署（权重在本机跑） / 云端代理（进程在本机、模型走云端）
    local_services = [r for r in found if r.get("kind") == "local"]
    proxy_services = [r for r in found if r.get("kind") == "proxy"]
    other_services = [r for r in found if r.get("kind") not in ("local", "proxy")]

    installed = _installed_engines()
    # 已经在本机监听到的引擎，不再算「已安装未启动」
    listening_names = " ".join(
        [r.get("source", "") for r in found] + [r.get("source", "") for r in locked]
    ).lower()
    stopped = [e for e in installed if e["name"].lower() not in listening_names]

    local_models_n = sum(r["total"] for r in local_services)
    proxy_models_n = sum(r["total"] for r in proxy_services)
    parts = [f"扫描了本机 {len(ports)} 个监听端口"]
    if local_services:
        parts.append(f"发现 {len(local_services)} 个本地部署服务、共 {local_models_n} 个模型")
    else:
        parts.append("未发现正在运行的本地部署服务")
    if proxy_services:
        parts.append(f"另有 {len(proxy_services)} 个本机代理（模型走云端）、共 {proxy_models_n} 个模型")
    if stopped:
        parts.append(f"本机还装了 {len(stopped)} 个本地引擎但未启动（{('、'.join(e['name'] for e in stopped))}）")
    if locked:
        parts.append(f"有 {len(locked)} 个服务需要 API Key 才能列模型")
    message = "；".join(parts) + "。"

    return {
        "local": local_services,
        "proxy": proxy_services,
        "other": other_services,
        "found": found,          # 兼容旧前端
        "locked": locked,
        "installed": installed,
        "stopped": stopped,
        "ports_scanned": len(ports),
        "message": message,
    }



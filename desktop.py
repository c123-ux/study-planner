"""知页 StudyLeaf —— 桌面版入口。

双击 exe 后：
1. 后台线程起一个只监听 127.0.0.1 的 uvicorn 服务；
2. 等 /api/health 通了，再开一个原生窗口加载这个本地地址；
3. 关窗口 = 结束进程。

打包：pyinstaller study-planner.spec
"""
from __future__ import annotations

import json
import os
import secrets
import socket
import sys
import threading
import time
import traceback
from pathlib import Path

APP_TITLE = "知页 StudyLeaf"
HOST = "127.0.0.1"
DEFAULT_PORT = 8756

# 双击 exe 时没有 shell 环境变量，这里只放非敏感的默认值。
# 数据库密码请放在 exe 旁边的 study-planner.config.json 或环境变量 DB_PASSWORD 中（不要写进仓库）。
# 注意：JWT_SECRET 故意不写在这，见 _jwt_secret()。
_DEFAULT_ENV = {
    "DB_HOST": "127.0.0.1",
    "DB_PORT": "3306",
    "DB_USER": "root",
    "DB_PASSWORD": "__FILL_ME__",
    "DB_NAME": "study_planner",
}


def _jwt_secret() -> str:
    """JWT 签名密钥：不再硬编码。

    优先级：外部配置/环境变量里显式设置的 JWT_SECRET > 本机生成并持久化的随机密钥。
    第一次运行时生成 48 字节随机密钥，存在 exe 旁边的 study-planner.local.json，
    下次启动沿用（否则每次重启所有人都会掉登录）。
    """
    local = _local_file()
    data: dict = {}
    if local.exists():
        try:
            data = json.loads(local.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    secret = str(data.get("JWT_SECRET") or "").strip()
    if not secret:
        secret = secrets.token_urlsafe(48)
        data["JWT_SECRET"] = secret
        try:
            local.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass  # 写不进去就本次会话用随机值：登录照常，只是重启后要重新登录
    return secret


def _base_dir() -> Path:
    """打包后 = exe 所在目录；开发时 = 项目根目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def config_file() -> Path:
    """外部配置文件：打包后放 exe 旁边，开发时放项目根目录。"""
    return _base_dir() / "study-planner.config.json"


def _local_file() -> Path:
    """本机自动生成的状态（目前是 JWT_SECRET），不随 exe 分发。"""
    return _base_dir() / "study-planner.local.json"


def apply_env() -> None:
    """优先级：已存在的环境变量 > 外部 json > 内置默认值。"""
    preexisting = set(os.environ)  # 调用前就存在的变量：任何来源都不能覆盖
    for key, value in _DEFAULT_ENV.items():
        os.environ.setdefault(key, value)
    # JWT_SECRET 同理：外部显式设置优先，否则用本机持久化的随机密钥。
    # 注意不能写 setdefault(key, _jwt_secret())：参数会先求值，
    # 即使外部已设密钥，也会白写一次 local.json。
    if "JWT_SECRET" not in os.environ:
        os.environ["JWT_SECRET"] = _jwt_secret()

    cfg = config_file()
    if not cfg.exists():
        return
    try:
        data = json.loads(cfg.read_text(encoding="utf-8"))
    except Exception:
        return
    for key, value in data.items():
        key = str(key)
        # 真实环境变量永远优先；内置默认值允许被 json 覆盖
        if key in preexisting:
            continue
        if isinstance(value, (str, int)) and str(value).strip():
            os.environ[key] = str(value)


def log_file() -> Path:
    """启动日志：打包后没有控制台，出错只能写文件。"""
    return _base_dir() / "desktop-error.log"


def log_error(text: str) -> None:
    try:
        with open(log_file(), "a", encoding="utf-8") as fh:
            fh.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n{text}\n")
    except Exception:
        pass


def ensure_upload_dir() -> None:
    """打包后上传目录在 exe 旁边，首次运行要自己建出来。"""
    if getattr(sys, "frozen", False):
        target = Path(sys.executable).resolve().parent / "uploads"
    else:
        target = backend_dir() / "uploads"
    try:
        target.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass


def resource_root() -> Path:
    """打包后资源在 _MEIPASS，开发时就是本文件所在目录。"""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def backend_dir() -> Path:
    return resource_root() / "backend"


def ensure_backend_on_path() -> None:
    bd = str(backend_dir())
    if bd not in sys.path:
        sys.path.insert(0, bd)


def port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((HOST, port))
            return True
        except OSError:
            return False


def pick_port() -> int:
    for p in range(DEFAULT_PORT, DEFAULT_PORT + 40):
        if port_is_free(p):
            return p
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def wait_until_ready(port: int, timeout: float = 60.0) -> bool:
    import httpx

    url = f"http://{HOST}:{port}/api/health"
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = httpx.get(url, timeout=1.5)
            if r.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False


_instance_lock = None  # 进程存活期间必须一直持有，否则互斥体会被释放


def acquire_single_instance() -> bool:
    """命名互斥体：同一台机器只允许跑一个实例。

    双击两次时第二个进程直接提示退出，避免两个进程抢同一个数据库、
    抢同一个上传目录。返回 False 表示已有实例在运行。
    """
    global _instance_lock
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, "Local\\StudyLeaf-SingleInstance")
        if not handle:
            return True  # 拿不到互斥体就别拦着用户，正常启动
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            return False
        _instance_lock = handle
        return True
    except Exception:  # noqa: BLE001
        return True  # 互斥体本身失败不影响主流程


class ServerThread(threading.Thread):
    def __init__(self, port: int) -> None:
        super().__init__(daemon=True, name="uvicorn-server")
        self.port = port
        self.error: BaseException | None = None

    def run(self) -> None:
        try:
            ensure_backend_on_path()
            import uvicorn

            from main import app  # noqa: WPS433  延迟导入：连库失败也能给出提示

            config = uvicorn.Config(
                app,
                host=HOST,
                port=self.port,
                log_level="info",
                access_log=False,
                lifespan="on",
                log_config=None,  # 打包后没有 tty，用最简日志避免 formatter 崩溃
            )
            uvicorn.Server(config).run()
        except BaseException as exc:  # noqa: BLE001
            self.error = exc
            log_error(traceback.format_exc())
            traceback.print_exc()


def show_fatal(message: str) -> None:
    """起不来时给一个能看懂的弹窗，而不是闪退。"""
    try:
        import webview

        webview.create_window(
            APP_TITLE,
            html=(
                "<html><head><meta charset='utf-8'></head>"
                # 深色外壳下也保持可读：浅底深字写死在内容区，不继承系统主题
                "<body style=\"margin:0;background:#FBF7EE\">"
                "<div style=\"font-family:'Microsoft YaHei',sans-serif;padding:32px;line-height:1.9;color:#1f2933\">"
                f"<h2 style='color:#185fa5;margin-top:0'>启动失败</h2><pre style='white-space:pre-wrap;"
                f"font-family:inherit;font-size:13px'>{message}</pre></div></body></html>"
            ),
            width=720,
            height=480,
        )
        webview.start()
    except Exception:
        print(message, file=sys.stderr)


def focus_existing_window() -> bool:
    """已有实例在跑时，把它的窗口拉到前台，而不是只弹一句「已经在运行」。

    按窗口标题枚举顶层窗口；找到就恢复并置前。找不到返回 False，调用方再提示。
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        found: list[int] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def _visit(hwnd, _lparam):  # noqa: ANN001
            n = user32.GetWindowTextLengthW(hwnd)
            if n <= 0 or not user32.IsWindowVisible(hwnd):
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if buf.value.strip() == APP_TITLE:
                found.append(hwnd)
                return False
            return True

        user32.EnumWindows(_visit, 0)
        if not found:
            return False
        hwnd = found[0]
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:  # noqa: BLE001
        return False


def _ensure_streams() -> None:
    """console=False 的 exe 里 sys.stdout/stderr 是 None，补成 devnull 防止库访问时崩溃。"""
    for name in ("stdin", "stdout", "stderr"):
        if getattr(sys, name, None) is None:
            mode = "r" if name == "stdin" else "w"
            try:
                setattr(sys, name, open(os.devnull, mode, encoding="utf-8"))
            except Exception:
                pass


def main() -> None:
    _ensure_streams()
    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    apply_env()   # 必须在 import main 之前：config.py 在导入时就读环境变量
    ensure_upload_dir()

    if not acquire_single_instance():
        if focus_existing_window():
            return  # 已有实例：直接把它的窗口拉到前台，本次进程安静退出
        show_fatal("知页 StudyLeaf 已经在运行了。\n\n请先关闭已打开的窗口，再重新启动。")
        return

    port = pick_port()
    server = ServerThread(port)
    server.start()

    # 等服务起来；同时盯着线程有没有直接炸掉
    deadline = time.time() + 90
    ready = False
    while time.time() < deadline:
        if server.error is not None:
            break
        if wait_until_ready(port, timeout=1.0):
            ready = True
            break

    if not ready:
        log_error(f"未就绪：error={server.error!r} port={port}")
        if server.error is not None:
            show_fatal(
                "后端服务没有启动成功。\n\n"
                f"错误：{type(server.error).__name__}: {server.error}\n\n"
                "最常见的原因：\n"
                "1) MySQL 服务没开，或者 start-backend.bat 里的数据库密码不对；\n"
                "2) 3306 端口没在监听。\n\n"
                "先用 start-backend.bat 跑一遍，看命令行里的报错。"
            )
        else:
            show_fatal(f"等了 90 秒后端还没就绪（端口 {port}）。\n\n请检查 MySQL 是否在运行。")
        return

    import webview

    window = webview.create_window(
        APP_TITLE,
        f"http://{HOST}:{port}/",
        width=1360,
        height=880,
        min_size=(1024, 700),
        background_color="#F7F9FB",
        text_select=True,
    )
    webview.start()  # 阻塞到窗口关闭
    _ = window


if __name__ == "__main__":
    main()

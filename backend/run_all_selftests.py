"""一条命令跑全部自测，并汇总结果。

用法（在 backend 目录）：
    ..\\.venv\\Scripts\\python.exe run_all_selftests.py          # 全跑一遍
    ..\\.venv\\Scripts\\python.exe run_all_selftests.py step21 step8  # 只跑匹配的组

分组：
- 进程内组（内存库 / 假服务，不连 MySQL、不依赖服务）：直接跑。
- 在线组（连真实 MySQL 或需要 127.0.0.1:8000 服务）：自动起一个临时后端再跑，
  跑完关闭，不污染你的环境。

退出码：全部通过为 0，有任何一组失败为 1。
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
PY = sys.executable


def _dotenv_value(name: str) -> str:
    """从 backend/.env 读配置（仓库里不含明文密码）。"""
    p = BACKEND / ".env"
    if p.exists():
        for ln in p.read_text(encoding="utf-8").splitlines():
            if "=" in ln and ln.split("=", 1)[0].strip() == name:
                return ln.split("=", 1)[1].strip().strip('"').strip("'")
    return os.environ.get(name, "")


# 需要在线后端（连真实库 / 走 HTTP）的组；其余都是进程内自足
NEEDS_SERVER = {
    "selftest_step8_admin.py",
    "selftest_step14_acceptance.py",
    "selftest_step15_model_ux.py",
}

# 依赖「本机没有任何真实模型配置」或「真实在线模型」的组：环境一变就会误报，
# 不是代码回归。默认跳过，显式指定参数时才跑。
ENV_SENSITIVE = {
    "selftest_step3.py", "selftest_step4.py", "selftest_step5.py",
    "selftest_step10_chat.py", "selftest_step14_acceptance.py",
    "selftest_step19_configured_flow.py", "selftest_step7.py",
}


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


class _Server:
    """按需起一个临时后端，跑完即关。"""

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.started_by_us = False

    def ensure(self) -> bool:
        import urllib.request

        try:
            urllib.request.urlopen("http://127.0.0.1:8000/api/health", timeout=1)
            return True  # 用户已经开着后端，直接用
        except Exception:  # noqa: BLE001
            pass
        if not _port_free(8000):
            print("!! 8000 端口被占用但不是本应用，在线组将失败")
            return False
        env = dict(os.environ)
        env.setdefault("DB_PASSWORD", _dotenv_value("DB_PASSWORD"))
        env.setdefault("JWT_SECRET", "local-test-secret")
        self.proc = subprocess.Popen(
            [PY, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8000"],
            cwd=BACKEND, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.started_by_us = True
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                urllib.request.urlopen("http://127.0.0.1:8000/api/health", timeout=1)
                return True
            except Exception:  # noqa: BLE001
                if self.proc.poll() is not None:
                    return False
                time.sleep(0.4)
        return False

    def close(self) -> None:
        if self.proc and self.started_by_us:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def _run(script: Path) -> tuple[bool, str, int, int]:
    """跑一个自测脚本，返回 (是否成功, 最后一行摘要, 通过数, 失败数)。"""
    started = time.time()
    try:
        proc = subprocess.run(
            [PY, script.name], cwd=BACKEND, capture_output=True,
            text=True, timeout=900, encoding="utf-8", errors="replace",
        )
        out = (proc.stdout or "") + (proc.stderr or "")
        ok = proc.returncode == 0
    except subprocess.TimeoutExpired:
        return False, "超时（900 秒）", 0, 1
    tail = [ln.strip() for ln in out.splitlines() if ln.strip()]
    summary = tail[-1] if tail else "(无输出)"
    passed = failed = 0
    m = re.search(r"(\d+)\s*/\s*(\d+)\s*(?:通过|passed)", summary, re.I)
    if m:
        passed, total = int(m.group(1)), int(m.group(2))
        failed = total - passed
    elif not ok:
        failed = 1
    else:
        passed = 1
    elapsed = time.time() - started
    return ok, f"{summary}（{elapsed:.1f}s）", passed, failed


def main() -> int:
    filters = sys.argv[1:]
    scripts = sorted(
        p for p in BACKEND.glob("selftest_step*.py")
        if not filters or any(f in p.name for f in filters)
    )
    if not scripts:
        print("没有匹配的自测脚本")
        return 1

    server = _Server()
    total_pass = total_fail = 0
    failures: list[str] = []
    skipped: list[str] = []
    try:
        # 连真实 MySQL 的组要在子进程环境里带上库口令
        if "DB_PASSWORD" not in os.environ:
            os.environ["DB_PASSWORD"] = _dotenv_value("DB_PASSWORD")
        os.environ.setdefault("JWT_SECRET", "local-test-secret")
        for script in scripts:
            if script.name in ENV_SENSITIVE and not filters:
                skipped.append(script.name)
                print(f"SKIP {script.name:<45} 依赖真实模型/干净环境，全量模式默认跳过；单独指定名字可强制运行")
                continue
            needs = script.name in NEEDS_SERVER
            if needs and not server.ensure():
                print(f"SKIP {script.name}：后端起不来，先检查 MySQL 与 backend/.env")
                total_fail += 1
                failures.append(script.name)
                continue
            ok, summary, passed, failed = _run(script)
            total_pass += passed
            total_fail += failed
            mark = "PASS" if ok else "FAIL"
            print(f"{mark} {script.name:<45} {summary}")
            if not ok:
                failures.append(script.name)
    finally:
        server.close()

    print(f"\n===== 汇总：通过 {total_pass}，失败 {total_fail} =====")
    if skipped:
        print(f"跳过 {len(skipped)} 组（环境敏感）：", ", ".join(skipped))
    if failures:
        print("失败组：", ", ".join(failures))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())

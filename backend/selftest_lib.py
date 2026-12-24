"""定向自测共用脚手架（第16/17组用）。

目标：测「规则」而不是测「环境」——
1. 数据库用内存 SQLite：不连 MySQL、不写真实库、跑完不留任何账号或配置。
2. HTTP 走 FastAPI TestClient：真实路由、真实 Pydantic 校验、真实 Token 鉴权，
   只把 get_db 换成内存库；TestClient 不进 with，所以不会触发 lifespan（不会连库、不会跑迁移）。
3. 上游 AI 接口用进程内假服务：记录收到的请求，绝不打印任何 Key。
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BACKEND = os.path.dirname(os.path.abspath(__file__))
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.dialects.mysql import LONGTEXT  # noqa: E402
from sqlalchemy.ext.compiler import compiles  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402


# models.py 里的 LONGTEXT 是 MySQL 专用类型；内存 SQLite 里按 TEXT 建（只影响测试库）
@compiles(LONGTEXT, "sqlite")
def _longtext_as_text(type_, compiler, **kw):  # noqa: ANN001, ANN202
    return "TEXT"


class AppEnv:
    """一套跑在内存里的完整应用：client 发 HTTP，session 直接读库。"""

    def __init__(self) -> None:
        import database
        import main  # noqa: F401  导入即完成路由注册

        self.database = database
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            # 与正式库一致：SQL 异常文本里不带参数值
            hide_parameters=True,
        )
        database.Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)

        main.app.dependency_overrides[database.get_db] = self._get_db
        from fastapi.testclient import TestClient

        self.main = main
        self.client = TestClient(main.app)

    def _get_db(self):
        db = self.Session()
        try:
            yield db
        finally:
            db.close()

    def session(self):
        return self.Session()

    def http(self, method: str, path: str, *, token: str | None = None, **kw):
        headers = kw.pop("headers", {}) or {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return self.client.request(method, path, headers=headers, **kw)

    def register(self, username: str, password: str) -> None:
        r = self.http("POST", "/api/auth/register", json={"username": username, "password": password})
        assert r.status_code == 201, f"注册失败 {r.status_code} {r.text[:120]}"

    def login(self, username: str, password: str) -> str:
        r = self.http("POST", "/api/auth/login", json={"username": username, "password": password})
        assert r.status_code == 200, f"登录失败 {r.status_code} {r.text[:120]}"
        return r.json()["access_token"]

    def make_user(self, username: str, password: str, role: str = "user") -> str:
        self.register(username, password)
        if role != "user":
            import models

            with self.session() as db:
                row = db.scalar(select_user(db, username))
                row.role = role
                db.commit()
        return self.login(username, password)


def select_user(db, username: str):
    import models
    from sqlalchemy import select

    return select(models.User).where(models.User.username == username)


class FakeOpenAI:
    """进程内假 chat/completions 服务：只记录，不校验，不打印。"""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.lock = threading.Lock()
        self.reply = "好的，这是测试回复。"
        env = self

        class Handler(BaseHTTPRequestHandler):
            def _reply(self, body: dict, code: int = 200) -> None:
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):  # noqa: N802
                self._reply({"ok": True})

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw.decode("utf-8") or "{}")
                except ValueError:
                    body = {}
                with env.lock:
                    env.calls.append(
                        {
                            "path": self.path,
                            "model": body.get("model"),
                            "stream": bool(body.get("stream")),
                            "auth": self.headers.get("Authorization") or "",
                        }
                    )
                # 默认回一句普通文本；需要结构化应答的用例改 fake.reply
                self._reply({"choices": [{"message": {"role": "assistant", "content": env.reply}}]})

            def log_message(self, *args):  # 静音
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"

    def count(self) -> int:
        with self.lock:
            return len(self.calls)

    def reset(self) -> None:
        with self.lock:
            self.calls.clear()

    def auths(self) -> list[str]:
        with self.lock:
            return [c["auth"] for c in self.calls]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _short(value, limit: int = 60) -> str:
    """失败说明里只放截断后的值：够定位问题，又不会把整段密文/长文本打进输出。"""
    text = repr(value)
    return text if len(text) <= limit else f"{text[:limit]}…（共 {len(text)} 字符）"


class Checks:
    """计数器：check(名称, 条件, 说明=None) → 打印 [通过]/[失败] 一行。"""

    def __init__(self, title: str) -> None:
        self.title = title
        self.total = 0
        self.failed: list[str] = []
        self.t0 = time.time()

    def check(self, name: str, cond, detail: str = "") -> bool:
        self.total += 1
        ok = bool(cond)
        if not ok:
            self.failed.append(name)
        print(f"[{'通过' if ok else '失败'}] {self.total}. {name}" + (f" —— {detail}" if detail and not ok else ""))
        return ok

    def eq(self, name: str, got, want) -> bool:
        return self.check(name, got == want, f"got={_short(got)} want={_short(want)}")

    def done(self) -> int:
        used = time.time() - self.t0
        print(f"\n===== {self.title}：共 {self.total} 项，通过 {self.total - len(self.failed)}，"
              f"失败 {len(self.failed)}（{used:.1f}s）=====")
        for name in self.failed:
            print(f"  [失败项] {name}")
        return 1 if self.failed else 0

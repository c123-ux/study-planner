"""第 20 组自测：聊天模型选择（会话级 model_key）+ 管理员一键设默认。

跑法（服务已启动的前提下）：
    cd backend
    ..\\.venv\\Scripts\\python.exe selftest_step20_chat_models.py

覆盖（30 项断言）：
    1-3   /api/chat/models：个人启用 + 系统启用进列表，隔离，无 Key 字段
    4-6   会话创建带 model_key / 不带为空 / PUT 切换与 422
    7-10  流式透传：meta.model.key=user:N、持久化 model_name、会话 model_key 落库、fallback=false
    11-13 B 用户走 db:N；隔离：B 动不了 A 的会话
    14-16 回退：所选模型停用后 meta.model.fallback=true 且回到默认链，会话 model_key 不被改写
    17-19 管理员一键设默认：成功 + 旧默认清零；停用配置 409；无 Key 配置 409
    20-22 设默认后 B 的 default_key 变化；A 的会话不受影响
    23-25 默认链一致性：models.default_key 与 resolve_model_config 同源
    26-27 迁移幂等：重复 migrate() 不报错、列仍在
    28-30 发送时 model_key 优先于会话（body.model_key 生效并持久化到会话）

说明：AI 调用全部走本机假 OpenAI 兼容服务（支持流式），明确标注为本地模拟，
不依赖任何真实 Key；密码从 start-backend.bat 注入环境，不落地、不进对话。
"""

import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

BASE = os.environ.get("SELFTEST_BASE", "http://127.0.0.1:8000")
CLI = httpx.Client(base_url=BASE, timeout=60)

PASS, FAIL = "[通过]", "[失败]"
results: list[tuple[bool, str]] = []
TAG = f"t20_{int(time.time())}"
FAKE_KEY = "sk-selftest-fake-key-20"

import keyvault  # 种子 Key 必须走与生产一致的加密路径，否则 DPAPI 模式下被判 unsupported


def _PROC(raw: str):
    return keyvault.protect(raw)

FAKE_STATE: dict = {"calls": []}


class _FakeHandler(BaseHTTPRequestHandler):
    """流式请求回 SSE 分片，普通请求回 JSON；记录收到的请求供断言。"""

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(n).decode("utf-8", errors="replace")
        FAKE_STATE["calls"].append(
            {"path": self.path, "auth": self.headers.get("Authorization"), "body": body}
        )
        try:
            payload = json.loads(body)
        except ValueError:
            payload = {}
        if payload.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for piece in ["假服务流式", "回答完成"]:
                chunk = {
                    "choices": [{"delta": {"content": piece}, "finish_reason": None}]
                }
                self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
        else:
            self.send_response(200)
            raw = json.dumps(
                {"choices": [{"message": {"content": '{"answer": "pong-from-fake-20"}'}}]}
            ).encode("utf-8")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    def log_message(self, *args):
        pass


def start_fake_server() -> tuple[ThreadingHTTPServer, str]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _FakeHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def check(ok: bool, label: str, extra: str = "") -> bool:
    results.append((ok, label))
    print(f"{PASS if ok else FAIL} {label}" + (f"\n       {extra}" if extra else ""))
    return ok


def inject_db_password() -> None:
    bat = PROJECT_DIR / "start-backend.bat"
    text = bat.read_text(encoding="utf-8", errors="ignore")
    m = re.search(r"^set DB_PASSWORD=(.*)$", text, re.M)
    if not m:
        raise RuntimeError("start-backend.bat 里找不到 DB_PASSWORD 行")
    os.environ["DB_PASSWORD"] = m.group(1).strip()


def ensure_user(username: str, password: str, role: str = "user") -> int:
    import models
    from database import SessionLocal, migrate
    from security import hash_password
    from sqlalchemy import select

    migrate()
    with SessionLocal() as db:
        row = db.scalar(select(models.User).where(models.User.username == username))
        if row is None:
            row = models.User(
                username=username, password_hash=hash_password(password),
                role=role, is_active=True,
            )
            db.add(row)
        else:
            row.password_hash = hash_password(password)
            row.role = role
            row.is_active = True
        db.commit()
        db.refresh(row)
        return row.id


def login(username: str, password: str) -> str:
    r = CLI.post("/api/auth/login", json={"username": username, "password": password})
    if r.status_code != 200:
        raise RuntimeError(f"登录失败 {username}: {r.status_code} {r.text[:200]}")
    return r.json()["access_token"]


def H(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def sse_events(text_body: str) -> list[dict]:
    events = []
    for line in text_body.splitlines():
        if line.startswith("data: "):
            try:
                events.append(json.loads(line[6:]))
            except ValueError:
                pass
    return events


def main() -> int:
    inject_db_password()
    import models as M
    from ai_client import resolve_model_config
    from database import SessionLocal, migrate
    from sqlalchemy import select

    fake, fake_base = start_fake_server()
    ua, ub, uadmin = f"{TAG}_a", f"{TAG}_b", f"{TAG}_admin"
    pw = "Test@12345"
    a_id = ensure_user(ua, pw)
    b_id = ensure_user(ub, pw)
    ensure_user(uadmin, pw, role="admin")
    ta, tb, tadmin = login(ua, pw), login(ub, pw), login(uadmin, pw)

    # 全局配置快照（结束恢复）+ 两条系统配置：sys1=默认、sys2=启用未默认、sys3=停用、sys4=启用无Key
    sys_ids: dict[str, int] = {}
    with SessionLocal() as db:
        snap = [
            {"id": r.id, "status": r.status, "is_default": r.is_default}
            for r in db.scalars(select(M.AIModelConfig)).all()
        ]
        for r in db.scalars(select(M.AIModelConfig)).all():
            r.is_default = False
        specs = {
            "sys1": dict(name=f"{TAG}_sys1", provider="stub", model="sys-model-1",
                         base_url=fake_base + "/v1", api_key=_PROC(FAKE_KEY),
                         status="enabled", is_default=True),
            "sys2": dict(name=f"{TAG}_sys2", provider="stub", model="sys-model-2",
                         base_url=fake_base + "/v1", api_key=_PROC(FAKE_KEY),
                         status="enabled", is_default=False),
            "sys3": dict(name=f"{TAG}_sys3", provider="stub", model="sys-model-3",
                         base_url=fake_base + "/v1", api_key=_PROC(FAKE_KEY),
                         status="disabled", is_default=False),
            "sys4": dict(name=f"{TAG}_sys4", provider="stub", model="sys-model-4",
                         base_url=fake_base + "/v1", api_key=None,
                         status="enabled", is_default=False),
        }
        for key, spec in specs.items():
            row = M.AIModelConfig(temperature=0.3, max_tokens=128, **spec)
            db.add(row)
            db.flush()
            sys_ids[key] = row.id
        db.commit()

        # A 的两条个人配置：P1=启用+默认，P2=启用未默认
        p1 = M.UserModelConfig(
            user_id=a_id, name=f"{TAG}_p1", provider="stub", model="p-model-1",
            base_url=fake_base + "/v1", api_key=_PROC(FAKE_KEY),
            temperature=0.3, max_tokens=128, is_active=True, is_default=True,
        )
        p2 = M.UserModelConfig(
            user_id=a_id, name=f"{TAG}_p2", provider="stub", model="p-model-2",
            base_url=fake_base + "/v1", api_key=_PROC(FAKE_KEY),
            temperature=0.3, max_tokens=128, is_active=True, is_default=False,
        )
        db.add_all([p1, p2])
        db.commit()
        p1_id, p2_id = p1.id, p2.id

    user_p1, user_p2 = f"user:{p1_id}", f"user:{p2_id}"
    db1, db2 = f"db:{sys_ids['sys1']}", f"db:{sys_ids['sys2']}"

    created_sessions: list[int] = []
    try:
        # ---- 1-3 模型列表 ----
        r = CLI.get("/api/chat/models", headers=H(ta))
        ok = r.status_code == 200
        info = r.json() if ok else {}
        keys = {c["key"] for c in info.get("items", [])}
        check(ok and user_p1 in keys and user_p2 in keys and db1 in keys,
              "1. A 的列表含个人启用(user:N)与系统启用(db:N)",
              f"status={r.status_code} keys={sorted(keys)}")
        check(info.get("default_key") == user_p1,
              "2. A 的 default_key=个人默认 user:P1", f"default_key={info.get('default_key')}")
        check(all("api_key" not in c and c.get("key_state") == "ok" for c in info.get("items", [])),
              "3. 列表项不含 Key 字段且 key_state=ok")

        r = CLI.get("/api/chat/models", headers=H(tb))
        info_b = r.json() if r.status_code == 200 else {}
        keys_b = {c["key"] for c in info_b.get("items", [])}
        check(r.status_code == 200 and user_p1 not in keys_b and db1 in keys_b
              and info_b.get("default_key") == db1,
              "4. B 看不到 A 的个人配置，default_key=db:sys1",
              f"keys_b={sorted(keys_b)} default={info_b.get('default_key')}")

        # ---- 5-7 会话与切换 ----
        r = CLI.post("/api/chat/sessions", headers=H(ta), json={"title": "选型会话", "model_key": user_p2})
        ok = r.status_code == 201 and r.json().get("model_key") == user_p2
        check(ok, "5. 创建会话带 model_key=user:P2 并回显", f"{r.status_code} {r.text[:160]}")
        sid_a = r.json()["id"] if ok else 0
        created_sessions.append(sid_a)

        r = CLI.post("/api/chat/sessions", headers=H(ta), json={"title": "默认会话"})
        sid_plain = r.json().get("id", 0) if r.status_code == 201 else 0
        created_sessions.append(sid_plain)
        check(r.status_code == 201 and r.json().get("model_key") is None,
              "6. 不带 model_key 的会话 model_key=null（跟随默认链）")
        r = CLI.get("/api/chat/sessions", headers=H(ta))
        row = next((s for s in r.json() if s["id"] == sid_plain), {})
        check(row.get("model_key") is None, "7. 会话列表回显 model_key=null")

        r = CLI.put(f"/api/chat/sessions/{sid_plain}/model", headers=H(ta), json={"model_key": db2})
        ok = r.status_code == 200 and r.json().get("model_key") == db2
        check(ok, "8. PUT 切换会话模型到 db:sys2", f"{r.status_code} {r.text[:160]}")
        r = CLI.put(f"/api/chat/sessions/{sid_plain}/model", headers=H(ta), json={"model_key": "user:999999"})
        check(r.status_code == 422, "9. 切到不存在的模型键 -> 422", f"status={r.status_code}")
        r = CLI.put(f"/api/chat/sessions/{sid_plain}/model", headers=H(ta), json={"model_key": None})
        check(r.status_code == 200 and r.json().get("model_key") is None,
              "10. 切回 null=跟随默认")

        # ---- 11-13 流式透传（A 走 user:P2）----
        with CLI.stream("POST", f"/api/chat/sessions/{sid_a}/messages/stream",
                        headers=H(ta), json={"content": "你好，介绍一下你自己能做什么"}) as resp:
            body = "".join(chunk for chunk in resp.iter_text())
        events = sse_events(body)
        meta = next((e for e in events if e.get("type") == "meta"), {})
        check(bool(meta) and (meta.get("model") or {}).get("key") == user_p2,
              "11. meta.model.key=user:P2（所选模型被流式链路使用）",
              f"meta={json.dumps(meta, ensure_ascii=False)[:200]}")
        check((meta.get("model") or {}).get("fallback") is False, "12. fallback=false")
        deltas = [e for e in events if e.get("type") == "delta"]
        persisted = next((e for e in events if e.get("type") == "persisted"), {})
        errs = [e for e in events if e.get("type") == "error"]
        check(len(deltas) >= 2 and persisted.get("message_id") is not None,
              "13. 假服务流式分片到达且消息已持久化",
              f"deltas={len(deltas)} errs={json.dumps(errs, ensure_ascii=False)[:400]} persisted={json.dumps(persisted, ensure_ascii=False)[:120]}")

        r = CLI.get(f"/api/chat/sessions/{sid_a}/messages", headers=H(ta))
        msgs = r.json() if r.status_code == 200 else []
        ai_msg = next((m for m in msgs if m["role"] == "assistant"), {})
        check(bool(ai_msg.get("model_name")) and ai_msg["model_name"].startswith(f"{TAG}_p2"),
              "14. 助手消息 model_name 记录所选配置", f"model_name={ai_msg.get('model_name')}")
        r = CLI.get("/api/chat/sessions", headers=H(ta))
        row = next((s for s in r.json() if s["id"] == sid_a), {})
        check(row.get("model_key") == user_p2, "15. 会话 model_key 已持久化")

        # ---- 16-17 B 走 db:N + 隔离 ----
        r = CLI.post("/api/chat/sessions", headers=H(tb), json={"title": "B会话", "model_key": db1})
        sid_b = r.json().get("id", 0) if r.status_code == 201 else 0
        created_sessions.append(sid_b)
        with CLI.stream("POST", f"/api/chat/sessions/{sid_b}/messages/stream",
                        headers=H(tb), json={"content": "你好"}) as resp:
            body_b = "".join(chunk for chunk in resp.iter_text())
        meta_b = next((e for e in sse_events(body_b) if e.get("type") == "meta"), {})
        check((meta_b.get("model") or {}).get("key") == db1,
              "16. B 显式选 db:sys1 时流式走系统配置",
              f"meta_b={json.dumps(meta_b, ensure_ascii=False)[:200]}")
        r = CLI.put(f"/api/chat/sessions/{sid_a}/model", headers=H(tb), json={"model_key": db1})
        check(r.status_code == 404, "17. B 动 A 的会话模型 -> 404（隔离）", f"status={r.status_code}")

        # ---- 18-20 回退 ----
        with SessionLocal() as db:
            row = db.get(M.UserModelConfig, p2_id)
            row.is_active = False
            db.commit()
        with CLI.stream("POST", f"/api/chat/sessions/{sid_a}/messages/stream",
                        headers=H(ta), json={"content": "再问一次"}) as resp:
            body2 = "".join(chunk for chunk in resp.iter_text())
        meta2 = next((e for e in sse_events(body2) if e.get("type") == "meta"), {})
        m2 = meta2.get("model") or {}
        check(m2.get("fallback") is True and m2.get("key") == user_p1,
              "18. 所选 user:P2 停用后回退个人默认 P1 且 fallback=true",
              f"m2={json.dumps(m2, ensure_ascii=False)[:200]}")
        r = CLI.get("/api/chat/sessions", headers=H(ta))
        row = next((s for s in r.json() if s["id"] == sid_a), {})
        check(row.get("model_key") == user_p2,
              "19. 回退不篡改会话保存的 model_key", f"model_key={row.get('model_key')}")
        with SessionLocal() as db:
            row = db.get(M.UserModelConfig, p2_id)
            row.is_active = True
            db.commit()

        # ---- 21-24 管理员一键设默认 ----
        r = CLI.post(f"/api/admin/ai-models/{sys_ids['sys3']}/default", headers=H(tadmin))
        check(r.status_code == 409, "21. 停用配置设默认 -> 409", f"status={r.status_code}")
        r = CLI.post(f"/api/admin/ai-models/{sys_ids['sys4']}/default", headers=H(tadmin))
        check(r.status_code == 409, "22. 无 Key 配置设默认 -> 409", f"status={r.status_code}")
        r = CLI.post(f"/api/admin/ai-models/{sys_ids['sys2']}/default", headers=H(tadmin))
        ok = r.status_code == 200 and r.json().get("is_system_default") is True
        check(ok, "23. 启用且有 Key 的配置一键设默认成功", f"{r.status_code} {r.text[:160]}")
        with SessionLocal() as db:
            others = db.scalars(
                select(M.AIModelConfig).where(M.AIModelConfig.is_default.is_(True))
            ).all()
            check(len(others) == 1 and others[0].id == sys_ids["sys2"],
                  "24. 同刻只有一个系统默认（sys1 被清零）",
                  f"defaults={[o.id for o in others]}")
        r = CLI.get("/api/chat/models", headers=H(tb))
        check(r.json().get("default_key") == db2,
              "25. B 的 default_key 跟随新系统默认 db:sys2")

        # ---- 26-28 默认链一致性 + A 不受影响 ----
        with SessionLocal() as db:
            cfg = resolve_model_config(db, user_id=b_id)
            check(cfg.source == "db" and cfg.name == f"{TAG}_sys2",
                  "26. resolve_model_config 与 default_model_key 同源（db:sys2）",
                  f"source={cfg.source} name={cfg.name}")
        with CLI.stream("POST", f"/api/chat/sessions/{sid_a}/messages/stream",
                        headers=H(ta), json={"content": "问第三次"}) as resp:
            body3 = "".join(chunk for chunk in resp.iter_text())
        meta3 = next((e for e in sse_events(body3) if e.get("type") == "meta"), {})
        check((meta3.get("model") or {}).get("key") == user_p2,
              "27. 管理员改系统默认不影响 A 已选的会话模型",
              f"m3={json.dumps(meta3.get('model') or {}, ensure_ascii=False)[:160]}")

        # ---- 29 发送时 model_key 优先于会话并持久化 ----
        with CLI.stream("POST", f"/api/chat/sessions/{sid_plain}/messages/stream",
                        headers=H(ta), json={"content": "临时换个模型", "model_key": user_p1}) as resp:
            body4 = "".join(chunk for chunk in resp.iter_text())
        meta4 = next((e for e in sse_events(body4) if e.get("type") == "meta"), {})
        check((meta4.get("model") or {}).get("key") == user_p1,
              "28. body.model_key 优先于会话（本轮用 user:P1）",
              f"m4={json.dumps(meta4.get('model') or {}, ensure_ascii=False)[:160]}")
        r = CLI.get("/api/chat/sessions", headers=H(ta))
        row = next((s for s in r.json() if s["id"] == sid_plain), {})
        check(row.get("model_key") == user_p1,
              "29. 本轮指定的 model_key 已持久化到会话", f"model_key={row.get('model_key')}")

        # ---- 30 迁移幂等 ----
        try:
            migrate()
            from sqlalchemy import text as _text
            with SessionLocal() as db:
                cols = {r[0] for r in db.execute(_text("SHOW COLUMNS FROM sp_chat_session"))}
            check("model_key" in cols, "30. 重复 migrate() 幂等不报错、列仍在")
        except Exception as exc:  # noqa: BLE001
            check(False, "30. 重复 migrate() 幂等不报错、列仍在", f"{type(exc).__name__}: {exc}")

    finally:
        # ---- 清理：聊天消息/会话/个人配置/系统配置（叶子→根），恢复全局快照 ----
        with SessionLocal() as db:
            ids = created_sessions + [s.id for s in db.scalars(
                select(M.ChatSession).where(M.ChatSession.user_id.in_([a_id, b_id]))
            ).all()]
            if ids:
                db.query(M.ChatMessage).filter(M.ChatMessage.session_id.in_(ids)).delete(synchronize_session=False)
                db.query(M.ChatSession).filter(M.ChatSession.id.in_(ids)).delete(synchronize_session=False)
            db.query(M.UserModelConfig).filter(
                M.UserModelConfig.user_id.in_([a_id, b_id])
            ).delete(synchronize_session=False)
            db.query(M.AIModelConfig).filter(
                M.AIModelConfig.id.in_(list(sys_ids.values()))
            ).delete(synchronize_session=False)
            for item in snap:
                row = db.get(M.AIModelConfig, item["id"])
                if row is not None:
                    row.status = item["status"]
                    row.is_default = item["is_default"]
            db.commit()

    failed = [label for ok, label in results if not ok]
    total = len(results)
    print(f"\n===== step20 聊天模型选择：共 {total} 项，通过 {total - len(failed)}，失败 {len(failed)} =====")
    if failed:
        print("失败项：")
        for f in failed:
            print(f"  - {f}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

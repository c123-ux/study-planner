"""第四阶段自测：持久化聊天 + SSE + 受限查询工具。

跑法（服务已启动）：
    cd backend
    ..\\.venv\\Scripts\\python.exe selftest_step10_chat.py

覆盖：
    1. 会话创建/列表
    2. 会话归属隔离：B 看不到 A 的会话（列表不含）
    3. 越权：B 读 A 的会话消息 -> 404
    4. 越权：B 删 A 的会话 -> 404
    5. 越权：B 往 A 的会话发消息 -> 404
    6. SSE 发消息：unconfigured 模式返回 error 帧（不伪造真实回答）
    7. 消息持久化：user + assistant 两条都落库
    8. 助手消息 mode=unconfigured（证明没伪造成功）
    9. 工具白名单：非法工具名被拒绝
    10. 工具参数校验：material_id 非整数被拒绝
    11. 工具参数校验：max_chars 越界被拒绝
    12. 工具越权：A 读 B 的资料 -> "资料不存在"
    13. 工具正常：list_goals 只返回当前用户自己的目标
    14. 会话重命名
    15. 删除会话连带消息清空
    16. 会话持久化：重新查询列表仍在（关 exe 重开等价验证由 DB 保证）

密码从 start-backend.bat 注入环境，不落地、不进对话。
"""

import os
import re
import sys
import time
from pathlib import Path

import httpx

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

BASE = os.environ.get("SELFTEST_BASE", "http://127.0.0.1:8000")
CLI = httpx.Client(base_url=BASE, timeout=60)

PASS, FAIL = "[通过]", "[失败]"
results: list[tuple[bool, str]] = []
TAG = f"t10_{int(time.time())}"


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


def ensure_user(username: str, password: str) -> None:
    import models
    from database import SessionLocal, migrate
    from security import hash_password
    from sqlalchemy import select

    migrate()
    with SessionLocal() as db:
        row = db.scalar(select(models.User).where(models.User.username == username))
        if row is None:
            db.add(models.User(username=username, password_hash=hash_password(password), role="user", is_active=True))
            db.commit()
        else:
            row.password_hash = hash_password(password)
            row.is_active = True
            db.commit()


def login(username: str, password: str) -> str:
    r = CLI.post("/api/auth/login", json={"username": username, "password": password})
    if r.status_code != 200:
        raise RuntimeError(f"登录失败 {username}: {r.status_code} {r.text[:200]}")
    return r.json()["access_token"]


def H(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def parse_sse(text: str) -> list[dict]:
    events = []
    for line in text.splitlines():
        if line.startswith("data: "):
            import json
            try:
                events.append(json.loads(line[6:]))
            except ValueError:
                pass
    return events


def main() -> int:
    inject_db_password()
    import models as M
    from database import SessionLocal
    from routers.chat import run_tool

    ua, ub = f"{TAG}_a", f"{TAG}_b"
    pw = "Test@12345"
    ensure_user(ua, pw)
    ensure_user(ub, pw)
    ta, tb = login(ua, pw), login(ub, pw)

    # 1. 会话创建/列表
    r = CLI.post("/api/chat/sessions", headers=H(ta), json={"title": "A的会话"})
    ok = r.status_code == 201 and r.json().get("title") == "A的会话"
    check(ok, "1. 创建会话成功", f"status={r.status_code}")
    sid = r.json().get("id") if ok else None
    if sid is None:
        print("无法继续：会话创建失败")
        return 1

    r = CLI.get("/api/chat/sessions", headers=H(ta))
    check(r.status_code == 200 and any(s["id"] == sid for s in r.json()), "2. 会话出现在自己的列表")

    # 2/3. 会话隔离
    r = CLI.get("/api/chat/sessions", headers=H(tb))
    check(r.status_code == 200 and not any(s["id"] == sid for s in r.json()), "3. B 的列表看不到 A 的会话")
    r = CLI.get(f"/api/chat/sessions/{sid}/messages", headers=H(tb))
    check(r.status_code == 404, "4. B 读 A 的会话消息 -> 404", f"status={r.status_code}")

    # 5. 越权发消息
    r = CLI.post(f"/api/chat/sessions/{sid}/messages/stream", headers=H(tb), json={"content": "越权"})
    check(r.status_code == 404, "5. B 往 A 的会话发消息 -> 404", f"status={r.status_code}")

    # 6-8. SSE 发消息（unconfigured 明确报错，不伪造）
    r = CLI.post(f"/api/chat/sessions/{sid}/messages/stream", headers=H(ta), json={"content": "我的学习进度怎么样"})
    events = parse_sse(r.text) if r.status_code == 200 else []
    has_error = any(e.get("type") == "error" for e in events)
    has_meta = any(e.get("type") == "meta" for e in events)
    check(r.status_code == 200 and has_meta and has_error, "6. SSE 返回 meta+error 帧（unconfigured）", f"types={[e.get('type') for e in events]}")
    err_msg = next((e.get("message", "") for e in events if e.get("type") == "error"), "")
    check("未配置" in err_msg or "API Key" in err_msg, "7. 错误提示明确（未配置/无 Key），不伪造成功", f"msg={err_msg[:40]}")

    r = CLI.get(f"/api/chat/sessions/{sid}/messages", headers=H(ta))
    msgs = r.json() if r.status_code == 200 else []
    roles = [m.get("role") for m in msgs]
    check("user" in roles and "assistant" in roles, "8. user+assistant 消息都持久化", f"roles={roles}")
    asst = [m for m in msgs if m.get("role") == "assistant"]
    check(bool(asst) and asst[0].get("mode") == "unconfigured", "9. 助手消息 mode=unconfigured（未伪造 real）")

    # 4. 越权删除放这里（先删B自己的越权）
    r = CLI.delete(f"/api/chat/sessions/{sid}", headers=H(tb))
    check(r.status_code == 404, "10. B 删 A 的会话 -> 404", f"status={r.status_code}")

    # 工具白名单 / 参数校验 / 归属
    with SessionLocal() as db:
        check('"error"' in run_tool(db, 1, "drop_all_tables", {}), "11. 非法工具名被拒绝")
        check('"error"' in run_tool(db, 1, "read_material_excerpt", {"material_id": "abc"}), "12. material_id 非整数被拒绝")
        check('"error"' in run_tool(db, 1, "read_material_excerpt", {"material_id": 1, "max_chars": 9999}), "13. max_chars 越界被拒绝")

        # 12. 工具越权：用 A/B 的 user id 查资料
        id_a = db.scalar(__import__("sqlalchemy").select(M.User.id).where(M.User.username == ua))
        id_b = db.scalar(__import__("sqlalchemy").select(M.User.id).where(M.User.username == ub))
        # 给 B 建一条资料
        goal_b = M.Goal(user_id=id_b, title=f"{TAG}_goal_b", daily_minutes=30, status="active")
        db.add(goal_b)
        db.commit()
        db.refresh(goal_b)
        mat_b = M.Material(user_id=id_b, goal_id=goal_b.id, filename="b.txt", file_type="txt", file_path="/tmp/b.txt", content_text="这是B的私密资料", parsed=True)
        db.add(mat_b)
        db.commit()
        db.refresh(mat_b)
        res = run_tool(db, id_a, "read_material_excerpt", {"material_id": mat_b.id})
        check("资料不存在" in res, "14. 工具越权：A 读 B 的资料被拒", f"result={res[:60]}")

        # 13. list_goals 只返回当前用户
        res = run_tool(db, id_a, "list_goals", {})
        check(f"{TAG}_goal_b" not in res, "15. list_goals 只返回当前用户目标（不含B的）")
        check(res.startswith('{"goals"'), "16. list_goals 返回结构化 JSON", f"prefix={res[:30]}")

    # 14. 重命名
    r = CLI.patch(f"/api/chat/sessions/{sid}", headers=H(ta), json={"title": "改名后"})
    check(r.status_code == 200 and r.json().get("title") == "改名后", "17. 会话重命名成功")

    # 15. 删除连带消息
    r = CLI.delete(f"/api/chat/sessions/{sid}", headers=H(ta))
    check(r.status_code == 200 and r.json().get("deleted"), "18. 删除会话成功")
    with SessionLocal() as db:
        from sqlalchemy import select as sel
        left = db.scalar(sel(__import__("sqlalchemy").func.count()).select_from(M.ChatMessage).where(M.ChatMessage.session_id == sid))
        check(left == 0, "19. 删除会话连带消息清空", f"left={left}")
    r = CLI.get("/api/chat/sessions", headers=H(ta))
    check(not any(s["id"] == sid for s in r.json()), "20. 删除后列表不再出现")

    # 清理测试用户及其数据
    with SessionLocal() as db:
        from sqlalchemy import select as sel
        for uname in (ua, ub):
            uid = db.scalar(sel(M.User.id).where(M.User.username == uname))
            if uid:
                db.query(M.ChatMessage).filter(M.ChatMessage.user_id == uid).delete(synchronize_session=False)
                db.query(M.ChatSession).filter(M.ChatSession.user_id == uid).delete(synchronize_session=False)
                db.query(M.Material).filter(M.Material.user_id == uid).delete(synchronize_session=False)
                db.query(M.Goal).filter(M.Goal.user_id == uid).delete(synchronize_session=False)
                db.query(M.User).filter(M.User.id == uid).delete(synchronize_session=False)
        db.commit()

    passed = sum(1 for ok, _ in results if ok)
    total = len(results)
    print(f"\n=== step10 聊天自测：{passed}/{total} 通过 ===")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())

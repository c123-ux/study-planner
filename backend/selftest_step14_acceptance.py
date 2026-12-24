"""第 14 组自测：个人模型配置生效链路 + 聊天可信度 + 品牌 + 旧库迁移幂等。

与 step12 的区别（重要）：
  step12 直接 monkeypatch ai_client.resolve_model_config，只验证协议形状；
  本脚本 **不替换任何解析函数**，而是往真实库里写一条个人配置，把 base_url 指向
  本进程内的假 OpenAI 兼容服务，从而验证「库里配置 → resolve_model_config →
  真实 HTTP → 流式解析 → SSE 帧 → 落库」整条链路，以及用户之间的隔离。

假服务只在本机 127.0.0.1 随机端口，不校验凭证；api_key 用明显的占位串，
不涉及任何真实凭证，也不打印任何请求头。
"""

from __future__ import annotations

import json
import os
import socket
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def inject_env() -> None:
    """从 start-backend.bat 取 DB_PASSWORD / JWT_SECRET，只进环境变量，绝不打印。"""
    bat = ROOT.parent / "start-backend.bat"
    if not bat.exists():
        return
    for raw in bat.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        for key in ("DB_PASSWORD", "JWT_SECRET"):
            pre = f"set {key}="
            if line.lower().startswith(pre.lower()) and not os.environ.get(key):
                os.environ[key] = line[len(pre):].strip().strip('"')


inject_env()

import ai_client  # noqa: E402
import models  # noqa: E402
from database import SessionLocal, migrate  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402
from security import create_token, hash_password  # noqa: E402
from sqlalchemy import delete, inspect, select, text  # noqa: E402

PASS, FAIL = "[PASS]", "[FAIL]"
results: list[tuple[bool, str]] = []
TAG = f"t14_{int(time.time())}"
DELTA = ["你", "的", "进度"]
FAKE_KEY = "sk-local-selftest-placeholder"


def check(ok: bool, label: str, extra: str = "") -> bool:
    results.append((bool(ok), label))
    print(f"{PASS if ok else FAIL} {label}" + (f"\n       {extra}" if extra else ""))
    return bool(ok)


# ---------------- 假 OpenAI 兼容服务 ----------------
class Fake:
    scenario = "ok"           # ok / no_tool / unknown_tool
    decide_calls: list[dict] = []
    stream_calls: list[dict] = []


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # 不写任何请求内容到日志
        pass

    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self._json(400, {"error": "bad"})
            return

        auth = self.headers.get("Authorization", "")
        rec = {
            "path": self.path,
            "model": payload.get("model"),
            "auth_tail": auth[-8:] if auth else "",
            "has_tools": "tools" in payload,
            "messages": payload.get("messages", []),
        }

        if payload.get("stream"):
            Fake.stream_calls.append(rec)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            for i, piece in enumerate(DELTA):
                chunk = {
                    "id": f"f{i}",
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}],
                }
                self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            self.close_connection = True
            return

        Fake.decide_calls.append(rec)
        if Fake.scenario == "no_tool":
            calls = []  # 模型没调工具就想直接答个人数据问题
        elif Fake.scenario == "unknown_tool":
            calls = [{"id": "u1", "function": {"name": "drop_everything", "arguments": "{}"}}]
        else:
            calls = [{"id": "c1", "function": {"name": "list_checkins", "arguments": "{}"}}]
        self._json(200, {"choices": [{"message": {"role": "assistant", "tool_calls": calls}}]})


fake_srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=fake_srv.serve_forever, daemon=True).start()
FAKE_BASE = f"http://127.0.0.1:{fake_srv.server_address[1]}/v1"

client = TestClient(app)
created_users: list[int] = []
created_cfgs: list[int] = []


def mk_user(tag: str) -> tuple[int, str]:
    db = SessionLocal()
    try:
        u = models.User(
            username=f"{TAG}_{tag}",
            password_hash=hash_password("Selftest#2026"),
            role="user",
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        created_users.append(u.id)
        return u.id, create_token(u.id, u.username, "user")
    finally:
        db.close()


def mk_cfg(user_id: int, model: str, *, is_default=True) -> int:
    db = SessionLocal()
    try:
        c = models.UserModelConfig(
            user_id=user_id, name=f"{TAG} 个人配置", provider="local-fake",
            base_url=FAKE_BASE, model=model, api_key=FAKE_KEY,
            temperature=0.2, max_tokens=256, is_default=is_default, is_active=True,
            note="selftest",
        )
        db.add(c)
        db.commit()
        db.refresh(c)
        created_cfgs.append(c.id)
        return c.id
    finally:
        db.close()


def stream(token: str, content: str) -> tuple[list[dict], str]:
    """发一轮聊天，返回 (SSE 事件列表, 拼起来的原文)。"""
    h = {"Authorization": f"Bearer {token}"}
    r = client.post("/api/chat/sessions", json={"title": f"{TAG} 会话"}, headers=h)
    sid = r.json()["id"]
    with client.stream(
        "POST", f"/api/chat/sessions/{sid}/messages/stream",
        json={"content": content}, headers=h,
    ) as resp:
        raw = "".join(resp.iter_text())
    events = []
    for block in raw.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                try:
                    events.append(json.loads(line[6:]))
                except ValueError:
                    pass
    return events, raw


def ev_text(events: list[dict]) -> str:
    return "".join(e.get("content", "") for e in events if e.get("type") == "delta")


def ev_err(events: list[dict]) -> str:
    return " ".join(e.get("message", "") for e in events if e.get("type") == "error")


# ================= 1. 品牌 =================
print("\n--- 1. 品牌统一（知页 StudyLeaf）---")
check(app.title == "知页 StudyLeaf API", "FastAPI 标题为「知页 StudyLeaf API」", app.title)
docs = client.get("/docs")
check(docs.status_code == 200 and "知页 StudyLeaf" in docs.text, "/docs 页面标题含品牌名")
dist = ROOT.parent / "frontend" / "dist"
check((dist / "favicon.ico").exists(), "frontend/dist/favicon.ico 存在（打包进静态资源）")
check((ROOT.parent / "branding" / "zhijie.ico").exists(), "branding/zhijie.ico 存在（exe 图标源）")
html = (dist / "index.html").read_text(encoding="utf-8", errors="ignore")
check("知页 StudyLeaf" in html and "favicon.ico" in html, "构建产物 index.html 含品牌名与 favicon")
bundle = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in (dist / "assets").glob("*.js"))
check("StudyLeaf" in bundle, "前端 bundle 含 StudyLeaf 文案")
check("AI 学习计划助手" not in html, "构建产物不再出现旧品牌字样")

# ================= 2. 迁移幂等 =================
print("\n--- 2. 旧库迁移幂等与外键 ---")
migrate()
migrate()  # 连跑两次，第二次必须无副作用
insp = inspect(models.engine) if hasattr(models, "engine") else None
db = SessionLocal()
try:
    names = set(inspect(db.get_bind()).get_table_names())
    check({"sp_chat_session", "sp_chat_message", "sp_user_model_config"} <= names,
          "聊天表与个人配置表在旧库中已存在", f"共 {len(names)} 张表")
    fk_rows = db.execute(text(
        "SELECT TABLE_NAME, CONSTRAINT_NAME, DELETE_RULE FROM information_schema.REFERENTIAL_CONSTRAINTS "
        "WHERE CONSTRAINT_SCHEMA = DATABASE()"
    )).all()
    rules = {(r[0], r[1]): r[2] for r in fk_rows}
    check(any(t == "sp_goal" and c == "fk_sp_goal_direction" and v == "RESTRICT" for (t, c), v in rules.items()),
          "sp_goal.direction_id 外键存在且 RESTRICT")
    check(any(t == "sp_material" and c == "fk_sp_material_category" and v == "RESTRICT" for (t, c), v in rules.items()),
          "sp_material.category_id 外键存在且 RESTRICT")
    check(any(t == "sp_chat_message" and v == "CASCADE" for (t, c), v in rules.items()),
          "sp_chat_message 对会话/用户按 CASCADE 清理")
    check(any(t == "sp_user_model_config" and v == "CASCADE" for (t, c), v in rules.items()),
          "sp_user_model_config 随用户 CASCADE")
    dup = db.execute(text(
        "SELECT COUNT(*) FROM (SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
        "WHERE CONSTRAINT_SCHEMA=DATABASE() AND CONSTRAINT_TYPE='FOREIGN KEY' "
        "GROUP BY CONSTRAINT_NAME HAVING COUNT(*)>1) x"
    )).scalar()
    check(dup == 0, "没有重复外键（迁移可重复执行）", f"重复 {dup}")
finally:
    db.close()

# ================= 3. 个人配置生效链路 =================
print("\n--- 3. 个人配置 → 真实请求（本地假服务）---")
uid_a, tok_a = mk_user("a")
uid_b, tok_b = mk_user("b")
mk_cfg(uid_a, "fake-personal-A")

r = client.get("/api/user-models", headers={"Authorization": f"Bearer {tok_a}"})
rows = r.json()
check(r.status_code == 200 and len(rows) == 1, "A 的配置列表只看到自己的 1 条")
check(rows and rows[0]["api_key"]["configured"] is True and FAKE_KEY not in json.dumps(rows),
      "接口只回「已配置」，不回明文 Key")

Fake.scenario = "ok"
Fake.decide_calls.clear()
Fake.stream_calls.clear()
events, raw = stream(tok_a, "我这周打卡了几次？")
types = [e.get("type") for e in events]
check("done" in types and "persisted" in types, "A 收到 done + persisted 帧", str(types))
check(any(c["model"] == "fake-personal-A" for c in Fake.decide_calls),
      "请求用的是 A 的个人配置模型名", str([c["model"] for c in Fake.decide_calls]))
check(all(c["auth_tail"] == FAKE_KEY[-8:] for c in Fake.decide_calls + Fake.stream_calls),
      "请求头带的是 A 的个人 Key（按 Token 取，前端无法指定）")
check(Fake.decide_calls and Fake.decide_calls[0]["path"].endswith("/v1/chat/completions"),
      "地址拼接正确，没有重复 /v1", Fake.decide_calls[0]["path"] if Fake.decide_calls else "")

# 工具结果回填
msgs = Fake.stream_calls[0]["messages"] if Fake.stream_calls else []
asst = [m for m in msgs if m.get("role") == "assistant" and m.get("tool_calls")]
tools = [m for m in msgs if m.get("role") == "tool"]
check(bool(asst) and bool(tools), "第二次请求按 OpenAI 协议回填了 assistant(tool_calls) 与 tool 消息")
check(bool(tools) and tools[0].get("tool_call_id") == "c1", "tool 消息带正确 tool_call_id")
tool_payload = tools[0].get("content", "") if tools else ""
check("checkin_count" in tool_payload and "completion_rate" in tool_payload,
      "工具结果含真实打卡统计（不是只有总数）", tool_payload[:120])
check(ev_text(events) == "".join(DELTA), "流式 delta 顺序完整", ev_text(events))

# ================= 4. 用户隔离 =================
print("\n--- 4. 用户隔离 ---")
Fake.decide_calls.clear()
Fake.stream_calls.clear()
events_b, _ = stream(tok_b, "我这周打卡了几次？")
types_b = [e.get("type") for e in events_b]
check("error" in types_b and "done" not in types_b, "B 未配置个人模型 → 明确未配置，不冒充回答", str(types_b))
check(not Fake.decide_calls and not Fake.stream_calls, "B 的请求没有打到 A 的配置（无跨用户）")
r = client.get(f"/api/user-models/{created_cfgs[0]}", headers={"Authorization": f"Bearer {tok_b}"})
check(r.status_code in (403, 404), "B 读不到 A 的配置", f"HTTP {r.status_code}")
r = client.delete(f"/api/user-models/{created_cfgs[0]}", headers={"Authorization": f"Bearer {tok_b}"})
check(r.status_code in (403, 404), "B 删不掉 A 的配置", f"HTTP {r.status_code}")

# ================= 5. 聊天可信度 =================
print("\n--- 5. 聊天不编造 ---")
Fake.scenario = "no_tool"
events_nt, _ = stream(tok_a, "我的学习目标进度怎么样？")
text_nt = ev_text(events_nt) + " " + ev_err(events_nt)
check("无法读取" in text_nt, "模型不调工具时，服务端明确说无法读取而不是自由发挥", text_nt[:100])

Fake.scenario = "unknown_tool"
events_ut, _ = stream(tok_a, "帮我看看我的任务")
check("无法读取" in (ev_text(events_ut) + ev_err(events_ut) + json.dumps(events_ut, ensure_ascii=False)),
      "模型要求未注册工具时被拒绝并明确说明", (ev_text(events_ut) + ev_err(events_ut))[:100])

Fake.scenario = "ok"
events_ok, _ = stream(tok_a, "我有多少任务？")
check(ev_text(events_ok) == "".join(DELTA), "正常工具链路仍能给出回答（不误伤）")

# ================= 6. 会话历史持久化（重启后仍可读） =================
print("\n--- 6. 历史持久化 ---")
h = {"Authorization": f"Bearer {tok_a}"}
sessions = client.get("/api/chat/sessions", headers=h).json()
total = 0
for s_ in sessions:
    total += len(client.get(f"/api/chat/sessions/{s_['id']}/messages", headers=h).json())
sid = sessions[-1]["id"]
msgs = client.get(f"/api/chat/sessions/{sid}/messages", headers=h).json()
check(total >= 8 and len(msgs) >= 2, "各会话都保留了问答消息", f"总计 {total} 条，最后一个会话 {len(msgs)} 条")
check(all(m.get("content") for m in msgs), "没有空内容的助手消息")
db = SessionLocal()
try:
    cnt = db.scalar(select(models.ChatMessage).where(models.ChatMessage.session_id == sid))
    db_cnt = len(db.scalars(select(models.ChatMessage).where(models.ChatMessage.session_id == sid)).all())
    check(db_cnt == len(msgs), "接口条数与库里一致（新连接可读，重启不丢）", f"{db_cnt}")
finally:
    db.close()

# ================= 清理 =================
db = SessionLocal()
try:
    if created_cfgs:
        db.execute(delete(models.UserModelConfig).where(models.UserModelConfig.id.in_(created_cfgs)))
    for uid in created_users:
        sids = [s.id for s in db.scalars(
            select(models.ChatSession).where(models.ChatSession.user_id == uid)).all()]
        if sids:
            db.execute(delete(models.ChatMessage).where(models.ChatMessage.session_id.in_(sids)))
            db.execute(delete(models.ChatSession).where(models.ChatSession.id.in_(sids)))
    if created_users:
        db.execute(delete(models.User).where(models.User.id.in_(created_users)))
    db.commit()
finally:
    db.close()

ok_n = sum(1 for ok, _ in results if ok)
bad = [lb for ok, lb in results if not ok]
print(f"\n{'='*64}\n结果：{ok_n}/{len(results)} 通过")
if bad:
    print("失败项：")
    for b in bad:
        print("  -", b)
print("=" * 64)
sys.exit(0 if not bad else 1)

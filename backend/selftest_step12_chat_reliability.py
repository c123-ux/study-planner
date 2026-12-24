"""第十二阶段自测：聊天可信度 + SSE / 消息 / 会话可靠性。

跑法：
    cd backend
    ..\\.venv\\Scripts\\python.exe selftest_step12_chat_reliability.py

重要说明：
    这里的假 OpenAI 兼容服务只用来验证「协议与代码路径」（SSE 事件形状、
    delta 顺序、工具调用后的第二次模型请求、认证失败、网络错误等），
    它不是真实模型，也不代表真实模型的效果。未配置 Key 分支同样只是路径验证。

覆盖（≥18 项断言）：
    A. 工具白名单 / 参数校验 / 归属隔离 / 真实统计 / 数据量上限
    B. SSE：meta/tool/delta/done/error/persisted 事件形状与顺序
    C. 失败收口：工具决策失败、无工具问个人数据、未注册工具、越权参数、
       认证失败、网络错误、未配置 Key、空回答 → 均不落误报成功的助手消息
    D. 客户端取消/断开 → 落 mode=cancelled，可安全重试
    E. 持久化：TestClient 重建 app（不删库）后历史仍在；会话归属隔离

不写任何 Key/凭证到文件或日志；DB_PASSWORD 从 start-backend.bat 注入进程环境。
"""

import asyncio
import json
import os
import re
import socket
import struct
import sys
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))


def inject_db_password() -> None:
    bat = PROJECT_DIR / "start-backend.bat"
    m = re.search(r"^set DB_PASSWORD=(.*)$", bat.read_text(encoding="utf-8", errors="ignore"), re.M)
    if not m:
        raise RuntimeError("start-backend.bat 里找不到 DB_PASSWORD 行")
    os.environ["DB_PASSWORD"] = m.group(1).strip()


inject_db_password()  # 必须在 import config / main 之前

import ai_client  # noqa: E402
import models  # noqa: E402
from database import SessionLocal, migrate  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.responses import StreamingResponse as RealStreamingResponse  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402
from routers import auth as auth_router  # noqa: E402
from routers import chat as chat_router  # noqa: E402
from schemas import ChatSendIn  # noqa: E402
from security import create_token  # noqa: E402
from sqlalchemy import delete, select  # noqa: E402

PASS, FAIL = "[PASS]", "[FAIL]"
results: list[tuple[bool, str]] = []
TAG = f"t12_{int(time.time())}"
DELTA_TEXT = ["进", "度", "正常"]


def check(ok: bool, label: str, extra: str = "") -> bool:
    results.append((bool(ok), label))
    print(f"{PASS if ok else FAIL} {label}" + (f"\n       {extra}" if extra else ""))
    return bool(ok)


# ---------------- 假 OpenAI 兼容服务（协议/路径验证，不是真实模型） ----------------


class FakeState:
    scenario = "ok"
    calls: list[dict] = []


class FakeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # 不记录任何请求内容，避免把凭证写进日志
        pass

    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _sse(self, chunks: list[str], done: bool = True) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        for i, piece in enumerate(chunks):
            data = {
                "id": f"fake-{i}",
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}],
            }
            self.wfile.write(("data: " + json.dumps(data) + "\n\n").encode("utf-8"))
            self.wfile.flush()
        if done:
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        self.close_connection = True

    def _reset(self) -> None:
        # SO_LINGER=0 → RST，让 httpx 抛网络异常，验证失败收口路径
        self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        self.connection.close()

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, TypeError):
            self._json(400, {"error": "bad request"})
            return

        streaming = bool(payload.get("stream"))
        FakeState.calls.append({
            "stream": streaming,
            "has_tools": "tools" in payload,
            "messages": payload.get("messages", []),
        })
        sc = FakeState.scenario

        if streaming:
            if sc == "stream_401":
                self._json(401, {"error": "invalid api key"})
            elif sc == "stream_500":
                self._json(500, {"error": "boom"})
            elif sc == "stream_network":
                self._sse(["半句"], done=False)  # 发一半就 RST
                self._reset()
                return
            elif sc == "empty_stream":
                self._sse([], done=True)
            else:
                self._sse(DELTA_TEXT, done=True)
            return

        # ---- 非流式：工具决策 ----
        if sc == "decide_network":
            self._reset()
            return
        if sc == "decide_401":
            self._json(401, {"error": "invalid api key"})
            return
        if sc == "decide_500":
            self._json(500, {"error": "boom"})
            return

        calls = []
        if sc == "ok":
            calls = [{"id": "c1", "function": {"name": "list_checkins", "arguments": "{}"}}]
        elif sc == "extra_arg":
            calls = [{
                "id": "c2",
                "function": {"name": "list_goals", "arguments": json.dumps({"user_id": 999})},
            }]
        elif sc == "unknown_tool":
            calls = [{"id": "c3", "function": {"name": "drop_all", "arguments": "{}"}}]
        self._json(200, {"choices": [{"message": {"role": "assistant", "tool_calls": calls}}]})


fake_server = ThreadingHTTPServer(("127.0.0.1", 0), FakeHandler)
threading.Thread(target=fake_server.serve_forever, daemon=True).start()
FAKE_BASE = f"http://127.0.0.1:{fake_server.server_address[1]}/v1"

_real_resolve = ai_client.resolve_model_config
_real_mock = ai_client.is_mock_mode
# api_key 只填一个占位字符：假服务不校验凭证，这里不放任何真实 Key/凭证
_fake_cfg = ai_client.ModelRuntimeConfig(
    FAKE_BASE, "fake-protocol-model", "x", 0, 256, "fake", "selftest"
)
# 只改进程内引用；不落库、不写文件、不打印任何凭证
ai_client.resolve_model_config = lambda db=None, **kwargs: _fake_cfg
ai_client.is_mock_mode = lambda cfg=None: False

migrate()
client = TestClient(app)
client.__enter__()

with SessionLocal() as db:
    users = []
    for suffix in ("a", "b"):
        u = models.User(username=f"{TAG}_{suffix}", password_hash="not-used", role="user", is_active=True)
        db.add(u)
        users.append(u)
    db.commit()
    for u in users:
        db.refresh(u)
    UA, UB = users[0].id, users[1].id
    token_a = create_token(UA, f"{TAG}_a", "user")
    token_b = create_token(UB, f"{TAG}_b", "user")
    HA = {"Authorization": f"Bearer {token_a}"}
    HB = {"Authorization": f"Bearer {token_b}"}

    ga = models.Goal(user_id=UA, title=f"{TAG} 目标A", status="active", daily_minutes=60)
    gb = models.Goal(user_id=UB, title=f"{TAG} 目标B", status="active", daily_minutes=30)
    db.add_all([ga, gb])
    db.commit()
    db.refresh(ga)
    db.refresh(gb)
    GA, GB = ga.id, gb.id

    pa = models.Plan(user_id=UA, goal_id=GA, title=f"{TAG} 计划A")
    pb = models.Plan(user_id=UB, goal_id=GB, title=f"{TAG} 计划B")
    db.add_all([pa, pb])
    db.commit()
    db.refresh(pa)
    db.refresh(pb)

    ta1 = models.Task(user_id=UA, goal_id=GA, plan_id=pa.id, day_index=1,
                      title=f"{TAG} 任务1", est_minutes=30, status="done")
    ta2 = models.Task(user_id=UA, goal_id=GA, plan_id=pa.id, day_index=2,
                      title=f"{TAG} 任务2", est_minutes=30, status="pending")
    tb = models.Task(user_id=UB, goal_id=GB, plan_id=pb.id, day_index=1,
                     title=f"{TAG} B的任务", est_minutes=30, status="done")
    db.add_all([ta1, ta2, tb])
    db.commit()
    db.refresh(ta1)
    db.refresh(ta2)
    db.refresh(tb)

    now = datetime.now()
    db.add(models.Checkin(user_id=UA, task_id=ta1.id, checkin_at=now, note="A 打卡"))
    db.add(models.Checkin(user_id=UB, task_id=tb.id, checkin_at=now, note="B 打卡"))
    db.add(models.Material(user_id=UA, goal_id=GA, filename=f"{TAG} A资料.txt", file_type="txt",
                           file_path="not-used", content_text="甲" * 5000, parsed=True))
    db.add(models.Material(user_id=UB, goal_id=GB, filename=f"{TAG} B资料.txt", file_type="txt",
                           file_path="not-used", content_text="乙" * 100, parsed=True))
    db.commit()

    MA = db.scalar(select(models.Material).where(models.Material.user_id == UA))
    MB = db.scalar(select(models.Material).where(models.Material.user_id == UB))
    MA_ID, MB_ID = MA.id, MB.id

    # 上限测试：再塞 55 个目标
    db.add_all([
        models.Goal(user_id=UA, title=f"{TAG} 批量{i}", status="active", daily_minutes=10)
        for i in range(55)
    ])
    db.commit()


def tool(name: str, args: dict | None = None, uid: int = UA) -> str:
    with SessionLocal() as db:
        return chat_router.run_tool(db, uid, name, args or {})


def as_obj(text: str) -> dict:
    return json.loads(text)


def sse_frames(text: str) -> list[dict]:
    frames = []
    for block in text.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                frames.append(json.loads(line[6:]))
    return frames


def new_session(headers: dict = HA, title: str = "可靠性测试") -> int:
    r = client.post("/api/chat/sessions", headers=headers, json={"title": f"{TAG} {title}"})
    assert r.status_code == 201, r.text[:300]
    return r.json()["id"]


def send(sid: int, content: str, headers: dict = HA):
    FakeState.calls.clear()
    return client.post(
        f"/api/chat/sessions/{sid}/messages/stream",
        headers=headers,
        json={"content": content},
    )


def last_assistant(sid: int) -> models.ChatMessage | None:
    with SessionLocal() as db:
        return db.scalars(
            select(models.ChatMessage)
            .where(models.ChatMessage.session_id == sid, models.ChatMessage.role == "assistant")
            .order_by(models.ChatMessage.id.desc())
        ).first()


print("=" * 72)
print("第十二阶段自测：聊天可信度 + SSE/消息/会话可靠性")
print("说明：假 OpenAI 服务仅验证协议与代码路径，不是真实模型效果。")
print("=" * 72)

# ---------------- A. 工具层 ----------------
print("\n[A] 工具白名单 / 参数校验 / 归属隔离 / 统计 / 限量")

check(len(chat_router.TOOL_NAMES) == 6, "A1 工具白名单共 6 个（含 summarize_progress）",
      ",".join(sorted(chat_router.TOOL_NAMES)))
check("error" in as_obj(tool("drop_all")), "A2 未注册工具被拒绝")

goals = as_obj(tool("list_goals"))["goals"]
check(all(g["id"] != GB for g in goals) and any(g["id"] == GA for g in goals),
      "A3 list_goals 仅返回当前用户目标")
check("error" in as_obj(tool("list_tasks", {"goal_id": GB})), "A4 list_tasks 拒绝他人 goal_id")
check("error" in as_obj(tool("list_tasks", {"user_id": UB})), "A5 list_tasks 拒绝前端 user_id")

stats = as_obj(tool("list_checkins"))
check(all(k in stats for k in ("by_goal", "by_date", "by_task_status", "recent_7_days", "details")),
      "A6 list_checkins 含按目标/日期/任务完成情况/近7天统计")
check(stats["task_total"] == 2 and stats["task_done"] == 1 and stats["completion_rate"] == 50.0
      and all(t["goal_id"] != GB for t in stats["details"]),
      "A7 list_checkins 完成率正确且不含其他用户数据",
      f"total={stats['task_total']} done={stats['task_done']} rate={stats['completion_rate']}")
check(len(stats["recent_7_days"]) == 7, "A8 最近 7 天打卡按日期补全")

check("error" in as_obj(tool("read_material_excerpt", {"material_id": MB_ID})),
      "A9 read_material_excerpt 拒绝他人资料")
ex = as_obj(tool("read_material_excerpt", {"material_id": MA_ID, "max_chars": 1200}))
check(len(ex["excerpt"]) == 1200 and ex["truncated"] is True,
      "A10 资料摘录按 max_chars 截断")
ex2 = as_obj(tool("read_material_excerpt", {"material_id": MA_ID, "max_chars": 99999}))
check("error" in ex2, "A11 max_chars 越界被拒绝")
check("error" in as_obj(tool("read_material_excerpt", {"material_id": MA_ID, "goal_id": GB})),
      "A12 摘录工具拒绝额外参数")

prog = as_obj(tool("summarize_progress"))
check(prog["completion_rate"] == 50.0 and prog["task_total"] == 2 and prog["checkin_count"] == 1,
      "A13 summarize_progress 返回真实统计")
bulk = as_obj(tool("list_goals"))
check(bulk["truncated"] is True and len(bulk["goals"]) == chat_router.MAX_TOOL_ROWS,
      "A14 工具明细上限 50 条并标记 truncated",
      f"total={bulk['total']} returned={len(bulk['goals'])}")

# ---------------- B/C. SSE 与失败收口 ----------------
print("\n[B/C] SSE 事件形状 / 顺序 / 工具二次请求 / 失败收口")

FakeState.scenario = "decide_500"
sid = new_session()
r = send(sid, "我的进度怎么样？")
fr = sse_frames(r.text)
check(r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream"),
      "B1 SSE 响应头为 text/event-stream")
check(any(f["type"] == "error" for f in fr) and not any(f["type"] == "delta" for f in fr),
      "B2 工具决策失败：error 帧且无 delta")
check("无法读取个人数据" in (last_assistant(sid).content or "") and last_assistant(sid).mode == "error",
      "B3 工具决策失败：落 error 状态，未伪造成功回答")

FakeState.scenario = "no_tool"
sid = new_session()
r = send(sid, "查一下我的打卡进度")
fr = sse_frames(r.text)
check(any(f["type"] == "error" for f in fr) and not any(f["type"] == "delta" for f in fr),
      "B4 模型不调工具却问个人数据 → error 帧、无 delta")
check("无法读取个人数据" in (last_assistant(sid).content or ""),
      "B5 明确提示『无法读取个人数据』，不猜测、不谎称查过")

FakeState.scenario = "extra_arg"
sid = new_session()
r = send(sid, "我的目标有哪些")
fr = sse_frames(r.text)
tools = [f for f in fr if f["type"] == "tool"]
check(bool(tools) and tools[0]["ok"] is False and any(f["type"] == "error" for f in fr),
      "B6 模型工具参数里塞 user_id 被服务端拒绝")

FakeState.scenario = "unknown_tool"
sid = new_session()
r = send(sid, "看看我的任务")
fr = sse_frames(r.text)
check(any(f["type"] == "error" for f in fr) and not any(f["type"] == "delta" for f in fr),
      "B7 未注册工具名被拒绝且禁止自由回答")

FakeState.scenario = "no_tool"
sid = new_session()
r = send(sid, "随便聊聊学习方法")
fr = sse_frames(r.text)
types = [f["type"] for f in fr]
check(types == ["meta", "delta", "delta", "delta", "done", "persisted"],
      "B8 无工具闲聊：meta/delta×3/done/persisted 事件顺序正确", str(types))
deltas = [f["content"] for f in fr if f["type"] == "delta"]
check(deltas == DELTA_TEXT, "B9 delta 顺序与假服务返回一致", str(deltas))
done = next(f for f in fr if f["type"] == "done")
check(done["content"] == "".join(DELTA_TEXT), "B10 done.content 与 delta 拼接一致")
check(len([c for c in FakeState.calls if c["stream"]]) == 1, "B11 闲聊只调一次流式模型")
msg = last_assistant(sid)
check(msg is not None and msg.mode == "real" and msg.content == "".join(DELTA_TEXT),
      "B12 成功回答落库 mode=real 且内容完整")

FakeState.scenario = "ok"
sid = new_session()
r = send(sid, "我最近打卡怎么样？")
fr = sse_frames(r.text)
types = [f["type"] for f in fr]
check(types[:2] == ["meta", "tool"] and types[-2:] == ["done", "persisted"]
      and sum(1 for t in types if t == "delta") == 3,
      "B13 工具路径事件形状 meta→tool→delta→done→persisted", str(types))
tool_frame = next(f for f in fr if f["type"] == "tool")
check(tool_frame["name"] == "list_checkins" and tool_frame["ok"] is True,
      "B14 tool 帧包含工具名与执行结果")
check(len(FakeState.calls) == 2 and FakeState.calls[0]["has_tools"] is True
      and FakeState.calls[1]["stream"] is True,
      "B15 工具调用后发生第二次（流式）模型请求")
second = FakeState.calls[1]["messages"]
tool_msgs = [m for m in second if m.get("role") == "tool"]
asst_calls = [m for m in second if m.get("role") == "assistant" and m.get("tool_calls")]
check(
    bool(tool_msgs)
    and all(m.get("tool_call_id") for m in tool_msgs)
    and bool(asst_calls)
    and any(
        "list_checkins" in json.dumps(m.get("tool_calls"), ensure_ascii=False)
        for m in asst_calls
    )
    and any(
        "checkin_count" in (m.get("content") or "") or "task_total" in (m.get("content") or "")
        for m in tool_msgs
    ),
    "B16 第二次请求按 OpenAI 协议回填 assistant.tool_calls + tool 真实结果（非编造）",
)
msg = last_assistant(sid)
check(msg is not None and msg.mode == "real" and "list_checkins" in (msg.tool_calls or ""),
      "B17 助手消息记录 tool_calls 审计信息")

with SessionLocal() as db:
    n = len(db.scalars(
        select(models.ChatMessage).where(models.ChatMessage.session_id == sid)
    ).all())
check(n == 2, "B18 一轮对话落 user + assistant 两条消息", f"count={n}")

FakeState.scenario = "decide_401"
sid = new_session()
r = send(sid, "我的目标")
fr = sse_frames(r.text)
check(any(f["type"] == "error" for f in fr) and last_assistant(sid).mode == "error",
      "C1 工具决策认证失败（401）→ error 帧、失败状态")

FakeState.scenario = "stream_401"
sid = new_session()
r = send(sid, "聊聊学习方法")
fr = sse_frames(r.text)
errs = [f for f in fr if f["type"] == "error"]
check(bool(errs) and ("认证失败" in errs[0]["message"] or "401" in errs[0]["message"]),
      "C2 流式认证失败（401）→ error 帧含认证失败原因", errs[0]["message"] if errs else "")
check(last_assistant(sid).mode == "error", "C3 流式认证失败不落成功消息")

FakeState.scenario = "decide_network"
sid = new_session()
r = send(sid, "我的进度")
fr = sse_frames(r.text)
check(any(f["type"] == "error" for f in fr) and last_assistant(sid).mode == "error",
      "C4 工具决策网络错误 → error 帧、失败状态")

FakeState.scenario = "stream_network"
sid = new_session()
r = send(sid, "聊聊学习方法")
fr = sse_frames(r.text)
check(any(f["type"] == "error" for f in fr) and not any(f["type"] == "done" for f in fr),
      "C5 流式网络中断 → error 帧且无 done")
check(last_assistant(sid).mode == "error", "C6 流式网络中断不落成功消息")

# 未配置 Key 分支：只验证路径，明确不是真实模型
ai_client.is_mock_mode = lambda cfg=None: True
FakeState.scenario = "ok"
sid = new_session()
r = send(sid, "聊聊学习方法")
fr = sse_frames(r.text)
check(any(f["type"] == "error" and f.get("mode") == "unconfigured" for f in fr),
      "C7 未配置 Key → error(mode=unconfigured)，仅路径验证非真实模型",
      "本地假服务 + mock 分支，不代表真实模型效果")
check(last_assistant(sid).mode == "unconfigured", "C8 未配置 Key 落 unconfigured 状态")
ai_client.is_mock_mode = lambda cfg=None: False

FakeState.scenario = "empty_stream"
sid = new_session()
r = send(sid, "我的打卡情况")
fr = sse_frames(r.text)
check(any(f["type"] == "error" for f in fr) and not any(f["type"] == "done" for f in fr),
      "C9 有工具数据但模型空回答 → error，不落空的成功消息")

# ---------------- D. 取消 / 断开 ----------------
print("\n[D] 客户端取消与断开")

def generator_for(sid: int, content: str):
    """直接拿路由内部生成器，模拟客户端 close()，验证 GeneratorExit 收口。"""
    captured: dict = {}
    orig = chat_router.StreamingResponse

    def capture(gen, *a, **kw):
        captured["gen"] = gen
        return orig(gen, *a, **kw)

    chat_router.StreamingResponse = capture
    db = SessionLocal()
    try:
        u = db.get(models.User, UA)
        chat_router.stream_message(
            sid, ChatSendIn(content=content), db, u
        )
        return captured["gen"], db
    except Exception:
        db.close()
        raise
    finally:
        chat_router.StreamingResponse = orig


sid = new_session()
FakeState.scenario = "no_tool"
gen, db = generator_for(sid, "随便聊聊")
first = next(gen)  # meta
gen.close()        # 客户端取消
db.close()
m = last_assistant(sid)
check(m is not None and m.mode == "cancelled" and "取消" in (m.content or ""),
      "D1 客户端取消（meta 阶段）落 mode=cancelled，不误报成功",
      (m.content or "") if m else "no message")

sid = new_session()
FakeState.scenario = "ok"
gen, db = generator_for(sid, "我的进度如何")
got_delta = False
for _ in range(8):
    try:
        f = json.loads(next(gen)[6:].strip())
    except StopIteration:
        break
    if f.get("type") == "delta":
        got_delta = True
        break
gen.close()  # 中途断开
db.close()
m = last_assistant(sid)
check(got_delta and m is not None and m.mode == "cancelled",
      "D2 客户端中途断开（delta 阶段）落 mode=cancelled，可安全重试")

# ---------------- E. 持久化 / 隔离 ----------------
print("\n[E] 会话与消息持久化 / 归属隔离")

FakeState.scenario = "no_tool"
sid = new_session()
r = send(sid, "你好，聊两句")
check(r.status_code == 200 and any(f["type"] == "persisted" for f in sse_frames(r.text)),
      "E1 成功路径返回 persisted 帧与消息 id")
before = len(client.get(
    f"/api/chat/sessions/{sid}/messages", headers=HA
).json())

# 重建 app（不删库）：只挂 auth + chat 路由，验证历史仍在
app2 = FastAPI(title="restarted-app")
app2.include_router(auth_router.router)
app2.include_router(chat_router.router)
client2 = TestClient(app2)
r2 = client2.get(f"/api/chat/sessions/{sid}/messages", headers=HA)
check(r2.status_code == 200 and len(r2.json()) == before,
      "E2 重建 app 实例（不删库）后历史消息仍存在", f"before={before} after={len(r2.json()) if r2.status_code == 200 else 'n/a'}")
r3 = client2.get("/api/chat/sessions", headers=HA)
check(any(s["id"] == sid for s in r3.json()), "E3 重建 app 后会话列表仍在")

check(client.get(f"/api/chat/sessions/{sid}/messages", headers=HB).status_code == 404,
      "E4 B 用户读 A 的会话消息 → 404")
check(client.post(f"/api/chat/sessions/{sid}/messages/stream", headers=HB,
                  json={"content": "hi"}).status_code == 404,
      "E5 B 用户往 A 的会话发消息 → 404")
check(client.get(f"/api/chat/sessions/{sid}/messages").status_code == 401,
      "E6 无 Token 访问会话消息 → 401")
check(client.post(f"/api/chat/sessions/{sid}/messages/stream", headers=HA,
                  json={"content": ""}).status_code == 422,
      "E7 空消息被 schema 校验拒绝")

# ---------------- 汇总与清理 ----------------
print("\n" + "=" * 72)
passed = sum(1 for ok, _ in results if ok)
failed = len(results) - passed
print(f"总计 {len(results)} 项：PASS {passed} / FAIL {failed}")
if failed:
    for ok, label in results:
        if not ok:
            print(f"  FAILED → {label}")
print("=" * 72)

try:
    client.__exit__(None, None, None)
    client2.close()
    fake_server.shutdown()
    fake_server.server_close()
    ai_client.resolve_model_config = _real_resolve
    ai_client.is_mock_mode = _real_mock

    with SessionLocal() as db:
        ids = [UA, UB]
        # 叶子到根，避免外键顺序问题；User 表主键是 id 不是 user_id，单独删
        for model in (models.ChatMessage, models.ChatSession, models.Checkin, models.Task,
                      models.Plan, models.KnowledgePoint, models.Material, models.Goal):
            db.execute(delete(model).where(model.user_id.in_(ids)))
        db.execute(delete(models.User).where(models.User.id.in_(ids)))
        db.commit()
except Exception as exc:  # noqa: BLE001
    print(f"[清理警告] {type(exc).__name__}")

sys.exit(0 if failed == 0 else 1)

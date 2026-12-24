"""第 15 组自测：自定义模型配置体验（对应「修复自定义模型配置体验」任务）。

原则：
- 不 monkeypatch 任何解析函数；个人配置写进真实库，接口地址指向本进程内的
  假 OpenAI 兼容服务（127.0.0.1 随机端口）。
- 所有 Key 都是本脚本自己拼的占位串；假服务收到的 Key 只在内存里做相等比较，
  从不打印。真实 Agnes 的连通性不在这里测（要用用户已保存的 Key，另行在
  运行中的服务上验证，同样不回显）。

覆盖 12 类：默认为空 / 编辑留空仍可测 / 未保存 Key 明确失败不 mock /
用户间隔离 / 默认优先级与生效显示 / 打码·留空保留·清除 / 错误 Key 不泄漏 /
路径拼接 / 保存立即生效 / 普通用户碰不到管理员全局 / 四个 AI 入口用当前用户配置 /
Key 不进日志与聊天记录 / 前端无 DeepSeek 预填。
"""

from __future__ import annotations

import datetime
import json
import os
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

import models  # noqa: E402
from database import SessionLocal, engine  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402
from security import create_token, hash_password  # noqa: E402
from sqlalchemy import delete, text  # noqa: E402

PASS, FAIL = "[PASS]", "[FAIL]"
results: list[tuple[bool, str]] = []
TS = int(time.time())
TAG = f"t15_{TS}"
MODEL_A = f"uxA-{TS}"
# 三把占位 Key：全是他脚本自己拼的，不是任何真实凭证
K1 = f"sk-{TS}-alpha-0001"
K2 = f"sk-{TS}-beta-0002"
KW = "sk-wrongkey-fragment-t15-9999"
MARK = f"{TS}-beta"  # K2 里足够独特的片段，用来查「有没有被写进日志/聊天」


def check(ok: bool, label: str, extra: str = "") -> bool:
    results.append((bool(ok), label))
    print(f"{PASS if ok else FAIL} {label}" + (f"\n       {extra}" if extra else ""))
    return bool(ok)


def clean(s: str) -> str:
    """打印前抹掉 Key，防止断言失败时把 Key 带到输出里。"""
    for k in (K1, K2, KW):
        s = s.replace(k, "<KEY>")
    return s


# ---------------- 假 OpenAI 兼容服务 ----------------
class Fake:
    status = 200
    body_kind = "ok"  # ok / echo_key / model_missing / bad_json
    calls: list[dict] = []


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # 不写任何请求内容到日志
        pass

    def _send(self, code: int, raw: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            payload = {}
        auth = self.headers.get("Authorization", "")
        key = auth[7:] if auth.startswith("Bearer ") else auth
        Fake.calls.append({
            "path": self.path,
            "model": payload.get("model"),
            "key": key,  # 只在内存里比对，永不打印
            "stream": bool(payload.get("stream")),
            "tools": "tools" in payload,
        })

        if Fake.status != 200:
            if Fake.body_kind == "echo_key":
                # 模拟某些服务商：报错里把你提交的 Key 原样带回来
                err = {"message": f"Incorrect API key provided: {key}", "type": "invalid_request_error"}
            elif Fake.body_kind == "model_missing":
                err = {"message": f"The model `x` does not exist (key {key})", "code": "model_not_found"}
            else:
                err = {"message": "server error"}
            return self._send(Fake.status, json.dumps({"error": err}).encode(), "application/json")
        if Fake.body_kind == "bad_json":
            return self._send(200, b"<html>upstream broke</html>", "text/html")
        if payload.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            for i, piece in enumerate(["你", "完成", "了"]):
                chunk = {"id": f"f{i}", "object": "chat.completion.chunk",
                         "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}]}
                self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            self.close_connection = True
            return
        if "tools" in payload:
            msg = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "list_checkins", "arguments": "{}"}}]}
        else:
            msg = {"role": "assistant", "content": '{"ok": true}'}
        body = {"id": "f1", "object": "chat.completion", "model": payload.get("model"),
                "choices": [{"index": 0, "message": msg, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
        self._send(200, json.dumps(body).encode(), "application/json")


fake_srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=fake_srv.serve_forever, daemon=True).start()
PORT = fake_srv.server_address[1]
HOST = f"http://127.0.0.1:{PORT}"
FAKE_BASE = f"{HOST}/v1"

client = TestClient(app)
user_ids: list[int] = []
goal_ids: list[int] = []


def mk_user(tag: str) -> tuple[int, str]:
    db = SessionLocal()
    try:
        u = models.User(username=f"{TAG}_{tag}", password_hash=hash_password("t15-pw-placeholder"), role="user")
        db.add(u)
        db.commit()
        db.refresh(u)
        user_ids.append(u.id)
        return u.id, create_token(u.id, u.username, "user")
    finally:
        db.close()


def H(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def post_test(headers: dict, **body):
    return client.post("/api/user-models/test", headers=headers, json=body)


uid_a, tok_a = mk_user("a")
HA = H(tok_a)

try:
    # ================= 1. 新增默认：不替用户选 DeepSeek =================
    print("\n--- 1. 新增配置默认为空（后端不替用户选 DeepSeek）---")
    r = client.post("/api/user-models", headers=HA, json={
        "name": "A 的最小配置", "model": MODEL_A, "base_url": FAKE_BASE, "api_key": K1,
    })
    check(r.status_code == 201, "只填 名称/模型/地址/Key 就能新增", f"HTTP {r.status_code}")
    row = r.json()
    cfg_a = row["id"]
    check(row.get("provider") in (None, ""), "服务商不传就是空，不自动填 deepseek", str(row.get("provider")))
    check(row["is_default"] is False and row["is_active"] is True, "不自动设为默认，但默认启用")
    check(K1 not in r.text and row["api_key"]["configured"] is True, "列表回打码，不回明文")

    # ================= 2. 编辑留空 Key 仍可测试 =================
    print("\n--- 2. 编辑时 Key 留空 → 用这条配置已保存的 Key 真实测试 ---")
    Fake.calls.clear()
    r = post_test(HA, id=cfg_a, name="A 的最小配置", model=MODEL_A, base_url=FAKE_BASE)
    body = r.json()
    check(body["ok"] is True and body["mode"] == "real", "带 id、不带 Key → 真实测试成功", clean(r.text))
    check(len(Fake.calls) == 1 and Fake.calls[0]["key"] == K1, "请求用的就是已保存的那把 Key")
    check("已保存的 Key" in body["message"], "文案说明用的是已保存的 Key", body["message"])

    # ================= 3. 未保存 Key：明确失败，不 mock =================
    print("\n--- 3. 未保存的 Key（新增草稿没填 Key）→ 明确失败，不 mock、不借 Key ---")
    Fake.calls.clear()
    r = post_test(HA, name="草稿", model="m", base_url=FAKE_BASE)
    body = r.json()
    check(body["ok"] is False and body["mode"] == "unconfigured", "回 unconfigured，不冒充成功", clean(r.text))
    check(len(Fake.calls) == 0, "没有向任何接口发出请求")
    check("API Key" in body["message"], "提示里说明缺的是 Key", body["message"])

    # ================= 4. 输入新 Key：测试与保存都用新 Key =================
    print("\n--- 4. 填了新 Key → 测试用新 Key；保存后库里是密文 ---")
    Fake.calls.clear()
    r = post_test(HA, id=cfg_a, name="A 的最小配置", model=MODEL_A, base_url=FAKE_BASE, api_key=K2)
    body = r.json()
    check(body["ok"] is True and Fake.calls[0]["key"] == K2, "测试请求用的是新填的 Key，不是旧 Key")
    check("本次填写的 Key" in body["message"], "文案说明用的是本次填写的 Key", body["message"])
    r = client.put(f"/api/user-models/{cfg_a}", headers=HA, json={"api_key": K2})
    row = r.json()
    masked = row["api_key"]["masked"]
    check(r.status_code == 200 and K2 not in r.text and K1 not in r.text, "保存后接口只回打码", clean(r.text))
    with engine.connect() as conn:
        raw = conn.execute(text("SELECT api_key FROM sp_user_model_config WHERE id=:i"), {"i": cfg_a}).scalar()
    check(isinstance(raw, str) and raw.startswith("enc:v1:") and MARK not in raw, "库里的 Key 是 DPAPI 密文，不含明文")
    db = SessionLocal()
    try:
        obj = db.get(models.UserModelConfig, cfg_a)
        check(obj.api_key == K2, "后端读回时能正确解密")
    finally:
        db.close()

    # ================= 5. 用户间隔离 =================
    print("\n--- 5. 用户间隔离：B 碰不到 A 的配置，也借不到 A 的 Key ---")
    uid_b, tok_b = mk_user("b")
    HB = H(tok_b)
    Fake.calls.clear()
    r = post_test(HB, id=cfg_a, name="x", model=MODEL_A, base_url=FAKE_BASE)
    check(r.status_code == 404 and len(Fake.calls) == 0, "B 拿 A 的配置 id 来测 → 404，且没有发出请求", str(r.status_code))
    check(client.get("/api/user-models", headers=HB).json() == [], "B 的列表是空的")
    eff_b = client.get("/api/user-models/effective", headers=HB)
    check(eff_b.json()["source"] != "user" and "A 的最小配置" not in eff_b.text,
          "B 的「当前使用」里没有 A 的配置")
    check(client.put(f"/api/user-models/{cfg_a}", headers=HB, json={"name": "改名"}).status_code == 404, "B 改不了 A 的配置")
    check(client.delete(f"/api/user-models/{cfg_a}", headers=HB).status_code == 404, "B 删不了 A 的配置")
    check(client.post(f"/api/user-models/{cfg_a}/default", headers=HB).status_code == 404, "B 设不了 A 的配置为默认")
    check(client.get("/api/user-models").status_code == 401, "不带 Token → 401")

    # ================= 6. 默认优先级与「当前实际使用」 =================
    print("\n--- 6. 当前实际使用模型由后端算；只有显式设为使用中的个人配置才生效 ---")
    def row_of(cfg_id: int) -> dict:
        return next(r for r in client.get("/api/user-models", headers=HA).json() if r["id"] == cfg_id)

    eff = client.get("/api/user-models/effective", headers=HA).json()
    check(eff["source"] != "user" and eff["config_id"] is None,
          "只有「启用但没设为使用中」的配置 → 不会悄悄接管", str(eff["source"]))
    row_a = row_of(cfg_a)
    check(row_a["usage"] == "standby" and row_a["usage_label"] == "备用",
          "列表里这条标成「备用」（已启用、不在使用）", str(row_a.get("usage_label")))
    r = client.post(f"/api/user-models/{cfg_a}/default", headers=HA)
    check(r.status_code == 200, "显式「设为使用中」", str(r.status_code))
    eff = client.get("/api/user-models/effective", headers=HA).json()
    check(eff["source"] == "user" and eff["config_id"] == cfg_a, "设为使用中后 → 来源=个人默认", str(eff["source"]))
    check(eff["name"] == "A 的最小配置" and eff["model"] == MODEL_A, "显示的是这条配置的名称与完整模型名")
    check(eff["source_label"] == "个人默认" and eff["configured"] is True and eff["available"] is True, "来源标签与就绪状态正确")
    check(eff["base_url"] == f"{FAKE_BASE}/chat/completions", "接口地址是规范化后的完整端点", eff["base_url"])
    check(MARK not in json.dumps(eff) and "masked" not in eff, "生效信息里没有任何 Key 内容")
    client.put(f"/api/user-models/{cfg_a}", headers=HA, json={"is_active": False})
    eff2 = client.get("/api/user-models/effective", headers=HA).json()
    check(eff2["source"] in ("db", "env") and eff2["config_id"] is None, "停用后回退到系统级/环境变量", str(eff2["source"]))
    if eff2["source"] == "db":
        check(eff2["source_label"] == "管理员系统默认", "回退来源标成「管理员系统默认」", eff2["source_label"])
    else:
        check(eff2["source_label"] == "环境变量", "回退来源标成「环境变量」", eff2["source_label"])
    row_off = row_of(cfg_a)
    check(row_off["usage"] == "disabled" and row_off["is_default"] is False,
          "停用后这条是「已停用」，使用中标记已清掉", str(row_off.get("usage_label")))
    client.put(f"/api/user-models/{cfg_a}", headers=HA, json={"is_active": True})
    eff3 = client.get("/api/user-models/effective", headers=HA).json()
    check(eff3["source"] != "user" and eff3["config_id"] is None,
          "只重新启用 → 不自动恢复使用中（回到备用）", str(eff3["source"]))
    client.post(f"/api/user-models/{cfg_a}/default", headers=HA)
    eff3b = client.get("/api/user-models/effective", headers=HA).json()
    check(eff3b["source"] == "user" and eff3b["config_id"] == cfg_a, "再次「设为使用中」后立刻生效（不用重启）")

    # ================= 7. 打码 / 留空保留 / 清除 =================
    print("\n--- 7. 打码、留空保留、清除 ---")
    r = client.put(f"/api/user-models/{cfg_a}", headers=HA, json={"name": "A 的改名配置"})
    check(r.json()["api_key"]["masked"] == masked, "只改名字（不提交 Key）→ Key 原样保留")
    r = client.put(f"/api/user-models/{cfg_a}", headers=HA, json={"api_key": ""})
    check(r.json()["api_key"]["configured"] is True and r.json()["api_key"]["masked"] == masked, "提交空字符串 → 仍保留旧 Key")
    r = client.put(f"/api/user-models/{cfg_a}", headers=HA, json={"clear_api_key": True})
    check(r.json()["api_key"]["configured"] is False, "明确清除后 → 未配置")
    eff4 = client.get("/api/user-models/effective", headers=HA).json()
    check(eff4["source"] != "user" and eff4.get("config_id") is None and bool(eff4.get("note")),
          "清除使用中配置的 Key → 自动取消使用中并回退，回退来源同样明确显示缺 Key", eff4["note"])
    Fake.calls.clear()
    r = post_test(HA, id=cfg_a, name="A 的改名配置", model=MODEL_A, base_url=FAKE_BASE)
    check(r.json()["ok"] is False and r.json()["mode"] == "unconfigured" and len(Fake.calls) == 0,
          "没有 Key 的配置点测试 → 明确失败，不发请求", r.json()["message"])
    client.put(f"/api/user-models/{cfg_a}", headers=HA, json={"api_key": K2})
    # 新规则：清 Key 时「使用中」已自动取消，重新填 Key 不会自动恢复，必须显式再设
    eff_back = client.get("/api/user-models/effective", headers=HA).json()
    check(eff_back["source"] != "user", "重新填回 Key → 仍是备用，不自动恢复使用中", str(eff_back["source"]))
    client.post(f"/api/user-models/{cfg_a}/default", headers=HA)

    # ================= 8. 错误 Key：明确失败且不泄漏 =================
    print("\n--- 8. 错误的 Key / 各种失败：说清原因，且绝不带出 Key ---")
    draft = dict(name="草稿", model="m", base_url=FAKE_BASE, api_key=KW)

    def expect(status: int, kind: str, needle: str, label: str) -> None:
        Fake.status, Fake.body_kind = status, kind
        r = post_test(HA, **draft)
        b = r.json()
        leaked = KW in r.text or "wrongkey" in r.text or "9999" in r.text
        check(b["ok"] is False and b["mode"] == "real" and needle in b["message"] and not leaked,
              label, clean(b["message"]))

    expect(401, "echo_key", "认证", "401（上游报错里回显了 Key）→ 提示认证失败，文案里没有 Key")
    expect(402, "echo_key", "余额", "402 → 提示余额不足")
    expect(403, "echo_key", "权限", "403 → 提示 Key 没有该模型权限")
    expect(404, "model_missing", "模型名", "404（上游说模型不存在）→ 提示接口地址或模型名不对")
    expect(429, "echo_key", "限流", "429 → 提示限流")
    expect(500, "echo_key", "500", "500 → 带状态码，不带上游原文")
    expect(200, "bad_json", "格式异常", "上游返回非 JSON → 提示格式异常")
    Fake.status, Fake.body_kind = 200, "ok"

    r = post_test(HA, name="草稿", model="m", base_url="http://127.0.0.1:1/v1", api_key=KW)
    check(r.json()["ok"] is False and "网络请求失败" in r.json()["message"] and KW not in r.text,
          "连不上（端口不通）→ 提示网络请求失败", r.json()["message"])

    Fake.calls.clear()
    r = post_test(HA, id=cfg_a, name="A 的改名配置", model=MODEL_A, base_url="", api_key="")
    check(r.json()["mode"] == "unconfigured" and "接口地址" in r.json()["message"] and len(Fake.calls) == 0,
          "编辑时清空地址（已保存 Key）→ 提示先填地址，不把 Key 发往任何默认服务", r.json()["message"])
    r = post_test(HA, name="草稿", model="m", base_url="", api_key=KW)
    check(r.json()["mode"] == "unconfigured" and len(Fake.calls) == 0, "新增草稿不填地址 → 同样不发请求")
    client.put(f"/api/user-models/{cfg_a}", headers=HA, json={"base_url": ""})
    r_demoted = client.put(f"/api/user-models/{cfg_a}", headers=HA, json={"is_default": True, "base_url": ""})
    eff5 = client.get("/api/user-models/effective", headers=HA).json()
    check(eff5["source"] != "user" and eff5["config_id"] is None and eff5["base_url"] != "",
          "使用中的配置清空地址 → 不再可用，自动取消使用中并回退（不拿系统地址冒充）", str(eff5["source"]))
    check(r_demoted.status_code == 422 and "接口地址" in r_demoted.text,
          "地址为空却想「设为当前使用」→ 明确拒绝并点名接口地址")
    client.put(f"/api/user-models/{cfg_a}", headers=HA, json={"base_url": FAKE_BASE})
    client.post(f"/api/user-models/{cfg_a}/default", headers=HA)

    # ================= 9. 路径拼接 =================
    print("\n--- 9. 接口地址各种写法 → 都拼成恰好一次 /v1/chat/completions ---")
    for base, want in [
        (HOST, "/chat/completions"),
        (f"{HOST}/v1", "/v1/chat/completions"),
        (f"{HOST}/v1/", "/v1/chat/completions"),
        (f"{HOST}/v1/chat/completions", "/v1/chat/completions"),
    ]:
        Fake.calls.clear()
        r = post_test(HA, name="路径", model="m", base_url=base, api_key=KW)
        check(r.json()["ok"] is True and Fake.calls[-1]["path"] == want,
              f"{base[len(HOST):] or '/'} → {want}", str(Fake.calls[-1]["path"]))

    # ================= 10. 四个 AI 入口都用当前用户配置；日志无 Key =================
    print("\n--- 10. 聊天/知识点/计划/复盘 都用 A 此刻保存的配置 ---")
    today = datetime.date.today()
    r = client.post("/api/goals", headers=HA, json={
        "title": f"{TAG} 目标", "start_date": str(today),
        "end_date": str(today + datetime.timedelta(days=4)), "daily_minutes": 30,
    })
    gid = r.json()["id"]
    goal_ids.append(gid)
    db = SessionLocal()
    try:
        db.add(models.Material(user_id=uid_a, goal_id=gid, filename="note.txt", file_type="txt",
                               file_path="", content_text="Python 基础：变量、循环、函数、列表。", parsed=True))
        db.commit()
    finally:
        db.close()

    Fake.calls.clear()
    client.post("/api/knowledge/extract", headers=HA, json={"goal_id": gid, "replace": True})
    biz = [c for c in Fake.calls if not c["stream"] and not c["tools"]]
    check(any(c["key"] == K2 and c["model"] == MODEL_A for c in biz), "知识点提取的请求带的是 A 的 Key 和模型名")
    Fake.calls.clear()
    client.post("/api/plans/generate", headers=HA, json={"goal_id": gid, "days": 3, "replace": True})
    check(any(c["key"] == K2 and c["model"] == MODEL_A for c in Fake.calls), "计划生成的请求带的是 A 的 Key 和模型名")
    Fake.calls.clear()
    # 复盘要先有计划：假服务返回的不是真计划，这里直接补一条计划和任务，让复盘走到 AI 这一步
    db = SessionLocal()
    try:
        plan = models.Plan(user_id=uid_a, goal_id=gid, title=f"{TAG} 计划", source_summary="selftest",
                           ai_model=MODEL_A)
        db.add(plan)
        db.flush()
        db.add(models.Task(plan_id=plan.id, goal_id=gid, user_id=uid_a, day_index=1, task_date=today,
                           title="变量", content="读一节", acceptance="能说出 3 个例子", est_minutes=30,
                           status="pending"))
        db.commit()
    finally:
        db.close()
    client.post("/api/reviews/generate", headers=HA, json={"goal_id": gid})
    check(any(c["key"] == K2 and c["model"] == MODEL_A for c in Fake.calls), "复盘生成的请求带的是 A 的 Key 和模型名",
          clean(str([(c["model"], c["key"] == K2) for c in Fake.calls])))

    Fake.calls.clear()
    sid = client.post("/api/chat/sessions", headers=HA, json={"title": f"{TAG} 会话"}).json()["id"]
    with client.stream("POST", f"/api/chat/sessions/{sid}/messages/stream",
                       json={"content": "我最近打卡情况怎么样？"}, headers=HA) as resp:
        "".join(resp.iter_text())
    decide = [c for c in Fake.calls if c["tools"]]
    stream = [c for c in Fake.calls if c["stream"]]
    check(decide and all(c["key"] == K2 and c["model"] == MODEL_A for c in decide), "聊天的工具决策请求带的是 A 的 Key 和模型名")
    check(stream and all(c["key"] == K2 and c["model"] == MODEL_A for c in stream), "聊天的流式回答请求带的是 A 的 Key 和模型名")

    with engine.connect() as conn:
        pat = f"%{MARK}%"
        n_log = conn.execute(text(
            "SELECT COUNT(*) FROM sp_ai_call_log WHERE user_id=:u "
            "AND (prompt LIKE :p OR response LIKE :p OR error LIKE :p)"), {"u": uid_a, "p": pat}).scalar()
        n_chat = conn.execute(text(
            "SELECT COUNT(*) FROM sp_chat_message WHERE user_id=:u AND content LIKE :p"),
            {"u": uid_a, "p": pat}).scalar()
    check(n_log == 0, "AI 调用日志（提示词/返回/错误）里没有 Key", f"{n_log} 行命中")
    check(n_chat == 0, "聊天记录里没有 Key", f"{n_chat} 行命中")

    # 换成 B：B 没有个人配置 → A 的 Key 绝不会出现在 B 的请求里
    Fake.calls.clear()
    sid_b = client.post("/api/chat/sessions", headers=HB, json={"title": f"{TAG} B 会话"}).json()["id"]
    with client.stream("POST", f"/api/chat/sessions/{sid_b}/messages/stream",
                       json={"content": "你好"}, headers=HB) as resp:
        "".join(resp.iter_text())
    check(all(c["key"] != K2 and c["key"] != K1 for c in Fake.calls), "B 发起聊天时没有带上 A 的 Key")

    # ================= 11. 普通用户碰不到管理员全局配置 =================
    print("\n--- 11. 普通用户访问管理员全局配置 → 一律 404 ---")
    check(client.get("/api/admin/ai-models", headers=HA).status_code == 404, "GET /api/admin/ai-models")
    check(client.post("/api/admin/ai-models", headers=HA, json={"name": "x", "model": "y"}).status_code == 404, "POST /api/admin/ai-models")
    check(client.put("/api/admin/ai-models/1", headers=HA, json={"name": "x"}).status_code == 404, "PUT /api/admin/ai-models/1")
    check(client.delete("/api/admin/ai-models/1", headers=HA).status_code == 404, "DELETE /api/admin/ai-models/1")
    check(client.post("/api/admin/ai-models/test", headers=HA,
                      json={"name": "x", "model": "y", "base_url": FAKE_BASE}).status_code == 404, "POST /api/admin/ai-models/test")

    # ================= 12. 前端源码：没有 DeepSeek 预填 =================
    print("\n--- 12. 前端源码检查 ---")
    fe = ROOT.parent / "frontend" / "src"
    panel_files = ("components/userModelForm.ts", "components/UserModelPanel.vue", "views/SettingsView.vue")
    src = "".join((fe / p).read_text(encoding="utf-8") for p in panel_files if (fe / p).exists())
    model_view = fe / "views" / "AIModelView.vue"
    model_src = model_view.read_text(encoding="utf-8") if model_view.exists() else ""
    check("api.deepseek.com" not in src and "deepseek-chat" not in src, "个人配置页面源码里没有 DeepSeek 预填")
    check("ElMessageBox.confirm" in (src + model_src) and "清除" in src,
          "清除 Key 前有确认弹窗")
finally:
    # ---------------- 清理（只删本脚本自己造的数据） ----------------
    for g in goal_ids:
        try:
            client.delete(f"/api/goals/{g}", headers=HA, params={"preview": False})
        except Exception:  # noqa: BLE001
            pass
    db = SessionLocal()
    try:
        if user_ids:
            db.execute(delete(models.ChatMessage).where(models.ChatMessage.user_id.in_(user_ids)))
            db.execute(delete(models.ChatSession).where(models.ChatSession.user_id.in_(user_ids)))
            db.execute(delete(models.UserModelConfig).where(models.UserModelConfig.user_id.in_(user_ids)))
            db.execute(delete(models.AICallLog).where(models.AICallLog.user_id.in_(user_ids)))
            db.execute(delete(models.User).where(models.User.id.in_(user_ids)))
            db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        print(f"[清理] 有残留（{type(exc).__name__}）：标签 {TAG}")
    finally:
        db.close()
    fake_srv.shutdown()

passed = sum(1 for ok, _ in results if ok)
print()
print("=" * 56)
print(f"第 15 组：{passed}/{len(results)} 通过，{len(results) - passed} 失败")
sys.exit(0 if passed == len(results) else 1)

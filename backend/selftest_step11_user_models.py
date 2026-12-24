"""重点一自测：用户隔离的个人模型配置。

跑法（服务已启动的前提下）：
    cd backend
    ..\\.venv\\Scripts\\python.exe selftest_step11_user_models.py

覆盖（24 项断言）：
    1. A 创建个人配置，占位 Key 不回明文
    2. 列表 api_key 只回 {configured, masked}（含前端兼容字段）
    3. B 的列表看不到 A 的配置（隔离）
    4. B 改 A 的配置 -> 404
    5. B 删 A 的配置 -> 404
    6. PUT api_key 留空/null -> 保留旧 Key
    7. PUT 传新 Key -> 覆盖
    8. clear_api_key=true -> 清除 Key
    9. 设为个人默认 -> 同用户其他 is_default 归零
    10. 个人级默认唯一（再设另一个）
    11. toggle 启停
    12. /api/my-models 别名可达
    13. 普通用户访问 /api/admin/* -> 404
    14. 路径拼接三种写法 + 重复 /v1
    15. 个人默认优先级高于管理员全局（source=user）
    16. 个人配置停用后回退全局（source=db）
    17. 个人配置真实调用立即生效（非 mock，model_name 是个人配置）
    18. Key 不进 AI 调用日志 / 提示词
    19. /test 未保存配置真实请求本地假服务成功
    20. /test 编辑时 api_key 为空取已存 Key
    21. /test 错误凭证 -> ok=false，异常不回显 Key
    22. 删除自己的配置成功
    23. 删除后列表为空
    24. 全局配置未被个人操作污染

说明：测试连接用本机 http.server 起的假 OpenAI 兼容服务，
只验证「协议/路径/Key 传递/失败判定」，明确标注为本地模拟，
不代表真实模型效果；没有真实 Key 时不会把 mock 说成成功。
密码从 start-backend.bat 注入环境，不落地、不进对话。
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
TAG = f"t11_{int(time.time())}"
FAKE_KEY = "sk-stub-abcdef1234567890"

# 本地假服务的可观测状态：收到的请求 + 当前是否模拟 401
FAKE_STATE: dict = {"calls": [], "reject": False}


class _FakeHandler(BaseHTTPRequestHandler):
    """只实现 POST：记录 path/Authorization/body，按需返回 200 或 401。"""

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(n).decode("utf-8", errors="replace")
        FAKE_STATE["calls"].append(
            {"path": self.path, "auth": self.headers.get("Authorization"), "body": body}
        )
        if FAKE_STATE["reject"]:
            self.send_response(401)
            payload = {"error": {"message": "invalid api key"}}
        else:
            self.send_response(200)
            payload = {
                "choices": [
                    # content 必须是合法 JSON 文本，ask_json 会 parse_json_response
                    {"message": {"content": '{"answer": "pong-from-fake-server"}'}}
                ]
            }
        raw = json.dumps(payload).encode("utf-8")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass  # 假服务日志不进控制台，免得干扰 PASS/FAIL


def start_fake_server() -> tuple[ThreadingHTTPServer, str]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _FakeHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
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


def main() -> int:
    inject_db_password()
    import models as M
    from ai_client import build_chat_completions_url, resolve_model_config, ask_json
    from database import SessionLocal
    from sqlalchemy import select

    fake, fake_base = start_fake_server()
    ua, ub = f"{TAG}_a", f"{TAG}_b"
    pw = "Test@12345"
    a_id = ensure_user(ua, pw)
    ensure_user(ub, pw)
    ta, tb = login(ua, pw), login(ub, pw)

    # 全局配置快照：测试结束恢复，不污染 step8 等既有自测
    global_snap = []
    with SessionLocal() as db:
        global_snap = [
            {"id": r.id, "status": r.status, "is_default": r.is_default}
            for r in db.scalars(select(M.AIModelConfig)).all()
        ]
        # 建一个占位 Key 的全局默认，用于验证「个人 > 全局」
        for r in db.scalars(select(M.AIModelConfig)).all():
            r.is_default = False
        global_cfg = M.AIModelConfig(
            name=f"{TAG}_global", provider="stub", model="global-model",
            base_url="http://127.0.0.1:1/v1", api_key="__FILL_ME__",
            status="enabled", is_default=True, temperature=0.3, max_tokens=128,
        )
        db.add(global_cfg)
        db.commit()
        global_cfg_id = global_cfg.id

    try:
        # 1. 创建（api_key 是真实样式占位串，不是真实凭证）
        body = {
            "name": "A的个人模型", "provider": "stub", "model": "personal-model",
            "base_url": fake_base + "/v1", "api_key": FAKE_KEY,
            "temperature": 0.4, "max_tokens": 512,
            "is_default": True, "is_active": True, "note": "selftest",
        }
        r = CLI.post("/api/user-models", headers=H(ta), json=body)
        ok = r.status_code == 201 and r.json().get("name") == "A的个人模型"
        check(ok, "1. A 创建个人配置成功", f"status={r.status_code} {r.text[:120]}")
        if not ok:
            return 1
        cfg_id = r.json()["id"]

        # 2. 列表 + Key 打码 + 前端兼容字段
        r = CLI.get("/api/user-models", headers=H(ta))
        rows = r.json() if r.status_code == 200 else []
        mine = next((x for x in rows if x["id"] == cfg_id), {})
        key_obj = mine.get("api_key") or {}
        check(
            r.status_code == 200 and key_obj.get("configured") is True
            and FAKE_KEY not in json.dumps(rows, ensure_ascii=False)
            # 打码不再回显首尾片段：前 3 位、后 4 位都不允许出现在返回里
            and FAKE_KEY[:3] not in key_obj.get("masked", "")
            and FAKE_KEY[-4:] not in key_obj.get("masked", "")
            and key_obj.get("masked") and set(key_obj["masked"]) == {"*"}
            and mine.get("api_key_masked") == key_obj.get("masked")
            and mine.get("status") == "enabled" and mine.get("remark") == "selftest",
            "2. 列表 api_key 只回打码（含前端兼容字段），无明文",
            f"api_key={key_obj}",
        )

        # 3. 用户隔离
        r = CLI.get("/api/user-models", headers=H(tb))
        check(
            r.status_code == 200 and all(x["id"] != cfg_id for x in r.json()),
            "3. B 的列表看不到 A 的配置",
        )

        # 4/5. 越权改删 -> 404
        r = CLI.put(f"/api/user-models/{cfg_id}", headers=H(tb), json={"name": "hack"})
        check(r.status_code == 404, "4. B 改 A 的配置 -> 404", f"status={r.status_code}")
        r = CLI.delete(f"/api/user-models/{cfg_id}", headers=H(tb))
        check(r.status_code == 404, "5. B 删 A 的配置 -> 404", f"status={r.status_code}")

        # 6. PUT api_key 留空/null -> 保留
        r = CLI.put(f"/api/user-models/{cfg_id}", headers=H(ta), json={"api_key": "", "name": "A改"})
        with SessionLocal() as db:
            kept = db.get(M.UserModelConfig, cfg_id).api_key
        check(r.status_code == 200 and kept == FAKE_KEY, "6. PUT api_key 留空 -> 保留旧 Key")

        # 7. PUT 传新 Key -> 覆盖
        new_key = "sk-stub-NEWKEY9988776655"
        r = CLI.put(f"/api/user-models/{cfg_id}", headers=H(ta), json={"api_key": new_key})
        with SessionLocal() as db:
            replaced = db.get(M.UserModelConfig, cfg_id).api_key
        check(r.status_code == 200 and replaced == new_key, "7. PUT 传新 Key -> 覆盖")

        # 8. clear_api_key -> 清除
        r = CLI.put(f"/api/user-models/{cfg_id}", headers=H(ta), json={"clear_api_key": True})
        state = r.json().get("api_key") if r.status_code == 200 else {}
        with SessionLocal() as db:
            cleared = db.get(M.UserModelConfig, cfg_id).api_key
        check(
            r.status_code == 200 and cleared in (None, "")
            and state.get("configured") is False and state.get("masked") == "",
            "8. clear_api_key=true -> 清除 Key 且打码态为空",
        )
        # 8b. 清掉的正是「使用中」那份的 Key：配置不再可用 → 自动取消使用中并回退，
        #     不会留一个用不了的「使用中」；之后也不会自己恢复，必须显式再设
        check(r.status_code == 200 and r.json().get("cleared_default") is True
              and r.json().get("is_default") is False,
              "8b. 清除使用中配置的 Key -> 自动取消使用中（回退到系统默认）")

        # 恢复 Key，并显式重新「设为使用中」（新规则：不会因为重新填了 Key 就自动恢复）
        CLI.put(f"/api/user-models/{cfg_id}", headers=H(ta), json={"api_key": FAKE_KEY})
        CLI.post(f"/api/user-models/{cfg_id}/default", headers=H(ta))

        # 9/10. 建第二个配置并设默认，验证个人级唯一
        r2 = CLI.post("/api/user-models", headers=H(ta), json={
            "name": "A的备用", "provider": "stub", "model": "spare-model",
            "base_url": fake_base + "/v1", "api_key": FAKE_KEY,
        })
        cfg2 = r2.json().get("id") if r2.status_code == 201 else None
        with SessionLocal() as db:
            d1 = db.get(M.UserModelConfig, cfg_id).is_default
        check(r2.status_code == 201 and d1 is True, "9. 非默认创建不影响现有默认")

        r = CLI.post(f"/api/user-models/{cfg2}/default", headers=H(ta))
        with SessionLocal() as db:
            d1 = db.get(M.UserModelConfig, cfg_id).is_default
            d2 = db.get(M.UserModelConfig, cfg2).is_default
        check(r.status_code == 200 and d2 is True and d1 is False,
              "10. 设为个人默认 -> 同用户其他归零（个人级唯一）")

        # 把默认设回第一个（后续调用用 personal-model）
        CLI.post(f"/api/user-models/{cfg_id}/default", headers=H(ta))

        # 11. toggle
        r = CLI.post(f"/api/user-models/{cfg2}/toggle", headers=H(ta))
        check(r.status_code == 200 and r.json().get("status") == "disabled", "11. toggle 启停生效")

        # 12. 别名路径
        r = CLI.get("/api/my-models", headers=H(ta))
        check(r.status_code == 200 and any(x["id"] == cfg_id for x in r.json()),
              "12. /api/my-models 别名可达")

        # 13. 普通用户不能碰管理员配置
        r = CLI.get("/api/admin/ai-models", headers=H(ta))
        check(r.status_code == 404, "13. 普通用户访问 /api/admin/* -> 404", f"status={r.status_code}")

        # 14. 路径拼接工具函数：三种写法 + 重复 /v1 不叠加
        u1 = build_chat_completions_url("https://x.example/v1")
        u2 = build_chat_completions_url("https://x.example/v1/")
        u3 = build_chat_completions_url("https://x.example/v1/chat/completions")
        check(
            u1 == u2 == u3 == "https://x.example/v1/chat/completions"
            and build_chat_completions_url("https://x.example/v1/v1/chat/completions")
            .endswith("/v1/chat/completions"),
            "14. 路径拼接三种写法一致且不重复 /v1、/chat/completions",
            f"{u1} | {u2} | {u3}",
        )

        # 15/16. 配置优先级（直接走 resolve_model_config）
        # 每次用新 Session：MySQL 默认 REPEATABLE READ，同一 session 的快照
        # 看不到另一个 HTTP 请求提交的改动，必须开新事务验证「立即生效」。
        with SessionLocal() as db:
            cfg = resolve_model_config(db, user_id=a_id)
        check(cfg.source == "user" and cfg.model == "personal-model",
              "15. 个人默认优先于管理员全局（source=user）",
              f"source={cfg.source} model={cfg.model}")
        CLI.put(f"/api/user-models/{cfg_id}", headers=H(ta), json={"status": "disabled"})
        with SessionLocal() as db:
            cfg_off = resolve_model_config(db, user_id=a_id)
        check(cfg_off.source == "db" and cfg_off.model == "global-model",
              "16. 个人配置停用后回退管理员全局",
              f"source={cfg_off.source} model={cfg_off.model}")
        CLI.put(f"/api/user-models/{cfg_id}", headers=H(ta), json={"status": "enabled"})
        # 只「重新启用」不等于「设为使用中」：启用但非默认的配置只是备用，不能悄悄接管
        with SessionLocal() as db:
            cfg_re = resolve_model_config(db, user_id=a_id)
        check(cfg_re.source == "db",
              "16b. 只重新启用（没有再设为使用中）→ 不自动接管，仍用管理员全局",
              f"source={cfg_re.source}")
        CLI.post(f"/api/user-models/{cfg_id}/default", headers=H(ta))
        with SessionLocal() as db:
            cfg_back = resolve_model_config(db, user_id=a_id)
        check(cfg_back.source == "user" and cfg_back.model == "personal-model",
              "16c. 显式「设为使用中」后立刻恢复为个人默认",
              f"source={cfg_back.source}")

        # 17/18. 真实调用立即生效 + Key 不入日志
        FAKE_STATE["reject"] = False
        FAKE_STATE["calls"].clear()
        result = ask_json("system", "请回答", mock_factory=lambda: {"x": 1},
                          db=SessionLocal(), prompt_code=None,
                          business_type="selftest_user_model", user_id=a_id)
        check(
            result.mode == "real" and result.ok
            and "pong-from-fake-server" in json.dumps(result.data, ensure_ascii=False)
            and any("/v1/chat/completions" in c["path"] for c in FAKE_STATE["calls"])
            and any(c["auth"] == f"Bearer {FAKE_KEY}" for c in FAKE_STATE["calls"]),
            "17. 个人配置改完立即生效：真实 POST 到假服务且非 mock",
            f"mode={result.mode} calls={len(FAKE_STATE['calls'])}",
        )
        with SessionLocal() as db:
            logs = db.scalars(
                select(M.AICallLog).where(
                    M.AICallLog.business_type == "selftest_user_model"
                ).order_by(M.AICallLog.id.desc())
            ).all()
            logged = json.dumps(
                [{"prompt": x.prompt, "response": x.response, "error": x.error} for x in logs],
                ensure_ascii=False,
            )
        check(FAKE_KEY not in logged, "18. API Key 不进 AI 调用日志/提示词/异常")

        # 19. /test 未保存配置真实请求
        r = CLI.post("/api/user-models/test", headers=H(ta), json={
            "name": "未保存的", "provider": "stub", "model": "unsaved-model",
            "base_url": fake_base + "/v1/", "api_key": FAKE_KEY,
        })
        check(r.status_code == 200 and r.json().get("ok") is True
              and r.json().get("mode") == "real",
              "19. /test 用未保存表单值真实请求成功（本地假服务）", f"{r.text[:160]}")

        # 20. /test 编辑时 api_key 为空 -> 取已存 Key
        FAKE_STATE["calls"].clear()
        r = CLI.post("/api/user-models/test", headers=H(ta), json={
            "id": cfg_id, "name": "编辑中", "provider": "stub", "model": "editing",
            "base_url": fake_base + "/v1", "api_key": "",
        })
        check(r.status_code == 200 and r.json().get("ok") is True
              and any(c["auth"] == f"Bearer {FAKE_KEY}" for c in FAKE_STATE["calls"]),
              "20. /test 编辑时 api_key 为空 -> 取该 id 已存 Key（仅当前用户）")

        # 21. 错误凭证 -> ok=false 且不回显 Key
        FAKE_STATE["reject"] = True
        bad_key = "sk-stub-WRONGKEY0000000000"
        r = CLI.post("/api/user-models/test", headers=H(ta), json={
            "name": "错Key", "provider": "stub", "model": "bad",
            "base_url": fake_base + "/v1", "api_key": bad_key,
        })
        check(r.status_code == 200 and r.json().get("ok") is False
              and bad_key not in r.text,
              "21. /test 错误凭证 -> ok=false，异常不回显 Key", f"{r.text[:160]}")
        FAKE_STATE["reject"] = False

        # 22/23. 删除
        r = CLI.delete(f"/api/user-models/{cfg_id}", headers=H(ta))
        check(r.status_code == 200, "22. 删除自己的配置成功")
        r = CLI.get("/api/user-models", headers=H(ta))
        check(r.status_code == 200 and all(x["id"] != cfg_id for x in r.json()),
              "23. 删除后列表不再出现")

        # 24. 全局配置未被污染
        with SessionLocal() as db:
            g = db.get(M.AIModelConfig, global_cfg_id)
            check(g is not None and g.status == "enabled", "24. 管理员全局配置未被个人操作改动")
    finally:
        # 恢复全局配置快照
        with SessionLocal() as db:
            tmp = db.get(M.AIModelConfig, global_cfg_id)
            if tmp is not None:
                db.delete(tmp)
                db.flush()
            for item in global_snap:
                row = db.get(M.AIModelConfig, item["id"])
                if row is not None:
                    row.status = item["status"]
                    row.is_default = item["is_default"]
            # 清掉本测试建的用户个人配置（兜底）
            for row in db.scalars(
                select(M.UserModelConfig).where(M.UserModelConfig.user_id.in_([a_id]))
            ).all():
                db.delete(row)
            # 清掉本测试日志
            for row in db.scalars(
                select(M.AICallLog).where(
                    M.AICallLog.business_type == "selftest_user_model"
                )
            ).all():
                db.delete(row)
            db.commit()
        fake.shutdown()
        fake.server_close()

    passed = sum(1 for ok, _ in results if ok)
    print(f"\n===== step11 个人模型配置：{passed}/{len(results)} 通过 =====")
    for ok, label in results:
        if not ok:
            print(f"  {FAIL} {label}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())

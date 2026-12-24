"""课程94管理模块自测：6 大模块 CRUD + 越权 404 + AI 调用日志落库。

跑法（服务已启动的前提下）：
    cd backend
    ..\\.venv\\Scripts\\python.exe selftest_step8_admin.py

覆盖：
    1. 管理员登录 / 普通用户越权一律 404
    2. 学习方向 CRUD + 编码唯一 409
    3. 资料分类 CRUD
    4. AI 模型配置 CRUD + Key 打码 + 默认互斥 + test 接口
    5. Prompt 模板 CRUD + 变量替换
    6. 用户列表 + 启用/停用 + 停用后不能登录 + 不能停用自己
    7. AI 调用日志：业务调用后确实落库 + 统计
    8. 模型/Prompt 配置改库后 AI 立即生效（不再写死）

密码从 start-backend.bat 读取后注入环境，不落地、不进对话。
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
CLI = httpx.Client(base_url=BASE, timeout=30)

PASS, FAIL = "[通过]", "[失败]"
results: list[tuple[bool, str]] = []

# ---- AI 测试状态快照：确保 mock 测试稳定、测试后不污染用户数据 ----
STATE_SNAPSHOT: dict | None = None
MOCK_CFG_ID: int | None = None


def snapshot_ai_state() -> dict:
    """保存全部 AI 模型配置的 default/status 与 Prompt 的 status/content。"""
    import models as M
    from sqlalchemy import select
    from database import SessionLocal
    with SessionLocal() as db:
        cfg = [
            {"id": r.id, "status": r.status, "is_default": r.is_default}
            for r in db.scalars(select(M.AIModelConfig)).all()
        ]
        tpl = [
            {"id": r.id, "status": r.status, "content": r.content}
            for r in db.scalars(select(M.PromptTemplate)).all()
        ]
    return {"ai_models": cfg, "prompts": tpl}


def prepare_mock_default() -> int:
    """建立一个占位符 Key 的启用默认配置，确保 ask_json 稳定走 mock。返回配置 id。"""
    import models as M
    from sqlalchemy import select
    from database import SessionLocal
    with SessionLocal() as db:
        for r in db.scalars(select(M.AIModelConfig)).all():
            r.is_default = False
        reuse = db.scalar(
            select(M.AIModelConfig).where(
                M.AIModelConfig.api_key.in_(["", "__FILL_ME__", "your-key-here", "sk-xxx"])
            )
        )
        if reuse is not None:
            reuse.status = "enabled"
            reuse.is_default = True
            db.commit()
            return reuse.id
        tmp = M.AIModelConfig(
            name="__selftest_mock_default__",
            provider="mock",
            model="mock-model",
            base_url="https://mock.invalid",
            api_key="",
            status="enabled",
            is_default=True,
            temperature=0.3,
            max_tokens=256,
        )
        db.add(tmp)
        db.commit()
        db.refresh(tmp)
        return tmp.id


def restore_ai_state(snap: dict | None, mock_cfg_id: int | None) -> None:
    """恢复原 AI 配置/默认标记/Prompt 状态；删除测试专用配置。"""
    if not snap:
        return
    import models as M
    from database import SessionLocal
    with SessionLocal() as db:
        if mock_cfg_id is not None:
            tmp = db.get(M.AIModelConfig, mock_cfg_id)
            if tmp is not None and tmp.name == "__selftest_mock_default__":
                db.delete(tmp)
                db.flush()
        for item in snap.get("ai_models", []):
            row = db.get(M.AIModelConfig, item["id"])
            if row is not None:
                row.is_default = item["is_default"]
                row.status = item["status"]
        for item in snap.get("prompts", []):
            row = db.get(M.PromptTemplate, item["id"])
            if row is not None:
                row.status = item["status"]
                row.content = item["content"]
        db.commit()


def check(ok: bool, label: str, extra: str = "") -> bool:
    results.append((ok, label))
    print(f"{PASS if ok else FAIL} {label}" + (f"\n       {extra}" if extra else ""))
    return ok


def inject_db_password() -> str:
    """从 start-backend.bat 读 DB_PASSWORD，注入 os.environ。"""
    bat = PROJECT_DIR / "start-backend.bat"
    text = bat.read_text(encoding="utf-8", errors="ignore")
    m = re.search(r"^set DB_PASSWORD=(.*)$", text, re.M)
    if not m:
        raise RuntimeError("start-backend.bat 里找不到 DB_PASSWORD 行")
    pwd = m.group(1).strip()
    os.environ["DB_PASSWORD"] = pwd
    return pwd


def make_admin(username: str, password: str) -> int:
    """直接建一个管理员账号（幂等），返回 id。"""
    import models
    from database import SessionLocal, migrate
    from security import hash_password
    from sqlalchemy import select

    migrate()
    with SessionLocal() as db:
        row = db.scalar(select(models.User).where(models.User.username == username))
        if row is None:
            row = models.User(
                username=username,
                password_hash=hash_password(password),
                role="admin",
                is_active=True,
            )
            db.add(row)
            db.commit()
            db.refresh(row)
        else:
            row.password_hash = hash_password(password)
            row.role = "admin"
            row.is_active = True
            db.commit()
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
    global STATE_SNAPSHOT, MOCK_CFG_ID
    STATE_SNAPSHOT = snapshot_ai_state()
    suffix = str(int(time.time()))[-6:]
    admin_user = f"selftest_admin_{suffix}"
    admin_pwd = os.environ.get("TEST_ADMIN_PASSWORD", "test-admin-pass")
    normal_user = f"selftest_user_{suffix}"
    normal_pwd = "User@12345"

    r = CLI.get("/api/health")
    check(r.status_code == 200 and r.json().get("status") == "ok", "服务在线 /api/health",
          f"{r.status_code} {r.text[:80]}")

    admin_id = make_admin(admin_user, admin_pwd)
    at = login(admin_user, admin_pwd)
    check(bool(at), "管理员登录拿 Token", f"admin_id={admin_id}")

    # 普通用户：注册接口强制 role=user
    r = CLI.post("/api/auth/register", json={"username": normal_user, "password": normal_pwd})
    check(r.status_code == 201 and r.json().get("role") == "user", "注册普通用户 role=user",
          f"{r.status_code} {r.text[:120]}")
    normal_id = r.json()["id"]
    nt = login(normal_user, normal_pwd)

    # ---------- 1. 越权：管理员专属接口普通用户一律 404；AI 日志是「只看自己」 ----------
    guard_cases = [
        ("GET", "/api/admin/directions", None),
        ("POST", "/api/admin/directions", {"name": "x", "code": "x"}),
        ("GET", "/api/admin/material-categories", None),
        ("POST", "/api/admin/material-categories", {"name": "x"}),
        ("GET", "/api/admin/ai-models", None),
        ("GET", "/api/admin/prompts", None),
        ("GET", "/api/admin/users", None),
    ]
    all_404 = True
    for method, path, body in guard_cases:
        rr = CLI.request(method, path, json=body, headers=H(nt))
        if rr.status_code != 404:
            all_404 = False
            print(f"       {method} {path} → {rr.status_code}（应为 404）{rr.text[:120]}")
    check(all_404, f"普通用户访问 {len(guard_cases)} 个管理接口全部 404（不是 403）")

    # AI 日志按需求对普通用户开放，但只能看自己的：200 且数据只含本人
    r = CLI.get("/api/admin/ai-logs", headers=H(nt))
    check(r.status_code == 200 and all(x["user_id"] == normal_id for x in r.json()),
          "普通用户能看自己的 AI 日志（200，只含本人）",
          f"{r.status_code} {r.text[:120]}")
    r = CLI.get("/api/admin/ai-logs/stats", headers=H(nt))
    check(r.status_code == 200 and "total" in r.json(), "普通用户能看自己的 AI 日志统计",
          f"{r.status_code}")

    # ---------- 2. 学习方向 CRUD ----------
    r = CLI.get("/api/admin/directions", headers=H(at))
    check(r.status_code == 200 and isinstance(r.json(), list), "方向列表 200", f"{r.status_code}")
    seed_dirs = r.json()

    code = f"ST_{suffix}"
    r = CLI.post("/api/admin/directions", headers=H(at), json={
        "name": "自测方向", "code": code, "stage": "入门",
        "sort_order": 99, "status": "enabled", "description": "自测用",
    })
    check(r.status_code == 201, "新增方向 201", f"{r.status_code} {r.text[:160]}")
    dir_id = r.json().get("id") if r.status_code == 201 else None

    # 编码唯一 409
    r2 = CLI.post("/api/admin/directions", headers=H(at), json={
        "name": "重复方向", "code": code, "status": "enabled",
    })
    check(r2.status_code == 409, "方向编码重复返回 409", f"{r2.status_code} {r2.text[:120]}")

    # keyword 过滤
    r3 = CLI.get("/api/admin/directions", headers=H(at), params={"keyword": code})
    check(r3.status_code == 200 and len(r3.json()) == 1, "方向 keyword 过滤命中 1 条",
          f"{r3.status_code} n={len(r3.json()) if r3.status_code==200 else '?'}")

    if dir_id:
        r4 = CLI.put(f"/api/admin/directions/{dir_id}", headers=H(at), json={
            "name": "自测方向改名", "code": code, "stage": "进阶",
            "sort_order": 100, "status": "disabled", "description": "改过了",
        })
        check(r4.status_code == 200 and r4.json().get("name") == "自测方向改名", "编辑方向 200",
              f"{r4.status_code} {r4.text[:120]}")

        # status 过滤
        r5 = CLI.get("/api/admin/directions", headers=H(at), params={"status": "disabled", "keyword": code})
        check(r5.status_code == 200 and len(r5.json()) == 1, "方向 status 过滤命中 1 条",
              f"{r5.status_code}")

        r6 = CLI.delete(f"/api/admin/directions/{dir_id}", headers=H(at))
        check(r6.status_code == 200 and r6.json().get("deleted") is True, "删除方向 200",
              f"{r6.status_code}")

    # ---------- 3. 资料分类 CRUD ----------
    r = CLI.get("/api/admin/material-categories", headers=H(at))
    check(r.status_code == 200 and isinstance(r.json(), list), "分类列表 200", f"{r.status_code}")
    check(len(r.json()) >= 4, f"种子分类 >= 4 条（实际 {len(r.json())}）")

    r = CLI.post("/api/admin/material-categories", headers=H(at), json={
        "name": f"自测分类_{suffix}", "color": "#185FA5", "sort_order": 50,
        "status": "enabled", "description": "自测",
    })
    check(r.status_code == 201, "新增分类 201", f"{r.status_code} {r.text[:160]}")
    cat_id = r.json().get("id") if r.status_code == 201 else None
    if cat_id:
        r = CLI.put(f"/api/admin/material-categories/{cat_id}", headers=H(at), json={
            "name": f"自测分类改名_{suffix}", "color": "#0F6E56",
            "sort_order": 51, "status": "disabled", "description": "改",
        })
        check(r.status_code == 200 and r.json().get("status") == "disabled", "编辑分类 200",
              f"{r.status_code} {r.text[:120]}")
        r = CLI.delete(f"/api/admin/material-categories/{cat_id}", headers=H(at))
        check(r.status_code == 200, "删除分类 200", f"{r.status_code}")

    # ---------- 4. AI 模型配置 ----------
    r = CLI.get("/api/admin/ai-models", headers=H(at))
    check(r.status_code == 200 and isinstance(r.json(), list), "AI 模型列表 200", f"{r.status_code}")
    models_list = r.json()
    check(len(models_list) >= 1, "种子模型 >= 1 条")
    if models_list:
        first = models_list[0]
        check("api_key_masked" in first and "api_key" not in first, "模型列表 Key 打码，不回传明文",
              str(list(first.keys())))

    r = CLI.post("/api/admin/ai-models", headers=H(at), json={
        "name": f"自测模型_{suffix}", "provider": "deepseek", "model": "deepseek-chat",
        "base_url": "https://api.deepseek.com", "api_key": "sk-selftest-1234567890",
        "temperature": 0.4, "max_tokens": 2048, "status": "enabled",
        "is_default": False, "remark": "自测",
    })
    check(r.status_code == 201, "新增 AI 模型 201", f"{r.status_code} {r.text[:180]}")
    model_id = r.json().get("id") if r.status_code == 201 else None
    if model_id:
        masked = r.json().get("api_key_masked", "")
        check("1234567890" not in masked and "*" in masked, "新增响应 Key 已打码", masked)

    # api_key 留空保持原值
    if model_id:
        r = CLI.put(f"/api/admin/ai-models/{model_id}", headers=H(at), json={
            "name": f"自测模型改名_{suffix}", "provider": "deepseek", "model": "deepseek-chat",
            "base_url": "https://api.deepseek.com", "api_key": "",
            "temperature": 0.5, "max_tokens": 2048, "status": "enabled",
            "is_default": False, "remark": "改",
        })
        check(r.status_code == 200 and r.json().get("name", "").startswith("自测模型改名"),
              "编辑模型（Key 留空）200", f"{r.status_code} {r.text[:120]}")
        # 直接查库确认原 Key 没被清空
        import models as M
        from database import SessionLocal
        with SessionLocal() as db:
            row = db.get(M.AIModelConfig, model_id)
            kept = bool(row and row.api_key and row.api_key.startswith("sk-selftest"))
        check(kept, "编辑留空 api_key 时原 Key 保持不变")

    # test 接口（mock 模式返回明确提示，不崩）
    r = CLI.post("/api/admin/ai-models/test", headers=H(at), json={
        "name": "t", "model": "deepseek-chat", "api_key": "__FILL_ME__",
        "status": "enabled", "is_default": False,
    })
    check(r.status_code == 200 and r.json().get("mode") in ("mock", "real"),
          "AI 模型连通性测试接口 200 不崩", f"{r.status_code} {r.text[:160]}")

    if model_id:
        r = CLI.delete(f"/api/admin/ai-models/{model_id}", headers=H(at))
        check(r.status_code == 200, "删除 AI 模型 200", f"{r.status_code}")

    # ---------- 5. Prompt 模板 ----------
    r = CLI.get("/api/admin/prompts", headers=H(at))
    check(r.status_code == 200 and isinstance(r.json(), list), "Prompt 列表 200", f"{r.status_code}")
    check(len(r.json()) >= 3, f"种子 Prompt >= 3 条（实际 {len(r.json())}）")

    pcode = f"TEST_PROMPT_{suffix}"
    r = CLI.post("/api/admin/prompts", headers=H(at), json={
        "name": "自测模板", "code": pcode, "scene": "test",
        "variables": "goalTitle", "content": "目标：{goalTitle}",
        "status": "enabled", "remark": "自测",
    })
    check(r.status_code == 201, "新增 Prompt 201", f"{r.status_code} {r.text[:160]}")
    pid = r.json().get("id") if r.status_code == 201 else None
    if pid:
        r = CLI.put(f"/api/admin/prompts/{pid}", headers=H(at), json={
            "name": "自测模板改名", "code": pcode, "scene": "test",
            "variables": "goalTitle", "content": "学习目标：{goalTitle}",
            "status": "disabled", "remark": "改",
        })
        check(r.status_code == 200 and r.json().get("status") == "disabled", "编辑 Prompt 200",
              f"{r.status_code} {r.text[:120]}")
        r = CLI.delete(f"/api/admin/prompts/{pid}", headers=H(at))
        check(r.status_code == 200, "删除 Prompt 200", f"{r.status_code}")

    # ---------- 6. 用户管理 ----------
    r = CLI.get("/api/admin/users", headers=H(at))
    check(r.status_code == 200 and isinstance(r.json(), list), "用户列表 200", f"{r.status_code}")
    check(all("password_hash" not in u for u in r.json()), "用户列表不回传 password_hash")
    check(any(u["username"] == normal_user for u in r.json()), "用户列表含刚注册的普通用户")

    # 找普通用户 id
    uid = next((u["id"] for u in r.json() if u["username"] == normal_user), None)
    if uid:
        # 停用
        r = CLI.put(f"/api/admin/users/{uid}/active", headers=H(at), json={"is_active": False})
        check(r.status_code == 200 and r.json().get("is_active") is False, "停用用户 200",
              f"{r.status_code} {r.text[:120]}")
        # 停用后不能登录
        r = CLI.post("/api/auth/login", json={"username": normal_user, "password": normal_pwd})
        check(r.status_code == 401, "被停用用户登录返回 401", f"{r.status_code}")
        # 恢复
        r = CLI.put(f"/api/admin/users/{uid}/active", headers=H(at), json={"is_active": True})
        check(r.status_code == 200 and r.json().get("is_active") is True, "重新启用用户 200",
              f"{r.status_code}")
        r = CLI.post("/api/auth/login", json={"username": normal_user, "password": normal_pwd})
        check(r.status_code == 200, "恢复后用户可登录", f"{r.status_code}")

    # 不能停用自己
    r = CLI.put(f"/api/admin/users/{admin_id}/active", headers=H(at), json={"is_active": False})
    check(r.status_code == 400, "管理员不能停用自己（400）", f"{r.status_code} {r.text[:120]}")

    # ---------- 7. AI 调用日志落库 ----------
    # 显式准备 mock 默认配置 + 占位 Key 环境变量：
    # 系统默认配置有真 Key 时，占位 Key 的 env 配置才是 mock 的稳定来源；
    # 没有默认配置时，prepare_mock_default() 建的占位配置兜底。两者都保留。
    MOCK_CFG_ID = prepare_mock_default()
    # 进程级 mock 开关：不碰任何真实配置，也不发真实请求
    from config import settings as _settings
    _settings.deepseek_api_key = "__FILL_ME__"
    # 用一个真实业务调用（复盘）触发 ask_json → 落日志
    r = CLI.get("/api/admin/ai-logs/stats", headers=H(at))
    check(r.status_code == 200 and "total" in r.json(), "AI 日志统计接口 200", f"{r.status_code}")
    before = r.json().get("total", 0)

    # 直接调 ai_client.ask_json 带 db，验证配置从库读 + 变量替换 + 日志落库
    import ai_client
    from database import SessionLocal
    # 用全新用户调用：没有任何个人模型配置，才能稳定走 mock，
    # 不会被真实库里管理员的个人默认模型（真 Key）抢走优先级。
    mock_user = f"selftest_mock_{suffix}"
    CLI.post("/api/auth/register", json={"username": mock_user, "password": "Mock@12345"})
    mock_user_id = CLI.post(
        "/api/auth/login", json={"username": mock_user, "password": "Mock@12345"}
    ).json()["user"]["id"]
    with SessionLocal() as db:
        res = ai_client.ask_json(
            "你是测试助手：{goalTitle}", "目标=Python入门",
            mock_factory=lambda: {"ok": True},
            db=db, prompt_code="STUDY_REVIEW", business_type="selftest_direct",
            prompt_variables={"goalTitle": "Python入门", "taskRecords": "第1天完成"},
            user_id=mock_user_id, goal_id=None,
        )
    check(res.ok and res.mode == "mock", "ai_client.ask_json（mock 模式）ok", repr(res))

    r = CLI.get("/api/admin/ai-logs", headers=H(at), params={"business_type": "selftest_direct"})
    check(r.status_code == 200 and len(r.json()) >= 1,
          "AI 调用后日志确实落库（business_type=selftest_direct）",
          f"{r.status_code} n={len(r.json()) if r.status_code==200 else '?'}")
    if r.status_code == 200 and r.json():
        log = r.json()[0]
        check(log.get("status") == "success" and log.get("mode") == "mock",
              "日志记录 status/mode 正确", str({k: log.get(k) for k in ("status", "mode", "model_name")}))
        check("Python入门" in (log.get("prompt") or ""),
              "日志 prompt 含替换后的变量值（证明模板变量替换生效）",
              (log.get("prompt") or "")[:160])

    r2 = CLI.get("/api/admin/ai-logs/stats", headers=H(at))
    check(r2.status_code == 200 and r2.json().get("total", 0) > before,
          "日志统计总数增长", f"before={before} after={r2.json().get('total')}")

    # 日志业务类型过滤
    r3 = CLI.get("/api/admin/ai-logs", headers=H(at), params={"status": "success"})
    check(r3.status_code == 200 and all(x["status"] == "success" for x in r3.json()),
          "日志 status 过滤生效")

    # ---------- 8. 配置改库立即生效 ----------
    # 改 Prompt 模板正文，再调一次，确认日志里的 prompt 用的是新正文
    import models as M
    from database import SessionLocal
    new_content = "【已改库】请复盘：{goalTitle}"
    with SessionLocal() as db:
        tpl = db.scalar(select_prompt(db, "STUDY_REVIEW"))
        old_content = tpl.content if tpl else None
        if tpl:
            tpl.content = new_content
            tpl.status = "enabled"
            db.commit()
    try:
        with SessionLocal() as db:
            ai_client.ask_json(
                "fallback", "x", mock_factory=lambda: {"ok": 1},
                db=db, prompt_code="STUDY_REVIEW", business_type="selftest_reload",
                prompt_variables={"goalTitle": "SQL", "taskRecords": "无"},
            )
        r = CLI.get("/api/admin/ai-logs", headers=H(at), params={"business_type": "selftest_reload"})
        used_new = r.status_code == 200 and r.json() and "【已改库】" in (r.json()[0].get("prompt") or "")
        check(used_new, "Prompt 改库后 AI 立即用新正文（无需重启）",
              (r.json()[0].get("prompt") or "")[:120] if r.status_code == 200 and r.json() else "?")
    finally:
        # 还原模板，避免污染后续测试
        if old_content is not None:
            with SessionLocal() as db:
                tpl = db.scalar(select_prompt(db, "STUDY_REVIEW"))
                if tpl:
                    tpl.content = old_content
                    db.commit()

    # 清理单条日志（DELETE 接口）
    r = CLI.get("/api/admin/ai-logs", headers=H(at), params={"business_type": "selftest_reload"})
    if r.status_code == 200 and r.json():
        lid = r.json()[0]["id"]
        rr = CLI.delete(f"/api/admin/ai-logs/{lid}", headers=H(at))
        check(rr.status_code == 200, "删除单条 AI 日志 200", f"{rr.status_code}")

    # 模型配置默认互斥
    with SessionLocal() as db:
        defaults = db.query(M.AIModelConfig).filter(M.AIModelConfig.is_default.is_(True)).all()
    check(len(defaults) <= 1, f"默认模型互斥（当前 {len(defaults)} 条 default）")

    return finish()


def select_prompt(db, code: str):
    """返回 select 语句，由调用方 db.scalar() 执行。"""
    from sqlalchemy import select
    import models as M
    return select(M.PromptTemplate).where(M.PromptTemplate.code == code)


def finish() -> int:
    passed = sum(1 for ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 60)
    print(f"课程94管理模块自测结果：{passed}/{total} 通过")
    failed = [label for ok, label in results if not ok]
    if failed:
        print("失败项：")
        for label in failed:
            print(f"  - {label}")
    print("=" * 60)
    return 0 if passed == total else 1


if __name__ == "__main__":
    try:
        _code = main()
    finally:
        # 无论成功失败都恢复用户原有的 AI 配置与 Prompt 状态
        restore_ai_state(STATE_SNAPSHOT, MOCK_CFG_ID)
    sys.exit(_code)

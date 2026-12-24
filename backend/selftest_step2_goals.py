"""第 2 步自测 B：目标增删改查 + 越权防护 + 角色数据范围。

跑法（服务已启动）：
    cd backend
    ..\\.venv\\Scripts\\python.exe selftest_step2_goals.py
"""

import os
import secrets
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

BASE = os.environ.get("SELFTEST_BASE", "http://127.0.0.1:8000")
CLI = httpx.Client(base_url=BASE, timeout=15)

PASS, FAIL = "[通过]", "[失败]"
results: list[tuple[bool, str]] = []


def check(ok: bool, label: str, extra: str = "") -> bool:
    results.append((ok, label))
    print(f"{PASS if ok else FAIL} {label}" + (f"\n       {extra}" if extra else ""))
    return ok


def token_of(username: str, password: str) -> str | None:
    r = CLI.post("/api/auth/login", json={"username": username, "password": password})
    if r.status_code != 200:
        return None
    return r.json()["access_token"]


def hdr(tok: str) -> dict:
    return {"Authorization": f"Bearer {tok}"}


def main() -> int:
    import models
    from database import SessionLocal

    sfx = str(int(time.time()))[-6:]
    ua, ub = f"goal_a_{sfx}", f"goal_b_{sfx}"
    admin_name = f"admin_{sfx}"
    pw_a, pw_b, pw_admin = "Pass_a_123", "Pass_b_123", "Pass_admin_" + secrets.token_hex(4)

    for u, p in ((ua, pw_a), (ub, pw_b)):
        r = CLI.post("/api/auth/register", json={"username": u, "password": p})
        if r.status_code not in (201, 409):
            check(False, f"注册 {u}", f"{r.status_code} {r.text[:120]}")
            return finish()

    tok_a, tok_b = token_of(ua, pw_a), token_of(ub, pw_b)
    if not (tok_a and tok_b):
        check(False, "A/B 登录拿到 token")
        return finish()
    check(True, "A/B 注册并登录成功", f"{ua} / {ub}")

    # 造管理员（走 create_admin 的同一套逻辑）
    with SessionLocal() as db:
        admin = models.User(username=admin_name, password_hash=__import__("security").hash_password(pw_admin), role="admin")
        db.add(admin)
        db.commit()
    tok_admin = token_of(admin_name, pw_admin)
    check(tok_admin is not None, "管理员账号可登录", admin_name)

    # ---- 1 创建 ----
    r = CLI.post(
        "/api/goals",
        headers=hdr(tok_a),
        json={"title": "学完 DeepSeek 应用开发", "description": "30 天", "start_date": "2026-12-03", "end_date": "2027-01-01", "daily_minutes": 90},
    )
    ok = r.status_code == 201
    check(ok, "A 创建目标 201", f"{r.status_code} {r.text[:200]}")
    if not ok:
        return finish()
    goal_a = r.json()
    id_a = goal_a["id"]

    r = CLI.post("/api/goals", headers=hdr(tok_b), json={"title": "B 的私有目标", "daily_minutes": 30})
    goal_b = r.json() if r.status_code == 201 else None
    check(r.status_code == 201 and goal_b is not None, "B 创建目标 201", f"{r.status_code} {r.text[:150]}")

    with SessionLocal() as db:
        row = db.get(models.Goal, id_a)
        check(row is not None and row.title == "学完 DeepSeek 应用开发", "目标已真实落库", f"id={id_a} title={row.title if row else None}")

    # ---- 2 列表按用户过滤 ----
    r = CLI.get("/api/goals", headers=hdr(tok_a))
    mine_a = r.json() if r.status_code == 200 else []
    ok = r.status_code == 200 and all(g["user_id"] == goal_a["user_id"] for g in mine_a)
    check(ok, "A 的列表只含 A 自己的目标", f"{r.status_code} 共{len(mine_a)}条 user_ids={sorted({g['user_id'] for g in mine_a})}")

    r = CLI.get("/api/goals", headers=hdr(tok_b))
    mine_b = r.json() if r.status_code == 200 else []
    titles_b = [g["title"] for g in mine_b]
    ids_b = [g["id"] for g in mine_b]
    ok = id_a not in ids_b and "学完 DeepSeek 应用开发" not in titles_b
    check(ok, "★越权核心：B 的列表看不到 A 的目标", f"B 看到 {len(mine_b)} 条: {titles_b}")

    # ---- 3 详情越权 ----
    r = CLI.get(f"/api/goals/{id_a}", headers=hdr(tok_b))
    check(r.status_code == 404, "★B 用 A 的 goal_id 查详情被拒（404）", f"{r.status_code} {r.text[:120]}")

    r = CLI.get(f"/api/goals/{id_a}", headers=hdr(tok_a))
    ok = r.status_code == 200 and r.json()["id"] == id_a
    check(ok, "A 查自己的详情 200", f"{r.status_code} {r.text[:120]}")

    r = CLI.get(f"/api/goals/{id_a}")
    check(r.status_code == 401, "不带 token 查列表 401", f"{r.status_code} {r.text[:120]}")

    # ---- 4 修改 ----
    r = CLI.put(f"/api/goals/{id_a}", headers=hdr(tok_a), json={"title": "改过的标题", "status": "active", "daily_minutes": 120})
    ok = r.status_code == 200 and r.json()["title"] == "改过的标题" and r.json()["daily_minutes"] == 120
    check(ok, "A 修改自己的目标 200", f"{r.status_code} {r.text[:180]}")

    r = CLI.put(f"/api/goals/{id_a}", headers=hdr(tok_b), json={"title": "HACKED"})
    check(r.status_code == 404, "★B 改 A 的目标被拒（404）", f"{r.status_code} {r.text[:120]}")

    r = CLI.get(f"/api/goals/{id_a}", headers=hdr(tok_a))
    check(r.json()["title"] != "HACKED", "★被拒的修改没有生效", f"title={r.json()['title']}")

    # ---- 5 前端塞 user_id 一律不信 ----
    b_id = goal_b["user_id"] if goal_b else 999999
    r = CLI.post("/api/goals", headers=hdr(tok_a), json={"title": "伪冒测试", "user_id": b_id, "userId": b_id, "status": "done"})
    ok = r.status_code == 201 and r.json()["user_id"] == goal_a["user_id"]
    check(ok, "★请求体塞 user_id=B 也归到 A 名下", f"{r.status_code} 归属={r.json().get('user_id')}（A={goal_a['user_id']} B={b_id}）")
    fake_id = r.json()["id"] if r.status_code == 201 else None

    # 更新时塞 user_id 也不能把目标过户
    if fake_id:
        r = CLI.put(f"/api/goals/{fake_id}", headers=hdr(tok_a), json={"user_id": b_id, "title": "伪冒测试2"})
        ok = r.status_code == 200 and r.json()["user_id"] == goal_a["user_id"]
        check(ok, "★PUT 带 user_id 也不能过户", f"{r.status_code} 归属={r.json().get('user_id') if r.status_code==200 else '-'}")

    # ---- 6 校验 ----
    r = CLI.put(f"/api/goals/{id_a}", headers=hdr(tok_a), json={"status": "not_a_status"})
    check(r.status_code == 422, "非法 status 被拦 422", f"{r.status_code} {r.text[:150]}")

    r = CLI.post("/api/goals", headers=hdr(tok_a), json={"title": "日期反了", "start_date": "2027-01-01", "end_date": "2026-12-01"})
    check(r.status_code == 422, "结束早于开始被拦 422", f"{r.status_code} {r.text[:180]}")

    r = CLI.post("/api/goals", headers=hdr(tok_a), json={"title": "   "})
    check(r.status_code == 422, "空白标题被拦 422", f"{r.status_code}")

    # ---- 7 删除 + 预览 ----
    if fake_id:
        r = CLI.delete(f"/api/goals/{fake_id}", headers=hdr(tok_b))
        check(r.status_code == 404, "★B 删 A 的目标被拒（404）", f"{r.status_code} {r.text[:120]}")

        r = CLI.delete(f"/api/goals/{fake_id}", headers=hdr(tok_a), params={"preview": "true"})
        wd = r.json().get("would_delete", {}) if r.status_code == 200 else {}
        ok = r.status_code == 200 and wd.get("goal") == 1 and wd.get("task", 0) == 0 and r.json().get("deleted") is False
        check(ok, "preview=true 只统计不删", f"{r.status_code} {r.text[:180]}")

        r = CLI.delete(f"/api/goals/{fake_id}", headers=hdr(tok_a))
        ok = r.status_code == 200 and r.json().get("deleted") is True
        check(ok, "A 删除自己的目标成功", f"{r.status_code} {r.text[:180]}")

        r = CLI.get(f"/api/goals/{fake_id}", headers=hdr(tok_a))
        check(r.status_code == 404, "删除后再查返回 404", f"{r.status_code}")

    # ---- 8 管理员数据范围 ----
    if tok_admin:
        r = CLI.get("/api/goals", headers=hdr(tok_admin), params={"scope": "all"})
        seen_ids = {g["id"] for g in (r.json() if r.status_code == 200 else [])}
        ok = r.status_code == 200 and id_a in seen_ids and (goal_b or {}).get("id") in seen_ids
        check(ok, "admin 用 scope=all 能看到 A 和 B 的目标", f"{r.status_code} 共{len(seen_ids)}条")

        r = CLI.get("/api/goals", headers=hdr(tok_admin))
        listed = r.json() if r.status_code == 200 else []
        own_only = all(g["user_id"] != goal_a["user_id"] for g in listed)
        check(r.status_code == 200 and own_only, "admin 默认 scope=mine 只看自己", f"{r.status_code} 共{len(listed)}条")

        r = CLI.get("/api/goals", headers=hdr(tok_a), params={"scope": "all"})
        ids_asked = [g["user_id"] for g in (r.json() if r.status_code == 200 else [])]
        ok = r.status_code == 200 and set(ids_asked) == {goal_a["user_id"]}
        check(ok, "★普通用户传 scope=all 也拿不到别人的", f"{r.status_code} user_ids={sorted(set(ids_asked))}")

    return finish()


def finish() -> int:
    bad = [label for ok, label in results if not ok]
    print("\n" + "=" * 56)
    print(f"自测 B 共 {len(results)} 项，通过 {len(results) - len(bad)}，失败 {len(bad)}")
    if bad:
        for b in bad:
            print("  未通过：" + b)
        return 1
    print("自测 B 全部通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

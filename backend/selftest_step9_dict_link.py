"""第二阶段自测：学习方向/资料分类联动 + 引用防护 + 旧数据兼容。

跑法（服务已启动）：
    cd backend
    ..\\.venv\\Scripts\\python.exe selftest_step9_dict_link.py

覆盖：
    1. 公开字典下拉只返回 enabled 项（普通用户可读）
    2. 建目标绑定启用方向成功，响应带 direction_name
    3. 建目标绑定不存在的方向 -> 422
    4. 建目标绑定已停用的方向 -> 422
    5. 目标不传 direction_id（旧数据兼容）-> 成功且 direction_name=None
    6. 资料上传绑定启用分类成功，响应带 category_name
    7. 资料上传绑定不存在分类 -> 422
    8. 资料上传绑定停用分类 -> 422
    9. 删除/停用被引用的方向 -> 409
    10. 删除/停用被引用的分类 -> 409
    11. 越权：普通用户访问管理字典接口 -> 404

所有测试字典项/目标/资料用唯一前缀，测试结束清理，不污染用户数据。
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
CLI = httpx.Client(base_url=BASE, timeout=30)

PASS, FAIL = "[通过]", "[失败]"
results: list[tuple[bool, str]] = []
TAG = f"t9_{int(time.time())}"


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


def ensure_user(username: str, password: str, role: str = "user") -> None:
    import models
    from database import SessionLocal, migrate
    from security import hash_password
    from sqlalchemy import select

    migrate()
    with SessionLocal() as db:
        row = db.scalar(select(models.User).where(models.User.username == username))
        if row is None:
            db.add(models.User(username=username, password_hash=hash_password(password), role=role, is_active=True))
            db.commit()
        else:
            row.password_hash = hash_password(password)
            row.role = role
            row.is_active = True
            db.commit()


def login(username: str, password: str) -> dict:
    r = CLI.post("/api/auth/login", json={"username": username, "password": password})
    if r.status_code != 200:
        raise RuntimeError(f"登录失败 {username}: {r.status_code}")
    return r.json()


def H(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def main() -> int:
    import models as M
    from database import SessionLocal
    from sqlalchemy import select

    inject_db_password()
    # 建立/复用独立管理员和普通用户
    admin_u = f"{TAG}_admin"
    user_u = f"{TAG}_user"
    ensure_user(admin_u, "SelfTest@12345", "admin")
    ensure_user(user_u, "SelfTest@12345", "user")
    at = login(admin_u, "SelfTest@12345")["access_token"]
    ut = login(user_u, "SelfTest@12345")["access_token"]

    dir_ids: list[int] = []
    cat_ids: list[int] = []
    goal_ids: list[int] = []
    mat_ids: list[int] = []

    def mkdir(name: str, status: str = "enabled") -> int:
        r = CLI.post("/api/admin/directions", headers=H(at), json={
            "name": name, "code": f"{TAG}_{name}", "status": status,
            "sort_order": 0, "description": "selftest",
        })
        if r.status_code != 201:
            raise RuntimeError(f"建方向失败 {r.status_code} {r.text[:200]}")
        dir_ids.append(r.json()["id"])
        return r.json()["id"]

    def mkcat(name: str, status: str = "enabled") -> int:
        r = CLI.post("/api/admin/material-categories", headers=H(at), json={
            "name": name, "status": status, "sort_order": 0, "description": "selftest",
        })
        if r.status_code != 201:
            raise RuntimeError(f"建分类失败 {r.status_code} {r.text[:200]}")
        cat_ids.append(r.json()["id"])
        return r.json()["id"]

    try:
        # --- 1. 字典下拉只返回 enabled ---
        enabled_dir = mkdir("方向启用")
        disabled_dir = mkdir("方向停用", "disabled")
        r = CLI.get("/api/dicts/directions", headers=H(ut))
        ok = r.status_code == 200 and all(d["status"] == "enabled" for d in r.json())
        ids = [d["id"] for d in r.json()] if r.status_code == 200 else []
        check(ok and enabled_dir in ids and disabled_dir not in ids,
              "公开字典下拉只返回启用的学习方向")

        # --- 2-5. 目标关联方向 ---
        r = CLI.post("/api/goals", headers=H(ut), json={
            "title": f"{TAG}绑定方向目标", "daily_minutes": 30, "direction_id": enabled_dir,
        })
        ok = r.status_code in (200, 201) and r.json().get("direction_name") == "方向启用"
        if r.status_code in (200, 201):
            goal_ids.append(r.json()["id"])
        check(ok, "建目标绑定启用方向成功且响应带 direction_name",
              "" if ok else f"{r.status_code} {r.text[:200]}")

        r = CLI.post("/api/goals", headers=H(ut), json={
            "title": f"{TAG}无效方向目标", "daily_minutes": 30, "direction_id": 99999999,
        })
        check(r.status_code == 422, "建目标绑定不存在的方向被拒绝(422)",
              "" if r.status_code == 422 else f"{r.status_code} {r.text[:200]}")

        r = CLI.post("/api/goals", headers=H(ut), json={
            "title": f"{TAG}停用方向目标", "daily_minutes": 30, "direction_id": disabled_dir,
        })
        check(r.status_code == 422, "建目标绑定已停用的方向被拒绝(422)",
              "" if r.status_code == 422 else f"{r.status_code} {r.text[:200]}")

        r = CLI.post("/api/goals", headers=H(ut), json={
            "title": f"{TAG}旧数据目标", "daily_minutes": 30,
        })
        ok = r.status_code in (200, 201) and r.json().get("direction_id") is None and r.json().get("direction_name") is None
        if r.status_code in (200, 201):
            goal_ids.append(r.json()["id"])
        check(ok, "目标不传 direction_id（旧数据兼容）成功且名称为空",
              "" if ok else f"{r.status_code} {r.text[:200]}")

        # --- 6-8. 资料关联分类 ---
        gid = goal_ids[0] if goal_ids else None
        enabled_cat = mkcat("分类启用")
        disabled_cat = mkcat("分类停用", "disabled")
        r = CLI.get("/api/dicts/material-categories", headers=H(ut))
        ok = r.status_code == 200 and all(c["status"] == "enabled" for c in r.json())
        cids = [c["id"] for c in r.json()] if r.status_code == 200 else []
        check(ok and enabled_cat in cids and disabled_cat not in cids,
              "公开字典下拉只返回启用的资料分类")

        def upload(cat_id):
            return CLI.post("/api/materials/upload", headers=H(ut),
                data={"goal_id": str(gid), "category_id": str(cat_id) if cat_id is not None else ""},
                files={"file": (f"{TAG}.txt", b"selftest content", "text/plain")})

        r = upload(enabled_cat)
        ok = r.status_code in (200, 201) and r.json().get("category_name") == "分类启用"
        if r.status_code in (200, 201):
            mat_ids.append(r.json()["id"])
        check(ok, "资料上传绑定启用分类成功且响应带 category_name",
              "" if ok else f"{r.status_code} {r.text[:200]}")

        r = upload(99999999)
        check(r.status_code == 422, "资料上传绑定不存在分类被拒绝(422)",
              "" if r.status_code == 422 else f"{r.status_code} {r.text[:200]}")

        r = upload(disabled_cat)
        check(r.status_code == 422, "资料上传绑定停用分类被拒绝(422)",
              "" if r.status_code == 422 else f"{r.status_code} {r.text[:200]}")

        # --- 9. 引用防护：方向被目标引用，删除/停用 409 ---
        r = CLI.delete(f"/api/admin/directions/{enabled_dir}", headers=H(at))
        check(r.status_code == 409, "删除被引用的学习方向被拒绝(409)",
              "" if r.status_code == 409 else f"{r.status_code} {r.text[:200]}")
        d = next(x for x in CLI.get("/api/admin/directions", headers=H(at)).json() if x["id"] == enabled_dir)
        r = CLI.put(f"/api/admin/directions/{enabled_dir}", headers=H(at), json={
            "name": d["name"], "code": d["code"], "stage": d.get("stage"),
            "sort_order": d["sort_order"], "description": d.get("description"),
            "status": "disabled",
        })
        check(r.status_code == 409, "停用被引用的学习方向被拒绝(409)",
              "" if r.status_code == 409 else f"{r.status_code} {r.text[:200]}")

        # --- 10. 引用防护：分类被资料引用，删除/停用 409 ---
        r = CLI.delete(f"/api/admin/material-categories/{enabled_cat}", headers=H(at))
        check(r.status_code == 409, "删除被引用的资料分类被拒绝(409)",
              "" if r.status_code == 409 else f"{r.status_code} {r.text[:200]}")
        c = next(x for x in CLI.get("/api/admin/material-categories", headers=H(at)).json() if x["id"] == enabled_cat)
        r = CLI.put(f"/api/admin/material-categories/{enabled_cat}", headers=H(at), json={
            "name": c["name"], "color": c.get("color"), "sort_order": c["sort_order"],
            "description": c.get("description"), "status": "disabled",
        })
        check(r.status_code == 409, "停用被引用的资料分类被拒绝(409)",
              "" if r.status_code == 409 else f"{r.status_code} {r.text[:200]}")

        # --- 11. 越权：普通用户访问管理字典接口 404 ---
        r = CLI.get("/api/admin/directions", headers=H(ut))
        check(r.status_code == 404, "普通用户访问管理字典接口被拒绝(404)",
              "" if r.status_code == 404 else f"{r.status_code} {r.text[:200]}")

        # --- 12. 旧数据升级后列表不报错、字段存在 ---
        r = CLI.get("/api/goals", headers=H(ut))
        ok = r.status_code == 200 and all(
            "direction_id" in g and "direction_name" in g for g in r.json()
        )
        check(ok, "目标列表响应含 direction_id/direction_name（迁移后兼容）")

        r = CLI.get("/api/materials", headers=H(ut))
        ok = r.status_code == 200 and all(
            "category_id" in m and "category_name" in m for m in r.json()
        )
        check(ok, "资料列表响应含 category_id/category_name（迁移后兼容）")

    finally:
        # 清理：先删资料与目标（解除引用），再删字典项与测试账号
        for mid in mat_ids:
            CLI.delete(f"/api/materials/{mid}", headers=H(ut))
        for gidt in goal_ids:
            CLI.delete(f"/api/goals/{gidt}", headers=H(ut), params={"preview": "false"})
        for did in dir_ids:
            CLI.delete(f"/api/admin/directions/{did}", headers=H(at))
        for cid in cat_ids:
            CLI.delete(f"/api/admin/material-categories/{cid}", headers=H(at))
        try:
            with SessionLocal() as db:
                for uname in (admin_u, user_u):
                    row = db.scalar(select(M.User).where(M.User.username == uname))
                    if row is not None:
                        db.delete(row)
                db.commit()
        except Exception:
            pass

    passed = sum(1 for ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 60)
    print(f"第二阶段字典联动自测结果：{passed}/{total} 通过")
    failed = [label for ok, label in results if not ok]
    if failed:
        print("失败项：")
        for label in failed:
            print(f"  - {label}")
    print("=" * 60)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())

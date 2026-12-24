"""第 2 步自测 A：注册 / 登录 / 当前用户。

跑法（服务已启动的前提下）：
    cd backend
    ..\\.venv\\Scripts\\python.exe selftest_step2_auth.py
"""

import os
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


def main() -> int:
    suffix = str(int(time.time()))[-6:]
    user_a = f"tester_a_{suffix}"
    pwd_a = "Secret123!"

    r = CLI.get("/api/health")
    check(
        r.status_code == 200 and r.json().get("status") == "ok",
        "服务在线 /api/health",
        f"{r.status_code} {r.text[:80]}",
    )

    # 1. 注册
    r = CLI.post("/api/auth/register", json={"username": user_a, "password": pwd_a})
    ok = r.status_code == 201
    check(ok, f"注册新用户 201（{user_a}）", f"{r.status_code} {r.text[:200]}")
    if not ok:
        return finish()
    body = r.json()
    check("password_hash" not in body, "注册响应不回 password_hash", str(list(body)))
    check(body.get("role") == "user", "注册用户 role=user", str(body.get("role")))

    # 2. 数据库里的哈希是不是 bcrypt
    from sqlalchemy import select

    import models
    from database import SessionLocal

    with SessionLocal() as db:
        row = db.scalar(select(models.User).where(models.User.username == user_a))
        hashed = row.password_hash if row else ""
    check(hashed.startswith("$2b$"), "库里 password_hash 以 $2b$ 开头", hashed[:12] + "...")
    check(len(hashed) > 0 and pwd_a not in hashed, "库里没有明文密码", f"hash 长度={len(hashed)}")

    # 3. 用户名重复
    r = CLI.post("/api/auth/register", json={"username": user_a, "password": pwd_a})
    check(r.status_code == 409, "同名注册被拒 409", f"{r.status_code} {r.text[:120]}")

    # 4. 弱密码被拦
    r = CLI.post("/api/auth/register", json={"username": f"x{suffix}", "password": "123"})
    check(r.status_code == 422, "少于 6 位密码被拦 422", f"{r.status_code}")

    # 5. 登录拿 token
    r = CLI.post("/api/auth/login", json={"username": user_a, "password": pwd_a})
    ok = r.status_code == 200
    check(ok, "登录成功 200", f"{r.status_code} {r.text[:120]}")
    if not ok:
        return finish()
    data = r.json()
    token = data["access_token"]
    check(data.get("token_type") == "bearer", "返回 token_type=bearer", str(data.get("token_type")))
    check(len(token.split(".")) == 3, "token 是三段式 JWT", token[:24] + "...")
    check("password_hash" not in data.get("user", {}), "登录响应不回 password_hash", str(list(data.get("user", {}))))

    # 6. 错密码
    r = CLI.post("/api/auth/login", json={"username": user_a, "password": "WrongPwd999"})
    check(r.status_code == 401, "密码错误 401", f"{r.status_code} {r.text[:120]}")

    # 7. /me 带 token
    h = {"Authorization": f"Bearer {token}"}
    r = CLI.get("/api/auth/me", headers=h)
    ok = r.status_code == 200 and r.json().get("username") == user_a
    check(ok, "带 token 调 /api/auth/me 拿到正确用户名", f"{r.status_code} {r.text[:160]}")

    # 8. /me 不带 token → 401
    r = CLI.get("/api/auth/me")
    check(r.status_code == 401, "不带 token 调 /api/auth/me 返回 401", f"{r.status_code} {r.text[:120]}")

    # 9. 伪造 token → 401
    r = CLI.get("/api/auth/me", headers={"Authorization": "Bearer abc.def.ghi"})
    check(r.status_code == 401, "伪造 token 被拒 401", f"{r.status_code} {r.text[:120]}")

    return finish()


def finish() -> int:
    bad = [label for ok, label in results if not ok]
    print("\n" + "=" * 56)
    print(f"自测 A 共 {len(results)} 项，通过 {len(results) - len(bad)}，失败 {len(bad)}")
    if bad:
        for b in bad:
            print("  未通过：" + b)
        return 1
    print("自测 A 全部通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

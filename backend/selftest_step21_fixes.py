"""本轮修复的定向自测：AI 日志隔离、检查点唯一性、外发地址校验、配置优先级。

全部跑在内存库 + 进程内假服务上，不连 MySQL、不留数据。
运行：..\\.venv\\Scripts\\python.exe selftest_step21_fixes.py
"""

import os
import sys

from selftest_lib import AppEnv, Checks


def main() -> int:
    c = Checks("第21组 本轮修复（日志隔离/打卡唯一/外发地址/配置优先级）")
    env = AppEnv()
    try:
        import models
        from sqlalchemy import select

        tok_a = env.make_user("alice", "pass123456")
        tok_b = env.make_user("bob", "pass123456")
        tok_admin = env.make_user("root", "pass123456", role="admin")

        with env.session() as db:
            ua = db.scalar(select(models.User).where(models.User.username == "alice"))
            ub = db.scalar(select(models.User).where(models.User.username == "bob"))
            a_id, b_id = ua.id, ub.id
            db.add_all([
                models.AICallLog(user_id=a_id, business_type="plan_generate", status="success", total_tokens=100),
                models.AICallLog(user_id=a_id, business_type="review", status="success", total_tokens=50),
                models.AICallLog(user_id=b_id, business_type="knowledge_extract", status="failed", total_tokens=7),
            ])
            db.commit()
            b_log_id = db.scalar(
                select(models.AICallLog.id).where(models.AICallLog.user_id == b_id)
            )
            a_log_id = db.scalar(
                select(models.AICallLog.id).where(models.AICallLog.user_id == a_id)
            )

        # ---- 1. AI 日志：普通用户只见自己的 ----
        r = env.http("GET", "/api/admin/ai-logs", token=tok_a)
        c.eq("1.1 普通用户列表 200", r.status_code, 200)
        c.eq("1.2 普通用户只看到自己的 2 条", len(r.json()), 2)
        c.check("1.3 普通用户列表不含别人的", all(x["user_id"] == a_id for x in r.json()))
        r = env.http("GET", f"/api/admin/ai-logs?user_id={b_id}", token=tok_a)
        c.check("1.4 普通用户传别人的 user_id 也无效", all(x["user_id"] == a_id for x in r.json()))
        r = env.http("GET", "/api/admin/ai-logs", token=tok_admin)
        c.eq("1.5 管理员看到全部 3 条", len(r.json()), 3)
        r = env.http("GET", f"/api/admin/ai-logs?user_id={b_id}", token=tok_admin)
        c.eq("1.6 管理员可按 user_id 过滤", len(r.json()), 1)
        r = env.http("GET", "/api/admin/ai-logs")
        c.eq("1.7 未登录 401", r.status_code, 401)

        # ---- 2. AI 日志统计同口径 ----
        st_a = env.http("GET", "/api/admin/ai-logs/stats", token=tok_a).json()
        c.eq("2.1 普通用户统计只算自己（调用数）", st_a["total"], 2)
        c.eq("2.2 普通用户统计只算自己（token）", st_a["total_tokens"], 150)
        st_admin = env.http("GET", "/api/admin/ai-logs/stats", token=tok_admin).json()
        c.eq("2.3 管理员统计全部", st_admin["total"], 3)

        # ---- 3. AI 日志删除：只能删自己的 ----
        r = env.http("DELETE", f"/api/admin/ai-logs/{b_log_id}", token=tok_a)
        c.eq("3.1 普通用户删别人的日志 → 404", r.status_code, 404)
        r = env.http("DELETE", f"/api/admin/ai-logs/{a_log_id}", token=tok_a)
        c.eq("3.2 普通用户删自己的日志 → 200", r.status_code, 200)
        r = env.http("DELETE", f"/api/admin/ai-logs/{b_log_id}", token=tok_admin)
        c.eq("3.3 管理员可删任何一条", r.status_code, 200)

        # ---- 4. 系统扫描类接口仅管理员 ----
        for path in ("/api/admin/ai-models/local-scan", "/api/admin/ai-models/disk-models"):
            c.eq(f"4.x 普通用户访问 {path.split('/')[-1]} → 404",
                  env.http("GET", path, token=tok_a).status_code, 404)

        # ---- 5. 打卡唯一：同一任务重复打卡被拒 ----
        with env.session() as db:
            g = models.Goal(user_id=a_id, title="目标", daily_minutes=30)
            db.add(g)
            db.flush()
            p = models.Plan(user_id=a_id, goal_id=g.id, title="计划")
            db.add(p)
            db.flush()
            t = models.Task(plan_id=p.id, goal_id=g.id, user_id=a_id, day_index=1, title="任务")
            db.add(t)
            db.commit()
            task_id = t.id
        r1 = env.http("POST", "/api/checkins", token=tok_a, json={"task_id": task_id})
        r2 = env.http("POST", "/api/checkins", token=tok_a, json={"task_id": task_id})
        c.eq("5.1 第一次打卡 201", r1.status_code, 201)
        c.eq("5.2 第二次打卡 409", r2.status_code, 409)
        with env.session() as db:
            n = len(db.scalars(select(models.Checkin).where(models.Checkin.task_id == task_id)).all())
        c.eq("5.3 库里只有一条打卡", n, 1)
        # 数据库层唯一索引兜底：绕过接口直接插第二条会失败
        with env.session() as db:
            db.add(models.Checkin(task_id=task_id, user_id=a_id))
            failed = False
            try:
                db.commit()
            except Exception:
                db.rollback()
                failed = True
        c.check("5.4 数据库唯一索引兜底", failed)

        # 并发双击：两个请求同时打，最终也只能有一条
        import threading
        with env.session() as db:
            p2 = models.Plan(user_id=a_id, goal_id=task_id, title="并发计划")
            db.add(p2)
            db.flush()
            t2 = models.Task(plan_id=p2.id, goal_id=p2.goal_id, user_id=a_id, day_index=2, title="并发任务")
            db.add(t2)
            db.commit()
            task2_id = t2.id
        codes: list[int] = []

        def _hit() -> None:
            codes.append(
                env.http("POST", "/api/checkins", token=tok_a, json={"task_id": task2_id}).status_code
            )

        threads = [threading.Thread(target=_hit) for _ in range(2)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        with env.session() as db:
            n2 = len(db.scalars(select(models.Checkin).where(models.Checkin.task_id == task2_id)).all())
        c.check("5.5 并发双击只落一条、另一个请求 409",
                n2 == 1 and sorted(codes) == [201, 409], f"n={n2} codes={sorted(codes)}")

        # ---- 6. 外发地址校验（SSRF 面） ----
        import netclient
        for url in ("http://169.254.169.254/", "http://192.168.1.1/v1", "file:///etc/passwd", "ftp://x/y"):
            try:
                netclient.require_safe_outbound_url(url)
                c.check(f"6.x 拒绝 {url}", False)
            except netclient.UnsafeOutboundURLError:
                c.check(f"6.x 拒绝 {url}", True)
        for url in ("https://api.deepseek.com", "http://127.0.0.1:11434", "http://localhost:1234/v1"):
            try:
                netclient.require_safe_outbound_url(url)
                c.check(f"6.x 放行 {url}", True)
            except netclient.UnsafeOutboundURLError:
                c.check(f"6.x 放行 {url}", False)
        r = env.http("POST", "/api/user-models/test", token=tok_a, json={
            "name": "探针", "model": "m", "base_url": "http://169.254.169.254", "api_key": "sk-x",
        })
        c.eq("6.9 测试连接拒绝内网地址", r.json().get("category"), "unsafe_url")

        # ---- 7. 知识点提取：指定别人的资料 → 404 ----
        with env.session() as db:
            gb = models.Goal(user_id=b_id, title="B 的目标", daily_minutes=30)
            db.add(gb)
            db.flush()
            mb = models.Material(user_id=b_id, goal_id=gb.id, filename="b.txt", file_type="txt",
                                 file_path="x", content_text="秘密", parsed=True)
            db.add(mb)
            db.commit()
            b_material_id = mb.id
        r = env.http("POST", "/api/knowledge/extract", token=tok_a,
                     json={"goal_id": 999999, "material_id": b_material_id})
        c.eq("7.1 别人的资料不可借目标提取（404）", r.status_code, 404)

        # ---- 8. 登录：不存在的用户也走一次哈希，且统一 401 ----
        r1 = env.http("POST", "/api/auth/login", json={"username": "no-such-user", "password": "x123456"})
        r2 = env.http("POST", "/api/auth/login", json={"username": "alice", "password": "wrong-pass"})
        c.eq("8.1 不存在用户 401", r1.status_code, 401)
        c.eq("8.2 密码错 401", r2.status_code, 401)
        c.eq("8.3 两种失败文案一致", r1.json()["detail"], r2.json()["detail"])

        # ---- 9. desktop.apply_env：外部 json 不覆盖已有环境变量 ----
        import json as _json
        import tempfile
        from pathlib import Path
        project_root = str(Path(__file__).resolve().parent.parent)
        if project_root not in sys.path:
            sys.path.insert(0, project_root)
        import desktop
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "study-planner.config.json"
            cfg.write_text(_json.dumps({"DB_HOST": "from-json", "DB_NAME": "json-db"}), encoding="utf-8")
            old_cfg, old_local = desktop.config_file, desktop._local_file
            desktop.config_file = lambda: cfg
            desktop._local_file = lambda: Path(tmp) / "local.json"
            saved = {k: os.environ.get(k) for k in ("DB_HOST", "DB_NAME", "JWT_SECRET")}
            try:
                os.environ["DB_HOST"] = "from-env"
                os.environ.pop("DB_NAME", None)
                os.environ.pop("JWT_SECRET", None)
                desktop.apply_env()
                c.eq("9.1 已有环境变量优先", os.environ["DB_HOST"], "from-env")
                c.eq("9.2 json 补缺值", os.environ["DB_NAME"], "json-db")
                s1 = os.environ["JWT_SECRET"]
                c.check("9.3 JWT_SECRET 自动生成", len(s1) >= 32)
                os.environ.pop("JWT_SECRET")
                desktop.apply_env()
                c.eq("9.4 JWT_SECRET 重启后沿用", os.environ["JWT_SECRET"], s1)
            finally:
                desktop.config_file, desktop._local_file = old_cfg, old_local
                for k, v in saved.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
    finally:
        pass
    return c.done()


if __name__ == "__main__":
    sys.exit(main())

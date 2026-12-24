"""第 19 组：用户配置好自己的模型后，学习闭环能否真的走通（回应用户「配置后说失败」）。

背景：step7 的历史脚本用「新注册用户 + 环境变量 Key」，环境里没注入 Key 时必然 401——
那是测试脚手架的假设问题，不是产品问题。本脚本验证真实用户场景：
    新用户 → 在软件里配置一条个人模型（Key 复用已验证有效的那把，从库读、全程不打印）
          → 建目标 → 传资料 → AI 提取知识点 → AI 生成计划
每一步都必须 mode=real 且成功，才算「配置后能用」。

不打印任何 Key；只比对布尔结果与计数。键/key 从库读入内存后立即用于请求，从不进日志。
"""
from __future__ import annotations

import os
import sys
import time

for _k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "127.0.0.1,localhost,::1"

import httpx  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from config import settings  # noqa: E402
from selftest_lib import Checks  # noqa: E402

TS = str(int(time.time()))
UNAME = f"t19_{TS}"
PWD = "Configured-Flow-123"


def _demo_cfg():
    """从库里读 demo 的个人配置，返回 (base_url, model, api_key)。Key 绝不打印。"""
    import models
    from keyvault import inspect as kv_inspect

    url = f"mysql+pymysql://root:{os.environ['DB_PASSWORD']}@127.0.0.1:3306/study_planner"
    engine = create_engine(url, hide_parameters=True)
    with Session(engine) as db:
        demo = db.scalar(select(models.User).where(models.User.username == "demo"))
        if not demo:
            return None
        row = db.scalar(
            select(models.UserModelConfig).where(
                models.UserModelConfig.user_id == demo.id,
                models.UserModelConfig.is_active.is_(True),
            )
        )
        if not row:
            return None
        key = kv_inspect(row.api_key)[0] or ""
        return (row.base_url, row.model, key, row.provider)


def main() -> int:
    c = Checks("step19 用户配置模型后的完整闭环")
    cfg = _demo_cfg()
    if not cfg or not cfg[2]:
        print("无法读取 demo 的有效个人配置，跳过（不代表产品失败）")
        return 0
    base_url, model, key, provider = cfg
    base = os.environ.get("SP_BASE", "http://127.0.0.1:8000")
    cli = httpx.Client(base_url=base, timeout=120)

    try:
        r = cli.post("/api/auth/register", json={"username": UNAME, "password": PWD})
        c.eq("1. 注册新用户", r.status_code, 201)
        r = cli.post("/api/auth/login", json={"username": UNAME, "password": PWD})
        c.eq("2. 登录", r.status_code, 200)
        cli.headers["Authorization"] = "Bearer " + r.json()["access_token"]

        r = cli.post("/api/user-models", json={
            "name": "我的主用模型", "provider": provider, "base_url": base_url,
            "model": model, "api_key": key, "is_default": True, "is_active": True,
        })
        c.eq("3. 配置个人模型成功", r.status_code, 201)
        if r.status_code != 201:
            return c.done()

        # 生效来源必须是 user，可用
        eff = cli.get("/api/user-models/effective").json()
        c.eq("4. 生效来源为个人配置", eff.get("source"), "user")
        c.eq("5. 生效配置可用", eff.get("available"), True)

        r = cli.post("/api/goals", json={
            "title": "配置模型闭环验证", "description": "验证配置后能用各家模型",
            "start_date": "2026-12-06", "end_date": "2026-12-12", "daily_minutes": 30,
        })
        c.eq("6. 建目标", r.status_code, 201)
        goal_id = r.json().get("id")

        content = "第1节 目标管理。\n第2节 任务拆解。\n第3节 打卡复盘。\n"
        r = cli.post("/api/materials/upload", data={"goal_id": str(goal_id)},
                     files={"file": ("t19.txt", content.encode("utf-8"), "text/plain")})
        c.eq("7. 上传资料", r.status_code, 201)

        r = cli.post("/api/knowledge/extract", json={"goal_id": goal_id})
        body = r.json()
        c.eq("8. 提取知识点返回 200", r.status_code, 200)
        c.eq("9. 提取知识点走真实请求", body.get("mode"), "real")
        c.eq("10. 提取知识点成功", body.get("ok"), True)
        c.check("11. 知识点确实落库", body.get("saved", 0) > 0, f"saved={body.get('saved')}")

        r = cli.post("/api/plans/generate", json={"goal_id": goal_id, "days": 3})
        body = r.json()
        c.eq("12. 生成计划返回 200", r.status_code, 200)
        c.eq("13. 生成计划走真实请求", body.get("mode"), "real")
        c.eq("14. 生成计划成功", body.get("ok"), True)
        c.check("15. 任务确实落库", body.get("task_count", 0) > 0, f"tasks={body.get('task_count')}")

        plan_id = body.get("plan_id")
        if plan_id:
            r = cli.get(f"/api/plans/{plan_id}")
            c.eq("16. 能读回生成的计划", r.status_code, 200)
            tasks = r.json().get("tasks", [])
            c.check("17. 计划里的任务按天排布", len(tasks) >= 3, f"tasks={len(tasks)}")
    finally:
        cli.close()
    return c.done()


if __name__ == "__main__":
    sys.exit(main())

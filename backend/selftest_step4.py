"""第 4 步自测：AI 按天生成计划 + 任务表。

跑法（服务已启动）：
    cd backend
    ..\\.venv\\Scripts\\python.exe selftest_step4.py
"""

import io
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

BASE = os.environ.get("SELFTEST_BASE", "http://127.0.0.1:8000")
CLI = httpx.Client(base_url=BASE, timeout=60)

results: list[tuple[bool, str]] = []


def check(ok: bool, label: str, extra: str = "") -> bool:
    results.append((ok, label))
    print(f"{'[通过]' if ok else '[失败]'} {label}" + (f"\n       {extra}" if extra else ""))
    return ok


def hdr(tok: str) -> dict:
    return {"Authorization": f"Bearer {tok}"}


def login(name: str, pwd: str) -> str | None:
    r = CLI.post("/api/auth/login", json={"username": name, "password": pwd})
    return r.json()["access_token"] if r.status_code == 200 else None


def make_txt(text: str) -> bytes:
    return text.encode("utf-8")


def main() -> int:
    sfx = str(int(time.time()))[-6:]
    ua, ub = f"p4_a_{sfx}", f"p4_b_{sfx}"
    pw = "Pass_1234"
    for u in (ua, ub):
        CLI.post("/api/auth/register", json={"username": u, "password": pw})
    ta, tb = login(ua, pw), login(ub, pw)
    check(bool(ta and tb), "A/B 注册登录", f"{ua} / {ub}")
    if not (ta and tb):
        return finish()

    # 目标 1：给起止日期（14 天）
    start = date.today()
    end = start + timedelta(days=13)
    r = CLI.post(
        "/api/goals",
        headers=hdr(ta),
        json={
            "title": "两周搞定 FastAPI",
            "description": "从零到能写 CRUD 接口",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "daily_minutes": 90,
        },
    )
    goal = r.json()
    check(r.status_code == 201, "建目标（14 天）", f"id={goal['id']} {goal['start_date']}→{goal['end_date']}")

    r = CLI.post("/api/goals", headers=hdr(tb), json={"title": "B 的目标", "daily_minutes": 30})
    goal_b = r.json()

    # 目标 2：不起止日期（应默认 7 天）
    r = CLI.post("/api/goals", headers=hdr(ta), json={"title": "没日期的目标", "daily_minutes": 45})
    goal_plain = r.json()

    # 上传资料
    txt = "FastAPI 是基于 Starlette 的 Web 框架。\nPydantic 负责数据校验。\n依赖注入用 Depends。\n" * 20
    for gid in (goal["id"], goal_plain["id"]):
        r = CLI.post(
            "/api/materials/upload",
            headers=hdr(ta),
            data={"goal_id": gid},
            files={"file": ("fastapi.txt", make_txt(txt), "text/plain")},
        )
        assert r.status_code == 201, r.text

    # 提知识点
    r = CLI.post("/api/knowledge/extract", headers=hdr(ta), json={"goal_id": goal["id"]})
    check(r.status_code == 200 and r.json()["saved"] > 0, "先提知识点（给计划当依据）", r.text[:120])

    # ---------- 1 无资料时生成 ----------
    r = CLI.post("/api/plans/generate", headers=hdr(tb), json={"goal_id": goal_b["id"]})
    check(r.status_code == 400, "没资料时生成计划给 400", f"{r.status_code} {r.text[:140]}")

    # ---------- 2 正常生成 ----------
    r = CLI.post("/api/plans/generate", headers=hdr(ta), json={"goal_id": goal["id"]})
    ok = r.status_code == 200 and r.json()["ok"] is True
    check(ok, "生成计划 200 且 ok=true", f"{r.status_code} {r.text[:200]}")
    if not ok:
        return finish()
    gen = r.json()
    plan_id = gen["plan_id"]
    check(gen["days"] == 14, "天数按起止日期算出 14 天", f"days={gen['days']}")
    check(gen["task_count"] == 14, "落库 14 条任务", f"task_count={gen['task_count']}")
    check(gen["mode"] == "mock", "当前 mock 模式", gen["mode"])

    # ---------- 3 计划详情 ----------
    r = CLI.get(f"/api/plans/{plan_id}", headers=hdr(ta))
    ok = r.status_code == 200
    check(ok, "计划详情能查到", f"{r.status_code}")
    if ok:
        plan = r.json()
        tasks = plan["tasks"]
        check(len(tasks) == 14, "详情里带 14 条任务", f"{len(tasks)}")
        idx = [t["day_index"] for t in tasks]
        check(idx == list(range(1, 15)), "day_index 连续 1..14", str(idx[:8]) + "…")
        dates = [t["task_date"] for t in tasks]
        expect = [(start + timedelta(days=i)).isoformat() for i in range(14)]
        check(dates == expect, "task_date 按天连续（从目标开始日算）", f"{dates[0]} → {dates[-1]}")
        check(all(t["status"] == "pending" for t in tasks), "新任务状态全是 pending", "")
        check(all(t["est_minutes"] >= 5 for t in tasks), "est_minutes 都合法", str([t["est_minutes"] for t in tasks][:5]))
        check(all(t["title"] for t in tasks), "每条任务都有标题", "")
        check(all(t["acceptance"] for t in tasks), "每条任务都有验收方式", "")
        check(plan["source_summary"] and "知识点" in plan["source_summary"], "记录了依据的资料摘要", plan["source_summary"])

    # ---------- 4 任务接口 ----------
    r = CLI.get("/api/tasks", headers=hdr(ta), params={"goal_id": goal["id"]})
    check(r.status_code == 200 and len(r.json()) == 14, "GET /api/tasks 按目标查 14 条", f"{len(r.json()) if r.status_code==200 else '-'}")

    r = CLI.get("/api/tasks", headers=hdr(ta), params={"goal_id": goal["id"], "status": "pending"})
    check(len(r.json()) == 14, "按状态过滤 pending 14 条", str(len(r.json())))

    r = CLI.get("/api/tasks", headers=hdr(ta), params={"task_date": start.isoformat()})
    check(len(r.json()) == 1, "按日期过滤今天 1 条", str(len(r.json())))

    r = CLI.get("/api/tasks/today", headers=hdr(ta))
    ok = r.status_code == 200
    check(ok, "GET /api/tasks/today 能用", f"{r.status_code} 共 {len(r.json()) if ok else '-'} 条")

    # ---------- 5 days 参数 ----------
    r = CLI.post("/api/plans/generate", headers=hdr(ta), json={"goal_id": goal_plain["id"], "days": 5})
    ok = r.status_code == 200 and r.json()["days"] == 5
    check(ok, "显式 days=5 生效（无日期目标默认 7，这里覆盖）", f"{r.status_code} {r.text[:120]}")

    # ---------- 6 重新生成清掉旧计划 ----------
    r = CLI.post("/api/plans/generate", headers=hdr(ta), json={"goal_id": goal_plain["id"], "days": 3, "replace": True})
    check(r.status_code == 200 and r.json()["days"] == 3, "重新生成 days=3", r.text[:120])
    r = CLI.get("/api/plans", headers=hdr(ta), params={"goal_id": goal_plain["id"]})
    plans = r.json()
    check(len(plans) == 1, "replace=true 后只剩 1 个计划（旧的没打卡被清）", f"共 {len(plans)} 个")
    r = CLI.get("/api/tasks", headers=hdr(ta), params={"goal_id": goal_plain["id"]})
    check(len(r.json()) == 3, "旧任务的 5 条也被级联清掉，只剩 3 条", str(len(r.json())))

    # ---------- 7 有打卡的旧计划要保留 ----------
    r = CLI.post("/api/plans/generate", headers=hdr(ta), json={"goal_id": goal_plain["id"], "days": 2})
    plan2 = r.json()["plan_id"]
    r = CLI.get("/api/tasks", headers=hdr(ta), params={"plan_id": plan2})
    t0 = r.json()[0]["id"]
    r = CLI.put(f"/api/tasks/{t0}/status", headers=hdr(ta), json={"status": "done"})
    check(r.status_code == 200 and r.json()["status"] == "done", "把一条任务标记 done", f"{r.status_code}")

    r = CLI.post("/api/plans/generate", headers=hdr(ta), json={"goal_id": goal_plain["id"], "days": 4, "replace": True})
    check(r.status_code == 200, "再生成一次（replace=true）", r.text[:100])
    r = CLI.get("/api/plans", headers=hdr(ta), params={"goal_id": goal_plain["id"]})
    plans = r.json()
    ids = [p["id"] for p in plans]
    check(plan2 in ids, "有打卡记录的旧计划被保留下来", f"现有计划 {ids}，含旧 {plan2}")
    check(len(plans) == 2, "新旧计划共存 2 个", f"共 {len(plans)} 个")

    # ---------- 8 DayAI 校验 ----------
    from schemas import DayAI

    raw = [
        {"day_index": 1, "title": "正常一天", "content": "c", "acceptance": "a", "est_minutes": 60},
        {"day_index": 2, "title": "", "est_minutes": 30},                  # 空标题 → 丢
        {"day_index": 3, "title": "分钟写成字符串", "est_minutes": "90分钟"},  # 能转 → 留
        {"day_index": 4, "title": "小时写法", "est_minutes": "1.5小时"},      # 转 60 → 留
        {"day_index": 999, "title": "天数越界", "est_minutes": 30},          # 越界 → 丢
        "不是对象",                                                          # 丢
    ]
    kept, reasons = [], []
    for i, it in enumerate(raw, 1):
        if not isinstance(it, dict):
            reasons.append(f"第{i}条不是对象")
            continue
        try:
            kept.append(DayAI.model_validate(it))
        except Exception:
            reasons.append(f"第{i}条不合格")
    check(len(kept) == 3, "DayAI 坏数据丢弃，留 3 条", f"留下={[k.title for k in kept]}")
    check(len(reasons) == 3, "丢弃原因 3 条", str(reasons))
    check(any(k.est_minutes == 90 for k in kept), "『90分钟』转成 90", str([k.est_minutes for k in kept]))

    # ---------- 9 无资料生成（另一个用户）----------
    r = CLI.post("/api/plans/generate", headers=hdr(tb), json={"goal_id": goal_b["id"]})
    check(r.status_code == 400, "B 没资料生成计划也是 400", f"{r.status_code}")

    # ---------- 10 越权 ----------
    r = CLI.get(f"/api/plans/{plan_id}", headers=hdr(tb))
    check(r.status_code == 404, "★B 查 A 的计划详情 404", f"{r.status_code} {r.text[:80]}")

    r = CLI.get("/api/plans", headers=hdr(tb), params={"goal_id": goal["id"]})
    check(len(r.json()) == 0, "★B 查 A 目标的计划列表为空", str(len(r.json())))

    r = CLI.post("/api/plans/generate", headers=hdr(tb), json={"goal_id": goal["id"]})
    check(r.status_code == 404, "★B 给 A 的目标生成计划 404", f"{r.status_code} {r.text[:80]}")

    r = CLI.get("/api/tasks", headers=hdr(tb), params={"goal_id": goal["id"]})
    check(len(r.json()) == 0, "★B 查 A 目标的任务为空", str(len(r.json())))

    r = CLI.get("/api/tasks", headers=hdr(tb))
    check(len(r.json()) == 0, "★B 全量任务列表为空", str(len(r.json())))

    # B 用自己的 task id 猜 A 的
    r = CLI.get("/api/tasks", headers=hdr(ta), params={"goal_id": goal["id"]})
    a_task_id = r.json()[0]["id"]
    r = CLI.put(f"/api/tasks/{a_task_id}/status", headers=hdr(tb), json={"status": "done"})
    check(r.status_code == 404, "★B 改 A 的任务状态 404", f"{r.status_code} {r.text[:80]}")

    r = CLI.delete(f"/api/plans/{plan_id}", headers=hdr(tb))
    check(r.status_code == 404, "★B 删 A 的计划 404", f"{r.status_code}")

    # ---------- 11 非法 status ----------
    r = CLI.put(f"/api/tasks/{a_task_id}/status", headers=hdr(ta), json={"status": "flying"})
    check(r.status_code == 422, "非法 status 被 422 拦住", f"{r.status_code}")

    # ---------- 12 done 时补打卡 ----------
    from database import SessionLocal
    import models as M

    r = CLI.put(f"/api/tasks/{a_task_id}/status", headers=hdr(ta), json={"status": "done"})
    with SessionLocal() as db:
        cnt = db.query(M.Checkin).filter(M.Checkin.task_id == a_task_id).count()
    check(cnt == 1, "标记 done 时自动补一条打卡记录", f"checkin 条数={cnt}")

    r = CLI.put(f"/api/tasks/{a_task_id}/status", headers=hdr(ta), json={"status": "pending"})
    with SessionLocal() as db:
        cnt = db.query(M.Checkin).filter(M.Checkin.task_id == a_task_id).count()
    check(cnt == 0, "改回 pending 时打卡记录被撤掉", f"checkin 条数={cnt}")

    return finish()


def finish() -> int:
    bad = [label for ok, label in results if not ok]
    print("\n" + "=" * 56)
    print(f"自测 4 共 {len(results)} 项，通过 {len(results) - len(bad)}，失败 {len(bad)}")
    if bad:
        for b in bad:
            print("  未通过：" + b)
        return 1
    print("自测 4 全部通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

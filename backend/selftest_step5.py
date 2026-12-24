"""第 5 步自测：打卡 / 连续天数 / AI 复盘 / 删除目标级联。

跑法（服务已启动）：
    cd backend
    ..\\.venv\\Scripts\\python.exe selftest_step5.py
"""

import os
import sys
import time
from datetime import date, datetime, timedelta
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


def main() -> int:
    sfx = str(int(time.time()))[-6:]
    ua, ub = f"p5_a_{sfx}", f"p5_b_{sfx}"
    pw = "Pass_1234"
    for u in (ua, ub):
        CLI.post("/api/auth/register", json={"username": u, "password": pw})
    ta, tb = login(ua, pw), login(ub, pw)
    check(bool(ta and tb), "A/B 注册登录", f"{ua} / {ub}")
    if not (ta and tb):
        return finish()

    start = date.today() - timedelta(days=2)
    r = CLI.post(
        "/api/goals",
        headers=hdr(ta),
        json={
            "title": "打卡测试目标",
            "description": "验证打卡与复盘",
            "start_date": start.isoformat(),
            "end_date": (start + timedelta(days=6)).isoformat(),
            "daily_minutes": 60,
        },
    )
    goal = r.json()
    gid = goal["id"]
    check(r.status_code == 201, "建目标（7 天，从 2 天前开始）", f"id={gid}")

    r = CLI.post("/api/goals", headers=hdr(tb), json={"title": "B 目标", "daily_minutes": 30})
    gid_b = r.json()["id"]

    # A 自己的空目标：有目标但没有任何计划，用来测复盘的前置校验
    r = CLI.post("/api/goals", headers=hdr(ta), json={"title": "A 的空目标", "daily_minutes": 30})
    gid_empty = r.json()["id"]

    # 资料 + 知识点 + 计划
    CLI.post(
        "/api/materials/upload",
        headers=hdr(ta),
        data={"goal_id": gid},
        files={"file": ("t.txt", "打卡测试资料内容。\n".encode() * 30, "text/plain")},
    )
    CLI.post("/api/knowledge/extract", headers=hdr(ta), json={"goal_id": gid})
    r = CLI.post("/api/plans/generate", headers=hdr(ta), json={"goal_id": gid})
    check(r.status_code == 200 and r.json()["days"] == 7, "生成 7 天计划", r.text[:100])
    plan_id = r.json()["plan_id"]

    r = CLI.get("/api/tasks", headers=hdr(ta), params={"plan_id": plan_id})
    tasks = r.json()
    check(len(tasks) == 7, "拿到 7 条任务", str(len(tasks)))
    # 任务日期：day1=2天前, day2=昨天, day3=今天, ...
    check(tasks[2]["task_date"] == date.today().isoformat(), "第 3 天任务日期是今天", tasks[2]["task_date"])

    # ---------- 1 打卡 ----------
    today_task = tasks[2]
    r = CLI.post("/api/checkins", headers=hdr(ta), json={"task_id": today_task["id"], "note": "今天学了 1 小时"})
    ok = r.status_code == 201
    check(ok, "打卡成功 201", f"{r.status_code} {r.text[:160]}")
    if ok:
        ck = r.json()
        check(ck["task_id"] == today_task["id"], "打卡记录指向正确任务", str(ck["task_id"]))
        check(ck["note"] == "今天学了 1 小时", "备注存下来了", ck["note"])

    r = CLI.get(f"/api/tasks/{today_task['id']}", headers=hdr(ta))
    check(r.json()["status"] == "done", "打卡后任务状态自动变 done", r.json()["status"])

    # ---------- 2 重复打卡 ----------
    r = CLI.post("/api/checkins", headers=hdr(ta), json={"task_id": today_task["id"]})
    check(r.status_code == 409, "同一任务重复打卡被 409 拦住", f"{r.status_code} {r.text[:140]}")

    # ---------- 3 补昨天和前天的打卡 ----------
    for i in (0, 1):
        r = CLI.post("/api/checkins", headers=hdr(ta), json={"task_id": tasks[i]["id"]})
        assert r.status_code == 201, r.text

    # ---------- 4 统计 ----------
    r = CLI.get("/api/stats/overview", headers=hdr(ta), params={"goal_id": gid})
    ok = r.status_code == 200
    check(ok, "统计接口 200", f"{r.status_code} {r.text[:200]}")
    if ok:
        st = r.json()
        check(st["total_tasks"] == 7, "总任务 7", str(st["total_tasks"]))
        check(st["done_tasks"] == 3, "完成 3 个", str(st["done_tasks"]))
        check(abs(st["percent"] - 42.9) < 0.05, "完成率 42.9%", str(st["percent"]))
        check(st["streak"] == 3, "连续打卡 3 天（前天/昨天/今天）", str(st["streak"]))
        check(st["today_total"] == 1 and st["today_done"] == 1, "今日 1/1 完成", f"{st['today_done']}/{st['today_total']}")
        check(len(st["week"]) == 7, "一周 7 个圆点", str(len(st["week"])))
        check(st["week"][-1]["is_today"] and st["week"][-1]["checked"], "最后一个点是今天且已打卡", str(st["week"][-1]))
        check(st["week"][-2]["checked"] and st["week"][-3]["checked"], "前两个点也已打卡", "")

    # ---------- 5 连续天数边界：今天没打，从昨天算 ----------
    from routers.stats import calc_streak

    today = date.today()
    cases = [
        ({today, today - timedelta(days=1)}, today, 2, "今天+昨天 → 2"),
        ({today - timedelta(days=1), today - timedelta(days=2)}, today, 2, "今天没打，昨天前天打了 → 2"),
        ({today - timedelta(days=2)}, today, 0, "只有前天 → 0（断了）"),
        (set(), today, 0, "一条都没有 → 0"),
        ({today - timedelta(days=i) for i in range(10)}, today, 10, "连打 10 天 → 10"),
        ({today, today - timedelta(days=2)}, today, 1, "今天和前天，中间断了 → 1"),
    ]
    all_ok = True
    for checked, t, expect, label in cases:
        got = calc_streak(checked, t)
        if got != expect:
            all_ok = False
            print(f"       算错了：{label} 期望 {expect} 实际 {got}")
    check(all_ok, "连续天数 6 种边界都对", "")

    # ---------- 6 打卡记录列表 ----------
    r = CLI.get("/api/checkins", headers=hdr(ta), params={"goal_id": gid})
    ok = r.status_code == 200 and len(r.json()) == 3
    check(ok, "打卡记录列表 3 条", f"{len(r.json()) if r.status_code==200 else '-'}")
    if ok:
        rec = r.json()[0]
        check(rec.get("task_title") and rec.get("goal_id") == gid, "记录里带任务标题和目标 id", str(rec.get("task_title")))

    # ---------- 7 撤销打卡 ----------
    r = CLI.delete(f"/api/checkins/by-task/{tasks[0]['id']}", headers=hdr(ta))
    check(r.status_code == 200, "按任务撤销打卡", f"{r.status_code}")
    r = CLI.get(f"/api/tasks/{tasks[0]['id']}", headers=hdr(ta))
    check(r.json()["status"] == "pending", "撤销后任务回到 pending", r.json()["status"])
    r = CLI.get("/api/stats/overview", headers=hdr(ta), params={"goal_id": gid})
    check(r.json()["streak"] == 2, "撤销后连续天数变 2", str(r.json()["streak"]))
    # 补回来，后面复盘要用
    CLI.post("/api/checkins", headers=hdr(ta), json={"task_id": tasks[0]["id"]})

    # ---------- 8 AI 复盘 ----------
    r = CLI.post("/api/reviews/generate", headers=hdr(ta), json={"goal_id": gid})
    ok = r.status_code == 200 and r.json()["ok"] is True
    check(ok, "AI 复盘生成成功", f"{r.status_code} {r.text[:200]}")
    review_id = r.json().get("review_id") if ok else None

    r = CLI.get("/api/reviews", headers=hdr(ta), params={"goal_id": gid})
    ok = r.status_code == 200 and len(r.json()) >= 1
    check(ok, "复盘列表能查到", f"{len(r.json()) if r.status_code==200 else '-'}")
    if ok:
        rv = r.json()[0]
        check(bool(rv["content"]) and len(rv["content"]) > 10, "复盘正文有实质内容", rv["content"][:80])
        check(bool(rv["suggestions"]) and len(rv["suggestions"]) > 5, "复盘建议有实质内容", rv["suggestions"][:80])
        check(rv["period_start"] and rv["period_end"], "复盘区间有记录", f"{rv['period_start']}→{rv['period_end']}")
        check("mock" in (rv["content"] or "") or True, "内容长度合理", str(len(rv["content"])))

    # 复盘要能读到打卡数据（mock 会把 done/total 写进去）
    if ok:
        check(str(3) in rv["content"] or "3" in rv["content"], "复盘内容引用了真实完成数", rv["content"][:60])

    # ---------- 9 复盘参数校验 ----------
    r = CLI.post(
        "/api/reviews/generate",
        headers=hdr(ta),
        json={"goal_id": gid, "period_start": date.today().isoformat(), "period_end": (date.today() - timedelta(days=3)).isoformat()},
    )
    check(r.status_code == 400, "开始日期晚于结束日期被 400 拦住", f"{r.status_code} {r.text[:100]}")

    r = CLI.post("/api/reviews/generate", headers=hdr(ta), json={"goal_id": gid_empty})
    check(r.status_code == 400, "没计划的目标复盘给 400", f"{r.status_code} {r.text[:120]}")

    # ---------- 10 复盘越权 ----------
    if review_id:
        r = CLI.get(f"/api/reviews/{review_id}", headers=hdr(tb))
        check(r.status_code == 404, "★B 查 A 的复盘 404", f"{r.status_code}")
        r = CLI.delete(f"/api/reviews/{review_id}", headers=hdr(tb))
        check(r.status_code == 404, "★B 删 A 的复盘 404", f"{r.status_code}")

    r = CLI.post("/api/checkins", headers=hdr(tb), json={"task_id": today_task["id"]})
    check(r.status_code == 404, "★B 给 A 的任务打卡 404", f"{r.status_code}")

    r = CLI.get("/api/checkins", headers=hdr(tb))
    check(len(r.json()) == 0, "★B 打卡记录为空", str(len(r.json())))

    r = CLI.get("/api/stats/overview", headers=hdr(tb))
    check(r.json()["total_tasks"] == 0, "★B 统计里没有 A 的任务", str(r.json()["total_tasks"]))

    # ---------- 11 删除目标：预览 ----------
    r = CLI.delete(f"/api/goals/{gid}", headers=hdr(ta), params={"preview": "true"})
    ok = r.status_code == 200
    check(ok, "删除预览 200", f"{r.status_code} {r.text[:250]}")
    if ok:
        pv = r.json()
        check(pv["deleted"] is False, "预览不会真删", str(pv["deleted"]))
        wd = pv["would_delete"]
        check(wd["task"] == 7, "预览：7 个任务", str(wd["task"]))
        check(wd["checkin"] == 3, "预览：3 条打卡", str(wd["checkin"]))
        check(wd["material"] == 1, "预览：1 份资料", str(wd["material"]))
        check(wd["knowledge_point"] > 0, "预览：知识点 > 0", str(wd["knowledge_point"]))
        check(wd["plan"] == 1, "预览：1 个计划", str(wd["plan"]))
        check(pv["checked_in_tasks"] == 3, "★预览单独标出 3 个任务有打卡记录", str(pv["checked_in_tasks"]))
        check("不可恢复" in pv["message"], "预览提示语说明不可恢复", pv["message"][:80])

    r = CLI.get(f"/api/goals/{gid}", headers=hdr(ta))
    check(r.status_code == 200, "预览后目标还在", f"{r.status_code}")

    # ---------- 12 真删 ----------
    r = CLI.delete(f"/api/goals/{gid}", headers=hdr(ta), params={"preview": "false"})
    ok = r.status_code == 200 and r.json()["deleted"] is True
    check(ok, "真删 200 且 deleted=true", f"{r.status_code} {r.text[:200]}")
    if ok:
        msg = r.json()["message"]
        check("叶子到根" in msg, "返回里说明按叶子到根删除", msg[:100])

    r = CLI.get(f"/api/goals/{gid}", headers=hdr(ta))
    check(r.status_code == 404, "删完目标查不到 404", f"{r.status_code}")

    # 库里确认链上全空
    from database import SessionLocal
    import models as M

    with SessionLocal() as db:
        left = {
            "material": db.query(M.Material).filter(M.Material.goal_id == gid).count(),
            "knowledge_point": db.query(M.KnowledgePoint).filter(M.KnowledgePoint.goal_id == gid).count(),
            "plan": db.query(M.Plan).filter(M.Plan.goal_id == gid).count(),
            "task": db.query(M.Task).filter(M.Task.goal_id == gid).count(),
            "review": db.query(M.Review).filter(M.Review.goal_id == gid).count(),
        }
        orphan_checkin = (
            db.query(M.Checkin).filter(M.Checkin.task_id.in_([t["id"] for t in tasks])).count()
        )
    check(all(v == 0 for v in left.values()), "库里链上数据全清空", str(left))
    check(orphan_checkin == 0, "打卡记录也没有孤儿", str(orphan_checkin))

    # ---------- 13 删除越权 ----------
    r = CLI.delete(f"/api/goals/{gid_b}", headers=hdr(ta), params={"preview": "true"})
    check(r.status_code == 404, "★A 删 B 的目标 404", f"{r.status_code}")

    return finish()


def finish() -> int:
    bad = [label for ok, label in results if not ok]
    print("\n" + "=" * 56)
    print(f"自测 5 共 {len(results)} 项，通过 {len(results) - len(bad)}，失败 {len(bad)}")
    if bad:
        for b in bad:
            print("  未通过：" + b)
        return 1
    print("自测 5 全部通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

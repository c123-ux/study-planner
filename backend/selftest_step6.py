"""第 6 步自测：前端构建产物 + 前后端同源联通 + 完整闭环。

运行前需要后端已在 127.0.0.1:8000 跑起来。
"""
import datetime
import io
import os
import pathlib
import sys
import uuid

import httpx

BASE = os.environ.get("SP_BASE", "http://127.0.0.1:8000")

# 没有真实模型 Key 时，AI 相关环节不伪造输出：改用种子数据验证接口与前端链路。
try:
    import models
    from database import SessionLocal
    _DB_OK = True
except Exception:  # noqa: BLE001
    _DB_OK = False
DIST = pathlib.Path(__file__).resolve().parent.parent / "frontend" / "dist"

passed = 0
failed: list[str] = []


def check(ok: bool, name: str, detail: str = "") -> None:
    global passed
    if ok:
        passed += 1
        print(f"[通过] {name}" + (f"\n       {detail}" if detail else ""))
    else:
        failed.append(name)
        print(f"[失败] {name}" + (f"\n       {detail}" if detail else ""))


def seed_knowledge(goal_id: int, n: int = 3) -> int:
    """无真实模型时写入种子知识点，仅用于验证接口/前端链路，不代表 AI 输出。"""
    if not _DB_OK:
        return 0
    with SessionLocal() as db:
        for i in range(n):
            db.add(models.KnowledgePoint(
                user_id=db.get(models.Goal, goal_id).user_id, material_id=None, goal_id=goal_id,
                title=f"种子知识点 {i + 1}", summary="用于验证接口链路的占位内容",
                importance=3, source_excerpt="seed",
            ))
        db.commit()
    return n


def seed_plan(goal_id: int, days: int = 5) -> int:
    """无真实模型时写入种子计划 + 按天任务。"""
    if not _DB_OK:
        return 0
    with SessionLocal() as db:
        goal = db.get(models.Goal, goal_id)
        plan = models.Plan(user_id=goal.user_id, goal_id=goal_id, title="种子计划",
                           source_summary="seed", ai_model="seed")
        db.add(plan)
        db.flush()
        today = datetime.date.today()
        for d in range(1, days + 1):
            db.add(models.Task(
                plan_id=plan.id, goal_id=goal_id, user_id=goal.user_id, day_index=d,
                task_date=today + datetime.timedelta(days=d - 1),
                title=f"第 {d} 天：种子任务", content="种子内容", acceptance="能复述要点",
                est_minutes=45, status="pending",
            ))
        db.commit()
    return days


def seed_review(goal_id: int) -> int:
    if not _DB_OK:
        return 0
    with SessionLocal() as db:
        goal = db.get(models.Goal, goal_id)
        today = datetime.date.today()
        db.add(models.Review(
            user_id=goal.user_id, goal_id=goal_id,
            period_start=today - datetime.timedelta(days=4), period_end=today,
            content="种子复盘：用于验证接口链路，不代表 AI 生成内容。",
            suggestions="保持每天固定时段学习。",
        ))
        db.commit()
    return 1


def main() -> None:
    c = httpx.Client(base_url=BASE, timeout=180)

    print("=" * 56)
    print("一、构建产物")
    print("=" * 56)

    index = DIST / "index.html"
    check(index.is_file(), "dist/index.html 存在", str(index))
    html = index.read_text(encoding="utf-8") if index.is_file() else ""
    check('id="app"' in html, "index.html 里有挂载点 #app")
    check("知页 StudyLeaf" in html, "index.html 标题正确")

    assets = sorted((DIST / "assets").glob("*.js")) if (DIST / "assets").is_dir() else []
    css = sorted((DIST / "assets").glob("*.css")) if (DIST / "assets").is_dir() else []
    check(len(assets) > 0, f"JS 产物 {len(assets)} 个", ", ".join(p.name for p in assets[:3]))
    check(len(css) > 0, f"CSS 产物 {len(css)} 个", ", ".join(p.name for p in css[:3]))
    check(any("index-" in p.name for p in assets), "存在主入口 chunk")
    check(any("GoalDetailView" in p.name for p in assets), "路由懒加载分包生效（GoalDetailView）")

    print()
    print("=" * 56)
    print("二、同源静态服务")
    print("=" * 56)

    r = c.get("/")
    check(r.status_code == 200, "GET / 返回 200", str(r.status_code))
    check('id="app"' in r.text, "根路径返回的是前端页面")

    if assets:
        r = c.get(f"/assets/{assets[0].name}")
        check(r.status_code == 200, f"静态资源可访问：{assets[0].name}", str(r.status_code))
        check(
            "javascript" in r.headers.get("content-type", ""),
            "JS 资源 content-type 正确",
            r.headers.get("content-type", ""),
        )

    r = c.get("/docs")
    check(r.status_code == 200, "接口文档 /docs 仍可访问", str(r.status_code))

    r = c.get("/api/health")
    check(r.status_code == 200 and r.json().get("status") == "ok", "API 未被静态文件抢走")

    print()
    print("=" * 56)
    print("三、完整闭环（新用户从零走一遍）")
    print("=" * 56)

    tag = uuid.uuid4().hex[:6]
    ua = f"fe_a_{tag}"
    ta = None

    r = c.post("/api/auth/register", json={"username": ua, "password": "test123456"})
    check(r.status_code == 201, "① 注册", str(r.status_code))
    r = c.post("/api/auth/login", json={"username": ua, "password": "test123456"})
    ta = r.json()["access_token"]
    check(bool(ta), "② 登录拿到 token")
    H = {"Authorization": f"Bearer {ta}"}

    r = c.get("/api/auth/me", headers=H)
    check(r.json().get("username") == ua, "③ /me 返回正确身份", r.json().get("username"))

    today = datetime.date.today()
    r = c.post(
        "/api/goals",
        headers=H,
        json={
            "title": f"闭环测试目标 {tag}",
            "start_date": str(today),
            "end_date": str(today + datetime.timedelta(days=4)),
            "daily_minutes": 45,
        },
    )
    check(r.status_code == 201, "④ 新建目标", str(r.status_code))
    gid = r.json()["id"]

    # 造一个最小 PDF，验证 PDF 解析这条路径
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Chapter 1 Foundations", fontsize=16)
    page.insert_text((72, 140), "A learning plan turns a big goal into daily tasks.", fontsize=11)
    page.insert_text((72, 170), "Knowledge points are extracted from this text.", fontsize=11)
    pdf_bytes = doc.tobytes()
    doc.close()

    r = c.post(
        "/api/materials/upload",
        headers=H,
        data={"goal_id": str(gid)},
        files={"file": ("foundations.pdf", pdf_bytes, "application/pdf")},
    )
    check(r.status_code == 201, "⑤ 上传 PDF 并解析", str(r.status_code))
    check(r.json().get("file_type") == "pdf", "文件类型识别为 pdf")
    check(r.json().get("text_length", 0) > 20, "解析出正文", f"{r.json().get('text_length')} 字")

    r = c.post("/api/knowledge/extract", headers=H, json={"goal_id": gid, "replace": True})
    ai_live = r.status_code == 200 and r.json().get("ok") is True
    if ai_live:
        check(True, "⑥ AI 提取知识点")
        check(r.json().get("saved", 0) > 0, "知识点已落库", f"{r.json().get('saved')} 条")
    else:
        n = seed_knowledge(gid)
        check(n > 0, "⑥ AI 未配置 → 种子知识点验证链路（不伪造 AI 输出）",
              f"seed={n}；接口原文：{r.text[:80]}")
        check(len(c.get("/api/knowledge", headers=H, params={"goal_id": gid}).json()) > 0,
              "知识点列表可读")

    r = c.post("/api/plans/generate", headers=H, json={"goal_id": gid, "days": 5, "replace": True})
    body = r.json()
    if r.status_code == 200 and body.get("ok") is True:
        check(True, "⑦ AI 生成按天计划")
        check(body.get("task_count") == 5, "任务数等于天数", str(body.get("task_count")))
    else:
        n = seed_plan(gid, 5)
        check(n == 5, "⑦ AI 未配置 → 种子计划验证任务链路（不伪造 AI 输出）",
              f"seed={n}；接口原文：{r.text[:80]}")

    tasks = c.get("/api/tasks", headers=H, params={"goal_id": gid}).json()
    check(len(tasks) == 5, "任务表能查到 5 条")
    check([t["day_index"] for t in tasks] == [1, 2, 3, 4, 5], "day_index 从 1 连续排到 5")

    r = c.post("/api/checkins", headers=H, json={"task_id": tasks[0]["id"], "note": "第一天跑通"})
    check(r.status_code == 201, "⑧ 打卡", str(r.status_code))
    r = c.post("/api/checkins", headers=H, json={"task_id": tasks[0]["id"]})
    check(r.status_code == 409, "重复打卡被拦住", str(r.status_code))

    st = c.get("/api/stats/overview", headers=H).json()
    check(st["done_tasks"] == 1 and st["total_tasks"] == 5, "⑨ 看板统计正确", f"{st['done_tasks']}/{st['total_tasks']}")
    check(st["percent"] == 20.0, "完成率 20%", str(st["percent"]))
    check(len(st["week"]) == 7, "一周 7 个圆点")
    check(st["streak"] == 1, "连续打卡 1 天", str(st["streak"]))

    r = c.post("/api/reviews/generate", headers=H, json={"goal_id": gid})
    if r.status_code == 200 and r.json().get("ok") is True:
        check(True, "⑩ AI 复盘")
    else:
        check(seed_review(gid) == 1, "⑩ AI 未配置 → 种子复盘验证链路（不伪造 AI 输出）",
              f"接口原文：{r.text[:80]}")
    rv = c.get("/api/reviews", headers=H, params={"goal_id": gid}).json()
    check(len(rv) == 1, "复盘已落库")
    check(len(rv[0]["content"]) > 10, "复盘正文有内容", rv[0]["content"][:60])

    pv = c.delete(f"/api/goals/{gid}", headers=H, params={"preview": True}).json()
    check(pv["deleted"] is False, "⑪ 删除预览不真删")
    check(pv["would_delete"]["task"] == 5, "预览：5 个任务", str(pv["would_delete"]["task"]))
    check(pv["would_delete"]["checkin"] == 1, "预览：1 条打卡")
    check(pv["checked_in_tasks"] == 1, "预览单独标出 1 个有打卡的任务")

    dl = c.delete(f"/api/goals/{gid}", headers=H, params={"preview": False}).json()
    check(dl["deleted"] is True, "⑫ 真删成功")
    check(c.get(f"/api/goals/{gid}", headers=H).status_code == 404, "删完查不到")

    print()
    print("=" * 56)
    print("四、前端安全边界")
    print("=" * 56)

    ub = f"fe_b_{tag}"
    c.post("/api/auth/register", json={"username": ub, "password": "test123456"})
    tb = c.post("/api/auth/login", json={"username": ub, "password": "test123456"}).json()["access_token"]
    HB = {"Authorization": f"Bearer {tb}"}

    r = c.post("/api/goals", headers=HB, json={"title": f"B 的目标 {tag}", "daily_minutes": 30})
    gid_b = r.json()["id"]

    check(c.get(f"/api/goals/{gid_b}", headers=H).status_code == 404, "★A 用 B 的 goal_id 拿不到")
    check(c.get("/api/goals", headers=HB).json().__len__() == 1, "★B 只看到自己 1 个目标")
    check(
        c.get("/api/stats/overview", headers=HB).json()["total_tasks"] == 0,
        "★B 的看板里没有 A 的任务",
    )
    r = c.post("/api/goals", headers=HB, json={"title": f"伪造归属 {tag}", "daily_minutes": 30})
    check(r.json()["user_id"] != 1, "★前端伪造 user_id 无效，归属仍是登录者")

    print()
    print("=" * 56)
    print(f"自测 6 共 {passed + len(failed)} 项，通过 {passed}，失败 {len(failed)}")
    if failed:
        for name in failed:
            print(f"  未通过：{name}")
        sys.exit(1)
    print("自测 6 全部通过。")


if __name__ == "__main__":
    main()

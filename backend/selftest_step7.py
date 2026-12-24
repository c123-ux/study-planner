"""第 7 步自测：桌面版 exe 验收。

验证：
1. exe 文件存在、体积合理、是单个文件
2. exe 内嵌服务在 8756 独立运行（不依赖 8000 的开发服务）
3. /api/health、/、/docs、前端 JS/CSS 静态资源都能访问
4. uploads 目录落在 exe 旁边（不是临时目录）—— 重启不丢资料
5. 在 exe 服务上跑一遍完整闭环：注册→登录→建目标→上传→提取→计划→打卡→复盘→删除
6. 桌面版没有写错误日志（启动全程无异常）

运行前先双击 exe，等它起来再跑本脚本。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "dist" / "AI学习计划助手.exe"
BASE = "http://127.0.0.1:8756"

PASSED = 0
FAILED = 0


def check(label: str, ok: bool, detail: str = "") -> bool:
    global PASSED, FAILED
    mark = "通过" if ok else "失败"
    print(f"[{mark}] {label}" + (f"\n       {detail}" if detail else ""))
    if ok:
        PASSED += 1
    else:
        FAILED += 1
    return ok


def main() -> int:
    print("=" * 60)
    print("一、exe 文件")
    print("=" * 60)
    check("exe 存在", EXE.exists(), str(EXE))
    if not EXE.exists():
        return 1
    size_mb = EXE.stat().st_size / 1024 / 1024
    check("单文件体积合理（30-200 MB）", 30 < size_mb < 200, f"{size_mb:.1f} MB")
    exe_dir = EXE.parent
    siblings = [p.name for p in exe_dir.iterdir() if p.is_file()]
    check("exe 旁边没有一堆运行依赖（单文件打包）", len(siblings) <= 2, f"同级文件：{siblings}")

    print()
    print("=" * 60)
    print("二、内嵌服务（独立端口 8756）")
    print("=" * 60)
    try:
        r = httpx.get(f"{BASE}/api/health", timeout=5)
        check("内嵌服务健康接口 200", r.status_code == 200, r.text[:80])
        check("健康接口返回正确应用名", "study-planner" in r.text)
    except Exception as exc:
        check("内嵌服务健康接口 200", False, f"连不上：{exc}")
        print("\n先双击 exe，等窗口出来再跑本脚本。")
        return 1

    r = httpx.get(f"{BASE}/", timeout=5)
    check("根路径返回前端页面 200", r.status_code == 200)
    check("前端页面标题正确", "知页 StudyLeaf" in r.text)

    r = httpx.get(f"{BASE}/docs", timeout=5)
    check("接口文档 200", r.status_code == 200)
    check("文档用的是本地 Swagger（离线可用）", "swagger-ui-bundle.js" in r.text)

    # 找一个真实 JS 资源
    import re
    m = re.search(r'src="([^"]+\.js)"', r.text) or re.search(r'src="([^"]+\.js)"', httpx.get(f"{BASE}/", timeout=5).text)
    if m:
        js = m.group(1).lstrip("/")
        r2 = httpx.get(f"{BASE}/{js}", timeout=5)
        check("前端 JS 静态资源能加载", r2.status_code == 200, js)

    print()
    print("=" * 60)
    print("三、资料持久化位置")
    print("=" * 60)
    uploads = exe_dir / "uploads"
    check("uploads 目录在 exe 旁边", uploads.is_dir(), str(uploads))
    errlog = exe_dir / "desktop-error.log"
    check("启动全程没有写错误日志", not errlog.exists() or errlog.stat().st_size == 0,
          errlog.read_text(encoding="utf-8")[-300:] if errlog.exists() else "无日志文件")

    print()
    print("=" * 60)
    print("四、在 exe 服务上跑完整闭环")
    print("=" * 60)
    c = httpx.Client(base_url=BASE, timeout=60)
    uname = f"exe_{int(time.time()) % 100000}"
    pwd = "test123456"

    r = c.post("/api/auth/register", json={"username": uname, "password": pwd})
    check("① 注册 201", r.status_code == 201, r.text[:100])
    r = c.post("/api/auth/login", json={"username": uname, "password": pwd})
    check("② 登录拿到 token", r.status_code == 200)
    if r.status_code != 200:
        return 1
    token = r.json()["access_token"]
    c.headers["Authorization"] = f"Bearer {token}"

    r = c.get("/api/auth/me")
    check("③ /me 身份正确", r.status_code == 200 and r.json()["username"] == uname)

    r = c.post("/api/goals", json={
        "title": "exe 验收目标", "description": "桌面版闭环测试",
        "start_date": "2026-12-03", "end_date": "2026-12-09", "daily_minutes": 30,
    })
    check("④ 建目标 201", r.status_code == 201, r.text[:100])
    goal_id = r.json()["id"]

    content = "桌面版验收资料。\n第 1 节：目标管理。\n第 2 节：任务拆解。\n第 3 节：打卡复盘。\n"
    r = c.post("/api/materials/upload", data={"goal_id": str(goal_id)},
               files={"file": ("exe-test.txt", content.encode("utf-8"), "text/plain")})
    check("⑤ 上传资料 201", r.status_code == 201, r.text[:100])
    # 验证文件落在 exe 旁边
    r2 = c.get(f"/api/materials?goal_id={goal_id}")
    mats = r2.json() if r2.status_code == 200 else []
    check("资料已解析", bool(mats) and mats[0].get("parsed"), str(mats[:1])[:120])

    r = c.post("/api/knowledge/extract", json={"goal_id": goal_id})
    check("⑥ 提取知识点", r.status_code == 200 and r.json().get("ok"), r.text[:120])
    check("知识点写入数据库", r.json().get("saved", 0) > 0)

    r = c.post("/api/plans/generate", json={"goal_id": goal_id, "days": 3})
    check("⑦ 生成按天计划", r.status_code == 200 and r.json().get("ok"), r.text[:120])
    plan_id = r.json().get("plan_id")
    r = c.get(f"/api/plans/{plan_id}")
    tasks = r.json().get("tasks", []) if r.status_code == 200 else []
    check("任务逐条落库", len(tasks) == 3, f"{len(tasks)} 条")

    r = c.post("/api/checkins", json={"task_id": tasks[0]["id"], "note": "exe 打卡"})
    check("⑧ 打卡 201", r.status_code == 201, r.text[:100])

    r = c.get("/api/stats/overview", params={"goal_id": goal_id})
    check("⑨ 看板统计有数据", r.status_code == 200 and r.json().get("total_tasks", 0) >= 3,
          f"{r.json().get('done_tasks')}/{r.json().get('total_tasks')}")

    r = c.post("/api/reviews/generate", json={"goal_id": goal_id})
    check("⑩ AI 复盘生成", r.status_code == 200 and r.json().get("ok"), r.text[:120])

    r = c.delete(f"/api/goals/{goal_id}?preview=true")
    check("⑪ 删除预览不真删", r.status_code == 200 and r.json().get("deleted") is False)
    check("预览单独标出有打卡的任务", r.json().get("checked_in_tasks", 0) >= 1)

    r = c.delete(f"/api/goals/{goal_id}?preview=false")
    check("⑫ 级联真删成功", r.status_code == 200, r.text[:100])
    r = c.get(f"/api/goals/{goal_id}")
    check("删完查不到", r.status_code == 404)

    print()
    print("=" * 60)
    print(f"第 7 步自测共 {PASSED + FAILED} 项，通过 {PASSED}，失败 {FAILED}")
    print("=" * 60)
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

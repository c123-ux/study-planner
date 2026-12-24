# -*- coding: utf-8 -*-
"""重建一份干净的演示数据（demo / demo123456）。

用法：先启动后端，再运行本脚本。
    ../.venv/Scripts/python.exe seed_demo.py
"""
import io
import sys

import httpx

BASE = "http://127.0.0.1:8000"
USER = "demo"
PWD = "demo123456"

NOTES = """深入理解计算机系统 读书笔记（第 1 章）

1. 信息就是位加上下文。程序被编译成机器码后，本质是一串字节。
2. 源程序到可执行文件要经过预处理、编译、汇编、链接四步。
3. 了解编译系统的好处：优化程序性能、理解链接时的错误、避免安全漏洞。
4. 存储设备的层次结构：寄存器 → 高速缓存 → 主存 → 磁盘 → 网络。
5. 操作系统抽象：进程、虚拟内存、文件。
"""


def main() -> int:
    c = httpx.Client(base_url=BASE, timeout=60)

    # 1. 注册（已存在则登录）
    r = c.post("/api/auth/register", json={"username": USER, "password": PWD})
    if r.status_code not in (200, 201, 409):
        print("注册失败", r.status_code, r.text)
        return 1
    r = c.post("/api/auth/login", json={"username": USER, "password": PWD})
    if r.status_code != 200:
        print("登录失败", r.status_code, r.text)
        return 1
    token = r.json()["access_token"]
    c.headers["Authorization"] = f"Bearer {token}"

    # 2. 清掉旧目标（级联删除）
    for g in c.get("/api/goals").json():
        c.delete(f"/api/goals/{g['id']}", params={"preview": "false"})

    # 3. 建目标
    r = c.post(
        "/api/goals",
        json={
            "title": "两个月啃完《深入理解计算机系统》",
            "description": "目标是能独立看懂 CSAPP 每章的 lab，并且能手写一遍关键数据结构。",
            "start_date": "2026-12-02",
            "end_date": "2026-12-08",
            "daily_minutes": 60,
        },
    )
    if r.status_code not in (200, 201):
        print("建目标失败", r.status_code, r.text)
        return 1
    goal = r.json()
    gid = goal["id"]
    print("目标 id =", gid)

    # 4. 上传资料
    files = {"file": ("CSAPP 读书笔记.txt", io.BytesIO(NOTES.encode("utf-8")), "text/plain")}
    r = c.post("/api/materials/upload", data={"goal_id": str(gid)}, files=files)
    if r.status_code not in (200, 201):
        print("上传失败", r.status_code, r.text)
        return 1
    mat = r.json()
    print("资料 id =", mat["id"], "字数 =", mat.get("text_length"))

    # 5. 提取知识点
    r = c.post("/api/knowledge/extract", json={"goal_id": gid, "material_id": mat["id"], "replace": True})
    print("知识点:", r.status_code, r.json().get("saved"), "条, mode =", r.json().get("mode"))

    # 6. 生成计划
    r = c.post("/api/plans/generate", json={"goal_id": gid, "days": 7, "replace": True})
    body = r.json()
    print("计划:", r.status_code, body.get("task_count"), "个任务, mode =", body.get("mode"))
    plan_id = body.get("plan_id")

    # 7. 第一天打卡
    tasks = c.get("/api/tasks", params={"plan_id": plan_id}).json()
    if tasks:
        r = c.post("/api/checkins", json={"task_id": tasks[0]["id"], "note": "第 1 章读完了，四步编译流程记住了"})
        print("打卡:", r.status_code)

    # 8. 生成复盘
    r = c.post("/api/reviews/generate", json={"goal_id": gid, "note": "第一周主要在看第 1 章"})
    print("复盘:", r.status_code, "mode =", r.json().get("mode") if r.status_code == 200 else r.text[:120])

    s = c.get("/api/stats/overview").json()
    print("看板:", s["done_tasks"], "/", s["total_tasks"], s["percent"], "% streak", s["streak"])
    return 0


if __name__ == "__main__":
    sys.exit(main())

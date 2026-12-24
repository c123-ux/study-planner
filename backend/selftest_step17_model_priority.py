"""第17组定向自测：个人默认模型的精确优先级（不连 MySQL、不写真实库、不联网）。

规则（与 ai_client.resolve_model_config / describe_effective_model 完全一致）：
1. 只有「已启用 且 明确设为个人默认」的配置才优先于管理员系统默认；每个用户最多一条。
2. 没有启用的个人默认 → 管理员「已启用且设为默认」的系统配置；没有 → 环境变量。
3. 启用但不是默认的配置只出现在列表里（备用），不会悄悄接管实际模型。
4. 新增第一条配置不会因为「是第一条」自动变成使用中。
5. 停用使用中的配置 = 明确取消默认；重新启用不会自动恢复。

运行：cd backend && python selftest_step17_model_priority.py
带 SP_CHECK_DB=1 时额外做真实库只读核对（不改任何数据，不打印任何 Key 或打码片段）。
"""

from __future__ import annotations

import os
import sys

BACKEND = os.path.dirname(os.path.abspath(__file__))
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

from selftest_lib import AppEnv, Checks, FakeOpenAI  # noqa: E402

import ai_client  # noqa: E402

PASSWORD = "Priority-Selftest-Pass-1"        # 只存在于内存库的测试口令
K1 = "sk-priority-selftest-0001"             # 占位 Key，不是任何真实凭证
K2 = "sk-priority-selftest-0002"
K3 = "sk-priority-selftest-0003"
MODEL_A, MODEL_B, MODEL_SYS = "model-alpha-7b", "model-beta-8b", "system-model-1"
P = "/api/user-models"


def main() -> int:
    c = Checks("个人默认模型优先级")
    env = AppEnv()
    fake = FakeOpenAI()
    saved_key = ai_client.settings.deepseek_api_key
    # 环境变量兜底在本测试里固定为「占位符」：结果可复现，不依赖本机 .env
    ai_client.settings.deepseek_api_key = "__FILL_ME__"
    try:
        ta = env.make_user("t17_a", PASSWORD)
        tb = env.make_user("t17_b", PASSWORD)
        tadmin = env.make_user("t17_admin", PASSWORD, role="admin")
        base = fake.base

        def cfg(name: str, model: str, *, is_default: bool = False, is_active: bool = True,
                key: str | None = K1, url: str | None = "/v1") -> dict:
            body: dict = {"name": name, "model": model, "is_default": is_default, "is_active": is_active}
            if key:
                body["api_key"] = key
            if url is not None:
                body["base_url"] = base + url
            return body

        def eff(token: str, prefix: str = P) -> dict:
            r = env.http("GET", f"{prefix}/effective", token=token)
            assert r.status_code == 200, f"effective {r.status_code}"
            return r.json()

        def row(token: str, cfg_id: int) -> dict:
            r = env.http("GET", P, token=token)
            return next(x for x in r.json() if x["id"] == cfg_id)

        # ---------------- 1. 什么都没配 ----------------
        e0 = eff(ta)
        c.eq("1.1 没有任何配置时来源是环境变量", (e0["source"], e0["source_label"]), ("env", "环境变量"))
        c.eq("1.2 环境变量只有占位符：明确未配置", (e0["configured"], e0["available"], e0["problem"]),
             (False, False, "key_missing"))
        c.check("1.3 说明文字直说「还没有可用的模型」", "还没有可用的模型" in e0["note"])
        c.eq("1.4 没有对应配置", e0["config_id"], None)
        c.eq("1.5 /api/my-models 别名与主路径一致", eff(ta, "/api/my-models"), e0)

        # ---------------- 2. 新增个人配置但不勾「使用中」 ----------------
        fake.reset()
        r = env.http("POST", P, token=ta, json=cfg("甲", MODEL_A))
        c.eq("2.1 新增成功", r.status_code, 201)
        a1 = r.json()["id"]
        c.eq("2.2 第一条也不会自动变成默认", (r.json()["is_default"], r.json()["is_active"]), (False, True))
        c.eq("2.3 列表标签：备用（已启用，不在使用）", (r.json()["usage"], r.json()["usage_label"]), ("standby", "备用"))
        c.eq("2.4 列表 Key 只显示「已配置」与状态，不回明文", (r.json()["api_key"]["configured"], r.json()["api_key"]["state"]),
             (True, "ok"))
        c.check("2.5 响应任何位置都不含 Key 本身", K1 not in r.text)
        e1 = eff(ta)
        c.eq("2.6 启用但非默认：实际模型没有被接管", (e1["source"], e1["config_id"]), ("env", None))
        c.check("2.7 说明文字指引用户去「设为使用中」", "设为使用中" in e1["note"] or "还没有可用的模型" in e1["note"])

        # ---------------- 3. 显式设为使用中 ----------------
        r = env.http("POST", f"{P}/{a1}/default", token=ta)
        c.eq("3.1 设为使用中成功", r.status_code, 200)
        c.eq("3.2 该配置：默认且启用", (r.json()["is_default"], r.json()["is_active"]), (True, True))
        c.eq("3.3 列表标签：使用中", (r.json()["usage"], r.json()["usage_label"]), ("in_use", "使用中"))
        e2 = eff(ta)
        c.eq("3.4 实际使用 = 这条个人默认", (e2["source"], e2["source_label"], e2["config_id"]), ("user", "个人默认", a1))
        c.eq("3.5 显示配置名与完整模型名", (e2["name"], e2["model"]), ("甲", MODEL_A))
        c.eq("3.6 可用且无问题", (e2["configured"], e2["available"], e2["problem"]), (True, True, "none"))
        c.check("3.7 生效信息里不含 Key", K1 not in str(e2))

        # ---------------- 4. 多条配置：默认唯一、互斥、显式切换 ----------------
        a2 = env.http("POST", P, token=ta, json=cfg("乙", MODEL_B, key=K2)).json()["id"]
        c.eq("4.1 再新增一条（未勾使用中）：原默认不变", row(ta, a1)["is_default"], True)
        c.eq("4.2 实际模型仍是甲", (eff(ta)["config_id"], eff(ta)["model"]), (a1, MODEL_A))
        a3 = env.http("POST", P, token=ta, json=cfg("丙", MODEL_B, is_default=True, key=K2)).json()["id"]
        c.eq("4.3 新增时显式勾选：直接成为使用中", (row(ta, a3)["is_default"], row(ta, a3)["is_active"]), (True, True))
        c.eq("4.4 原默认被顶下（每人最多一条默认）", row(ta, a1)["is_default"], False)
        c.eq("4.5 实际模型切到丙", eff(ta)["config_id"], a3)
        with env.session() as db:
            import models
            from sqlalchemy import func, select

            n_default = db.scalar(
                select(func.count()).select_from(models.UserModelConfig).where(
                    models.UserModelConfig.is_default.is_(True), models.UserModelConfig.is_active.is_(True),
                )
            )
        c.eq("4.6 库里启用且默认的配置只有一条", n_default, 1)
        env.http("POST", f"{P}/{a1}/default", token=ta)
        c.eq("4.7 「设为使用中」是显式切换：回到甲", (row(ta, a1)["is_default"], row(ta, a3)["is_default"]), (True, False))
        c.eq("4.8 乙自始至终只是备用", (row(ta, a2)["is_default"], row(ta, a2)["usage"]), (False, "standby"))

        # ---------------- 5. 停用 = 取消默认；重新启用不恢复 ----------------
        r = env.http("PUT", f"{P}/{a1}", token=ta, json={"is_active": False})
        c.eq("5.1 停用使用中的配置：同时取消默认", (r.json()["is_active"], r.json()["is_default"]), (False, False))
        c.eq("5.2 响应标明「已取消使用」", r.json()["cleared_default"], True)
        c.eq("5.3 列表标签：已停用", (r.json()["usage"], r.json()["usage_label"]), ("disabled", "已停用"))
        e3 = eff(ta)
        c.eq("5.4 实际模型回退到环境变量（没有管理员默认）", (e3["source"], e3["config_id"]), ("env", None))
        c.check("5.5 回退说明讲清楚原因", "环境变量" in e3["source_label"] or "回退" in e3["note"])
        r = env.http("PUT", f"{P}/{a1}", token=ta, json={"is_active": True})
        c.eq("5.6 重新启用：只是启用，不恢复默认", (r.json()["is_active"], r.json()["is_default"], r.json()["usage"]),
             (True, False, "standby"))
        c.eq("5.7 实际模型仍是环境变量（不悄悄切回）", eff(ta)["source"], "env")
        r = env.http("PUT", f"{P}/{a1}", token=ta, json={"is_default": True, "is_active": False})
        c.eq("5.8 同一次提交「设为使用中 + 停用」= 停用（取消使用）", (r.json()["is_default"], r.json()["is_active"]),
             (False, False))
        env.http("POST", f"{P}/{a1}/default", token=ta)
        r = env.http("POST", f"{P}/{a1}/toggle", token=ta)
        c.eq("5.9 toggle 停用默认配置：取消默认并告知", (r.json()["is_active"], r.json()["is_default"], r.json()["cleared_default"]),
             (False, False, True))
        r = env.http("POST", f"{P}/{a1}/toggle", token=ta)
        c.eq("5.10 toggle 重新启用：不恢复默认", (r.json()["is_active"], r.json()["is_default"], r.json()["cleared_default"]),
             (True, False, False))
        r = env.http("PUT", f"{P}/{a3}", token=ta, json={"is_default": False})
        c.eq("5.11 显式取消默认（其他配置保持备用）", (r.json()["is_default"], r.json()["is_active"]), (False, True))
        c.eq("5.12 取消默认后回退，不自动挑下一条", (eff(ta)["source"], eff(ta)["config_id"]), ("env", None))

        # ---------------- 5b. 使用中的配置变得不可用：自动取消使用中，不留「用不了的使用中」 ----------------
        a5 = env.http("POST", P, token=ta, json=cfg("戊", MODEL_A, key=K1)).json()["id"]
        env.http("POST", f"{P}/{a5}/default", token=ta)
        r = env.http("PUT", f"{P}/{a5}", token=ta, json={"clear_api_key": True})
        c.eq("5b.1 清除使用中配置的 Key → 自动取消使用中（仍是启用的备用）",
             (r.status_code, r.json()["is_default"], r.json()["cleared_default"], r.json()["usage"]),
             (200, False, True, "standby"))
        c.eq("5b.2 回退到可用的来源", (eff(ta)["source"], eff(ta)["config_id"]), ("env", None))
        env.http("PUT", f"{P}/{a5}", token=ta, json={"api_key": K1})
        c.eq("5b.3 重新填回 Key → 仍是备用，不自动恢复使用中", eff(ta)["source"], "env")
        env.http("POST", f"{P}/{a5}/default", token=ta)
        r = env.http("PUT", f"{P}/{a5}", token=ta, json={"base_url": ""})
        c.eq("5b.4 使用中的配置清空地址 → 自动取消使用中并回退",
             (r.json()["is_default"], eff(ta)["source"], eff(ta)["config_id"]), (False, "env", None))
        r = env.http("PUT", f"{P}/{a5}", token=ta, json={"is_default": True, "base_url": ""})
        c.check("5b.5 地址为空却明确要「设为当前使用」→ 拒绝并点名接口地址",
                r.status_code == 422 and "接口地址" in r.text, f"HTTP {r.status_code}")

        # ---------------- 6. 设为使用中的前提 ----------------
        a4 = env.http("POST", P, token=ta, json=cfg("丁", MODEL_A, key=None)).json()["id"]
        r = env.http("POST", f"{P}/{a4}/default", token=ta)
        c.eq("6.1 没有 Key 的配置不能设为使用中", r.status_code, 422)
        c.check("6.2 提示写明缺的是 API Key", "API Key" in str(r.json().get("detail")))
        c.eq("6.3 被拒绝后配置原样", (row(ta, a4)["is_default"], row(ta, a4)["usage"]), (False, "standby"))
        r = env.http("PUT", f"{P}/{a4}", token=ta, json={"is_default": True})
        c.eq("6.4 编辑时勾选同样被拦", r.status_code, 422)
        c.eq("6.5 实际模型没变", eff(ta)["config_id"], None)
        a5 = env.http("POST", P, token=ta, json=cfg("戊", MODEL_A, url=None)).json()["id"]
        r = env.http("POST", f"{P}/{a5}/default", token=ta)
        c.eq("6.6 没有接口地址的配置不能设为使用中", r.status_code, 422)
        c.check("6.7 提示写明缺的是接口地址", "接口地址" in str(r.json().get("detail")))
        r = env.http("PUT", f"{P}/{a5}", token=ta, json={"base_url": base})
        r = env.http("POST", f"{P}/{a5}/default", token=ta)
        c.eq("6.8 补齐后可以设为使用中", (r.status_code, eff(ta)["config_id"]), (200, a5))

        # ---------------- 7. 管理员系统默认（同样要显式设为默认） ----------------
        SYS = "/api/admin/ai-models"
        sysbody = {"name": "系统模型", "provider": "openai", "model": MODEL_SYS, "base_url": base + "/v1",
                   "api_key": K3, "status": "enabled", "is_default": False}
        r = env.http("POST", SYS, token=tadmin, json=sysbody)
        c.eq("7.1 管理员新增系统配置（未设默认）成功", r.status_code, 201)
        sid = r.json()["id"]
        c.eq("7.2 管理员未设默认：不会顶替任何人的实际模型", (eff(tb)["source"], eff(ta)["source"]), ("env", "user"))
        r = env.http("PUT", f"{SYS}/{sid}", token=tadmin, json={**sysbody, "is_default": True, "status": "enabled"})
        c.eq("7.3 管理员显式设为系统默认并启用", (r.status_code, r.json()["status"]), (200, "enabled"))
        c.eq("7.4 列表标出这是系统默认", r.json()["is_system_default"], True)
        e_b = eff(tb)
        c.eq("7.5 没有个人默认的用户回退到管理员系统默认",
             (e_b["source"], e_b["source_label"], e_b["name"], e_b["model"]), ("db", "管理员系统默认", "系统模型", MODEL_SYS))
        c.check("7.6 回退说明点名管理员默认模型与切换方法", "管理员" in e_b["note"] and "设为使用中" in e_b["note"])
        b1 = env.http("POST", P, token=tb, json=cfg("B 的备用", MODEL_B, key=K2)).json()["id"]
        c.eq("7.7 B 只有备用配置：仍用系统默认", (eff(tb)["source"], eff(tb)["config_id"]), ("db", None))
        c.eq("7.8 列表里备用配置不算使用中", row(tb, b1)["usage"], "standby")
        env.http("POST", f"{P}/{b1}/default", token=tb)
        c.eq("7.9 个人默认优先于管理员系统默认", (eff(tb)["source"], eff(tb)["config_id"]), ("user", b1))
        env.http("PUT", f"{P}/{b1}", token=tb, json={"is_active": False})
        c.eq("7.10 停用个人默认后回到管理员系统默认", eff(tb)["source"], "db")
        r = env.http("PUT", f"{SYS}/{sid}", token=tadmin, json={**sysbody, "is_default": False})
        c.eq("7.11 管理员取消默认后：回到环境变量", (eff(tb)["source"], r.json()["is_system_default"]), ("env", False))
        env.http("PUT", f"{SYS}/{sid}", token=tadmin, json={**sysbody, "is_default": True})
        c.eq("7.12 管理员重新设默认：再次生效（保存即生效）", eff(tb)["source"], "db")
        r = env.http("PUT", f"{SYS}/{sid}", token=tadmin, json={**sysbody, "is_default": True, "status": "disabled"})
        c.eq("7.13 停用系统默认（即使还带着默认标记）= 取消默认：回退环境变量",
             (r.json()["is_default"], r.json()["status"], eff(tb)["source"]), (False, "disabled", "env"))
        c.check("7.14 管理员配置不会出现在个人列表里", all(x["id"] != sid for x in env.http("GET", P, token=tb).json()))

        # ---------------- 8. 用户隔离 ----------------
        r = env.http("GET", P, token=ta)
        ids_a = {x["id"] for x in r.json()}
        c.eq("8.1 B 的列表里没有 A 的配置", ids_a.isdisjoint({b1}), True)
        for method, path, body in (
            ("PUT", f"{P}/{b1}", {"name": "改不动"}),
            ("DELETE", f"{P}/{b1}", None),
            ("POST", f"{P}/{b1}/default", None),
            ("POST", f"{P}/{b1}/toggle", None),
        ):
            r = env.http(method, path, token=ta, json=body) if body is not None else env.http(method, path, token=ta)
            c.eq(f"8.2 A 操作 B 的配置 {method} {path.split('/')[-1]} → 404", r.status_code, 404)
        c.eq("8.3 B 的配置未被改动", row(tb, b1)["is_active"], False)
        c.eq("8.4 A 的实际模型不受 B 影响", eff(ta)["config_id"], a5)
        c.eq("8.5 普通用户删除管理员模型配置 → 404",
              env.http("DELETE", f"{SYS}/1", token=ta).status_code, 404)
        c.eq("8.6 普通用户测试接口不能借用系统配置的 Key → 404",
              env.http("POST", f"{SYS}/test", token=ta,
                       json={"id": 1, "name": "x", "model": MODEL_A, "base_url": base + "/v1"}).status_code, 404)
        c.eq("8.6 无 Token → 401", env.http("GET", f"{P}/effective").status_code, 401)

        # ---------------- 9. 测试连接：Key 用哪一把 ----------------
        fake.reset()
        r = env.http("POST", f"{P}/test", token=ta,
                     json={"id": a5, "name": "戊", "model": MODEL_A, "base_url": base + "/v1"})
        c.eq("9.1 编辑态 Key 留空：用这条配置已保存的 Key 真实请求", (r.json()["ok"], r.json()["mode"]), (True, "real"))
        c.eq("9.2 上游收到的就是已保存的那把", fake.auths(), [f"Bearer {K1}"])
        c.check("9.3 文案说明用的是已保存的 Key", "已保存的 Key" in r.json()["message"])
        c.check("9.4 文案不含 Key 片段", K1[3:] not in r.json()["message"] and K1 not in r.text)
        fake.reset()
        r = env.http("POST", f"{P}/test", token=ta,
                     json={"name": "草稿", "model": MODEL_B, "base_url": base + "/v1", "api_key": K2})
        c.eq("9.5 新增草稿：用表单里填的 Key", (r.json()["ok"], fake.auths()), (True, [f"Bearer {K2}"]))
        c.check("9.6 文案说明用的是本次填写的 Key", "本次填写的 Key" in r.json()["message"])
        fake.reset()
        r = env.http("POST", f"{P}/test", token=ta, json={"name": "草稿", "model": MODEL_B, "base_url": base + "/v1"})
        c.eq("9.7 新增草稿没填 Key：明确失败，不发请求", (r.json()["ok"], r.json()["mode"], fake.count()),
             (False, "unconfigured", 0))
        fake.reset()
        r = env.http("POST", f"{P}/test", token=ta,
                     json={"id": b1, "name": "x", "model": "m", "base_url": base + "/v1"})
        c.eq("9.8 借别人的配置 id：404 且不发上游请求", (r.status_code, fake.count()), (404, 0))
        fake.reset()
        r = env.http("POST", f"{P}/test", token=ta, json={"id": a5, "name": "戊", "model": MODEL_A})
        c.eq("9.9 不带接口地址：明确提示，不借用已存地址", (r.json()["ok"], fake.count()), (False, 0))
        c.check("9.10 提示要求先填接口地址", "接口地址" in r.json()["message"])

        # ---------------- 10. 接口地址规范化 ----------------
        for label, suffix, want in (("域名", "", "/chat/completions"), ("/v1", "/v1", "/v1/chat/completions"),
                                    ("/v1/", "/v1/", "/v1/chat/completions"),
                                    ("完整地址", "/v1/chat/completions", "/v1/chat/completions")):
            fake.reset()
            r = env.http("POST", f"{P}/test", token=ta,
                         json={"name": "路径", "model": MODEL_A, "base_url": base + suffix, "api_key": K2})
            c.eq(f"10.{suffix or 'domain'} Base「{label}」→ {want}", (r.json()["ok"], fake.calls[0]["path"]),
                 (True, want))
        e = eff(ta)
        c.eq("10.5 生效信息里的地址是规范化后的完整端点", e["base_url"], base + "/chat/completions")

        # ---------------- 11. 业务入口用的是「使用中」那条，而不是备用 ----------------
        fake.reset()
        gid = env.http("POST", "/api/goals", token=ta, json={"title": "优先级验证目标", "daily_minutes": 30}).json()["id"]
        with env.session() as db:
            import models
            from sqlalchemy import select

            uid_a = db.scalar(select(models.User.id).where(models.User.username == "t17_a"))
            db.add(models.Material(user_id=uid_a, goal_id=gid, filename="note.txt", file_type="txt", file_path="",
                                   content_text="递归是函数调用自身。", parsed=True))
            db.commit()
        fake.reply = '{"points":[{"title":"递归","summary":"函数调用自身","importance":"高","source_excerpt":"递归是函数调用自身。"}]}'
        r = env.http("POST", "/api/knowledge/extract", token=ta, json={"goal_id": gid})
        c.eq("11.1 知识点提取接口返回 200", r.status_code, 200)
        c.eq("11.2 真实调用了模型（不是 mock）", r.json().get("mode"), "real")
        c.eq("11.3 上游收到的是「使用中」配置的 Key 与模型",
             (fake.auths(), [x["model"] for x in fake.calls]), ([f"Bearer {K1}"], [MODEL_A]))
        c.check("11.4 备用配置（乙）的 Key 没有被用到", all(K2 not in x["auth"] for x in fake.calls))
        # 管理员重新设好系统默认，再看停用个人默认后的回退用的是谁的 Key
        env.http("PUT", f"{SYS}/{sid}", token=tadmin, json={**sysbody, "is_default": True})
        fake.reset()
        r = env.http("PUT", f"{P}/{a5}", token=ta, json={"is_active": False})
        c.eq("11.5 停用使用中的配置：响应标明已取消使用", r.json()["cleared_default"], True)
        r = env.http("POST", "/api/knowledge/extract", token=ta, json={"goal_id": gid})
        c.eq("11.6 回退到管理员系统默认后：业务入口用的是系统默认的 Key 与模型",
             (r.json().get("mode"), fake.auths(), [x["model"] for x in fake.calls]),
             ("real", [f"Bearer {K3}"], [MODEL_SYS]))
        env.http("PUT", f"{SYS}/{sid}", token=tadmin, json={**sysbody, "status": "disabled"})
        fake.reset()
        r = env.http("POST", "/api/knowledge/extract", token=ta, json={"goal_id": gid})
        c.eq("11.7 没有任何可用配置时：不外发请求", fake.count(), 0)
        c.check("11.8 接口不崩，模式明确不是 real", r.status_code == 200 and r.json().get("mode") != "real")
        c.check("11.9 返回信息不含任何 Key", K1 not in r.text and K2 not in r.text and K3 not in r.text)

        # ---------------- 12. 真实库只读核对（不改数据、不打印 Key/打码片段） ----------------
        if os.environ.get("SP_CHECK_DB") == "1":
            from sqlalchemy import text

            import models as real_models

            with env.database.engine.connect() as conn:
                dup = conn.execute(text(
                    "SELECT COUNT(*) FROM (SELECT user_id FROM sp_user_model_config "
                    "WHERE is_default = 1 AND is_active = 1 GROUP BY user_id HAVING COUNT(*) > 1) t"
                )).scalar()
                c.eq("12.1 真实库：没有一个用户同时有两条「使用中」配置", dup, 0)
                dangling = conn.execute(text(
                    "SELECT COUNT(*) FROM sp_user_model_config WHERE is_default = 1 AND is_active = 0"
                )).scalar()
                c.eq("12.2 真实库：没有「已停用却仍标默认」的配置", dangling, 0)
                changed = conn.execute(text(
                    "SELECT COUNT(*) FROM (SELECT DISTINCT user_id FROM sp_user_model_config "
                    "WHERE is_active = 1 AND is_default = 0 AND user_id NOT IN "
                    "(SELECT user_id FROM sp_user_model_config WHERE is_default = 1 AND is_active = 1)) t"
                )).scalar()
                print(f"[真实库·只读] 只有备用配置、没有使用中配置的用户数：{changed}（新规则下他们回退到系统默认/环境变量）")
                rows = conn.execute(text(
                    "SELECT u.username, m.provider, m.model, m.base_url, m.is_default, m.is_active "
                    "FROM sp_user_model_config m JOIN sp_user u ON u.id = m.user_id "
                    "WHERE u.username IN ('demo', 'admin', 'ui_verify_20261204') ORDER BY m.id"
                )).all()
            for username, provider, model, url, is_default, is_active in rows:
                usage = ai_client.personal_usage(bool(is_active), bool(is_default))
                print(f"[真实库·只读] {username}: provider={provider} model={model} base_url={url} "
                      f"默认={bool(is_default)} 启用={bool(is_active)} 标签={ai_client.USAGE_LABELS[usage]}")
            c.check("12.3 真实库：demo 的 Agnes 配置是「使用中」", any(
                u == "demo" and m == "agnes-3.0-flash" and d == 1 and a == 1 for u, _, m, _, d, a in rows))
            with env.database.SessionLocal() as db:
                info = ai_client.describe_effective_model(db, user_id=23)
            print("[真实库·只读] demo 当前实际使用：", {k: info[k] for k in (
                "source", "source_label", "config_id", "name", "provider", "model", "base_url",
                "configured", "available", "key_state", "problem")})
            c.eq("12.4 真实库：demo 实际使用 = 个人默认 agnes / agnes-3.0-flash",
                 (info["source"], info["source_label"], info["name"], info["model"], info["available"]),
                 ("user", "个人默认", "agnes", "agnes-3.0-flash", True))
        else:
            print("（未设置 SP_CHECK_DB=1：跳过真实库只读核对）")
    finally:
        ai_client.settings.deepseek_api_key = saved_key
        fake.close()

    return c.done()


if __name__ == "__main__":
    sys.exit(main())

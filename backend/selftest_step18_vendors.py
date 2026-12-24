"""第 18 组：多家厂商自定义配置 +「测试连接」真实请求分类（定向，不改真实库）。

覆盖用户反馈：「每配置一个模型就说失败」「不能自由配置智谱 / DeepSeek / Qwen 各家」。
做法（与第 16/17 组一致的边界）：
- 内存 SQLite + TestClient，不连 MySQL、不留账号/配置；
- 假 chat/completions 服务模拟各家 200/401/404/429/空正文，记录收到的 Key；
- 全程只比对 Key 是否「等于/不等于」，绝不打印 Key 内容；
- 显式清掉代理环境变量，避免本机 [::1] no_proxy 让 httpx 构造失败。
"""
from __future__ import annotations

import os
import sys

# 代理环境变量会让 httpx 在 trust_env=True 时因 no_proxy 里的 [::1] 抛 InvalidURL；
# 定向测试必须在导入 httpx/ai_client 之前清掉，等价于用户机器上的「直连」场景。
for _k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "127.0.0.1,localhost,::1"

from selftest_lib import AppEnv, Checks, FakeOpenAI  # noqa: E402

TS = str(int(__import__("time").time()))
U_A = f"t18_a_{TS}"
U_B = f"t18_b_{TS}"
PW = "Vendors-Selftest-Pass-1"
# 占位 Key：不是任何真实密钥，只用来验证「发没发出去 / 发的是哪一把」
K_A = f"sk-t18-alpha-{TS}-0001"
K_B = f"sk-t18-beta-{TS}-0002"


def main() -> int:
    c = Checks("step18 各家厂商自定义配置与测试连接")
    env = AppEnv()
    fake = FakeOpenAI()
    fake.reply = "收到"
    tok_a = env.make_user(U_A, PW)
    tok_b = env.make_user(U_B, PW)
    tok_admin = env.make_user(f"t18_admin_{TS}", PW, role="admin")
    h_a = {"Authorization": f"Bearer {tok_a}"}
    h_b = {"Authorization": f"Bearer {tok_b}"}
    h_admin = {"Authorization": f"Bearer {tok_admin}"}

    try:
        # ---- 1. 服务商预设清单 ----
        r = env.http("GET", "/api/user-models/vendors", token=tok_a)
        c.eq("1.1 服务商清单接口 200", r.status_code, 200)
        vendors = r.json()
        ids = {v["id"] for v in vendors}
        c.check("1.2 至少覆盖 10 家主流厂商", len(vendors) >= 10, f"实际 {len(vendors)} 家")
        for want in ("zhipu", "deepseek", "qwen", "kimi", "doubao", "siliconflow", "qianfan", "hunyuan", "minimax", "custom"):
            c.check(f"1.3 含 {want}", want in ids)
        zhipu = next(v for v in vendors if v["id"] == "zhipu")
        qianfan = next(v for v in vendors if v["id"] == "qianfan")
        deepseek = next(v for v in vendors if v["id"] == "deepseek")
        c.eq("1.4 智谱地址是 /api/paas/v4（不追加 /v1）", zhipu["base_url"], "https://open.bigmodel.cn/api/paas/v4")
        c.eq("1.5 智谱完整端点拼接正确", zhipu["endpoint"], "https://open.bigmodel.cn/api/paas/v4/chat/completions")
        c.eq("1.6 千帆地址是 /v2", qianfan["base_url"], "https://qianfan.baidubce.com/v2")
        c.eq("1.7 千帆完整端点拼接正确", qianfan["endpoint"], "https://qianfan.baidubce.com/v2/chat/completions")
        c.eq("1.8 DeepSeek 完整端点拼接正确", deepseek["endpoint"], "https://api.deepseek.com/chat/completions")
        # 「自定义模型」是兼容 OpenAI 格式的空壳预设：没有默认地址、没有示例模型，由用户自己填
        c.check("1.9 固定厂商预设都有示例模型", all(v.get("models") for v in vendors if v["id"] != "custom"))
        c.check("1.10 每家预设都有说明备注", all(v.get("note") for v in vendors))
        custom = next(v for v in vendors if v["id"] == "custom")
        c.eq("1.11 自定义模型预设名为「自定义模型」", custom["label"], "自定义模型")
        c.eq("1.12 自定义模型预设不预置地址", custom["base_url"], "")
        c.eq("1.13 自定义模型预设不预置示例模型", custom["models"], [])

        # ---- 2. 每家厂商都能自由保存（地址原样保留，不被改写）----
        saved: dict[str, int] = {}
        for i, v in enumerate(vendors):
            if v["id"] == "custom":
                # 自定义模型没有默认地址和示例模型，跳过保存循环（表单侧另有覆盖）
                continue
            payload = {
                "name": f"{v['label']}-测试", "provider": v["provider"],
                "base_url": v["base_url"], "model": v["models"][0],
                "api_key": K_A, "is_default": False, "is_active": True,
            }
            rr = env.http("POST", "/api/user-models", token=tok_a, json=payload)
            ok = rr.status_code == 201
            c.check(f"2.{i+1} 保存 {v['label']} 配置成功", ok, f"status={rr.status_code} {rr.text[:80] if not ok else ''}")
            if ok:
                saved[v["id"]] = rr.json()["id"]
        c.eq("2.11 10 家固定厂商全部保存成功", len(saved), len(vendors) - 1)

        # ---- 3. 列表只回打码，不回 Key ----
        lst = env.http("GET", "/api/user-models", token=tok_a).json()
        c.eq("3.1 列表条数", len(lst), len(vendors) - 1)
        c.check("3.2 api_key 是打码对象、不含明文字段", all(
            isinstance(row["api_key"], dict)
            and set(row["api_key"].keys()) <= {"configured", "masked", "state"}
            for row in lst
        ))
        c.check("3.3 所有已配置 Key 都标记为已配置", all(row["api_key"]["configured"] for row in lst))
        c.check("3.4 打码值只有星号（不泄露首尾片段）", all(set(row["api_key"]["masked"]) == {"*"} for row in lst))
        c.check("3.5 响应正文不含测试 Key", K_A not in env.http("GET", "/api/user-models", token=tok_a).text)

        # ---- 4. 测试连接走真实请求（假服务模拟各家），结果分类正确 ----
        # 用第一个厂商的配置：把其地址临时指向假服务，验证「保存的地址原样用于请求」
        first_id = saved[vendors[0]["id"]]
        fake.reset()
        test_payload = {
            "id": first_id, "name": "测试", "provider": "zhipu",
            "base_url": fake.base, "model": "glm-test", "api_key": "",  # 留空 → 用已保存的 Key
        }
        tr = env.http("POST", "/api/user-models/test", token=tok_a, json=test_payload)
        c.eq("4.1 测试连接返回 200", tr.status_code, 200)
        body = tr.json()
        c.eq("4.2 模式为 real（真实请求，不是 mock）", body["mode"], "real")
        c.eq("4.3 结果为成功", body["ok"], True)
        c.eq("4.4 分类为 ok", body["category"], "ok")
        c.eq("4.5 端点为假服务 + /chat/completions", body["endpoint"], f"{fake.base}/chat/completions")
        c.eq("4.6 模型名回显正确", body["model"], "glm-test")
        c.check("4.7 成功文案含「已保存的 Key」", "已保存的 Key" in body["message"])
        c.check("4.8 成功文案不含 Key 内容", K_A not in body["message"])
        c.eq("4.9 假服务收到 1 次请求", fake.count(), 1)
        c.check("4.10 发给上游的 Key 就是已保存那把", f"Bearer {K_A}" in fake.auths())
        c.check("4.11 模型名随请求发出", "glm-test" in str(fake.calls))

        # 新增草稿：用表单里未保存的 Key
        fake.reset()
        tr2 = env.http("POST", "/api/user-models/test", token=tok_a, json={
            "name": "草稿", "provider": "zhipu", "base_url": fake.base,
            "model": "glm-draft", "api_key": K_B,
        })
        b2 = tr2.json()
        c.eq("4.12 草稿测试成功", b2["ok"], True)
        c.check("4.13 草稿文案含「本次填写的 Key」", "本次填写的 Key" in b2["message"])
        c.check("4.14 草稿用表单 Key 发出", f"Bearer {K_B}" in fake.auths())
        c.check("4.15 草稿未用别人的 Key", f"Bearer {K_A}" not in fake.auths())

        # ---- 5. 各家错误分类：401/404/429/空正文 ----
        from ai_client import explain_status
        cat401, _ = explain_status(401, '{"error":{"message":"invalid api key"}}', "https://x/v1/chat/completions")
        c.check("5.1 401 归类为认证问题", cat401 in ("auth", "key", "unauthorized"), f"category={cat401}")
        cat404, _ = explain_status(404, '{"error":{"message":"model not found"}}', "https://x/v1/chat/completions")
        c.check("5.2 404 归类为模型/地址问题", cat404 in ("model", "notfound", "not_found", "url"), f"category={cat404}")
        cat429, _ = explain_status(429, '{"error":{"message":"rate limit"}}', "https://x/v1/chat/completions")
        c.check("5.3 429 归类为限流", cat429 in ("rate", "rate_limit", "limit", "quota"), f"category={cat429}")

        # ---- 6. 无 Key / 空地址不发请求、不 mock 假成功 ----
        fake.reset()
        no_key = env.http("POST", "/api/user-models/test", token=tok_a, json={
            "name": "无 Key", "provider": "zhipu", "base_url": fake.base,
            "model": "glm-x", "api_key": "",
        })
        nk = no_key.json()
        c.eq("6.1 无 Key 返回 unconfigured", nk["mode"], "unconfigured")
        c.eq("6.2 无 Key 不发请求", fake.count(), 0)
        c.check("6.3 无 Key 明确不 mock", "mock" in nk["message"] or "API Key" in nk["message"])
        no_url = env.http("POST", "/api/user-models/test", token=tok_a, json={
            "name": "无地址", "provider": "zhipu", "base_url": "",
            "model": "glm-x", "api_key": K_A,
        })
        nu = no_url.json()
        c.eq("6.4 空地址返回 unconfigured", nu["mode"], "unconfigured")
        c.eq("6.5 空地址不发请求", fake.count(), 0)

        # ---- 7. 用户隔离：B 借 A 的配置 id 测不到 A 的 Key ----
        fake.reset()
        borrow = env.http("POST", "/api/user-models/test", token=tok_b, json={
            "id": first_id, "name": "借用的", "provider": "zhipu", "base_url": fake.base,
            "model": "glm-x", "api_key": "",
        })
        c.eq("7.1 B 借 A 的配置 id 返回 404", borrow.status_code, 404)
        c.eq("7.2 借用不发上游请求", fake.count(), 0)
        c.check("7.3 B 列表看不到 A 的配置", len(env.http("GET", "/api/user-models", token=tok_b).json()) == 0)

        # ---- 8. 普通用户不能碰管理员系统级配置写入；列表只读可看（不含 Key）----
        c.check("8.1 普通用户新增管理员模型配置被拒",
                env.http("POST", "/api/admin/ai-models", token=tok_a, json={
                    "name": "越权", "model": "m", "base_url": fake.base,
                }).status_code in (403, 404))
        c.check("8.1b 普通用户删除管理员模型配置被拒",
                env.http("DELETE", "/api/admin/ai-models/1", token=tok_a).status_code in (403, 404))
        adm = env.http("GET", "/api/admin/ai-models", token=tok_admin)
        c.eq("8.2 管理员可访问系统级模型列表", adm.status_code, 200)

        # ---- 9. 新增表单不预填任何厂商（前端纯函数已单测，这里验证接口无默认值强加）----
        c.check("9.1 服务商清单是可选辅助，不含 is_default 强加字段",
                all("is_default" not in v for v in vendors))
    finally:
        fake.close()

    return c.done()


if __name__ == "__main__":
    sys.exit(main())

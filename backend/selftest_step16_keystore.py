"""第16组：API Key 存储保护（DPAPI）定向自测。

全程不连 MySQL、不联网（可选的真实库核对只数条数，不读值）：
- 单元部分直接调 keyvault 与迁移函数 _upgrade_key_rows（库是内存 SQLite 的临时表）；
- 接口部分用真实 models + 真实路由跑在内存 SQLite 上（selftest_lib.AppEnv）；
- 跑完不留任何账号、配置或文件。

覆盖：DPAPI 正常加解密 / 加密失败不落明文 / 损坏密文不外发 / 历史明文升级成功 /
升级失败保留旧值 / 迁移重复执行安全 / 开发模式必须显式开启。

设置 SP_CHECK_DB=1 时追加一段真实库「只读」核对（只输出各类条数）。
"""

import base64
import ctypes
import os
import sys
from ctypes import wintypes

BACKEND = os.path.dirname(os.path.abspath(__file__))
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

from selftest_lib import AppEnv, Checks, FakeOpenAI  # noqa: E402

import ai_client  # noqa: E402
import keyvault  # noqa: E402
import models  # noqa: E402
from keyvault import (  # noqa: E402
    STATE_DAMAGED,
    STATE_EMPTY,
    STATE_OK,
    STATE_PLAINTEXT,
    STATE_UNSUPPORTED,
    KeyProtectError,
)
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.exc import StatementError  # noqa: E402

KEY = "sk-keystore-selftest-0001"      # 占位 Key，不是任何真实凭证
KEY2 = "sk-keystore-selftest-0002"
PW = "Keystore-Selftest-Pass-1"


def main() -> int:
    c = Checks("第16组 API Key 存储保护（DPAPI）定向自测")
    keyvault.set_dev_plaintext(False)
    real_dpapi = keyvault._dpapi
    fake = FakeOpenAI()
    env: AppEnv | None = None
    try:
        # ---------------- A. DPAPI 正常加解密 ----------------
        mode = keyvault.keystore_mode()
        c.check(
            "A1 默认存储方式是系统加密（DPAPI），标签里没有「未加密」",
            mode["mode"] == "dpapi" and mode["encrypted"] is True and "未加密" not in mode["label"],
        )
        c.check("A2 开发模式（明文）默认关闭", keyvault.dev_plaintext_enabled() is False)

        cipher = keyvault.protect(KEY)
        c.check(
            "A3 加密结果带 enc:v1: 前缀、不含明文、判定为密文",
            cipher.startswith(keyvault.PREFIX) and KEY not in cipher and keyvault.is_protected(cipher),
        )
        c.check("A4 密文能解回原文", keyvault.unprotect(cipher) == KEY)
        c.eq("A5 inspect 返回 (原文, ok)", keyvault.inspect(cipher), (KEY, STATE_OK))
        c.eq("A6 key_state 只报状态", keyvault.key_state(cipher), STATE_OK)
        c.check("A7 同一把 Key 两次加密的密文不同（DPAPI 自带随机量）", keyvault.protect(KEY) != cipher)
        uni = "密钥-测试-键-0002"
        c.check("A8 非 ASCII 内容也能原样往返", keyvault.unprotect(keyvault.protect(uni)) == uni)
        c.eq(
            "A9 空值不加密、状态为 empty",
            (keyvault.protect(""), keyvault.protect("   "), keyvault.key_state(None), keyvault.key_state("")),
            ("", "", STATE_EMPTY, STATE_EMPTY),
        )

        # ---------------- B. 加密失败：拒绝保存，不落明文 ----------------
        def boom(data, *, protect):
            raise OSError("simulated-dpapi-failure")

        keyvault._dpapi = boom
        raised = None
        try:
            keyvault.protect(KEY)
        except KeyProtectError as exc:
            raised = exc
        c.check("B1 DPAPI 失败时 protect 抛 KeyProtectError，绝不返回明文", isinstance(raised, KeyProtectError))
        c.check(
            "B2 错误信息可读，且信息与类别里都没有 Key",
            raised is not None and "没有保存" in str(raised)
            and KEY not in str(raised) and KEY not in (raised.category or ""),
        )
        c.eq("B3 错误类别只给脱敏后的异常类名", getattr(raised, "category", None), "OSError")

        env = AppEnv()
        env.register("t16_user", PW)
        token = env.login("t16_user", PW)

        def count(table: str) -> int:
            with env.session() as db:
                return db.execute(text(f"SELECT COUNT(*) FROM `{table}`")).scalar()

        def raw_has(table: str, needle: str) -> bool:
            with env.session() as db:
                rows = db.execute(text(f"SELECT api_key FROM `{table}`")).all()
            return any(needle in (r[0] or "") for r in rows)

        body = {
            "name": "k1", "model": "m1", "base_url": fake.base + "/v1",
            "api_key": KEY, "temperature": 0.3, "max_tokens": 512,
        }
        r = env.http("POST", "/api/user-models", json=body, token=token)
        c.eq("B4 个人配置：加密不可用时接口拒绝保存（HTTP 503）", r.status_code, 503)
        c.check("B5 503 提示可读且不含 Key", "没有保存" in r.json().get("detail", "") and KEY not in r.text)
        c.eq("B6 个人配置表没有落下任何一行", count("sp_user_model_config"), 0)
        c.check("B7 个人配置表里没有明文 Key", not raw_has("sp_user_model_config", KEY))

        admin_token = env.make_user("t16_admin", PW, role="admin")
        r = env.http(
            "POST", "/api/admin/ai-models",
            json={"name": "sys1", "model": "m1", "base_url": fake.base, "api_key": KEY},
            token=admin_token,
        )
        c.eq("B8 管理员配置：加密不可用时同样拒绝保存（HTTP 503）", r.status_code, 503)
        c.eq("B9 系统配置表没有落下任何一行", count("sp_ai_model_config"), 0)

        err = None
        with env.session() as db:
            db.add(models.UserModelConfig(user_id=1, name="x", model="m", api_key=KEY, is_active=True))
            try:
                db.commit()
            except StatementError as exc:
                err = exc
                db.rollback()
        c.check(
            "B10 ORM 层：提交失败抛 StatementError，根因是 KeyProtectError",
            isinstance(err, StatementError) and isinstance(getattr(err, "orig", None), KeyProtectError),
        )
        c.check("B11 异常文本里没有 Key", err is not None and KEY not in str(err))

        keyvault._dpapi = real_dpapi
        r = env.http("POST", "/api/user-models", json=body, token=token)
        c.eq("B12 系统加密恢复后同一表单可以保存（HTTP 201）", r.status_code, 201)
        cfg_id = r.json()["id"]
        with env.session() as db:
            raw = db.execute(
                text("SELECT api_key FROM `sp_user_model_config` WHERE id = :i"), {"i": cfg_id}
            ).scalar()
            orm_value = db.get(models.UserModelConfig, cfg_id).api_key
        c.check("B13 库里存的是密文、不含明文", str(raw).startswith(keyvault.PREFIX) and KEY not in str(raw))
        c.check("B14 ORM 读回的是解密后的 Key", orm_value == KEY)
        c.check("B15 接口响应里只有打码，没有明文", KEY not in r.text and r.json()["api_key"]["configured"] is True)

        # ---------------- C. 损坏 / 未知密文：按不可用处理，绝不外发 ----------------
        damaged = keyvault.PREFIX + base64.b64encode(b"this-is-not-a-dpapi-blob" * 3).decode()
        unknown = "enc:v2:not-a-known-version"

        def set_raw(value: str) -> None:
            with env.session() as db:
                db.execute(
                    text("UPDATE `sp_user_model_config` SET api_key = :v WHERE id = :i"),
                    {"v": value, "i": cfg_id},
                )
                db.commit()

        set_raw(damaged)
        c.eq("C1 解不开的 enc:v1: 值判为 damaged", keyvault.key_state(damaged), STATE_DAMAGED)
        c.check("C2 unprotect 对损坏密文返回空串，绝不返回密文本身", keyvault.unprotect(damaged) == "")
        with env.session() as db:
            row = db.get(models.UserModelConfig, cfg_id)
            c.check("C3 ORM 读到的 Key 是空串", row.api_key == "")
            row.is_default = True
            db.commit()
            uid = row.user_id
            cfg = ai_client.resolve_model_config(db, user_id=uid)
        c.check(
            "C4 解析出的运行配置不带任何 Key，按未配置处理",
            cfg.api_key == "" and damaged not in cfg.api_key and ai_client.is_mock_mode(cfg),
        )
        with env.session() as db:
            info = ai_client.describe_effective_model(db, uid)
        c.check(
            "C5 「当前实际使用」标明 key_damaged、不可用，并提示重新输入",
            info["key_state"] == STATE_DAMAGED and info["problem"] == "key_damaged"
            and info["available"] is False and "重新输入" in info["note"],
        )
        r = env.http("GET", "/api/user-models", token=token)
        item = next(x for x in r.json() if x["id"] == cfg_id)
        c.eq(
            "C6 列表里这条 Key 显示为 damaged（未配置、打码为空）",
            item["api_key"],
            {"configured": False, "masked": "", "state": STATE_DAMAGED},
        )
        c.check("C7 列表响应里没有密文", damaged not in r.text)

        r = env.http(
            "POST", "/api/user-models/test",
            json={"id": cfg_id, "name": "x", "model": "m", "base_url": fake.base + "/v1"},
            token=token,
        )
        c.check(
            "C8 用这条配置测试 → 明确失败并提示重新输入",
            r.status_code == 200 and r.json()["ok"] is False
            and r.json()["mode"] == "unconfigured" and "无法解密" in r.json()["message"],
        )
        c.eq("C9 失败的测试没有向上游发任何请求", fake.count(), 0)

        r = env.http(
            "POST", "/api/user-models/test",
            json={"name": "x", "model": "m", "base_url": fake.base + "/v1", "api_key": damaged},
            token=token,
        )
        c.check(
            "C10 把密文当 Key 填进表单 → 同样拒绝",
            r.json()["ok"] is False and "无法解密" in r.json()["message"] and damaged not in r.text,
        )
        c.eq("C11 仍然没有外发请求", fake.count(), 0)

        set_raw(unknown)
        c.eq("C12 未知版本的 enc: 值判为 unsupported", keyvault.key_state(unknown), STATE_UNSUPPORTED)
        c.check("C13 未知版本同样不返回密文", keyvault.unprotect(unknown) == "")
        with env.session() as db:
            info = ai_client.describe_effective_model(db, uid)
        c.check(
            "C14 「当前实际使用」标明 key_unsupported、不可用",
            info["key_state"] == STATE_UNSUPPORTED and info["problem"] == "key_unsupported"
            and info["available"] is False and "重新输入" in info["note"],
        )

        # AI 入口（知识点提取）走同一条解析：不会拿密文去请求上游
        with env.session() as db:
            result = ai_client.ask_json(
                "系统提示", "用户提示", lambda: {"ok": True},
                db=db, user_id=uid,
            )
        c.check("C15 知识点提取在这种状态下走 mock，不产生真实调用", result.mode == "mock" and result.ok is True)
        c.eq("C16 AI 入口没有向上游发任何请求", fake.count(), 0)

        # ---------------- D. 历史明文升级：成功 ----------------
        mig = create_engine("sqlite://")
        with mig.begin() as conn:
            conn.execute(text("CREATE TABLE `t_mig` (id INTEGER PRIMARY KEY, api_key TEXT)"))
            good_cipher = keyvault.protect("sk-legacy-good-0003")
            seed = {
                1: "sk-legacy-a-0001",      # 待升级的明文
                2: good_cipher,             # 已是密文
                3: "",                      # 空串
                4: None,                    # NULL
                5: damaged,                 # 损坏密文
                6: unknown,                 # 未知版本
                7: "   ",                   # 全空白
            }
            for rid, val in seed.items():
                conn.execute(text("INSERT INTO `t_mig` (id, api_key) VALUES (:i, :v)"), {"i": rid, "v": val})

        def snapshot() -> dict:
            with mig.connect() as conn:
                return dict(conn.execute(text("SELECT id, api_key FROM `t_mig`")).all())

        before = snapshot()
        import database

        with mig.begin() as conn:
            done, failed, category = database._upgrade_key_rows(conn, "t_mig", keyvault.protect)
        c.eq("D1 升级结果：成功 1 条、失败 0 条、无错误类别", (done, failed, category), (1, 0, None))
        after = snapshot()
        c.check(
            "D2 明文行已变成密文，且能解回原值",
            str(after[1]).startswith(keyvault.PREFIX)
            and keyvault.inspect(after[1]) == ("sk-legacy-a-0001", STATE_OK),
        )
        c.eq(
            "D3 其余各行（已加密 / 空 / NULL / 损坏 / 未知版本 / 空白）原样未动",
            {k: after[k] for k in (2, 3, 4, 5, 6, 7)},
            {k: before[k] for k in (2, 3, 4, 5, 6, 7)},
        )

        # ---------------- F. 迁移重复执行安全 ----------------
        with mig.begin() as conn:
            done2, failed2, _ = database._upgrade_key_rows(conn, "t_mig", keyvault.protect)
        c.eq("F1 第二次执行：成功 0、失败 0", (done2, failed2), (0, 0))
        c.eq("F2 第二次执行后所有行的值与第一次执行后完全一致", snapshot(), after)

        # ---------------- E. 升级失败：保留旧值 ----------------
        mig2 = create_engine("sqlite://")
        with mig2.begin() as conn:
            conn.execute(text("CREATE TABLE `t_mig2` (id INTEGER PRIMARY KEY, api_key TEXT)"))
            for rid, val in {11: "sk-up-good-0011", 12: "sk-up-bad-0012"}.items():
                conn.execute(text("INSERT INTO `t_mig2` (id, api_key) VALUES (:i, :v)"), {"i": rid, "v": val})

        def protect_some_fail(plain: str) -> str:
            if "-bad-" in plain:
                raise KeyProtectError("simulated", category="SimulatedError")
            return keyvault.protect(plain)

        with mig2.begin() as conn:
            done, failed, category = database._upgrade_key_rows(conn, "t_mig2", protect_some_fail)
        c.eq("E1 部分失败：成功 1、失败 1，错误类别是脱敏后的类别名", (done, failed, category), (1, 1, "SimulatedError"))
        with mig2.connect() as conn:
            rows = dict(conn.execute(text("SELECT id, api_key FROM `t_mig2`")).all())
        c.eq("E2 加密失败的那一行原值一字不改", rows[12], "sk-up-bad-0012")
        c.check(
            "E3 没失败的那一行正常升级",
            str(rows[11]).startswith(keyvault.PREFIX) and keyvault.inspect(rows[11]) == ("sk-up-good-0011", STATE_OK),
        )

        def protect_crash(plain: str) -> str:
            raise RuntimeError("unexpected-simulated-crash")

        with mig2.begin() as conn:
            conn.execute(text("UPDATE `t_mig2` SET api_key = 'sk-up-good-0011' WHERE id = 11"))
        before_crash = {k: v for k, v in snapshot2(mig2).items()}
        crashed = False
        try:
            with mig2.begin() as conn:
                database._upgrade_key_rows(conn, "t_mig2", protect_crash)
        except RuntimeError:
            crashed = True
        c.check("E4 加密过程出现未归类异常：异常向上抛出（不吞掉）", crashed)
        c.eq("E5 抛异常前没有任何行被改写", snapshot2(mig2), before_crash)

        def protect_returns_plain(plain: str) -> str:
            return plain  # 模拟「开发模式」：不加密

        with mig2.begin() as conn:
            done, failed, _ = database._upgrade_key_rows(conn, "t_mig2", protect_returns_plain)
        c.eq("E6 加密函数返回明文时不改写（成功 0、失败 0）", (done, failed), (0, 0))
        c.eq("E7 原值保持不变", snapshot2(mig2), before_crash)

        def protect_broken(plain: str) -> str:
            return damaged  # 模拟「写进去就解不开」的坏密文

        rejected = False
        try:
            with mig2.begin() as conn:
                database._upgrade_key_rows(conn, "t_mig2", protect_broken)
        except RuntimeError:
            rejected = True
        c.check("E8 回读校验：写进去解不开的值会触发异常", rejected)
        c.eq("E9 事务回滚后原值仍然一字不改", snapshot2(mig2), before_crash)

        mig.dispose()
        mig2.dispose()

        # ---------------- G. 开发模式（明文）必须显式开启 ----------------
        from config import settings

        c.check("G1 配置默认值：开发模式关闭（未用环境变量打开）", settings.keystore_dev_plaintext is False)
        keyvault.set_dev_plaintext(True)
        mode = keyvault.keystore_mode()
        c.check(
            "G2 开发模式打开后：标记为未加密，标签写明「本地密钥未加密」",
            mode["mode"] == "plaintext-dev" and mode["encrypted"] is False and "本地密钥未加密" in mode["label"],
        )
        c.eq("G3 开发模式下 protect 原样返回", keyvault.protect(KEY2), KEY2)
        c.eq("G4 开发模式下的值状态是 plaintext", keyvault.inspect(KEY2), (KEY2, STATE_PLAINTEXT))
        with env.engine.connect() as conn:
            database._migrate_key_columns(conn)   # 开发模式：只提示，不动数据
        with env.session() as db:
            still = db.execute(
                text("SELECT api_key FROM `sp_user_model_config` WHERE id = :i"), {"i": cfg_id}
            ).scalar()
        c.eq("G5 开发模式下迁移不改写任何历史值", still, unknown)
        keyvault.set_dev_plaintext(False)
        c.check("G6 关闭开发模式后恢复为系统加密", keyvault.keystore_mode()["encrypted"] is True)
        keyvault._dpapi = boom
        plain_fallback = None
        try:
            plain_fallback = keyvault.protect(KEY2)
        except KeyProtectError:
            plain_fallback = None
        keyvault._dpapi = real_dpapi
        c.check("G7 非 Windows/DPAPI 不可用时（未开开发模式）：宁可报错也不存明文", plain_fallback is None)

        # ---------------- I. 与既有密文互通（库里和旧版 exe 里的密文必须一直解得开） ----------------
        # 2026-12-05 10:45 的真实教训：重写时漏传附加熵，新旧密文互不相认，
        # 用户已保存的 Key 会被判成「损坏」。这里把既定格式的参考实现固定下来，两个方向都验。
        def ref_dpapi(data: bytes, *, protect: bool, entropy: bytes | None) -> bytes:
            """既定格式的参考实现（与 2026-12-05 04:43 版 exe 完全一致）。"""
            class _B(ctypes.Structure):
                _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

            def blob(raw: bytes):
                buf = ctypes.create_string_buffer(raw, len(raw))
                return _B(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

            in_blob, in_buf = blob(data)
            ent_blob, ent_buf = blob(entropy or b"")
            out_blob = _B()
            c32 = ctypes.WinDLL("crypt32", use_last_error=True)
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            if protect:
                fn = c32.CryptProtectData
                fn.argtypes = [ctypes.POINTER(_B), ctypes.c_void_p, ctypes.POINTER(_B),
                               ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_B)]
            else:
                fn = c32.CryptUnprotectData
                fn.argtypes = [ctypes.POINTER(_B), ctypes.POINTER(ctypes.c_wchar_p), ctypes.POINTER(_B),
                               ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_B)]
            fn.restype = wintypes.BOOL
            if not fn(ctypes.byref(in_blob), None, ctypes.byref(ent_blob), None, None,
                      0x1, ctypes.byref(out_blob)):
                raise ctypes.WinError(ctypes.get_last_error())
            k32.LocalFree.argtypes = [ctypes.c_void_p]
            k32.LocalFree.restype = ctypes.c_void_p
            try:
                return ctypes.string_at(out_blob.pbData, out_blob.cbData)
            finally:
                k32.LocalFree(out_blob.pbData)
                del in_buf, ent_buf

        ent = keyvault._ENTROPY
        legacy_value = keyvault.PREFIX + base64.b64encode(
            ref_dpapi(KEY.encode("utf-8"), protect=True, entropy=ent)
        ).decode("ascii")
        c.eq("I1 旧版 exe 写出的密文，当前代码能解回原 Key", keyvault.inspect(legacy_value), (KEY, STATE_OK))
        c.eq("I2 旧版密文经 ORM 读取路径（unprotect）同样得到原 Key", keyvault.unprotect(legacy_value), KEY)
        fresh = keyvault.protect(KEY)
        fresh_plain = ref_dpapi(base64.b64decode(fresh[len(keyvault.PREFIX):]), protect=False, entropy=ent)
        c.eq("I3 当前代码写出的密文，旧版实现能原样解开", fresh_plain.decode("utf-8"), KEY)
        c.check("I4 既有密文不会被当成需要升级的明文", keyvault.is_protected(legacy_value))
        no_entropy = keyvault.PREFIX + base64.b64encode(
            ref_dpapi(KEY.encode("utf-8"), protect=True, entropy=None)
        ).decode("ascii")
        c.eq("I5 附加熵不对的密文判为 damaged（绝不回落成明文或外发）", keyvault.key_state(no_entropy), STATE_DAMAGED)
        with env.session() as db:
            cfg = db.get(models.UserModelConfig, cfg_id)
            cfg.is_active = True
            cfg.is_default = True
            db.commit()
            with env.engine.begin() as conn:
                conn.execute(
                    text("UPDATE `sp_user_model_config` SET api_key = :v WHERE id = :i"), {"v": legacy_value, "i": cfg_id}
                )
            db.expire_all()
            db_cfg = ai_client.resolve_model_config(db, user_id=uid)
        c.eq("I6 库里是旧版密文时，运行配置能拿到可用 Key", (db_cfg.source, bool(db_cfg.api_key)), ("user", True))
        c.check("I7 运行配置里的 Key 确实是原 Key 而不是密文", db_cfg.api_key == KEY)

        # ---------------- H. 真实库只读核对（可选） ----------------
        if os.environ.get("SP_CHECK_DB") == "1":
            with env.database.engine.connect() as conn:
                for table in ("sp_ai_model_config", "sp_user_model_config"):
                    rows = conn.execute(text(f"SELECT api_key FROM `{table}`")).all()
                    states = {"empty": 0, "ok": 0, "plaintext": 0, "damaged": 0, "unsupported": 0}
                    for (val,) in rows:
                        states[keyvault.key_state(val)] += 1
                    print(f"[真实库·只读] {table} 共 {len(rows)} 行，Key 状态分布：{states}")
                    c.check(
                        f"H {table}：没有明文、没有损坏或未知版本的 Key",
                        states["plaintext"] == 0 and states["damaged"] == 0 and states["unsupported"] == 0,
                        f"{states}",
                    )
        else:
            print("[提示] 未设置 SP_CHECK_DB=1，跳过真实库只读核对")

        return c.done()
    finally:
        keyvault._dpapi = real_dpapi
        keyvault.set_dev_plaintext(False)
        fake.close()


def snapshot2(engine):
    with engine.connect() as conn:
        return dict(conn.execute(text("SELECT id, api_key FROM `t_mig2`")).all())


if __name__ == "__main__":
    sys.exit(main())

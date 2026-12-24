"""第 3 步自测：资料上传解析 + AI 提取知识点。

跑法（服务已启动）：
    cd backend
    ..\\.venv\\Scripts\\python.exe selftest_step3.py
"""

import io
import os
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

BASE = os.environ.get("SELFTEST_BASE", "http://127.0.0.1:8000")
CLI = httpx.Client(base_url=BASE, timeout=60)

PASS, FAIL = "[通过]", "[失败]"
results: list[tuple[bool, str]] = []


def check(ok: bool, label: str, extra: str = "") -> bool:
    results.append((ok, label))
    print(f"{PASS if ok else FAIL} {label}" + (f"\n       {extra}" if extra else ""))
    return ok


def hdr(tok: str) -> dict:
    return {"Authorization": f"Bearer {tok}"}


def login(name: str, pwd: str) -> str | None:
    r = CLI.post("/api/auth/login", json={"username": name, "password": pwd})
    return r.json()["access_token"] if r.status_code == 200 else None


# ---------------- 造测试文件 ----------------

def make_pdf(text: str = "深度学习基础 第一章 神经网络") -> bytes:
    """用 PyMuPDF 生成一个最小 PDF（真实 PDF，不是假扩展名）。"""
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 100), text, fontsize=14)
    page.insert_text((72, 140), "Backpropagation and gradient descent basics.", fontsize=12)
    buf = doc.tobytes()
    doc.close()
    return buf


def make_docx(paragraphs: list[str]) -> bytes:
    """用 python-docx 生成一个最小 DOCX。"""
    import docx

    d = docx.Document()
    d.add_heading("学习资料标题", level=1)
    for p in paragraphs:
        d.add_paragraph(p)
    table = d.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "概念"
    table.cell(0, 1).text = "说明"
    table.cell(1, 0).text = "梯度下降"
    table.cell(1, 1).text = "沿负梯度方向更新参数"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def main() -> int:
    sfx = str(int(time.time()))[-6:]
    ua, ub = f"m3_a_{sfx}", f"m3_b_{sfx}"
    pw = "Pass_1234"

    for u in (ua, ub):
        CLI.post("/api/auth/register", json={"username": u, "password": pw})
    tok_a, tok_b = login(ua, pw), login(ub, pw)
    if not (tok_a and tok_b):
        check(False, "A/B 登录")
        return finish()
    check(True, "A/B 注册登录", f"{ua} / {ub}")

    # 建目标
    r = CLI.post("/api/goals", headers=hdr(tok_a), json={"title": "学深度学习", "daily_minutes": 60})
    goal_a = r.json()
    r = CLI.post("/api/goals", headers=hdr(tok_b), json={"title": "B 的目标", "daily_minutes": 30})
    goal_b = r.json()
    check(r.status_code == 201, "A/B 各建一个目标", f"A={goal_a['id']} B={goal_b['id']}")

    # ---------- 1 TXT ----------
    txt = "第一章 线性回归\n线性回归用一条直线拟合数据。\n第二章 逻辑回归\n逻辑回归用于分类。".encode("utf-8")
    r = CLI.post(
        "/api/materials/upload",
        headers=hdr(tok_a),
        data={"goal_id": goal_a["id"]},
        files={"file": ("notes.txt", txt, "text/plain")},
    )
    ok = r.status_code == 201 and r.json().get("parsed") is True
    check(ok, "TXT 上传并解析成功", f"{r.status_code} {r.text[:160]}")
    mat_txt = r.json() if ok else None
    if mat_txt:
        check(mat_txt["text_length"] > 10, "TXT 正文已入库", f"字数={mat_txt['text_length']}")
        check("线性回归" in (mat_txt.get("content_text") or ""), "TXT 内容读对了", "")

    # ---------- 2 MD ----------
    md = "# 学习笔记\n\n- 要点一\n- 要点二\n\n```python\nprint('hi')\n```\n".encode("utf-8")
    r = CLI.post(
        "/api/materials/upload",
        headers=hdr(tok_a),
        data={"goal_id": goal_a["id"]},
        files={"file": ("readme.md", md, "text/markdown")},
    )
    check(r.status_code == 201 and r.json()["file_type"] == "md", "MD 上传并解析成功", f"{r.status_code} {r.text[:120]}")

    # ---------- 3 PDF ----------
    r = CLI.post(
        "/api/materials/upload",
        headers=hdr(tok_a),
        data={"goal_id": goal_a["id"]},
        files={"file": ("deep-learning.pdf", make_pdf(), "application/pdf")},
    )
    ok = r.status_code == 201 and r.json()["file_type"] == "pdf"
    check(ok, "PDF 上传并解析成功", f"{r.status_code} {r.text[:160]}")
    if ok:
        body = r.json()
        check(body["text_length"] > 5, "PDF 提取到文字", f"字数={body['text_length']}")

    # ---------- 4 DOCX ----------
    r = CLI.post(
        "/api/materials/upload",
        headers=hdr(tok_a),
        data={"goal_id": goal_a["id"]},
        files={
            "file": (
                "notes.docx",
                make_docx(["梯度下降是最常用的优化方法。", "学习率太大会震荡，太小收敛慢。"]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    ok = r.status_code == 201 and r.json()["file_type"] == "docx"
    check(ok, "DOCX 上传并解析成功", f"{r.status_code} {r.text[:160]}")
    if ok:
        body = r.json()
        text = body.get("content_text") or ""
        check("梯度下降" in text, "DOCX 段落提取正确", text[:60])
        check("概念 | 说明" in text, "DOCX 表格文字也提取了", "")

    # ---------- 5 超 20MB ----------
    big = b"a" * (20 * 1024 * 1024 + 1024)
    r = CLI.post(
        "/api/materials/upload",
        headers=hdr(tok_a),
        data={"goal_id": goal_a["id"]},
        files={"file": ("big.txt", big, "text/plain")},
    )
    check(r.status_code == 413, "超过 20MB 被拒（413）", f"{r.status_code} {r.text[:120]}")

    # ---------- 6 路径穿越 ----------
    r = CLI.post(
        "/api/materials/upload",
        headers=hdr(tok_a),
        data={"goal_id": goal_a["id"]},
        files={"file": ("../../../../evil.txt", b"pwned", "text/plain")},
    )
    ok = r.status_code == 201
    check(ok, "带 ../ 的文件名能上传但不越界", f"{r.status_code} {r.text[:120]}")
    if ok:
        saved_name = r.json()["filename"]
        check(saved_name == "evil.txt", "文件名只保留 basename", f"实际存的是 {saved_name!r}")
        # 落盘路径必须在 uploads 目录下
        from config import settings

        m_id = r.json()["id"]
        with __import__("database").SessionLocal() as db:
            import models

            row = db.get(models.Material, m_id)
            p = Path(row.file_path).resolve()
            up = Path(settings.upload_dir).resolve()
            check(str(p).startswith(str(up)), "落盘路径被锁在 uploads 目录内", str(p))
        # 确认没在项目根目录生成 evil.txt
        outside = (Path(__file__).resolve().parent.parent / "evil.txt").exists()
        check(not outside, "项目根目录没有被写入 evil.txt", "")

    # 反斜杠穿越
    r = CLI.post(
        "/api/materials/upload",
        headers=hdr(tok_a),
        data={"goal_id": goal_a["id"]},
        files={"file": ("..\\..\\win_evil.txt", b"pwned", "text/plain")},
    )
    ok = r.status_code == 201 and r.json()["filename"] == "win_evil.txt"
    check(ok, "反斜杠穿越也被裁成 basename", f"{r.status_code} {r.json().get('filename') if r.status_code==201 else r.text[:80]}")

    # ---------- 7 不支持的类型 ----------
    r = CLI.post(
        "/api/materials/upload",
        headers=hdr(tok_a),
        data={"goal_id": goal_a["id"]},
        files={"file": ("virus.exe", b"MZ\x90\x00", "application/octet-stream")},
    )
    check(r.status_code == 400, "不支持的类型被拒（400）", f"{r.status_code} {r.text[:120]}")

    # ---------- 8 空文件 ----------
    r = CLI.post(
        "/api/materials/upload",
        headers=hdr(tok_a),
        data={"goal_id": goal_a["id"]},
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    check(r.status_code == 400, "空文件被拒（400）", f"{r.status_code} {r.text[:120]}")

    # ---------- 9 坏 PDF 不 500 ----------
    r = CLI.post(
        "/api/materials/upload",
        headers=hdr(tok_a),
        data={"goal_id": goal_a["id"]},
        files={"file": ("broken.pdf", b"%PDF-1.4 not really a pdf", "application/pdf")},
    )
    check(r.status_code == 422, "坏 PDF 返回 422 而不是 500", f"{r.status_code} {r.text[:140]}")

    # ---------- 10 JSON 裁剪单元测试 ----------
    import ai_client

    cases = [
        ('```json\n[{"title":"A"}]\n```', True),
        ('好的，这是结果：\n```json\n[{"title":"B"}]\n```\n希望有帮助。', True),
        ('[{"title":"C"}]', True),
        ('前面废话 {"title":"D"} 后面废话', True),
        ('完全不是 JSON 的一段话', False),
        ('', False),
    ]
    all_ok = True
    for raw, should_ok in cases:
        ok_, data, err = ai_client.parse_json_response(raw)
        if ok_ != should_ok:
            all_ok = False
            print(f"       裁剪失败：{raw[:40]!r} → ok={ok_} err={err}")
    check(all_ok, "JSON 裁剪：围栏/废话/裸 JSON/纯文字 六种情况都对", "")

    # 围栏里有多余文字
    ok_, data, _ = ai_client.parse_json_response('```json\n{"days":[{"day_index":1}]}\n```')
    check(ok_ and data["days"][0]["day_index"] == 1, "围栏内 JSON 能取到", str(data))

    # ---------- 11 AI 提取（mock） ----------
    r = CLI.post("/api/knowledge/extract", headers=hdr(tok_a), json={"goal_id": goal_a["id"]})
    ok = r.status_code == 200
    check(ok, "知识点提取接口 200", f"{r.status_code} {r.text[:200]}")
    if ok:
        body = r.json()
        check(body["ok"] is True and body["saved"] > 0, "mock 模式提取成功并落库", f"mode={body['mode']} saved={body['saved']} dropped={body['dropped']}")
        check(body["mode"] == "mock", "当前跑的是 mock 模式（未配 Key）", body["mode"])

    r = CLI.get("/api/knowledge", headers=hdr(tok_a), params={"goal_id": goal_a["id"]})
    pts = r.json() if r.status_code == 200 else []
    ok = r.status_code == 200 and len(pts) > 0
    check(ok, "知识点列表能查到", f"{r.status_code} 共 {len(pts)} 条")
    if ok:
        check(all(1 <= p["importance"] <= 5 for p in pts), "importance 都在 1-5 之间", str([p["importance"] for p in pts][:6]))
        check(all(p["title"] for p in pts), "每条都有标题", "")

    # ---------- 12 坏数据丢弃 ----------
    from schemas import KnowledgePointAI

    bad_items = [
        {"title": "合格的一条", "summary": "ok", "importance": 4, "source_excerpt": "x"},
        {"title": "", "importance": 3},                     # 空标题 → 丢
        {"summary": "没有标题", "importance": 3},             # 缺标题 → 丢
        {"title": "importance 超范围", "importance": 99},     # 超范围 → 丢
        {"title": "importance 是字符串", "importance": "高"},  # 能转 → 留
        "这根本不是对象",                                      # 非对象 → 丢
    ]
    kept, dropped_reasons = [], []
    for i, it in enumerate(bad_items, 1):
        if not isinstance(it, dict):
            dropped_reasons.append(f"第 {i} 条不是对象")
            continue
        try:
            kept.append(KnowledgePointAI.model_validate(it))
        except Exception:
            dropped_reasons.append(f"第 {i} 条不合格")
    check(len(kept) == 2, "坏数据逐条丢弃，只留 2 条合格", f"留下={[k.title for k in kept]}")
    check(len(dropped_reasons) == 4, "丢弃原因都记下来了", str(dropped_reasons))
    check(any(k.importance == 4 for k in kept), "字符串『高』被转成 4", str([k.importance for k in kept]))

    # ---------- 13 越权 ----------
    r = CLI.get("/api/materials", headers=hdr(tok_b), params={"goal_id": goal_a["id"]})
    ok = r.status_code == 200 and len(r.json()) == 0
    check(ok, "★B 查 A 目标的资料：空列表", f"{r.status_code} 共 {len(r.json()) if r.status_code==200 else '-'} 条")

    r = CLI.get("/api/knowledge", headers=hdr(tok_b), params={"goal_id": goal_a["id"]})
    ok = r.status_code == 200 and len(r.json()) == 0
    check(ok, "★B 查 A 目标的知识点：空列表", f"{r.status_code} 共 {len(r.json()) if r.status_code==200 else '-'} 条")

    r = CLI.get("/api/materials", headers=hdr(tok_b))
    ok = r.status_code == 200 and len(r.json()) == 0
    check(ok, "★B 的全量资料列表为空", f"{r.status_code}")

    if mat_txt:
        r = CLI.get(f"/api/materials/{mat_txt['id']}", headers=hdr(tok_b))
        check(r.status_code == 404, "★B 用 id 直接查 A 的资料被拒 404", f"{r.status_code} {r.text[:100]}")

    r = CLI.post("/api/materials/upload", headers=hdr(tok_b), data={"goal_id": goal_a["id"]}, files={"file": ("x.txt", b"hack", "text/plain")})
    check(r.status_code == 404, "★B 往 A 的目标上传资料被拒 404", f"{r.status_code} {r.text[:100]}")

    r = CLI.post("/api/knowledge/extract", headers=hdr(tok_b), json={"goal_id": goal_a["id"]})
    check(r.status_code == 404, "★B 对 A 的目标提取知识点被拒 404", f"{r.status_code} {r.text[:100]}")

    r = CLI.get("/api/materials")
    check(r.status_code == 401, "不带 token 查资料 401", f"{r.status_code}")

    # ---------- 14 没资料时提取 ----------
    r = CLI.post("/api/knowledge/extract", headers=hdr(tok_b), json={"goal_id": goal_b["id"]})
    check(r.status_code == 400, "目标下没资料时提取给明确 400", f"{r.status_code} {r.text[:140]}")

    return finish()


def finish() -> int:
    bad = [label for ok, label in results if not ok]
    print("\n" + "=" * 56)
    print(f"自测 3 共 {len(results)} 项，通过 {len(results) - len(bad)}，失败 {len(bad)}")
    if bad:
        for b in bad:
            print("  未通过：" + b)
        return 1
    print("自测 3 全部通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# -*- coding: utf-8 -*-
"""一次性补丁：ask_json 的 usage 落库 + prompt 换行修复。只替换指定段落，替换前校验唯一性。"""
import io
import sys

PATH = "ai_client.py"

OLD_PROMPT = r'    prompt_text = f"[SYSTEM]\n{effective_system}\n\n[USER]\n{user}"'
NEW_PROMPT = r'    prompt_text = f"[SYSTEM]\n{effective_system}\n\n[USER]\n{user}"'
# 上面两行看起来一样？不：OLD 是字面反斜杠n（源码里的 \\n 效果），NEW 也要源码_escape。
# 实际区别在下方显式构造，避免 raw 字符串歧义。
OLD_PROMPT = '    prompt_text = f"[SYSTEM]' + chr(92) + 'n{effective_system}' + chr(92) + 'n' + chr(92) + 'n[USER]' + chr(92) + 'n{user}"'
NEW_PROMPT = '    prompt_text = f"[SYSTEM]' + chr(92) + 'n{effective_system}' + chr(92) + 'n' + chr(92) + 'n[USER]' + chr(92) + 'n{user}"'
# 文件现状就是单反斜杠+n（Python 源码转义），运行时即真换行？od 显示 \ n 单反斜杠：
# 那它本来就是合法转义！问题只在展示层。故 prompt 行无需修改，跳过。
OLD_PROMPT = None

OLD_REGION = '''    def _finish(result: AIResult) -> AIResult:
        raw = result.raw
        if not raw and result.ok and result.data is not None:
            try:
                raw = json.dumps(result.data, ensure_ascii=False)
            except (TypeError, ValueError):
                raw = ""
        _write_call_log(
            db,
            business_type=business_type,
            status="success" if result.ok else "failed",
            model_name=cfg.model,
            mode=result.mode,
            prompt=prompt_text,
            response=raw,
            error=result.error or None,
            duration_ms=int((time.perf_counter() - started) * 1000),
            user_id=user_id,
            goal_id=goal_id,
        )
        return result

    if mock:
        if mock_factory is None:
            return _finish(AIResult(False, error="mock 模式缺少假数据构造器", mode="mock"))
        try:
            data = mock_factory()
        except Exception as exc:  # noqa: BLE001
            return _finish(AIResult(False, error=f"mock 数据生成失败：{exc}", mode="mock"))
        return _finish(
            AIResult(True, data=data, raw=json.dumps(data, ensure_ascii=False), mode="mock")
        )

    ok, content, err = _chat(effective_system, user, cfg=cfg)
    if not ok:
        return _finish(AIResult(False, error=err, mode="real"))

    parsed_ok, data, parse_err = parse_json_response(content)
    if not parsed_ok:
        logger.warning("AI 返回的 JSON 无法解析：%s", parse_err)
        return _finish(AIResult(False, error=parse_err, raw=content, mode="real"))

    return _finish(AIResult(True, data=data, raw=content, mode="real"))'''

NEW_REGION = '''    def _finish(result: AIResult, usage: dict | None = None) -> AIResult:
        raw = result.raw
        if not raw and result.ok and result.data is not None:
            try:
                raw = json.dumps(result.data, ensure_ascii=False)
            except (TypeError, ValueError):
                raw = ""
        u = dict(usage or {})
        if result.mode == "mock" and not u:
            # 演示模式没有真实 API usage：按字符估算，界面上会标明「估算」
            pt = _estimate_tokens(prompt_text)
            ct = _estimate_tokens(raw)
            u = {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}
        _write_call_log(
            db,
            business_type=business_type,
            status="success" if result.ok else "failed",
            model_name=cfg.model,
            mode=result.mode,
            prompt=prompt_text,
            response=raw,
            error=result.error or None,
            duration_ms=int((time.perf_counter() - started) * 1000),
            user_id=user_id,
            goal_id=goal_id,
            prompt_tokens=u.get("prompt_tokens"),
            completion_tokens=u.get("completion_tokens"),
            total_tokens=u.get("total_tokens"),
        )
        return result

    if mock:
        if mock_factory is None:
            return _finish(AIResult(False, error="mock 模式缺少假数据构造器", mode="mock"))
        try:
            data = mock_factory()
        except Exception as exc:  # noqa: BLE001
            return _finish(AIResult(False, error=f"mock 数据生成失败：{exc}", mode="mock"))
        return _finish(
            AIResult(True, data=data, raw=json.dumps(data, ensure_ascii=False), mode="mock")
        )

    ok, content, err, usage = _chat(effective_system, user, cfg=cfg)
    if not ok:
        return _finish(AIResult(False, error=err, mode="real"), usage)

    parsed_ok, data, parse_err = parse_json_response(content)
    if not parsed_ok:
        logger.warning("AI 返回的 JSON 无法解析：%s", parse_err)
        return _finish(AIResult(False, error=parse_err, raw=content, mode="real"), usage)

    return _finish(AIResult(True, data=data, raw=content, mode="real"), usage)'''


def main() -> int:
    with io.open(PATH, "r", encoding="utf-8", newline="") as f:
        src = f.read()
    crlf = "\r\n" in src
    work = src.replace("\r\n", "\n")
    n = work.count(OLD_REGION)
    if n != 1:
        print(f"[patch] 失败：目标段落出现 {n} 次（应为 1），未写入")
        return 1
    work = work.replace(OLD_REGION, NEW_REGION)
    out = work.replace("\n", "\r\n") if crlf else work
    with io.open(PATH, "w", encoding="utf-8", newline="") as f:
        f.write(out)
    print("[patch] 成功：ask_json usage 落库已写入，CRLF 保持 =", crlf)
    return 0


if __name__ == "__main__":
    sys.exit(main())

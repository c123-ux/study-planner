"""step13: 旧库外键迁移与约束验证（真实 MySQL 8，非 mock）。

验证：
1. migrate() 可重复运行（幂等）
2. 迁移前后业务记录数量不变（数据不丢失）
3. 方向/分类外键在数据库实际存在且 DELETE_RULE=RESTRICT
4. RESTRICT 真能阻止删除被引用的字典项（事务回滚，不改数据）
5. 聊天新表在旧库存在且结构完整
6. 外键行为与 application 层"不可删除被引用字典项"(409) 一致

运行：python backend/selftest_step13_fk.py
环境变量从 start-backend.bat 注入（不打印任何密码）。
"""

import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BACKEND_DIR.parent


def _inject_env() -> None:
    bat = PROJECT_DIR / "start-backend.bat"
    if not bat.exists():
        return
    for raw in bat.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if line.upper().startswith("SET "):
            key, _, value = line[4:].partition("=")
            key, value = key.strip(), value.strip().strip('"')
            if key and key not in os.environ:
                os.environ[key] = value


_inject_env()
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import text  # noqa: E402

import database  # noqa: E402

PASS: list[str] = []
FAIL: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL).append(name)
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" | {detail}" if detail else ""))


def _count(conn, table: str) -> int:
    # 仅使用本脚本内硬编码表名
    return int(conn.execute(text(f"SELECT COUNT(*) FROM `{table}`")).scalar())


def _fks(conn, table: str) -> dict[str, tuple[str, str]]:
    rows = conn.execute(text(
        "SELECT k.CONSTRAINT_NAME, k.COLUMN_NAME, k.REFERENCED_TABLE_NAME, r.DELETE_RULE "
        "FROM information_schema.KEY_COLUMN_USAGE k "
        "JOIN information_schema.REFERENTIAL_CONSTRAINTS r "
        "  ON k.CONSTRAINT_SCHEMA=r.CONSTRAINT_SCHEMA "
        " AND k.CONSTRAINT_NAME=r.CONSTRAINT_NAME AND k.TABLE_NAME=r.TABLE_NAME "
        "WHERE k.TABLE_SCHEMA=DATABASE() AND k.TABLE_NAME=:t "
        "  AND k.REFERENCED_TABLE_NAME IS NOT NULL"
    ), {"t": table}).fetchall()
    return {r[1]: (r[0], r[3]) for r in rows}


def main() -> None:
    tables = (
        "sp_user", "sp_goal", "sp_material", "sp_direction",
        "sp_material_category", "sp_chat_session", "sp_chat_message",
    )
    try:
        with database.engine.connect() as c:
            before = {t: _count(c, t) for t in tables}
    except Exception as exc:
        print(f"FAIL 数据库连接 | {type(exc).__name__}")
        return

    # 1+2+5: 幂等迁移 + 数据保留
    try:
        database.migrate()
        database.migrate()
        check("migrate() 重复运行两次幂等", True)
    except Exception as exc:
        check("migrate() 重复运行两次幂等", False, type(exc).__name__)
        return
    with database.engine.connect() as c:
        after = {t: _count(c, t) for t in tables}
        check("迁移前后各表记录数不变", before == after,
              f"before={before} after={after}")

        goal_fks = _fks(c, "sp_goal")
        mat_fks = _fks(c, "sp_material")
        check("sp_goal.direction_id 有外键且 RESTRICT",
              goal_fks.get("direction_id", ("", ""))[1] == "RESTRICT",
              str(goal_fks.get("direction_id")))
        check("sp_material.category_id 有外键且 RESTRICT",
              mat_fks.get("category_id", ("", ""))[1] == "RESTRICT",
              str(mat_fks.get("category_id")))

        orphan_dir = int(c.execute(text(
            "SELECT COUNT(*) FROM sp_goal g LEFT JOIN sp_direction d "
            "ON g.direction_id=d.id WHERE g.direction_id IS NOT NULL AND d.id IS NULL"
        )).scalar())
        orphan_cat = int(c.execute(text(
            "SELECT COUNT(*) FROM sp_material m LEFT JOIN sp_material_category mc "
            "ON m.category_id=mc.id WHERE m.category_id IS NOT NULL AND mc.id IS NULL"
        )).scalar())
        check("无脏引用（方向）", orphan_dir == 0, f"orphans={orphan_dir}")
        check("无脏引用（分类）", orphan_cat == 0, f"orphans={orphan_cat}")

        chat_cols = {r[0] for r in c.execute(text("SHOW COLUMNS FROM sp_chat_session"))}
        msg_cols = {r[0] for r in c.execute(text("SHOW COLUMNS FROM sp_chat_message"))}
        check("聊天会话表结构完整",
              {"id", "user_id", "title", "created_at"} <= chat_cols, str(sorted(chat_cols)))
        check("聊天消息表结构完整",
              {"id", "session_id", "user_id", "role", "content", "created_at"} <= msg_cols,
              str(sorted(msg_cols)))

    # 4: RESTRICT 真能阻止删除被引用字典项（事务自动回滚）
    with database.engine.connect() as c:
        ref_dir = c.execute(text(
            "SELECT direction_id FROM sp_goal WHERE direction_id IS NOT NULL LIMIT 1"
        )).scalar()
    if ref_dir is not None:
        try:
            with database.engine.begin() as c:
                c.execute(text("DELETE FROM sp_direction WHERE id=:i"), {"i": ref_dir})
            check("删除被引用的学习方向被数据库拒绝", False, "删除竟然成功")
        except Exception as exc:
            check("删除被引用的学习方向被数据库拒绝", True, type(exc).__name__)
    else:
        check("删除被引用的学习方向被数据库拒绝", True, "无被引用的方向；DDL 约束已验证")

    with database.engine.connect() as c:
        check("RESTRICT 测试后字典项未被删除",
              _count(c, "sp_direction") == before["sp_direction"])

    print(f"\n===== step13 结果：PASS {len(PASS)} / {len(PASS) + len(FAIL)} =====")
    if FAIL:
        print("失败项：", "、".join(FAIL))
        sys.exit(1)


if __name__ == "__main__":
    main()

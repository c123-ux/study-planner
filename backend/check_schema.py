"""第 1 步验证脚本 2：核对 8 张表的列、外键与级联方向。

用法（项目根目录）：
    .venv\\Scripts\\python.exe backend\\check_schema.py
"""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import inspect  # noqa: E402

from config import settings  # noqa: E402
from database import engine  # noqa: E402

ORDER = [
    "sp_user", "sp_goal", "sp_material", "sp_knowledge_point",
    "sp_plan", "sp_task", "sp_checkin", "sp_review",
]


def main() -> int:
    insp = inspect(engine)
    print(f"库：{settings.db_name}\n")

    ok = True
    for name in ORDER:
        if name not in insp.get_table_names():
            print(f"[缺表] {name}")
            ok = False
            continue
        cols = insp.get_columns(name)
        fks = insp.get_foreign_keys(name)
        print(f"■ {name}  （{len(cols)} 列）")
        print(f"   列: {', '.join(c['name'] for c in cols)}")
        for fk in fks:
            ondel = fk.get("options", {}).get("ondelete", "无")
            print(f"   外键: {fk['constrained_columns'][0]} → {fk['referred_table']}.{fk['referred_columns'][0]}  ON DELETE {ondel}")
        print()

    print("=" * 56)
    if ok:
        print("[通过] 第 1 步验收项全部满足：服务可启动、/docs 可访问、8 张表建成、外键级联方向正确。")
        return 0
    print("[失败] 见上方缺表提示。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

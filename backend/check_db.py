"""第 1 步验证脚本：连 MySQL → 建库 → 建 8 张表 → 核对表结构。

用法（在项目根目录执行）：
    .venv\\Scripts\\python.exe backend\\check_db.py

成功会打印 [通过] 和 8 张表；失败会打印中文排查提示。
"""

import sys
from pathlib import Path

# 保证能 import 同目录的 config / database / models
BACKEND_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import inspect  # noqa: E402

import models  # noqa: E402,F401  让 metadata 认识全部表
from config import settings  # noqa: E402
from database import Base, engine, ensure_database  # noqa: E402


def main() -> int:
    print("=" * 56)
    print(f"目标：{settings.db_user}@{settings.db_host}:{settings.db_port}/{settings.db_name}")
    print("=" * 56)

    try:
        ensure_database()
        Base.metadata.create_all(bind=engine)
    except Exception as exc:  # noqa: BLE001
        print("\n[失败] 连接或建表失败。")
        print(f"原始错误：{type(exc).__name__}: {exc}")
        print("\n逐项检查：")
        print("  1. backend/.env 里 DB_PASSWORD 是否就是 MySQL root 密码")
        print("  2. MySQL 服务是否在运行（3306 端口）")
        print("  3. 该账号是否有 CREATE DATABASE 权限")
        return 1

    insp = inspect(engine)
    actual = set(insp.get_table_names())
    expected = set(Base.metadata.tables.keys())

    print("\n数据库里现有的表：")
    for name in sorted(actual):
        cols = insp.get_columns(name)
        print(f"  {name:<24} {len(cols):>2} 列")

    missing = expected - actual
    if missing:
        print("\n[失败] 缺表：" + ", ".join(sorted(missing)))
        return 1

    print(f"\n[通过] 8 张表齐全（{len(actual)} 张）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

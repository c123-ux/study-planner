"""建/更新一个管理员账号。

注册接口只会产出 role=user，管理员必须走这个脚本手动开。
密码从环境变量或命令行参数读，绝不写死在文件里。

用法（backend 目录下）：
    set ADMIN_USERNAME=admin
    set ADMIN_PASSWORD=你自己的强密码
    ..\\.venv\\Scripts\\python.exe create_admin.py

也可以直接传参：
    ..\\.venv\\Scripts\\python.exe create_admin.py admin 你的密码
"""

import sys

from sqlalchemy import select

import models
from database import Base, SessionLocal, engine
from security import hash_password


def main() -> int:
    Base.metadata.create_all(bind=engine)

    if len(sys.argv) >= 3:
        username, password = sys.argv[1], sys.argv[2]
    else:
        import os

        username = os.environ.get("ADMIN_USERNAME", "admin")
        password = os.environ.get("ADMIN_PASSWORD", "")

    if not password:
        print("缺少管理员密码。先设环境变量 ADMIN_PASSWORD，或把密码作为第 2 个参数传进来。")
        return 1
    if len(password) < 6:
        print("管理员密码至少 6 位。")
        return 1

    with SessionLocal() as db:
        user = db.scalar(select(models.User).where(models.User.username == username))
        if user is None:
            user = models.User(username=username, password_hash=hash_password(password), role="admin")
            db.add(user)
            db.commit()
            db.refresh(user)
            print(f"[完成] 已创建管理员 id={user.id} username={user.username} role={user.role}")
        else:
            user.password_hash = hash_password(password)
            user.role = "admin"
            db.commit()
            print(f"[完成] 已把已有账号提升为管理员并重置密码 id={user.id} username={user.username}")

        print("提示：库里存的是 bcrypt 哈希，形如 " + user.password_hash[:7] + "...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

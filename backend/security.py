"""密码哈希与 JWT。

- 密码只存 bcrypt 哈希（$2b$ 开头），代码里绝不出现明文。
- JWT 密钥、有效期全部来自环境变量（start-backend.bat 里设置），不写死。
"""

import datetime as dt

import bcrypt
import jwt

from config import settings

# bcrypt 只吃前 72 字节，超出的部分会被静默丢弃，所以这里直接拦掉
MAX_PASSWORD_BYTES = 72


def hash_password(plain: str) -> str:
    """明文 → bcrypt 哈希。"""
    if not plain:
        raise ValueError("密码不能为空")
    return bcrypt.hashpw(plain.encode("utf-8")[:MAX_PASSWORD_BYTES], bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    """校验密码。哈希格式不对时返回 False，不抛异常。"""
    if not plain or not hashed:
        return False
    try:
        return bcrypt.checkpw(plain.encode("utf-8")[:MAX_PASSWORD_BYTES], hashed.encode())
    except ValueError:
        return False


def create_token(user_id: int, username: str, role: str) -> str:
    """签发 JWT。payload 只放身份三件套，不放任何敏感数据。"""
    now = dt.datetime.now(dt.timezone.utc)
    payload = {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "iat": now,
        "exp": now + dt.timedelta(minutes=settings.jwt_expire_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict:
    """解析 JWT。过期/签名不对都会抛 jwt.PyJWTError，由调用方转 401。"""
    return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])

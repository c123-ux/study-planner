"""依赖注入：从 JWT 里拿当前用户。

越权防护的唯一真源：接口层永远拿这里的 user，绝不拿请求体/查询参数里的 userId。
"""

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

import models
from database import get_db
from security import decode_token

# auto_error=False：自己控制报错文案，不然 FastAPI 只回一句 "Not authenticated"
bearer = HTTPBearer(auto_error=False, description="登录接口返回的 access_token")

CRED_ERR = status.HTTP_401_UNAUTHORIZED


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=CRED_ERR,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> models.User:
    """解析 Token → 查库 → 返回当前登录用户。任何一步不过就 401。"""
    if creds is None or not creds.credentials:
        raise _unauthorized("未登录：请在 Authorization 头带 Bearer <token>")

    try:
        payload = decode_token(creds.credentials)
    except jwt.ExpiredSignatureError:
        raise _unauthorized("登录已过期，请重新登录")
    except jwt.PyJWTError:
        raise _unauthorized("Token 无效")

    # sub 存的是字符串形式的用户 id
    raw_sub = payload.get("sub")
    try:
        user_id = int(raw_sub)
    except (TypeError, ValueError):
        raise _unauthorized("Token 内容异常")

    user = db.get(models.User, user_id)
    if user is None:
        # 账号已被删除，Token 再怎么有效也没用
        raise _unauthorized("账号不存在或已被删除")
    if not getattr(user, "is_active", True):
        raise _unauthorized("账号已被停用，请联系管理员")

    return user


def require_admin(user: models.User = Depends(get_current_user)) -> models.User:
    """只允许管理员通过的接口用这个。

    普通用户访问管理接口一律 404 —— 不暴露接口是否存在，和 own_user_ids 一致。
    """
    if user.role != "admin":
        # 仍用 404（不暴露接口存在性），但把原因说清楚，避免用户只看到「页面不存在」
        raise HTTPException(
            status_code=404,
            detail="页面不存在：这是管理员接口，普通用户无需使用。"
            "你自己的模型配置在「AI模型配置」页照常新增、编辑、测试和启用。",
        )
    return user


def require_student(user: models.User = Depends(get_current_user)) -> models.User:
    """学习功能（目标/资料/AI/打卡/个人模型配置等）只给普通用户用。

    管理员账号只负责管理后台，访问学习接口一律 403。
    """
    if user.role == "admin":
        raise HTTPException(
            status_code=403,
            detail="管理员账号仅用于管理后台，学习功能与个人模型配置请使用普通用户账号。",
        )
    return user


def own_user_ids(db: Session, user: models.User, scope: str = "mine") -> list[int] | None:
    """返回本次查询要限定的 user_id 列表。

    - 普通用户：永远只有他自己，传什么都改不了（后端说了算）。
    - 管理员：scope="all" 返回 None（不限定，看全部）；否则只看自己。
    """
    if user.role != "admin":
        return [user.id]
    return None if scope == "all" else [user.id]

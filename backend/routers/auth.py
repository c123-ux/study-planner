"""注册 / 登录 / 当前用户。"""

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

import models
from database import get_db
from deps import get_current_user
from guard import guard
from schemas import LoginIn, RegisterIn, TokenOut, UserOut
from security import create_token, hash_password, verify_password

logger = logging.getLogger("study-planner.auth")

router = APIRouter(prefix="/api/auth", tags=["1-用户认证"])

# 用户不存在时也拿它跑一次 bcrypt：哈希格式合法，但没有任何真实账号用它，
# 只用来让「用户名不存在」和「密码错误」耗时接近。
_DUMMY_HASH = hash_password("timing-equalizer-not-a-real-password")


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    summary="注册新用户",
)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    """自助注册只允许创建普通用户；管理员账号唯一且永远不可注册。"""
    exists = db.scalar(select(models.User).where(models.User.username == body.username))
    if exists is not None:
        raise HTTPException(status_code=409, detail="这个用户名已经被注册了")

    user = models.User(
        username=body.username,
        # 落库的只有哈希，明文密码哪都不留
        password_hash=hash_password(body.password),
        role="user",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    # 日志只记 id 和用户名，绝不记密码
    logger.info("新用户注册 id=%s username=%s", user.id, user.username)
    return user


@router.post("/login", response_model=TokenOut, summary="登录，拿 JWT")
def login(body: LoginIn, db: Session = Depends(get_db)):
    """校验密码 → 签发 JWT。账号和密码错都回同一句话，免得被人猜哪些用户名存在。"""
    # 同一用户名 15 分钟内失败 10 次就短暂锁定：抵御在线爆破，不影响正常用户
    lock_key = f"login:{body.username}"
    if guard.is_locked(lock_key):
        raise HTTPException(
            status_code=429,
            detail="尝试次数过多，请 15 分钟后再试",
            headers={"Retry-After": "900"},
        )
    user = db.scalar(select(models.User).where(models.User.username == body.username))

    # 用户不存在也要真的跑一次 bcrypt 校验，让两种失败耗时接近（防按响应时间猜用户名）。
    # 注意不能写成 `user is None or not verify_password(...)`：那样会短路，用户不存在时根本不跑哈希。
    if user is None:
        verify_password(body.password, _DUMMY_HASH)
        guard.record_failure(lock_key)
        logger.info("登录失败 username=%s", body.username)
        raise HTTPException(status_code=401, detail="用户名或密码不正确")
    if not verify_password(body.password, user.password_hash):
        guard.record_failure(lock_key)
        logger.info("登录失败 username=%s", body.username)
        raise HTTPException(status_code=401, detail="用户名或密码不正确")
    if not getattr(user, "is_active", True):
        raise HTTPException(status_code=401, detail="账号已被停用，请联系管理员")

    guard.clear_failures(lock_key)
    token = create_token(user.id, user.username, user.role)
    logger.info("登录成功 id=%s role=%s", user.id, user.role)
    return TokenOut(access_token=token, user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut, summary="当前登录用户")
def me(user: models.User = Depends(get_current_user)):
    """身份完全由 Token 决定，不接受任何前端传的 userId。"""
    return user

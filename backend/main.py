"""FastAPI 入口。

启动流程：
1. ensure_database()            —— 目标库不存在就先建
2. Base.metadata.create_all()   —— 建 8 张表（已存在则跳过，不破坏数据）
3. 挂载路由（第 2 步起逐步追加）

本地启动：
    cd backend
    ..\\.venv\\Scripts\\python.exe -m uvicorn main:app --reload --port 8000

接口文档：http://127.0.0.1:8000/docs
"""

import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

import keyvault
import models  # noqa: F401  必须导入：让 Base.metadata 认识全部 8 张表
from config import settings
from database import Base, engine, ensure_database, migrate
from routers import (
    admin,
    admin_builtin,
    admin_local,
    admin_logs,
    admin_models,
    auth,
    builtin,
    chat,
    checkins,
    dicts,
    goals,
    knowledge,
    learn,
    materials,
    plans,
    reviews,
    stats,
    study_timer,
    sync,
    tasks,
    user_models,
)

def _resource_root() -> Path:
    """源码运行时 = 项目根；打包后 = _MEIPASS（资源都摊平在这里）。"""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parent.parent


_RESOURCE_ROOT = _resource_root()
SWAGGER_DIR = _RESOURCE_ROOT / "backend" / "static" / "swagger"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
)
logger = logging.getLogger("study-planner")

# 启动时如果还在用这些值，说明没配密钥：大声警告（不阻断，本地演示仍能跑）
_WEAK_JWT_SECRETS = {"", "dev-only-change-me", "__FILL_ME__"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用启动时建库建表；失败直接抛，不带着坏连接继续跑。"""
    # 先定下 Key 的存储方式（迁移和之后的保存都看它），再连库
    keyvault.set_dev_plaintext(settings.keystore_dev_plaintext)
    mode = keyvault.keystore_mode()
    if mode["encrypted"]:
        logger.info("密钥保护：%s", mode["label"])
    else:
        logger.warning(
            "本地密钥未加密：开发模式已开启（KEYSTORE_DEV_PLAINTEXT=1），"
            "API Key 会以明文存入数据库，仅限本机调试使用"
        )
    try:
        ensure_database()
        Base.metadata.create_all(bind=engine)
        migrate()
        logger.info(
            "数据库就绪 → %s@%s:%s/%s（%d 张表）",
            settings.db_user,
            settings.db_host,
            settings.db_port,
            settings.db_name,
            len(Base.metadata.tables),
        )
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "数据库初始化失败：%s\n"
            "排查顺序：1) backend/.env 的 DB_PASSWORD 是否填对；"
            "2) MySQL 服务是否在 %s:%s 监听；3) 账号是否有建库权限。",
            exc,
            settings.db_host,
            settings.db_port,
        )
        raise
    if settings.jwt_secret in _WEAK_JWT_SECRETS:
        if getattr(sys, "frozen", False):
            # 打包版绝不允许带着公开的默认密钥启动：那等于任何人可伪造管理员 Token
            raise RuntimeError(
                "JWT_SECRET 仍是默认/占位值，已拒绝启动。"
                "请删除 exe 旁边的 study-planner.local.json 让程序重新生成，"
                "或在环境变量里设置一个随机长密钥。"
            )
        logger.warning(
            "JWT_SECRET 仍是默认/占位值：任何人都能伪造登录 Token。"
            "请在 backend/.env 里设一个随机长密钥（桌面版会自动生成）。"
        )
    yield


app = FastAPI(
    title="知页 StudyLeaf API",
    description="定目标 → 传资料 → AI 提知识点 → AI 生成计划 → 每日打卡 → AI 复盘",
    version="0.1.0",
    lifespan=lifespan,
    # 关掉内置 /docs：它从 jsdelivr 拉 CDN，本机被墙会白屏。改用下面的本地版。
    docs_url=None,
    redoc_url=None,
)

# 桌面版前端由本进程同源托管，根本不需要跨域；开发期只有 Vite(5173) 是合法来源。
# 不再 "*" + credentials 全放行。
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health", tags=["系统"], summary="健康检查")
def health():
    """浏览器打开 /docs 里点 Try it out，返回 ok 就说明服务活着。"""
    return {"status": "ok", "app": "study-planner", "version": "0.1.0"}


# ---------- 业务路由（按开发步骤逐步追加） ----------
# 角色分流（课程94 定稿）：
# - 管理员 = 纯管理后台，只走 /api/admin/**（及登录、公共字典）；
# - 普通用户 = 学习主线 + 个人模型配置 + 自己的 AI 日志，走 /api/admin/ai-logs（后端按 Token 限本人）。
from fastapi import Depends
from deps import require_student

_STUDENT_ONLY = [Depends(require_student)]

app.include_router(auth.router)
# 学习主线：仅普通用户可用；管理员访问一律 403
app.include_router(goals.router, dependencies=_STUDENT_ONLY)
app.include_router(materials.router, dependencies=_STUDENT_ONLY)
app.include_router(builtin.router, dependencies=_STUDENT_ONLY)
app.include_router(knowledge.router, dependencies=_STUDENT_ONLY)
app.include_router(learn.router, dependencies=_STUDENT_ONLY)
app.include_router(plans.router, dependencies=_STUDENT_ONLY)
app.include_router(tasks.router, dependencies=_STUDENT_ONLY)
app.include_router(checkins.router, dependencies=_STUDENT_ONLY)
app.include_router(stats.router, dependencies=_STUDENT_ONLY)
app.include_router(study_timer.router, dependencies=_STUDENT_ONLY)
app.include_router(reviews.router, dependencies=_STUDENT_ONLY)
app.include_router(chat.router, dependencies=_STUDENT_ONLY)
app.include_router(user_models.router, dependencies=_STUDENT_ONLY)
# 管理端：仅管理员（require_admin 在各自路由里）
app.include_router(admin.router)
app.include_router(admin_builtin.router)
# 系统级模型配置归管理员配置；管理员不再保留「AI 模型配置」功能，这里对管理员一并关闭
app.include_router(admin_models.router, dependencies=_STUDENT_ONLY)
app.include_router(admin_logs.router)  # 普通用户看自己的，管理员看全部
app.include_router(admin_local.router, dependencies=_STUDENT_ONLY)
app.include_router(sync.router)
app.include_router(dicts.router)


# ---------- 本地版接口文档（离线可用，不依赖任何 CDN） ----------
app.mount("/static", StaticFiles(directory=str(SWAGGER_DIR)), name="swagger_static")

_DOCS_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>知页 StudyLeaf API - 接口文档</title>
  <link rel="stylesheet" href="/static/swagger-ui.css">
  <style>body{margin:0;background:#fafafa} .topbar{display:none}</style>
</head>
<body>
  <div id="swagger-ui"></div>
  <script src="/static/swagger-ui-bundle.js"></script>
  <script src="/static/swagger-ui-standalone-preset.js"></script>
  <script>
    window.ui = SwaggerUIBundle({
      url: '/openapi.json',
      dom_id: '#swagger-ui',
      deepLinking: true,
      presets: [SwaggerUIBundle.presets.apis, SwaggerUIStandalonePreset],
      layout: 'BaseLayout'
    });
  </script>
</body>
</html>"""


@app.get("/docs", include_in_schema=False)
def local_docs():
    """用项目里自带的 Swagger 文件渲染，断网也能看。"""
    if not (SWAGGER_DIR / "swagger-ui-bundle.js").exists():
        return HTMLResponse(
            "<h3>接口文档资源缺失</h3>"
            "<p>请在 backend/static/swagger 下补齐 swagger-ui.css / "
            "swagger-ui-bundle.js / swagger-ui-standalone-preset.js。</p>"
        )
    return HTMLResponse(_DOCS_HTML)

# ---------- 前端静态文件（打包成 exe 后由同一个进程提供） ----------
FRONTEND_DIST = _RESOURCE_ROOT / "frontend" / "dist"

if FRONTEND_DIST.is_dir():
    # 必须放在所有 API 路由注册之后，否则会把 /api 抢走
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
    logger.info("前端静态文件已挂载：%s", FRONTEND_DIST)
else:
    logger.info("未找到前端构建产物（%s），当前只提供 API", FRONTEND_DIST)

# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置。

    pyinstaller study-planner.spec --noconfirm

产物：dist/AI学习计划助手.exe（单文件，双击即用）
品牌：知页 StudyLeaf；图标 branding/zhijie.ico；版本资源 branding/version_info.txt
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve()

datas = [
    (str(ROOT / "backend" / "static"), "backend/static"),
    (str(ROOT / "frontend" / "dist"), "frontend/dist"),
]

hiddenimports = [
    # 后端包：靠 pathex 静态分析，这里再点名一次防漏
    "main", "config", "database", "models", "schemas", "security", "deps",
    "ai_client", "parsers",
    "routers", "routers.auth", "routers.goals", "routers.materials",
    "routers.knowledge", "routers.plans", "routers.tasks", "routers.checkins",
    "routers.stats", "routers.reviews", "routers.admin", "routers.dicts", "routers.chat", "routers.user_models",
    "routers.builtin", "routers.admin_builtin", "routers.admin_models", "routers.admin_logs", "routers.admin_local",
    "routers.sync",
    # uvicorn 的动态导入
    "uvicorn.logging", "uvicorn.loops", "uvicorn.loops.auto",
    "uvicorn.loops.asyncio", "uvicorn.protocols", "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto", "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets", "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan", "uvicorn.lifespan.on", "uvicorn.lifespan.off",
    # 数据库与解析
    "sqlalchemy.dialects.mysql", "sqlalchemy.dialects.mysql.pymysql",
    "pymysql", "bcrypt", "jwt", "fitz", "docx", "httpx", "httpcore", "h11",
    "anyio", "anyio._backends._asyncio",
    # pywebview 的 Windows 后端
    "webview", "webview.platforms.edgechromium", "clr_loader",
]
hiddenimports += collect_submodules("uvicorn")

a = Analysis(
    ["desktop.py"],
    pathex=[str(ROOT / "backend")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "pandas", "IPython", "notebook", "pytest"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="AI学习计划助手",
    icon=str(ROOT / "branding" / "zhijie.ico"),
    version=str(ROOT / "branding" / "version_info.txt"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

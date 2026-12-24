"""全局配置。

所有可变参数集中在 .env，本文件不写死任何密码。
改配置只改 backend/.env，不要改这里。
"""

import sys
from pathlib import Path
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent      # backend/
PROJECT_DIR = BACKEND_DIR.parent                   # study-planner/


def _default_upload_dir() -> Path:
    """打包成 exe 后，_MEIPASS 是临时目录，重启就没了。

    所以上传目录必须落在 exe 旁边，否则用户传的资料下次打开就消失。
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "uploads"
    return BACKEND_DIR / "uploads"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---------- MySQL ----------
    db_host: str = "127.0.0.1"
    db_port: int = 3306
    db_user: str = "root"
    db_password: str = "__FILL_ME__"
    db_name: str = "study_planner"

    # ---------- JWT ----------
    jwt_secret: str = "dev-only-change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24 * 7

    # ---------- CORS ----------
    # 开发期默认放行本机 Vite；部署网页版时用逗号追加自己的域名，例如
    #   CORS_ORIGINS=https://study.example.com
    # 桌面版同源，不需要任何来源。
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    # ---------- DeepSeek（OpenAI 兼容接口）----------
    deepseek_api_key: str = "__FILL_ME__"
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"

    # ---------- 文件 ----------
    upload_dir: Path = _default_upload_dir()

    # ---------- AI 调用日志 ----------
    # 默认只存元数据 + 脱敏短摘要；本机排障需要完整提示词/返回时才打开全文。
    ai_log_full_text: bool = False
    # 保留天数：启动后每次调用 AI 时按小时节流清理一次；0 = 永久保留。
    ai_log_retention_days: int = 90

    # ---------- API Key 存储 ----------
    # 默认关闭：Key 一律用 Windows DPAPI 加密入库，加密失败就拒绝保存。
    # 只有非 Windows 开发环境调试时才显式打开（KEYSTORE_DEV_PLAINTEXT=1），
    # 打开后启动日志与界面都会标明「本地密钥未加密」。正式运行绝不要打开。
    keystore_dev_plaintext: bool = False

    @property
    def database_url(self) -> str:
        """SQLAlchemy 连接串；密码做 URL 转义，防止特殊字符把连接串打断。"""
        pwd = quote_plus(self.db_password)
        return (
            f"mysql+pymysql://{self.db_user}:{pwd}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}?charset=utf8mb4"
        )


settings = Settings()

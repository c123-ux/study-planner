"""课程94管理模块种子数据。

幂等：已有的编码/名称不重复插入。启动时可选调用，也可手动跑一次。

用法：
    cd backend
    ..\\.venv\\Scripts\\python.exe seed_admin.py
"""

import logging

from sqlalchemy import select

import models
from database import SessionLocal, engine, ensure_database, migrate
from schema_seed import (
    DIRECTIONS,
    MATERIAL_CATEGORIES,
    MODELS,
    PROMPTS,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")
logger = logging.getLogger("study-planner.seed")


def seed() -> None:
    ensure_database()
    models.Base.metadata.create_all(bind=engine)
    migrate()

    db = SessionLocal()
    try:
        counts = {}

        n = 0
        for item in DIRECTIONS:
            if db.scalar(select(models.Direction).where(models.Direction.code == item["code"])):
                continue
            db.add(models.Direction(**item))
            n += 1
        counts["direction"] = n

        n = 0
        for item in MATERIAL_CATEGORIES:
            if db.scalar(select(models.MaterialCategory).where(models.MaterialCategory.name == item["name"])):
                continue
            db.add(models.MaterialCategory(**item))
            n += 1
        counts["material_category"] = n

        n = 0
        for item in MODELS:
            if db.scalar(select(models.AIModelConfig).where(models.AIModelConfig.name == item["name"])):
                continue
            db.add(models.AIModelConfig(**item))
            n += 1
        counts["ai_model_config"] = n

        n = 0
        for item in PROMPTS:
            if db.scalar(select(models.PromptTemplate).where(models.PromptTemplate.code == item["code"])):
                continue
            db.add(models.PromptTemplate(**item))
            n += 1
        counts["prompt_template"] = n

        db.commit()
        logger.info("种子数据完成：%s", counts)
    finally:
        db.close()


if __name__ == "__main__":
    seed()

# -*- coding: utf-8 -*-
"""把库里的 Prompt 模板刷新到 schema_seed 的最新版本（幂等，可重复跑）。"""
from database import SessionLocal
import models
from schema_seed import PROMPTS


def main() -> None:
    db = SessionLocal()
    try:
        for p in PROMPTS:
            row = db.query(models.PromptTemplate).filter_by(code=p["code"]).one_or_none()
            if row is None:
                db.add(models.PromptTemplate(**p))
                print(f"[refresh] 新增模板 {p['code']}")
            else:
                row.content = p["content"]
                row.name = p["name"]
                row.variables = p.get("variables")
                row.remark = p.get("remark")
                print(f"[refresh] 更新模板 {p['code']}（{len(p['content'])} 字）")
        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    main()

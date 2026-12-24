"""资料上传与解析。

安全要点：
- 落盘名由后端生成（uuid + 白名单扩展名），绝不拿用户传的文件名拼路径，
  彻底断掉 ../../ 这种穿越。
- 原始文件名只存进数据库 filename 字段，且先取 basename。
- 大小限制 20MB，边读边计数，超了立刻中断。
"""

import logging
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

import models
from config import settings
from database import get_db
from deps import get_current_user, own_user_ids
from parsers import MAX_FILE_BYTES, ParseError, detect_type, parse_file
from schemas import MaterialDetailOut, MaterialOut

logger = logging.getLogger("study-planner.material")

router = APIRouter(prefix="/api/materials", tags=["3-资料"])

CHUNK = 1024 * 1024  # 1MB 一片，边读边判大小


def _safe_basename(name: str) -> str:
    """只留最后一段，去掉任何目录成分。Windows 的反斜杠也要处理。"""
    raw = (name or "").replace("\\", "/").split("/")[-1].strip()
    # 去掉控制字符，防止文件名里塞换行搞乱日志
    raw = "".join(ch for ch in raw if ch.isprintable())
    return raw[:255] or "unnamed"


def _safe_unlink(path: Path, retries: int = 3) -> bool:
    """删文件，删不掉也不抛。

    Windows 上解析库可能还短暂持有句柄（WinError 32），
    这里重试几次；实在不行就记日志留给人清理，绝不能让它把 4xx 变成 500。
    """
    for i in range(retries):
        try:
            path.unlink(missing_ok=True)
            return True
        except OSError as exc:
            if i == retries - 1:
                logger.warning("临时文件删不掉（不影响业务）：%s / %s", path, exc)
                return False
            time.sleep(0.15)
    return False


def _ensure_goal(db: Session, goal_id: int, user: models.User) -> models.Goal:
    goal = db.get(models.Goal, goal_id)
    if goal is None:
        raise HTTPException(status_code=404, detail="目标不存在")
    allowed = own_user_ids(db, user)
    if allowed is not None and goal.user_id not in allowed:
        raise HTTPException(status_code=404, detail="目标不存在")
    return goal


def _validate_category(db: Session, category_id: int | None) -> None:
    """服务端校验资料分类：提交的值必须存在且 enabled。None 表示不指定（兼容旧数据）。"""
    if category_id is None:
        return
    category = db.get(models.MaterialCategory, category_id)
    if category is None or category.status != "enabled":
        raise HTTPException(status_code=422, detail="资料分类不存在或已停用，请重新选择")


@router.post("/upload", response_model=MaterialDetailOut, status_code=201, summary="上传资料并解析")
def upload_material(
    goal_id: int = Form(..., description="所属目标 id"),
    file: UploadFile = File(..., description="PDF / DOCX / TXT / MD，单文件不超过 20MB"),
    category_id: int | None = Form(None, description="资料分类 id（可选，须启用）"),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    """上传 → 存盘 → 解析 → 落库。解析失败会删掉半成品文件，不留垃圾。"""
    goal = _ensure_goal(db, goal_id, user)
    _validate_category(db, category_id)

    original_name = _safe_basename(file.filename or "")
    if not original_name:
        raise HTTPException(status_code=400, detail="文件名无效")

    try:
        file_type = detect_type(original_name)
    except ParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    upload_dir = Path(settings.upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)

    # 落盘名完全由后端决定：uuid + 校验过的扩展名
    ext = Path(original_name).suffix.lower()
    stored_name = f"{uuid.uuid4().hex}{ext}"
    dest = upload_dir / stored_name

    size = 0
    try:
        with dest.open("wb") as out:
            while True:
                chunk = file.file.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_FILE_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"文件超过 {MAX_FILE_BYTES // 1024 // 1024}MB 上限",
                    )
                out.write(chunk)
    except HTTPException:
        _safe_unlink(dest)
        raise
    except OSError as exc:
        _safe_unlink(dest)
        logger.error("写盘失败：%s", exc)
        raise HTTPException(status_code=500, detail="保存文件失败，请检查磁盘空间")
    finally:
        file.file.close()

    if size == 0:
        _safe_unlink(dest)
        raise HTTPException(status_code=400, detail="文件是空的")

    # 解析。失败要删文件 + 返回明确原因，不建半条记录
    try:
        text = parse_file(dest, file_type)
    except ParseError as exc:
        _safe_unlink(dest)
        logger.info("解析失败 %s：%s", original_name, exc)
        raise HTTPException(status_code=422, detail=f"解析失败：{exc}")
    except Exception as exc:  # noqa: BLE001
        _safe_unlink(dest)
        logger.exception("解析时出现未预期错误 %s", original_name)
        raise HTTPException(status_code=422, detail=f"解析失败：{type(exc).__name__}")

    material = models.Material(
        user_id=user.id,
        goal_id=goal.id,
        category_id=category_id,
        filename=original_name,
        file_type=file_type,
        file_path=str(dest),
        content_text=text,
        parsed=True,
    )
    db.add(material)
    db.commit()
    db.refresh(material)

    logger.info("资料入库 id=%s type=%s 字数=%d", material.id, file_type, len(text))
    return _detail(material, db)


@router.get("", response_model=list[MaterialOut], summary="资料列表")
def list_materials(
    goal_id: int | None = Query(default=None, description="按目标过滤"),
    scope: str = Query(default="mine", description="仅管理员可用 all"),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    allowed = own_user_ids(db, user, scope)
    stmt = select(models.Material).order_by(models.Material.id.desc())
    if allowed is not None:
        stmt = stmt.where(models.Material.user_id.in_(allowed))
    if goal_id is not None:
        stmt = stmt.where(models.Material.goal_id == goal_id)
    return [_brief(m, db) for m in db.scalars(stmt).all()]


@router.get("/{material_id}", response_model=MaterialDetailOut, summary="资料详情（含正文）")
def get_material(
    material_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    m = db.get(models.Material, material_id)
    if m is None:
        raise HTTPException(status_code=404, detail="资料不存在")
    allowed = own_user_ids(db, user)
    if allowed is not None and m.user_id not in allowed:
        raise HTTPException(status_code=404, detail="资料不存在")
    return _detail(m, db)


@router.delete("/{material_id}", summary="删除资料")
def delete_material(
    material_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    m = db.get(models.Material, material_id)
    if m is None:
        raise HTTPException(status_code=404, detail="资料不存在")
    allowed = own_user_ids(db, user)
    if allowed is not None and m.user_id not in allowed:
        raise HTTPException(status_code=404, detail="资料不存在")

    # 先删磁盘文件，再删记录；文件删不掉也继续（记录更重要）
    try:
        _safe_unlink(Path(m.file_path))
    except OSError as exc:
        logger.warning("删文件失败 %s：%s", m.file_path, exc)

    db.delete(m)
    db.commit()
    return {"deleted": True, "material_id": material_id}


def _brief(m: models.Material, db: Session | None = None) -> MaterialOut:
    category_name = None
    if m.category_id is not None and db is not None:
        category = db.get(models.MaterialCategory, m.category_id)
        category_name = category.name if category else None
    return MaterialOut(
        id=m.id,
        user_id=m.user_id,
        goal_id=m.goal_id,
        filename=m.filename,
        file_type=m.file_type,
        parsed=m.parsed,
        category_id=m.category_id,
        category_name=category_name,
        created_at=m.created_at,
        text_length=len(m.content_text or ""),
    )


def _detail(m: models.Material, db: Session | None = None) -> MaterialDetailOut:
    return MaterialDetailOut(
        **_brief(m, db).model_dump(),
        content_text=m.content_text,
    )

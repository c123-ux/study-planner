"""系统内置资料——管理员端（上传 / 编辑 / 删除 / 查看）。

- 只有管理员能增删改；所有接口 require_admin。
- 普通用户端只读关联接口在 routers/builtin.py（/api/builtin-materials）。
- 文件落在 upload_dir/builtin/ 下，落盘名由后端生成（uuid+白名单扩展名）。
"""

import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import models
from config import settings
from database import get_db
from deps import require_admin
from parsers import MAX_FILE_BYTES, ParseError, detect_type, parse_file
from routers.materials import CHUNK, _safe_basename, _safe_unlink, _validate_category
from schemas import (
    BuiltinMaterialDetailOut,
    BuiltinMaterialOut,
    BuiltinMaterialUpdateIn,
)

logger = logging.getLogger("study-planner.builtin")

router = APIRouter(
    prefix="/api/admin/builtin-materials",
    tags=["9-管理配置"],
    dependencies=[Depends(require_admin)],
)


def _builtin_dir() -> Path:
    d = Path(settings.upload_dir) / "builtin"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _get_or_404(db: Session, bid: int) -> models.BuiltinMaterial:
    row = db.get(models.BuiltinMaterial, bid)
    if row is None:
        raise HTTPException(status_code=404, detail="系统内置资料不存在")
    return row


def _category_name(db: Session, category_id: int | None) -> str | None:
    if category_id is None:
        return None
    cat = db.get(models.MaterialCategory, category_id)
    return cat.name if cat else None


def _out(row: models.BuiltinMaterial, db: Session) -> BuiltinMaterialOut:
    linked_count = (
        db.scalar(
            select(func.count(models.GoalBuiltinMaterial.id)).where(
                models.GoalBuiltinMaterial.builtin_material_id == row.id
            )
        )
        or 0
    )
    return BuiltinMaterialOut(
        id=row.id,
        title=row.title,
        description=row.description,
        filename=row.filename,
        file_type=row.file_type,
        parsed=row.parsed,
        category_id=row.category_id,
        category_name=_category_name(db, row.category_id),
        created_at=row.created_at,
        updated_at=row.updated_at,
        text_length=len(row.content_text or ""),
        linked_count=linked_count,
    )


def _detail(row: models.BuiltinMaterial, db: Session) -> BuiltinMaterialDetailOut:
    return BuiltinMaterialDetailOut(**_out(row, db).model_dump(), content_text=row.content_text)


@router.get("", response_model=list[BuiltinMaterialOut], summary="系统内置资料列表（管理员）")
def list_builtin(
    keyword: str | None = Query(default=None, description="按标题/文件名搜索"),
    db: Session = Depends(get_db),
):
    # 只取列表字段，正文字段交给 SQL char_length 统计，避免把几十 MB 正文全部读入内存；
    # 分类名与关联数各批量查一次，消除逐行 N+1 查询。
    M = models.BuiltinMaterial
    stmt = select(
        M.id, M.title, M.description, M.filename, M.file_type, M.parsed,
        M.category_id, M.created_at, M.updated_at,
        func.char_length(M.content_text).label("text_length"),
    ).order_by(M.id.desc())
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        stmt = stmt.where(M.title.like(kw) | M.filename.like(kw))
    rows = db.execute(stmt).all()
    ids = [r.id for r in rows]
    link_map: dict[int, int] = {}
    cat_map: dict[int, str] = {}
    if ids:
        for bid, cnt in db.execute(
            select(models.GoalBuiltinMaterial.builtin_material_id, func.count(models.GoalBuiltinMaterial.id))
            .where(models.GoalBuiltinMaterial.builtin_material_id.in_(ids))
            .group_by(models.GoalBuiltinMaterial.builtin_material_id)
        ).all():
            link_map[bid] = cnt
        for cid, name in db.execute(
            select(models.MaterialCategory.id, models.MaterialCategory.name)
        ).all():
            cat_map[cid] = name
    return [
        BuiltinMaterialOut(
            id=r.id, title=r.title, description=r.description, filename=r.filename,
            file_type=r.file_type, parsed=r.parsed, category_id=r.category_id,
            category_name=cat_map.get(r.category_id), created_at=r.created_at,
            updated_at=r.updated_at, text_length=r.text_length or 0,
            linked_count=link_map.get(r.id, 0),
        )
        for r in rows
    ]


@router.get("/{bid}", response_model=BuiltinMaterialDetailOut, summary="系统内置资料详情（含正文）")
def get_builtin(bid: int, db: Session = Depends(get_db)):
    return _detail(_get_or_404(db, bid), db)


@router.post("/upload", response_model=BuiltinMaterialDetailOut, status_code=201, summary="上传系统内置资料并解析")
def upload_builtin(
    file: UploadFile = File(..., description="PDF / DOCX / TXT / MD，单文件不超过 20MB"),
    title: str | None = Form(default=None, description="展示标题，不填用文件名"),
    description: str | None = Form(default=None, description="资料说明"),
    category_id: int | None = Form(default=None, description="资料分类 id（可选，须启用）"),
    db: Session = Depends(get_db),
    admin: models.User = Depends(require_admin),
):
    _validate_category(db, category_id)

    original_name = _safe_basename(file.filename or "")
    if not original_name:
        raise HTTPException(status_code=400, detail="文件名无效")
    try:
        file_type = detect_type(original_name)
    except ParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    clean_title = (title or "").strip() or Path(original_name).stem
    if len(clean_title) > 255:
        raise HTTPException(status_code=422, detail="标题不能超过 255 个字")
    clean_desc = (description or "").strip() or None
    if clean_desc and len(clean_desc) > 2000:
        raise HTTPException(status_code=422, detail="说明不能超过 2000 个字")

    dest_dir = _builtin_dir()
    ext = Path(original_name).suffix.lower()
    dest = dest_dir / f"{uuid.uuid4().hex}{ext}"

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
        logger.error("内置资料写盘失败：%s", exc)
        raise HTTPException(status_code=500, detail="保存文件失败，请检查磁盘空间")
    finally:
        file.file.close()

    if size == 0:
        _safe_unlink(dest)
        raise HTTPException(status_code=400, detail="文件是空的")

    try:
        text = parse_file(dest, file_type)
    except ParseError as exc:
        _safe_unlink(dest)
        logger.info("内置资料解析失败 %s：%s", original_name, exc)
        raise HTTPException(status_code=422, detail=f"解析失败：{exc}")
    except Exception as exc:  # noqa: BLE001
        _safe_unlink(dest)
        logger.exception("内置资料解析时出现未预期错误 %s", original_name)
        raise HTTPException(status_code=422, detail=f"解析失败：{type(exc).__name__}")

    row = models.BuiltinMaterial(
        title=clean_title,
        description=clean_desc,
        filename=original_name,
        file_type=file_type,
        file_path=str(dest),
        content_text=text,
        parsed=True,
        category_id=category_id,
        created_by=admin.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    logger.info("系统内置资料入库 id=%s type=%s 字数=%d", row.id, file_type, len(text))
    return _detail(row, db)


@router.put("/{bid}", response_model=BuiltinMaterialDetailOut, summary="编辑系统内置资料（标题/说明/分类）")
def update_builtin(bid: int, body: BuiltinMaterialUpdateIn, db: Session = Depends(get_db)):
    row = _get_or_404(db, bid)
    data = body.model_dump(exclude_unset=True)

    if "title" in data and data["title"] is not None:
        title = data["title"].strip()
        if not title:
            raise HTTPException(status_code=422, detail="标题不能为空")
        row.title = title
    if "description" in data:
        desc = (data["description"] or "").strip()
        row.description = desc or None
    if "category_id" in data:
        cid = data["category_id"]
        if cid is not None:
            category = db.get(models.MaterialCategory, cid)
            if category is None or category.status != "enabled":
                raise HTTPException(status_code=422, detail="资料分类不存在或已停用，请重新选择")
        row.category_id = cid

    db.commit()
    db.refresh(row)
    return _detail(row, db)


@router.delete("/{bid}", summary="删除系统内置资料（同时解除所有关联）")
def delete_builtin(bid: int, db: Session = Depends(get_db)):
    row = _get_or_404(db, bid)
    file_path = row.file_path

    link_count = (
        db.query(models.GoalBuiltinMaterial)
        .filter(models.GoalBuiltinMaterial.builtin_material_id == bid)
        .delete(synchronize_session=False)
    )
    kp_count = (
        db.query(models.KnowledgePoint)
        .filter(models.KnowledgePoint.builtin_material_id == bid)
        .delete(synchronize_session=False)
    )
    db.delete(row)
    db.commit()

    # 数据库提交成功后再删磁盘文件；只删内置资料目录内的文件
    try:
        builtin_root = (Path(settings.upload_dir) / "builtin").resolve()
        target = Path(file_path).resolve()
        if builtin_root in target.parents:
            _safe_unlink(target)
        else:
            logger.warning("内置资料文件不在 builtin 目录内，跳过不删：%s", file_path)
    except OSError as exc:
        logger.warning("删内置资料文件失败 %s：%s", file_path, exc)

    logger.info("删除系统内置资料 id=%s 同时解除关联=%s 清理知识点=%s", bid, link_count, kp_count)
    return {
        "deleted": True,
        "id": bid,
        "removed_links": link_count,
        "removed_knowledge_points": kp_count,
    }

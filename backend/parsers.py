"""资料解析：PDF / DOCX / TXT / MD → 纯文本。

设计原则：
- 任何格式出问题都抛 ParseError（带中文原因），由路由层转成 4xx，绝不让 500 冒出去。
- 只认扩展名白名单，且落盘文件名由后端生成，不用用户传的名字拼路径。
"""

import logging
from pathlib import Path

logger = logging.getLogger("study-planner.parser")

# 扩展名 → 归一化类型
ALLOWED_EXT = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".txt": "txt",
    ".md": "md",
    ".markdown": "md",
}

MAX_FILE_BYTES = 20 * 1024 * 1024  # 20MB
MAX_TEXT_CHARS = 2_000_000  # 再长就别塞进数据库了


class ParseError(Exception):
    """解析失败。message 是给用户看的中文原因。"""


def detect_type(filename: str) -> str:
    """按扩展名判断类型；不在白名单就抛错。"""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise ParseError(
            f"不支持的文件类型 {ext or '(无扩展名)'}，只支持 "
            + " / ".join(sorted(ALLOWED_EXT))
        )
    return ALLOWED_EXT[ext]


def _parse_pdf(path: Path) -> str:
    try:
        import fitz  # PyMuPDF
    except ImportError as exc:  # pragma: no cover
        raise ParseError("缺少 PyMuPDF，PDF 无法解析") from exc

    # 关键：用 stream 从内存打开，不让 PyMuPDF 持有文件句柄。
    # 否则 Windows 下解析失败后再删文件会报 WinError 32（文件被占用）。
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ParseError(f"读不到文件：{type(exc).__name__}") from exc

    try:
        doc = fitz.open(stream=raw, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        raise ParseError(f"PDF 打不开，文件可能已损坏：{type(exc).__name__}") from exc

    try:
        if doc.page_count == 0:
            raise ParseError("PDF 里没有页面")
        pages = []
        for i in range(doc.page_count):
            try:
                pages.append(doc.load_page(i).get_text("text"))
            except Exception as exc:  # noqa: BLE001
                logger.warning("PDF 第 %d 页取文本失败：%s", i + 1, exc)
                pages.append("")
        text = "\n".join(pages)
    finally:
        doc.close()

    if not text.strip():
        raise ParseError("PDF 里没提取到文字，可能是扫描件（纯图片），暂不支持 OCR")
    return text


def _parse_docx(path: Path) -> str:
    try:
        import docx
    except ImportError as exc:  # pragma: no cover
        raise ParseError("缺少 python-docx，Word 无法解析") from exc

    try:
        document = docx.Document(str(path))
    except Exception as exc:  # noqa: BLE001
        raise ParseError(f"Word 打不开，文件可能已损坏：{type(exc).__name__}") from exc

    parts = [p.text for p in document.paragraphs if p.text.strip()]

    # 表格里的文字也别丢
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))

    text = "\n".join(parts)
    if not text.strip():
        raise ParseError("Word 里没提取到文字，可能整篇都是图片")
    return text


def _parse_text(path: Path) -> str:
    """TXT / MD。优先 UTF-8，失败再试 GBK（Windows 记事本常见）。"""
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ParseError("文本编码无法识别（试过 UTF-8 / GBK / GB18030），请另存为 UTF-8 再上传")


def parse_file(path: Path, file_type: str) -> str:
    """按类型解析，返回纯文本。超长会截断并记日志。"""
    if file_type == "pdf":
        text = _parse_pdf(path)
    elif file_type == "docx":
        text = _parse_docx(path)
    elif file_type in ("txt", "md"):
        text = _parse_text(path)
    else:
        raise ParseError(f"未知类型 {file_type}")

    text = text.strip()
    if not text:
        raise ParseError("文件解析出来是空的")

    if len(text) > MAX_TEXT_CHARS:
        logger.warning("文本过长（%d 字），截断到 %d 字", len(text), MAX_TEXT_CHARS)
        text = text[:MAX_TEXT_CHARS] + "\n…（内容过长已截断）"

    return text

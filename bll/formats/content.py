"""读内容：任意一份文件 → 「文字 + 已结构化的表 + 要给视觉模型看的图」（格式页 qwen 主线的第一层）。

定位（2026-09-16 用户：「格式功能需要可以提取所有文件格式里面的文字信息、可以把所有格式的图片
转化成 CAD、可以把 pdf、txt、word、图片内容转化成 excel 格式」；同日补充「必须是 AI（qwen）的
工作为主线，其他模块都是辅助——用于减少 token 消耗，或者用计算防幻觉」）。

这一层是**省 token 的那种辅助**：凡是文件里本来就有电子文字的（文字版 PDF、Word、txt、
Excel、DWG/DXF），用代码把文字抽出来，只把文字发给模型；只有图片与扫描件才把图交给视觉模型。
它不做任何「理解」——不猜这是什么单据、不改一个字，理解是下一层（`ai_convert`）qwen 的活。

口径：
- 读不出就说人话，不抛（铁律 6）：`Content.ok=False` + `note` 写清为什么，
  老版 .doc、加密文件、不认识的后缀都在这里被如实拦下，不会静默交空内容出去。
- **上限全在 `config/formats.yaml`**（铁律 4）：文字截到多少字、扫描件渲染几页、图缩到多大。
  截了就 `truncated=True`，产物里要写明「只整理了前 N 字 / 前 N 页」。
- PDF 判文字版还是扫描件走 `bll/dwg/pdf_classify`（pdfium，0.1 秒级），**不走**
  `registry.detect_format`（它用 pdfplumber 数对象，真实图纸实测 89 秒）。
- 中文路径一律字节读（铁律 7）；txt 先按 utf-8-sig 解，解不了退 gbk。
- 纯 bll、零 Qt、零模型调用（模型在 ai_convert 里）。
"""

from __future__ import annotations

import io
import sys
from dataclasses import dataclass, field
from pathlib import Path

from bll.config import load_formats_config

#: 图片后缀（视觉模型能看的；tif/gif 由 PIL 转成 JPEG 再发）
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif", ".tif", ".tiff"})
TEXT_SUFFIXES = frozenset({".txt", ".md", ".log"})
SHEET_SUFFIXES = frozenset({".xls", ".xlsx", ".xlsm", ".csv"})
DRAWING_SUFFIXES = frozenset({".dwg", ".dxf"})
#: 这条路认的全部后缀（`_convert_blocked` 用它先挡一道，真正读不读得出由 read_content 说）
SUPPORTED_SUFFIXES = (IMAGE_SUFFIXES | TEXT_SUFFIXES | SHEET_SUFFIXES | DRAWING_SUFFIXES
                      | {".pdf", ".docx", ".doc"})


@dataclass
class Content:
    """一份文件读出来的内容。`text` 给模型看（或直接当产物）；`grids` 是不用模型也已经
    是表的东西（Excel / CSV / Word 里的表格）；`images` 是要交给视觉模型的图（字节）。"""

    path: str = ""
    fmt: str = ""                      # txt / csv / docx / doc / sheet / pdf_text / pdf_scan / image / drawing / unknown
    text: str = ""
    grids: list[tuple[str, list[list[str]]]] = field(default_factory=list)
    images: list[bytes] = field(default_factory=list)
    pages: int = 0
    ok: bool = False
    truncated: bool = False
    note: str = ""
    #: 怎么读出来的（产物说明里要写：读者得知道这是文字层抽的还是模型认的）
    method: str = ""

    @property
    def is_visual(self) -> bool:
        return bool(self.images) and not self.text.strip()


def _cfg() -> dict:
    return load_formats_config() or {}


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "gbk"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _clip_text(text: str, cfg: dict) -> tuple[str, bool]:
    limit = int((cfg.get("text") or {}).get("max_chars", 60000))
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def read_content(path: str | Path) -> Content:
    """读一份文件。永不抛；读不出在 note 里说清。"""
    p = Path(str(path))
    out = Content(path=str(p))
    if not p.is_file():
        out.fmt = "unknown"
        out.note = f"找不到文件：{p.name}"
        return out
    suffix = p.suffix.lower()
    cfg = _cfg()
    try:
        if suffix in TEXT_SUFFIXES:
            _read_text(p, out, cfg)
        elif suffix in SHEET_SUFFIXES:
            _read_sheet(p, out, cfg)
        elif suffix == ".docx":
            _read_docx(p, out, cfg)
        elif suffix == ".doc":
            out.fmt = "doc"
            out.note = ("老版 Word（.doc）这里读不了：用 Word 或 WPS 打开、另存为 .docx 再放进来。"
                        "不猜内容。")
        elif suffix == ".pdf":
            _read_pdf(p, out, cfg)
        elif suffix in IMAGE_SUFFIXES:
            _read_image(p, out, cfg)
        elif suffix in DRAWING_SUFFIXES:
            _read_drawing(p, out, cfg)
        else:
            out.fmt = "unknown"
            out.note = (f"「{p.suffix}」这种文件还不会读。认的是：文字版 / 扫描件 PDF、Word（.docx）、"
                        "txt、Excel / CSV、图片（png / jpg / bmp / webp / gif / tif）、DWG / DXF。")
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[content] 读不了 {p}: {exc!r}", file=sys.stderr, flush=True)
        out.ok = False
        out.note = out.note or f"这份文件打不开或读不了（可能损坏或加了密）：{p.name}"
    return out


# ---------------------------------------------------------------- 各格式

def _read_text(p: Path, out: Content, cfg: dict) -> None:
    out.fmt = "txt"
    text = _decode(p.read_bytes())
    out.text, out.truncated = _clip_text(text, cfg)
    out.ok = bool(out.text.strip())
    out.method = "文本文件直接读取"
    out.note = (f"读出 {len(text)} 字" + ("（超过上限，只取前面一段）" if out.truncated else "")
                if out.ok else "这份文本文件是空的。")


def _read_sheet(p: Path, out: Content, cfg: dict) -> None:
    """Excel / CSV：本来就是表，逐格读出来摆着，不需要模型。"""
    from bll.check.table_read import read_grids

    out.fmt = "sheet"
    grids = read_grids(p)
    lines: list[str] = []
    for name, grid, _n_rows, _n_cols in grids:
        # read_grids 把每行补齐到列上限（200 列空格子）：按真正有值的最宽一行裁掉尾巴
        rows = [list(row) for row in grid if any(c.strip() for c in row)]
        width = max((len(row) - next((i for i, c in enumerate(reversed(row)) if c.strip()), len(row))
                     for row in rows), default=0)
        cells = [row[:width] + [""] * (width - len(row[:width])) for row in rows]
        if not cells:
            continue
        out.grids.append((name or p.stem, cells))
        if name:
            lines.append(f"【工作表 {name}】")
        lines.extend("\t".join(row) for row in cells)
    text = "\n".join(lines)
    out.text, out.truncated = _clip_text(text, cfg)
    out.ok = bool(out.grids)
    out.method = "逐格读取（xlrd / openpyxl / csv）"
    out.note = (f"读出 {len(out.grids)} 张表、共 {sum(len(g) for _n, g in out.grids)} 行"
                if out.ok else "这份表格里没读出任何有内容的格子（是不是网页伪装的假 Excel？"
                               "在 Excel 里另存为真 .xlsx 再试）。")


def _read_docx(p: Path, out: Content, cfg: dict) -> None:
    from bll.parsers.docx_io import read_docx

    out.fmt = "docx"
    data = read_docx(p)
    paragraphs = list(data.get("paragraphs") or [])
    tables = list(data.get("tables") or [])
    lines = list(paragraphs)
    for i, table in enumerate(tables, start=1):
        rows = [[c for c in row] for row in table if any(c.strip() for c in row)]
        if not rows:
            continue
        out.grids.append((f"表格{i}", rows))
        lines.append(f"【表格{i}】")
        lines.extend("\t".join(row) for row in rows)
    text = "\n".join(lines)
    out.text, out.truncated = _clip_text(text, cfg)
    out.ok = bool(out.text.strip())
    out.method = "python-docx 读段落与表格"
    out.note = (f"读出 {len(paragraphs)} 段文字、{len(out.grids)} 张表格" if out.ok
                else "这份 Word 里没读出文字（可能整页是图片）。整页是图片的 Word 请先另存为 PDF 或截图再放进来。")


def _read_pdf(p: Path, out: Content, cfg: dict) -> None:
    from bll.dwg.pdf_classify import classify_pdf

    kind = classify_pdf(p)
    if kind.error:
        out.fmt = "pdf_scan"
        out.note = kind.error
        return
    out.pages = int(kind.page_count or 0)
    if kind.kind in ("pdf_scan", "pdf_scan_marked"):
        _render_pdf_pages(p, out, cfg)
        return
    # 文字版 / 矢量图纸：抽文字层
    out.fmt = "pdf_text"
    pdf_cfg = cfg.get("pdf") or {}
    max_pages = int(pdf_cfg.get("max_text_pages", 60))
    texts, n_read = _pdf_text_pages(p, max_pages)
    if not any(t.strip() for t in texts):
        # 分类说有文字对象，但抽不出内容（常见：只有空白文字对象的扫描件）——按扫描件走
        _render_pdf_pages(p, out, cfg)
        return
    joined = "\n".join(f"【第 {i} 页】\n{t}" for i, t in enumerate(texts, start=1) if t.strip())
    out.text, clipped = _clip_text(joined, cfg)
    out.truncated = clipped or (out.pages > n_read)
    out.ok = True
    out.method = "pdfium 读 PDF 文字层"
    out.note = f"文字版 PDF，共 {out.pages} 页，读了 {n_read} 页文字层"
    if out.truncated:
        out.note += "（超过上限，只取前面一段）"


def _pdf_text_pages(p: Path, max_pages: int) -> tuple[list[str], int]:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(p))
    try:
        n = min(len(doc), max_pages)
        texts: list[str] = []
        for i in range(n):
            page = doc[i]
            try:
                tp = page.get_textpage()
                try:
                    texts.append(tp.get_text_range() or "")
                finally:
                    tp.close()
            finally:
                page.close()
        return texts, n
    finally:
        doc.close()


def _render_pdf_pages(p: Path, out: Content, cfg: dict) -> None:
    """扫描件：按页渲染成 PNG 字节交给视觉模型（页数上限见配置）。"""
    import pypdfium2 as pdfium

    out.fmt = "pdf_scan"
    pdf_cfg = cfg.get("pdf") or {}
    max_pages = int(pdf_cfg.get("max_scan_pages", 5))
    dpi = float(pdf_cfg.get("render_dpi", 200))
    doc = pdfium.PdfDocument(str(p))
    try:
        total = len(doc)
        out.pages = total
        n = min(total, max_pages)
        for i in range(n):
            page = doc[i]
            try:
                bitmap = page.render(scale=dpi / 72.0)
                image = bitmap.to_pil()
                buf = io.BytesIO()
                image.convert("RGB").save(buf, format="PNG")
                out.images.append(buf.getvalue())
            finally:
                page.close()
    finally:
        doc.close()
    out.truncated = out.pages > len(out.images)
    out.ok = bool(out.images)
    out.method = "扫描件按页渲染，交给视觉模型"
    out.note = f"扫描件 PDF，共 {out.pages} 页，渲染了 {len(out.images)} 页给视觉模型看"
    if out.truncated:
        out.note += f"（页数超过上限 {max_pages}，后面的页没有处理）"


def _read_image(p: Path, out: Content, cfg: dict) -> None:
    out.fmt = "image"
    data = p.read_bytes()
    if p.suffix.lower() in (".gif", ".tif", ".tiff"):
        # 视觉接口只收 jpeg/png；多帧的取第一帧
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            buf = io.BytesIO()
            im.convert("RGB").save(buf, format="PNG")
            data = buf.getvalue()
    out.images.append(data)
    out.pages = 1
    out.ok = True
    out.method = "图片交给视觉模型"
    out.note = "一张图片，内容要由视觉模型认"


def _read_drawing(p: Path, out: Content, cfg: dict) -> None:
    from bll.drawings import open_any_drawing

    out.fmt = "drawing"
    drawing = open_any_drawing(p)
    texts = [t for t in (drawing.texts or []) if str(t).strip()]
    text = "\n".join(str(t) for t in texts)
    out.text, out.truncated = _clip_text(text, cfg)
    out.ok = bool(texts)
    out.method = "读图纸里的文字实体（TEXT / MTEXT / 块属性）"
    out.note = (f"图纸里读出 {len(texts)} 条文字" if out.ok
                else (drawing.note or "这份图纸里没读出文字（天正代理实体或纯线条图）。"))


def first_page_png(path: str | Path) -> tuple[bytes, str]:
    """扫描件 PDF / 任意图片 → 第一页（张）PNG 字节。给「图片转 CAD」那两条吃 PDF 用。"""
    p = Path(str(path))
    if p.suffix.lower() == ".pdf":
        out = Content(path=str(p))
        cfg = dict(_cfg())
        cfg["pdf"] = dict(cfg.get("pdf") or {}, max_scan_pages=1)
        _render_pdf_pages(p, out, cfg)
        if not out.images:
            return b"", "这份 PDF 渲染不出页面。"
        return out.images[0], ""
    c = read_content(p)
    if not c.images:
        return b"", c.note or "这不是图片。"
    return c.images[0], ""

"""图纸的统一入口：DWG / DXF / PDF / 手绘照片，按格式分派（用户反馈第 7 条）。

「没有一个很直接的地方放入用户给的图纸和料单，以及之后用户给的图纸很可能是手画的
或者 pdf，这些格式没做兼容」。

四条路，**能力差得很远，所以每条都自报家门**：

| 格式 | 能做什么 | 靠不靠谱 |
|---|---|---|
| dxf | 直读文字、图层、图号 | 可靠，确定性解析 |
| dwg | 转 DXF 后同上（需 CAD 通道） | 可靠；通道没配好时只出版本号与缩略图 |
| pdf（有文字层） | 提取文字与图号 | 可靠 |
| pdf（扫描件）/ 图片 | **只出预览**；要读内容得走视觉识别 + 逐格人工核对 | **不可靠** |

最后一行是重点：手绘图与拍照件**没有可靠的自动读取路径**。本模块对它们只给预览
和一句实话，不假装读出了什么（铁律 3）。要录入内容走
`bll/parsers/scan_selfcheck.py` 那条「识别 + 硬约束自检 + 逐格人工确认」的路。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from bll.parsers.registry import detect_format


@dataclass
class AnyDrawing:
    """任何一种图纸打开后的统一结果。"""

    path: str
    fmt: str
    #: 能不能确定性地读出内容（False = 只能看图或走视觉识别）
    readable: bool = False
    texts: list[str] = field(default_factory=list)
    drawing_nos: list[str] = field(default_factory=list)
    thumbnail_path: str = ""
    page_count: int = 0
    #: 中文人话说明：这个文件能干什么、不能干什么
    note: str = ""
    warnings: list[str] = field(default_factory=list)


def open_any_drawing(path: str | Path, *,
                     thumbnail_dir: str | Path | None = None,
                     fmt: str = "") -> AnyDrawing:
    """打开任意格式的图纸。**认不出就如实说**，不硬塞给某个解析器。

    `fmt`：调用方已经**按内容**判出来的格式（"dxf" / "dwg" / "pdf_text" / "pdf_scan" /
    "image"）。给了就按它走，不再看后缀——2026-09-17 核对框改成按内容判档之后，
    一份改过名或云端取回的没后缀的 DXF 在这里仍会掉进「认不出这是什么格式的图纸」
    （路由对了、读的这一侧还按后缀，同 `read_grids` 那一处的病）。
    留空 = 老行为（detect_format + 后缀兜底），别的调用方一个字不用改。
    """
    src = Path(path)
    if not src.is_file():
        return AnyDrawing(path=str(src), fmt="unknown",
                          note=f"找不到文件：{src}")

    fmt = str(fmt or "").strip()
    if not fmt:
        fmt = detect_format(src)
        if src.suffix.lower() == ".dxf":
            fmt = "dxf"

    if fmt in ("dwg", "dxf"):
        return _open_cad(src, fmt, thumbnail_dir)
    if fmt == "pdf_text":
        return _open_pdf_text(src)
    if fmt in ("pdf_scan", "image"):
        return _open_picture(src, fmt, thumbnail_dir)

    return AnyDrawing(
        path=str(src), fmt=fmt,
        note="认不出这是什么格式的图纸。支持的是 DWG、DXF、PDF 和常见图片。")


# ---------------------------------------------------------------- CAD

def _open_cad(src: Path, fmt: str, thumbnail_dir) -> AnyDrawing:
    from bll.dwg.service import open_drawing

    out = AnyDrawing(path=str(src), fmt=fmt)
    try:
        doc = open_drawing(src, thumbnail_dir=thumbnail_dir, fmt=fmt)
    except ValueError as exc:
        out.note = str(exc)
        return out
    except OSError as exc:
        out.note = f"读取图纸文件出错：{exc}"
        return out

    out.texts = [t.text for t in getattr(doc, "texts", [])]
    out.drawing_nos = list(getattr(doc, "drawing_nos", []) or [])
    out.thumbnail_path = str(getattr(doc, "thumbnail_path", "") or "")
    out.warnings = list(getattr(doc, "warnings", []) or [])
    out.readable = bool(out.texts)

    if out.readable:
        out.note = (f"读出 {len(out.texts)} 条图内文字"
                    + (f"、{len(out.drawing_nos)} 个图号。" if out.drawing_nos else "。"))
    elif fmt == "dwg":
        # 往哪儿指按通道现状说（2026-09-22 用户「说是要配通道，但是通道已经有了」）
        from bll.dwg.service import channel_hint

        # 2026-09-28 铁律 12：「——具体原因见下面的提示」是指路，删；原因由 channel_hint 直接接上
        out.note = ("这是 DWG，转成 DXF 那一步没成，图内文字读不出来，只有缩略图与版本号。"
                    + channel_hint())
    else:
        out.note = "这张图里没有文字对象。"
    return out


# ---------------------------------------------------------------- PDF 文字版

#: 有文字层的 PDF 最多抽多少页（代码层缺省；`config/formats.yaml` 的 `pdf.drawing_text_max_pages`
#: 读得到就用它——装过老版本的机器上那一行不存在）
DRAWING_TEXT_MAX_PAGES = 2000


def _drawing_text_max_pages() -> int:
    try:
        from bll.config import load_formats_config

        value = int((load_formats_config().get("pdf") or {}).get("drawing_text_max_pages"))
    except (TypeError, ValueError, AttributeError, OSError):
        return DRAWING_TEXT_MAX_PAGES
    return value if value > 0 else DRAWING_TEXT_MAX_PAGES


def _open_pdf_text(src: Path) -> AnyDrawing:
    """有文字层的 PDF：逐页抽文字、找图号。

    **用 pdfium 抽，不用 pdfplumber**（2026-10-04 卡顿排查实测）：原先逐页 pdfplumber `extract_text`、
    不分页释放缓存——380 页的任务单 35 秒、+0.9 GB；一份 59 页的矢量图纸 PDF 46 秒、**+2.05 GB**，
    8 GB 的电脑会被拖垮，而它是拖进核对框就自动跑的。同样的页 pdfium 0.7 秒、整个进程峰值不到 100 MB
    ——整理页那条早就这么读（`formats.content._pdf_text_pages`，共用它，不另写一份）。
    手上 17 份真 PDF 新旧两种读法找出的图号逐个相同（ReportServer 569 对 569）。
    页数上限见 `_drawing_text_max_pages`，超了如实说只读了前几页。
    （没给 `fmt` 的调用方——按库里那一单核对的图纸、AI 核对的读件——判档那一步仍走 `detect_format`，
    它对第 1 页用 pdfplumber；那一半归「两套判档并成一套」那件事，不在这里。）
    pdfium 把行尾断字的连字符记成 U+FFFE（不是字符），换回「-」，与原先读出来的一样。
    """
    from bll.formats.content import _pdf_text_pages  # noqa: PLC2701 - 同仓，共用同一份读法

    out = AnyDrawing(path=str(src), fmt="pdf_text")
    cap = _drawing_text_max_pages()
    try:
        pages, total, why = _pdf_text_pages(src, cap)
    except Exception as exc:  # noqa: BLE001 - 某一页坏了（页树指向不存在的对象）：这份当读不出，别拖垮整单核对
        import sys

        print(f"[drawings] 读 PDF 失败 {src.name}: {exc!r}", file=sys.stderr, flush=True)
        out.note = "这份 PDF 读到一半出错了，可能已损坏。"
        return out
    if why:
        out.note = why
        return out
    out.page_count = total
    texts = [line.strip() for _i, text in pages
             for line in text.replace("\ufffe", "-").splitlines() if line.strip()]
    out.texts = texts
    out.drawing_nos = _find_drawing_nos(texts)
    out.readable = bool(texts)
    read_part = (f"（共 {total} 页，只读了前 {len(pages)} 页）" if total > len(pages)
                 else f"、{total} 页")
    if texts:
        out.note = (f"这份 PDF 有文字层，读出 {len(texts)} 行{read_part}"
                    + (f"，其中 {len(out.drawing_nos)} 个图号" if out.drawing_nos else "") + "。")
    else:
        out.note = ("这份 PDF 有文字层但没读出内容"
                    + (f"（共 {total} 页，只读了前 {len(pages)} 页）" if total > len(pages) else "")
                    + "。")
    return out


def _find_drawing_nos(texts: list[str]) -> list[str]:
    """从文字里找图号。复用 dxf_reader 的正则口径，不另立一套。"""
    try:
        from bll.dwg.dxf_reader import extract_drawing_nos

        return list(extract_drawing_nos(texts))
    except (ImportError, AttributeError):
        return []


# ---------------------------------------------------------------- 图片 / 扫描件

def _open_picture(src: Path, fmt: str, thumbnail_dir) -> AnyDrawing:
    """手绘图与拍照件：**只出预览，不假装读出了内容**。"""
    out = AnyDrawing(path=str(src), fmt=fmt, readable=False)
    out.thumbnail_path = _make_preview(src, thumbnail_dir)

    if fmt == "pdf_scan":
        out.note = (
            "这份 PDF 是扫描件（没有文字层），读不出图内文字。"
            "要把上面的内容录进来，得走「识别 + 自检 + 逐格人工核对」那条路——"
            "识别结果实测经常出错，不能直接入库。")
    else:
        out.note = (
            "这是图片（手绘图或拍照件），没有可靠的自动读取方式。"
            "要把上面的料单内容录进来，得走「识别 + 自检 + 逐格人工核对」那条路——"
            "识别结果实测经常出错，不能直接入库。")
    return out


def _make_preview(src: Path, thumbnail_dir) -> str:
    """生成预览图。做不出来就返回空串，不抛（预览失败不该拦住打开文件）。"""
    if thumbnail_dir is None:
        return str(src) if src.suffix.lower() in (".png", ".jpg", ".jpeg") else ""
    out_dir = Path(thumbnail_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return ""

    if src.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp"):
        return str(src)          # 图片本身就能当预览，不用再生成

    # 扫描版 PDF：首页渲成位图
    try:
        import pypdfium2

        # 中文路径：pypdfium2 收 bytes 更稳，不传路径字符串（铁律 7 同源的坑）
        pdf = pypdfium2.PdfDocument(src.read_bytes())
        if len(pdf) == 0:
            return ""
        bitmap = pdf[0].render(scale=2)
        target = out_dir / f"{src.stem}_p1.png"
        bitmap.to_pil().save(str(target))
        return str(target)
    except Exception:  # noqa: BLE001 - 预览失败不该拦住打开文件
        return ""

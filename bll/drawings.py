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

import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from bll import errtext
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
    #: 只在 `open_any_drawing(full=True)` 时有（2026-11-04 核对借整理页的读法）：
    #: 程序从图上整理的玻璃（`bll.dwg.pieces.PieceIndex`）、按轮廓读出的每一片（`bll.dwg.features.FeatureIndex`，
    #: 矢量图纸 PDF 是 `pdf_figures` 那一份），以及整理成的几段文字（`drawing_sheets.digest_lines` / `FeatureIndex.digest_lines`）
    pieces: object = None
    features: object = None
    digest: list[str] = field(default_factory=list)
    #: 加工图插件那种「一片一张详图」（`bll.dwg.detail_frames.DetailIndex`，已并进 `features`）；认出了编号表、
    #: 一片都没按详图读时 `notes` 里是原因，`_pieces_said` 照它说（2026-11-09 复核 reader-11）
    details: object = None


def open_any_drawing(path: str | Path, *,
                     thumbnail_dir: str | Path | None = None,
                     fmt: str = "", automatic: bool = False,
                     convert_dwg: bool = True, should_stop=None,
                     full: bool = False, read_dims: bool = False) -> AnyDrawing:
    """打开任意格式的图纸。**认不出就如实说**，不硬塞给某个解析器。

    `fmt`：调用方已经**按内容**判出来的格式（"dxf" / "dwg" / "pdf_text" / "pdf_scan" /
    "image"）。给了就按它走，不再看后缀——2026-09-17 核对框改成按内容判档之后，
    一份改过名或云端取回的没后缀的 DXF 在这里仍会掉进「认不出这是什么格式的图纸」
    （路由对了、读的这一侧还按后缀，同 `read_grids` 那一处的病）。
    留空 = 老行为（detect_format + 后缀兜底），别的调用方一个字不用改。
    "pdf_vector"（矢量图纸 PDF）与 "pdf_text" 同一条读法：pdfium 抽文字层，不碰 pdfplumber。

    `automatic=True`：这是「自动」那几条路（拖进核对框、按库里一单核对、AI 核对的读件）。
    按 2026-10-04 用户拍板设上限——DXF（DWG 就是转出来的那份）超过 `auto_read.max_dxf_mb`
    （缺省 80）不解析、PDF 超过 `auto_read.max_pdf_pages`（缺省 120）页不读，各说一句。
    人自己点的转换不传这个，不受限。
    `convert_dwg=False`：DWG 不叫转换器，只给版本号与缩略图（转换刚失败过、不想再跑一遍时用）。
    `should_stop`：DWG 转 DXF 那一步（转换器子进程，最长几分钟）按下就杀掉、不留半截（复核 2026-10-04：
    核对框里的 DWG 原先停不下来，关窗要等它转完）。
    `full=True`（2026-11-04，核对框借整理页的读法）：DWG / DXF 走 `service.open_drawing_full` 一次读全（文字、小图、玻璃、
    孔与门夹），矢量图纸 PDF 再按轮廓读每一片（`dwg.pdf_figures`）——挂在 `pieces` / `features` / `digest` 上。
    `read_dims=True`：矢量图纸 PDF 上线条描出来的尺寸数字交给视觉模型认（同整理页 `content.read_content(drawing_dims=True)`），
    只有 `full=True` 时才看它。
    """
    src = Path(path)
    if not src.is_file():
        return AnyDrawing(path=str(src), fmt="unknown",
                          note=f"找不到文件：{src}")

    fmt = str(fmt or "").strip()
    if not fmt:
        # 先按内容判（PDF 交给 pdfium，几十毫秒）；判不出再退回老的 detect_format + 后缀兜底
        # ——那个判 PDF 用 pdfplumber，真实矢量图纸上有 89 秒的记录（2026-10-04）。
        fmt = drawing_fmt_of(src)
    if not fmt:
        fmt = detect_format(src)
        if src.suffix.lower() == ".dxf":
            fmt = "dxf"

    limits = auto_read_limits() if (automatic or _auto_on()) else {}
    if fmt in ("dwg", "dxf"):
        if full and convert_dwg:
            return _open_cad_full(src, fmt, max_dxf_mb=limits.get("max_dxf_mb", 0),
                                  should_stop=should_stop)
        return _open_cad(src, fmt, thumbnail_dir, max_dxf_mb=limits.get("max_dxf_mb", 0),
                         convert_dwg=convert_dwg, should_stop=should_stop)
    if fmt in ("pdf_text", "pdf_vector"):
        cap = int(limits.get("max_pdf_pages", 0) or 0)
        out = _open_pdf_text(src, refuse_over=cap, fmt=fmt)
        refused = cap > 0 and out.page_count > cap and not out.texts
        if full and fmt == "pdf_vector" and not refused:
            _add_pdf_figures(out, src, read_dims=read_dims, should_stop=should_stop)
        return out
    if fmt in ("pdf_scan", "image"):
        return _open_picture(src, fmt, thumbnail_dir)

    return AnyDrawing(
        path=str(src), fmt=fmt,
        note="认不出这是什么格式的图纸。支持的是 DWG、DXF、PDF 和常见图片。")


#: 「自动」那几条路的上限（2026-10-04 用户拍板「取复核建议值的两倍」）。
#: `config/check_rules.yaml` 的 `auto_read` 段读得到就用它——装过老版本的机器上那一段不存在，
#: 所以代码层有同样一份缺省。
AUTO_READ_DEFAULTS: dict = {"max_dxf_mb": 80.0, "max_pdf_pages": 120}


_AUTO = threading.local()


@contextmanager
def automatic_reads():
    """在这个 with 里调 `open_any_drawing` 都按「自动」那条路的上限读（同 `automatic=True`）。

    给那几处只能按 `open_any_drawing(path)` 调的地方用（按库里一单核对的 `load_drawings`
    ——它的调用形状有用例钉着）。只管当前线程，嵌套也对。
    """
    depth = getattr(_AUTO, "depth", 0)
    _AUTO.depth = depth + 1
    try:
        yield
    finally:
        _AUTO.depth = depth


def _auto_on() -> bool:
    return getattr(_AUTO, "depth", 0) > 0


def auto_read_limits(cfg: dict | None = None) -> dict:
    """{"max_dxf_mb": float, "max_pdf_pages": int}；`<= 0` 的那一项 = 不设限。不抛。"""
    if cfg is None:
        try:
            from bll.config import load_check_rules

            cfg = load_check_rules() or {}
        except Exception:  # noqa: BLE001 - 配置坏了按缺省走，别让核对跑不起来
            cfg = {}
    section = (cfg or {}).get("auto_read") if isinstance(cfg, dict) else None
    out = dict(AUTO_READ_DEFAULTS)
    if isinstance(section, dict):
        for key in AUTO_READ_DEFAULTS:
            if section.get(key) is not None:
                out[key] = section[key]
    try:
        out["max_dxf_mb"] = float(out["max_dxf_mb"])
    except (TypeError, ValueError):
        out["max_dxf_mb"] = AUTO_READ_DEFAULTS["max_dxf_mb"]
    try:
        out["max_pdf_pages"] = int(out["max_pdf_pages"])
    except (TypeError, ValueError):
        out["max_pdf_pages"] = AUTO_READ_DEFAULTS["max_pdf_pages"]
    return out


def drawing_fmt_of(path: str | Path) -> str:
    """按**内容**判这份图纸该用哪种读法交给 `open_any_drawing(fmt=…)`。判不出返回空串（老行为）。

    走 `formats.sniff`（PDF 交给 pdfium 的 `classify_pdf`，几十毫秒），不走 `detect_format`
    ——那个判 PDF 用 pdfplumber 抽第 1 页，真实矢量图纸上有 89 秒的记录。
    """
    try:
        from bll.formats.sniff import sniff

        got = sniff(Path(str(path)))
    except Exception:  # noqa: BLE001 - 判不出就退回老行为
        return ""
    kind = got.kind
    if kind == "drawing":
        try:
            with open(str(path), "rb") as f:
                head = f.read(6)
        except OSError:
            return ""
        return "dwg" if head.startswith(b"AC10") else "dxf"
    if kind in ("pdf_text", "pdf_vector", "image"):
        return kind
    if kind in ("pdf_scan", "pdf_scan_marked"):
        return "pdf_scan"
    return ""


# ---------------------------------------------------------------- CAD

def _open_cad(src: Path, fmt: str, thumbnail_dir, *, max_dxf_mb: float = 0,
              convert_dwg: bool = True, should_stop=None) -> AnyDrawing:
    from bll.dwg.service import open_drawing

    out = AnyDrawing(path=str(src), fmt=fmt)
    try:
        doc = open_drawing(src, thumbnail_dir=thumbnail_dir, fmt=fmt, max_dxf_mb=max_dxf_mb,
                           convert_dwg=convert_dwg, should_stop=should_stop)
    except ValueError as exc:
        out.note = errtext.said(exc)
        return out
    except OSError as exc:
        out.note = f"读取图纸文件出错：{errtext.said(exc)}"
        return out

    out.texts = [t.text for t in getattr(doc, "texts", [])]
    out.drawing_nos = list(getattr(doc, "drawing_nos", []) or [])
    out.thumbnail_path = str(getattr(doc, "thumbnail_path", "") or "")
    out.warnings = list(getattr(doc, "warnings", []) or [])
    out.readable = bool(out.texts)

    if out.readable:
        out.note = (f"读出 {len(out.texts)} 条图内文字"
                    + (f"、{len(out.drawing_nos)} 个图号。" if out.drawing_nos else "。"))
    elif fmt == "dwg" and should_stop is not None and _stopped(should_stop):
        out.note = "已停下，这一次没有读。"
    elif fmt == "dwg":
        # 往哪儿指按通道现状说（2026-09-22 用户「说是要配通道，但是通道已经有了」）
        from bll.dwg.service import channel_hint

        # 2026-09-28 铁律 12：「——具体原因见下面的提示」是指路，删；原因由 channel_hint 直接接上
        out.note = ("这是 DWG，转成 DXF 那一步没成，图内文字读不出来，只有缩略图与版本号。"
                    + channel_hint())
    else:
        out.note = "这张图里没有文字对象。"
    return out


def _open_cad_full(src: Path, fmt: str, *, max_dxf_mb: float = 0, should_stop=None) -> AnyDrawing:
    """DWG / DXF 一次读全（`service.open_drawing_full`，整理页「提取文字」与转 Excel 清单走的同一份）：
    图上文字与图号照 `_open_cad` 那样交，外加程序整理的玻璃（`pieces`）、按轮廓读出的每一片（`features`）
    与整理好的那几段文字（`digest`）。读不成时说的话与 `_open_cad` 一字不差（转换没成的那句由它说，不再转一遍）。"""
    from bll.dwg.service import open_drawing_full

    read = open_drawing_full(src, fmt=fmt, max_dxf_mb=max_dxf_mb, should_stop=should_stop)
    if read.doc is None:
        if fmt == "dwg" and should_stop is not None and _stopped(should_stop):
            return AnyDrawing(path=str(src), fmt=fmt, note="已停下，这一次没有读。")
        if fmt == "dwg" and not read.dxf_path:
            # 转换本身没成：照 `_open_cad` 那样只取版本号与缩略图（不再叫一次转换器），那句「转成 DXF 那一步没成」+ 通道说明由它说
            out = _open_cad(src, fmt, None, convert_dwg=False)
            if read.why and read.why not in out.warnings:
                out.warnings.append(read.why)
            return out
        return AnyDrawing(path=str(src), fmt=fmt, note=read.why or "这份图纸打不开。")
    doc = read.doc
    out = AnyDrawing(path=str(src), fmt=fmt)
    out.texts = [t.text for t in getattr(doc, "texts", [])]
    out.drawing_nos = list(getattr(doc, "drawing_nos", []) or [])
    out.thumbnail_path = str(getattr(doc, "thumbnail_path", "") or "")
    out.warnings = list(getattr(doc, "warnings", []) or [])
    out.readable = bool(out.texts)
    try:
        from bll.formats.drawing_sheets import digest_lines

        out.digest = list(digest_lines(read))
    except Exception as exc:  # noqa: BLE001 - 整理清单是附加的一步，坏了不拖累整张图
        import sys

        print(f"[drawings] 整理 {src.name} 的清单出错: {exc!r}", file=sys.stderr, flush=True)
    px = getattr(read, "pieces", None)
    if px is not None and getattr(px, "ok", False):
        out.pieces = px
    fx = getattr(read, "features", None)
    if fx is not None and getattr(fx, "ok", False):
        out.features = fx
    out.details = getattr(read, "details", None)
    if out.readable:
        out.note = (f"读出 {len(out.texts)} 条图内文字"
                    + (f"、{len(out.drawing_nos)} 个图号" if out.drawing_nos else "")
                    + _pieces_said(out) + "。")
    else:
        out.note = "这张图里没有文字对象" + _pieces_said(out) + "。"
    return out


def _pieces_said(d: AnyDrawing) -> str:
    """「，图上整理出 73 种玻璃编号共 194 片」（数据，2026-11-04）。一片都没有就空串。

    加工图插件那种「一片一张详图」（2026-11-09 武清）：按编号表认出的那几片说一句；图上别处没编号的轮廓（立面排布、节点图）不数
    ——原先这里写「按轮廓读出 167 片」，其实 79 片。程序从图上整理出的玻璃编号（`pieces`）与框外按轮廓读出的带编号的玻璃
    也照说（2026-11-09 复核 reader-13：原先有详图就只报详图，跨框比对拿的却还有框外那几片）。
    认出了编号表、一片都没按详图读时，把原因接在后面（2026-11-09 复核 reader-11：原先只进出表的说明页，核对框里一个字都看不到）。
    没有编号表的图纸逐字照旧。"""
    parts: list[str] = []
    px = d.pieces
    if px is not None and getattr(px, "pieces", None):
        total = getattr(px, "total_qty", None)
        parts.append(f"图上整理出 {len(px.pieces)} 种玻璃编号" + (f"共 {total} 片" if total else ""))
    fx = d.features
    figs = list(getattr(fx, "figures", None) or []) if fx is not None else []
    detail = [f for f in figs if getattr(f, "detail", None) is not None]
    if detail:
        total = sum(f.qty for f in detail if f.qty is not None)
        said = ("" if parts else "图上") + f"按编号表读出 {len(detail)} 片加工详图" + (f"共 {total} 块" if total else "")
        numbered = [f for f in figs if getattr(f, "detail", None) is None and str(getattr(f, "glass_no", "") or "").strip()]
        if numbered:
            said += f"、框外按轮廓读出 {len(numbered)} 片带编号的玻璃"
        parts.append(said)
    elif figs and not parts:
        parts.append(f"图上按轮廓读出 {len(figs)} 片玻璃")
    out = ("，" + "；".join(parts)) if parts else ""
    notes = list(getattr(d.details, "notes", None) or []) if d.details is not None else []
    has_numbered = bool(px is not None and getattr(px, "pieces", None)) or any(
        str(getattr(f, "glass_no", "") or "").strip() for f in figs)
    if notes and not detail and not has_numbered:
        # 图上一片带编号的玻璃都没读出来、编号表却有话要说：原因就是它（图纸别处已经读出带编号的玻璃时不添这句）。
        # 那几句自己以「，没按详图读。」收尾，接在「没按加工详图读：」后面时去掉，别说两遍（2026-11-09 第二轮复核）
        out += ("；" if out else "，") + "没按加工详图读：" + "；".join(_detail_reason(n) for n in notes)
    return out


_NOT_READ_TAIL = "，没按详图读"


def _detail_reason(note: str) -> str:
    """`detail_frames` / `merge_details` 的一句原因 → 接在「没按加工详图读：」后面的样子：去掉句号和收尾的「，没按详图读」。"""
    s = str(note or "").rstrip("。")
    return s[:-len(_NOT_READ_TAIL)] if s.endswith(_NOT_READ_TAIL) else s


def _add_pdf_figures(out: AnyDrawing, src: Path, *, read_dims: bool, should_stop=None) -> None:
    """矢量图纸 PDF：按轮廓与尺寸标注读出每一片（`bll/dwg/pdf_figures`，同整理页 `content._read_pdf_figures`），
    挂在 `features` 上、整理好的那几行进 `digest`。首页写着任务单 / 合同抬头的画线单据不读；读不出就什么都不加。"""
    try:
        from bll.dwg.pdf_figures import read_pdf_figures
        from bll.parsers.registry import _pdf_page_one_is_a_document  # noqa: PLC2701 - 判据只此一份

        if _pdf_page_one_is_a_document(src):
            return
        fx = read_pdf_figures(src, read_dims=read_dims, should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001 - 细节进日志；读不出就照原来那份文字层走
        import sys

        print(f"[drawings] 读 {src.name} 的轮廓出错: {exc!r}", file=sys.stderr, flush=True)
        return
    if not getattr(fx, "figures", None):
        return
    out.features = fx
    try:
        out.digest = list(fx.digest_lines())
    except Exception:  # noqa: BLE001 - 整理那几行出不来不影响图上读出的每一片
        out.digest = []
    said = str(getattr(fx, "note", "") or "").strip()
    if said:
        out.note = (out.note.rstrip("。") + "；" if out.note else "") + said.rstrip("。") + "。"


def _stopped(should_stop) -> bool:
    try:
        return bool(should_stop())
    except Exception:  # noqa: BLE001 - 问不出就当没停
        return False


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


def _open_pdf_text(src: Path, *, refuse_over: int = 0, fmt: str = "pdf_text") -> AnyDrawing:
    """有文字层的 PDF：逐页抽文字、找图号。

    **用 pdfium 抽，不用 pdfplumber**（2026-10-04 卡顿排查实测）：原先逐页 pdfplumber `extract_text`、
    不分页释放缓存——380 页的任务单 35 秒、+0.9 GB；一份 59 页的矢量图纸 PDF 46 秒、**+2.05 GB**，
    8 GB 的电脑会被拖垮，而它是拖进核对框就自动跑的。同样的页 pdfium 0.7 秒、整个进程峰值不到 100 MB
    ——整理页那条早就这么读（`formats.content._pdf_text_pages`，共用它，不另写一份）。
    手上 17 份真 PDF 新旧两种读法找出的图号逐个相同（ReportServer 569 对 569）。
    页数上限见 `_drawing_text_max_pages`，超了如实说只读了前几页。
    （没给 `fmt` 的调用方——按库里那一单核对的图纸、AI 核对的读件——判档那一步仍走 `detect_format`，
    它对第 1 页用 pdfplumber；那一半归「两套判档并成一套」那件事，不在这里。）
    pdfium 把行尾断字的连字符记成 U+FFFE（不是字符），换回「-」，与原先读出来的一样——2026-12-14 起在共用的
    `_pdf_text_pages`（`content.page_text`）里换，这里不另换。
    矢量图纸 PDF（`fmt="pdf_vector"`）也走这里：图上的字多半是真文字，pdfium 一样抽得出图号。

    `refuse_over > 0`（「自动」那几条路，见 `auto_read_limits`）：页数超过它就整份不读、说一句，
    **不截一半**——只读前几页找出来的图号是残的，图号核对会把后面那些说成「图上没有」。
    """
    from bll.formats.content import _pdf_text_pages  # noqa: PLC2701 - 同仓，共用同一份读法

    out = AnyDrawing(path=str(src), fmt=fmt or "pdf_text")
    cap = _drawing_text_max_pages()
    try:
        if refuse_over and refuse_over > 0:
            _none, total, why = _pdf_text_pages(src, 0)      # 只数页数，一页都不抽
            if not why and total > refuse_over:
                out.page_count = total
                out.note = (f"这份 PDF 有 {total} 页，超过自动读取的上限 {refuse_over} 页，"
                            "这一次没有读。")
                return out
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
    texts = [line.strip() for _i, text in pages for line in text.splitlines() if line.strip()]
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

    # 2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒——「得走识别 + 自检 + 逐格人工核对那条路，
    # 识别结果实测经常出错」那半句删了，只说读不出（扫描件与图片永不自动入库的闸门在 scanner.can_auto_parse，没动）
    if fmt == "pdf_scan":
        out.note = "这份 PDF 是扫描件（没有文字层），读不出图内文字。"
    else:
        out.note = "这是图片（手绘图或拍照件），读不出图内文字。"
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

        from bll import pdfium_guard

        # 中文路径：pypdfium2 收 bytes 更稳，不传路径字符串（铁律 7 同源的坑）
        data = src.read_bytes()
        # 开文档、开第 1 页、渲染、关各是锁里的一段（bll/pdfium_guard；渲染是分步的，
        # 大幅面图纸一口气渲要好几秒）；存 PNG 在段外。
        # 原先文档与位图都没关、交给垃圾回收——那会在随便哪个线程、锁外关
        with pdfium_guard.held():
            pdf = pypdfium2.PdfDocument(data)
        page = None
        try:
            with pdfium_guard.held():
                if len(pdf) == 0:
                    return ""
                page = pdf[0]
            image = pdfium_guard.render_pil(page, scale=2)
        finally:
            with pdfium_guard.held():
                pdfium_guard.close_quietly(page, pdf)
        target = out_dir / f"{src.stem}_p1.png"
        image.save(str(target))
        return str(target)
    except Exception:  # noqa: BLE001 - 预览失败不该拦住打开文件
        return ""

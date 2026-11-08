"""一份 PDF 到底是什么：文字版 / 矢量图纸 / 扫描件 / 扫描件上描过线（2026-09-14）。

为什么要单独一档判据
--------------------
`bll/parsers/registry.detect_format` 对 PDF 只有两档，判据是「首页能不能提出文字」。
**CAD 导出的图纸 PDF 上全是尺寸标注文字，必然被判成 `pdf_text`**，于是：

- 导入链路把它丢给生产任务单解析器，`parse_task_sheets` 每页产一张空表且不过滤，
  **入库成一张 0 行明细的空壳任务单**（实测 `samples/2026年价格表.pdf` 一次造 32 张）；
- 同一份文件拖进核对框，界面照着说一句假话「生产任务单 1 张，共 0 行明细」；
- 拖进格式页又因为 `.pdf` 在 `_SCAN_SUFFIXES` 里，被当手写料单渲成 PNG 送去打视觉模型。

三条路全错，而且没有一条会报错——都是「假成功」。

四档与判据（阈值全在 `config/dwg.yaml` 的 `pdf_classify` 段，铁律 4）
--------------------------------------------------------------------
- `pdf_scan`：整页就是一张图片，没有矢量图元。走既有的扫描件口径（恒人工核对）。
- `pdf_scan_marked`：**一张扫描图上描了几条线**。这一档是 2026-09-14 实测逼出来的——
  造这种样本喂给「有矢量就当图纸」的判据，转出来的 DXF **只有那几条描线，图纸本身
  （在位图里）静默丢光**，而用户拿到一个看着成功的 DXF。同 `raster_underlay` 2026-09-13
  修掉的那类假成功，不单列一档就会重犯。
- `pdf_vector`：真矢量图纸，可以转 CAD。
- `pdf_text`：文字为主、矢量图元寥寥（合同、报价单、报表）。维持原样走文本解析器。

为什么用 pdfium 不用 pdfplumber
-------------------------------
只数对象类型，pdfium 直接问页面对象表：真实的 11.5MB 矢量 PDF（240747 个顶层对象）
**0.12 秒**数完；同一份文件上 `detect_format` 现在的 `extract_text()` 要 **89 秒**。
pdfium 是 pdfplumber 已有的依赖（`pypdfium2`），不新增第三方。

**pdfium 不应用 `/Rotate`**（pdfplumber 会）。本模块只数个数与面积比，不受影响；
读坐标的那一侧见 `bll/dwg/pdf_vector.py`，那里显式处理了页面旋转。

零 Qt、不读库、不联网（铁律 9）。读不出一律如实说，不猜（铁律 3/6）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

#: 判据缺省值。
#: `vector_seg_floor` 数的是**路径分段总数**不是对象数——2026-09-14 把手上 40 份 PDF
#: 全量量了一遍，两类之间有一道很宽的沟：
#:   合同 / 报表 / 价目表这一侧最高 272（加工承揽合同样张），金昌达合同 244、ReportServer 285；
#:   真图纸这一侧最低 890（真实加工图的一个 A4 图幅），往上 2371 / 23790 / 63 万 / 182 万。
#: 取 500 落在沟里。用对象数分不开：ReportServer 141 个 path，而我们自己的编号图只有 150 个。
#: `raster_warn_cover` 不改判定，只决定要不要在说明里提醒「有一部分画在位图里，转不过去」。
_DEFAULTS: dict = {
    "scan_cover_floor": 0.8,      # 单张图片盖住页面这么多面积，就按「整页是图」算
    "vector_seg_floor": 500,      # 路径分段总数到这个数才敢叫图纸
    "marked_min_paths": 1,        # 扫描件上有这么多条矢量线就单列「描过线」那一档
    "raster_warn_cover": 0.15,    # 判成图纸但页面上还有这么大的图片：说明里点名
    "min_convertible_segs": 50,   # 低于这个分段数连「转出来是什么」都谈不上，直接拒
    # 「这一页的字是画成线条的」（2026-11-08，`outlined_text`）：三条一起才算，见那个函数的说明
    "outline_min_filled": 3000,
    "outline_per_char": 20,
    "outline_fill_share": 0.8,
}

#: 四档的中文名（界面直接用；铁律 5：纯文字）
KIND_ZH = {
    "pdf_vector": "矢量图纸",
    "pdf_scan_marked": "扫描图上描过线",
    "pdf_scan": "扫描件",
    "pdf_text": "文字版 PDF",
}


@dataclass
class PdfKind:
    """一份 PDF 的判定结果。`say` 是可以直接贴到界面上的中文（铁律 6）。"""

    kind: str = "pdf_text"
    counts: dict = field(default_factory=dict)      # {"text":n,"path":n,"image":n,"form":n,"other":n}
    segments: int = 0                               # 路径分段总数（判图纸看的就是它）
    image_cover: float = 0.0                        # 最大图片对象盖住页面的面积比
    page_count: int = 0
    page_pt: tuple[float, float] = (0.0, 0.0)
    rotation: int = 0
    say: str = ""
    error: str = ""                                 # 打不开时的中文原因

    @property
    def zh(self) -> str:
        return KIND_ZH.get(self.kind, self.kind)

    @property
    def convertible(self) -> bool:
        """能不能转 CAD。扫描件与「扫描图上描过线」一律不能——它们的内容在位图里，
        转出来只会是一张缺了主体的空图（假成功比转不了糟）。"""
        return self.kind in ("pdf_vector", "pdf_text") and not self.error


def load_params(overrides: dict | None = None) -> dict:
    """缺省 ← `config/dwg.yaml` 的 `pdf_classify` 段 ← 调用方 overrides。
    配置里写坏了用缺省，不让一格配置拖垮判定。读法只此一份：`geom.dwg_params`（2026-10-04 第五波 W21）。"""
    from bll.dwg.geom import dwg_params

    return dwg_params("pdf_classify", _DEFAULTS, overrides)


def classify_pdf(pdf_path: str | Path, *, page_no: int = 1,
                 params: dict | None = None) -> PdfKind:
    """看一页 PDF 是哪一档。`page_no` 从 1 起。打不开返回 kind='pdf_text' 且 error 非空
    （**不假装它是图纸**；文本那条路是既有的兜底，最保守）。"""
    import ctypes

    p = Path(str(pdf_path))
    if not p.is_file():
        return PdfKind(error=f"找不到文件：{p.name}")
    try:
        import pypdfium2 as pdfium
        import pypdfium2.raw as raw
    except ImportError:
        return PdfKind(error="这台机器缺少 pypdfium2，判不出这份 PDF 是不是图纸。")

    cfg = load_params(params)
    from bll import pdfium_guard

    counts = {"text": 0, "path": 0, "image": 0, "form": 0, "other": 0, "segments": 0}
    cover = 0.0
    n_pages, pw, ph, rotation = 0, 0.0, 0.0, 0
    left, bottom = ctypes.c_float(), ctypes.c_float()
    right, top = ctypes.c_float(), ctypes.c_float()

    def walk(obj) -> None:
        nonlocal cover
        kind = raw.FPDFPageObj_GetType(obj)
        if kind == raw.FPDF_PAGEOBJ_PATH:
            counts["path"] += 1
            counts["segments"] += raw.FPDFPath_CountSegments(obj)
        elif kind == raw.FPDF_PAGEOBJ_TEXT:
            counts["text"] += 1
        elif kind == raw.FPDF_PAGEOBJ_IMAGE:
            counts["image"] += 1
            if raw.FPDFPageObj_GetBounds(obj, ctypes.byref(left), ctypes.byref(bottom),
                                         ctypes.byref(right), ctypes.byref(top)):
                w = abs(right.value - left.value)
                h = abs(top.value - bottom.value)
                cover = max(cover, (w * h) / area)
        elif kind == raw.FPDF_PAGEOBJ_FORM:
            counts["form"] += 1
            for i in range(raw.FPDFFormObj_CountObjects(obj)):
                walk(raw.FPDFFormObj_GetObject(obj, i))
        else:
            counts["other"] += 1

    open_exc = fail = None
    area = 1.0
    # pdfium 不是线程安全的：开、数、关都在锁里（bll/pdfium_guard）；对象多的页数到一半放一下
    with pdfium_guard.held():
        try:
            doc = pdfium.PdfDocument(str(p))
        except Exception as exc:            # noqa: BLE001 - 坏 PDF 说人话，不抛（下面说）
            doc, open_exc = None, exc
        if doc is not None:
            try:
                n_pages = len(doc)
                if n_pages:
                    idx = max(0, min(int(page_no) - 1, n_pages - 1))
                    page = doc[idx]
                    pw, ph = float(page.get_width()), float(page.get_height())
                    rotation = int(raw.FPDFPage_GetRotation(page.raw))
                    area = pw * ph or 1.0
                    for i in range(raw.FPDFPage_CountObjects(page.raw)):
                        walk(raw.FPDFPage_GetObject(page.raw, i))
                        if not i & 0x3FF:
                            pdfium_guard.breathe()
            except Exception as exc:        # noqa: BLE001 - 细节进日志，界面给人话（下面说）
                fail = exc
            finally:
                pdfium_guard.close_quietly(doc)
    if open_exc is not None:
        # 异常类名只进日志（铁律 6）。原先这句把 `PdfiumError` 直接印给用户看，
        # 而且不管什么原因都说「可能已损坏」——有打开口令的 PDF 最常见，说损坏会让人
        # 去修一份根本没坏的文件（2026-09-16 审出来的）。
        import sys as _sys

        print(f"[pdf_classify] 打不开 {p}: {open_exc!r}", file=_sys.stderr, flush=True)
        text = str(open_exc).lower()
        if "password" in text or "encrypt" in text:
            # 2026-09-28 铁律 12：只说原因，「先用 Acrobat / WPS 去掉口令再放进来」那半句删了
            return PdfKind(error="这份 PDF 有打开口令，读不了。")
        return PdfKind(error="这份 PDF 打不开——可能没传完、已损坏，或者加了打开口令。")
    if fail is not None:
        import sys

        print(f"[pdf_classify] {p.name} 判定异常: {fail!r}", file=sys.stderr, flush=True)
        return PdfKind(error="读这份 PDF 的时候出错了，先按文字版处理。")
    if n_pages == 0:
        return PdfKind(error="这份 PDF 一页都没有。")

    vectors = counts["path"] + counts["form"]
    kind = _decide(counts, vectors, cover, cfg)
    out = PdfKind(kind=kind, counts=counts, segments=counts["segments"],
                  image_cover=round(cover, 4),
                  page_count=n_pages, page_pt=(round(pw, 2), round(ph, 2)),
                  rotation=rotation)
    out.say = _say(out, cfg)
    return out


@dataclass
class PageStats:
    """一页上的东西（`page_stats`）：单张图片最多盖住多少面积、填充路径与只描线的路径各多少分段。"""

    cover: float = 0.0
    filled: int = 0           # 有填充的路径对象的分段数（字画成线条时几乎全在这里：一个字就是一块填充的轮廓）
    stroked: int = 0          # 只描线、不填充的路径对象的分段数（图纸的线、表格线）


def image_cover_of_pages(pdf_path: str | Path, pages) -> dict[int, float]:
    """这几页各被**单张**图片盖住多少面积（页码从 1 起，一次开文档）。

    给 `bll/formats/content._read_pdf` 逐页判「这一页是不是扫描页」用：`classify_pdf`
    只看一页，而那边要按页分流，逐页重开文档不值当。判据与 `_decide` 里那条
    `cover >= scan_cover_floor` 是同一个数，**别在调用方另写一个阈值**。

    读不了就返回空 dict（判不出时调用方照旧按字数判，最保守）。
    """
    return {no: st.cover for no, st in page_stats(pdf_path, pages).items()}


def page_stats(pdf_path: str | Path, pages) -> dict[int, PageStats]:
    """这几页各自的 `PageStats`（页码从 1 起，一次开文档）。读不了就返回空 dict（调用方照旧按字数判，最保守）。

    2026-11-08 从 `image_cover_of_pages` 扩出来：同一趟顺手数填充路径与描线路径的分段，
    `outlined_text` 拿它认「这一页的字是画成线条的」。只问每个路径对象的绘制方式与分段数，不逐段走，
    南玻那页 12.5 万段也只是几百个对象。"""
    import ctypes

    p = Path(str(pdf_path))
    want = sorted({int(n) for n in pages})
    if not want or not p.is_file():
        return {}
    try:
        import pypdfium2 as pdfium
        import pypdfium2.raw as raw
    except ImportError:
        return {}
    from bll import pdfium_guard

    # pdfium 不是线程安全的：开、每一页、关各在锁里一段（bll/pdfium_guard），段与段之间放手
    open_exc = None
    with pdfium_guard.held():
        try:
            doc = pdfium.PdfDocument(str(p))
        except Exception as exc:            # noqa: BLE001 - 细节进日志，判不出就算了（下面说）
            doc, open_exc = None, exc
    if doc is None:
        import sys as _sys

        print(f"[pdf_classify] 打不开 {p}: {open_exc!r}", file=_sys.stderr, flush=True)
        return {}
    out: dict[int, PageStats] = {}
    left, bottom = ctypes.c_float(), ctypes.c_float()
    right, top = ctypes.c_float(), ctypes.c_float()
    fill_mode, stroke = ctypes.c_int(0), ctypes.c_int(0)
    fail = None
    try:
        with pdfium_guard.held():
            total = len(doc)
        for no in want:
            if not 1 <= no <= total:
                continue
            with pdfium_guard.held():       # 一页一段
                page = doc[no - 1]
                try:
                    area = (float(page.get_width()) * float(page.get_height())) or 1.0
                    st = PageStats()

                    def walk(obj) -> None:
                        kind = raw.FPDFPageObj_GetType(obj)
                        if kind == raw.FPDF_PAGEOBJ_IMAGE:
                            if raw.FPDFPageObj_GetBounds(obj, ctypes.byref(left), ctypes.byref(bottom),
                                                         ctypes.byref(right), ctypes.byref(top)):
                                w = abs(right.value - left.value)
                                h = abs(top.value - bottom.value)
                                st.cover = max(st.cover, (w * h) / area)
                        elif kind == raw.FPDF_PAGEOBJ_PATH:
                            segs = max(0, int(raw.FPDFPath_CountSegments(obj)))
                            fill_mode.value = stroke.value = 0
                            raw.FPDFPath_GetDrawMode(obj, ctypes.byref(fill_mode), ctypes.byref(stroke))
                            if fill_mode.value:
                                st.filled += segs
                            else:
                                st.stroked += segs
                        elif kind == raw.FPDF_PAGEOBJ_FORM:
                            for k in range(raw.FPDFFormObj_CountObjects(obj)):
                                walk(raw.FPDFFormObj_GetObject(obj, k))

                    for i in range(raw.FPDFPage_CountObjects(page.raw)):
                        walk(raw.FPDFPage_GetObject(page.raw, i))
                        if not i & 0x3FF:
                            pdfium_guard.breathe()
                    st.cover = round(st.cover, 4)
                    out[no] = st
                finally:
                    page.close()
    except Exception as exc:                # noqa: BLE001 - 同上，判不出不抛
        fail = exc
    finally:
        with pdfium_guard.held():
            pdfium_guard.close_quietly(doc)
    if fail is not None:
        import sys as _sys

        print(f"[pdf_classify] {p.name} 逐页量页面出错: {fail!r}", file=_sys.stderr, flush=True)
    return out


def outlined_text(stats: PageStats, chars: int, params: dict | None = None) -> bool:
    """这一页的字是不是画成线条的（「文字转了曲线」：有的 ERP、打印驱动把字存成一块块填充的轮廓，没有文字层）。

    2026-11-08 锦绣前程桶里南玻那份生产加工单查出来的：第 1 页文字层只有一行 64 字的批注，正文（项目名称、产品描述、
    订单说明七条）是 12.5 万段填充路径画的。读法按「有文字层」把它当文字页，整页正文一个字没进来；整份又因为
    路径分段过了 500 被判成「矢量图纸」。三条一起才算（`dwg.yaml` 的 `pdf_classify.outline_*`）：
    填充分段不少于 `outline_min_filled`、不少于文字层字数的 `outline_per_char` 倍、占全部路径分段的
    `outline_fill_share` 以上。真图纸是描线为主（填充 0～308 段），带一个复杂矢量 logo 的合同过不了第二条。"""
    cfg = load_params(params)
    total = stats.filled + stats.stroked
    if not total or stats.filled < int(cfg["outline_min_filled"]):
        return False
    if stats.filled < float(cfg["outline_per_char"]) * max(0, int(chars)):
        return False
    return stats.filled / total >= float(cfg["outline_fill_share"])


def _decide(counts: dict, vectors: int, cover: float, cfg: dict) -> str:
    if cover >= cfg["scan_cover_floor"]:
        # 整页被一张图盖住：图纸内容在位图里，矢量只可能是别人后来描的几条线
        return "pdf_scan_marked" if vectors >= cfg["marked_min_paths"] else "pdf_scan"
    if counts["segments"] >= cfg["vector_seg_floor"]:
        return "pdf_vector"
    if counts["text"] > 0:
        return "pdf_text"
    return "pdf_scan"


def _say(kind: PdfKind, cfg: dict) -> str:
    c = kind.counts
    tail = (f"（第 1 页：路径分段 {kind.segments} 段、矢量对象 {c['path'] + c['form']} 个、"
            f"文字 {c['text']} 个、图片 {c['image']} 张，共 {kind.page_count} 页）")
    raster = ""
    if kind.kind in ("pdf_vector", "pdf_text") and kind.image_cover >= cfg["raster_warn_cover"]:
        raster = (f"　注意：这一页还有一张图片盖住了 {kind.image_cover:.0%} 的版面，"
                  "画在图片里的那部分转不过去，转出来会缺。")
    if kind.kind == "pdf_vector":
        return f"这是一份矢量图纸，可以转成 CAD。{tail}{raster}"
    if kind.kind == "pdf_scan_marked":
        # 铁律 12：只说为什么转不了，「请用整理页的扫描件那条路人工核对」那句指路删了
        return ("这份 PDF 是一张扫描图上描了几条线：图纸本身是图片，转出来只会有那几条描线，"
                f"图纸内容一条都拿不到。{tail}")
    if kind.kind == "pdf_scan":
        return f"这是扫描件（整页就是一张图片），没有矢量图元，转不了 CAD。{tail}"
    if kind.segments >= cfg["min_convertible_segs"]:
        return (f"这看着不像图纸（路径分段只有 {kind.segments} 段，图纸一般在 "
                f"{cfg['vector_seg_floor']} 段以上），更像合同 / 报价单 / 报表。"
                f"要转也能转，转出来就是这些线条本身。{tail}{raster}")
    return (f"这是文字版 PDF，几乎没有矢量图元（只有 {kind.segments} 段），转成 CAD "
            f"没有内容。{tail}")


def can_convert(pdf_path: str | Path, *, page_no: int = 1,
                params: dict | None = None) -> tuple[bool, str]:
    """「这份 PDF 转不转得了 CAD、为什么」——给界面置灰与 tooltip 用（erpf-5f 2026-09-14 要的）。

    返回 (能不能转, 中文理由)。**转不了时理由一定非空**，不返回空路径了事。
    """
    kind = classify_pdf(pdf_path, page_no=page_no, params=params)
    if kind.error:
        return False, kind.error
    cfg = load_params(params)
    if kind.kind in ("pdf_scan", "pdf_scan_marked"):
        return False, kind.say
    if kind.segments < cfg["min_convertible_segs"]:
        return False, kind.say
    return True, kind.say

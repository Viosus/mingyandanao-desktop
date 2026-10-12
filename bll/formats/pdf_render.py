"""应用内 PDF 预览的渲染与查找：pdfium 渲页成 RGB 字节、按文字找矩形（2026-10-12，人性化改动第 4 条）。

定位
----
预览窗（`ui/widgets/doc_viewer.py`）2026-10-12 起不再走 Qt 自带的 QtPdf——那套**没有旋转、没有页坐标 API**，
Win7 版（PySide2）又根本没有它，只能退回系统程序。这里用 pypdfium2 把一页渲成 RGB 字节、把要点亮的那串字
找成几个矩形，交给界面那边画在 QGraphicsView 上。**纯 bll：零 Qt**，只回字节与元组（照 `pdf_rotate.preview_png`
的写法）；pdfium 两份安装包都带着，Win7 版从此也有应用内 PDF 预览与点亮。

口径
----
- **一个字节都不写**：这里只有开、渲、找、关。核对看的多半是客户回传的签章件，2026-09-20 用户点名
  「这个高亮不能修改 pdf，只能是暂时的高亮」。`tests/test_pdf_highlight_readonly.py` 扫这份文件里不许出现
  存盘 / 改角度 / 写注释那几个名字，预览前后 sha256 相同。
- **每一句 pdfium 都在 `pdfium_guard.held()` 里**（文件头的那一套规矩：pdfium 不是线程安全的，两个线程同时碰
  进程直接没了）。页、文字页、查找器、文档都在锁里**显式关**，不交给垃圾回收；锁里不发信号、不调回调。
  渲染走 `pdfium_guard.render_pil`（分步渲染、两步之间让锁），`tobytes()` 在锁外做。
  `tests/test_pdfium_guard_audit.py` 静态扫 `activity/ bll/ ui/`，`tests/test_pdf_render.py` 再把 raw 函数
  包一层在运行时查一遍。
- **渲染在界面之外的线程上跑**（`doc_viewer._RenderWorker`），界面线程只拿结果；这里的函数本身不管线程，
  `PageRenderer` 一个实例只给一条线程用。
- 上限与缺省在 `config/formats.yaml` 的 `preview:` 段（铁律 4），代码层 `PREVIEW_DEFAULTS` 同一份缺省
  ——升级上来的机器读不到新增段（装机那天铺的那份 formats.yaml 不与模板合并）。
- 坐标：`find` 回的矩形是**这一页显示出来的样子**上的坐标（点，原点左上、y 向下，`/Rotate` 已经算进去），
  与 `render(scale=1)` 出来的那张图逐点对得上——界面那边一页一个项、局部坐标就是页点，矩形直接摆。
  映射用 pdfium 自己的 `FPDF_PageToDevice`（它会把 CropBox 偏移、`/Rotate` 一起算），设备尺寸放大一百倍再
  除回来，保住两位小数（那个接口只回整数）。
- 读不出、缺库都如实回中文（铁律 3 / 6）；异常原文只进 stderr。

踩坑
----
- `FPDF_GetPageSizeByIndexF` 不加载页，380 页的任务单也只要几毫秒；`doc.get_page_size` 是 pypdfium2 5 才有的
  名字，Win7 那套装的版本不一定有，所以直接调 raw。
- pypdfium2 的 `PdfTextSearcher` 要 `close()`（`FPDFText_FindClose`），不关的话 finalizer 会在随便哪个线程、
  锁外跑——运行时审计逮得到。
"""

from __future__ import annotations

import ctypes
import sys
import threading
from pathlib import Path

#: 缺 pypdfium2 时给人看的那句（`available()`）。调用方照它退回系统程序。
MISSING_LIB = "这台机器缺少 PDF 渲染库，改用系统程序打开。"

#: `config/formats.yaml` 的 `preview:` 段读不到时的缺省（两处必须同值，`tests/test_pdf_render.py` 钉着）。
PREVIEW_DEFAULTS = {
    "max_render_px": 3000,      # 一页渲出来最长边最多多少像素（再放大就只是把像素放大）
    "render_boost": 1.5,        # 按视图比例 × 屏幕像素比再乘这个数渲，字边才不糊
    "page_cache": 8,            # 最多留几页渲好的图在内存里（一页 A4 按 3000px 约 25 MB）
    "pen_default_px": 3,        # 画笔缺省几像素宽（屏幕像素，任何缩放下都写得了字）
    "pen_max_px": 12,           # 画笔最粗几像素
}


def _log(msg: str) -> None:
    print(f"[pdf_render] {msg}", file=sys.stderr, flush=True)


def preview_settings() -> dict:
    """`preview:` 那一段，逐键读、坏值退回缺省（铁律 4：限值不进代码，但代码层有同一份缺省）。"""
    try:
        from bll.config import load_formats_config

        raw = (load_formats_config() or {}).get("preview") or {}
    except Exception:  # noqa: BLE001 - 配置读不出就按缺省，预览不该因此打不开
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    out = dict(PREVIEW_DEFAULTS)
    out["max_render_px"] = _int_in(raw.get("max_render_px"), PREVIEW_DEFAULTS["max_render_px"], 600, 12000)
    out["render_boost"] = _float_in(raw.get("render_boost"), PREVIEW_DEFAULTS["render_boost"], 1.0, 3.0)
    out["page_cache"] = _int_in(raw.get("page_cache"), PREVIEW_DEFAULTS["page_cache"], 2, 64)
    out["pen_default_px"] = _int_in(raw.get("pen_default_px"), PREVIEW_DEFAULTS["pen_default_px"], 1, 64)
    out["pen_max_px"] = _int_in(raw.get("pen_max_px"), PREVIEW_DEFAULTS["pen_max_px"], 1, 64)
    if out["pen_default_px"] > out["pen_max_px"]:
        out["pen_default_px"] = out["pen_max_px"]
    return out


def _int_in(value, default: int, lo: int, hi: int) -> int:
    try:
        got = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if isinstance(value, bool):
        return default
    return max(lo, min(hi, got))


def _float_in(value, default: float, lo: float, hi: float) -> float:
    try:
        got = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if isinstance(value, bool) or got != got:          # NaN 也退回缺省
        return default
    return max(lo, min(hi, got))


def available() -> tuple[bool, str]:
    """这台机器有没有 pypdfium2。没有时第二格是给人看的那句（细节进 stderr，铁律 6）。"""
    try:
        import pypdfium2  # noqa: F401
    except ImportError as exc:
        _log(f"没有 pypdfium2，预览走降级路径：{exc!r}")
        return False, MISSING_LIB
    return True, ""


def open_info(path: str | Path) -> tuple[list, str]:
    """逐页尺寸（点，`/Rotate` 已算进去）。返回 (尺寸列表 [(宽, 高)…], 中文说明)；读不出时列表为空。

    不加载任何一页（`FPDF_GetPageSizeByIndexF`），几百页也只要几毫秒。
    """
    p = Path(str(path or ""))
    if not p.is_file():
        return [], f"文件已经不在了：{p}"
    try:
        import pypdfium2 as pdfium
        import pypdfium2.raw as pdfium_c
    except ImportError:
        return [], MISSING_LIB
    from bll import pdfium_guard

    sizes: list = []
    open_exc = None
    with pdfium_guard.held():
        try:
            doc = pdfium.PdfDocument(str(p))
        except Exception as exc:  # noqa: BLE001 - 细节进日志
            doc, open_exc = None, exc
        if doc is not None:
            try:
                total = len(doc)
                for i in range(total):
                    size = pdfium_c.FS_SIZEF()
                    if pdfium_c.FPDF_GetPageSizeByIndexF(doc.raw, i, ctypes.byref(size)):
                        sizes.append((max(1.0, float(size.width)), max(1.0, float(size.height))))
                    else:
                        sizes.append((595.0, 842.0))         # 读不出尺寸的那一页先按 A4 占位，渲出来再说
                    if i % 64 == 63:
                        pdfium_guard.breathe()
            finally:
                pdfium_guard.close_quietly(doc)
    if open_exc is not None:
        _log(f"打不开 {p}: {open_exc!r}")
        return [], f"读不出 {p.name} 的内容（可能不是有效的 PDF，或文件已损坏）。"
    if not sizes:
        return [], f"{p.name} 一页都没有。"
    return sizes, ""


def _page_to_device(page, width: float, height: float, left: float, bottom: float,
                    right: float, top: float) -> tuple:
    """文字矩形（页用户坐标，y 向上）→ 这一页显示出来的坐标（点，原点左上、y 向下）。

    `FPDF_PageToDevice` 只回整数，设备尺寸先放大一百倍、算完再除回来。四个角都映一遍再取外接框
    ——页转过 90 度时左上角不再是左上角。**只从 `held()` 里调**（`find` 里），自己再拿一次锁是可重入的保险。
    """
    import pypdfium2.raw as pdfium_c

    from bll import pdfium_guard

    with pdfium_guard.held():
        sx, sy = max(1, int(round(width * 100))), max(1, int(round(height * 100)))
        xs: list = []
        ys: list = []
        for px, py in ((left, top), (right, top), (left, bottom), (right, bottom)):
            dx, dy = ctypes.c_int(), ctypes.c_int()
            pdfium_c.FPDF_PageToDevice(page.raw, 0, 0, sx, sy, 0, float(px), float(py),
                                       ctypes.byref(dx), ctypes.byref(dy))
            xs.append(dx.value / 100.0)
            ys.append(dy.value / 100.0)
    x0, y0 = min(xs), min(ys)
    return (x0, y0, max(xs) - x0, max(ys) - y0)


class PageRenderer:
    """一份 PDF 的渲染器：开着文档，按页渲、按页找。**一个实例只给一条线程用**，用完 `close()`。"""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(str(path))
        self._doc = None
        self._lock = threading.RLock()
        self._closed = False

    @property
    def path(self) -> Path:
        return self._path

    def _ensure(self):
        """打开文档（只开一次）。**必须在 `pdfium_guard.held()` 里调**。打不开抛 OSError（中文原因）。"""
        if self._closed:
            raise OSError("这份 PDF 的渲染器已经关掉了。")
        if self._doc is None:
            try:
                import pypdfium2 as pdfium
            except ImportError:
                raise OSError(MISSING_LIB) from None
            if not self._path.is_file():
                raise OSError(f"文件已经不在了：{self._path}")
            from bll import pdfium_guard

            # 调用方已经在锁里了（可重入）；这里再拿一次，静态审计按方法名认不出「只从锁里调」
            with pdfium_guard.held():
                try:
                    self._doc = pdfium.PdfDocument(str(self._path))
                except Exception as exc:  # noqa: BLE001
                    _log(f"打不开 {self._path}: {exc!r}")
                    raise OSError(f"读不出 {self._path.name} 的内容"
                                  "（可能不是有效的 PDF，或文件已损坏）。") from None
        return self._doc

    def page_count(self) -> int:
        from bll import pdfium_guard

        with self._lock, pdfium_guard.held():
            return len(self._ensure())

    def render(self, index: int, scale: float, rotation: int = 0) -> tuple:
        """渲第 `index` 页（0 起）。返回 (RGB 字节, 宽, 高, 每行字节数)；超出页数回 None。

        `scale` 是「每点几像素」；`rotation` 是在页本来的 `/Rotate` 之上再转的度数（0 / 90 / 180 / 270），
        预览窗自己在视图里转、传 0。
        """
        from bll import pdfium_guard

        scale = max(0.05, float(scale))
        rotation = int(rotation) % 360
        if rotation not in (0, 90, 180, 270):
            rotation = 0
        with self._lock:
            with pdfium_guard.held():
                doc = self._ensure()
                if not 0 <= int(index) < len(doc):
                    return None
                page = doc[int(index)]
                try:
                    image = pdfium_guard.render_pil(page, scale=scale, rotation=rotation)
                finally:
                    pdfium_guard.close_quietly(page)
        # 锁外：PIL 那一侧的事（pdfium 内存已经脱开，`render_pil` 保证）
        if image.mode != "RGB":
            image = image.convert("RGB")
        width, height = image.size
        return image.tobytes(), int(width), int(height), int(width) * 3

    def find(self, index: int, needle: str) -> tuple:
        """在第 `index` 页（0 起）找 `needle`。返回 (几处, [(x, y, 宽, 高)…])，坐标见文件头。

        找不到是正常结果 (0, [])，不是错误；超出页数也回 (0, [])。
        """
        from bll import pdfium_guard

        needle = str(needle or "")
        if not needle.strip():
            return 0, []
        matches = 0
        rects: list = []
        with self._lock:
            with pdfium_guard.held():
                doc = self._ensure()
                if not 0 <= int(index) < len(doc):
                    return 0, []
                page = doc[int(index)]
                try:
                    width, height = float(page.get_width()), float(page.get_height())
                    textpage = page.get_textpage()
                    try:
                        searcher = textpage.search(needle)
                        try:
                            while True:
                                got = searcher.get_next()
                                if got is None:
                                    break
                                start, count = int(got[0]), int(got[1])
                                matches += 1
                                n = int(textpage.count_rects(start, count))
                                for k in range(n):
                                    left, bottom, right, top = textpage.get_rect(k)
                                    rects.append(_page_to_device(page, width, height,
                                                                 float(left), float(bottom),
                                                                 float(right), float(top)))
                                if matches % 32 == 0:
                                    pdfium_guard.breathe()
                        finally:
                            pdfium_guard.close_quietly(searcher)
                    finally:
                        pdfium_guard.close_quietly(textpage)
                finally:
                    pdfium_guard.close_quietly(page)
        return matches, rects

    def close(self) -> None:
        """关掉文档（可重复调）。在锁里关，不交给垃圾回收。"""
        from bll import pdfium_guard

        with self._lock:
            self._closed = True
            doc, self._doc = self._doc, None
            if doc is not None:
                with pdfium_guard.held():
                    pdfium_guard.close_quietly(doc)

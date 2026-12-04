"""车间草稿本：把对上的那几页图纸出成页图（PNG）（2026-12-02）。

`render_pages(文件, 它的页索引, 要哪几页)` 只出点名的那几页——一张任务单多半只用得到 59 张小图里的两三张，
整份出一遍是把最贵的那一步白做几十遍。页图交给 `pages.keep_local`（按内容的 sha256 寻址）：同一页图被几张
任务单用到、隔几天再出一遍，都是同一张，不重复存、不重复传。

三种文件
----
- **DWG / DXF**：`to_pdf.render_pdf(only=这几页)` 先出一份只有这几页的临时 PDF（分页、裁切、中文字体都是那边现成的），
  再用 pdfium 渲成 PNG。**页序要对得上索引**：索引是照 `to_pdf._pages_of` 编的页号，这里拿 `render_pdf` 这一次真用的
  分页（哪一种、一共几页、画的这几页各叫什么）和索引记的逐项核一遍；对不上（读法或配置改过、缓存旧了）**一页都不出**，
  把那份索引缓存丢掉（下一次重读）——出错一页，工人照着做的就是另一张图。
- **PDF**（矢量图纸、文字版、扫描件）：直接渲原件的那几页，原件一个字节不动。
- **图片**：照 EXIF 摆正、转成 PNG，长边超过上限就缩。

口径
----
- 清晰度 `shop.yaml` 的 `render.drawing_dpi`，最长边不超过 `render.max_px`（超了按比例缩）；页的宽高记的是点
  （PDF 页就是它本来的大小；图片按出图的清晰度折成点），笔迹的坐标照它。
- **停下来不留半截**：按了停止、哪一页没出成，一张页图都不留、交回空的；临时文件放 `<data_root>/cache/shop/tmp/`，用完就删。
- 每一句 pypdfium2 都在 `pdfium_guard.held()` 里，开、每一页、关各一段；PNG 编码、存文件在锁外。
- 交回 `({页号: DrawingPageOut}, 那一句)`：出成了，页都在字典里，那一句是出图时要说的事（这台电脑没有中文字体、
  整张图排成了一页……多半是空的）；没出成，字典是空的，那一句是原因。永不抛。

纯 bll、零 Qt、不落库。
"""

from __future__ import annotations

import io
import logging
import os
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from bll.shop import drawing_index as dx
from bll.shop import pages

STOPPED = "已停下，这一次没有出图纸页。"
NO_SUCH_PAGE = "这份图纸一共 {total} 页，没有第 {pages} 页。"
NOT_READ = "这份图纸没读出来，出不了页图。"
PLAN_CHANGED = "这份图纸的分页和读它的时候对不上了，这一次没有出图纸页。"
CANNOT_RENDER = "图纸页没渲出来。"
BAD_IMAGE = "这张图片打不开（格式损坏，或者根本不是图片）。"

log = logging.getLogger(__name__)


class _Stop(Exception):
    """出图途中人按了停止。"""


@dataclass
class DrawingPageOut:
    """出好的一页图纸。"""

    page_no: int            # 索引里的第几页（从 1 数）
    sha: str                # 页图的 sha256（`pages.keep_local` 留的底）
    w: float                # 页宽（点）
    h: float                # 页高（点）
    px: tuple               # 图的像素 (宽, 高)


def _tmp_dir() -> Path:
    from bll.config import data_path

    path = data_path("cache", "shop", "tmp") / f"{os.getpid()}-{uuid.uuid4().hex[:12]}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _scale(w: float, h: float, dpi: int, max_px: int) -> float:
    """每点几像素：照清晰度；最长边超过上限就缩到上限。"""
    scale = float(dpi) / 72.0
    longest = max(float(w), float(h), 1.0)
    if longest * scale > max_px:
        scale = float(max_px) / longest
    return max(scale, 0.05)


def _png(image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _pdf_pages(pdf_path: Path, numbers: list, dpi: int, max_px: int, should_stop, progress) -> list:
    """把一份 PDF 的几页（页号从 1 数）渲成 PNG：[(宽点, 高点, (像素宽, 像素高), PNG 字节)…]，照 `numbers` 的先后。
    打不开、没有那一页抛 OSError（中文原因），停了抛 `_Stop`。"""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        raise OSError(dx.NO_PDFIUM) from None
    from bll import pdfium_guard

    open_exc = None
    with pdfium_guard.held():
        try:
            doc = pdfium.PdfDocument(str(pdf_path))
        except Exception as exc:  # noqa: BLE001 - 细节进日志
            doc, open_exc = None, exc
    if doc is None:
        log.warning("车间：PDF 打不开 %s：%r", pdf_path, open_exc)
        raise OSError(dx.PDF_BROKEN)
    out: list = []
    try:
        with pdfium_guard.held():
            total = len(doc)
        bad = [n for n in numbers if not 1 <= n <= total]
        if bad:
            raise OSError(NO_SUCH_PAGE.format(total=total, pages="、".join(str(n) for n in bad)))
        for i, n in enumerate(numbers, start=1):
            if dx.stop_requested(should_stop):
                raise _Stop()
            dx.say(progress, f"正在出图纸页：第 {i} / {len(numbers)} 页……")
            with pdfium_guard.held():     # 开页一段、渲染一段
                page = doc[n - 1]
            with pdfium_guard.held():
                try:
                    w, h = float(page.get_width()), float(page.get_height())
                    image = pdfium_guard.render_pil(page, scale=_scale(w, h, dpi, max_px))
                finally:
                    page.close()
            if image.mode != "RGB":
                image = image.convert("RGB")
            out.append((w, h, tuple(image.size), _png(image)))
        return out
    finally:
        with pdfium_guard.held():
            pdfium_guard.close_quietly(doc)


def _image_page(path: Path, dpi: int, max_px: int) -> tuple:
    """一张图片 → (宽点, 高点, (像素宽, 像素高), PNG 字节)。打不开抛 OSError（中文原因）。"""
    try:
        from PIL import Image, ImageOps

        with Image.open(str(path)) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im.convert("RGBA")
                flat = Image.new("RGB", rgba.size, "white")     # 透明的地方垫白纸，不让它变成黑底
                flat.paste(rgba, mask=rgba.split()[-1])
                im = flat
            elif im.mode != "RGB":
                im = im.convert("RGB")
            if max(im.size) > max_px:
                im.thumbnail((max_px, max_px), Image.LANCZOS)
            size = tuple(im.size)
            data = _png(im)
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面只有那一句
        log.warning("车间：图片读不了 %s：%r", path, exc)
        raise OSError(BAD_IMAGE) from None
    return size[0] * 72.0 / dpi, size[1] * 72.0 / dpi, size, data


def _same_plan(index, res, wanted: list) -> bool:
    """`render_pdf` 这一次真用的分页，是不是索引编页号时的那一份。"""
    if res.mode != index.mode or res.page_total != len(index.pages):
        return False
    if list(res.page_nos) != wanted or len(res.titles) != len(wanted):
        return False
    if index.mode == dx.MODE_WHOLE:         # 整张一页：页名是照文件名起的，没有图上的名字可核
        return True
    return all(title == index.pages[n - 1].title for title, n in zip(res.titles, wanted))


def _drawing_pages(path: Path, index, wanted: list, dpi: int, max_px: int, should_stop, progress) -> tuple:
    """DWG / DXF 的几页：先出只有这几页的临时 PDF，再渲。交回 ([…同 `_pdf_pages`], 出图时要说的事)。"""
    from bll.dwg import to_pdf

    tmp = _tmp_dir()
    try:
        res = to_pdf.render_pdf(path, tmp / "pages.pdf", only=set(wanted), should_stop=should_stop, progress=progress)
        if res.stopped:
            raise _Stop()
        if not res.ok:
            raise OSError(res.note or CANNOT_RENDER)
        if not _same_plan(index, res, wanted):
            dx.forget(index.sha)
            raise OSError(PLAN_CHANGED)
        got = _pdf_pages(Path(res.path), list(range(1, len(wanted) + 1)), dpi, max_px, should_stop, progress)
        return got, "　".join(str(f) for f in res.flags if f)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def render_pages(path, index, page_nos, *, conf=None, should_stop=None, progress=None) -> tuple:
    """把 `index` 这份文件点名的那几页出成页图：({页号: DrawingPageOut}, 那一句)。

    `page_nos`：索引里的页号（从 1 数）；`conf`：`config.settings()` 那一份，不给现读；
    `should_stop` 按了就停、一张都不留；`progress(str)` 报「正在排版 / 正在出图纸页：第 i / n 页」。
    """
    if conf is None:
        from bll.shop.config import settings

        conf = settings()
    dpi, max_px = int(conf["render"]["drawing_dpi"]), int(conf["render"]["max_px"])
    p = Path(str(path))
    if not getattr(index, "ok", False) or not index.pages:
        return {}, getattr(index, "said", "") or NOT_READ
    try:
        wanted = sorted({int(n) for n in page_nos or ()})
    except (TypeError, ValueError):
        wanted = []
    if not wanted:
        return {}, ""
    total = len(index.pages)
    bad = [n for n in wanted if not 1 <= n <= total]
    if bad:
        return {}, NO_SUCH_PAGE.format(total=total, pages="、".join(str(n) for n in bad))
    if not p.is_file():
        return {}, f"找不到文件：{index.name or p.name}"
    said = ""
    try:
        from bll import pdfium_guard

        if index.kind == dx.KIND_DWG:
            got, said = _drawing_pages(p, index, wanted, dpi, max_px, should_stop, progress)
        elif pdfium_guard.is_pdf_file(p):       # 文字版、矢量图纸、扫描件（索引里算图片）都照原件的页渲
            got = _pdf_pages(p, wanted, dpi, max_px, should_stop, progress)
        else:
            if dx.stop_requested(should_stop):
                raise _Stop()
            got = [_image_page(p, dpi, max_px)]
        if dx.stop_requested(should_stop):
            raise _Stop()
        if len(got) != len(wanted):
            return {}, CANNOT_RENDER
        out = {n: DrawingPageOut(page_no=n, sha=pages.keep_local(data), w=round(w, 2), h=round(h, 2), px=size)
               for n, (w, h, size, data) in zip(wanted, got)}
    except _Stop:
        return {}, STOPPED
    except OSError as exc:
        from bll import errtext

        return {}, errtext.said(exc)
    except Exception:  # noqa: BLE001 - 细节进日志，界面只有那一句
        log.exception("车间：出图纸页 %s 失败", p)
        return {}, CANNOT_RENDER
    return out, said

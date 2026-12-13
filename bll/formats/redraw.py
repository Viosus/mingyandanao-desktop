"""对内 / 对外绘图 CAD：读图 → 等人确认 → 照公司库里那一份绘图标准画 DXF（2026-12-02 手画图转绘，2026-12-10 改名并分两份）。

用户：「现在需要手画图转绘CAD的功能，绘制的标准我会发给你……以后会有公司需要以其他标准绘制，所以要留一个口子给公司管理。」
2026-12-10 用户：「整理功能的转 dxf 里加对内绘图和对外绘图」——对内照 `drawing-standard`、对外照 `drawing-standard-out`；
输入都扩成手画图（图片 / 扫描件）、PDF 图纸与 CAD 图纸（DWG / DXF）：不是图片 / PDF 的 CAD 图先经 CAD 通道出第 1 页 PDF 再渲图。

三段（照整理页填单据那条路「填 → 问人 → 落文件」的分法，`any_export.plan_doc_with_layout` / `render_plan`）：
1. `plan_redraw`（慢，放线程）：取这家公司那一份绘图标准（`bll/dwg/draw/company.active`，没有就不做）；框里有图就让视觉模型
   读成参数（`bll/dwg/sketch_read`，读不出不挡路——交回一张空表），没有图就是一张空表（空白起步）。
2. 人在确认窗里对着原图核、改、补（`ui/widgets/redraw_dialog`，判据 `bll/dwg/redraw_review`）；图上读来的数一律待核。
3. `render_redraw`（快，主线程）：参数 + 标准 → `bll/dwg/draw.write`（画完自检，对不上不出文件）→ 登记成导出产物。

准不准只由人确认过的参数说了算：这条路不描像素、不从图上量尺寸；标准里没有的字、参数里没有的数，图上一个都不会多出来。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from bll import clock

#: 整理页第二个框里那两条的键与名字
OPTION = "redraw"
NAME = "对内绘图"
NAME_OUT = "对外绘图"
#: 没配那一份标准的公司点到这一条时那一句（只说原因）
NO_STANDARD_SAID = "这家公司还没有配对内绘图标准。"
NO_OUT_STANDARD_SAID = "这家公司还没有配对外绘图标准。"
#: 队里等人确认时那一格的字、人关掉确认窗时那一句
WAITING_TEXT = "待确认"
CANCELLED_SAID = "取消了，没有出图。"
READING_SAID = "正在读图上的尺寸"
STOPPED_SAID = "已停下来了，这一次没有出图。"


@dataclass
class RedrawPlan:
    """读完图、等人确认的那一份。`kind` 给整理页的队认（同外协单：落文件之前恒要人在确认窗里定）。"""

    kind: str = OPTION
    ok: bool = True
    spec: object = None              # `schemas.sketch.SketchSpec`
    std: dict | None = None
    image: bytes = b""               # 原图（PNG / JPEG 字节）；空 = 空白起步
    name: str = ""                   # 来源显示的名字
    note: str = ""                   # 没做成的原因 / 图没读成的原因（一句）
    title: str = NAME
    asks: list = field(default_factory=list)      # 恒空：这条路不走缺漏确认窗
    flags: list = field(default_factory=list)     # 读图那一步要注意的（只进日志）
    which: str = "in"                # 对内 / 对外（`company.WHICH`）
    pages: list = field(default_factory=list)     # 多张图（2026-12-10）：[{"title", "png"}]，CAD 图纸照「自动」分页的每一页


#: CAD 图纸渲图的分辨率（同 `to_pdf.render_images` 的口径）
REDRAW_DPI = 150


def _drawing_pages(src, *, should_stop=None, progress=None) -> tuple[list[dict], str]:
    """CAD 图纸（DWG / DXF）→ 每一页一张 PNG（`[{"title", "png"}]`，照「自动」分页的页序）。
    有的图纸不止一张图：一页都不能少，哪一页由人在确认窗里挑。没有 / 读不出回 ([], 原因)。"""
    import tempfile

    from bll.dwg import to_pdf

    with tempfile.TemporaryDirectory() as td:
        res = to_pdf.render_images(src, td, dpi=REDRAW_DPI, should_stop=should_stop, progress=progress)
        if not res.ok or not res.images:
            return [], res.note or "这份图纸读不出图。"
        titles = list(res.titles or ())
        pages = []
        for i, path in enumerate(res.images):
            try:
                data = Path(str(path)).read_bytes()
            except OSError:  # noqa: BLE001 - 单页读不出就少这一页，别整份作废
                continue
            pages.append({"title": str(titles[i]) if i < len(titles) else "", "png": data})
        if not pages:
            return [], "这份图纸渲不出图。"
        return pages, ""


def plan_redraw(src: str | Path | None = None, *, which: str = "in", name: str = "",
                should_stop=None, progress=None) -> RedrawPlan:
    """读图（或起一张空表）。永不抛。`src` 空 = 空白起步。`which`：`in` = 对内、`out` = 对外。

    手画图（图片 / 扫描件 PDF）只读第一张；多页的 PDF 先在整理页的框里挑页（`_paged`），那一页就是交给这里的。
    CAD 图纸照「自动」分页**每一页都读出来**（`pages`），确认窗里挑哪一页再重读那一页的数。"""
    from bll.dwg import redraw_review
    from bll.dwg.draw import company

    std = company.active(which=which)
    if std is None:
        return RedrawPlan(ok=False, which=which,
                          note=(NO_OUT_STANDARD_SAID if which == "out" else NO_STANDARD_SAID))
    shown = name or (Path(str(src)).name if src else "")
    title = NAME_OUT if which == "out" else NAME
    if not src:
        return RedrawPlan(spec=redraw_review.blank(), std=std, which=which, title=title)
    pages: list[dict] = []
    from bll.formats.sniff import sniff

    if getattr(sniff(str(src)), "kind", "") == "drawing":
        pages, why = _drawing_pages(src, should_stop=should_stop, progress=progress)
        data = pages[0]["png"] if pages else b""
        if not data:
            return RedrawPlan(spec=redraw_review.blank(), std=std, name=shown, which=which, title=title,
                              note=why or "这份图纸读不出图。")
    else:
        from bll.formats.content import first_page_png

        data, why = first_page_png(src)
        if not data:
            return RedrawPlan(spec=redraw_review.blank(), std=std, name=shown, which=which, title=title,
                              note=why or "这张图打不开。")
    if progress is not None:
        progress(READING_SAID)
    from bll.dwg import sketch_read

    got = sketch_read.read_sketch([data], std, should_stop=should_stop)
    if got.stopped:
        return RedrawPlan(ok=False, std=std, name=shown, which=which, title=title, note=STOPPED_SAID)
    return RedrawPlan(spec=got.spec, std=std, image=data, name=shown, which=which, title=title,
                      note=got.said, flags=list(got.flags), pages=pages)


#: 产物名里接在来源名字后面的那一截：订单文件夹认「这份草图画过没有」就按它（`redraw_detect.drawn_ids`，2026-12-09）
DRAWN_MARK = "_转绘_"
#: 对外绘图的产物名那一截（不冒「自动制图」那一路，名字照样认得出来历）
OUT_MARK = "_对外_"


def file_stem(name: str, *, which: str = "in") -> str:
    """产物的文件名（不带后缀）：来源的名字 + 「转绘」/「对外」+ 时间；空白起步的就叫「对内绘图 / 对外绘图」。"""
    label = NAME_OUT if which == "out" else NAME
    mark = OUT_MARK if which == "out" else DRAWN_MARK
    base = Path(name).stem if name else ""
    return f"{base}{mark}{clock.stamp()}" if base else f"{label}_{clock.stamp()}"


def render_redraw(plan: RedrawPlan, spec, *, conn: sqlite3.Connection | None = None,
                  out_path: str | Path | None = None) -> tuple[str, str]:
    """照确认过的参数出图。返回 (路径, 那一句)；没出成路径是空串、那一句是原因。永不抛。"""
    from bll.formats.exporters import export_redraw_dxf

    return export_redraw_dxf(spec, plan.std, conn=conn, out_path=out_path,
                             stem=file_stem(plan.name, which=getattr(plan, "which", "in")))

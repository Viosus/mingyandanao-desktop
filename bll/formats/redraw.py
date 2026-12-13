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

2026-12-12（用户：「需要做的就是CAD转内部格式，用户来的手画图纸要先化成一个美观的公共格式CAD，然后确认之后再把它转化为内部格式」）：
- **客户的 CAD 不再渲图让模型读**：程序直接从图上读一片一片（`bll/dwg/public_cad`，数的来历 `cad`、不待核），
  一片一页（`pages` 每一页带它自己的 `spec`），确认窗里换片不重读，「出图」每一片各出一张。图上一片都没认出才退回读图那条路。
- **手画图走对内绘图时，确认窗里先按公共格式（对外那一份标准）摆出来**，人确认之后出内部格式；这家公司配了对外标准时
  那份公共格式的 CAD 也一起出（`std_out`）。没配对外标准就照对内的摆、只出对内的。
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
    #: 2026-12-12：从客户 CAD 上直接读的，`pages` 每一页另带 `spec`（那一片的参数）；确认窗换页不重读
    #: 手画图走对内绘图、这家公司配了对外标准时：公共格式那一份（确认窗按它预览，出图时也出一份）
    std_out: dict | None = None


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
        got = _cad_plan(src, std, which=which, name=shown, title=title, should_stop=should_stop, progress=progress)
        if got is not None:
            return got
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
    # 手画图（不是 CAD）走对内绘图：先按公共格式摆给人看（这家公司配了对外标准的话）
    std_out = company.active(which="out") if (which == "in" and not pages) else None
    return RedrawPlan(spec=got.spec, std=std, image=data, name=shown, which=which, title=title,
                      note=got.said, flags=list(got.flags), pages=pages, std_out=std_out)


#: 从客户 CAD 上读出几片时那一句
CAD_READ_SAID = "从图上读出 {n} 片：{names}。"
#: 有几片里有没读进来的线时接在后面那一句（2026-12-13）
CAD_LEFT_SAID = "{names} 里有没读进来的线。"
#: 图上有一处画着尺寸、却没认出一片玻璃（2026-12-13，「一张cad里有复数的图，是需要拆分成多个单张图的」）
CAD_SKIP_NAMED = "{names} 那里画着尺寸，没认出一片玻璃。"
CAD_SKIP_COUNT = "另有 {n} 处画着尺寸，没认出一片玻璃。"


def skipped_said(skipped: list) -> str:
    """没拆出来的那几处说成一句：认得出编号的点名，认不出的报个数。"""
    names = [s for s in skipped if s]
    said = CAD_SKIP_NAMED.format(names="、".join(names)) if names else ""
    rest = len(skipped) - len(names)
    if rest:
        said += CAD_SKIP_COUNT.format(n=rest)
    return said


def _cad_plan(src, std: dict, *, which: str, name: str, title: str, should_stop=None, progress=None):
    """客户的 CAD → 一片一页（每页带那一片的参数）。一片都没认出回 None（退回读图那条路）。"""
    from bll.dwg import public_cad

    if progress is not None:
        progress(READING_SAID)
    got = public_cad.read_pieces(src, should_stop=should_stop)
    if not got.pieces:
        return None
    pngs = (public_cad.piece_pngs(got.doc, [p.box for p in got.pieces], lefts=[p.left for p in got.pieces])
            if got.doc is not None else [])
    pages = []
    for k, piece in enumerate(got.pieces):
        spec = cad_ready(piece.spec, std)
        label = piece.name or f"第 {k + 1} 片"
        pages.append({"title": label, "png": pngs[k] if k < len(pngs) else b"", "spec": spec,
                      "config": piece.config, "notes": list(piece.notes), "marks": list(piece.marks)})
    names = "、".join(p["title"] for p in pages)
    note = CAD_READ_SAID.format(n=len(pages), names=names)
    left = [p["title"] for p, piece in zip(pages, got.pieces) if piece.left]
    if left:
        note += CAD_LEFT_SAID.format(names="、".join(left))
    note += skipped_said(got.skipped)
    first = pages[0]
    return RedrawPlan(spec=first["spec"], std=std, image=first["png"], name=name, which=which, title=title,
                      note=note, flags=list(got.notes), pages=pages)


def cad_ready(spec, std: dict | None):
    """从 CAD 上读的那一片补上标准给的两样：朝向说明（标准里的第一句）、「标」写在哪个角（不是 A / B 两片才写，
    同中融人工图）。人在确认窗里照样能改。"""
    from bll.dwg.draw import standard as standard_mod

    s = standard_mod.merged(std or {})
    first = standard_mod.get(s, "notes.orientation") or []
    if not spec.front.v and first:
        top = first[0]
        spec.front.v = "/".join(str(x) for x in top) if isinstance(top, list) else str(top)
        spec.front.src = "standard"
    corner = str(standard_mod.get(s, "notes.mark_corner") or "")
    if not spec.mark and corner and spec.pair is None:
        spec.mark = corner
    return spec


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


def sheet_info(plan: RedrawPlan, piece: str = "") -> dict:
    """标准里带图框时标题栏里的那几格：图名 = 来源文件的名字，图号 = 客户 CAD 上的哪一片，日期 = 今天（北京时间）。"""
    return {"title": Path(plan.name).stem if plan.name else "", "number": piece or "", "date": clock.today_str()}


def render_redraw(plan: RedrawPlan, spec, *, conn: sqlite3.Connection | None = None,
                  out_path: str | Path | None = None, piece: str = "", marks: list | None = None) -> tuple[str, str]:
    """照确认过的参数出图。返回 (路径, 那一句)；没出成路径是空串、那一句是原因。永不抛。
    `piece`：客户 CAD 上的哪一片（产物名接在来源名后面）。手画图带着公共格式那一份标准时（`plan.std_out`），
    先出公共格式、再出内部格式，路径用换行接起来。"""
    from bll.formats.exporters import export_redraw_dxf

    which = getattr(plan, "which", "in")
    base = plan.name
    if piece:
        base = f"{Path(base).stem}_{piece}" if base else piece
    paths, saids = [], []
    info = sheet_info(plan, piece)
    std_out = getattr(plan, "std_out", None)
    if std_out is not None and out_path is None:
        path, said = export_redraw_dxf(spec, std_out, conn=conn, stem=file_stem(base, which="out"), info=info)
        if path:
            paths.append(path)
        saids.append(said)
    path, said = export_redraw_dxf(spec, plan.std, conn=conn, out_path=out_path, stem=file_stem(base, which=which),
                                   info=info, marks=marks)
    if path:
        paths.append(path)
    saids.append(said)
    return "\n".join(paths), " ".join(s for s in saids if s)


def _untouched_marks(plan: RedrawPlan, title: str, spec) -> list | None:
    """这一片人没在确认窗里改过参数：交回客户图上它的角点与孔心（出图后拿来对，`verify.agrees`）；改过的不对——
    人改的就是要和客户图不一样。"""
    for page in getattr(plan, "pages", None) or []:
        if page.get("title") == title and page.get("marks"):
            try:
                # 勾没读进来的那几样不算改参数
                same = page["spec"].model_dump(exclude={"unread"}) == spec.model_dump(exclude={"unread"})
            except Exception:  # noqa: BLE001
                same = False
            return list(page["marks"]) if same else None
    return None


def render_pieces(plan: RedrawPlan, pieces: list, *, conn: sqlite3.Connection | None = None) -> tuple[str, str]:
    """客户 CAD 上读出的几片各出一张。`pieces` = [(这一片叫什么, 确认过的参数)]。返回 (换行接起来的路径, 那一句)。"""
    paths, bad = [], []
    for title, spec in pieces:
        path, said = render_redraw(plan, spec, conn=conn, piece=title, marks=_untouched_marks(plan, title, spec))
        if path:
            paths += path.split("\n")
        else:
            bad.append(f"{title}：{said}")
    if not paths:
        return "", "；".join(bad) or CANCELLED_SAID
    said = f"已画成 {len(paths)} 张 DXF。"
    if bad:
        said += "没画成的：" + "；".join(bad)
    return "\n".join(paths), said

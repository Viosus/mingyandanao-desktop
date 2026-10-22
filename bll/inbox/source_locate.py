"""收件箱「从哪来」跳回原件那一句：在一份已经取回本机的原件里找收件箱读到的那段原文（2026-10-21）。

来历：用户让调研黑湖科技（blacklake.cn）的质检 Agent——「点选编号，图纸与清单同步定位」「图上哪一处，表里哪一项」。
我们的收件箱每条证据本来就带着出处文件（`Evidence.file_id`）与原文片段（`Evidence.quote`），但原文只在悬停里，
双击只是把整份文件交给系统程序。用户 2026-10-21 拍板「可以全做」：双击一项，打开出处文件并停在那一句上。

定位
----
纯 bll、零 Qt、只读：不写库、不写文件、不联网、不调模型。界面（资源页 `_inbox_open_file`）在后台取件线程里调 `locate`，
拿到 `Spot` 再在界面线程上开预览窗 / 跳 Excel 页。

口径
----
- **找字的判据就是预览窗点亮用的那一个**（`pdf_render.PageRenderer.find`，pdfium 的 search）：这里找得到，窗里就点得亮；
  别另写一份「去空白再比」——那样这边说找到了、窗里却点不亮，又是一句假话。
- 原文片段先整段找；整段跨行（pdfium 的文字层在换行处断开）找不到，再按标点与换行拆成几截、**长的先找**；
  截短于 `MIN_PIECE` 的不找（「是」「6」这种到处都有，点亮了也不是那一处）。整段与各截都找不到就只说是什么档，
  不停到任何一页、不点亮（宁可不定位，也不定到一处不相干的字上）。
- 扫描件、图片没有文字层，**不找**（`kind` 照样给出来，界面照常打开预览）。
- 表格（xls / xlsx）按格子找：哪一格**包含**那一截字就停在那一行；格子的字与收件箱读到的同出一处
  （`table_read.read_grids`，数字不带尾零、日期不改）。csv 不进 Excel 页，交给系统程序。
- 页数、行数都有上限（`MAX_SCAN_PAGES` / `MAX_SCAN_ROWS`）：380 页的任务单整份逐截地找要十几秒，这一步只是「顺手定位」，
  超出上限的部分当没找到。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

#: 一截字至少几个字才去找（短了到处都是，点亮的未必是那一处）
MIN_PIECE = 2
#: 最多找几截（整段 + 拆出来最长的几截）
MAX_NEEDLES = 5
#: PDF 最多翻多少页
MAX_SCAN_PAGES = 120
#: 每张工作表最多看多少行
MAX_SCAN_ROWS = 5000

_SPLIT = re.compile(r"[\r\n\t；;。，,、：:（）()\[\]【】]+")


@dataclass
class Spot:
    """原文在原件里的哪儿。`kind`：pdf / scan / image / sheet / csv / other。"""

    kind: str = "other"
    page: int | None = None        # PDF 第几页（1 起）；None = 没找到、不停到哪一页
    needle: str = ""               # 要点亮的那一串（就是找到的那一截）
    sheet: str = ""                # 表格：哪张工作表
    row: int | None = None         # 表格：第几行（1 起）

    @property
    def found(self) -> bool:
        return bool(self.needle) and (self.page is not None or self.row is not None)


def needles(text: str) -> list[str]:
    """要找的几截：整段在前，再按标点 / 换行拆开、长的在前；太短的不要，重复的去掉。"""
    whole = str(text or "").strip()
    if not whole:
        return []
    out: list[str] = []

    def add(s: str) -> None:
        s = s.strip()
        if len(s) >= MIN_PIECE and s not in out:
            out.append(s)

    add(whole)
    pieces = sorted((p for p in _SPLIT.split(whole) if p.strip()), key=lambda p: -len(p.strip()))
    for p in pieces:
        add(p)
    # 一截里还带空白（「6+12A+6 钢化」）：再按空白拆一次，补在后面
    for p in pieces:
        for q in sorted(p.split(), key=len, reverse=True):
            add(q)
    return out[:MAX_NEEDLES]


def locate(path: str | Path, text: str) -> Spot:
    """`text` 在 `path` 那份原件里的哪儿。读不了、找不到都回一个 `found` 为假的 Spot，**不抛**。"""
    from bll.formats.sniff import sheet_format, sniff

    p = Path(str(path))
    try:
        got = sniff(p)
    except Exception:  # noqa: BLE001 - 判不了档就当别的文件，交给系统程序
        return Spot()
    kind = str(getattr(got, "kind", "") or "")
    if kind == "image":
        return Spot(kind="image")
    if kind in ("pdf_scan", "pdf_scan_marked"):
        return Spot(kind="scan")
    if kind.startswith("pdf_"):
        return _in_pdf(p, needles(text))
    if kind in ("sheet", "csv"):
        fmt = sheet_format(p, got)
        if fmt == "csv" or kind == "csv":
            return Spot(kind="csv")
        return _in_sheet(p, needles(text), fmt)
    return Spot()


def _in_pdf(p: Path, cands: list[str]) -> Spot:
    from bll.formats.pdf_render import PageRenderer

    spot = Spot(kind="pdf")
    if not cands:
        return spot
    renderer = PageRenderer(p)
    try:
        try:
            pages = min(renderer.page_count(), MAX_SCAN_PAGES)
        except OSError:
            return spot
        for needle in cands:
            for index in range(pages):
                try:
                    hits, _rects = renderer.find(index, needle)
                except OSError:
                    return spot
                if hits:
                    return Spot(kind="pdf", page=index + 1, needle=needle)
        return spot
    finally:
        renderer.close()


def _in_sheet(p: Path, cands: list[str], fmt: str) -> Spot:
    from bll.check.table_read import read_grids

    spot = Spot(kind="sheet")
    if not cands:
        return spot
    try:
        grids = read_grids(p, max_rows=MAX_SCAN_ROWS, fmt=fmt)
    except Exception:  # noqa: BLE001 - read_grids 自己不抛；保险起见读不出就当没找到
        return spot
    for needle in cands:
        for name, grid, _rows, _cols in grids:
            for r, cells in enumerate(grid, 1):
                if any(needle in str(c or "") for c in cells):
                    return Spot(kind="sheet", sheet=str(name or ""), row=r, needle=needle)
    return spot

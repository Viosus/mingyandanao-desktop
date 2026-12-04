"""xlsx 表体的几行换成 N 行：插行、挪合并区、行高跟着挪（2026-12-03 从报价单那一段抽出来共用）。

openpyxl 的 `insert_rows` / `delete_rows` **不挪合并区**（3.1.5 实测，CLAUDE.md 2026-09-14 那条），行高也不跟着走。
报价单（`exports_quote_sheet`）原先自己写了一段「先拆下面的合并、插行、再合并回去、行高跟着挪」；出单格式的通用填写器
（`bll/exports_template.py`）要的是同一件事，外加「组头一行 + 一片一行」两种样子交替，所以收成这一份：

- `snapshot(ws, row)`：记下模板那一行（每一格的值与样式、行高、这一行自己横着的合并）；
- `replace_rows(ws, start, count, shapes)`：把 `[start, start+count)` 那几行换成 `len(shapes)` 行，第 i 行照 `shapes[i]` 的样子
  （值先照抄模板那一行的——占位还在，调用方再换），下面的合并区与行高整体挪、模板行自己横着的合并每一行都并一次、
  打印区域跟着伸缩。

公式不挪（openpyxl 不改公式里的引用）：模板上合计那几格标记时就换成了占位，表体下面另有公式的格子，标记窗会提醒。纯 bll、零 Qt。
"""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass, field


@dataclass
class RowShape:
    height: float | None = None
    #: [(列, 值, 样式)]
    cells: list = field(default_factory=list)
    #: 这一行自己横着的合并 [(起列, 止列)]
    merges: list = field(default_factory=list)


def snapshot(ws, row: int) -> RowShape:
    shape = RowShape(height=ws.row_dimensions[row].height)
    for c in range(1, (ws.max_column or 1) + 1):
        cell = ws.cell(row=row, column=c)
        shape.cells.append((c, cell.value, copy(cell._style)))  # noqa: SLF001 - 同一个工作簿里的样式索引
    for rng in ws.merged_cells.ranges:
        if rng.min_row == row and rng.max_row == row:
            shape.merges.append((rng.min_col, rng.max_col))
    return shape


def _shift_print_area(ws, start: int, count: int, delta: int) -> None:
    import re

    area = ws.print_area
    if not area or not delta:
        return
    parts = area if isinstance(area, (list, tuple)) else [area]
    out = []
    for part in parts:
        ref = str(part).split("!")[-1].replace("$", "")
        m = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", ref)
        if not m:
            return
        c1, r1, c2, r2 = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
        if r2 >= start + count - 1:
            r2 = max(r1, r2 + delta)
        out.append(f"{c1}{r1}:{c2}{r2}")
    ws.print_area = out[0] if len(out) == 1 else out


def replace_rows(ws, start: int, count: int, shapes: list) -> None:
    """把 `[start, start+count)` 那几行换成 `len(shapes)` 行（至少一行）。见文件头。"""
    shapes = list(shapes) or []
    n = len(shapes)
    end = start + count                                      # 模板那几行之后的第一行
    delta = n - count
    keep, below, inside = [], [], []
    for rng in list(ws.merged_cells.ranges):
        if rng.max_row < start:
            continue
        if rng.min_row >= end:
            below.append((rng.min_row, rng.min_col, rng.max_row, rng.max_col))
        elif rng.min_row >= start and rng.max_row < end:
            inside.append(rng)
        else:
            keep.append((rng.min_row, rng.min_col, rng.max_row, rng.max_col))
        ws.unmerge_cells(str(rng))
    heights = {r: ws.row_dimensions[r].height for r in range(end, (ws.max_row or end) + 1)}
    if delta > 0:
        ws.insert_rows(end, amount=delta)
    elif delta < 0:
        ws.delete_rows(end + delta, amount=-delta)
    for r, h in heights.items():
        ws.row_dimensions[r + delta].height = h
    for i, shape in enumerate(shapes):
        r = start + i
        for c, value, style in shape.cells:
            cell = ws.cell(row=r, column=c)
            cell.value = value
            cell._style = copy(style)  # noqa: SLF001
        ws.row_dimensions[r].height = shape.height
    for r1, c1, r2, c2 in below:
        ws.merge_cells(start_row=r1 + delta, start_column=c1, end_row=r2 + delta, end_column=c2)
    for r1, c1, r2, c2 in keep:
        # 横跨模板那几行又伸到下面的（少见）：上沿不动、下沿跟着挪
        ws.merge_cells(start_row=r1, start_column=c1, end_row=max(r1, r2 + delta), end_column=c2)
    for i, shape in enumerate(shapes):
        for c1, c2 in shape.merges:
            if c2 > c1:
                ws.merge_cells(start_row=start + i, start_column=c1, end_row=start + i, end_column=c2)
    _shift_print_area(ws, start, count, delta)

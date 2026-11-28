"""图上画的横排表格：一行表头、下面几行数据（2026-11-28，读图回归网第三步）。

由来：外协海智和那份图上，唯一一片玻璃的编号、宽、高、数量写在一张表里（AutoCAD 的表格对象 ACAD_TABLE）——
「编号 | 宽度/M | 高度/M | 数量 | 备注 | 面积/平方」一行表头，下面「MQ3-02 | 2.340 | 3.338 | 1.000 | 黑色铝条 | 7.811」。
玻璃清单那几路（块属性、轮廓里的编号、窗型图那种「标签 | 值」竖排小表）一路都读不到它：表格对象的字在它自己的块里，
不在模型空间；就算在，也没有一路认「一行表头 + 数据行」。

判法（全是程序，零模型）：
- **表头按 Excel 料单那一份认列**（`bll.parsers.piece_table._map_header_cell`：编号 / 宽度 / 高度 / 数量 / 配置 / 备注…），
  图纸与 Excel 同一份判据；一行里要同时认出「编号」和「宽」「高」里的一样才算玻璃的表——图签、材料表、详图框角那张
  「序号 | 编号 | 数量 | 备注」小表（武清那几份）都没有宽高，不算；
- **数据行**：表头下面一行一行往下，按横坐标归到离得最近的那一列表头；编号那一格要像编号（`glass_no.Rules.in_form`，
  表格那一格再认短代号）；编号那一格空着、不像编号、或者下一行离得比前几行远出一截（表格到头了）就停；
- **单位照表头写的**：「宽度/M」「高（米）」是米，换成毫米；写了 mm / 毫米或没写单位的照原数；
- **字的来源**：这一页的 TEXT / MTEXT，加上表格对象（ACAD_TABLE）自己那个块里的字（按插入点挪回来；转了方向的表格不读）。
做不到的：表头是两行（上一行「规格」、下一行「宽 | 高」）的、表格画在别的块里（块里套着表）的，现在都不读。
零 Qt、不读库、不写文件。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from bll.dwg.dxf_reader import mtext_plain, strip_text_codes
from bll.dwg.geom import anchor as _anchor
from bll.numfmt import parse_num

#: 表头里写着单位是米：「宽度/M」「高度（m）」「宽（米）」——不是「mm」「毫米」
_METER_RE = re.compile(r"(?:[/（(]\s*[Mm]\s*[)）]?\s*$|[（(/]\s*米\s*[)）]?\s*$)")
_MM_RE = re.compile(r"(?:mm|MM|毫米)")
#: 一行里两格算同一行：纵向差不超过字高的这么多倍
_ROW_TOL = 0.6
#: 下一行离上一行的距离超过前面行距的这么多倍，表格到头了
_GAP_STOP = 2.5


@dataclass
class TableRow:
    glass_no: str
    width: float | None = None
    height: float | None = None
    qty: int | None = None
    config: str = ""
    note: str = ""
    space: str = "Model"
    x: float = 0.0
    y: float = 0.0
    header: list[str] = field(default_factory=list)   # 表头原文（说明用）
    meters: bool = False                               # 宽高是不是从米换过来的


def _text_of(e) -> str:
    try:
        raw = mtext_plain(e) if e.dxftype() == "MTEXT" else strip_text_codes(str(e.dxf.text or ""))
    except Exception:  # noqa: BLE001
        return ""
    return " ".join(str(raw or "").split())


def _height_of(e) -> float:
    try:
        return float(e.dxf.height if e.dxftype() == "TEXT" else e.dxf.char_height)
    except Exception:  # noqa: BLE001
        return 0.0


def _cells_of(doc, space) -> list[tuple[str, float, float, float]]:
    """这一页的字 (文字, x, y, 字高)：TEXT / MTEXT，加上表格对象自己那个块里的字（按插入点挪回来）。"""
    out: list[tuple[str, float, float, float]] = []
    for e in space.query("TEXT MTEXT"):
        a = _anchor(e)
        s = _text_of(e)
        if a is not None and s:
            out.append((s, a[0], a[1], _height_of(e)))
    for t in space.query("ACAD_TABLE"):
        try:
            name = str(t.dxf.get("geometry", "") or "")
            ins = t.dxf.insert
            hd = t.dxf.get("horizontal_direction", None)
        except Exception:  # noqa: BLE001
            continue
        if hd is not None and (abs(float(hd.x) - 1.0) > 1e-6 or abs(float(hd.y)) > 1e-6):
            continue                        # 转了方向的表格：不读
        blk = doc.blocks.get(name) if name else None
        if blk is None:
            continue
        for e in blk.query("TEXT MTEXT"):
            a = _anchor(e)
            s = _text_of(e)
            if a is not None and s:
                out.append((s, float(ins.x) + a[0], float(ins.y) + a[1], _height_of(e)))
    return out


def _rows(cells: list) -> list[list[tuple[str, float, float, float]]]:
    """按纵坐标把字分成一行一行（从上往下），每行按横坐标排。"""
    rows: list[list] = []
    for c in sorted(cells, key=lambda c: -c[2]):
        if rows:
            last = rows[-1]
            y = sum(x[2] for x in last) / len(last)
            h = max([c[3]] + [x[3] for x in last])
            if abs(c[2] - y) <= _ROW_TOL * max(h, 1e-9):
                last.append(c)
                continue
        rows.append([c])
    for r in rows:
        r.sort(key=lambda c: c[1])
    return rows


def _header_cols(row: list) -> dict[str, int] | None:
    """一行字当表头认：认出「编号」和宽 / 高里的一样才算玻璃的表；回 {逻辑列名: 这一行里第几格}。"""
    from bll.parsers.piece_table import _map_header_cell

    cols: dict[str, int] = {}
    for k, (s, _x, _y, _h) in enumerate(row):
        _map_header_cell("".join(s.split()), cols, k)
    alt = cols.pop("glass_no_alt", None)
    if "glass_no" not in cols and alt is not None:
        cols["glass_no"] = alt
    if "glass_no" not in cols or not ({"width_mm", "height_mm"} & set(cols)):
        return None
    return cols


def _unit(header_text: str) -> float:
    t = "".join(str(header_text or "").split())
    if _MM_RE.search(t):
        return 1.0
    return 1000.0 if _METER_RE.search(t) else 1.0


def read_tables(doc, rules) -> list[TableRow]:
    """一份 ezdxf Drawing 上画着的横排玻璃表 → 每一行一条。**不抛**：读不了的页跳过。"""
    out: list[TableRow] = []
    try:
        layouts = list(doc.layouts)
    except Exception:  # noqa: BLE001
        return out
    for layout in layouts:
        try:
            space = doc.modelspace() if str(layout.name) == "Model" else layout
            rows = _rows(_cells_of(doc, space))
        except Exception:  # noqa: BLE001
            continue
        out.extend(_rows_to_pieces(rows, rules, str(layout.name)))
    return out


def _rows_to_pieces(rows: list, rules, space: str) -> list[TableRow]:
    got: list[TableRow] = []
    for r, head in enumerate(rows):
        cols = _header_cols(head)
        if cols is None:
            continue
        xs = [c[1] for c in head]
        names = {k: name for name, k in cols.items()}
        header = [c[0] for c in head]
        factor = {name: _unit(head[k][0]) for name, k in cols.items() if name in ("width_mm", "height_mm")}

        def column_of(x: float) -> str | None:
            k = min(range(len(xs)), key=lambda i: abs(xs[i] - x))
            near = [abs(xs[i] - xs[k]) for i in range(len(xs)) if i != k]
            tol = min(near) / 2.0 if near else float("inf")
            return names.get(k) if abs(xs[k] - x) <= tol else None

        prev_y, step = head[0][2], None
        for row in rows[r + 1:]:
            y = sum(c[2] for c in row) / len(row)
            gap = prev_y - y
            if step is not None and gap > _GAP_STOP * step:
                break
            cells: dict[str, str] = {}
            for s, x, _y, _h in row:
                name = column_of(x)
                if name and name not in cells:
                    cells[name] = s
            no = cells.get("glass_no", "").strip()
            if not no or not rules.in_form(no):
                break
            step = gap if step is None else step
            prev_y = y
            item = TableRow(glass_no=no, space=space, x=row[0][1], y=y, header=header,
                            config=cells.get("config", "").strip(), note=cells.get("remark", "").strip())
            for name, attr in (("width_mm", "width"), ("height_mm", "height")):
                v = parse_num(cells.get(name))
                if v is not None and v > 0:
                    setattr(item, attr, round(v * factor.get(name, 1.0), 2))
                    item.meters = item.meters or factor.get(name, 1.0) != 1.0
            q = parse_num(cells.get("qty"))
            if q is not None and q > 0 and abs(q - round(q)) < 1e-6:
                item.qty = int(round(q))
            got.append(item)
    return got

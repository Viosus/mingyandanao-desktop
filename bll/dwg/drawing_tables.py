"""图上画的横排表格：几何摆格子、哪一列是什么交模型认（2026-11-28 读图回归网第三步；2026-12-18 读法第四笔 B7 换成交模型认）。

由来：外协海智和那份图上，唯一一片玻璃的编号、宽、高、数量写在一张表里（AutoCAD 的表格对象 ACAD_TABLE）——
「编号 | 宽度/M | 高度/M | 数量 | 备注 | 面积/平方」一行表头，下面「MQ3-02 | 2.340 | 3.338 | 1.000 | 黑色铝条 | 7.811」。
玻璃清单那几路（块属性、轮廓里的编号、窗型图那种「标签 | 值」竖排小表）一路都读不到它：表格对象的字在它自己的块里，
不在模型空间；就算在，也没有一路认「一行表头 + 数据行」。

原先（11-28）表头按词认（借 `piece_table._map_header_cell`）、单位按表头里的「/M」「（米）」认、数据行按横坐标归到最近的表头列。
用户 2026-12-15：「能让模型判的，就让模型判，语义理解的部分模型绝对比程序优秀，只是算数方面要程序。」于是这里只剩几何：
- **字的来源**：这一页的 TEXT / MTEXT，加上表格对象（ACAD_TABLE）自己那个块里的字（按插入点挪回来；转了方向的表格不读）；
- **归行**：按纵坐标归行（容差 `_ROW_TOL` × 字高），行内按横坐标排；
- **切块**：相邻两行纵距超过这一块里常见行距（已有行距里较小的那一半的中位数；图名、说明那几行离得远，不能拿它们定行距）的
  `_GAP_STOP` 倍就断开（块里只有一行时看字高的 `_FIRST_GAP` 倍）；块头块尾不到三格的行（说明、图名、合计）剪掉；
  **只把像表的块交出去**：至少两行、每行三格以上的行占一半以上、列数不过 `_MAX_COLS`——这是几何判断，不认字；
- **对列**：一块里全部字的横坐标从左到右连着看，两个相邻的间隔超过字高中位数的 `_COL_GAP` 倍算新一列；每一行的格子摆进它的列，
  同一格摆了两段字的用空格连上；摆成 `list[list[str]]`，每一行记下原来的横、纵坐标（`TableRow.x / y` 给 `pieces` 认这一行在哪张图框里）；
- **交模型认**：一张图的几块一起交 `column_map.read_grids`（认表认行、记下同一种表头、单位「米」由认表那一问说，宽高已换成毫米）；
  读出来的每一片转成 `TableRow`，编号仍过 `rules.in_form`（图纸编号规则，不是认表头）；一块最多 `_MAX_BLOCKS` 张交给模型（行多的先）。
`column_map.without_model()` 里不问模型：没记过的表头读不出，照实就是读不出（铁律 3），不退回按词认。
读图的调用方都在后台线程（读图那一路要问模型，会打网）。
做不到的：表头是两行（上一行「规格」、下一行「宽 | 高」）的、表格画在别的块里（块里套着表）的，现在都不读。
零 Qt、不读库（记下的表头那一份在 `column_map` 里读）、不写文件。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median

from bll.dwg.dxf_reader import mtext_plain, strip_text_codes
from bll.dwg.geom import anchor as _anchor

#: 一行里两格算同一行：纵向差不超过字高的这么多倍
_ROW_TOL = 0.6
#: 下一行离上一行的距离超过这一块里常见行距的这么多倍，表格到头了
_GAP_STOP = 2.5
#: 一块里只有一行、还没有行距可比时：下一行离得超过字高的这么多倍就断开
_FIRST_GAP = 6.0
#: 横向相邻两个字的间隔超过字高中位数的这么多倍算新一列
_COL_GAP = 2.5
#: 像表的块至少几行、每行至少几格的占多少；列数超过这么多的不是表（满是标注的图）
_MIN_ROWS, _MIN_CELLS, _TABLE_SHARE, _MAX_COLS = 2, 3, 0.5, 30
#: 一张图最多交几块给模型认（认表那一问一次最多看几张表）
_MAX_BLOCKS = 8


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


def _usual(gaps: list[float]) -> float:
    """常见行距：已有的行距里较小的那一半的中位数。"""
    return median(sorted(gaps)[:max(1, (len(gaps) + 1) // 2)])


def _blocks(rows: list) -> list[list]:
    """从上往下的几行 → 几块：相邻两行纵距超过这一块里常见行距的 `_GAP_STOP` 倍就断开。"""
    out: list[list] = []
    cur: list = []
    gaps: list[float] = []
    prev_y = 0.0
    for row in rows:
        y = sum(c[2] for c in row) / len(row)
        if cur:
            gap = prev_y - y
            h = max(c[3] for c in row + cur[-1])
            limit = _GAP_STOP * _usual(gaps) if gaps else (_FIRST_GAP * h if h > 0 else float("inf"))
            if gap > limit:
                out.append(cur)
                cur, gaps = [], []
            else:
                gaps.append(gap)
        cur.append(row)
        prev_y = y
    if cur:
        out.append(cur)
    for block in out:                    # 块头块尾不到三格的行（图名、说明、落款）不是表的行
        while block and len(block[0]) < _MIN_CELLS:
            block.pop(0)
        while block and len(block[-1]) < _MIN_CELLS:
            block.pop()
    return [b for b in out if b]


def _grid_of(block: list) -> tuple[list[list[str]], list[tuple[float, float]]] | None:
    """一块 → (格子, 每一行的 (横, 纵) 位置)；不像表（`_MIN_ROWS` 行以下、三格以上的行不到一半、列太多）回 None。"""
    if len(block) < _MIN_ROWS:
        return None
    if sum(1 for r in block if len(r) >= _MIN_CELLS) < _TABLE_SHARE * len(block):
        return None
    heights = [c[3] for r in block for c in r if c[3] > 0]
    gap = _COL_GAP * (median(heights) if heights else 1.0)
    xs = sorted(c[1] for r in block for c in r)
    col_of: dict[float, int] = {}
    n, last = -1, None
    for x in xs:
        if last is None or x - last > gap:
            n += 1
        col_of[x] = n
        last = x
    if n + 1 > _MAX_COLS:
        return None
    grid: list[list[str]] = []
    where: list[tuple[float, float]] = []
    for r in block:
        cells = [""] * (n + 1)
        for text, x, _y, _h in r:
            k = col_of[x]
            cells[k] = f"{cells[k]} {text}" if cells[k] else text
        grid.append(cells)
        where.append((r[0][1], sum(c[2] for c in r) / len(r)))
    return grid, where


def read_tables(doc, rules, name: str = "") -> list[TableRow]:
    """一份 ezdxf Drawing 上画着的横排玻璃表 → 每一片一条。**不抛**：读不了的页跳过、模型没问成就是读不出
    （`column_map.without_model()` 里同）。`name`：这张图的名字（问模型时说的）。"""
    from bll.formats import column_map

    try:
        layouts = list(doc.layouts)
    except Exception:  # noqa: BLE001
        return []
    found: list[tuple[str, str, list[list[str]], list[tuple[float, float]]]] = []   # (表名, 页, 格子, 位置)
    for layout in layouts:
        try:
            space = doc.modelspace() if str(layout.name) == "Model" else layout
            blocks = _blocks(_rows(_cells_of(doc, space)))
        except Exception:  # noqa: BLE001
            continue
        for block in blocks:
            got = _grid_of(block)
            if got is not None:
                found.append((f"{layout.name}-{len(found) + 1}", str(layout.name), got[0], got[1]))
    if not found:
        return []
    if len(found) > _MAX_BLOCKS:
        keep = sorted(range(len(found)), key=lambda i: -len(found[i][2]))[:_MAX_BLOCKS]
        found = [found[i] for i in sorted(keep)]
    reading = column_map.read_grids(f"{name or '图纸'} 图上的表", [(t, g) for t, _sp, g, _w in found], with_unsized=False)
    if reading.ml is None:
        return []
    header = {sheet: rows[0].split("|") for rows, _cols, sheet in reading.seen if rows}
    origin: dict[tuple, list[tuple[str, str, float, float]]] = {}
    for table, space, grid, where in found:
        for row, (x, y) in zip(grid, where):
            origin.setdefault(tuple(row), []).append((table, space, x, y))
    out: list[TableRow] = []
    for sr in reading.reads:
        for ln in sr.lines:
            no = str(ln.glass_no or "").strip()
            at = origin.get(tuple(ln.source_cells or ()))
            if not no or not at or not rules.in_form(no):
                continue
            table, space, x, y = at.pop(0) if len(at) > 1 else at[0]
            top = next((g for t, _sp, g, _w in found if t == table), [[]])[0]
            out.append(TableRow(
                glass_no=no, width=ln.width_mm, height=ln.height_mm, qty=ln.qty,
                config=str(ln.product_config or "").strip(), note=str(ln.remark or "").strip(),
                space=space, x=x, y=y,
                header=[h for h in (header.get(table) or top) if h], meters=sr.meters))
    return out

"""弯钢与圆弧玻璃：弯的那几个量怎么解、剖面与分面示意怎么画（2026-12-02，手画图转绘）。

两样东西
--------
1. **圆弧玻璃（直加弯，`kind="arc_straight"`）**：立面画展开的矩形（宽 = 直段 + 弧长 + 直段，高照写），顶上一道链标
   「直段 | 弧长 N | 直段」；另画一张**按 1:1 的 1-1 剖面**：两条直段夹一段弧，标直段、弧长、半径、弦长、拱高与两条直边的夹角。
   半径、弧长、角度、弦长、拱高给任意两样，其余由程序算（`solve`）；多给的拿来核对，对不上说一句、不挡路。
   半径说的是**鼓出去那一面**（弧长也是它的），厚度往圆心那一侧画。
2. **分面示意**（`spec.lites`）：一片一条带子（弯的画成弧、平的画成直条），片与片之间是中空层（`spec.cavity`）时两头画间隔条；
   每一片旁边写「室内 / 室外」与规格那一行字，引一条线过去。**示意图不按比例**，上面一个尺寸都不标。

口径
----
- 剖面、示意都**装成块**（INSERT）摆在主视图下面：顶层的 LINE / ARC 只许是 1:1 的玻璃立面（`emit` 文件头），
  本仓读图把块外的散线当玻璃轮廓。剖面的标注是真标注，写在模型空间里（量的是块里那几个点挪到图上的位置）。
- 示意图里的字只有标准里的「室内」「室外」与参数里人确认过的那一行规格；程序不编规格。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from bll.dwg.draw import emit
from bll.dwg.draw import geometry as g
from bll.dwg.draw.annotate import Dim
from bll.dwg.draw.geometry import Pt, Seg
from bll.dwg.draw.standard import Std
from bll.numfmt import fmt_num

#: 多给的量和算出来的差多少算对不上（毫米 / 度）
_TOL_MM = 2.0
_TOL_DEG = 0.6


class Unsolved(ValueError):
    """弯的那几个量解不出来（原因是给人看的一句）。"""


@dataclass
class BendGeom:
    radius: float
    arc_len: float
    angle: float            # 圆心角（度）
    chord: float
    rise: float
    a: float = 0.0          # 两头的直段
    b: float = 0.0
    thickness: float = 0.0
    notes: tuple = ()
    # 2026-12-10：算出来的量（弧长这些）图上按几位显示——照给定的那几个数的位数（图上写几位就几位）
    arc_decimals: int = 0

    @property
    def unfolded(self) -> float:
        """展开的宽：直段 + 弧长 + 直段。"""
        return self.a + self.arc_len + self.b


def _written_decimals(v: float) -> int:
    """这个数写成几位的：整数 0 位，1788.7 一位，785.398 三位（只看值本身）。"""
    if float(v).is_integer():
        return 0
    s = f"{float(v):.8f}".rstrip("0")
    return len(s.split(".")[1]) if "." in s else 0


def _v(num) -> float | None:
    v = getattr(num, "v", None)
    if v is None:
        return None
    v = float(v)
    if v != v or v <= 0:
        raise Unsolved("弯的那几个量要是大于 0 的数")
    return v


def _bisect(f, lo: float, hi: float) -> float:
    flo = f(lo)
    for _ in range(80):
        mid = (lo + hi) / 2.0
        fm = f(mid)
        if (fm > 0) == (flo > 0):
            lo, flo = mid, fm
        else:
            hi = mid
    return (lo + hi) / 2.0


def solve(bend) -> BendGeom:
    """半径、弧长、角度、弦长、拱高给任意两样（能定出一段弧的），算出其余三样。解不出抛 `Unsolved`。"""
    if bend is None:
        raise Unsolved("弯的半径与弧长未提供")
    r, ln, ang, c, h = (_v(bend.radius), _v(bend.arc_len), _v(bend.angle), _v(bend.chord), _v(bend.rise))
    th = math.radians(ang) if ang is not None else None
    if th is not None and th >= 2 * math.pi:
        raise Unsolved("弯的角度要小于 360 度")
    if r is not None and th is not None:
        pass
    elif r is not None and ln is not None:
        th = ln / r
    elif ln is not None and th is not None:
        r = ln / th
    elif r is not None and c is not None:
        if c > 2 * r + 1e-6:
            raise Unsolved("弦长比直径还长，这段弧画不出来")
        th = 2 * math.asin(min(1.0, c / (2 * r)))
    elif r is not None and h is not None:
        if h > 2 * r:
            raise Unsolved("拱高比直径还大，这段弧画不出来")
        th = 2 * math.acos(max(-1.0, 1 - h / r))
    elif c is not None and h is not None:
        r = (c * c / 4 + h * h) / (2 * h)
        th = 2 * math.asin(min(1.0, c / (2 * r)))
        if h > r:
            th = 2 * math.pi - th
    elif c is not None and th is not None:
        r = c / (2 * math.sin(th / 2))
    elif ln is not None and c is not None:
        if c >= ln:
            raise Unsolved("弦长要比弧长短")
        th = _bisect(lambda t: math.sin(t / 2) / (t / 2) - c / ln, 1e-6, 2 * math.pi - 1e-6)
        r = ln / th
    elif ln is not None and h is not None:
        th = _bisect(lambda t: (1 - math.cos(t / 2)) / t - h / ln, 1e-6, 2 * math.pi - 1e-6)
        r = ln / th
    elif h is not None and th is not None:
        r = h / (1 - math.cos(th / 2))
    else:
        raise Unsolved("弯的半径、弧长、角度、弦长、拱高至少要给两样")
    if th <= 0 or th >= 2 * math.pi or r <= 0:
        raise Unsolved("这几个量拼不成一段弧")
    given = [v for v in (r, ln, ang, c, h) if v is not None]
    dec = max((_written_decimals(v) for v in given), default=0)
    geom = BendGeom(r, r * th, math.degrees(th), 2 * r * math.sin(th / 2), r * (1 - math.cos(th / 2)),
                    a=_v(bend.straight_a) or 0.0, b=_v(bend.straight_b) or 0.0, thickness=_v(bend.thickness) or 0.0,
                    arc_decimals=dec)
    if geom.thickness >= r:
        raise Unsolved("厚度比弯的半径还大")
    notes = []
    for given, got, zh, tol in ((bend.radius, geom.radius, "半径", _TOL_MM), (bend.arc_len, geom.arc_len, "弧长", _TOL_MM),
                                (bend.chord, geom.chord, "弦长", _TOL_MM), (bend.rise, geom.rise, "拱高", _TOL_MM),
                                (bend.angle, geom.angle, "角度", _TOL_DEG)):
        v = _v(given)
        if v is not None and abs(v - got) > max(tol, got * 0.002):
            notes.append(f"按另外几个量算出来的{zh}是 {fmt_num(round(got, 1))}，图上写的是 {fmt_num(v)}")
    geom.notes = tuple(notes)
    return geom


# ---------------------------------------------------------------- 1-1 剖面（按 1:1）

def _block(doc, prefix: str):
    n = 1
    while f"{prefix}{n}" in doc.blocks:
        n += 1
    return doc.blocks.new(name=f"{prefix}{n}")


def _heading(theta: float) -> Pt:
    """弧转过 theta（弧度）之后的走向（起头朝下）。"""
    return (math.sin(theta), -math.cos(theta))


def section_paths(geom: BendGeom) -> tuple[list[Seg], list[Seg], dict]:
    """剖面的两条线（鼓出去那一面、里面那一面）与几个要标的点。局部坐标：弧从 (0, 0) 起头朝下、往右拐，圆心在 (R, 0)。"""
    r, th = geom.radius, math.radians(geom.angle)
    c = (r, 0.0)
    a1 = (0.0, 0.0)
    b1 = (r - r * math.cos(th), -r * math.sin(th))
    way = _heading(th)
    a0 = (0.0, geom.a)
    b2 = g.add(b1, g.mul(way, geom.b))
    outer: list[Seg] = []
    if geom.a > 0:
        outer.append(g.line(a0, a1))
    outer.append(Seg(a1, b1, c, True))
    if geom.b > 0:
        outer.append(g.line(b1, b2))
    inner: list[Seg] = []
    t = geom.thickness
    if t > 0:
        n_end = g.left(way)                      # 走向的左手边 = 朝圆心
        ia0, ia1 = (t, geom.a), (t, 0.0)
        ib1 = g.add(b1, g.mul(n_end, t))
        ib2 = g.add(b2, g.mul(n_end, t))
        if geom.a > 0:
            inner.append(g.line(ia0, ia1))
        inner.append(Seg(ia1, ib1, c, True))
        if geom.b > 0:
            inner.append(g.line(ib1, ib2))
    pi = (0.0, -r * math.tan(th / 2)) if geom.angle < 179.0 else None
    return outer, inner, {"a0": a0, "a1": a1, "b1": b1, "b2": b2, "c": c, "pi": pi, "way": way}


def draw_section(doc, msp, geom: BendGeom, std: Std, top_left: Pt, extra_dims: list) -> tuple[float, float]:
    """画 1-1 剖面：块 + 标注 + 标题。`top_left` 是这张图左上角摆在哪；返回占的 (宽, 高)。"""
    outer, inner, k = section_paths(geom)
    x0, y0, x1, y1 = g.bbox(outer + inner)
    # 剖面常常比立面小得多：字高跟着剖面的大小走（不超过细部尺寸的字高），斜划与间隙由 `emit.small` 跟着缩
    h = max(8.0, min(std.n("dim.h_detail"), max(x1 - x0, y1 - y0) * 0.05))
    shrink = emit.small(std, h)
    pad = (std.n("dim.first_offset") + std.n("arc.offset")) * shrink + h * 3.0
    off = (top_left[0] - x0 + pad, top_left[1] - y1 - pad)
    block = _block(doc, "BZ-剖面-")
    row = std.line("section")
    emit.add_polyline(block, outer, row)
    if inner:
        emit.add_polyline(block, inner, row)
        block.add_lwpolyline([outer[0].a, inner[0].a], dxfattribs=row)
        block.add_lwpolyline([outer[-1].b, inner[-1].b], dxfattribs=row)
    if k["pi"] is not None:
        emit.add_polyline(block, [g.line(k["a1"], k["pi"]), g.line(k["pi"], k["b1"])], row, dashed=True)
    msp.add_blockref(block.name, off, dxfattribs={"layer": row["layer"]})

    first = std.n("dim.first_offset") * 0.6 * shrink
    dims: list[Dim] = []
    if geom.a > 0:
        dims.append(Dim("lin", k["a0"], k["a1"], (-first, geom.a / 2.0), 90.0, geom.a, h))
    if geom.b > 0:
        out_n = g.mul(g.left(k["way"]), -1.0)
        mid = ((k["b1"][0] + k["b2"][0]) / 2.0, (k["b1"][1] + k["b2"][1]) / 2.0)
        dims.append(Dim("aligned", k["b1"], k["b2"], g.add(mid, g.mul(out_n, first)), value=geom.b, h=h))
    arc = outer[1] if geom.a > 0 else outer[0]
    dims.append(Dim("arc", arc.a, arc.b, value=geom.arc_len, h=h, seg=arc,
                    text=emit.shown_number(round(geom.arc_len, geom.arc_decimals))))
    mid_pt = arc.mid()
    # 半径的引线落在弧的后半段（拱高标在正中，两样错开），朝圆心那一侧引出去
    a_start = g.angle_deg(g.sub(arc.a, k["c"]))
    r_pt = g.polar(k["c"], geom.radius, a_start + geom.angle * 0.78)
    dims.append(Dim("radius", k["c"], r_pt, value=geom.radius, h=h,
                    lead=g.angle_deg(g.unit(g.sub(k["c"], r_pt)))))
    dims.append(Dim("aligned", k["a1"], k["b1"], k["a1"], value=geom.chord, h=h, on_line=True, text_at=0.62))
    chord_mid = ((k["a1"][0] + k["b1"][0]) / 2.0, (k["a1"][1] + k["b1"][1]) / 2.0)
    dims.append(Dim("aligned", chord_mid, mid_pt, chord_mid, value=geom.rise, h=h, on_line=True))
    if k["pi"] is not None:
        dims.append(Dim("angular", k["pi"], k["pi"], value=180.0 - geom.angle, h=h, angle=geom.angle - 90.0,
                        lead=90.0))
    for d in dims:
        emit.add_dim(doc, msp, d, std, off)
        extra_dims.append(d)

    note_h = std.n("text.label_h")
    bottom = off[1] + y0 - pad
    title = std.s("notes.section_title")
    if title:
        emit.add_text(msp, title, (off[0] + x0, bottom - note_h), note_h, std)
        bottom -= note_h * 1.6
    square = std.s("notes.square_legs")
    if square and abs(geom.angle - 90.0) <= _TOL_DEG and geom.a > 0 and geom.b > 0:
        emit.add_text(msp, square, (off[0] + x0, bottom - note_h), note_h, std)
        bottom -= note_h * 1.6
    width = (x1 - x0) + 2 * pad
    return width, top_left[1] - bottom


def elevation_marks(msp, view, std: Std) -> None:
    """立面两侧的剖切记号「1 ⌐ ¬ 1」：半高处各一条小折线加一个「1」。"""
    x0, y0, x1, y1 = view.pane.box
    ox, oy = view.off
    row = std.line("dim")
    h = std.n("text.label_h")
    y = (y0 + y1) / 2.0 + oy
    arm = h * 1.2
    left = x0 + ox - view.annot.margin.get("left", 0.0) - arm * 0.6
    right = x1 + ox + view.annot.margin.get("right", 0.0) + arm * 0.6
    msp.add_lwpolyline([(left, y), (left - arm, y), (left - arm, y - arm * 0.6)], dxfattribs=row)
    msp.add_lwpolyline([(right, y), (right + arm, y), (right + arm, y - arm * 0.6)], dxfattribs=row)
    emit.add_text(msp, "1", (left - arm, y - arm * 0.6 - h * 1.1), h, std, align="CENTER")
    emit.add_text(msp, "1", (right + arm, y - arm * 0.6 - h * 1.1), h, std, align="CENTER")
    m = view.annot.margin
    m["left"] = m.get("left", 0.0) + arm * 2.2
    m["right"] = m.get("right", 0.0) + arm * 2.2


# ---------------------------------------------------------------- 分面示意（不按比例）

def draw_stack(doc, msp, lites, std: Std, top_left: Pt, *, curved: bool, cavity: bool, width: float) -> tuple[float, float]:
    """分面示意：每一片一条带子，旁边写「室内 / 室外」与规格。`lites` 从室内那一片排到室外那一片。
    返回占的 (宽, 高)。一个尺寸都不标（示意图不按比例）。"""
    rows = [(str(x.side or ""), str(x.text.v or "").strip()) for x in lites]
    if not rows:
        return 0.0, 0.0
    h = std.n("text.spec_h")
    span = max(width, h * 14)
    band = h * 0.45                              # 一片的厚（示意）
    gap = band * 1.1 if cavity else band * 0.25  # 片与片之间
    sag = span * 0.07 if curved else 0.0         # 弯的：中间往下垂多少（示意）
    words = {"inner": std.s("notes.inner"), "outer": std.s("notes.outer")}
    text_rows = [[s for s in (words.get(side, ""), text) if s] for side, text in rows]
    above = text_rows[0]                         # 第一片（室内）的字写在上面
    below = [ln for tr in text_rows[1:] for ln in tr] if len(rows) > 1 else []
    top_h = len(above) * h * 1.5 + h * 1.2
    x0, y_top = top_left[0], top_left[1] - top_h
    block = _block(doc, "BZ-分面-")
    row = std.line("section")

    def strip(y: float) -> list[Seg]:
        """一条带子的上沿（局部坐标，y 是两头的高度）。"""
        a, b = (0.0, y), (span, y)
        if not curved:
            return [g.line(a, b)]
        r = (span * span / 4 + sag * sag) / (2 * sag)
        return [g.arc_through(a, b, r, bulge_left=False)]

    y = 0.0
    tops: list[float] = []
    for i in range(len(rows)):
        up, down = strip(y), strip(y - band)
        emit.add_polyline(block, up, row)
        emit.add_polyline(block, down, row)
        block.add_lwpolyline([(0.0, y), (0.0, y - band)], dxfattribs=row)
        block.add_lwpolyline([(span, y), (span, y - band)], dxfattribs=row)
        tops.append(y)
        if i < len(rows) - 1:
            if cavity:
                for bx in (0.0, span - gap):     # 两头的间隔条：一个方框打叉
                    box = [(bx, y - band), (bx + gap, y - band), (bx + gap, y - band - gap), (bx, y - band - gap)]
                    block.add_lwpolyline(box, close=True, dxfattribs=row)
                    block.add_lwpolyline([box[0], box[2]], dxfattribs=row)
                    block.add_lwpolyline([box[1], box[3]], dxfattribs=row)
            y -= band + gap
    bottom_local = y - band - sag
    off = (x0, y_top)
    msp.add_blockref(block.name, off, dxfattribs={"layer": row["layer"]})

    dim_row = std.line("dim")
    # 字与引线：室内那一片在上，其余在下
    ty = top_left[1] - h
    for line in above:
        emit.add_text(msp, line, (x0 + span * 0.38, ty), h, std)
        ty -= h * 1.5
    if above:
        msp.add_lwpolyline([(x0 + span * 0.45, ty + h * 0.9), (x0 + span * 0.55, y_top + tops[0] - sag * 0.9)],
                           dxfattribs=dim_row)
    by = y_top + bottom_local - h * 1.6
    if below:
        msp.add_lwpolyline([(x0 + span * 0.45, y_top + tops[-1] - band - sag * 0.9), (x0 + span * 0.5, by + h * 1.1)],
                           dxfattribs=dim_row)
    for line in below:
        emit.add_text(msp, line, (x0 + span * 0.2, by), h, std)
        by -= h * 1.5
    return span, top_left[1] - (by + h * 1.2 if below else y_top + bottom_local)

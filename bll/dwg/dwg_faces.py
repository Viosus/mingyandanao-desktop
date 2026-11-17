# -*- coding: utf-8 -*-
"""DWG / DXF 上**分格画**的玻璃：从编号出发、沿着线走出围着它的那一圈，那一圈就是这一片
（2026-10-28 用户「排查dwg格式里面的异形玻璃读取」，比对组组4《北立面异形玻璃尺寸》的 D-XY 那一块）。

**为什么 `features` 的闭合环不够**：幕墙立面常画成分格——一条中心线、两侧各一道往里缩的线（胶缝），玻璃之间共用边，
斜着切的线一头搭在另一条线的中间（丁字口，那条线在那儿没有顶点）。按「端点相接、每个顶点恰好接两段」拼环，
整块分格是一个连通的图、一个环都拼不出来——D-XY-01～12 这 12 片在这张图上一片都没读出尺寸，只有编号文字。
员工的订货明细上 D-XY-01 写高 2235、宽 2562：正是左边、顶上两道内缩线与斜着那道内缩线围出来的三角形的外接矩形
（程序沿着这三道线走出来 2235 × 2562）。

**怎么走**（零模型，参数借 `features` 段）：
1. 取编号附近的 LINE、多段线（含圆弧段）、ARC，圆弧按小弦长展开成一段段短直线（记着是曲线），按格子建索引；
   **虚线、点划线不算边**（轴线、开启线、看不见的线；组4 那张图上把 D-XY-02 从中间切开的那几条竖线是灰色虚线 `Ant-KX`，
   员工 D-XY-02 写宽 6588，正是不算那条虚线时的宽）；
2. 从编号往右打一条水平射线，碰到的第一条线就是围着它那一圈上的一段；沿着这段线走（编号留在左手边），
   走到下一个交点（含丁字口：别的线一头搭在这条线上）或这段线的头，就在那儿**往左拐得最急的那条线**上接着走，
   直到回到出发的那一段——走过的点就是这一圈。只走编号周围那几条线，不把整张图的线两两求交
   （第一版两两求交，37MB 的友玻西客站要 8 分多钟）；
3. 走出来的这一圈要过几道闸：顺着逆时针转（顺时针 = 碰到的是面里的一个小岛，编号所在的面里画着别的东西）；
   两条边都在 `min_outline`～`max_outline` 之间（走出 `max_outline` 的范围就停）；圈里没有别的编号；
   圈里没画别的线（围着一整张小图的图框里全是线，不是一片玻璃）；短边至少是编号字高的 3 倍、
   矮的那种两边同一行上不挨着写数（画在格子里的料单表，一格也是一圈）。
4. 形状：曲线段并起来弦长超过短边 `face_small_curve_frac` 的、或长直边不是正好四条横平竖直的，是异形
   （同 `features._component_shape` 的口径：斜着画的矩形也算异形）。

**只给闭合环与外面最近那条编号都没认上的编号用**：能拼成环的照旧按环读（孔、门夹在那条路上数）；这里读出的片只有
外形与形状，不数孔与门夹（分格画的立面图上本来就不画）。读不了不抛。**样本只有这一张图**，别的绘图室的分格画法没验过，
产出恒「未经核对」。
"""
from __future__ import annotations

import logging
import math
from collections import defaultdict
from dataclasses import dataclass

from bll.dwg.geom import xy

log = logging.getLogger(__name__)

#: 编号附近多远的线拿来走（`max_outline` 的倍数）：比最大的玻璃还远的线围不出这一片
FACE_WINDOW_FRAC = 1.0
#: 一页最多拿多少段线（太密的图纸不走，说一句）
MAX_SEGMENTS = 200000
#: 走一圈最多走几步（一片玻璃的轮廓再复杂也走不到这么多步；走不完的不认）
MAX_STEPS = 4000
#: 圈的短边至少是编号字高的几倍（画在格子里的料单表一行只有字高的两三倍）
MIN_SIDE_TEXT = 3.0
#: 圈里别的线（一头落在圈里的）总长超过圈周长的这个比例：圈里画着东西，不是一片玻璃
MAX_INNER_LINE_FRAC = 0.5
#: 矮的圈（不到字高的这么多倍）两边同一行上挨着写着数：料单表的一行，不是玻璃
TABLE_ROW_TEXT = 6.0


@dataclass
class Seg:
    """一段直线（圆弧展开的那几段也是直线，`curve` 记着它原来是曲线）。字段同 `pdf_figures._Seg`，并共线直线那一份照用。"""

    a: tuple
    b: tuple
    pts: list
    curve: bool
    obj: int
    r: float = 0.0
    #: 这一段原来那条圆弧的圆心（直线是 None）：走出来的那一圈拿它认形状、配半径标注（2026-11-16）
    c: tuple | None = None


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _cross(ax, ay, bx, by) -> float:
    return ax * by - ay * bx


# ---------------------------------------------------------------- 取线

def _dashed_names(doc) -> set:
    """这份图纸里画出来是断开的线型（虚线、点划线）的名字（大写）。"""
    out: set = set()
    if doc is None:
        return out
    try:
        for lt in doc.linetypes:
            if _pattern_length(lt) > 0:
                out.add(str(lt.dxf.name).upper())
    except Exception:  # noqa: BLE001
        return out
    return out


def _pattern_length(lt) -> float:
    """线型一节花样有多长（实线是 0）：LTYPE 的组码 40。"""
    try:
        for tag in lt.pattern_tags.tags:
            if tag.code == 40:
                return abs(float(tag.value))
    except Exception:  # noqa: BLE001
        return 0.0
    return 0.0


def _is_dashed(e, doc, dashed: set) -> bool:
    """实体画出来是不是断开的线：自己的线型，「随层」的看图层的。"""
    if not dashed:
        return False
    name = str(e.dxf.get("linetype", "BYLAYER") or "BYLAYER").upper()
    if name == "BYLAYER":
        try:
            layer = doc.layers.get(e.dxf.layer)
            name = str(layer.dxf.get("linetype", "CONTINUOUS") or "CONTINUOUS").upper()
        except Exception:  # noqa: BLE001
            return False
    return name in dashed


#: 圆弧按角度展开：每段不超过这么多度、一条弧最多这么多段（按弦高展开时，半径几公里的弧一条就是几千个点——
#: 37MB 的友玻西客站有 3459 条这种弧，展开成 1300 万个点，读一张图要 8 分多钟）
ARC_STEP_DEG = 7.5
ARC_MAX_PIECES = 48


def arc_points(e) -> list:
    """一条 ARC 从起点到终点（逆时针）的点。坏圆弧只取两头；连两头都取不出回 []。"""
    try:
        sa, ea = float(e.dxf.start_angle), float(e.dxf.end_angle)
        span = (ea - sa) % 360.0 or 360.0
        n = max(2, min(ARC_MAX_PIECES, int(math.ceil(span / ARC_STEP_DEG))))
        return [(float(p.x), float(p.y)) for p in e.vertices([sa + span * k / n for k in range(n + 1)])]
    except Exception:  # noqa: BLE001 - 坏圆弧：只取两头
        try:
            sp, ep = e.start_point, e.end_point
            return [(float(sp.x), float(sp.y)), (float(ep.x), float(ep.y))]
        except Exception:  # noqa: BLE001
            return []


def _segments(layout, window: tuple) -> list[Seg]:
    x0, y0, x1, y1 = window
    out: list[Seg] = []
    doc = getattr(layout, "doc", None)
    dashed = _dashed_names(doc)

    def near(p, q) -> bool:
        return not (max(p[0], q[0]) < x0 or min(p[0], q[0]) > x1 or max(p[1], q[1]) < y0 or min(p[1], q[1]) > y1)

    def add_line(a, b, obj: int, curve: bool = False, r: float = 0.0, c=None) -> None:
        if _dist(a, b) <= 1e-6 or not near(a, b):
            return
        out.append(Seg(a, b, [a, b], curve, obj, r, c))

    def add_arc(e, obj: int) -> None:
        try:
            r = float(e.dxf.radius)
            c = xy(e, e.dxf.center)
        except Exception:  # noqa: BLE001
            r, c = 0.0, None
        pts = arc_points(e)
        for i in range(len(pts) - 1):
            add_line(pts[i], pts[i + 1], obj, True, r, c)

    for k, e in enumerate(layout):
        t = e.dxftype()
        if t not in ("LINE", "ARC", "LWPOLYLINE", "POLYLINE"):
            continue
        try:
            if _is_dashed(e, doc, dashed):
                continue
            if t == "LINE":
                add_line(xy(e, e.dxf.start), xy(e, e.dxf.end), k)
            elif t == "ARC":
                add_arc(e, k)
            else:
                if t == "POLYLINE" and not e.is_2d_polyline:
                    continue
                for v in e.virtual_entities():
                    vt = v.dxftype()
                    if vt == "LINE":
                        add_line(xy(v, v.dxf.start), xy(v, v.dxf.end), k)
                    elif vt == "ARC":
                        add_arc(v, k)
        except Exception:  # noqa: BLE001 - 坏实体跳过
            continue
        if len(out) > MAX_SEGMENTS:
            break
    return out


# ---------------------------------------------------------------- 格子索引

class _Grid:
    """线段按经过的格子建索引（查一个点、一段线附近有哪几条线）。"""

    def __init__(self, segs: list[Seg], cell: float):
        self.segs = segs
        self.cell = cell
        self.cells: dict = defaultdict(list)
        for i, s in enumerate(segs):
            for c in self._cells_on(s.a, s.b):
                self.cells[c].append(i)

    def _key(self, p) -> tuple:
        return int(math.floor(p[0] / self.cell)), int(math.floor(p[1] / self.cell))

    def _cells_on(self, a, b) -> set:
        n = max(1, int(math.ceil(_dist(a, b) / (0.5 * self.cell))))
        out = set()
        for j in range(n + 1):
            t = j / n
            out.add(self._key((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)))
        return out

    def near_point(self, p) -> set:
        cx, cy = self._key(p)
        out: set = set()
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                out.update(self.cells.get((cx + dx, cy + dy), ()))
        return out

    def along(self, a, b) -> set:
        out: set = set()
        for cx, cy in self._cells_on(a, b):
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    out.update(self.cells.get((cx + dx, cy + dy), ()))
        return out

    def in_box(self, box) -> set:
        cx0, cy0 = self._key((box[0], box[1]))
        cx1, cy1 = self._key((box[2], box[3]))
        out: set = set()
        if (cx1 - cx0 + 1) * (cy1 - cy0 + 1) > 250000:
            return set(range(len(self.segs)))
        for cx in range(cx0, cx1 + 1):
            for cy in range(cy0, cy1 + 1):
                out.update(self.cells.get((cx, cy), ()))
        return out


def _param(s: Seg, p) -> float:
    dx, dy = s.b[0] - s.a[0], s.b[1] - s.a[1]
    n2 = dx * dx + dy * dy
    return ((p[0] - s.a[0]) * dx + (p[1] - s.a[1]) * dy) / n2 if n2 > 0 else 0.0


def _point_seg_dist(p, s: Seg) -> float:
    t = max(0.0, min(1.0, _param(s, p)))
    return _dist(p, (s.a[0] + (s.b[0] - s.a[0]) * t, s.a[1] + (s.b[1] - s.a[1]) * t))


def _hit(s: Seg, u: Seg, tol: float):
    """两段线的交点在 `s` 上的参数（`u` 上的交点允许出头 tol，丁字口）。不相交、平行回 None。"""
    dx1, dy1 = s.b[0] - s.a[0], s.b[1] - s.a[1]
    dx2, dy2 = u.b[0] - u.a[0], u.b[1] - u.a[1]
    l1, l2 = math.hypot(dx1, dy1), math.hypot(dx2, dy2)
    den = _cross(dx1, dy1, dx2, dy2)
    if l1 <= 0 or l2 <= 0 or abs(den) <= 1e-9 * l1 * l2:
        return None
    wx, wy = u.a[0] - s.a[0], u.a[1] - s.a[1]
    t = _cross(wx, wy, dx2, dy2) / den
    v = _cross(wx, wy, dx1, dy1) / den
    tt, tv = tol / l1, tol / l2
    if -tt <= t <= 1 + tt and -tv <= v <= 1 + tv:
        return max(0.0, min(1.0, t))
    return None


# ---------------------------------------------------------------- 沿着线走一圈

def _ray_hit(grid: _Grid, p, reach: float, tol: float):
    """从 p 往右的水平射线碰到的第一条线：(线的下标, 碰到的点)。"""
    segs = grid.segs
    best = None
    x = p[0]
    end = p[0] + reach
    step = grid.cell
    seen: set = set()
    while x <= end:
        cand = grid.along((x, p[1]), (min(x + step, end), p[1])) - seen
        seen |= cand
        for i in cand:
            s = segs[i]
            if (s.a[1] - p[1]) * (s.b[1] - p[1]) > 0 or abs(s.b[1] - s.a[1]) <= 1e-9:
                continue                        # 不跨这一行、或是横线（跟射线平行）
            t = (p[1] - s.a[1]) / (s.b[1] - s.a[1])
            hx = s.a[0] + (s.b[0] - s.a[0]) * t
            if hx <= p[0] + tol or hx > end:
                continue
            if best is None or hx < best[1][0]:
                best = (i, (hx, p[1]))
        if best is not None and best[1][0] <= x + step:
            return best
        x += step
    return best


def _next_vertex(grid: _Grid, i: int, sign: int, frm, tol: float):
    """顺着第 i 段线、往 `sign` 那头（+1 = 往 b）从 `frm` 走，碰到的下一个交点或这段线的头。"""
    s = grid.segs[i]
    t0 = _param(s, frm)
    length = _dist(s.a, s.b)
    eps = tol / max(length, 1e-9)
    end_t = 1.0 if sign > 0 else 0.0
    best_t = end_t
    end_pt = s.b if sign > 0 else s.a
    for j in grid.along(frm, end_pt):
        if j == i:
            continue
        t = _hit(s, grid.segs[j], tol)
        if t is None:
            continue
        if sign > 0 and t0 + eps < t < best_t:
            best_t = t
        elif sign < 0 and best_t < t < t0 - eps:
            best_t = t
    return (s.a[0] + (s.b[0] - s.a[0]) * best_t, s.a[1] + (s.b[1] - s.a[1]) * best_t)


def _outgoing(grid: _Grid, v, tol: float) -> list:
    """从点 v 出去能走的方向：[(线的下标, 往哪头, 方向角)]。"""
    out = []
    for j in grid.near_point(v):
        s = grid.segs[j]
        if _point_seg_dist(v, s) > tol:
            continue
        da, db = _dist(v, s.a), _dist(v, s.b)
        ang_b = math.atan2(s.b[1] - v[1], s.b[0] - v[0])
        ang_a = math.atan2(s.a[1] - v[1], s.a[0] - v[0])
        if db > tol:
            out.append((j, +1, ang_b))
        if da > tol:
            out.append((j, -1, ang_a))
    return out


def trace(grid: _Grid, p, *, reach: float, tol: float, legs: list | None = None):
    """从 p 出发走出围着它的那一圈：回 [(点, 这一段原来是不是曲线)]（逆时针），走不出回 None。
    `legs` 给一个空表时，走成了就往里填每一段走的是哪条线（`grid.segs` 的下标，与回的那一圈一一对应）。"""
    first = _ray_hit(grid, p, reach, tol)
    if first is None:
        return None
    i, start = first
    s = grid.segs[i]
    dx, dy = s.b[0] - s.a[0], s.b[1] - s.a[1]
    sign = 1 if _cross(dx, dy, p[0] - start[0], p[1] - start[1]) > 0 else -1
    lim = (p[0] - reach, p[1] - reach, p[0] + reach, p[1] + reach)
    cur, frm = (i, sign), start
    first_leg = cur
    first_vertex = None
    ring: list = []
    walked: list = []
    for _step in range(MAX_STEPS):
        v = _next_vertex(grid, cur[0], cur[1], frm, tol)
        if not (lim[0] <= v[0] <= lim[2] and lim[1] <= v[1] <= lim[3]):
            return None                         # 走出了最大一片玻璃的范围
        curve = grid.segs[cur[0]].curve
        if first_vertex is None:
            first_vertex = v
        elif cur == first_leg and _dist(v, first_vertex) <= tol:
            ring.append((frm, curve))
            walked.append(cur[0])
            if len(ring) < 4:
                return None
            if legs is not None:
                legs.extend(walked[1:])
            return ring[1:]                                 # 第一个点是射线碰到的那一点，在一条边的中间
        ring.append((frm, curve))
        walked.append(cur[0])
        # 到了 v：从「回头的方向」开始顺时针转，第一条能走的线（= 往左拐得最急的那条）
        seg = grid.segs[cur[0]]
        come = math.atan2((seg.b[1] - seg.a[1]) * cur[1], (seg.b[0] - seg.a[0]) * cur[1])
        back = come + math.pi
        best = None
        for j, sg, ang in _outgoing(grid, v, tol):
            cw = (back - ang) % (2 * math.pi)
            if cw <= 1e-6:
                cw = 2 * math.pi                # 原路回去：只在死胡同里走
            if best is None or cw < best[0]:
                best = (cw, (j, sg))
        if best is None:
            return None
        cur, frm = best[1], v
    return None


def _ring_area(pts: list) -> float:
    s = 0.0
    n = len(pts)
    for k in range(n):
        x1, y1 = pts[k]
        x2, y2 = pts[(k + 1) % n]
        s += x1 * y2 - x2 * y1
    return s / 2.0


# ---------------------------------------------------------------- 形状

def shape_of(ring: list, small_frac: float) -> str:
    """异形 / 矩形：曲线段并起来弦长超过短边 `small_frac` 的、或长直边不是正好四条横平竖直的，是异形。"""
    from bll.dwg.pdf_figures import _merge_straight  # noqa: PLC2701 - 同仓，并共线直线那一份只此一处

    pts = [p for p, _c in ring]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    short = max(1e-6, min(max(xs) - min(xs), max(ys) - min(ys)))
    edges = []
    for k, (p, c) in enumerate(ring):
        q = ring[(k + 1) % len(ring)][0]
        if _dist(p, q) > 1e-9:
            edges.append((Seg(p, q, [p, q], c, 0), True))
    merged = _merge_straight(edges)
    lines = []
    run = None
    for kind, a, b, _pts in merged + [("line", None, None, None)]:
        if kind == "curve":
            run = (a if run is None else run[0], b)
            continue
        if run is not None:
            if _dist(run[0], run[1]) > small_frac * short:
                return "异形"
            run = None
        if a is None:
            break
        if _dist(a, b) > small_frac * short:
            lines.append((a, b))
    if len(lines) != 4:
        return "异形"
    for a, b in lines:
        dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
        if min(dx, dy) > 0.01 * max(dx, dy, 1e-9):
            return "异形"
    return "矩形"


# ---------------------------------------------------------------- 对外

@dataclass
class FaceHit:
    label: int              # 编号在调用方 texts 里的下标
    box: tuple
    poly: list
    shape: str
    #: 这一圈的每条边（`bll/dwg/shapes.Edge`，圆弧带着圆心与半径）：认具体是什么形、量弧边用（2026-11-16）；拼不出是 None
    edges: list | None = None


def ring_edges(grid: _Grid, ring: list, legs: list) -> list | None:
    """走出来的那一圈 → 一条条边：直线段照直线，圆弧展开的那几小段带着原来那条弧的圆心与半径（`shapes.describe` 再把它们并回一条弧）。"""
    from bll.dwg import shapes

    if not ring or len(legs) != len(ring):
        return None
    out = []
    n = len(ring)
    for k in range(n):
        p, q = ring[k][0], ring[(k + 1) % n][0]
        if _dist(p, q) <= 1e-9:
            continue
        s = grid.segs[legs[k]]
        if s.curve and s.c is not None and s.r > 0:
            ccw = _cross(p[0] - s.c[0], p[1] - s.c[1], q[0] - s.c[0], q[1] - s.c[1]) > 0
            out.append(shapes.arc(s.c, s.r, p, q, ccw))
        else:
            out.append(shapes.line(p, q))
    return out or None


def faces_for_labels(layout, labels: list, others: list, *, lo: float, hi: float, snap: float,
                     small_frac: float, all_labels: list | None = None) -> list[FaceHit]:
    """`labels` = [(下标, 锚点, 字高)]（还没认上轮廓的编号），`others` = [(锚点, 字)]（这一页上别的文字），
    `all_labels` = 这一页上所有编号的锚点（认上了的也算：一圈里落了两个编号就不认）。回每个编号认上的那一圈。"""
    if not labels:
        return []
    from bll.dwg.pdf_figures import _inside  # noqa: PLC2701 - 同仓，点在多边形里只此一份

    reach = FACE_WINDOW_FRAC * hi
    xs = [a[0] for _i, a, _h in labels]
    ys = [a[1] for _i, a, _h in labels]
    window = (min(xs) - reach, min(ys) - reach, max(xs) + reach, max(ys) + reach)
    tol = max(snap, 1.0)
    segs = _segments(layout, window)
    if len(segs) > MAX_SEGMENTS:
        log.info("dwg_faces：%s 线太多（%d 段），没走", getattr(layout, "name", "?"), len(segs))
        return []
    if len(segs) < 3:
        return []
    grid = _Grid(segs, max(lo, 20.0 * tol))
    anchors = list(all_labels or [a for _i, a, _h in labels])
    numeric = [a for a, s in others if _looks_numeric(s)]
    out: list[FaceHit] = []
    for i, a, th in labels:
        legs: list = []
        ring = trace(grid, a, reach=hi, tol=tol, legs=legs)
        if not ring or _ring_area([p for p, _c in ring]) <= 0:
            continue                            # 走不出来、或碰到的是面里的一个小岛
        poly = [p for p, _c in ring]
        box = (min(p[0] for p in poly), min(p[1] for p in poly), max(p[0] for p in poly), max(p[1] for p in poly))
        edges = ring_edges(grid, ring, legs)
        if edges and any(e.kind == "arc" for e in edges):
            # 带弧边的：外接框连拱出去的那一截一起算（圆弧展开成折线，拱顶会少一点点）
            from bll.dwg import shapes

            box = shapes.bbox(edges)
        w, h = box[2] - box[0], box[3] - box[1]
        if w < lo or h < lo or w > hi or h > hi or not _inside(a, poly):
            continue
        if th and min(w, h) < MIN_SIDE_TEXT * th:
            continue                            # 格子比字高不了多少：料单表的一格
        if sum(1 for q in anchors if box[0] <= q[0] <= box[2] and box[1] <= q[1] <= box[3] and _inside(q, poly)) > 1:
            continue                            # 一圈里落了两个编号
        if _has_inner_lines(grid, poly, box, tol):
            continue
        if th and h < TABLE_ROW_TEXT * th and _row_of_numbers(numeric, box):
            continue
        out.append(FaceHit(label=i, box=box, poly=poly, shape=shape_of(ring, small_frac), edges=edges))
    return out


def _has_inner_lines(grid: _Grid, poly: list, box: tuple, tol: float) -> bool:
    """圈里画着别的线（一头落在圈里、离圈的边超过 tol 的那几段）总长超过周长的一半。"""
    from bll.dwg.pdf_figures import _inside  # noqa: PLC2701

    perim = sum(_dist(poly[k], poly[(k + 1) % len(poly)]) for k in range(len(poly)))
    edges = [Seg(poly[k], poly[(k + 1) % len(poly)], [], False, 0) for k in range(len(poly))]

    def strictly_in(q) -> bool:
        if not (box[0] < q[0] < box[2] and box[1] < q[1] < box[3]) or not _inside(q, poly):
            return False
        return all(_point_seg_dist(q, e) > 2 * tol for e in edges)

    inner = 0.0
    for j in grid.in_box(box):
        s = grid.segs[j]
        if strictly_in(s.a) or strictly_in(s.b):
            inner += _dist(s.a, s.b)
            if inner > MAX_INNER_LINE_FRAC * perim:
                return True
    return False


def _row_of_numbers(numeric: list, box: tuple) -> bool:
    """这一格左右同一行上（三倍宽以内）写着两个以上的数：料单表的一行。"""
    w = box[2] - box[0]
    n = 0
    for q in numeric:
        if box[1] <= q[1] <= box[3] and (box[0] - 3 * w <= q[0] < box[0] or box[2] < q[0] <= box[2] + 3 * w):
            n += 1
            if n >= 2:
                return True
    return False


def _looks_numeric(s: str) -> bool:
    t = str(s or "").replace(" ", "").replace("×", "x").replace("*", "x").replace("X", "x")
    parts = [x for x in t.split("x") if x]
    return bool(parts) and all(x.replace(".", "", 1).isdigit() for x in parts)

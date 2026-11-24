# -*- coding: utf-8 -*-
"""一圈轮廓是什么形状、它的关键尺寸各是多少（2026-11-16）。

**为什么要有这个**：用户报「明言大脑没法读出 CAD 文件里面的半径直径弧长等内容，需要对于圆形、椭圆形、梯形、平行四边形
等形状进行读取上的加强」。在此之前读图那几条路（`features` / `pieces` / `dwg_faces`）对一圈轮廓只说两个字——「矩形」或
「异形」，外加外接框的宽高：圆形玻璃读不出直径、拱形读不出半径与弧长、梯形只有外接框、读不出上底下底；圆（CIRCLE）只当孔数、
椭圆（ELLIPSE）根本不进轮廓。数几何是程序的事（铁律 1），这里把「是什么形、每一样尺寸多少」算出来，交给清单与模型的是字。

**怎么认**（都是确定性的几何，零模型、零 Qt、不读库不写文件）：
一圈轮廓 = 首尾相接的几条边（`Edge`：直线 / 圆弧 / 曲线）。先把共线的直线、同心同半径的圆弧并成一条，再按边数与边的关系认：
- 只有直线：三角形（直角 / 等腰 / 等边）、矩形（正放 / 斜放）、平行四边形、菱形、梯形（直角 / 等腰）、切角矩形、L 形、N 边形；
- 带圆弧：圆形、半圆形、弓形、扇形、拱形（三条直边 + 一条弧顶）、圆角矩形、跑道形（腰圆）、扇环形（弯玻璃的平面：同心的内外两条弧）；
  认不出是哪一种的写「异形（带弧边）」，每条直边、每条弧边照列；
- 带椭圆弧 / 样条：「异形（带曲线边）」，只给直边。
每条弧边都给：半径、弧长、弦长、拱高、圆心角（`ArcInfo`）。

**口径**（别改松）：
- 平行 / 垂直 / 横平竖直的容差是 `TOL_ANGLE`（约 0.57°），与 `features._component_shape` 判「矩形」的那一条同一个数——
  两处各写一个数，就会出现这边说矩形、那边说平行四边形；
- 「矩形」只指**正放**的（四条边横平竖直）；斜着画的矩形叫「斜放的矩形」（`features` 那边照旧算异形，2026-10-28 的口径）；
- 尺寸是**图上量的**（几何），不是标注印的数——标注印的数由 `features` 另挂（`Figure.curve_dims`），两样都摆出来、不互相顶；
- 认不出就说认不出（`kind` 空着 / 「异形」），不往最像的那一种上靠（铁律 3）。

**矢量图纸 PDF 那条路也用这一份**（`pdf_figures`，同日）：PDF 里的弧边是贝塞尔曲线，`fit_arc` 把落在同一段圆弧上的
一串点认回圆心与半径（落不上的照曲线，不硬当圆弧）；按图上的比例量出来的尺寸过一遍 `rounded`（取整到毫米）再写成字。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from bll.numfmt import fmt_num

#: 平行 / 垂直 / 横平竖直：两个方向夹角的正弦（或余弦）不超过它。同 `features._component_shape` 的 0.01
TOL_ANGLE = 0.01
#: 圆弧展开成折线：每段不超过这么多度、一条弧最多这么多段（同 `dwg_faces.ARC_STEP_DEG` 的量级）
ARC_STEP_DEG = 7.5
ARC_MAX_PIECES = 96
_TWO_PI = 2.0 * math.pi

_CN_NUM = {5: "五", 6: "六", 7: "七", 8: "八", 9: "九", 10: "十"}


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _eq(a: float, b: float, tol: float) -> bool:
    """两个长度算不算一样：差不超过 tol，或不超过大的那个的千分之一。"""
    return abs(a - b) <= max(tol, 1e-3 * max(abs(a), abs(b)))


# ---------------------------------------------------------------- 边

@dataclass
class Edge:
    """轮廓上的一条边。`kind`：line（直线）/ arc（圆弧）/ curve（椭圆弧、样条：只知道它经过的点）。"""

    kind: str
    a: tuple[float, float]
    b: tuple[float, float]
    center: tuple[float, float] | None = None
    radius: float = 0.0
    ccw: bool = True                       # 圆弧：从 a 走到 b 是不是逆时针
    sweep: float = 0.0                     # 圆弧：圆心角（弧度，正数；整圆是 2π）
    pts: list = field(default_factory=list)   # 曲线：经过的点（含两头）
    tag: object = None                     # 调用方自己的记号（这条边是图上哪个实体），调头时跟着走

    @property
    def full(self) -> bool:
        return self.kind == "arc" and self.sweep >= _TWO_PI - 1e-6

    @property
    def length(self) -> float:
        if self.kind == "arc":
            return self.radius * self.sweep
        if self.kind == "curve" and len(self.pts) >= 2:
            return sum(_dist(self.pts[k], self.pts[k + 1]) for k in range(len(self.pts) - 1))
        return _dist(self.a, self.b)

    @property
    def chord(self) -> float:
        return _dist(self.a, self.b)

    @property
    def rise(self) -> float:
        """拱高：弧的中点到弦的距离。"""
        if self.kind != "arc":
            return 0.0
        return self.radius * (1.0 - math.cos(min(self.sweep, _TWO_PI) / 2.0))

    def reversed(self) -> "Edge":
        return Edge(self.kind, self.b, self.a, self.center, self.radius, not self.ccw, self.sweep,
                    list(reversed(self.pts)), self.tag)

    def _start_angle(self) -> float:
        return math.atan2(self.a[1] - self.center[1], self.a[0] - self.center[0])

    def points(self) -> list:
        """从 a 走到 b 的点（直线两个点，圆弧展开成几段，曲线照它经过的点）。"""
        if self.kind == "curve":
            return list(self.pts) if len(self.pts) >= 2 else [self.a, self.b]
        if self.kind != "arc" or self.center is None or self.radius <= 0 or self.sweep <= 0:
            return [self.a, self.b]
        n = max(2, min(ARC_MAX_PIECES, int(math.ceil(math.degrees(self.sweep) / ARC_STEP_DEG))))
        a0 = self._start_angle()
        sign = 1.0 if self.ccw else -1.0
        cx, cy = self.center
        pts = [(cx + self.radius * math.cos(a0 + sign * self.sweep * k / n),
                cy + self.radius * math.sin(a0 + sign * self.sweep * k / n)) for k in range(n + 1)]
        pts[0] = self.a
        if not self.full:
            pts[-1] = self.b
        return pts

    def extent(self) -> tuple[float, float, float, float]:
        """这条边的外接框。圆弧**连拱出去的那一截一起算**（只按两个端点算，拱形玻璃的高会少一截拱高）。"""
        if self.kind == "curve":
            pts = self.points()
            return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
        xs, ys = [self.a[0], self.b[0]], [self.a[1], self.b[1]]
        if self.kind == "arc" and self.center is not None and self.radius > 0 and self.sweep > 0:
            a0 = self._start_angle()
            for k in range(4):
                ang = k * math.pi / 2.0
                off = ((ang - a0) if self.ccw else (a0 - ang)) % _TWO_PI
                if off <= self.sweep + 1e-12 or self.full:
                    xs.append(self.center[0] + self.radius * math.cos(ang))
                    ys.append(self.center[1] + self.radius * math.sin(ang))
        return (min(xs), min(ys), max(xs), max(ys))


def line(a, b) -> Edge:
    return Edge("line", (float(a[0]), float(a[1])), (float(b[0]), float(b[1])))


def arc(center, radius: float, a, b, ccw: bool, sweep: float | None = None) -> Edge:
    """圆弧：圆心、半径、从 a 到 b、逆时针与否。`sweep` 不给就按两头的角度算（a、b 重合当整圆）。"""
    c = (float(center[0]), float(center[1]))
    a = (float(a[0]), float(a[1]))
    b = (float(b[0]), float(b[1]))
    if sweep is None:
        a0 = math.atan2(a[1] - c[1], a[0] - c[0])
        a1 = math.atan2(b[1] - c[1], b[0] - c[0])
        sweep = ((a1 - a0) if ccw else (a0 - a1)) % _TWO_PI
        if sweep <= 1e-9:
            sweep = _TWO_PI
    return Edge("arc", a, b, c, abs(float(radius)), bool(ccw), float(sweep))


def curve(pts: list) -> Edge | None:
    pts = [(float(p[0]), float(p[1])) for p in pts]
    if len(pts) < 2:
        return None
    return Edge("curve", pts[0], pts[-1], pts=pts)


# ---------------------------------------------------------------- 一圈

def chain(edges: list[Edge], tol: float = 0.5) -> list[Edge] | None:
    """把围成一圈的几条边排成首尾相接的先后（边的方向不对就调头）。排不成一圈回 None。"""
    if not edges:
        return None
    if len(edges) == 1:
        return list(edges) if (edges[0].full or _dist(edges[0].a, edges[0].b) <= tol) else None
    left = list(edges[1:])
    out = [edges[0]]
    while left:
        end = out[-1].b
        best = None
        for k, e in enumerate(left):
            for flip in (False, True):
                d = _dist(end, e.b if flip else e.a)
                if d <= tol and (best is None or d < best[0]):
                    best = (d, k, flip)
        if best is None:
            return None
        e = left.pop(best[1])
        out.append(e.reversed() if best[2] else e)
    return out if _dist(out[-1].b, out[0].a) <= tol else None


def polygon(edges: list[Edge]) -> list:
    """一圈走下来的点（圆弧展开）。"""
    pts: list = []
    for e in edges:
        pts.extend(e.points()[:-1] if not e.full else e.points()[:-1])
    return pts


def bbox(edges: list[Edge]) -> tuple[float, float, float, float]:
    boxes = [e.extent() for e in edges]
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def signed_area(pts: list) -> float:
    s = 0.0
    n = len(pts)
    for k in range(n):
        x1, y1 = pts[k]
        x2, y2 = pts[(k + 1) % n]
        s += x1 * y2 - x2 * y1
    return s / 2.0


def fit_arc(pts: list, tol: float = 0.5) -> Edge | None:
    """一串点（展平的贝塞尔曲线、一截折线）是不是落在同一段圆弧上（2026-11-16，矢量图纸 PDF 上的弧边是贝塞尔曲线）。

    首、中、尾三点定圆，别的点离那个圆都不超过 `tol` 与半径万分之四里大的那个才算：是回一条圆弧边；
    整串点离两头连线都不超过 `tol` 的是直的，回一条直线边；别的（椭圆弧、样条）回 None。
    一条三次贝塞尔曲线画 90° 的圆弧，离真圆最多差半径的万分之 2.6，过得了这道线；椭圆弧、随手拉的样条过不了
    （半径 4 米、拱高 5 厘米的一条样条离它的三点圆差 2 毫米多——放宽到千分之二它就被当成了圆弧、报出一个假半径）。"""
    pts = [(float(p[0]), float(p[1])) for p in pts or []]
    if len(pts) < 3:
        return line(pts[0], pts[-1]) if len(pts) == 2 else None
    a, m, b = pts[0], pts[len(pts) // 2], pts[-1]
    chord = _dist(a, b)
    if chord > 1e-9:
        ux, uy = (b[0] - a[0]) / chord, (b[1] - a[1]) / chord
        if all(abs(ux * (p[1] - a[1]) - uy * (p[0] - a[0])) <= tol for p in pts):
            return line(a, b)
    d = 2.0 * (a[0] * (m[1] - b[1]) + m[0] * (b[1] - a[1]) + b[0] * (a[1] - m[1]))
    if abs(d) <= 1e-12:
        return None
    sa, sm, sb = a[0] ** 2 + a[1] ** 2, m[0] ** 2 + m[1] ** 2, b[0] ** 2 + b[1] ** 2
    c = ((sa * (m[1] - b[1]) + sm * (b[1] - a[1]) + sb * (a[1] - m[1])) / d,
         (sa * (b[0] - m[0]) + sm * (a[0] - b[0]) + sb * (m[0] - a[0])) / d)
    r = _dist(c, a)
    if r <= 0 or any(abs(_dist(c, p) - r) > max(tol, 0.0004 * r) for p in pts):
        return None
    total = 0.0
    prev = math.atan2(a[1] - c[1], a[0] - c[0])
    for p in pts[1:]:
        ang = math.atan2(p[1] - c[1], p[0] - c[0])
        total += (ang - prev + math.pi) % _TWO_PI - math.pi
        prev = ang
    if abs(total) <= 1e-9:
        return None
    return Edge("arc", a, b, c, r, total > 0, min(_TWO_PI, abs(total)))


def circle_edges(center, radius: float) -> list[Edge]:
    """一个整圆当一圈轮廓。"""
    c = (float(center[0]), float(center[1]))
    r = abs(float(radius))
    p = (c[0] + r, c[1])
    return [Edge("arc", p, p, c, r, True, _TWO_PI)]


def ellipse_points(center, major, ratio: float, start: float = 0.0, end: float = _TWO_PI, flip_x: bool = False) -> list:
    """椭圆（或椭圆弧）上的点：`major` 是长半轴向量，`ratio` = 短半轴 / 长半轴，参数从 start 到 end（弧度，逆时针）。"""
    cx, cy = float(center[0]), float(center[1])
    mx, my = float(major[0]), float(major[1])
    span = (float(end) - float(start)) % _TWO_PI
    if span <= 1e-9:
        span = _TWO_PI
    n = max(8, min(ARC_MAX_PIECES, int(math.ceil(math.degrees(span) / ARC_STEP_DEG))))
    nx, ny = -my * float(ratio), mx * float(ratio)
    pts = []
    for k in range(n + 1):
        t = float(start) + span * k / n
        x = cx + mx * math.cos(t) + nx * math.sin(t)
        y = cy + my * math.cos(t) + ny * math.sin(t)
        pts.append((-x, y) if flip_x else (x, y))
    return pts


def ellipse_bbox(center, major, ratio: float) -> tuple[float, float, float, float]:
    """整个椭圆的外接框（斜着放的也算准）。"""
    cx, cy = float(center[0]), float(center[1])
    mx, my = float(major[0]), float(major[1])
    nx, ny = -my * float(ratio), mx * float(ratio)
    hx, hy = math.hypot(mx, nx), math.hypot(my, ny)
    return (cx - hx, cy - hy, cx + hx, cy + hy)


# ---------------------------------------------------------------- 形状

@dataclass
class ArcInfo:
    """一条弧边：半径、弧长、弦长、拱高、圆心角（度）；`convex` = 往外凸（假 = 往里凹）。"""

    radius: float
    length: float
    chord: float
    rise: float
    angle: float
    convex: bool = True

    @property
    def text(self) -> str:
        head = "弧边" if self.convex else "内凹弧"
        return (f"{head} R{fmt_num(self.radius, 2)}（弧长 {fmt_num(self.length, 2)}、弦长 {fmt_num(self.chord, 2)}、"
                f"拱高 {fmt_num(self.rise, 2)}）")


@dataclass
class Shape:
    """`kind` 是什么形（认不出空着）；`measures` 这种形状的关键尺寸 [(名字, 数)]，名字以「角」结尾的是角度；
    `arcs` 每条弧边；`sides` 每条直边的长（一圈的先后）。"""

    kind: str = ""
    measures: list[tuple[str, float]] = field(default_factory=list)
    arcs: list[ArcInfo] = field(default_factory=list)
    sides: list[float] = field(default_factory=list)
    #: `measures` 没把弧边、直边说全时为真：`text` 后面接着逐条列
    listed: bool = False

    @property
    def text(self) -> str:
        """给人看的那一句：「上底 800、下底 1200、高 1500、左腰 1513.27、右腰 1513.27」。没什么可说回空串。"""
        bits = [f"{name} {fmt_num(v, 1)}°" if name.endswith("角") else f"{name} {fmt_num(v, 2)}" for name, v in self.measures]
        out = "、".join(bits)
        if self.listed:
            more = []
            if self.sides:
                # 不到最长那条边 1% 的短边（倒角、线头）不逐条列，只说有几条
                floor = 0.01 * max(self.sides)
                main = [s for s in self.sides if s >= floor]
                shown = " / ".join(fmt_num(s, 2) for s in main[:12])
                tail = "…" if len(main) > 12 else ""
                if len(main) < len(self.sides):
                    tail += f"（另有 {len(self.sides) - len(main)} 条短边）"
                more.append("直边 " + shown + tail)
            more.extend(a.text for a in self.arcs[:8])
            if len(self.arcs) > 8:
                more.append(f"另有 {len(self.arcs) - 8} 条弧边")
            out = "；".join(x for x in [out] + more if x)
        return out


def rounded(sh: Shape) -> Shape:
    """尺寸取整到毫米的一份（角度不动）：按图上的比例量出来的数（矢量图纸 PDF）本来就差着一两毫米，写两位小数是假的精确。"""
    return Shape(kind=sh.kind,
                 measures=[(n, v if n.endswith("角") else float(round(v))) for n, v in sh.measures],
                 arcs=[ArcInfo(float(round(a.radius)), float(round(a.length)), float(round(a.chord)), float(round(a.rise)),
                               a.angle, a.convex) for a in sh.arcs],
                 sides=[float(round(s)) for s in sh.sides], listed=sh.listed)


def describe_circle(radius: float) -> Shape:
    r = abs(float(radius))
    return Shape(kind="圆形", measures=[("直径", 2.0 * r), ("半径", r)],
                 arcs=[ArcInfo(r, _TWO_PI * r, 0.0, 2.0 * r, 360.0)])


def describe_ellipse(major_half: float, minor_half: float) -> Shape:
    a, b = abs(float(major_half)), abs(float(minor_half))
    if a < b:
        a, b = b, a
    if _eq(a, b, 0.01):
        return describe_circle(a)
    return Shape(kind="椭圆形", measures=[("长轴", 2.0 * a), ("短轴", 2.0 * b)])


def _vec(e: Edge) -> tuple[float, float]:
    return (e.b[0] - e.a[0], e.b[1] - e.a[1])


def _parallel(u, v) -> bool:
    lu, lv = math.hypot(*u), math.hypot(*v)
    return lu > 0 and lv > 0 and abs(u[0] * v[1] - u[1] * v[0]) <= TOL_ANGLE * lu * lv


def _perpendicular(u, v) -> bool:
    lu, lv = math.hypot(*u), math.hypot(*v)
    return lu > 0 and lv > 0 and abs(u[0] * v[0] + u[1] * v[1]) <= TOL_ANGLE * lu * lv


def _horizontal(u) -> bool:
    return abs(u[1]) <= TOL_ANGLE * max(abs(u[0]), 1e-12)


def _vertical(u) -> bool:
    return abs(u[0]) <= TOL_ANGLE * max(abs(u[1]), 1e-12)


def _axis(u) -> bool:
    return _horizontal(u) or _vertical(u)


def _angle_between(u, v) -> float:
    """两条边夹的锐角（或直角），度。"""
    lu, lv = math.hypot(*u), math.hypot(*v)
    if lu <= 0 or lv <= 0:
        return 0.0
    c = max(-1.0, min(1.0, abs(u[0] * v[0] + u[1] * v[1]) / (lu * lv)))
    return math.degrees(math.acos(c))


def _line_gap(e: Edge, p) -> float:
    """点到这条直边所在直线的距离。"""
    u = _vec(e)
    lu = math.hypot(*u)
    if lu <= 0:
        return _dist(e.a, p)
    return abs(u[0] * (p[1] - e.a[1]) - u[1] * (p[0] - e.a[0])) / lu


def _merged(cur: Edge, nxt: Edge, tol: float) -> Edge | None:
    """挨着的两条边是不是同一条（共线的直线、同心同半径同方向的圆弧）：是就并成一条。"""
    if cur.kind == "line" and nxt.kind == "line":
        u, v = _vec(cur), _vec(nxt)
        if _parallel(u, v) and u[0] * v[0] + u[1] * v[1] > 0:
            return line(cur.a, nxt.b)
        return None
    if cur.kind == "arc" and nxt.kind == "arc" and cur.ccw == nxt.ccw and cur.center and nxt.center:
        ctol = max(tol, 1e-3 * max(cur.radius, nxt.radius))
        if _dist(cur.center, nxt.center) <= ctol and abs(cur.radius - nxt.radius) <= ctol:
            sweep = cur.sweep + nxt.sweep
            # 并起来首尾接上了就是整圆：拟合出来的几截弧（PDF 的贝塞尔曲线）圆心各差一点，圆心角加起来未必正好 360°
            if sweep > math.pi and _dist(cur.a, nxt.b) <= ctol:
                sweep = _TWO_PI
            return Edge("arc", cur.a, nxt.b, cur.center, cur.radius, cur.ccw, min(_TWO_PI, sweep))
    return None


def normalize(edges: list[Edge], tol: float = 0.5) -> list[Edge]:
    """去掉长度是零的边，把挨着的同一条边并起来（一条边画成几段、一条弧分成几截的图很常见）。"""
    out = [e for e in edges if e.kind == "curve" or e.length > tol or e.full]
    merged = True
    while merged and len(out) > 1:
        merged = False
        n = len(out)
        for i in range(n):
            j = (i + 1) % n
            m = _merged(out[i], out[j], tol)
            if m is None:
                continue
            if j == 0:
                out = [m] + out[1:i]
            else:
                out = out[:i] + [m] + out[j + 1:]
            merged = True
            break
    return out


def _arc_info(e: Edge, loop_ccw: bool) -> ArcInfo:
    return ArcInfo(e.radius, e.length, e.chord, e.rise, math.degrees(e.sweep), convex=(e.ccw == loop_ccw))


def describe(edges: list[Edge], tol: float = 0.5) -> Shape:
    """一圈首尾相接的边 → 是什么形、关键尺寸。认不出回 `kind` 空着的 `Shape`（不抛）。"""
    try:
        return _describe(edges, tol)
    except Exception:  # noqa: BLE001 - 认形状是附加的一步，畸形轮廓别拖累读图
        return Shape()


def _describe(edges: list[Edge], tol: float) -> Shape:
    es = normalize(list(edges or []), tol)
    if not es:
        return Shape()
    if len(es) == 1:
        return describe_circle(es[0].radius) if es[0].full else Shape()
    lines = [e for e in es if e.kind == "line"]
    arcs = [e for e in es if e.kind == "arc"]
    curves = [e for e in es if e.kind == "curve"]
    loop_ccw = signed_area(polygon(es)) > 0
    infos = [_arc_info(e, loop_ccw) for e in arcs]
    sides = [e.length for e in lines]
    if curves:
        return Shape(kind="异形（带曲线边）", arcs=infos, sides=sides, listed=True)
    if not arcs:
        return _polygon_shape(lines, tol)
    got = _arc_shape(es, lines, arcs, infos, tol)
    if got is not None:
        got.arcs = got.arcs or infos
        got.sides = got.sides or sides
        return got
    return Shape(kind="异形（带弧边）", arcs=infos, sides=sides, listed=True)


# ---------------------------------------------------------------- 只有直边

def _polygon_shape(es: list[Edge], tol: float) -> Shape:
    n = len(es)
    sides = [e.length for e in es]
    if n < 3:
        return Shape()
    if n == 3:
        return _triangle(es, sides, tol)
    if n == 4:
        return _quad(es, sides, tol)
    vs = [_vec(e) for e in es]
    box = bbox(es)
    w, h = box[2] - box[0], box[3] - box[1]
    slanted = [k for k, v in enumerate(vs) if not _axis(v)]
    if n == 5 and len(slanted) == 1:
        dx, dy = abs(vs[slanted[0]][0]), abs(vs[slanted[0]][1])
        return Shape(kind="切角矩形", measures=[("宽", w), ("高", h), ("切角横向", dx), ("切角竖向", dy)], sides=sides)
    if n == 6 and not slanted:
        # L 形：不在外接框边上的那两条边就是缺掉那一角的宽与高
        inner = [e for e in es if not _on_box(e, box, tol)]
        if len(inner) == 2:
            cut_w = next((e.length for e in inner if _horizontal(_vec(e))), 0.0)
            cut_h = next((e.length for e in inner if _vertical(_vec(e))), 0.0)
            return Shape(kind="L形", measures=[("宽", w), ("高", h), ("缺角宽", cut_w), ("缺角高", cut_h)], sides=sides)
    name = f"{_CN_NUM.get(n, n)}边形"
    return Shape(kind=name, sides=sides, listed=True)


def _on_box(e: Edge, box, tol: float) -> bool:
    x0, y0, x1, y1 = box
    for p in (e.a, e.b):
        if not (abs(p[0] - x0) <= tol or abs(p[0] - x1) <= tol or abs(p[1] - y0) <= tol or abs(p[1] - y1) <= tol):
            return False
    mid = ((e.a[0] + e.b[0]) / 2.0, (e.a[1] + e.b[1]) / 2.0)
    return abs(mid[0] - x0) <= tol or abs(mid[0] - x1) <= tol or abs(mid[1] - y0) <= tol or abs(mid[1] - y1) <= tol


def _triangle(es: list[Edge], sides: list[float], tol: float) -> Shape:
    vs = [_vec(e) for e in es]
    area = abs(signed_area([e.a for e in es]))
    right = [k for k in range(3) if _perpendicular(vs[k], vs[(k + 1) % 3])]
    if right:
        k = right[0]
        legs = sorted([sides[k], sides[(k + 1) % 3]], reverse=True)
        return Shape(kind="直角三角形", measures=[("直角边", legs[0]), ("直角边", legs[1]), ("斜边", sides[(k + 2) % 3])],
                     sides=sides)
    if _eq(sides[0], sides[1], tol) and _eq(sides[1], sides[2], tol):
        return Shape(kind="等边三角形", measures=[("边长", sides[0]), ("高", 2.0 * area / sides[0])], sides=sides)
    for k in range(3):
        a, b = sides[(k + 1) % 3], sides[(k + 2) % 3]
        if _eq(a, b, tol):
            return Shape(kind="等腰三角形", measures=[("底", sides[k]), ("腰", a), ("高", 2.0 * area / sides[k])], sides=sides)
    # 底：横着的那条边，没有就取最长的
    flat = [k for k in range(3) if _horizontal(vs[k])]
    k = flat[0] if flat else max(range(3), key=lambda i: sides[i])
    rest = [sides[(k + 1) % 3], sides[(k + 2) % 3]]
    return Shape(kind="三角形", measures=[("底", sides[k]), ("高", 2.0 * area / sides[k]), ("另两边", rest[0]), ("另两边", rest[1])],
                 sides=sides)


def _quad(es: list[Edge], sides: list[float], tol: float) -> Shape:
    vs = [_vec(e) for e in es]
    p02, p13 = _parallel(vs[0], vs[2]), _parallel(vs[1], vs[3])
    if p02 and p13:
        if _perpendicular(vs[0], vs[1]):
            if all(_axis(v) for v in vs):
                box = bbox(es)
                return Shape(kind="矩形", measures=[("宽", box[2] - box[0]), ("高", box[3] - box[1])], sides=sides)
            long_k = 0 if sides[0] >= sides[1] else 1
            tilt = math.degrees(math.atan2(vs[long_k][1], vs[long_k][0])) % 180.0
            return Shape(kind="斜放的矩形", measures=[("长边", sides[long_k]), ("短边", sides[1 - long_k]), ("倾角", tilt)],
                         sides=sides)
        # 平行四边形：底边取横着的那一对，没有横着的取长的那一对
        if _horizontal(vs[0]) or (not _horizontal(vs[1]) and sides[0] >= sides[1]):
            base_k = 0
        else:
            base_k = 1
        base, slant = sides[base_k], sides[1 - base_k]
        height = _line_gap(es[base_k], es[base_k + 2].a)
        angle = _angle_between(vs[0], vs[1])
        if _eq(base, slant, tol):
            return Shape(kind="菱形", measures=[("边长", base), ("高", height), ("夹角", angle)], sides=sides)
        return Shape(kind="平行四边形", measures=[("底边", base), ("斜边", slant), ("高", height), ("夹角", angle)], sides=sides)
    if p02 or p13:
        k = 0 if p02 else 1                       # 平行的那一对是 es[k]、es[k + 2]（两条底），另两条是腰
        b1, b2 = es[k], es[k + 2]
        l1, l2 = es[(k + 1) % 4], es[(k + 3) % 4]
        height = _line_gap(b1, b2.a)
        right = _perpendicular(_vec(l1), _vec(b1)) or _perpendicular(_vec(l2), _vec(b1))
        kind = "直角梯形" if right else ("等腰梯形" if _eq(l1.length, l2.length, tol) else "梯形")
        measures: list[tuple[str, float]] = []
        if _horizontal(_vec(b1)):
            top, bottom = (b1, b2) if (b1.a[1] + b1.b[1]) > (b2.a[1] + b2.b[1]) else (b2, b1)
            measures += [("上底", top.length), ("下底", bottom.length), ("高", height)]
            left, right_leg = (l1, l2) if (l1.a[0] + l1.b[0]) < (l2.a[0] + l2.b[0]) else (l2, l1)
            if right:
                slant = l2 if _perpendicular(_vec(l1), _vec(b1)) else l1
                if not _perpendicular(_vec(slant), _vec(b1)):
                    measures.append(("斜边", slant.length))
            else:
                measures += [("左腰", left.length), ("右腰", right_leg.length)]
        elif _vertical(_vec(b1)):
            lft, rgt = (b1, b2) if (b1.a[0] + b1.b[0]) < (b2.a[0] + b2.b[0]) else (b2, b1)
            measures += [("左边高", lft.length), ("右边高", rgt.length), ("宽", height)]
            for leg in (l1, l2):
                if not _perpendicular(_vec(leg), _vec(b1)):
                    measures.append(("斜边", leg.length))
        else:
            long_b, short_b = (b1, b2) if b1.length >= b2.length else (b2, b1)
            measures += [("长底", long_b.length), ("短底", short_b.length), ("高", height),
                         ("腰", l1.length), ("腰", l2.length)]
        return Shape(kind=kind, measures=measures, sides=sides)
    return Shape(kind="四边形", sides=sides, listed=True)


# ---------------------------------------------------------------- 带圆弧

def _rotate_to(es: list[Edge], k: int) -> list[Edge]:
    return es[k:] + es[:k]


def _arc_shape(es: list[Edge], lines: list[Edge], arcs: list[Edge], infos: list[ArcInfo], tol: float) -> Shape | None:
    nl, na = len(lines), len(arcs)
    box = bbox(es)
    w, h = box[2] - box[0], box[3] - box[1]
    if nl == 1 and na == 1:
        a = arcs[0]
        if abs(a.sweep - math.pi) <= math.radians(1.0):
            return Shape(kind="半圆形", measures=[("直径", a.chord), ("半径", a.radius)])
        return Shape(kind="弓形", measures=[("弦长", a.chord), ("半径", a.radius), ("拱高", a.rise), ("弧长", a.length)])
    if nl == 2 and na == 1:
        a = arcs[0]
        ctol = max(tol, 1e-3 * a.radius)
        if all(min(_dist(a.center, ln.a), _dist(a.center, ln.b)) <= ctol for ln in lines):
            return Shape(kind="扇形", measures=[("半径", a.radius), ("圆心角", math.degrees(a.sweep)), ("弧长", a.length)])
        return None
    if nl == 3 and na == 1 and infos[0].convex:
        ring = _rotate_to(es, es.index(arcs[0]))          # [弧, 直边 1, 底边, 直边 2]
        a, s1, base, s2 = ring
        if not (s1.kind == base.kind == s2.kind == "line"):
            return None
        if _parallel(_vec(s1), _vec(s2)) and _perpendicular(_vec(s1), _vec(base)):
            half = abs(a.sweep - math.pi) <= math.radians(1.0)
            kind = "半圆拱形" if half else "拱形"
            straight = [("直边高", s1.length)] if _eq(s1.length, s2.length, tol) else \
                [("直边高", max(s1.length, s2.length)), ("直边高", min(s1.length, s2.length))]
            if _horizontal(_vec(base)):
                m = [("宽", base.length)] + straight + [("总高", h)]
            elif _vertical(_vec(base)):
                m = [("高", base.length)] + [("直边宽", v) for _n, v in straight] + [("总宽", w)]
            else:
                m = [("底边", base.length)] + [("直边", v) for _n, v in straight]
            m += [("弧半径", a.radius), ("拱高", a.rise), ("弧长", a.length)]
            return Shape(kind=kind, measures=m)
        return None
    if nl == 2 and na == 2:
        a1, a2 = arcs
        l1, l2 = lines
        both_half = all(abs(a.sweep - math.pi) <= math.radians(1.0) for a in arcs)
        if both_half and _eq(a1.radius, a2.radius, tol) and _parallel(_vec(l1), _vec(l2)) and _eq(l1.length, l2.length, tol) \
                and all(i.convex for i in infos):
            return Shape(kind="跑道形", measures=[("总长", l1.length + 2.0 * a1.radius), ("宽", 2.0 * a1.radius),
                                               ("半径", a1.radius), ("直边", l1.length)])
        ctol = max(tol, 1e-3 * max(a1.radius, a2.radius))
        if _dist(a1.center, a2.center) <= ctol and not _eq(a1.radius, a2.radius, tol) \
                and abs(a1.sweep - a2.sweep) <= math.radians(1.0):
            outer, inner = (a1, a2) if a1.radius > a2.radius else (a2, a1)
            return Shape(kind="扇环形", measures=[
                ("外半径", outer.radius), ("内半径", inner.radius), ("厚", outer.radius - inner.radius),
                ("圆心角", math.degrees(outer.sweep)), ("外弧长", outer.length), ("内弧长", inner.length),
                ("外弦长", outer.chord)])
        return None
    if nl == 4 and 1 <= na <= 4 and all(i.convex for i in infos) and all(_axis(_vec(ln)) for ln in lines):
        quarter = all(abs(a.sweep - math.pi / 2.0) <= math.radians(1.0) for a in arcs)
        n_h = sum(1 for ln in lines if _horizontal(_vec(ln)))
        if quarter and n_h == 2 and all(_fillet(es, a, tol) for a in arcs):
            radii = sorted({round(a.radius, 2) for a in arcs})
            m = [("宽", w), ("高", h)]
            m += [("圆角半径", radii[0])] if len(radii) == 1 else [("圆角半径", r) for r in radii]
            kind = "圆角矩形" if na == 4 else f"圆角矩形（{na} 个圆角）"
            return Shape(kind=kind, measures=m)
    return None


def _fillet(es: list[Edge], a: Edge, tol: float) -> bool:
    """这条弧是不是一个圆角：两头接着的都是直边，而且和它们相切（圆心到两条直边的距离都等于半径）。"""
    k = es.index(a)
    prev, nxt = es[k - 1], es[(k + 1) % len(es)]
    if prev.kind != "line" or nxt.kind != "line":
        return False
    rtol = max(tol, 1e-3 * a.radius)
    return abs(_line_gap(prev, a.center) - a.radius) <= rtol and abs(_line_gap(nxt, a.center) - a.radius) <= rtol


def is_fillet(edges: list[Edge], a: Edge, tol: float = 0.5) -> bool:
    """`edges`（一圈、排好先后）里的这条弧是不是往外凸的圆角——接着两条互相垂直的直边、和它们相切、圆心角 90°。

    门夹缺口也是角上的小圆弧，可它是往里凹的、不和两边相切（电动门真图：圆心就在玻璃的角点上）；
    圆角玻璃的四个圆角原先被数成 4 个门夹（2026-11-16）。"""
    try:
        if a.kind != "arc" or abs(a.sweep - math.pi / 2.0) > math.radians(1.0):
            return False
        loop_ccw = signed_area(polygon(edges)) > 0
        return a.ccw == loop_ccw and _fillet(edges, a, tol)
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- 宽1 宽2… 高1 高2…（2026-11-24）

def box_sides(edges: list[Edge], tol: float = 0.5) -> tuple[list[float], list[float]]:
    """一圈轮廓上**贴着外接框**的横边、竖边各多长（2026-11-24 用户：「异形玻璃的宽高不能只显示一个，而是宽1宽2...高1高2...
    这样分好几列」，拍板「贴外框的边」）。回 (横边的长, 竖边的长)：

    - 横边：贴着外接框上沿、下沿的直边，先上沿、后下沿，同一条沿上从左到右；竖边：贴着左沿、右沿的，先左后右、从上到下；
    - 圆角（和两边相切的小圆弧，`is_fillet`）把直边伸到两条直线的交点再量——圆角矩形的上沿是整个宽，不是减掉两个圆角的那一截；
    - 缺口、切角、斜边、弧边都不贴外框，不算；短过外接框那一向 1% 的不算（线头、倒角）；
    - 一样长的不在这里并（`side_values` 并），先后照上面那个顺序。
    圆、椭圆、斜着放的矩形一条贴外框的直边都没有，回两个空列表（照旧一个宽一个高）。不抛。"""
    try:
        es = normalize(list(edges or []), tol)
        if len(es) < 3:
            return [], []
        x0, y0, x1, y1 = bbox(es)
        w, h = x1 - x0, y1 - y0
        if w <= tol or h <= tol:
            return [], []
        top: list[tuple[float, float]] = []
        bottom: list[tuple[float, float]] = []
        left: list[tuple[float, float]] = []
        right: list[tuple[float, float]] = []
        n = len(es)
        for k, e in enumerate(es):
            if e.kind != "line":
                continue
            u = _vec(e)
            length = e.length
            for nb in (es[k - 1], es[(k + 1) % n]):
                if nb.kind == "arc" and is_fillet(es, nb, tol):
                    length += nb.radius * math.tan(min(nb.sweep, math.pi - 1e-6) / 2.0)
            if _horizontal(u):
                if length < 0.01 * w:
                    continue
                y = (e.a[1] + e.b[1]) / 2.0
                start = min(e.a[0], e.b[0])
                if abs(y - y1) <= tol:
                    top.append((start, length))
                elif abs(y - y0) <= tol:
                    bottom.append((start, length))
            elif _vertical(u):
                if length < 0.01 * h:
                    continue
                x = (e.a[0] + e.b[0]) / 2.0
                start = -max(e.a[1], e.b[1])              # 从上往下
                if abs(x - x0) <= tol:
                    left.append((start, length))
                elif abs(x - x1) <= tol:
                    right.append((start, length))
        widths = [v for _s, v in sorted(top)] + [v for _s, v in sorted(bottom)]
        heights = [v for _s, v in sorted(left)] + [v for _s, v in sorted(right)]
        return widths, heights
    except Exception:  # noqa: BLE001 - 分列是附加的一步，畸形轮廓照旧一个宽一个高
        return [], []


def side_values(lengths: list[float], whole: float | None, extent: float, marks=(), *,
                tol: float = 0.5, mark_tol: float = 2.0) -> list[float]:
    """一向的几条贴外框的边（`box_sides`）→ 宽1、宽2…（或高1、高2…）。只有一个值（矩形、梯形的高）回空列表——照旧一列。

    - 贴满整条沿的那一条（长与外接框那一向 `extent` 差不过 `tol`）取 `whole`：这一片现在的宽 / 高，本来就照标注认的那个数；
    - 别的边找长度对得上的标注（`marks`，差不超过 `mark_tol` 与万分之五里大的那个，取最近的一个），用标注印的数，没有就用量的。
      容差收得紧：组3 那块右边比整高短 5 毫米，放到千分之二（3327 那条 6.7 毫米）就被整高那条标注吞掉、分不出来；
    - 一样长的（差不超过 `tol`）并成一个，照先后；
    - **最后**：一个都不比 `whole` 小时不用改；全都比它小（拱形的两条直边 1500，总高 1700），把 `whole` 接在最后——
      每一片最大的那个宽、最大的那个高恒等于今天那一个宽、一个高（面积、合同、报价一个数不变）。"""
    if whole is None:
        return []
    out: list[float] = []
    for L in lengths or []:
        if abs(L - extent) <= tol:
            v = float(whole)
        else:
            near = [m for m in (marks or []) if m and abs(float(m) - L) <= max(mark_tol, 5e-4 * L)]
            v = float(min(near, key=lambda m: abs(float(m) - L))) if near else round(float(L), 2)
        v = min(v, float(whole))
        if not any(abs(v - u) <= tol for u in out):
            out.append(v)
    if out and max(out) < float(whole) - tol:
        out.append(float(whole))
    return out if len(out) > 1 else []

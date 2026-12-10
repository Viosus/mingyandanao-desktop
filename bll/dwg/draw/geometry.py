"""绘制引擎的几何底层：点、线段、圆弧、一圈轮廓（2026-12-02，手画图转绘）。

一圈轮廓 = 首尾相接的一串 `Seg`（直线或圆弧）。往基础外形上加开口、圆角、五金，做法只有一种——**沿边拼接**：
把边上 / 角上的一段换成一条从 A 到 B 的路径（不做通用的布尔运算：通用布尔在相切、共线处最爱出碎片，
而这里每一种特征接在哪两点之间是明摆着的）。

约定
----
- 轮廓一律**逆时针**；玻璃在行进方向的左边。一条边的局部坐标：`t` 沿边、`d` 朝片内（左手法向），
  `(t, d)` 与世界坐标同手性，所以局部画的弧到了世界里转向不变。
- 圆弧记圆心、半径与转向（`ccw`）；写 DXF 时再换成起止角（DXF 的 ARC 恒逆时针）。
- 纯函数、只用标准库。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Tuple

#: 一个点。写成 `typing.Tuple`：这一行是运行时算的，Win7 那套 Python 3.8 上 `tuple[...]` 会抛 TypeError
Pt = Tuple[float, float]
EPS = 1e-6


def add(a: Pt, b: Pt) -> Pt:
    return (a[0] + b[0], a[1] + b[1])


def sub(a: Pt, b: Pt) -> Pt:
    return (a[0] - b[0], a[1] - b[1])


def mul(a: Pt, k: float) -> Pt:
    return (a[0] * k, a[1] * k)


def dot(a: Pt, b: Pt) -> float:
    return a[0] * b[0] + a[1] * b[1]


def cross(a: Pt, b: Pt) -> float:
    return a[0] * b[1] - a[1] * b[0]


def norm(a: Pt) -> float:
    return math.hypot(a[0], a[1])


def dist(a: Pt, b: Pt) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def unit(a: Pt) -> Pt:
    n = norm(a)
    return (a[0] / n, a[1] / n) if n > EPS else (0.0, 0.0)


def left(u: Pt) -> Pt:
    """`u` 左手边的法向（逆时针轮廓上就是朝片内）。"""
    return (-u[1], u[0])


def angle_deg(v: Pt) -> float:
    return math.degrees(math.atan2(v[1], v[0])) % 360.0


def polar(center: Pt, r: float, deg: float) -> Pt:
    a = math.radians(deg)
    return (center[0] + r * math.cos(a), center[1] + r * math.sin(a))


def same(a: Pt, b: Pt, tol: float = 1e-4) -> bool:
    return abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol


@dataclass(frozen=True)
class Seg:
    """一段：直线（`center=None`）或圆弧（从 `a` 到 `b`，绕 `center`，`ccw` 逆时针）。"""

    a: Pt
    b: Pt
    center: Pt | None = None
    ccw: bool = True

    @property
    def is_arc(self) -> bool:
        return self.center is not None

    @property
    def r(self) -> float:
        return dist(self.center, self.a) if self.center is not None else 0.0

    def sweep(self) -> float:
        """圆弧扫过的角度（度，恒正）。"""
        if self.center is None:
            return 0.0
        a0, a1 = angle_deg(sub(self.a, self.center)), angle_deg(sub(self.b, self.center))
        d = (a1 - a0) % 360.0 if self.ccw else (a0 - a1) % 360.0
        return d if d > 1e-9 else 360.0

    def length(self) -> float:
        if self.center is None:
            return dist(self.a, self.b)
        return math.radians(self.sweep()) * self.r

    def dxf_angles(self) -> tuple[float, float]:
        """DXF 的 ARC 要的（起角, 止角），恒逆时针。"""
        a0, a1 = angle_deg(sub(self.a, self.center)), angle_deg(sub(self.b, self.center))
        return (a0, a1) if self.ccw else (a1, a0)

    def mid(self) -> Pt:
        if self.center is None:
            return ((self.a[0] + self.b[0]) / 2.0, (self.a[1] + self.b[1]) / 2.0)
        a0 = angle_deg(sub(self.a, self.center))
        half = self.sweep() / 2.0
        return polar(self.center, self.r, a0 + half if self.ccw else a0 - half)

    def reversed(self) -> "Seg":
        return Seg(self.b, self.a, self.center, not self.ccw)

    def moved(self, off: Pt) -> "Seg":
        c = add(self.center, off) if self.center is not None else None
        return Seg(add(self.a, off), add(self.b, off), c, self.ccw)

    def bulge(self) -> float:
        """写多段线用的凸度（直线是 0；逆时针为正）。"""
        if self.center is None:
            return 0.0
        b = math.tan(math.radians(self.sweep()) / 4.0)
        return b if self.ccw else -b

    def extent(self) -> tuple[float, float, float, float]:
        xs, ys = [self.a[0], self.b[0]], [self.a[1], self.b[1]]
        if self.center is not None:
            a0 = angle_deg(sub(self.a, self.center))
            sweep = self.sweep()
            for q in (0.0, 90.0, 180.0, 270.0):
                d = (q - a0) % 360.0 if self.ccw else (a0 - q) % 360.0
                if d <= sweep + 1e-9:
                    p = polar(self.center, self.r, q)
                    xs.append(p[0])
                    ys.append(p[1])
        return (min(xs), min(ys), max(xs), max(ys))


def line(a: Pt, b: Pt) -> Seg:
    return Seg(a, b)


def arc(a: Pt, b: Pt, center: Pt, ccw: bool = True) -> Seg:
    return Seg(a, b, center, ccw)


def arc_through(a: Pt, b: Pt, r: float, *, bulge_left: bool) -> Seg | None:
    """从 `a` 到 `b`、半径 `r` 的劣弧；`bulge_left` = 鼓向行进方向的左边。弦比直径还长时回 None。"""
    chord = dist(a, b)
    if r <= EPS or chord > 2.0 * r + 1e-6 or chord <= EPS:
        return None
    h = math.sqrt(max(r * r - chord * chord / 4.0, 0.0))
    m = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
    n = left(unit(sub(b, a)))
    # 鼓向左 → 圆心在右边（-n），行进是顺时针；鼓向右 → 圆心在左边，逆时针
    center = sub(m, mul(n, h)) if bulge_left else add(m, mul(n, h))
    return Seg(a, b, center, ccw=not bulge_left)


def bbox(segs) -> tuple[float, float, float, float]:
    boxes = [s.extent() for s in segs]
    if not boxes:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def closed(segs, tol: float = 1e-3) -> bool:
    """这一串是不是首尾相接的一圈。"""
    if not segs:
        return False
    return all(same(segs[i].b, segs[(i + 1) % len(segs)].a, tol) for i in range(len(segs)))


def area(points) -> float:
    """多边形的有向面积（逆时针为正）。"""
    s = 0.0
    n = len(points)
    for i in range(n):
        s += cross(points[i], points[(i + 1) % n])
    return s / 2.0


def flatten(segs, step_deg: float = 6.0) -> list[Pt]:
    """把一圈拍成折线的点（给「点在不在里面」「画填充的边界」用）。不重复终点。"""
    out: list[Pt] = []
    for s in segs:
        out.append(s.a)
        if s.center is not None:
            n = max(1, int(math.ceil(s.sweep() / step_deg)))
            a0 = angle_deg(sub(s.a, s.center))
            for i in range(1, n):
                d = s.sweep() * i / n
                out.append(polar(s.center, s.r, a0 + d if s.ccw else a0 - d))
    return out


def inside(p: Pt, poly) -> bool:
    """点在不在多边形里（射线法；落在边上算在里面）。"""
    x, y = p
    hit = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if abs(cross(sub((x2, y2), (x1, y1)), sub(p, (x1, y1)))) < 1e-6 and \
                min(x1, x2) - 1e-6 <= x <= max(x1, x2) + 1e-6 and min(y1, y2) - 1e-6 <= y <= max(y1, y2) + 1e-6:
            return True
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if xi > x:
                hit = not hit
    return hit


# ---------------------------------------------------------------- 局部坐标

@dataclass(frozen=True)
class Frame:
    """一条边 / 一个角上的局部坐标：`world = origin + t·u + d·v`。`u × v` 的正负决定手性（+1 同手性）。"""

    origin: Pt
    u: Pt
    v: Pt

    def pt(self, t: float, d: float) -> Pt:
        return (self.origin[0] + t * self.u[0] + d * self.v[0], self.origin[1] + t * self.u[1] + d * self.v[1])

    @property
    def flipped(self) -> bool:
        return cross(self.u, self.v) < 0

    def seg(self, s: Seg) -> Seg:
        """局部的一段搬到世界里（镜像的坐标系里弧的转向反过来）。"""
        c = self.pt(*s.center) if s.center is not None else None
        return Seg(self.pt(*s.a), self.pt(*s.b), c, (not s.ccw) if self.flipped else s.ccw)

    def path(self, segs) -> list[Seg]:
        return [self.seg(s) for s in segs]


def reverse_path(segs) -> list[Seg]:
    return [s.reversed() for s in reversed(segs)]


def fillet(v: Pt, u_in: Pt, u_out: Pt, r: float) -> tuple[Pt, Pt, Seg] | None:
    """在顶点 `v`（入边方向 `u_in`、出边方向 `u_out`）倒一个半径 `r` 的圆角。
    返回 (入边上的切点, 出边上的切点, 那段弧)；两条边共线时回 None。"""
    turn = cross(u_in, u_out)
    cosang = max(-1.0, min(1.0, dot(u_in, u_out)))
    theta = math.acos(cosang)                 # 行进方向转过的角
    if abs(turn) < 1e-9 or theta < 1e-6:
        return None
    t = r * math.tan(theta / 2.0)
    a = sub(v, mul(u_in, t))
    b = add(v, mul(u_out, t))
    side = left(u_in) if turn > 0 else mul(left(u_in), -1.0)
    center = add(a, mul(side, r))
    return a, b, Seg(a, b, center, ccw=turn > 0)

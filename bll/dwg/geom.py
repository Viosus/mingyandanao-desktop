"""读图共用的一把几何小工具：WCS 坐标、多边形、正放矩形（2026-09-21）。

`sheets.py`（切小图）与 `pieces.py`（读玻璃）各要一份同样的判据——OCS 反向纠正、
闭合多段线取点、点在不在多边形里、是不是正放矩形。**两处各写一份的下场是修了一处、
另一处还错着**（`pdf_scale.is_scale_pair` 那条教训），所以收在这里，谁用谁 import。

零 Qt、不读库、不写文件。
"""

from __future__ import annotations

import math

#: 端点吸附精度（图纸单位）。人画的时候回到起点，坐标常差 1e-9
SNAP = 1e-3


def flip(entity) -> bool:
    """这个实体的坐标是不是 OCS 反向的（extrusion 的 Z 为负）。"""
    try:
        return float(entity.dxf.extrusion[2]) < 0
    except Exception:                        # noqa: BLE001 - 取不到就按正向算
        return False


def xy(entity, point) -> tuple[float, float]:
    """实体上的一个点 → WCS 的 (x, y)。反向挤出时 x 取负。"""
    try:
        x, y = float(point[0]), float(point[1])
    except (TypeError, ValueError, IndexError):
        return 0.0, 0.0
    return (-x, y) if flip(entity) else (x, y)


def anchor(entity) -> tuple[float, float] | None:
    """文字的锚点：有对齐点就用对齐点（居中 / 右对齐时 insert 是空的 0,0）。"""
    for name in ("align_point", "insert"):
        try:
            pt = entity.dxf.get(name)
        except Exception:                    # noqa: BLE001 - 该类型没这属性
            continue
        if pt is None:
            continue
        x, y = xy(entity, pt)
        if name == "align_point" and x == 0.0 and y == 0.0:
            continue
        return x, y
    return None


def point_in_polygon(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if xi > x:
                inside = not inside
    return inside


def bbox(pts: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def is_axis_rect(pts: list[tuple[float, float]], tol: float = 1e-3) -> bool:
    """四个不重复顶点、每条边都水平或竖直。"""
    uniq: list[tuple[float, float]] = []
    for p in pts:
        if not uniq or math.hypot(p[0] - uniq[-1][0], p[1] - uniq[-1][1]) > tol:
            uniq.append(p)
    if len(uniq) > 1 and math.hypot(uniq[0][0] - uniq[-1][0], uniq[0][1] - uniq[-1][1]) <= tol:
        uniq.pop()
    if len(uniq) != 4:
        return False
    for i in range(4):
        a, b = uniq[i], uniq[(i + 1) % 4]
        if abs(a[0] - b[0]) > tol and abs(a[1] - b[1]) > tol:
            return False
    return True


def poly_points(entity) -> list[tuple[float, float]] | None:
    """闭合的 LWPOLYLINE / POLYLINE → 顶点表（WCS）；不闭合、点太少返回 None。

    「首尾同一点」也算闭合——人画的时候回到起点没按 C，形状是闭合的、标志位没有。
    """
    t = entity.dxftype()
    pts: list[tuple[float, float]] = []
    try:
        if t == "LWPOLYLINE":
            pts = [xy(entity, (q[0], q[1])) for q in entity.get_points()]
            closed = bool(entity.closed)
        elif t == "POLYLINE":
            if not entity.is_2d_polyline:
                return None
            pts = [xy(entity, (v.dxf.location.x, v.dxf.location.y)) for v in entity.vertices]
            closed = bool(entity.is_closed)
        else:
            return None
    except Exception:                        # noqa: BLE001 - 畸形多段线跳过
        return None
    if len(pts) < 3:
        return None
    if not closed:
        if len(pts) >= 4 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= SNAP:
            pts = pts[:-1]
        else:
            return None
    return pts if len(pts) >= 3 else None

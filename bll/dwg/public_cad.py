"""客户的 CAD 图纸 → 一片一片的绘图参数（2026-12-12，照中融的画图案例校）。

用户：「应该说需要做的就是CAD转内部格式，用户来的手画图纸要先化成一个美观的公共格式CAD，然后确认之后再把它转化为内部格式。」
案例在 `docs/中融画图/`（不进 git）：每个文件夹一份客户原 CAD，加员工照中融标准一片一张拆出来的图。

客户的 CAD 是**精确的**——轮廓的顶点、孔心、标注的数都在图上，所以这一路**不叫模型、不渲图**：程序直接从图上读，
交回每一片一份 `SketchSpec`（数的来历记 `cad`），再由绘图引擎照这家公司的标准画（`bll/dwg/draw`）。

怎么认（照两份真实客户图归纳：索马里 4 片、中山项目 2 片）
--------------------------------------------------------------
1. **一片玻璃 = 模型空间里一圈首尾相接的直线**（LINE / 多段线，图层不限），面积够大、圈上至少挂着两条标注
   （客户的加工图一片一片都标了尺寸；图框、表格那些圈没有挂标注）。套在另一圈里面的不算（那是孔或别的东西）。
   **圈上可以有弧**（多段线的凸度、ARC，2026-12-13 照中融出图 skill 带的两份异形模板加的）：弧照它的半径与往外鼓 /
   往里凹记成那条边的弧（`EdgeArc`，弧长另记一份只拿来核对）；带弧的圈不要求挂标注（图框、表格没有弧；中融那两份模板
   的标注是炸开的块，没有一条 DIMENSION）。孔量位置只量到直边（量到弧的弦上不是员工的量法）。
2. **摆正**：员工拆的图把最下面那条边摆平（客户图上 NC612 上边是平的、下边斜 3°，员工那张转过来让下边平）。
   最下面那条差不多平（30° 以内）的边转成水平，顶点从它左头起逆时针。
3. **四个顶点**给四条边长加两条对角线（`quad`）；**更多顶点**给外接框与每个顶点（`points`）。
   挨着的两条边都短（不到外接框短边的四分之一）、中间那个顶点往里凹的，是**角上的缺口**——记成顶点缺口
   （`Cutout(shape="vertex")`），按标准的画法出水切线与成品图（NC612）。
4. **孔** = 圈里的圆（含块里画的，中山那份孔是块）；同心的两圈是**喇叭孔沉头**（小圈是孔、大圈是大口）。
   孔位照员工的写法：量到最近的一条边、再量到另一条不平行的边，都是垂距（中山人工图的 102 / 95 / 255 / 101）。
5. 有喇叭孔沉头的是**合片**（A / B 两片）：沉头开在 A 片；B 片的孔径照客户剖面上另写的那个直径（`%%C42`），
   找不到就不填（B 片照 A 片画）。
6. **编号**：圈里或圈旁边最近的那条像编号的字（NC612 / 7P-BL02）；**配置**：最近的那条带「+」的字（8+1.52pvb+8）。

做不到的说在 `notes` 里（圈数为零、孔定不了位）。零 Qt、不读库、不联网。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from schemas.sketch import SketchSpec

#: 端点挨着多近算同一点（毫米）
SNAP = 0.5
#: 一片玻璃至少多大（平方毫米）
MIN_AREA = 20000.0
#: 角上缺口那两条边至多是外接框短边的几分之几
NOTCH_FRAC = 0.25
#: 最下面那条边斜多少以内转平（度）
LEVEL_WITHIN = 30.0
#: 圈上至少挂几条标注才算一片玻璃
MIN_DIMS = 2
#: 编号的样子（宽松：字母数字、短横，至少一个字母一个数字；带空格、带「+」的不是）
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-_#.]{1,23}$")
_CONFIG_RE = re.compile(r"\d[^+]{0,20}\+")
_DIA_RE = re.compile(r"(?:%%[cC]|[ØøΦφ⌀])\s*(\d+(?:\.\d+)?)?")


@dataclass
class Piece:
    """读出来的一片。`box` 是这一片在客户图上的外接框（原图坐标，裁预览图用）。"""

    name: str
    spec: SketchSpec
    box: tuple
    config: str = ""
    notes: list = field(default_factory=list)
    marks: list = field(default_factory=list)   # 客户图上的角点与孔心（这一片的局部坐标；顶点缺口那个阴角不算）


@dataclass
class Read:
    pieces: list = field(default_factory=list)
    said: str = ""                  # 一片都没读出来时的原因（一句）
    notes: list = field(default_factory=list)
    doc: object = None              # 读到的 ezdxf 文档（裁预览图用）


# ---------------------------------------------------------------- 入口

def read_pieces(path, *, should_stop=None) -> Read:
    """DWG / DXF → 一片一片。永不抛：读不了的原因在 `said`。"""
    from bll.dwg import service

    dxf, why = service.resolve_dxf_path(path, should_stop=should_stop)
    if dxf is None:
        return Read(said=why or "这份图纸读不出来。")
    try:
        import ezdxf

        doc = ezdxf.readfile(str(dxf))
    except Exception:  # noqa: BLE001 - 坏文件：说一句，别抛到界面上
        return Read(said="这份图纸读不出来。")
    got = read_doc(doc)
    got.doc = doc
    return got


def read_doc(doc) -> Read:
    """一份已经打开的 ezdxf 文档 → 一片一片（测试直接喂内存里的文档）。"""
    ms = doc.modelspace()
    segs = _segments(ms)
    loops = _loops(segs)
    dims = _dims(ms)
    texts = _texts(ms)
    circles = _circles(ms)
    out = Read()
    found = []
    for poly, bulges in loops:
        if abs(_area(poly)) < MIN_AREA:
            continue
        if _area(poly) < 0:
            poly, bulges = _reversed(poly, bulges)
        found.append((poly, bulges))
    found = [(p, bs) for p, bs in found
             if not any(q is not p and _inside(_centroid(p), q) and abs(_area(q)) > abs(_area(p)) for q, _b in found)]
    for poly, bulges in found:
        hit = sum(1 for d in dims if _dim_on(d, poly))
        if hit < MIN_DIMS and not any(bulges):
            continue
        out.pieces.append(_piece(poly, dims, texts, circles, bulges))
    out.pieces.sort(key=lambda p: (-round(p.box[3] / 50.0), p.box[0]))
    if not out.pieces:
        out.said = "图上没认出一片玻璃（要一圈首尾相接的线、圈上标了尺寸）。"
    return out


# ---------------------------------------------------------------- 一片

def _piece(poly: list, dims: list, texts: list, circles: list, bulges: list | None = None) -> Piece:
    from bll.dwg.draw import geometry as g

    bulges = list(bulges) if bulges else [0.0] * len(poly)
    x0, y0, x1, y1 = _bbox(poly)
    size = max(x1 - x0, y1 - y0)
    notes: list[str] = []
    # 摆正：最下面那条差不多平的边转成水平
    n = len(poly)
    flat = []
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
        tilt = (ang + 90.0) % 180.0 - 90.0
        if abs(tilt) <= LEVEL_WITHIN:
            flat.append(((a[1] + b[1]) / 2.0, i, tilt))
    # 逆时针走时下边是从左往右的：最低那条平边的起点就是 V1
    _y, start, tilt = min(flat) if flat else (0.0, 0, 0.0)
    rot = -math.radians(tilt)
    cos, sin = math.cos(rot), math.sin(rot)

    def turn(p):
        return (p[0] * cos - p[1] * sin, p[0] * sin + p[1] * cos)

    ring = [turn(p) for p in poly]
    ring = ring[start:] + ring[:start]
    bulges = bulges[start:] + bulges[:start]
    rx0, ry0, rx1, ry1 = _bbox(ring)
    ring = [(round(p[0] - rx0, 6), round(p[1] - ry0, 6)) for p in ring]
    w, h = rx1 - rx0, ry1 - ry0

    holes = _holes(poly, circles, turn, (rx0, ry0))
    dia_b = None
    if any(len(r) > 1 for _c, r in holes):
        big = max(max(r) for _c, r in holes) * 2.0
        small = min(min(r) for _c, r in holes) * 2.0
        dia_b = _other_dia(dims, (x0, y0, x1, y1), size, {round(big, 1), round(small, 1)})

    raw: dict = {"kind": "polygon"}
    if len(ring) == 4:
        sides = [g.dist(ring[i], ring[(i + 1) % 4]) for i in range(4)]
        raw["outline"] = {"kind": "quad", "sides": [_n(s) for s in sides], "diag": _n(g.dist(ring[0], ring[2])),
                          "diag2": _n(g.dist(ring[1], ring[3]))}
    else:
        pts = []
        for x, y in ring:
            px = {"to": "L", "dist": _n(x)} if x <= w - x else {"to": "R", "dist": _n(w - x)}
            py = {"to": "B", "dist": _n(y)} if y <= h - y else {"to": "T", "dist": _n(h - y)}
            pts.append({"x": px, "y": py})
        raw["outline"] = {"kind": "points", "width": _n(w), "height": _n(h), "points": pts}
        cuts = []
        m = len(ring)
        for i in range(m):
            a, v, b = ring[i - 1], ring[i], ring[(i + 1) % m]
            concave = (v[0] - a[0]) * (b[1] - v[1]) - (v[1] - a[1]) * (b[0] - v[0]) < 0
            short = g.dist(a, v) < NOTCH_FRAC * min(w, h) and g.dist(v, b) < NOTCH_FRAC * min(w, h)
            straight = not bulges[i - 1] and not bulges[i]
            if concave and short and straight:
                cuts.append({"on": f"V{i + 1}", "shape": "vertex"})
        if cuts:
            raw["cutouts"] = cuts
    arcs = []
    for i, bulge in enumerate(bulges):
        if not bulge:
            continue
        a, b = ring[i], ring[(i + 1) % len(ring)]
        r, length = _arc_of(a, b, bulge)
        arcs.append({"edge": i + 1, "radius": _n(r), "bulge": "out" if bulge > 0 else "in", "arc_len": _n(length)})
    if arcs:
        raw["outline"]["arcs"] = arcs
    # 孔只量到直边：弧边的弦不是员工量孔位的那条线
    edges = [(ring[i], ring[(i + 1) % len(ring)]) if not bulges[i] else None for i in range(len(ring))]
    hole_rows = []
    for k, (c, radii) in enumerate(holes, start=1):
        at = _refs(c, edges)
        if at is None:
            notes.append(f"第 {k} 个孔挨不着两条不平行的边，没有定位")
            continue
        row = {"id": f"h{k}", "at": at}
        if len(radii) > 1:
            row.update(shape="countersunk", dia=_n(min(radii) * 2.0), dia_big=_n(max(radii) * 2.0))
            if dia_b is not None:
                row["dia_b"] = _n(dia_b)
        else:
            row.update(shape="round", dia=_n(radii[0] * 2.0))
        hole_rows.append(row)
    if hole_rows:
        raw["holes"] = hole_rows
    if any(r.get("shape") == "countersunk" for r in hole_rows):
        raw["pair"] = {"kind": "ab"}
    name = _nearest_text(texts, (x0, y0, x1, y1), size, _is_name)
    config = _nearest_text(texts, (x0, y0, x1, y1), size * 2.0, _is_config)
    notched = {int(c["on"][1:]) - 1 for c in raw.get("cutouts", []) if c.get("shape") == "vertex"}
    marks = [p for i, p in enumerate(ring) if i not in notched] + [c for c, _r in holes]
    return Piece(name=name, spec=SketchSpec.model_validate(raw), box=(x0, y0, x1, y1), config=config, notes=notes,
                 marks=marks)


def _n(v: float) -> dict:
    return {"v": round(float(v), 3), "src": "cad"}


def _refs(c, edges) -> list | None:
    """孔心量到最近的一条边、再量到另一条不平行的边（垂距）。"""
    cand = []
    for i, edge in enumerate(edges):
        if edge is None:
            continue
        a, b = edge
        ux, uy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(ux, uy)
        if length < 1e-9:
            continue
        ux, uy = ux / length, uy / length
        t = ((c[0] - a[0]) * ux + (c[1] - a[1]) * uy) / length
        d = abs((c[0] - a[0]) * uy - (c[1] - a[1]) * ux)
        cand.append((0 if -0.05 <= t <= 1.05 else 1, d, i, (ux, uy)))
    cand.sort()
    if not cand:
        return None
    first = cand[0]
    for other in cand[1:]:
        if abs(first[3][0] * other[3][1] - first[3][1] * other[3][0]) > 0.5:
            return [{"to": f"E{first[2] + 1}", "dist": _n(first[1])}, {"to": f"E{other[2] + 1}", "dist": _n(other[1])}]
    return None


def _holes(poly, circles, turn, origin) -> list:
    """圈里的孔：[(摆正后的孔心, [半径…])]，同心的几圈并成一个孔；比片子短边三成还大的圆不算孔。"""
    x0, y0, x1, y1 = _bbox(poly)
    limit = 0.3 * min(x1 - x0, y1 - y0)
    groups: list = []
    for (cx, cy), r in circles:
        if r <= 0 or r > limit or not _inside((cx, cy), poly):
            continue
        for gp in groups:
            if math.hypot(gp[0][0] - cx, gp[0][1] - cy) <= SNAP:
                if all(abs(r - q) > 0.05 for q in gp[1]):
                    gp[1].append(r)
                break
        else:
            groups.append(((cx, cy), [r]))
    out = []
    for c, radii in groups:
        p = turn(c)
        out.append(((p[0] - origin[0], p[1] - origin[1]), sorted(radii)))
    out.sort(key=lambda t: (-round(t[0][1]), t[0][0]))
    return out


def _other_dia(dims, box, size, known: set) -> float | None:
    """客户剖面上另写的那个直径（喇叭孔沉头：大口、小孔之外的那一个 = B 片的孔径）。恰好一种才用。"""
    found = set()
    for d in dims:
        if not d["dia"] or _gap(d["anchor"], box) > size * 1.5:
            continue
        v = d["value"]
        if v is None or v <= 0:
            continue
        if all(abs(v - k) > 0.6 for k in known):
            found.add(round(v, 1))
    return next(iter(found)) if len(found) == 1 else None


# ---------------------------------------------------------------- 读图上的东西

def _segments(ms) -> list:
    """模型空间里的线：[(起点, 终点, 凸度)]。凸度 0 是直线；不是 0 的是从起点到终点的一段弧（DXF 多段线的凸度：
    正的是逆时针那一段，等于 tan(圆心角 / 4)）。ARC 也换成同样的写法（ARC 总是从起角逆时针到止角）。"""
    segs = []
    for e in ms:
        t = e.dxftype()
        if t == "LINE":
            segs.append(((e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y), 0.0))
        elif t == "ARC":
            c, r = e.dxf.center, float(e.dxf.radius)
            a0, a1 = float(e.dxf.start_angle), float(e.dxf.end_angle)
            sweep = (a1 - a0) % 360.0
            if r <= 0 or sweep < 1e-6:
                continue
            pa = (c.x + r * math.cos(math.radians(a0)), c.y + r * math.sin(math.radians(a0)))
            pb = (c.x + r * math.cos(math.radians(a1)), c.y + r * math.sin(math.radians(a1)))
            segs.append((pa, pb, math.tan(math.radians(sweep) / 4.0)))
        elif t == "LWPOLYLINE":
            pts = list(e.get_points("xyb"))
            closed = bool(e.closed)
            for i in range(len(pts) - (0 if closed else 1)):
                a, b = pts[i], pts[(i + 1) % len(pts)]
                segs.append(((a[0], a[1]), (b[0], b[1]), float(a[2]) if abs(a[2]) > 1e-9 else 0.0))
        elif t == "POLYLINE" and not e.is_3d_polyline and not e.is_polygon_mesh and not e.is_poly_face_mesh:
            vs = [v for v in e.vertices]
            closed = bool(e.is_closed)
            for i in range(len(vs) - (0 if closed else 1)):
                a, b = vs[i], vs[(i + 1) % len(vs)]
                bulge = float(a.dxf.get("bulge", 0.0) or 0.0)
                segs.append(((a.dxf.location.x, a.dxf.location.y), (b.dxf.location.x, b.dxf.location.y),
                             bulge if abs(bulge) > 1e-9 else 0.0))
    return [s for s in segs if math.hypot(s[1][0] - s[0][0], s[1][1] - s[0][1]) > 1e-6]


def _arc_of(a, b, bulge: float) -> tuple[float, float]:
    """一段弧的半径与弧长（凸度 = tan(圆心角 / 4)）。"""
    chord = math.hypot(b[0] - a[0], b[1] - a[1])
    theta = 4.0 * math.atan(abs(bulge))
    r = chord / (2.0 * math.sin(theta / 2.0))
    return r, r * theta


def _reversed(poly: list, bulges: list) -> tuple[list, list]:
    """一圈反过来走：顶点倒序，第 i 条边是原来第 n-2-i 条倒着走，凸度变号。"""
    n = len(poly)
    return poly[::-1], [-bulges[(n - 2 - i) % n] for i in range(n)]


def _loops(segs: list) -> list:
    """首尾相接、每个点正好接两条线的那几圈：[(顶点, 每条边的凸度)]（顶点按走的先后，共线的点去掉；
    第 i 条边从第 i 个顶点走到下一个，凸度照这个走向）。"""
    cells: dict = {}
    nodes: list = []

    def node(p) -> int:
        cx, cy = round(p[0] / SNAP), round(p[1] / SNAP)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for k in cells.get((cx + dx, cy + dy), ()):
                    if math.hypot(nodes[k][0] - p[0], nodes[k][1] - p[1]) <= SNAP:
                        return k
        nodes.append(p)
        cells.setdefault((cx, cy), []).append(len(nodes) - 1)
        return len(nodes) - 1

    edges = []
    bulge_of = []
    adj: dict = {}
    for a, b, bulge in segs:
        ia, ib = node(a), node(b)
        if ia == ib:
            continue
        edges.append((ia, ib))
        bulge_of.append(bulge)
        adj.setdefault(ia, []).append(len(edges) - 1)
        adj.setdefault(ib, []).append(len(edges) - 1)
    seen: set = set()
    out = []
    for start in range(len(edges)):
        if start in seen:
            continue
        comp, stack, verts = set(), [start], set()
        while stack:
            j = stack.pop()
            if j in comp:
                continue
            comp.add(j)
            for v in edges[j]:
                verts.add(v)
                stack += [x for x in adj[v] if x not in comp]
        seen |= comp
        if len(comp) < 3 or any(len(adj[v]) != 2 for v in verts):
            continue
        order = [edges[start][0], edges[start][1]]
        bulges = [bulge_of[start]]
        used = {start}
        while len(used) < len(comp):
            tail = order[-1]
            nxt = next((j for j in adj[tail] if j not in used), None)
            if nxt is None:
                break
            used.add(nxt)
            a, b = edges[nxt]
            order.append(b if a == tail else a)
            bulges.append(bulge_of[nxt] if a == tail else -bulge_of[nxt])
        ring = [nodes[v] for v in order[:-1]]
        out.append(_drop_collinear(ring, bulges[:len(ring)]))
    return [r for r in out if len(r[0]) >= 3]


def _drop_collinear(ring: list, bulges: list | None = None) -> tuple[list, list]:
    """去掉直线中间的点（两头挨着弧的不去）。交回 (顶点, 凸度)。"""
    bulges = list(bulges) if bulges is not None else [0.0] * len(ring)
    keep = []
    n = len(ring)
    for i in range(n):
        a, v, b = ring[i - 1], ring[i], ring[(i + 1) % n]
        if bulges[i - 1] or bulges[i]:
            keep.append(i)
            continue
        ux, uy = v[0] - a[0], v[1] - a[1]
        wx, wy = b[0] - v[0], b[1] - v[1]
        la, lb = math.hypot(ux, uy), math.hypot(wx, wy)
        if la < 1e-9 or lb < 1e-9:
            continue
        if abs(ux * wy - uy * wx) / (la * lb) < math.sin(math.radians(0.3)) and ux * wx + uy * wy > 0:
            continue
        keep.append(i)
    return [ring[i] for i in keep], [bulges[i] for i in keep]


def _dims(ms) -> list:
    out = []
    for e in ms.query("DIMENSION"):
        pts = []
        for k in ("defpoint2", "defpoint3", "defpoint4"):
            if e.dxf.hasattr(k):
                p = e.dxf.get(k)
                pts.append((p.x, p.y))
        text = str(e.dxf.get("text", "") or "")
        m = _DIA_RE.search(text)
        value = e.dxf.get("actual_measurement", None)
        if m and m.group(1):
            value = float(m.group(1))
        anchor = (e.dxf.defpoint.x, e.dxf.defpoint.y)
        out.append({"pts": pts, "value": float(value) if value is not None else None, "dia": bool(m),
                    "anchor": anchor})
    return out


def _dim_on(d: dict, poly: list) -> bool:
    """这条标注量的两头都落在这一圈的顶点上（或圈里）。"""
    pts = d["pts"][:2]
    if len(pts) < 2:
        return False
    tol = SNAP * 4
    return all(any(math.hypot(p[0] - v[0], p[1] - v[1]) <= tol for v in poly) or _inside(p, poly) for p in pts)


def _texts(ms) -> list:
    out = []
    for e in ms.query("TEXT MTEXT"):
        try:
            s = e.dxf.text if e.dxftype() == "TEXT" else e.plain_text()
        except Exception:  # noqa: BLE001
            continue
        s = str(s or "").strip()
        if s:
            out.append(((e.dxf.insert.x, e.dxf.insert.y), s))
    return out


def _circles(ms) -> list:
    out = []
    for e in ms.query("CIRCLE"):
        out.append(((e.dxf.center.x, e.dxf.center.y), float(e.dxf.radius)))
    for ins in ms.query("INSERT"):
        try:
            for v in ins.virtual_entities():
                if v.dxftype() == "CIRCLE":
                    out.append(((v.dxf.center.x, v.dxf.center.y), float(v.dxf.radius)))
        except Exception:  # noqa: BLE001 - 坏块：跳过这一个
            continue
    return out


def _is_name(s: str) -> bool:
    from bll.dwg.glass_no import Rules

    s = s.strip()
    if not _NAME_RE.match(s) or not re.search(r"[A-Za-z]", s) or not re.search(r"\d", s):
        return False
    try:
        return not Rules().not_glass(s)
    except Exception:  # noqa: BLE001 - 配错的正则：照宽松的认
        return True


def _is_config(s: str) -> bool:
    return bool(_CONFIG_RE.search(s)) and len(s) <= 60


def _nearest_text(texts, box, reach: float, ok) -> str:
    best = None
    for p, s in texts:
        if not ok(s):
            continue
        d = _gap(p, box)
        if d <= reach and (best is None or d < best[0]):
            best = (d, s)
    return best[1] if best else ""


# ---------------------------------------------------------------- 几何小件

def _bbox(pts) -> tuple:
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _area(poly) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(poly, poly[1:] + poly[:1])) / 2.0


def _centroid(poly) -> tuple:
    return sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)


def _inside(p, poly) -> bool:
    x, y = p
    hit = False
    for (xa, ya), (xb, yb) in zip(poly, poly[1:] + poly[:1]):
        if (ya > y) != (yb > y) and x < (xb - xa) * (y - ya) / (yb - ya) + xa:
            hit = not hit
    return hit


def _gap(p, box) -> float:
    x0, y0, x1, y1 = box
    dx = max(x0 - p[0], 0.0, p[0] - x1)
    dy = max(y0 - p[1], 0.0, p[1] - y1)
    return math.hypot(dx, dy)


# ---------------------------------------------------------------- 预览图

def piece_pngs(doc, boxes: list, *, dpi: int = 110) -> list:
    """客户图上每一片那一块（外接框四周放出半片）各渲一张 PNG（字节）。渲不出的那一张是空字节。"""
    import io
    import tempfile

    from bll.dwg import to_pdf

    out = [b"" for _ in boxes]
    try:
        from reportlab.pdfgen import canvas
        import pypdfium2 as pdfium
    except ImportError:
        return out
    from bll import pdfium_guard

    try:
        player = to_pdf.record_doc(doc, color=True)
    except Exception:  # noqa: BLE001 - 画不出：左边就不摆原图
        return out
    with tempfile.TemporaryDirectory() as tmp:
        pdf_path = Path(tmp) / "片.pdf"
        c = canvas.Canvas(str(pdf_path))
        drawn = []
        for x0, y0, x1, y1 in boxes:
            pad = 0.45 * max(x1 - x0, y1 - y0)
            count, _fit = to_pdf.draw_page(c, player, (x0 - pad, y0 - pad, x1 + pad, y1 + pad))
            drawn.append(count > 0)
            if count:
                c.showPage()
        c.save()
        if not any(drawn):
            return out
        scale = dpi / 72.0
        with pdfium_guard.held():
            pdoc = pdfium.PdfDocument(str(pdf_path))
        try:
            page_no = 0
            for k, ok in enumerate(drawn):
                if not ok:
                    continue
                with pdfium_guard.held():
                    page = pdoc[page_no]
                with pdfium_guard.held():
                    try:
                        img = pdfium_guard.render_pil(page, scale=scale)
                    finally:
                        page.close()
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                out[k] = buf.getvalue()
                page_no += 1
        finally:
            with pdfium_guard.held():
                pdfium_guard.close_quietly(pdoc)
    return out

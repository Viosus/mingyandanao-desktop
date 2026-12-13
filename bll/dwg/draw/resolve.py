"""参数 → 几何：把一份 `SketchSpec` 解成每一片的轮廓、孔、开口的坐标（2026-12-02，手画图转绘）。

只做确定性的换算，一个数都不补：缺的写进 `Model.problems`（「宽未提供」），有问题就不画。
本厂标准里的五金尺寸在这里取（来历记「本厂标准」），标准里没有那个预设也是一条问题。

怎么解
------
1. **基础外形**：矩形是四个点；`points` 是外接框宽高加每个顶点离框边多少；`quad` 是四条边长加一条对角线
   （两个三角形闭式解，多给的那条对角线只拿来核对）。一律逆时针，`V1` 在左下。
2. **沿边拼接**（`geometry` 文件头）：每个角至多一处改动（圆角、切角、角上的开口、门夹、地锁），
   每条边上若干处（方口、弧形口、蝴蝶夹；卡槽只占位置不改轮廓）；重叠、出边都是问题。
3. **两圈**：`ring` 是成品外形；`solid` 是主视图画实线的那一圈——按「切割外形加水切线」画的开口在这一圈里
   换成口到口的直线，开口本身进 `hidden`（虚线）。
   异形上的**顶点缺口**（`Cutout(shape="vertex", on="Vk")`，2026-12-12 照中融案例 NC612）：`Vk` 是一个阴角，它两边那两条
   边本来就在轮廓里，按水切线画时实线这一圈从 `Vk-1` 直接连到 `Vk+1`，那两条边进虚线；口的样子照顶点、不另给宽深。
4. **孔**：两条不平行的基准各定一条线，交点是孔心；对另一个孔定位的按依赖先后解。每条基准留下
   「从哪一点量到哪一点、量出来是多少」（`RefGeom`），标注照它原样标——图上出现的就是人写的那个数。

零 Qt、不读库、不写文件。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from bll.dwg.draw import geometry as g
from bll.dwg.draw import hardware
from bll.dwg.draw.geometry import Frame, Pt, Seg
from bll.dwg.draw.standard import Std
from bll.numfmt import fmt_num
from schemas.sketch import SketchSpec

RECT_EDGES = {"B": 0, "R": 1, "T": 2, "L": 3}
RECT_CORNERS = {"BL": 0, "BR": 1, "TR": 2, "TL": 3}
EDGE_ZH = {"B": "下边", "R": "右边", "T": "上边", "L": "左边"}
CORNER_ZH = {"BL": "左下角", "BR": "右下角", "TR": "右上角", "TL": "左上角"}


@dataclass
class RefGeom:
    """一条定位在图上怎么标：从 `a`（基准上的垂足 / 另一个孔心）量到 `b`（孔心）。`side` = 基准那条边在哪一侧。"""

    a: Pt
    b: Pt
    value: float
    to: str = ""


@dataclass
class HoleGeom:
    id: str
    shape: str
    center: Pt
    dia: float = 0.0
    dia_big: float = 0.0
    w: float = 0.0
    h: float = 0.0
    refs: list[RefGeom] = field(default_factory=list)
    own: bool = True              # False = 五金自带的孔（门夹那个），只在放大图里标


@dataclass
class ModGeom:
    """一处改轮廓的东西：圆角 / 切角 / 开口 / 五金。"""

    id: str
    kind: str                     # fillet / chamfer / notch / arc_notch / door_clamp / floor_lock / butterfly / slot
    where: str                    # corner / edge
    index: int                    # 第几个角 / 第几条边（从 0 数）
    a: Pt
    b: Pt
    path: list[Seg]
    waterjet: bool = False
    params: dict = field(default_factory=dict)
    frame: Frame | None = None
    t0: float = 0.0               # 边上的：沿边从哪儿到哪儿
    t1: float = 0.0
    preset: str = ""
    cuts: bool = True


@dataclass
class PaneModel:
    key: str
    verts: list[Pt]
    base: list[Seg]
    ring: list[Seg] = field(default_factory=list)
    solid: list[Seg] = field(default_factory=list)
    hidden: list[list[Seg]] = field(default_factory=list)
    holes: list[HoleGeom] = field(default_factory=list)
    mods: list[ModGeom] = field(default_factory=list)
    frit: list[Pt] = field(default_factory=list)          # 不彩釉的那个窗口（四个点）；空 = 没有彩釉带
    step: dict = field(default_factory=dict)              # 大小片：{L/R/T/B: 缩进多少}
    label: str = ""

    @property
    def box(self) -> tuple[float, float, float, float]:
        return g.bbox(self.base)

    @property
    def width(self) -> float:
        b = self.box
        return b[2] - b[0]

    @property
    def height(self) -> float:
        b = self.box
        return b[3] - b[1]


@dataclass
class Model:
    kind: str
    panes: list[PaneModel] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)     # 有一条就不画
    notes: list[str] = field(default_factory=list)        # 说一句、不挡路
    needs: list[str] = field(default_factory=list)        # 用到的标准里的东西（`standard.lacks` 的入参）
    finished_view: bool = False
    bend: object = None                                   # 圆弧玻璃（直加弯）：解出来的那几个量（`bent.BendGeom`）
    spec: SketchSpec | None = None

    @property
    def ok(self) -> bool:
        return not self.problems


# ---------------------------------------------------------------- 小工具

class _Bad(Exception):
    """这一样解不出来（原因是给人看的一句）。"""


def _need(num, what: str) -> float:
    v = getattr(num, "v", None)
    if v is None:
        raise _Bad(f"{what}未提供")
    v = float(v)
    if v != v or v <= 0:
        raise _Bad(f"{what}要是大于 0 的数")
    return v


def _opt(num, what: str = "") -> float:
    v = getattr(num, "v", None)
    if v is None:
        return 0.0
    v = float(v)
    if v != v or v < 0:
        raise _Bad(f"{what}不能是负数")
    return v


def edge_name(pane_kind: str, i: int) -> str:
    """第 i 条边（从 0 数）给人看的名字。"""
    if pane_kind == "rect":
        return EDGE_ZH[["B", "R", "T", "L"][i]]
    return f"第 {i + 1} 条边"


def _edge_index(name: str, n: int, rect: bool) -> int | None:
    name = (name or "").strip().upper()
    if rect and name in RECT_EDGES:
        return RECT_EDGES[name]
    if name.startswith("E") and name[1:].isdigit():
        i = int(name[1:]) - 1
        return i if 0 <= i < n else None
    return None


def _corner_index(name: str, n: int, rect: bool) -> int | None:
    name = (name or "").strip().upper()
    if rect and name in RECT_CORNERS:
        return RECT_CORNERS[name]
    if name.startswith("V") and name[1:].isdigit():
        i = int(name[1:]) - 1
        return i if 0 <= i < n else None
    return None


# ---------------------------------------------------------------- 基础外形

def base_vertices(spec: SketchSpec) -> list[Pt]:
    """基础外形的顶点（逆时针，外接框左下在原点）。缺数、解不出来抛 `_Bad`。"""
    o = spec.outline
    if o.kind == "rect":
        if spec.kind == "arc_straight":
            # 圆弧玻璃（直加弯）：立面是展开的矩形，宽 = 直段 + 弧长 + 直段（`bent.solve`），高照写
            from bll.dwg.draw import bent

            try:
                w = bent.solve(spec.bend).unfolded
            except bent.Unsolved as why:
                raise _Bad(str(why)) from None
            return [(0.0, 0.0), (w, 0.0), (w, _need(o.height, "高")), (0.0, _need(o.height, "高"))]
        w, h = _need(o.width, "宽"), _need(o.height, "高")
        return [(0.0, 0.0), (w, 0.0), (w, h), (0.0, h)]
    if o.kind == "points":
        w, h = _need(o.width, "外接框的宽"), _need(o.height, "外接框的高")
        if len(o.points) < 3:
            raise _Bad("异形至少要三个顶点")
        pts: list[Pt] = []
        for i, v in enumerate(o.points, start=1):
            dx = _opt(v.x.dist, f"第 {i} 个顶点离边的距离") if v.x.dist.v is not None else None
            dy = _opt(v.y.dist, f"第 {i} 个顶点离边的距离") if v.y.dist.v is not None else None
            if dx is None or dy is None:
                raise _Bad(f"第 {i} 个顶点的位置未提供")
            x = w - dx if str(v.x.to).upper() == "R" else dx
            y = h - dy if str(v.y.to).upper() == "T" else dy
            if not (-1e-6 <= x <= w + 1e-6 and -1e-6 <= y <= h + 1e-6):
                raise _Bad(f"第 {i} 个顶点落在外接框外面")
            pts.append((x, y))
        if g.area(pts) <= 0:
            raise _Bad("顶点要按逆时针给")
        return pts
    if o.kind == "quad":
        if len(o.sides) != 4:
            raise _Bad("四边形要四条边长（下、右、上、左）")
        b, r, t, lft = (_need(s, zh) for s, zh in zip(o.sides, ("下边长", "右边长", "上边长", "左边长")))
        if o.diag.v is not None:
            d13 = _need(o.diag, "对角线")
            v3 = _apex((0.0, 0.0), (b, 0.0), d13, r, "下边、右边与对角线")
            v4 = _apex((0.0, 0.0), v3, lft, t, "上边、左边与对角线")
        elif o.diag2.v is not None:
            d24 = _need(o.diag2, "对角线")
            v4 = _apex((0.0, 0.0), (b, 0.0), lft, d24, "下边、左边与对角线")
            v3 = _apex((b, 0.0), v4, r, t, "上边、右边与对角线", flip=True)
        else:
            raise _Bad("四边形的对角线未提供")
        pts = [(0.0, 0.0), (b, 0.0), v3, v4]
        if g.area(pts) <= 0:
            raise _Bad("这几条边长拼不成四边形")
        x0 = min(p[0] for p in pts)
        y0 = min(p[1] for p in pts)
        return [(p[0] - x0, p[1] - y0) for p in pts]
    raise _Bad("认不出这种外形")


def _apex(a: Pt, b: Pt, ra: float, rb: float, what: str, flip: bool = False) -> Pt:
    """已知底边两端 `a`、`b` 与到顶点的两段距离，求顶点（在 a→b 左边；`flip` 取右边）。"""
    base = g.dist(a, b)
    if base <= g.EPS or ra + rb < base - 1e-6 or abs(ra - rb) > base + 1e-6:
        raise _Bad(f"{what}拼不成三角形")
    x = (ra * ra - rb * rb + base * base) / (2.0 * base)
    y = math.sqrt(max(ra * ra - x * x, 0.0))
    u = g.unit(g.sub(b, a))
    n = g.left(u)
    if flip:
        n = g.mul(n, -1.0)
    return (a[0] + u[0] * x + n[0] * y, a[1] + u[1] * x + n[1] * y)


def other_diagonal(pts) -> tuple[float, float]:
    """四边形两条对角线的长（左下→右上、右下→左上）。"""
    return g.dist(pts[0], pts[2]), g.dist(pts[1], pts[3])


def _base_edges(spec: SketchSpec, verts: list[Pt], out: Model) -> list[Seg]:
    n = len(verts)
    segs = [g.line(verts[i], verts[(i + 1) % n]) for i in range(n)]
    for arc in spec.outline.arcs:
        i = int(arc.edge) - 1
        if not (0 <= i < n):
            raise _Bad("弧边写的是第几条边认不出")
        r = _need(arc.radius, f"第 {i + 1} 条边的半径")
        seg = g.arc_through(segs[i].a, segs[i].b, r, bulge_left=str(arc.bulge) == "in")
        if seg is None:
            raise _Bad(f"第 {i + 1} 条边的半径比弦长的一半还小")
        segs[i] = seg
        if arc.arc_len.v is not None and abs(seg.length() - float(arc.arc_len.v)) > max(2.0, seg.length() * 0.002):
            out.notes.append(f"第 {i + 1} 条边按半径算出来的弧长是 {fmt_num(round(seg.length(), 1))}，"
                             f"图上写的是 {fmt_num(arc.arc_len.v)}")
    return segs


# ---------------------------------------------------------------- 一片

@dataclass
class _CornerMod:
    la: float          # 入边上占多长
    lb: float          # 出边上占多长
    mod: ModGeom


def _pane_filter(items, key: str):
    return [x for x in items if not getattr(x, "panes", "") or str(getattr(x, "panes", "")).upper() == key.upper()]


def _corner_frame(verts, i: int, along_in: bool) -> Frame:
    """角 i 上的局部坐标：`p` 沿「顺着的那条边」、`q` 沿另一条，都背离角点。"""
    n = len(verts)
    v = verts[i]
    back = g.unit(g.sub(verts[(i - 1) % n], v))     # 沿入边背离角点
    fwd = g.unit(g.sub(verts[(i + 1) % n], v))      # 沿出边背离角点
    return Frame(v, back, fwd) if along_in else Frame(v, fwd, back)


def _horizontal_is_in(verts, i: int) -> bool:
    """角 i 的入边是不是更「水平」的那一条（矩形四个角用它把「沿水平边」换成入边 / 出边）。"""
    n = len(verts)
    u_in = g.unit(g.sub(verts[i], verts[(i - 1) % n]))
    u_out = g.unit(g.sub(verts[(i + 1) % n], verts[i]))
    return abs(u_in[0]) >= abs(u_out[0])


def _place_corner(local_path, frame: Frame, along_in: bool) -> tuple[Pt, Pt, list[Seg]]:
    """局部路径（从 q 边到 p 边）搬到世界里，并理成沿轮廓行进的方向（从入边上的点到出边上的点）。"""
    path = frame.path(local_path)
    if along_in:            # p 是入边：轮廓先到 p 边上的点，所以倒过来走
        path = g.reverse_path(path)
    return path[0].a, path[-1].b, path


def _resolve_pane(spec: SketchSpec, std: Std, key: str, out: Model) -> PaneModel | None:
    try:
        verts = base_vertices(spec)
        base = _base_edges(spec, verts, out)
    except _Bad as bad:
        out.problems.append(str(bad))
        return None
    n = len(verts)
    rect = spec.outline.kind == "rect"
    pane = PaneModel(key=key, verts=verts, base=base)
    kind = "rect" if rect else "polygon"
    default_draw = std.s(f"opening.{kind}") or "finished"

    corners: dict[int, _CornerMod] = {}
    edges: dict[int, list[ModGeom]] = {i: [] for i in range(n)}

    def claim(i: int, cm: _CornerMod, what: str) -> None:
        if i in corners:
            raise _Bad(f"{what}和同一个角上另一处开口撞了")
        if base[(i - 1) % n].is_arc or base[i].is_arc:
            raise _Bad(f"{what}开在弧边上，画不了")
        corners[i] = cm

    # ---- 角上的：圆角 / 切角
    for c in _pane_filter(spec.corners, key):
        try:
            i = _corner_index(c.at, n, rect)
            if i is None:
                raise _Bad("圆角写的是哪个角认不出")
            v = verts[i]
            u_in = g.unit(g.sub(v, verts[(i - 1) % n]))
            u_out = g.unit(g.sub(verts[(i + 1) % n], v))
            if c.kind == "chamfer":
                a_len, b_len = _need(c.a, "切角的尺寸"), _need(c.b, "切角的尺寸")
                if not _horizontal_is_in(verts, i):
                    a_len, b_len = b_len, a_len            # a 沿水平边：这个角的水平边是出边
                pa, pb = g.sub(v, g.mul(u_in, a_len)), g.add(v, g.mul(u_out, b_len))
                mod = ModGeom(f"corner{i}", "chamfer", "corner", i, pa, pb, [g.line(pa, pb)],
                              params={"a": a_len, "b": b_len})
                claim(i, _CornerMod(a_len, b_len, mod), "切角")
            else:
                r = _need(c.r, "圆角半径")
                got = g.fillet(v, u_in, u_out, r)
                if got is None:
                    raise _Bad("这个角是平的，倒不了圆角")
                pa, pb, seg = got
                t = g.dist(pa, v)
                mod = ModGeom(f"corner{i}", "fillet", "corner", i, pa, pb, [seg], params={"r": r})
                claim(i, _CornerMod(t, t, mod), "圆角")
        except _Bad as bad:
            out.problems.append(str(bad))

    # ---- 开口
    vnotch: dict[int, ModGeom] = {}                 # 顶点缺口：边的序号 → 那一处
    for k, c in enumerate(_pane_filter(spec.cutouts, key), start=1):
        name = f"第 {k} 处开口"
        try:
            waterjet = (c.draw_as or default_draw) == "waterjet"
            if c.shape == "vertex":
                i = None if rect else _corner_index(c.on, n, rect)
                if i is None:
                    raise _Bad(f"{name}是顶点缺口，要写在异形的哪个顶点上")
                before, after = (i - 1) % n, i
                if base[before].is_arc or base[after].is_arc:
                    raise _Bad(f"{name}挨着弧边，画不了")
                if before in vnotch or after in vnotch or i in corners:
                    raise _Bad(f"{name}和旁边另一处开口撞了")
                if g.cross(g.sub(verts[i], verts[before]), g.sub(verts[(i + 1) % n], verts[i])) >= 0:
                    raise _Bad(f"{name}写的那个顶点不是往里凹的")
                path = [base[before], base[after]]
                mod = ModGeom(c.id or f"cut{k}", "vnotch", "corner", i, verts[before], verts[(i + 1) % n], path,
                              waterjet, {"a": g.dist(*_ends(base[before])), "b": g.dist(*_ends(base[after]))})
                vnotch[before] = vnotch[after] = mod
                continue
            ci = _corner_index(c.on, n, rect)
            ei = _edge_index(c.on, n, rect)
            w, d = _need(c.w, f"{name}的宽"), _need(c.d, f"{name}的深")
            inner_r = _opt(c.inner_r, f"{name}的内角半径")
            if ci is not None:
                along_in = _horizontal_is_in(verts, ci)     # w 沿水平边
                frame = _corner_frame(verts, ci, along_in)
                pa, pb, path = _place_corner(hardware.corner_notch_path(w, d, inner_r), frame, along_in)
                mod = ModGeom(c.id or f"cut{k}", "notch", "corner", ci, pa, pb, path, waterjet,
                              {"w": w, "d": d, "inner_r": inner_r}, frame)
                claim(ci, _CornerMod(w if along_in else d, d if along_in else w, mod), name)
            elif ei is not None:
                if base[ei].is_arc:
                    raise _Bad(f"{name}开在弧边上，画不了")
                if c.shape == "arc":
                    if d > w / 2.0 + 1e-6:
                        raise _Bad(f"{name}的深比宽的一半还大，画不成弧形口")
                    local = hardware.arc_notch_path(w, d)
                    params = {"w": w, "d": d, "r": hardware.arc_notch_radius(w, d)}
                    mkind = "arc_notch"
                else:
                    local = hardware.edge_notch_path(w, d, inner_r)
                    params = {"w": w, "d": d, "inner_r": inner_r}
                    mkind = "notch"
                edges[ei].append(_edge_mod(c.id or f"cut{k}", mkind, ei, verts, c.start, w, local, params,
                                           waterjet, name, rect))
            else:
                raise _Bad(f"{name}开在哪条边认不出")
        except _Bad as bad:
            out.problems.append(str(bad))

    # ---- 五金
    for k, hw in enumerate(_pane_filter(spec.hardware, key), start=1):
        name = f"「{hw.preset}」" if hw.preset else f"第 {k} 处五金"
        try:
            if not hw.preset:
                raise _Bad(f"第 {k} 处五金开口用哪个预设未提供")
            row = std.hardware(hw.preset)
            out.needs.append(f"hardware:{hw.preset}")
            if row is None:
                raise _Bad(f"本厂标准的五金预设里没有{name}")
            fam = hardware.FAMILIES.get(str(row.get("family") or ""))
            if fam is None:
                raise _Bad(f"{name}的预设认不出是哪一种五金")
            p = hardware.merged_params(row, {a: b.v for a, b in (hw.over or {}).items()})
            why = hardware.params_problem(fam, p)
            if why:
                raise _Bad(f"{name}：{why}")
            if fam.where == "corner":
                ci = _corner_index(hw.on, n, rect)
                if ci is None:
                    raise _Bad(f"{name}开在哪个角认不出")
                horizontal = (hw.along or "h").lower() != "v"
                along_in = _horizontal_is_in(verts, ci) == horizontal
                frame = _corner_frame(verts, ci, along_in)
                local, lp, lq = hardware.corner_path(fam.key, p)
                pa, pb, path = _place_corner(local, frame, along_in)
                mod = ModGeom(hw.id or f"hw{k}", fam.key, "corner", ci, pa, pb, path, False, p, frame, preset=hw.preset)
                claim(ci, _CornerMod(lp if along_in else lq, lq if along_in else lp, mod), name)
                for hp, hq, dia in hardware.corner_holes(fam.key, p):
                    pane.holes.append(HoleGeom(f"{mod.id}-hole", "round", frame.pt(hp, hq), dia=dia, own=False))
            else:
                ei = _edge_index(hw.on, n, rect)
                if ei is None:
                    raise _Bad(f"{name}开在哪条边认不出")
                if base[ei].is_arc:
                    raise _Bad(f"{name}开在弧边上，画不了")
                local, w = hardware.edge_path(fam.key, p)
                mod = _edge_mod(hw.id or f"hw{k}", fam.key, ei, verts, hw.start, w, local, p, False, name, rect)
                mod.preset, mod.cuts = hw.preset, fam.cuts
                edges[ei].append(mod)
        except _Bad as bad:
            out.problems.append(str(bad))

    # ---- 拼两圈
    ring: list[Seg] = []
    solid: list[Seg] = []

    def push(seq: list[Seg], seg: Seg) -> None:
        if seg.is_arc or g.dist(seg.a, seg.b) > 1e-6:
            seq.append(seg)

    for i in range(n):
        e = base[i]
        nxt = (i + 1) % n
        if i in vnotch:
            if edges[i] or i in corners or nxt in corners:
                out.problems.append(f"{edge_name(kind, i)}上的开口和顶点缺口撞了")
                continue
            m = vnotch[i]
            ring.append(e)
            if not m.waterjet:
                solid.append(e)
            elif i == (m.index - 1) % n:
                push(solid, g.line(m.a, m.b))           # 口到口的那一刀
                pane.hidden.append(m.path)
            continue
        if e.is_arc:
            if edges[i] or i in corners or nxt in corners:
                pass                                   # 已经在上面报过
            ring.append(e)
            solid.append(e)
        else:
            u = g.unit(g.sub(e.b, e.a))
            length = g.dist(e.a, e.b)
            lo = corners[i].lb if i in corners else 0.0
            hi = length - (corners[nxt].la if nxt in corners else 0.0)
            mods = sorted(edges[i], key=lambda m: m.t0)
            cur = lo
            bad = False
            for m in mods:
                if m.t0 < cur - 1e-6 or m.t1 > hi + 1e-6:
                    out.problems.append(f"{edge_name(kind, i)}上的开口互相压着，或者伸出了这条边")
                    bad = True
                    break
                cur = m.t1 if m.cuts else cur
            if hi < lo - 1e-6:
                out.problems.append(f"{edge_name(kind, i)}两头的开口加起来比这条边还长")
                bad = True
            if bad:
                continue
            cur_pt = g.add(e.a, g.mul(u, lo))
            for m in mods:
                if not m.cuts:
                    continue
                for seq in (ring, solid):
                    push(seq, g.line(cur_pt, m.a))
                ring.extend(m.path)
                if m.waterjet:
                    push(solid, g.line(m.a, m.b))
                    pane.hidden.append(m.path)
                else:
                    solid.extend(m.path)
                cur_pt = m.b
            end_pt = g.add(e.a, g.mul(u, hi))
            for seq in (ring, solid):
                push(seq, g.line(cur_pt, end_pt))
        if nxt in corners:
            m = corners[nxt].mod
            ring.extend(m.path)
            if m.waterjet:
                push(solid, g.line(m.a, m.b))
                pane.hidden.append(m.path)
            else:
                solid.extend(m.path)
    pane.ring, pane.solid = ring, solid
    pane.mods = ([c.mod for _i, c in sorted(corners.items())] + [m for i in range(n) for m in edges[i]]
                 + list({id(m): m for m in vnotch.values()}.values()))
    if out.problems:
        return pane
    if not g.closed(ring) or not g.closed(solid):
        out.problems.append("这几处开口拼不成一圈完整的轮廓")
        return pane

    _resolve_holes(spec, pane, key, rect, out)
    _resolve_frit(spec, pane, key, out)
    if any(m.waterjet for m in pane.mods):
        out.needs.append("notes.waterjet")
    return pane


def _ends(seg: Seg) -> tuple[Pt, Pt]:
    return seg.a, seg.b


def _edge_mod(mid: str, kind: str, ei: int, verts, start, w: float, local, params: dict, waterjet: bool,
              name: str, rect: bool) -> ModGeom:
    n = len(verts)
    a, b = verts[ei], verts[(ei + 1) % n]
    length = g.dist(a, b)
    u = g.unit(g.sub(b, a))
    if start is None or start.dist.v is None:
        raise _Bad(f"{name}离边端多少未提供")
    s = float(start.dist.v)
    if s < 0:
        raise _Bad(f"{name}离边端的距离不能是负数")
    t0 = length - s - w if _from_end(str(start.to), ei, n, rect) else s
    if t0 < -1e-6 or t0 + w > length + 1e-6:
        raise _Bad(f"{name}伸出了这条边")
    origin = g.add(a, g.mul(u, t0))
    frame = Frame(origin, u, g.left(u))
    path = frame.path(local)
    return ModGeom(mid, kind, "edge", ei, origin, g.add(a, g.mul(u, t0 + w)), path, waterjet, params, frame,
                   t0=t0, t1=t0 + w)


#: 矩形每条边的起点端、终点端各挨着哪条边（逆时针：下边从左到右，右边从下到上，上边从右到左，左边从上到下）
_RECT_ENDS = {0: ("L", "R"), 1: ("B", "T"), 2: ("R", "L"), 3: ("T", "B")}


def _from_end(to: str, ei: int, n: int, rect: bool) -> bool:
    """`start.to` 说的是这条边的终点那一端吗（否则是起点那一端）。"""
    to = (to or "").strip().upper()
    if to in ("END", "终点"):
        return True
    if to in ("START", "起点", ""):
        return False
    if rect and ei in _RECT_ENDS:
        first, last = _RECT_ENDS[ei]
        if to == last or to in (k for k, v in RECT_CORNERS.items() if v == (ei + 1) % n):
            return True
        if to == first or to in (k for k, v in RECT_CORNERS.items() if v == ei):
            return False
    if to.startswith("V") and to[1:].isdigit():
        return int(to[1:]) - 1 == (ei + 1) % n
    return False


# ---------------------------------------------------------------- 孔

def _ref_line(ref, pane: PaneModel, rect: bool, centers: dict, what: str):
    """一条基准定的那条线：返回 (线上一点, 线的方向, 基准的名字)。"""
    to = str(ref.to or "").strip()
    d = ref.dist.v
    if d is None:
        raise _Bad(f"{what}的位置未提供")
    d = float(d)
    if d < 0:
        raise _Bad(f"{what}的位置不能是负数")
    up = to.upper()
    x0, y0, x1, y1 = pane.box
    n = len(pane.verts)
    if up.startswith("HOLE:"):
        other = centers.get(to.split(":", 1)[1])
        if other is None:
            return None
        way = str(ref.dir or "").lower()
        if way in ("left", "right"):
            x = other[0] + (d if way == "right" else -d)
            return (x, other[1]), (0.0, 1.0), to
        if way in ("up", "down"):
            y = other[1] + (d if way == "up" else -d)
            return (other[0], y), (1.0, 0.0), to
        raise _Bad(f"{what}对另一个孔定位时要写明在它的哪一边")
    ei = _edge_index(up, n, rect)
    if ei is not None:
        e = pane.base[ei]
        if e.is_arc:
            raise _Bad(f"{what}不能对着弧边定位")
        u = g.unit(g.sub(e.b, e.a))
        return g.add(e.a, g.mul(g.left(u), d)), u, up
    if up in ("L", "R"):
        return ((x0 + d) if up == "L" else (x1 - d), y0), (0.0, 1.0), up
    if up in ("B", "T"):
        return (x0, (y0 + d) if up == "B" else (y1 - d)), (1.0, 0.0), up
    raise _Bad(f"{what}对着哪条边定位认不出")


def _foot(center: Pt, ref, pane: PaneModel, rect: bool, centers: dict) -> Pt:
    """孔心在这条基准上的垂足（对孔定位的就是那个孔心）。"""
    to = str(ref.to or "").strip()
    up = to.upper()
    if up.startswith("HOLE:"):
        return centers[to.split(":", 1)[1]]
    x0, y0, x1, y1 = pane.box
    ei = _edge_index(up, len(pane.verts), rect)
    if ei is not None:
        e = pane.base[ei]
        u = g.unit(g.sub(e.b, e.a))
        return g.add(e.a, g.mul(u, g.dot(g.sub(center, e.a), u)))
    if up == "L":
        return (x0, center[1])
    if up == "R":
        return (x1, center[1])
    if up == "B":
        return (center[0], y0)
    return (center[0], y1)


def _resolve_holes(spec: SketchSpec, pane: PaneModel, key: str, rect: bool, out: Model) -> None:
    holes = _pane_filter(spec.holes, key)
    centers: dict[str, Pt] = {}
    todo = list(enumerate(holes, start=1))
    poly = g.flatten(pane.ring)
    for _round in range(len(todo) + 1):
        left_over = []
        for k, h in todo:
            what = f"第 {k} 个孔"
            hid = h.id or f"h{k}"
            try:
                if len(h.at) != 2:
                    raise _Bad(f"{what}要两条基准才定得了位置")
                lines = [_ref_line(r, pane, rect, centers, what) for r in h.at]
                if any(ln is None for ln in lines):
                    left_over.append((k, h))
                    continue
                (p1, u1, _n1), (p2, u2, _n2) = lines
                den = g.cross(u1, u2)
                if abs(den) < 0.05:
                    raise _Bad(f"{what}的两条基准是平行的，定不了位置")
                t = g.cross(g.sub(p2, p1), u2) / den
                c = g.add(p1, g.mul(u1, t))
                hg = HoleGeom(hid, h.shape or "round", c)
                if hg.shape == "rect":
                    hg.w, hg.h = _need(h.w, f"{what}的宽"), _need(h.h, f"{what}的高")
                    reach = max(hg.w, hg.h) / 2.0
                    corners = [(c[0] + sx * hg.w / 2, c[1] + sy * hg.h / 2) for sx in (-1, 1) for sy in (-1, 1)]
                    if not all(g.inside(p, poly) for p in corners):
                        raise _Bad(f"{what}伸到玻璃外面了")
                else:
                    on_b = key.upper() == "B" and h.dia_b.v is not None
                    dia = h.dia_b if on_b else h.dia
                    hg.dia = _need(dia, f"{what}的孔径")
                    if hg.shape == "countersunk" and on_b:
                        # 合片的喇叭孔沉头只开在 A 片（室外那一片）；B 片是直孔，孔径另给
                        # （2026-12-12 照中融模板「开喇叭孔沉头（大小孔）」与中山项目人工图：B 片只画 φ42 一个圆）
                        hg.shape = "round"
                    if hg.shape == "countersunk":
                        hg.dia_big = _need(h.dia_big, f"{what}沉头大口的直径")
                        if hg.dia_big <= hg.dia:
                            raise _Bad(f"{what}沉头大口的直径要比孔径大")
                    reach = max(hg.dia, hg.dia_big) / 2.0
                    if not all(g.inside(g.polar(c, reach, a), poly) for a in (0, 90, 180, 270)):
                        raise _Bad(f"{what}伸到玻璃外面了")
                for r in h.at:
                    foot = _foot(c, r, pane, rect, centers)
                    hg.refs.append(RefGeom(foot, c, float(r.dist.v), str(r.to)))
                centers[hid] = c
                pane.holes.append(hg)
            except _Bad as bad:
                out.problems.append(str(bad))
        if not left_over or len(left_over) == len(todo):
            for k, _h in left_over:
                out.problems.append(f"第 {k} 个孔对着定位的那个孔找不到")
            break
        todo = left_over


def _resolve_frit(spec: SketchSpec, pane: PaneModel, key: str, out: Model) -> None:
    f = spec.frit
    if f is None or (f.panes and f.panes.upper() != key.upper()):
        return
    try:
        lft, rgt = _opt(f.left, "彩釉带的宽"), _opt(f.right, "彩釉带的宽")
        top, bot = _opt(f.top, "彩釉带的宽"), _opt(f.bottom, "彩釉带的宽")
        if lft + rgt + top + bot <= 0:
            raise _Bad("彩釉带的宽未提供")
        x0, y0, x1, y1 = pane.box
        if x0 + lft >= x1 - rgt or y0 + bot >= y1 - top:
            raise _Bad("彩釉带加起来比玻璃还宽")
        pane.frit = [(x0 + lft, y0 + bot), (x1 - rgt, y0 + bot), (x1 - rgt, y1 - top), (x0 + lft, y1 - top)]
        out.needs.append("notes.frit")
    except _Bad as bad:
        out.problems.append(str(bad))


# ---------------------------------------------------------------- 入口

def resolve(spec: SketchSpec, std: Std) -> Model:
    """见文件头。永不抛：解不出来的都在 `problems` 里。"""
    out = Model(kind=spec.kind, spec=spec)
    try:
        keys = [""]
        if spec.pair is not None and spec.pair.kind == "ab":
            keys = ["A", "B"]
        for key in keys:
            pane = _resolve_pane(spec, std, key, out)
            if pane is not None:
                out.panes.append(pane)
        if spec.pair is not None and spec.pair.kind == "big_small" and out.panes:
            p = spec.pair
            out.panes[0].step = {k: float(v.v) for k, v in (("L", p.step_left), ("R", p.step_right),
                                                           ("T", p.step_top), ("B", p.step_bottom))
                                 if v.v is not None and float(v.v) > 0}
            if not out.panes[0].step:
                out.problems.append("大小片缩进多少未提供")
        if spec.outline.kind == "quad" and out.panes and spec.outline.diag.v is not None \
                and spec.outline.diag2.v is not None:
            _d13, d24 = other_diagonal(out.panes[0].verts)
            if abs(d24 - float(spec.outline.diag2.v)) > max(2.0, d24 * 0.002):
                out.notes.append(f"按四条边与一条对角线算出来的另一条对角线是 {fmt_num(round(d24, 1))}，"
                                 f"图上写的是 {fmt_num(spec.outline.diag2.v)}")
        if spec.kind == "arc_straight" and out.panes:
            from bll.dwg.draw import bent

            out.bend = bent.solve(spec.bend)
            out.notes += list(out.bend.notes)
        wants = spec.views.finished
        has_wj = any(m.waterjet for p in out.panes for m in p.mods)
        out.finished_view = bool(wants) if wants is not None else (has_wj and spec.outline.kind != "rect")
        if out.finished_view:
            out.needs.append("notes.finished")
    except Exception:  # noqa: BLE001 - 引擎自己的错不该拦住界面：照实说画不了，细节进日志
        import logging

        logging.getLogger(__name__).exception("resolve 出错")
        out.problems.append("这张图的参数解不成图形")
    # 去重、保序
    out.problems = list(dict.fromkeys(out.problems))
    out.notes = list(dict.fromkeys(out.notes))
    out.needs = list(dict.fromkeys(out.needs))
    return out

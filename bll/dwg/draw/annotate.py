"""自动标注：一片玻璃该标哪几条尺寸、每条摆在哪（2026-12-02，手画图转绘）。确定性，同一份参数两次排出来一模一样。

规则（照模板归纳，旋钮在绘图标准的 `dim` / `leader` / `arc` 段）
------------------------------------------------------------
1. **一道一道往外排**：外接框的上下左右各有若干道，第一道离轮廓 `first_offset`，往外每道加 `row_gap`；
   **总尺寸在最外道**，那一侧有细部尺寸时离轮廓不小于 `overall_min_offset`。
2. **边上的链**：一条边上有开口 / 五金，就沿这条边排一条首尾相接的链（端点、每个口的两头）——加起来正好是这条边长；
   角上的开口往两条邻边各贡献一个站点。圆角不进链（尺寸量到理论角点，圆角另引 R）。
3. **孔**：同一排的孔排一条横链（左边 → 各孔心 → 右边），挂在离这一排近的那一侧；同一列的排一条竖链。
   高差在 `hole_row_tol`（缺省 30）以内的算同一排（左右差同理算同一列）：拆成两排各标「边→孔→边」，孔距就没标出来
   （2026-12-13 照中融的出图 skill：「两个 1368 而缺孔距 1250」是真出过的错）；左右差也在这个数以内的两个孔是一列、不并进一排。
   `hole_spacing: inside` 时孔与孔之间的那几段画在片内、贴着这一排孔，孔到边的两段照旧在片外。
   每种孔径只引一个 φ。
4. **异形**：每条直边一条对齐标注；弧边标弧长再引 R；四边形另标两条对角线（`diagonals`）——尺寸线往右偏
   `first_offset`、两头各一条界线拉回角点（2026-12-12 照中融的模板与人工拆的图改：原先尺寸线压在对角线上），外接框的
   总宽总高照样标（原先四边形不标，人工图与模板都标）；孔对斜边的垂距照基准原样标（垂足 → 孔心），尺寸线往片内让一道；
   离同一条边一样远的几个孔另标孔与孔之间的距离（中融模板「开喇叭孔沉头」）。
5. 一条链里最短的那一段装不下字，整条链降一档字高，最小到 `h_min`。

这里只排，不画：交回 `Dim`（坐标是这一片自己的局部坐标），由 `emit` 写成真的标注实体。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from bll.dwg.draw import geometry as g
from bll.dwg.draw.geometry import Pt, Seg
from bll.dwg.draw.resolve import PaneModel
from bll.dwg.draw.standard import Std

#: 数字的宽大约是字高的几倍（估宽用：各台机器装的字体不一样，照字体量出来的结果就不一样）
DIGIT_W = 0.75
#: φ / R 引线从圆周（弧上那一点）往外走多长才拐成落线：字高的几倍（`emit` 画引线用的是同一个数）
LEADER_REACH = 2.2


@dataclass
class Dim:
    """一条标注。`kind`：lin 线性（`angle` 0 横量 / 90 竖量）/ aligned 对齐 / radius / diameter / arc 弧长。"""

    kind: str
    a: Pt = (0.0, 0.0)
    b: Pt = (0.0, 0.0)
    base: Pt = (0.0, 0.0)          # lin / aligned：尺寸线经过的点
    angle: float = 0.0
    value: float = 0.0             # 真值（写进组码 42）
    h: float = 130.0
    text: str = ""                 # 覆盖字；空 = 显示量出来的数
    seg: Seg | None = None         # arc：被标的那段弧
    lead: float = 60.0             # radius / diameter：引线朝哪个角度出去
    scale: float = 1.0             # 画在放大图里的：图上长度 = 真值 × scale
    on_line: bool = False          # 尺寸线压在被标的线上（对角线）
    overall: bool = False
    flip: bool = False             # 字写到尺寸线的另一侧（挤的时候隔一个翻一个）
    text_at: float = 0.5           # 字写在尺寸线的几分之几处（两条对角线各偏一头，免得在交叉点上叠着）
    decimals: int | None = None    # 显示几位（None = 几位就写几位；算出来的量按输入的位数给，2026-12-10）
    reach: float | None = None     # radius / diameter：引线从圆周出去多长才拐（None = 字高的 `LEADER_REACH` 倍）

    @property
    def measured(self) -> float:
        """写进组码 42 的数：长度是图上的长度（真值 × scale）；角度（`angular`，`value` 是度）按 DXF 的规矩是弧度。"""
        import math

        return math.radians(self.value) if self.kind == "angular" else self.value * self.scale


@dataclass
class Annot:
    dims: list[Dim] = field(default_factory=list)
    margin: dict = field(default_factory=dict)      # 标注往四边各伸出去多远（给排版留空用）


class _Tiers:
    """外接框四边各排到了第几道。"""

    def __init__(self, box, std: Std):
        self.box = box
        self.first = std.n("dim.first_offset")
        self.gap = std.n("dim.row_gap")
        self.count = {"bottom": 0, "top": 0, "left": 0, "right": 0}
        self.reach = {"bottom": 0.0, "top": 0.0, "left": 0.0, "right": 0.0}
        self.seen: set = set()
        self.extra = {"bottom": 0.0, "top": 0.0, "left": 0.0, "right": 0.0}     # 翻到外侧的字多占的那一截

    def take(self, side: str, h: float, at_least: float = 0.0) -> float:
        """要这一侧的下一道，交回尺寸线的坐标（上下两侧是 y，左右两侧是 x）。"""
        off = max(self.first + self.count[side] * self.gap + self.extra[side], at_least)
        self.count[side] += 1
        self.reach[side] = max(self.reach[side], off + h * 1.4)
        x0, y0, x1, y1 = self.box
        return {"bottom": y0 - off, "top": y1 + off, "left": x0 - off, "right": x1 + off}[side]


def _heights(std: Std) -> list[float]:
    top, low = std.n("dim.h_detail"), std.n("dim.h_min")
    steps = [top] + [v for v in (120.0, 100.0, 80.0, 60.0) if low < v < top] + [low]
    return sorted(set(steps), reverse=True)


def _clash(vals, h: float) -> list[bool]:
    """每一段的字会不会压到邻段的字：短的那一段的字往两边伸出去，伸出去的那一截比邻段字旁边空着的还多就是压了。"""
    spill = [max(0.0, (_text_w(v, h) - v) / 2.0) for v in vals]       # 字往每一边伸出去多少
    room = [max(0.0, (v - _text_w(v, h)) / 2.0) for v in vals]        # 字两边各空着多少
    out = [False] * len(vals)
    for i in range(len(vals) - 1):
        if spill[i] > room[i + 1] + 1e-9 or spill[i + 1] > room[i] + 1e-9:
            out[i] = out[i] or spill[i] > 0
            out[i + 1] = out[i + 1] or spill[i + 1] > 0
    return out


def _fit_height(values, std: Std) -> float:
    """这条链用多大的字：字互相压才降——先原样，压了就降一档（再压的由 `_chain` 隔一个翻到尺寸线另一侧）。
    单独一段短的不降：字比那一段宽、伸出界线一点，模板上本来就是这么标的（117 用的也是大字）。"""
    vals = [v for v in values if v > 0]
    steps = _heights(std)
    if not any(_clash(vals, steps[0])):
        return steps[0]
    return steps[min(1, len(steps) - 1)]


def _text_w(value: float, h: float) -> float:
    from bll.dwg.draw.emit import shown_number

    return len(shown_number(value)) * DIGIT_W * h


def _chain(out: list[Dim], side: str, pts: list[Pt], tiers: _Tiers, std: Std, *, inner_at: float | None = None,
           inner_h: float | None = None) -> None:
    """沿一侧排一条链。`pts` 是被标的点（已按这一侧的走向排好）。
    `inner_at` 给了：中间那几段（不挨着两头的）画在片内这个坐标上，两头的两段照旧在片外。"""
    horizontal = side in ("bottom", "top")
    axis = 0 if horizontal else 1
    pairs = [(p, q) for p, q in zip(pts, pts[1:]) if abs(q[axis] - p[axis]) > 0.05]
    if not pairs:
        return
    sig = (axis, tuple(round(p[axis], 2) for p in pts))
    if sig in tiers.seen:           # 同样的一串站点已经排过一条（两排孔的横向位置一样）：不重复标
        return
    tiers.seen.add(sig)
    values = [abs(q[axis] - p[axis]) for p, q in pairs]
    h = _fit_height(values, std)
    line = tiers.take(side, h)
    clash = _clash(values, h) if inner_at is None else [False] * len(values)
    flipped = False
    for k, (p, q) in enumerate(pairs):
        middle = inner_at is not None and 0 < k < len(pairs) - 1
        at = inner_at if middle else line
        mid = (p[axis] + q[axis]) / 2.0
        base = (mid, at) if horizontal else (at, mid)
        flipped = clash[k] and not flipped          # 压着的隔一个翻到另一侧
        out.append(Dim("lin", p, q, base, 0.0 if horizontal else 90.0, values[k],
                       inner_h if middle and inner_h else h, flip=flipped))
    if any(d.flip for d in out[-len(pairs):]):
        tiers.extra[side] += h * 1.2                # 翻到外侧的字多占一截：后面几道跟着往外让
        tiers.reach[side] += h * 1.2


def _side_of_edge(pane: PaneModel, i: int) -> str | None:
    """这条直边贴着外接框的哪一侧（不贴着回 None）。"""
    e = pane.base[i]
    if e.is_arc:
        return None
    x0, y0, x1, y1 = pane.box
    (ax, ay), (bx, by) = e.a, e.b
    if abs(ay - by) < 1e-4:
        if abs(ay - y0) < 1e-4:
            return "bottom"
        if abs(ay - y1) < 1e-4:
            return "top"
    if abs(ax - bx) < 1e-4:
        if abs(ax - x0) < 1e-4:
            return "left"
        if abs(ax - x1) < 1e-4:
            return "right"
    return None


def _edge_stations(pane: PaneModel, i: int, details: bool) -> list[Pt]:
    """第 i 条边上要标的站点（不含两个端点），沿边的先后。"""
    n = len(pane.base)
    e = pane.base[i]
    u = g.unit(g.sub(e.b, e.a))
    length = g.dist(e.a, e.b)
    ts: list[float] = []
    for m in pane.mods:
        if m.where == "edge" and m.index == i:
            ts += [m.t0, m.t1]
        elif m.where == "corner" and m.kind in ("notch", "chamfer", "floor_lock") or \
                (m.where == "corner" and m.kind == "door_clamp" and not details):
            if m.index == i:                       # 这个角是这条边的起点：出边上占的那一截
                ts.append(g.dist(m.b, e.a))
            elif m.index == (i + 1) % n:           # 这个角是这条边的终点：入边上占的那一截
                ts.append(length - g.dist(m.a, e.b))
    ts = sorted({round(t, 4) for t in ts if 0.05 < t < length - 0.05})
    return [g.add(e.a, g.mul(u, t)) for t in ts]


def _ordered(side: str, pts: list[Pt]) -> list[Pt]:
    return sorted(pts, key=lambda p: p[0] if side in ("bottom", "top") else p[1])


def _rows(holes, axis: int, tol: float = 0.5) -> list[list]:
    """按某个坐标把孔分成排：和这一排第一个孔的坐标差不超过 `tol` 的算同一排；另一个坐标也差不到 `tol`
    （上下摞着的两个孔）不并进来——它们是一列，并进一排会排出一段零长的尺寸。"""
    tol = max(0.5, float(tol))
    other = 1 - axis
    rows: list[list] = []
    for h in sorted(holes, key=lambda h: (h.center[axis], h.center[other])):
        for row in rows:
            if (abs(row[0].center[axis] - h.center[axis]) <= tol
                    and all(abs(m.center[other] - h.center[other]) > tol for m in row)):
                row.append(h)
                break
        else:
            rows.append([h])
    return rows


def _away(center: Pt, p: Pt) -> Pt:
    v = g.unit(g.sub(p, center))
    return v if g.norm(v) > 0 else (0.7071, 0.7071)


def plan(pane: PaneModel, std: Std, *, rect: bool, details: bool = True, holes: bool = True,
         overall: bool | str = True, spans=(), outline_dec: int | None = None, notch_only: bool = False) -> Annot:
    """一片的全部标注。`details`：五金另画放大图（门夹的尺寸只标在放大图里）。
    `holes=False`：不标孔位与孔径（成品图：孔在主视图里标过了）。
    `overall=False`：不标外接框的总宽总高。`overall="h"`：只标总高（圆弧玻璃的展开图：总宽是程序加出来的，不标）。
    四边形照样标（2026-12-12 照中融人工拆的图改：原先按「边长加对角线已经定死了」不标，模板与人工图都标）。
    `spans`：顶上另排一道链 [(从哪儿, 到哪儿, 覆盖字)]——圆弧玻璃展开图上「直段 | 弧长 N | 直段」那一道。
    `outline_dec`：外形那几个数写成几位——异形每条边的长、四边形第二条对角线都是照顶点算出来的，
    按输入的位数显示（图上写几位就几位，2026-12-10）。"""
    out = Annot()
    dims = out.dims
    if notch_only:
        _notch_legs_only(pane, std, dims)
        return out
    box = pane.box
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    tiers = _Tiers(box, std)
    n = len(pane.base)
    h_all = std.n("dim.h_overall")
    inside = std.s("dim.hole_spacing") == "inside"
    own = [h for h in pane.holes if h.own]
    lead_holes = own if holes else []

    # ---- 1. 孔：两条基准都横平竖直的排链；对斜边定位的照基准原样标（垂足 → 孔心）
    def _square(h) -> bool:
        return all(abs(r.a[0] - r.b[0]) < 1e-6 or abs(r.a[1] - r.b[1]) < 1e-6 for r in h.refs)

    chained = [h for h in own if holes and (rect or _square(h))]
    row_tol = std.n("dim.hole_row_tol")
    for row in _rows(chained, 1, row_tol):
        y = sum(h.center[1] for h in row) / len(row)
        side = "bottom" if (y - y0) <= (y1 - y) else "top"
        edge_y = y0 if side == "bottom" else y1
        pts = [(x0, edge_y)] + _ordered(side, [h.center for h in row]) + [(x1, edge_y)]
        inner = (y + (1 if side == "bottom" else -1) * std.n("dim.first_offset")) if inside else None
        _chain(dims, side, pts, tiers, std, inner_at=inner)
    for col in _rows(chained, 0, row_tol):
        x = sum(h.center[0] for h in col) / len(col)
        side = "left" if (x - x0) <= (x1 - x) else "right"
        edge_x = x0 if side == "left" else x1
        pts = [(edge_x, y0)] + _ordered(side, [h.center for h in col]) + [(edge_x, y1)]
        inner = (x + (1 if side == "left" else -1) * std.n("dim.first_offset")) if inside else None
        _chain(dims, side, pts, tiers, std, inner_at=inner)
    # 对斜边定位的孔：每条基准一条对齐标注，尺寸线朝片子中间那一侧让开一道；字比边长小一档
    # （2026-12-12 照中融模板「开喇叭孔沉头」与中山项目人工图：孔位尺寸都写在片内，字 100、边长 130）
    steps = _heights(std)
    hole_h = steps[min(2, len(steps) - 1)]
    rows: dict = {}
    for h in own:
        if not holes or h in chained:
            continue
        for r in h.refs:
            d = g.dist(r.a, r.b)
            if d < 0.05:
                continue
            side = g.left(g.unit(g.sub(r.b, r.a)))
            if g.dot(g.sub((cx, cy), g.mul(g.add(r.a, r.b), 0.5)), side) < 0:
                side = g.mul(side, -1.0)
            base = g.add(r.b, g.mul(side, std.n("dim.first_offset")))
            dims.append(Dim("aligned", r.a, r.b, base, value=d, h=hole_h))
            if not str(r.to).upper().startswith("HOLE:"):
                rows.setdefault((str(r.to).strip().upper(), round(d, 1)), []).append((h, r))
    # 离同一条边一样远的几个孔是一排：孔与孔之间各标一段（人工图上的「1777」「1798」）。只排沿着上下边的
    # （差不多横着的边）：人工图上靠左右边的一列孔不标孔距（中山 9P-BL02 左边两个孔都离边 100，没有标 728）。
    # 孔到边空得下两行字就标在孔和边之间，空不下就往片子里面让一道
    for (_to, dist), members in sorted(rows.items()):
        if len(members) < 2:
            continue
        toward = g.unit(g.sub(members[0][1].a, members[0][1].b))     # 孔心指向那条边
        along = g.left(toward)
        if abs(along[1]) > 0.5:                                      # 边斜过 30°：不是上下边
            continue
        members.sort(key=lambda m: g.dot(m[0].center, along))
        room = dist - max(max(m[0].dia, m[0].dia_big) for m in members) / 2.0
        shift = g.mul(toward, room * 0.35) if room >= 2.2 * hole_h else g.mul(toward, -std.n("dim.first_offset"))
        level = abs(along[1]) < 0.0175                                # 边差不多横平竖直：照横 / 竖量
        upright = abs(along[0]) < 0.0175
        for (ha, _ra), (hb, _rb) in zip(members, members[1:]):
            a, b = ha.center, hb.center
            base = g.add(g.mul(g.add(a, b), 0.5), shift)
            if level:
                dims.append(Dim("lin", a, b, base, 0.0, abs(b[0] - a[0]), hole_h))
            elif upright:
                dims.append(Dim("lin", a, b, base, 90.0, abs(b[1] - a[1]), hole_h))
            else:
                dims.append(Dim("aligned", a, b, base, value=g.dist(a, b), h=hole_h))

    # ---- 2. 边上的链 / 异形每条边
    notch_legs = {k for m in pane.mods if m.kind == "vnotch" for k in ((m.index - 1) % n, m.index)}
    for i in range(n):
        e = pane.base[i]
        side = _side_of_edge(pane, i)
        stations = [] if e.is_arc else _edge_stations(pane, i, details)
        if e.is_arc:
            # 弧长标在片外：往里凹的弧（圆心在片外）尺寸弧要往圆心那边让，不然落进片子里压着对角线
            # （2026-12-13 照中融出图 skill 带的异形模板：766 / 1095 都在片外）
            mid = e.mid()
            chord_mid = ((e.a[0] + e.b[0]) / 2.0, (e.a[1] + e.b[1]) / 2.0)
            inward = g.dot(g.sub(mid, chord_mid), g.sub((cx, cy), chord_mid)) > 0
            dims.append(Dim("arc", e.a, e.b, value=e.length(), h=std.n("dim.h_detail"), seg=e, flip=inward))
            # R 不引在弧正中（弧长的字在那儿，模板 R8661 / R5494 也都不在正中）：从靠一头的八成处试起，
            # 挑第一个 R 字横着写出去不跨过弧两头与外接框那几条界线的地方
            at, lead, reach = _radius_spot(e, (cx, cy), box, std)
            dims.append(Dim("radius", e.center, at, value=e.r, h=std.n("dim.h_detail"), lead=lead, reach=reach))
            # 弧长那一道朝着哪一侧，那一侧就算排了一道：外接框的总尺寸排到它外面（不然 766 与总宽 984 叠着）
            out_dir = g.unit(g.sub(chord_mid, (cx, cy)))
            facing, lean = max(((s, g.dot(out_dir, v)) for s, v in (("bottom", (0.0, -1.0)), ("top", (0.0, 1.0)),
                                                                      ("left", (-1.0, 0.0)), ("right", (1.0, 0.0)))),
                               key=lambda t: t[1])
            if lean > 0.7:
                tiers.count[facing] = max(tiers.count[facing], 1)
                tiers.reach[facing] = max(tiers.reach[facing], std.n("arc.offset") + std.n("dim.h_detail") * 1.6)
            continue
        if side is not None:
            if stations or not rect:               # 异形：贴着外接框的直边也各标一条
                _chain(dims, side, _ordered(side, [e.a] + stations + [e.b]), tiers, std)
            continue
        # 斜边：对齐标注，尺寸线在片外
        u = g.unit(g.sub(e.b, e.a))
        outward = g.mul(g.left(u), -1.0)
        pts = [e.a] + stations + [e.b]
        values = [g.dist(p, q) for p, q in zip(pts, pts[1:])]
        h = _fit_height(values, std)
        off = std.n("dim.first_offset")
        if i in notch_legs:
            # 顶点缺口的两条边：尺寸线让到玻璃那一侧（人工图 NC612 的 120、150 都标在片里，口里那点地方放不下两条）
            outward = g.mul(outward, -1.0)
        for p, q in zip(pts, pts[1:]):
            mid = ((p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0)
            dims.append(Dim("aligned", p, q, g.add(mid, g.mul(outward, off)), value=g.dist(p, q), h=h,
                            decimals=outline_dec))
        if i in notch_legs:                        # 标在片里的：不占外面哪一道
            continue
        sides = (("bottom", (0.0, -1.0)), ("top", (0.0, 1.0)), ("left", (-1.0, 0.0)), ("right", (1.0, 0.0)))
        for sname, vec in sides:
            reach = max(g.dot(g.sub(g.add(p, g.mul(outward, off + h * 1.6)), (cx, cy)), vec) for p in (e.a, e.b))
            edge_reach = {"bottom": cy - y0, "top": y1 - cy, "left": cx - x0, "right": x1 - cx}[sname]
            tiers.reach[sname] = max(tiers.reach[sname], reach - edge_reach)
        # 斜边的标注朝着哪一侧，那一侧就算已经排了一道：外接框的总尺寸要排到它外面，不然两条叠在一起
        # （2026-12-12 照中融人工拆的图：右边那条几乎竖着的斜边 1778 在里、总高 1777 在外）
        facing, lean = max(((s, g.dot(outward, v)) for s, v in sides), key=lambda t: t[1])
        if lean > 0.7:
            tiers.count[facing] = max(tiers.count[facing], 1)
            # 字写在尺寸线的哪一侧，跟这一侧横平竖直的标注一样（总尺寸就在它外面一道）：差不多竖着的右边往上歪一点点，
            # 照字正着读的规矩字会翻到线外面，正好撞上外面那道总高的字（2026-12-13 排版检查查出来的 NC302 两个 1785）
            want_up = (0.0, 1.0) if facing in ("bottom", "top") else (-1.0, 0.0)
            for d in dims[-(len(pts) - 1):]:
                if g.dot(_reading_up(d.a, d.b), want_up) < 0:
                    d.flip = True

    # ---- 3. 开口的深、圆角与弧形口的 R
    small = _heights(std)[min(1, len(_heights(std)) - 1)]
    for m in pane.mods:
        if m.where == "edge" and m.kind in ("notch", "arc_notch") and m.frame is not None:
            # 深：量在口的起点那一侧（R 的引线朝另一侧出去，两样不打架）
            d = m.params.get("d", 0.0)
            w = m.t1 - m.t0
            at = w / 2.0 if m.kind == "arc_notch" else 0.0
            p0, p1 = m.frame.pt(at, 0.0), m.frame.pt(at, d)
            hh = _fit_height([d], std)
            base = m.frame.pt(-std.n("dim.first_offset") * 0.45, d / 2.0)
            if abs(m.frame.v[0]) > 1e-6 and abs(m.frame.v[1]) > 1e-6:
                dims.append(Dim("aligned", p0, p1, base, value=d, h=hh))
            else:
                dims.append(Dim("lin", p0, p1, base, 90.0 if abs(m.frame.v[1]) > abs(m.frame.v[0]) else 0.0, d, hh))
            # 口浅、字长：字居中会从口里伸出片外、压到边上那一道链的字（2026-12-13 排版检查查出 110 压着 320）——往片里挪
            need = (_text_w(d, hh) / 2.0 + hh * 0.3) / d if d > 1e-6 else 0.5
            if need > 0.5:
                dims[-1].text_at = need
        if not (m.kind in ("fillet", "notch", "arc_notch", "floor_lock") or (m.kind == "door_clamp" and not details)):
            continue
        seen_r: set = set()
        for s in (x for x in m.path if x.is_arc):
            key = round(s.r, 3)
            if key in seen_r and m.kind != "fillet":
                continue
            seen_r.add(key)
            mid = s.mid()
            if m.kind == "fillet":
                way = _away((cx, cy), mid)                 # 外角的圆角：朝片外斜着引出去
            elif m.where == "edge" and m.frame is not None:
                way = g.unit(g.add(g.mul(m.frame.u, 0.5), g.mul(m.frame.v, 0.866)))   # 边上的口：朝片内、偏向口的终点一侧
            else:
                way = g.unit(g.sub((cx, cy), mid))         # 角上的口：朝片内
            dims.append(Dim("radius", s.center, mid, value=s.r, h=small, lead=g.angle_deg(way)))

    # ---- 4. 孔径：每种只引一个——挑一个孔、一个角度，引线尽量不压别的尺寸线
    groups: dict = {}
    for h in lead_holes:
        if h.shape != "rect":
            groups.setdefault((round(h.dia, 3), round(h.dia_big, 3)), []).append(h)
    for (_dia, _big), same in groups.items():
        first = same[0]
        text = ""                                     # 喇叭孔沉头只写大口（小孔写在剖面示意里，同中融模板）
        hh = std.n("dim.h_detail")
        r = max(first.dia, first.dia_big) / 2.0
        label_w = (len(text) if text else 4) * DIGIT_W * hh
        busy = _dim_segments(dims)
        taken = _leader_tips(dims, std)             # 已经引出去的半径 / 直径的字落在哪儿
        words = [bx for bx in (_text_box(x, std) for x in dims) if bx is not None]   # 已经排好的数
        best = None
        for h in same:
            toward = g.unit(g.sub((cx, cy), h.center))
            order = [60.0, 120.0, 300.0, 240.0]
            if toward[0] < 0:
                order = [120.0, 60.0, 240.0, 300.0]
            if toward[1] < 0:
                order = [360.0 - a for a in order]
            for rank, lead in enumerate(order):
                e = g.polar((0.0, 0.0), 1.0, lead)
                tail = g.sub(h.center, g.mul(e, r + std.n("leader.out")))
                elbow = g.add(h.center, g.mul(e, r + LEADER_REACH * hh))
                sign = 1.0 if e[0] >= 0 else -1.0
                tip = (elbow[0] + sign * (std.n("leader.landing") + label_w), elbow[1] + hh * 0.6)
                hits = sum(1 for a, b in busy if _crosses(tail, elbow, a, b) or _crosses(elbow, tip, a, b))
                # 字落在另一条引线的字旁边（三个字高以内）：算压着——两条引线的字叠在一起谁也看不清
                hits += sum(2 for q in taken if g.dist(q, tip) < 3.0 * hh + label_w)
                # 字压着已经排好的数（边长、孔距）：也算压着（2026-12-13 排版检查查出 φ38 压在左边那条 900 上）
                lx0 = elbow[0] + sign * std.n("leader.landing")
                label = (min(lx0, lx0 + sign * label_w), elbow[1], max(lx0, lx0 + sign * label_w), elbow[1] + hh * 1.2)
                hits += sum(2 for q in words if _overlap(label, q) > 0.0)
                outside = 0 if (x0 <= elbow[0] <= x1 and y0 <= elbow[1] <= y1) else 1
                score = (hits, outside, rank)
                if best is None or score < best[0]:
                    best = (score, h, lead)
        _score, h, lead = best
        dims.append(Dim("diameter", h.center, g.polar(h.center, r, lead), value=max(h.dia, h.dia_big), h=hh,
                        lead=lead, text=text))
    for h in lead_holes:
        if h.shape != "rect":
            continue
        # 方孔：孔自己的宽高标在孔边上
        c = h.center
        hh = _fit_height([h.w, h.h], std)
        off = std.n("dim.tick") * 4.0
        dims.append(Dim("lin", (c[0] - h.w / 2, c[1] + h.h / 2), (c[0] + h.w / 2, c[1] + h.h / 2),
                        (c[0], c[1] + h.h / 2 + off), 0.0, h.w, hh))
        dims.append(Dim("lin", (c[0] + h.w / 2, c[1] - h.h / 2), (c[0] + h.w / 2, c[1] + h.h / 2),
                        (c[0] + h.w / 2 + off, c[1]), 90.0, h.h, hh))

    # ---- 5. 彩釉带、大小片的缩进
    if pane.frit:
        (fx0, fy0), (fx1, _a), (_b, fy1), _c = pane.frit
        _chain(dims, "top", [(x0, y1), (fx0, y1), (fx1, y1), (x1, y1)], tiers, std)
        _chain(dims, "right", [(x1, y0), (x1, fy0), (x1, fy1), (x1, y1)], tiers, std)
    for key, v in sorted(pane.step.items()):
        if key in ("L", "R"):
            xa, xb = (x0, x0 + v) if key == "L" else (x1 - v, x1)
            _chain(dims, "top", [(xa, y1), (xb, y1)], tiers, std)
        else:
            ya, yb = (y0, y0 + v) if key == "B" else (y1 - v, y1)
            _chain(dims, "right", [(x1, ya), (x1, yb)], tiers, std)

    if spans:
        pts = [(x0 + spans[0][0], y1)] + [(x0 + b, y1) for _a, b, _t in spans]
        before = len(dims)
        _chain(dims, "top", pts, tiers, std)
        for d, (_a, _b, text) in zip(dims[before:], spans):
            d.text = text or ""

    # ---- 6. 对角线（四边形）与总尺寸
    quad = _quad_corners(pane) if not rect else None
    if quad and std.get("dim.diagonals", True) and not _all_square(pane):
        reach = std.n("dim.first_offset")
        edges = []
        for s in pane.base:
            edges += [(s.a, s.mid()), (s.mid(), s.b)] if s.is_arc else [(s.a, s.b)]
        diags = []
        for k, (a, b) in enumerate(((quad[0], quad[2]), (quad[1], quad[3]))):
            # 第一条（左下→右上）照给的数画；第二条是照另外几条边算出来的，按输入的位数显示（2026-12-10）
            d = Dim("aligned", a, b, g.add(a, g.mul(_right_normal(a, b), reach)), value=g.dist(a, b),
                    h=std.n("dim.h_detail"), text_at=0.38, decimals=None if k == 0 else outline_dec)
            d.text_at = _clear_spot(d, dims, std, edges)
            dims.append(d)
            diags.append(d)
        # 第二条排完再给第一条挑一次：第一条挑的时候还看不见第二条的线
        for d in diags[:1]:
            d.text_at = _clear_spot(d, [x for x in dims if x is not d], std, edges)
    lim = std.n("dim.overall_min_offset")
    w_side = "top" if std.s("dim.overall_w") == "top" else "bottom"
    h_side = "right" if std.s("dim.overall_h") == "right" else "left"
    if not rect:
        h_side = _upright_side(pane, h_side)
    if not overall:
        out.margin = dict(tiers.reach)
        return out
    if overall != "h" and not _has_dim_of(dims, x1 - x0, 0.0):   # 已经有一条量的正是总宽（异形贴着框的那条边）就不再标
        yy = tiers.take(w_side, h_all, lim if tiers.count[w_side] else 0.0)
        edge_y = y0 if w_side == "bottom" else y1
        dims.append(Dim("lin", (x0, edge_y), (x1, edge_y), (cx, yy), 0.0, x1 - x0, h_all, overall=True))
    if not _has_dim_of(dims, y1 - y0, 90.0):
        xx = tiers.take(h_side, h_all, lim if tiers.count[h_side] else 0.0)
        edge_x = x0 if h_side == "left" else x1
        dims.append(Dim("lin", (edge_x, y0), (edge_x, y1), (xx, cy), 90.0, y1 - y0, h_all, overall=True))

    out.margin = dict(tiers.reach)
    return out


#: 对角线的字写在尺寸线几分之几处：先试的在前（0.38 照中融人工图），压着别的字就往后换
_DIAGONAL_SPOTS = (0.38, 0.62, 0.5, 0.3, 0.7, 0.24, 0.76)


def _text_box(d: Dim, std: Std, text_at: float | None = None) -> tuple | None:
    """一条线性 / 对齐标注的数大致占哪一块（横平竖直的外接框），照 `emit.add_dim` 摆字的算法估。别的种类回 None。"""
    if d.kind not in ("lin", "aligned"):
        return None
    a, b = d.a, d.b
    if d.kind == "lin":
        ang = float(d.angle)
    else:
        ang = g.angle_deg(g.unit(g.sub(b, a)))
        if 90.0 + 1e-6 < ang <= 270.0 + 1e-6:
            a, b = b, a
            ang = g.angle_deg(g.unit(g.sub(b, a)))
    way = g.polar((0.0, 0.0), 1.0, ang)
    up = g.left(way)
    base = a if d.on_line else d.base
    pa = g.add(base, g.mul(way, g.dot(g.sub(a, base), way)))
    pb = g.add(base, g.mul(way, g.dot(g.sub(b, base), way)))
    t = d.text_at if text_at is None else text_at
    rise = std.n("dim.text_gap") + d.h / 2.0
    at = g.add(g.add(pa, g.mul(g.sub(pb, pa), t)), g.mul(up, -rise if d.flip else rise))
    from bll.dwg.draw.emit import shown_number

    w = len(d.text or shown_number(d.value)) * DIGIT_W * d.h
    c, sn = abs(way[0]), abs(way[1])
    hx, hy = c * w / 2.0 + sn * d.h / 2.0, sn * w / 2.0 + c * d.h / 2.0
    return at[0] - hx, at[1] - hy, at[0] + hx, at[1] + hy


#: R 引线挂在弧上的哪儿（弧上从起点走过几成）：先试的在前
_RADIUS_SPOTS = (0.8, 0.2, 0.7, 0.3, 0.62, 0.38, 0.55, 0.45)


#: R 引线比「背着片子中心」再偏几度（字横着往引线那一边写，偏一偏字就能回到弧的上方 / 下方）
_RADIUS_TILTS = (0.0, -15.0, 15.0, -30.0, 30.0)


def _radius_spot(e: Seg, center: Pt, box: tuple, std: Std) -> tuple[Pt, float, float]:
    """弧边的 R 引在弧上哪一点、引线朝哪（度）：照 `emit._leader` 的画法估 R 字的位置（引线出去、落线、字横着写），
    挑第一个字的范围不跨过弧两头、外接框两边那几条界线的（2026-12-13 排版检查查出 R5494 压在界线上）。都跨就用第一个。
    引线往下走的（字在落线上面、朝着弧）拉长到字落在弧长那道尺寸弧外面（不然字压在那道弧上）；交回 (点, 引线角度, 引线长)。"""
    from bll.dwg.draw.emit import shown_number

    h = std.n("dim.h_detail")
    width = len(f"{std.s('leader.radius_prefix')}{shown_number(e.r)}") * DIGIT_W * h
    out = (std.n("leader.landing") + std.n("dim.text_gap"))
    x0, y0, x1, y1 = box
    ends = (e.a, e.b)
    a0 = g.angle_deg(g.sub(e.a, e.center))
    # 弧长的字大致在哪：弧正中、往片外让一道（引线不许从它中间穿过去）
    mid = e.mid()
    outward = g.unit(g.sub(mid, center))
    arc_text = g.add(mid, g.mul(outward, std.n("arc.offset") + std.n("dim.text_gap") + h / 2.0))
    half = len(shown_number(e.length())) * DIGIT_W * h / 2.0
    from bll.dwg.draw.layout_check import seg_hits_quad

    arc_box = [(arc_text[0] - half, arc_text[1] - h * 0.6), (arc_text[0] + half, arc_text[1] - h * 0.6),
               (arc_text[0] + half, arc_text[1] + h * 0.6), (arc_text[0] - half, arc_text[1] + h * 0.6)]
    if abs(outward[0]) > abs(outward[1]):          # 弧朝左右：字是竖着写的，框也竖过来
        arc_box = [(arc_text[0] - h * 0.6, arc_text[1] - half), (arc_text[0] + h * 0.6, arc_text[1] - half),
                   (arc_text[0] + h * 0.6, arc_text[1] + half), (arc_text[0] - h * 0.6, arc_text[1] + half)]
    first = None
    for tilt in _RADIUS_TILTS:
        for t in _RADIUS_SPOTS:
            at = g.polar(e.center, e.r, a0 + e.sweep() * t if e.ccw else a0 - e.sweep() * t)
            lead = g.angle_deg(_away(center, at)) + tilt
            way = g.polar((0.0, 0.0), 1.0, lead)
            reach = LEADER_REACH * h
            gap = std.n("dim.text_gap")
            if way[1] < -0.3:          # 往下：字在落线上面，要落在弧长那道尺寸弧下面
                reach = max(reach, (std.n("arc.offset") + gap * 2.0 + h * 1.3) / -way[1])
            elif way[1] > 0.3:         # 往上：弧长的字写在尺寸弧外面（弧正中最高），R 的字要在它上面
                rise = e.mid()[1] - at[1]
                reach = max(reach, (rise + std.n("arc.offset") + gap * 2.0 + h * 1.3) / way[1])
            elbow = g.add(at, g.mul(way, reach))
            if seg_hits_quad(at, elbow, arc_box):
                continue
            sign = 1.0 if way[0] >= 0 else -1.0
            start = elbow[0] + sign * out
            lo, hi = sorted((start, start + sign * width))
            first = first or (at, lead, reach)
            if abs(way[1]) >= abs(way[0]):          # 朝上下出去：字横着跨的是竖着的界线
                walls = [p[0] for p in ends] + [x0, x1]
                if not any(lo - h * 0.2 < xw < hi + h * 0.2 for xw in walls):
                    return at, lead, reach
            else:                                    # 朝左右出去：字在落线上方，跨不过竖线，只要不压着横着的界线
                ylo, yhi = elbow[1], elbow[1] + h * 1.2
                walls = [p[1] for p in ends] + [y0, y1]
                if not any(ylo - h * 0.2 < yw < yhi + h * 0.2 for yw in walls):
                    return at, lead, reach
    return first


def _reading_up(a: Pt, b: Pt) -> Pt:
    """一条对齐标注的字往哪边「上」（同 `_text_box` / `emit.add_dim`：字正着读，线的方向在 (90°, 270°] 里就倒过来）。"""
    ang = g.angle_deg(g.unit(g.sub(b, a)))
    if 90.0 + 1e-6 < ang <= 270.0 + 1e-6:
        ang = g.angle_deg(g.unit(g.sub(a, b)))
    return g.left(g.polar((0.0, 0.0), 1.0, ang))


def _overlap(p: tuple, q: tuple) -> float:
    w = min(p[2], q[2]) - max(p[0], q[0])
    h = min(p[3], q[3]) - max(p[1], q[1])
    return w * h if w > 0 and h > 0 else 0.0


def _clear_spot(d: Dim, dims: list, std: Std, edges=()) -> float:
    """对角线的数写在尺寸线几分之几处：挑一个不压着别的数（与半径 / 直径的引线字）的地方
    （2026-12-12 中山项目：对角线 2178 的字原先正好压在孔距 1798 的字上）；字不压别的数之外，再挑穿过它的线
    （别的标注的线、玻璃的边 `edges`）最少的（2026-12-13 排版检查查出另一条对角线的尺寸线穿过 2178）。
    都压着就挑压得最少的。"""
    from bll.dwg.draw.layout_check import seg_hits_quad

    lines = [s for x in dims for s in dim_lines(x, std)] + list(edges)
    pad = d.h * 0.2
    taken = [bx for bx in (_text_box(x, std) for x in dims) if bx is not None]
    for tip in _leader_tips(dims, std):
        half = 2.0 * DIGIT_W * d.h
        taken.append((tip[0] - half, tip[1] - d.h, tip[0] + half, tip[1] + d.h * 0.2))
    best = None
    for rank, t in enumerate(_DIAGONAL_SPOTS):
        bx = _text_box(d, std, t)
        if bx is None:
            return d.text_at
        bx = (bx[0] - pad, bx[1] - pad, bx[2] + pad, bx[3] + pad)
        hit = sum(_overlap(bx, q) for q in taken)
        quad = _text_quad(d, std, t)
        crossed = sum(1 for p, q in lines if quad is not None and seg_hits_quad(p, q, quad))
        if best is None or (hit, crossed, rank) < best[0]:
            best = ((hit, crossed, rank), t)
        if hit <= 0.0 and crossed == 0:
            break
    return best[1]


def _text_quad(d: Dim, std: Std, text_at: float) -> list | None:
    """一条对齐 / 线性标注的数占的那一块（斜的就是斜的四边形，比字收一点）。"""
    if d.kind not in ("lin", "aligned"):
        return None
    a, b = d.a, d.b
    if d.kind == "lin":
        ang = float(d.angle)
    else:
        ang = g.angle_deg(g.unit(g.sub(b, a)))
        if 90.0 + 1e-6 < ang <= 270.0 + 1e-6:
            a, b = b, a
            ang = g.angle_deg(g.unit(g.sub(b, a)))
    way = g.polar((0.0, 0.0), 1.0, ang)
    up = g.left(way)
    base = a if d.on_line else d.base
    pa = g.add(base, g.mul(way, g.dot(g.sub(a, base), way)))
    pb = g.add(base, g.mul(way, g.dot(g.sub(b, base), way)))
    rise = std.n("dim.text_gap") + d.h / 2.0
    at = g.add(g.add(pa, g.mul(g.sub(pb, pa), text_at)), g.mul(up, -rise if d.flip else rise))
    from bll.dwg.draw.emit import shown_number

    half_w = len(d.text or shown_number(d.value)) * DIGIT_W * d.h / 2.0 * 0.9
    half_h = d.h / 2.0 * 0.8
    return [g.add(g.add(at, g.mul(way, sx * half_w)), g.mul(up, sy * half_h))
            for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def _upright_side(pane: PaneModel, default: str) -> str:
    """异形的总高标在哪一侧：挨着外接框左右两边的那两条侧边，哪一条更「竖」（横着歪出去的比例更小）就标在哪一侧，
    差不多一样时照标准。2026-12-12 照中融人工拆的图：NC301 右边那条几乎竖着、总高标在右；NC306、NC612、
    中山 7P-BL02 左边那条竖、总高标在左；中山 9P-BL02 两边都歪（181 / 185），左边略竖，人工图也标在左。"""
    x0, y0, x1, y1 = pane.box
    tol = max((x1 - x0) * 0.002, 0.5)

    def lean(x_side: float) -> float | None:
        best = None
        for e in pane.base:
            if e.is_arc:
                continue
            (ax, ay), (bx, by) = e.a, e.b
            if min(abs(ax - x_side), abs(bx - x_side)) > tol:
                continue
            dx, dy = abs(bx - ax), abs(by - ay)
            if dy <= dx:
                continue
            ratio = dx / dy
            if best is None or dy > best[0]:
                best = (dy, ratio)
        return None if best is None else best[1]

    left, right = lean(x0), lean(x1)
    if left is None and right is None:
        return default
    if left is None:
        return "right"
    if right is None:
        return "left"
    if abs(left - right) <= 0.001:
        return default
    return "left" if left < right else "right"


def _right_normal(a: Pt, b: Pt) -> Pt:
    """对角线的尺寸线往哪边偏：垂直于对角线、朝右（+x）的那一侧——中融的模板与人工拆的图都这么画
    （2026-12-12 照 docs/中融画图 校准：尺寸线不压在对角线上，两头各一条界线拉回角点）。"""
    nrm = g.left(g.unit(g.sub(b, a)))
    if nrm[0] < -1e-9 or (abs(nrm[0]) <= 1e-9 and nrm[1] < 0):
        nrm = g.mul(nrm, -1.0)
    return nrm


def _notch_legs_only(pane: PaneModel, std: Std, dims: list) -> None:
    """成品图上只标顶点缺口那两条边（中融案例 NC612 人工图：成品图只写 120、150）。"""
    for m in {id(m): m for m in pane.mods if m.kind == "vnotch"}.values():
        legs = [s for s in m.path if not s.is_arc]
        h = _fit_height([g.dist(s.a, s.b) for s in legs], std)
        for s in legs:
            inward = g.left(g.unit(g.sub(s.b, s.a)))         # 标在玻璃那一侧，同主视图
            mid = ((s.a[0] + s.b[0]) / 2.0, (s.a[1] + s.b[1]) / 2.0)
            dims.append(Dim("aligned", s.a, s.b, g.add(mid, g.mul(inward, std.n("dim.first_offset"))),
                            value=g.dist(s.a, s.b), h=h))


def _quad_corners(pane: PaneModel) -> list | None:
    """量对角线的四个角：四边形就是它的四个顶点；一个角上开了顶点缺口的六边形（中融案例 NC612，2026-12-12）
    把缺口换成口的一头——口两头里挨着更平的那条边的一头（人工图上那条对角线量到缺口起点）。别的形状回 None。"""
    n = len(pane.base)
    if n == 4:
        return list(pane.verts)
    cuts = list({id(m): m for m in pane.mods if m.kind == "vnotch"}.values())
    if n != 6 or len(cuts) != 1:
        return None
    i = cuts[0].index
    s, e = (i - 1) % n, (i + 1) % n

    def slope(a: int, b: int) -> float:
        pa, pb = pane.verts[a], pane.verts[b]
        return abs(pb[1] - pa[1]) / max(g.dist(pa, pb), 1e-9)

    keep_s = slope((s - 1) % n, s) <= slope(e, (e + 1) % n)
    drop = {i, e} if keep_s else {i, s}
    return [v for k, v in enumerate(pane.verts) if k not in drop]


def _all_square(pane: PaneModel) -> bool:
    """四条边是不是都横平竖直（这样的四边形量对角线没有用）。"""
    return all((not e.is_arc) and (abs(e.a[0] - e.b[0]) < 1e-6 or abs(e.a[1] - e.b[1]) < 1e-6) for e in pane.base)


def _dim_segments(dims) -> list[tuple[Pt, Pt]]:
    """已经排好的线性标注占着的线段（尺寸线与两条界线），给引线避让用。"""
    out: list[tuple[Pt, Pt]] = []
    for d in dims:
        if d.kind != "lin":
            continue
        if d.angle == 0.0:
            y = d.base[1]
            out += [((d.a[0], y), (d.b[0], y)), (d.a, (d.a[0], y)), (d.b, (d.b[0], y))]
        else:
            x = d.base[0]
            out += [((x, d.a[1]), (x, d.b[1])), (d.a, (x, d.a[1])), (d.b, (x, d.b[1]))]
    return out


def dim_lines(d: Dim, std: Std) -> list[tuple[Pt, Pt]]:
    """一条标注大致画了哪几条线（这一片的局部坐标）：线性 / 对齐的界线与尺寸线、半径引线。排版时「标」躲开它们用。"""
    if d.kind in ("lin", "aligned"):
        if d.on_line:
            return [(d.a, d.b)]
        if d.kind == "lin":
            way = g.polar((0.0, 0.0), 1.0, float(d.angle))
        else:
            way = g.unit(g.sub(d.b, d.a))
        pa = g.add(d.base, g.mul(way, g.dot(g.sub(d.a, d.base), way)))
        pb = g.add(d.base, g.mul(way, g.dot(g.sub(d.b, d.base), way)))
        return [(d.a, pa), (d.b, pb), (pa, pb)]
    if d.kind == "radius":
        e = g.polar((0.0, 0.0), 1.0, d.lead)
        return [(d.b, g.add(d.b, g.mul(e, d.reach or LEADER_REACH * d.h)))]
    return []


def _leader_tips(dims, std: Std) -> list[Pt]:
    """已经排好的半径 / 直径引线，字大致落在哪一点（引线拐弯处再过去一截）。"""
    out: list[Pt] = []
    for d in dims:
        if d.kind not in ("radius", "diameter"):
            continue
        e = g.polar((0.0, 0.0), 1.0, d.lead)
        start = d.b if d.kind == "radius" else g.add(d.a, g.mul(e, d.value * d.scale / 2.0))
        elbow = g.add(start, g.mul(e, d.reach or LEADER_REACH * d.h))
        sign = 1.0 if e[0] >= 0 else -1.0
        out.append((elbow[0] + sign * (std.n("leader.landing") + 2.0 * DIGIT_W * d.h), elbow[1] + d.h * 0.6))
    return out


def _crosses(p1: Pt, p2: Pt, p3: Pt, p4: Pt) -> bool:
    """两条线段相不相交（端点挨着不算）。"""
    d1, d2 = g.sub(p2, p1), g.sub(p4, p3)
    den = g.cross(d1, d2)
    if abs(den) < 1e-9:
        return False
    t = g.cross(g.sub(p3, p1), d2) / den
    u = g.cross(g.sub(p3, p1), d1) / den
    return 1e-6 < t < 1 - 1e-6 and 1e-6 < u < 1 - 1e-6


def _has_dim_of(dims, value: float, angle: float) -> bool:
    """有没有一条横量（0）/ 竖量（90）的标注，量出来正是这个数。异形贴着外接框的那条横 / 竖边是对齐标注，也算
    （2026-12-12：四边形也标总尺寸之后，竖着的左边 1260 与总高 1260 不重复标）。"""
    for d in dims:
        if abs(d.value - value) >= 0.05:
            continue
        if d.kind == "lin" and abs(d.angle - angle) < 1e-6:
            return True
        if d.kind == "aligned":
            dx, dy = abs(d.b[0] - d.a[0]), abs(d.b[1] - d.a[1])
            if (angle == 0.0 and dy < 0.05) or (angle == 90.0 and dx < 0.05):
                return True
    return False

"""五金开口的放大图：门夹、蝴蝶夹各画一个放大的圈，尺寸标在圈里（2026-12-02，手画图转绘）。

主视图上门夹、蝴蝶夹只有几十毫米，标不下尺寸：照绘图标准另画一个放大的圆圈，里面是这个开口放大若干倍的样子，
它的尺寸（预设里的那几个数）都标在这儿；圆圈引线指到主视图上用到这个预设的每一处。主视图上不再标这几个数
（`annotate.plan(details=True)`）。地锁、方口直接标在主视图上；卡槽不改轮廓，主视图上画框加填充，不出放大图。

口径
----
- **一个预设一个圈**：同一个预设用了几处只画一次，引线指到每一处。
- 圈里的图形**装成块**（顶层的 LINE / ARC 只许是 1:1 的玻璃立面，见 `emit` 文件头）；标注是真标注，
  图上按放大后的长度画、显示真值（`Dim.scale` → `dimlfac = 1 / 倍数`），所以 CAD 里量出来的还是真尺寸。
- 画成固定的朝向（门夹照左上角那一个、蝴蝶夹照左边那一个），不跟着它开在哪个角转——放大图说的是这个开口本身的样子。
- 摆在主视图的左边或右边（标准的 `layout.detail_side`），几个圈上下排开。
"""

from __future__ import annotations

import math

from bll.dwg.draw import emit
from bll.dwg.draw import geometry as g
from bll.dwg.draw import hardware as hw
from bll.dwg.draw.annotate import Dim
from bll.dwg.draw.geometry import Frame, Pt, Seg
from bll.dwg.draw.standard import Std

#: 出放大图的那几族
FAMILIES = ("door_clamp", "butterfly")
#: 放大图里的字高是细部尺寸字高的几成（圈里地方小）
_TEXT = 0.75


def _groups(pane) -> dict:
    """这一片上要出放大图的开口：预设名 → 那几处。"""
    out: dict[str, list] = {}
    for m in pane.mods:
        if m.kind in FAMILIES and m.preset:
            out.setdefault(m.preset, []).append(m)
    return out


def wanted(model) -> bool:
    return any(_groups(p) for p in model.panes[:1])


def _scale(extent: float, pane, h: float) -> float:
    """放大几倍：放大后要标得下字（开口至少八个字高那么长），也别比片子短边的三成小；取整数倍（1～12）。"""
    want = max(min(pane.width, pane.height) * 0.3, h * 8.0)
    return float(max(1, min(12, math.ceil(want / max(extent, 1.0)))))


def _clamp(p: dict, k: float, h: float, std: Std, dec: int = 0) -> tuple[list[Seg], list[tuple[Pt, float]], list[Dim], tuple]:
    """门夹：局部坐标（沿水平边 x、切进去 y）画成左上角那一个的样子（y 朝下）。"""
    f = Frame((0.0, 0.0), (k, 0.0), (0.0, -k))
    path, along, depth = hw.corner_path("door_clamp", p)
    stub = max(along * 0.45, p["hole_side"] - along + p["hole_dia"])
    segs = f.path(path) + [g.line(f.pt(along, 0.0), f.pt(along + stub, 0.0)),          # 上边往右接一截
                           g.line(f.pt(0.0, depth), f.pt(0.0, depth + max(depth, p["hole_edge"] + p["hole_dia"])))]
    holes = [(f.pt(x, y), d * k) for x, y, d in hw.corner_holes("door_clamp", p)]
    first = h * 2.2
    dims = [
        Dim("lin", f.pt(0, 0), f.pt(along, 0), (along * k / 2, first), 0.0, along, h, scale=k),
        Dim("lin", f.pt(0, 0), f.pt(0, depth), (-first, -depth * k / 2), 90.0, depth, h, scale=k),
        Dim("lin", f.pt(0, depth), f.pt(p["flat"], depth), (p["flat"] * k / 2, -depth * k - first), 0.0, p["flat"], h,
            scale=k),
    ]
    arc = next((s for s in f.path(path) if s.is_arc), None)
    if arc is not None:
        # 引线朝左下出去、字往左写：朝右下时 R 的字正撞上右边门夹的孔（2026-12-13 排版检查查出 R70 压着 D18）
        dims.append(Dim("radius", arc.center, arc.mid(), value=p["radius"], h=h, lead=260.0, scale=k))
    for (c, dia), (hx, hy, _d) in zip(holes, hw.corner_holes("door_clamp", p)):
        dims.append(Dim("lin", f.pt(0, hy), c, (hx * k / 2, -depth * k - first * 2.1), 0.0, hx, h, scale=k))
        dims.append(Dim("lin", f.pt(hx, 0), c, ((along + stub) * k + first * 0.4, -hy * k / 2), 90.0, hy, h, scale=k))
        dims.append(Dim("diameter", c, c, value=dia / k, h=h, lead=325.0, scale=k))
    box = (-first * 1.6, -(depth + max(depth, p["hole_edge"] + p["hole_dia"])) * k - first * 2.6,
           (along + stub) * k + first * 1.4, first * 1.9)
    for d in dims:
        d.decimals = dec
    return segs, holes, dims, box


def _butterfly(p: dict, k: float, h: float, std: Std, dec: int = 0) -> tuple[list[Seg], list, list[Dim], tuple]:
    """蝴蝶夹：局部坐标（沿边 t、进去 d）画成开在左边的样子（边竖着在左、圆头朝右）。"""
    f = Frame((0.0, 0.0), (0.0, -k), (k, 0.0))
    path = hw.butterfly_path(p)
    opening, depth, pitch, big = p["opening"], p["depth"], p["pitch"], p["lobe_r"]
    stub = opening * 0.35
    segs = f.path(path) + [g.line(f.pt(-stub, 0.0), f.pt(0.0, 0.0)), g.line(f.pt(opening, 0.0), f.pt(opening + stub, 0.0))]
    lobes = [(opening / 2 - pitch / 2, depth), (opening / 2 + pitch / 2, depth)]
    first = h * 2.2
    right = (depth + big) * k
    dims = [
        Dim("lin", f.pt(0, 0), f.pt(opening, 0), (-first, -opening * k / 2), 90.0, opening, h, scale=k),
        Dim("lin", f.pt(lobes[0][0], 0), f.pt(*lobes[0]), (depth * k / 2, (stub + 0.2 * opening) * k), 0.0, depth, h,
            scale=k),
        Dim("lin", f.pt(*lobes[0]), f.pt(*lobes[1]), (right + first, -opening * k / 2), 90.0, pitch, h, scale=k),
    ]
    arcs = [s for s in f.path(path) if s.is_arc]
    seen: set = set()
    for s in arcs:
        key = round(s.r / k, 3)
        if key in seen:
            continue
        seen.add(key)
        up = s.mid()[1] >= -opening * k / 2
        lead = (125.0 if len(seen) % 2 else 50.0) if up else (235.0 if len(seen) % 2 else 310.0)   # 两条引线各朝一边
        dims.append(Dim("radius", s.center, s.mid(), value=s.r / k, h=h, lead=lead, scale=k))
    box = (-first * 1.9, -(opening + stub) * k - first, right + first * 2.2, (stub + 0.2 * opening) * k + first * 1.6)
    for d in dims:
        d.decimals = dec
    return segs, [], dims, box


def draw(doc, msp, sheet, std: Std, model) -> None:
    """照排好的主视图，在旁边画放大图（没有要出的就什么都不画）。"""
    view = next((v for v in sheet.views if not v.finished), None)
    if view is None:
        return
    groups = _groups(view.pane)
    if not groups:
        return
    row = std.line("detail")
    dim_row = std.line("dim")
    h = max(std.n("dim.h_min") * 0.6, std.n("dim.h_detail") * _TEXT)
    gap = std.n("layout.view_gap") * 0.5
    left = std.s("layout.detail_side") != "right"
    made = []
    for preset, mods in groups.items():
        m = mods[0]
        p = {key: float(v) for key, v in m.params.items()}
        extent = hw.clamp_total(p) if m.kind == "door_clamp" else p["opening"]
        k = _scale(extent, view.pane, h)
        dec = max((emit.written_decimals(v) for v in p.values()), default=0)
        segs, holes, dims, box = (_clamp if m.kind == "door_clamp" else _butterfly)(p, k, h, std, dec)
        cx, cy = (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0
        radius = math.hypot(box[2] - box[0], box[3] - box[1]) / 2.0 + h
        made.append((preset, mods, segs, holes, dims, (cx, cy), radius, k))
    total = sum(2 * r for *_x, r, _k in made) + gap * (len(made) - 1)
    x0, y0, x1, y1 = view.pane.box
    mid_y = (y0 + y1) / 2.0 + view.off[1]
    top = mid_y + total / 2.0
    edge_x = min(v.box[0] for v in sheet.views) if left else max(v.box[2] for v in sheet.views)
    for _preset, mods, segs, holes, dims, center, radius, _k in made:
        at = (edge_x - gap - radius if left else edge_x + gap + radius, top - radius)
        off = (at[0] - center[0], at[1] - center[1])
        block = _new_block(doc)
        emit.add_segs(block, segs, row)
        for c, dia in holes:
            block.add_circle(c, dia / 2.0, dxfattribs=row)
        block.add_circle(center, radius, dxfattribs=row)
        msp.add_blockref(block.name, off, dxfattribs={"layer": row["layer"]})
        for d in dims:
            emit.add_dim(doc, msp, d, std, off)
            sheet.extra_dims.append(d)
        # 圈上引线到主视图上的每一处
        for m in mods:
            tx = (m.a[0] + m.b[0]) / 2.0 + view.off[0]
            ty = (m.a[1] + m.b[1]) / 2.0 + view.off[1]
            way = g.unit((tx - at[0], ty - at[1]))
            if g.norm(way) == 0:
                continue
            msp.add_lwpolyline([(at[0] + way[0] * radius, at[1] + way[1] * radius), (tx, ty)], dxfattribs=dim_row)
        word = std.s("notes.detail")
        if word:
            emit.add_text(msp, word, (at[0], at[1] - radius - std.n("text.label_h") * 1.3), std.n("text.label_h"), std,
                          align="CENTER")
        top -= 2 * radius + gap


def _new_block(doc):
    n = 1
    while f"BZ-放大-{n}" in doc.blocks:
        n += 1
    return doc.blocks.new(name=f"BZ-放大-{n}")

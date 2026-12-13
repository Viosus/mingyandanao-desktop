"""把排好的图写成 ezdxf 文档：图层、线型、文字样式、标注样式照绘图标准建，几何与标注一条条写（2026-12-02）。

四条硬约定（纯内存 ezdxf 实验定下的，别退回去）
--------------------------------------------
- **顶层的 LINE / ARC / CIRCLE 只画 1:1 的玻璃真形**（玻璃那一层）。水切线是带虚线线型的多段线，
  彩釉、卡槽是 HATCH，放大图与示意图一律装块 INSERT——不这样，本仓读图会把阴角数成门夹、
  把落在轮廓顶点上的虚线读成一圈闭合不上的轮廓。
- **标注是真的 DIMENSION**（CAD 里能接着改），样式自己建：斜划用 `OBLIQUE`（细线；`ARCHTICK` 是 4.5 宽的粗线，
  和「标记线细」相反），标准里选了实心箭头（`dim.arrow = closed`，2026-12-13 公共格式）用 CAD 缺省的实心箭头；`render()` 不写组码 42，逐条补 `actual_measurement`（本仓读图只认 42）；
  样式里 `dimdec=0, dimzin=8, dimdsep='.'`（图上全整数、四舍五入，2026-12-10 中融拍板
  「不用精确到小数点后，全部还是用整数」）且**不写 dimrnd**（写了 ezdxf 会照它取整）。
- φ / R 引线：ezdxf 自带的直径 / 半径渲染与标准不符，所以渲染之后把几何块清空、照标准自己画
  （穿过圆心的斜线、圆外出头、水平落线、圆周上的斜划）。
- 新文档的 `$INSUNITS` 缺省是 6（米）：这里写成 4（毫米）；`$LWDISPLAY=1` 让屏幕上看得出粗细。

零 Qt、不读库；只建内存里的文档，落盘在 `draw.write`。
"""

from __future__ import annotations

import math

from bll.dwg.draw import geometry as g
from bll.dwg.draw.annotate import LEADER_REACH, Dim
from bll.dwg.draw.geometry import Pt, Seg
from bll.dwg.draw.standard import Std

TEXT_STYLE = "BZ-字"
HIDDEN_LTYPE = "BZ-虚线"
DIM_PREFIX = "BZ-"


def shown_number(v: float) -> str:
    """图上的数怎么写：全整数，四舍五入（2026-12-10 中融拍板「不用精确到小数点后，全部还是用整数」）。"""
    v = float(v)
    if v != v:
        return "0"
    return str(int(math.floor(v + 0.5)))


def written_decimals(v: float) -> int:
    """这个数本身写成几位（整数 0 位、1788.7 一位）。给「算出来的量按输入的位数显示」用（2026-12-10）。"""
    if float(v).is_integer():
        return 0
    s = f"{float(v):.8f}".rstrip("0")
    return len(s.split(".")[1]) if "." in s else 0


def _is_half(v: float) -> bool:
    r = round(float(v) * 2.0) / 2.0
    return abs(float(v) - r) < 1e-6 and abs(r - round(r)) > 1e-6


# ---------------------------------------------------------------- 文档与样式

def new_document(std: Std):
    """照标准建一份空文档：毫米、图层、虚线线型、文字样式。"""
    from bll.dwg.geom import new_doc

    doc = new_doc(std.s("dxf.version") or "R2010", setup=False)
    doc.header["$INSUNITS"] = 4
    doc.header["$MEASUREMENT"] = 1
    doc.header["$LTSCALE"] = 1.0
    doc.header["$LWDISPLAY"] = 1 if std.get("dxf.lwdisplay", True) else 0
    dash, gap = std.n("hidden.dash"), std.n("hidden.gap")
    doc.linetypes.add(HIDDEN_LTYPE, pattern=[dash + gap, dash, -gap], description="虚线")
    doc.styles.new(TEXT_STYLE, dxfattribs={"font": std.s("text.font") or "simhei.ttf"})
    for kind in ("glass", "waterjet", "dim", "text", "hatch", "detail", "section", "frame"):
        row = std.line(kind)
        if row["layer"] not in doc.layers:
            doc.layers.add(row["layer"], color=row["color"], lineweight=row["lineweight"],
                           linetype=HIDDEN_LTYPE if kind == "waterjet" else "Continuous")
    return doc


def small(std: Std, h: float) -> float:
    """比「挤的时候最小字高」还小的字（小剖面、放大图里的标注）：斜划、界线、间隙跟着字一起缩，交回缩的比例（≤ 1）。"""
    floor = std.n("dim.h_min")
    return min(1.0, float(h) / floor) if floor > 0 else 1.0


def dimstyle(doc, std: Std, h: float) -> str:
    """这个字高的标注样式（没有就建），交回名字。"""
    name = f"{DIM_PREFIX}{shown_number(h)}"
    if name in doc.dimstyles:
        return name
    row = std.line("dim")
    k = small(std, h)
    style = doc.dimstyles.new(name, dxfattribs={
        "dimtxt": float(h), "dimasz": std.n("dim.tick") * k, "dimexo": std.n("dim.ext_offset") * k,
        "dimexe": std.n("dim.ext_beyond") * k, "dimgap": std.n("dim.text_gap") * k, "dimtad": 1, "dimtih": 0, "dimtoh": 0,
        "dimclrt": int(std.n("dim.text_color")), "dimclrd": row["color"], "dimclre": row["color"],
        "dimlwd": row["lineweight"], "dimlwe": row["lineweight"], "dimdec": 0, "dimzin": 8, "dimdsep": ord("."),
        "dimtxsty": TEXT_STYLE, "dimarcsym": 2, "dimlfac": 1.0, "dimscale": 1.0,
    })
    if closed_arrows(std):
        style.set_arrows(blk="", blk1="", blk2="")          # 空 = CAD 缺省的实心箭头
    else:
        style.set_arrows(blk="OBLIQUE", blk1="OBLIQUE", blk2="OBLIQUE")
    return name


def closed_arrows(std: Std) -> bool:
    """尺寸起止符号是不是实心箭头（不然是斜划）。"""
    return std.s("dim.arrow") == "closed"


# ---------------------------------------------------------------- 几何

def _at(p: Pt, off: Pt) -> Pt:
    return (p[0] + off[0], p[1] + off[1])


def add_segs(layout, segs, attribs: dict, off: Pt = (0.0, 0.0)) -> int:
    """一串线段写成 LINE / ARC（玻璃真形用这个）。返回写了几段。"""
    n = 0
    for s in segs:
        if s.is_arc:
            a0, a1 = s.dxf_angles()
            layout.add_arc(_at(s.center, off), s.r, a0, a1, dxfattribs=dict(attribs))
        else:
            layout.add_line(_at(s.a, off), _at(s.b, off), dxfattribs=dict(attribs))
        n += 1
    return n


def add_polyline(layout, segs, attribs: dict, off: Pt = (0.0, 0.0), *, close: bool = False, dashed: bool = False):
    """一串线段写成一条多段线（带凸度）。`dashed`：用虚线线型，并让线型沿整条线连续生成。"""
    pts = [(*_at(s.a, off), s.bulge()) for s in segs]
    if not close and segs:
        pts.append((*_at(segs[-1].b, off), 0.0))
    extra = dict(attribs)
    if dashed:
        extra["linetype"] = HIDDEN_LTYPE
    pl = layout.add_lwpolyline(pts, format="xyb", close=close, dxfattribs=extra)
    if dashed:
        pl.dxf.flags = int(pl.dxf.flags) | 128
    return pl


def add_hatch(layout, outer, holes, std: Std, *, angle: float, step: float, off: Pt = (0.0, 0.0)):
    """平行线填充：`outer` 是外圈（点或 (x, y, 凸度)），`holes` 是里面不填的几圈。"""
    row = std.line("hatch")
    hatch = layout.add_hatch(color=row["color"], dxfattribs={"layer": row["layer"], "lineweight": row["lineweight"]})
    hatch.set_pattern_fill("ANSI31", scale=max(step, 0.1) / 3.175, angle=angle - 45.0)

    def moved(path):
        return [(p[0] + off[0], p[1] + off[1], *p[2:]) for p in path]

    hatch.paths.add_polyline_path(moved(outer), is_closed=True, flags=1)
    for hole in holes or ():
        hatch.paths.add_polyline_path(moved(hole), is_closed=True, flags=16)     # 16 = 最外圈里面的洞
    return hatch


def ring_path(segs) -> list[tuple]:
    """一圈线段 → 填充边界用的 (x, y, 凸度) 点列。"""
    return [(s.a[0], s.a[1], s.bulge()) for s in segs]


def add_text(layout, text: str, at: Pt, h: float, std: Std, *, align: str = "LEFT", rotation: float = 0.0,
             color: int | None = None, kind: str = "text"):
    """写一条字。`align`：LEFT / CENTER / RIGHT（都是基线对齐）、MIDDLE（正中）。"""
    from ezdxf.enums import TextEntityAlignment

    row = std.line(kind)
    attribs = {"height": float(h), "style": TEXT_STYLE, "layer": row["layer"], "rotation": float(rotation),
               "color": int(color if color is not None else row["color"])}
    t = layout.add_text(str(text), dxfattribs=attribs)
    how = {"LEFT": TextEntityAlignment.LEFT, "CENTER": TextEntityAlignment.CENTER,
           "RIGHT": TextEntityAlignment.RIGHT, "MIDDLE": TextEntityAlignment.MIDDLE}[align]
    t.set_placement(at, align=how)
    return t


# ---------------------------------------------------------------- 标注

def _tick(layout, p: Pt, along: Pt, size: float, attribs: dict) -> None:
    """圆周 / 弧上的一道斜划：与引线成 45°。"""
    a = math.atan2(along[1], along[0]) + math.radians(45.0)
    d = (math.cos(a) * size * 0.7071, math.sin(a) * size * 0.7071)
    layout.add_line((p[0] - d[0], p[1] - d[1]), (p[0] + d[0], p[1] + d[1]), dxfattribs=dict(attribs))


def _arrowhead(layout, tip: Pt, way: Pt, size: float, attribs: dict) -> None:
    """一个实心箭头：尖在 `tip`、朝 `way` 指，长 `size`、宽是长的三分之一（同 CAD 缺省的实心箭头）。"""
    n = math.hypot(way[0], way[1]) or 1.0
    ux, uy = way[0] / n, way[1] / n
    bx, by = tip[0] - ux * size, tip[1] - uy * size
    hw = size / 6.0
    p1 = (bx - uy * hw, by + ux * hw)
    p2 = (bx + uy * hw, by - ux * hw)
    layout.add_solid([tip, p1, p2, p2], dxfattribs=dict(attribs))


def _end_mark(layout, p: Pt, along: Pt, way: Pt, size: float, attribs: dict, std: Std) -> None:
    """圆周上的起止符号：与引线 `along` 成 45° 的斜划，或者尖顶在圆周上、朝 `way` 指的实心箭头。"""
    if closed_arrows(std):
        _arrowhead(layout, p, way, size, attribs)
    else:
        _tick(layout, p, along, size, attribs)


def _clear_block(doc, dimension):
    blk = doc.blocks[dimension.dxf.geometry]
    for e in list(blk):
        blk.delete_entity(e)
    return blk


def _leader(doc, layout, dim: Dim, std: Std, off: Pt, attribs: dict) -> None:
    """φ / R 引线：真 DIMENSION + 照标准自己画的几何块。"""
    row = std.line("dim")
    line_attr = {"layer": "0", "color": row["color"], "lineweight": row["lineweight"]}
    h = dim.h
    style = dimstyle(doc, std, h)
    e = (math.cos(math.radians(dim.lead)), math.sin(math.radians(dim.lead)))
    k = small(std, h)
    out, landing, gap = std.n("leader.out") * k, std.n("leader.landing") * k, std.n("dim.text_gap") * k
    tick = std.n("dim.tick") * k
    reach = dim.reach * k if dim.reach else LEADER_REACH * h
    c = _at(dim.a, off)
    if dim.kind == "diameter":
        r = dim.value * dim.scale / 2.0
        text = dim.text or f"{std.s('leader.dia_prefix')}{shown_number(dim.value)}"
        d = layout.add_diameter_dim(center=c, radius=r, angle=dim.lead, dimstyle=style, text=text,
                                    dxfattribs=dict(attribs))
        d.render()
        dimension = d.dimension
        dimension.dxf.actual_measurement = float(dim.value * dim.scale)
        blk = _clear_block(doc, dimension)
        tail = (c[0] - e[0] * (r + out), c[1] - e[1] * (r + out))
        elbow = (c[0] + e[0] * (r + reach), c[1] + e[1] * (r + reach))
        blk.add_line(tail, elbow, dxfattribs=dict(line_attr))
        if closed_arrows(std) and tick * 1.2 > r:
            # 孔小、箭头在圆里放不下：一个箭头在圆外、尖顶在圆周上往圆心指（同半径那一种）
            _arrowhead(blk, (c[0] + e[0] * r, c[1] + e[1] * r), (-e[0], -e[1]), tick, line_attr)
        else:
            for s in (-1.0, 1.0):          # 箭头在圆里、尖顶在圆周上往外指
                _end_mark(blk, (c[0] + s * e[0] * r, c[1] + s * e[1] * r), e, (s * e[0], s * e[1]), tick,
                          line_attr, std)
    else:
        r = dim.value * dim.scale
        p = _at(dim.b, off)
        text = dim.text or f"{std.s('leader.radius_prefix')}{shown_number(dim.value)}"
        d = layout.add_radius_dim(center=c, mpoint=p, dimstyle=style, text=text, dxfattribs=dict(attribs))
        d.render()
        dimension = d.dimension
        dimension.dxf.actual_measurement = float(r)
        blk = _clear_block(doc, dimension)
        elbow = (p[0] + e[0] * reach, p[1] + e[1] * reach)
        blk.add_line(p, elbow, dxfattribs=dict(line_attr))
        _end_mark(blk, p, e, (-e[0], -e[1]), tick, line_attr, std)      # 箭头在圆外、尖顶在圆周上往圆心指
    sign = 1.0 if e[0] >= 0 else -1.0
    end = (elbow[0] + sign * landing, elbow[1])
    blk.add_line(elbow, end, dxfattribs=dict(line_attr))
    from ezdxf.enums import TextEntityAlignment

    t = blk.add_text(text, dxfattribs={"height": float(h), "style": TEXT_STYLE, "layer": attribs["layer"],
                                       "color": int(std.n("dim.text_color"))})
    t.set_placement((end[0] + sign * gap, end[1] + gap),
                    align=TextEntityAlignment.LEFT if sign > 0 else TextEntityAlignment.RIGHT)


def add_dim(doc, layout, dim: Dim, std: Std, off: Pt = (0.0, 0.0)) -> None:
    """写一条标注。坐标先挪 `off`；放大图里的（`scale != 1`）图上按放大后的长度画、显示的是真值。"""
    row = std.line("dim")
    attribs = {"layer": row["layer"]}
    if dim.kind in ("diameter", "radius"):
        _leader(doc, layout, dim, std, off, attribs)
        return
    style = dimstyle(doc, std, dim.h)
    override: dict = {}
    if dim.decimals is not None:
        override["dimdec"] = int(dim.decimals)
    if abs(dim.scale - 1.0) > 1e-9:
        override["dimlfac"] = 1.0 / dim.scale
    text = dim.text or "<>"
    if not dim.text and _is_half(dim.value):
        # 2026-12-10 全整数口径：恰为 .5 的，CAD 按 dimdec=0 会印成向下取整（120.5→120），
        # 这里直接把字写成四舍五入的整数（121）
        text = shown_number(dim.value)
    a, b, base = _at(dim.a, off), _at(dim.b, off), _at(dim.base, off)
    if dim.kind in ("lin", "aligned"):
        # 线性与对齐都写成「转过一个角度的线性标注」：这样字的位置能自己定（翻到另一侧、对角线上偏一头）
        if dim.kind == "lin":
            ang = float(dim.angle)
        else:
            ang = g.angle_deg(g.unit(g.sub(b, a)))
            if 90.0 + 1e-6 < ang <= 270.0 + 1e-6:        # 字要朝上 / 朝左能读：方向取朝右、朝上的那一个
                a, b = b, a
                ang = g.angle_deg(g.unit(g.sub(b, a)))
        way = (math.cos(math.radians(ang)), math.sin(math.radians(ang)))
        up = g.left(way)
        rise = std.n("dim.text_gap") + dim.h / 2.0
        location = None
        if dim.on_line:
            base = a
            override.update({"dimse1": 1, "dimse2": 1})
            at = g.add(a, g.mul(g.sub(b, a), dim.text_at))
            location = g.add(at, g.mul(up, rise))
        elif dim.flip:
            # 尺寸线上、这一段正中的那一点，再往另一侧让出一个字
            mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
            on = g.add(mid, g.mul(up, g.dot(g.sub(base, mid), up)))
            location = g.sub(on, g.mul(up, rise))
        elif abs(dim.text_at - 0.5) > 1e-9:
            # 偏出去的对角线（2026-12-12）：字写在尺寸线的几分之几处，两条对角线的字不在交叉点上叠着
            at = g.add(a, g.mul(g.sub(b, a), dim.text_at))
            on = g.add(at, g.mul(up, g.dot(g.sub(base, at), up)))
            location = g.add(on, g.mul(up, rise))
        d = layout.add_linear_dim(base=base, p1=a, p2=b, angle=ang, dimstyle=style, text=text, location=location,
                                  override=override, dxfattribs=attribs)
    elif dim.kind == "arc":
        seg: Seg = dim.seg
        a0, a1 = seg.dxf_angles()
        reach = std.n("arc.offset") * small(std, dim.h)
        d = layout.add_arc_dim_cra(center=_at(seg.center, off), radius=seg.r, start_angle=a0, end_angle=a1,
                                   distance=-reach if dim.flip else reach, dimstyle=style, text=text,
                                   override=override, dxfattribs=attribs)
    elif dim.kind == "angular":
        # 两条直边的夹角：`a` 是角的顶点，从 `angle` 度逆时针到 `lead` 度（弯钢剖面，`bent.draw_section`）
        reach = std.n("dim.first_offset") * small(std, dim.h)
        d = layout.add_angular_dim_cra(center=a, radius=reach * 0.15, start_angle=float(dim.angle),
                                       end_angle=float(dim.lead), distance=reach * 0.3, dimstyle=style, text=text,
                                       override=override, dxfattribs=attribs)
    else:
        raise ValueError(dim.kind)
    d.render()
    d.dimension.dxf.actual_measurement = float(dim.measured)

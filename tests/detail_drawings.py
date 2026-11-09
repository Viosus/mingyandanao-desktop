"""测试用的合成加工图：照「天津武清区示范区」那几份插件出的详图画（2026-11-09）。

一片一个闭合外框（LWPOLYLINE），框右下角一张编号小表「序号 | 铝板编号 | 数量 | 备注」（值那一行在表头上面），
框里是正面视图（4 条 LINE 或给定的折线）、上下左右的整宽 / 整高标注、剖面厚度标注；弯玻璃另在正面视图下面画平面弧的
弧长标注（角度标注 + 「弧长…」）与内外两面的半径标注（圆心到弧两端正好是半径）。

真样例在 docs/比对组/（真实客户单据，不进 git），测试一律用这里现画的。标注照 AutoCAD 存盘那样写组码 42
（ezdxf 自己 render 出来的不带，读图那边只认 42）。

2026-11-09 复核：剖面厚度标注的两个定义点落在剖面那个细长框的两个角上（插件就是这么标的，读图那边只认落在剖面上的小标注）；
`new_doc(dimdec=…)` 建一个插件那样的标注样式「JG_Dim_加工图」，之后的标注都用它；`shown=` 给标注挂一个几何块、
里面一条 MTEXT 写着图上印出来的字（AutoCAD 存盘时就是这样，读图那边先读它）。
"""
from __future__ import annotations

import math

import ezdxf

#: 插件那份标注样式的名字（`new_doc(dimdec=…)` 建了它，之后的标注都挂它）
STYLE = "JG_Dim_加工图"


def new_doc(*, dimdec: int | None = None, dimzin: int | None = None):
    doc = ezdxf.new("R2018")
    if dimdec is not None or dimzin is not None:
        ds = doc.dimstyles.new(STYLE)
        if dimdec is not None:
            ds.dxf.dimdec = int(dimdec)
        if dimzin is not None:
            ds.dxf.dimzin = int(dimzin)
    return doc, doc.modelspace()


def mtext(msp, x, y, s, h=26.0):
    m = msp.add_mtext(s, dxfattribs={"char_height": h, "attachment_point": 5})
    m.dxf.insert = (x, y)
    return m


def _styled(msp, attribs: dict) -> dict:
    doc = getattr(msp, "doc", None)
    if doc is not None and STYLE in doc.dimstyles:
        attribs["dimstyle"] = STYLE
    return attribs


def shown_as(msp, d, shown: str):
    """给标注挂一个几何块（`*D…`），里面一条 MTEXT 写着图上印出来的字（AutoCAD 存盘时就是这样；`\\A1;` 是它自己加的对齐码）。"""
    blk = msp.doc.blocks.new_anonymous_block("D")            # 块名「*D1」这种
    blk.add_mtext("\\A1;" + shown, dxfattribs={"char_height": 26.0})
    d.dxf.geometry = blk.name
    return d


def lin_dim(msp, p1, p2, *, vertical: bool, value: float | None = None, text: str = "<>", shown: str | None = None):
    """线性标注：两个定义点 p1 / p2；`vertical` 量竖向。值写进组码 42；`shown` 给了就挂一个印着它的几何块。"""
    attribs = _styled(msp, {"dimtype": 32, "defpoint": (p1[0], p1[1], 0), "defpoint2": (p1[0], p1[1], 0),
                            "defpoint3": (p2[0], p2[1], 0), "angle": 90.0 if vertical else 0.0, "text": text})
    d = msp.new_entity("DIMENSION", attribs)
    m = abs(p2[1] - p1[1]) if vertical else abs(p2[0] - p1[0])
    d.dxf.actual_measurement = float(value if value is not None else m)
    if shown is not None:
        shown_as(msp, d, shown)
    return d


def arc_dim(msp, a, b, text: str):
    """弧长标注（插件写成角度标注 + 「弧长859.8」，defpoint / defpoint2 是弧的两端）。"""
    d = msp.new_entity("DIMENSION", _styled(msp, {"dimtype": 34, "defpoint": (a[0], a[1], 0), "defpoint2": (b[0], b[1], 0),
                                                  "defpoint3": (a[0], a[1] - 50, 0), "defpoint4": (b[0], b[1] - 50, 0),
                                                  "text": text}))
    d.dxf.actual_measurement = 0.2
    return d


def radius_dim(msp, center, on_arc, r: float, *, shown: str | None = None, text: str = "<>"):
    """半径标注：圆心 `center`、弧上一点 `on_arc`；组码 42 写半径。`shown` 给了就挂一个印着它的几何块（「R3750.0」）。"""
    d = msp.new_entity("DIMENSION", _styled(msp, {"dimtype": 164, "defpoint": (center[0], center[1], 0),
                                                  "defpoint4": (on_arc[0], on_arc[1], 0), "text": text}))
    d.dxf.actual_measurement = float(r)
    if shown is not None:
        shown_as(msp, d, shown)
    return d


def arc_dimension(msp, center, a, b, length: float):
    """AutoCAD 的弧长标注（ARC_DIMENSION）：defpoint2 / defpoint3 是弧的两端、defpoint4 是圆心（ezdxf 的写法），
    组码 42 写弧长；不印半径（2026-11-09 第二轮复核口径 4：没配上半径标注时按它的圆心量半径）。"""
    mid = ((a[0] + b[0]) / 2.0, min(a[1], b[1]) - 60.0, 0)
    # text_midpoint 照 AutoCAD 存盘时写上（不写的话编号对照图那一步画标注时记一条 ERROR 堆栈，结果不受影响）
    d = msp.new_entity("ARC_DIMENSION", _styled(msp, {
        "dimtype": 5, "defpoint": mid, "text_midpoint": mid, "defpoint2": (a[0], a[1], 0),
        "defpoint3": (b[0], b[1], 0), "defpoint4": (center[0], center[1], 0), "text": "<>"}))
    d.dxf.actual_measurement = float(length)
    return d


def diameter_dim(msp, center, r: float, *, angle_deg: float = 270.0):
    """直径标注：defpoint 与 defpoint4 是圆上相对的两点（ezdxf `add_diameter_dim` 的写法），组码 42 写直径。"""
    a = math.radians(angle_deg)
    on = (center[0] + r * math.cos(a), center[1] + r * math.sin(a))
    other = (center[0] - r * math.cos(a), center[1] - r * math.sin(a))
    d = msp.new_entity("DIMENSION", _styled(msp, {"dimtype": 163, "defpoint": (other[0], other[1], 0),
                                                  "defpoint4": (on[0], on[1], 0), "text": "<>"}))
    d.dxf.actual_measurement = float(2 * r)
    return d


def table(msp, x, y, no: str, qty: str = "1", note: str = "", *, h: float = 26.0):
    """编号小表：表头一行在 y，值那一行在 y + 2.4 个字高（插件就是值在上、表头在下）。左下角 (x, y)。"""
    cols = [("序号", "1"), ("铝板编号", no), ("数量", qty), ("备注", note)]
    xs = [x + 80, x + 300, x + 520, x + 700]
    for (head, val), cx in zip(cols, xs):
        mtext(msp, cx, y, head, h)
        if val:
            mtext(msp, cx, y + 2.4 * h, val, h)
    return (x, y - h, x + 800, y + 3.4 * h)


def detail(msp, x: float, y: float, no: str, w: float, h: float, *, qty: str = "1", thick: float = 18.0,
           outline=None, curve=None, extra_radius=None, note: str = "", frame: bool = True, h_dims=None, v_dims=None):
    """一片详图，外框左下角 (x, y)。

    - `outline`：正面视图的折线顶点（相对正面视图左下角）；空着就是 w×h 的矩形（4 条 LINE）；
    - `curve`：弯玻璃 (外面的半径, 外面的弧长, 玻璃厚)；画平面弧的两条弧长标注与两条半径标注，正面视图宽就是外面的弧长；
    - `extra_radius`：框里另一条不属于平面弧的半径标注（正面斜顶边那种），(圆心, 弧上一点, 半径)；
    - `h_dims` / `v_dims`：另给几条整宽 / 整高标注的值（不给就是上下 w、左右 h）。
    返回外框。"""
    fx0, fy0 = x, y
    fw, fh = max(w, 1000.0) + 1600.0, h + 2600.0
    fx = (x + 300.0, y + 1400.0)                        # 正面视图左下角
    if frame:
        msp.add_lwpolyline([(fx0, fy0), (fx0 + fw, fy0), (fx0 + fw, fy0 + fh), (fx0, fy0 + fh)], close=True)
    table(msp, fx0 + fw - 820.0, fy0 + 60.0, no, qty, note)
    pts = outline or [(0, 0), (w, 0), (w, h), (0, h)]
    pts = [(fx[0] + px, fx[1] + py) for px, py in pts]
    for a, b in zip(pts, pts[1:] + pts[:1]):
        msp.add_line(a, b)
    top, bottom = fx[1] + h, fx[1]
    for val in (h_dims if h_dims is not None else [w, w]):
        lin_dim(msp, (fx[0], top), (fx[0] + val, top), vertical=False)
    for i, val in enumerate(v_dims if v_dims is not None else [h, h]):
        xx = fx[0] if i == 0 else fx[0] + w
        lin_dim(msp, (xx, bottom), (xx, bottom + val), vertical=True)
    # B-B 剖面（正面视图右边一条竖着的细长框）与厚度标注：两个定义点在剖面框顶上的两个角上（插件就这么标）
    sx = fx[0] + w + 200.0
    if thick:
        msp.add_lwpolyline([(sx, bottom), (sx + thick, bottom), (sx + thick, top), (sx, top)], close=True)
        lin_dim(msp, (sx, top), (sx + thick, top), vertical=False)
    if curve is not None:
        r_out, arc_out, t = curve
        theta = arc_out / r_out
        cx = fx[0] + w / 2.0
        y_arc = fy0 + 800.0                              # 平面弧画在正面视图下面、编号小表上面
        cy = y_arc + r_out * math.cos(theta / 2.0)       # 圆心在弧上方
        for r in (r_out, r_out - t):
            half = r * math.sin(theta / 2.0)
            yy = cy - r * math.cos(theta / 2.0)
            a, b = (cx - half, yy), (cx + half, yy)
            arc_dim(msp, a, b, f"弧长{round(r * theta, 1)}")
            radius_dim(msp, (cx, cy), (cx, cy - r), r)
            lin_dim(msp, a, b, vertical=False)            # 弦长
    if extra_radius is not None:
        c, on, r = extra_radius
        radius_dim(msp, c, on, r)
    return (fx0, fy0, fx0 + fw, fy0 + fh)


def save(doc, path) -> str:
    doc.saveas(str(path))
    return str(path)

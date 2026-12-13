"""合片开喇叭孔沉头的剖面示意（2026-12-12，照中融模板「开喇叭孔沉头（大小孔）」与中山项目人工拆的图）。

画什么
------
主视图下面一个框：上面一片（A 片）、下面一片（B 片），两头倒角；两个孔，A 片上面开喇叭口（大口 → 小孔）、
下面接直孔，B 片是直孔。标四样：大口的直径（A 片上面）、小孔的直径（孔里）、B 片孔径（B 片下面）、
喇叭口那一段斜面有多长（每个孔两边各一条）。框里另写「室外面 / 室内面」、沉头那一句（标准里配了才写）、
「A 片 / B 片」各引一条线。

口径
----
- **示意图不按比例**：框、片厚、孔宽都是照模板的样子摆的固定比例（随片标签的字高缩放），标注是真标注、
  显示的是真值（`Dim.scale` = 图上长 / 真值，`emit` 照它写 `dimlfac`）。
- 线都**装成块**（顶层的 LINE / ARC 只许是 1:1 的玻璃立面，见 `emit` 文件头）；标注写在模型空间。
- 斜面多长照标准里的锥角算（`dim.countersink_angle`，缺省 90°：斜面 = (大口 − 小孔) / 2 ÷ sin(锥角 / 2)）；
  锥角写 0 就不标这一段。没有这几个数就不画（数从哪一片的孔来见 `facts`）。
"""

from __future__ import annotations

import math

from bll.dwg.draw import emit
from bll.dwg.draw import geometry as g
from bll.dwg.draw.annotate import Dim
from bll.dwg.draw.geometry import Pt
from bll.dwg.draw.standard import Std

# 模板上量的摆法（片标签字高 100 时的图上长度；按字高缩放）
_FRAME_W, _FRAME_H = 4200.0, 1350.0
_LITE_X0, _LITE_X1 = 627.0, 3791.0          # 两片的左右两头（离框左边）
_A_TOP, _THICK, _GAP = -474.0, 129.3, 20.6  # A 片上沿（离框上边，往下为负）、片厚、两片之间
_BEVEL = 16.1                               # 片两头的倒角
_HOLE_IN = 668.0                            # 孔心离片头
_HALF_SMALL, _HALF_BIG, _CONE = 129.2, 145.35, 81.6   # 孔宽一半、喇叭口宽一半、喇叭口多深


def facts(model) -> dict | None:
    """要不要画、画哪几个数：A / B 两片里 A 片有喇叭孔沉头才画。交回 {"big", "small", "b"}（B 片孔径，没有就是小孔）。"""
    spec = model.spec
    if spec.pair is None or spec.pair.kind != "ab":
        return None
    a = next((p for p in model.panes if p.key == "A"), None)
    b = next((p for p in model.panes if p.key == "B"), None)
    sunk = [h for h in (a.holes if a else []) if h.shape == "countersunk" and h.dia_big > h.dia]
    if not sunk:
        return None
    h0 = sunk[0]
    twin = next((h for h in (b.holes if b else []) if h.id == h0.id), None)
    return {"big": h0.dia_big, "small": h0.dia, "b": twin.dia if twin is not None else h0.dia}


def _face(word: str) -> str:
    """「室外」写成「室外面」（标准里写的已经带「面」就照写）。"""
    word = str(word or "").strip()
    return word if not word or word.endswith("面") else f"{word}面"


def _block(doc):
    n = 1
    while f"BZ-沉头-{n}" in doc.blocks:
        n += 1
    return doc.blocks.new(name=f"BZ-沉头-{n}")


def draw(doc, msp, model, std: Std, top_left: Pt, extra_dims: list, labels: dict) -> tuple[float, float]:
    """在 `top_left`（框的左上角）画一张剖面示意。交回占的 (宽, 高)；不该画回 (0, 0)。"""
    got = facts(model)
    if got is None:
        return 0.0, 0.0
    s = std.n("text.label_h") / 100.0
    x0, y0 = top_left
    P = lambda x, y: (x0 + x * s, y0 + y * s)          # noqa: E731 - 模板坐标 → 图上坐标
    row = std.line("section")
    block = _block(doc)

    def line(a: Pt, b: Pt, dashed: bool = False) -> None:
        if dashed:
            emit.add_polyline(block, [g.line(a, b)], row, dashed=True)
        else:
            block.add_line(a, b, dxfattribs=dict(row))

    # 框
    fw, fh = _FRAME_W * s, _FRAME_H * s
    block.add_lwpolyline([(x0, y0), (x0 + fw, y0), (x0 + fw, y0 - fh), (x0, y0 - fh)], close=True,
                         dxfattribs=dict(row))
    a_top, a_bot = _A_TOP, _A_TOP - _THICK
    b_top, b_bot = a_bot - _GAP, a_bot - _GAP - _THICK
    centers = (_LITE_X0 + _HOLE_IN, _LITE_X1 - _HOLE_IN)
    walls = [(c - _HALF_SMALL, c + _HALF_SMALL) for c in centers]
    cone_bot = a_top - _CONE

    for top, bot, sunk in ((a_top, a_bot, True), (b_top, b_bot, False)):
        # 两头倒角
        for end, way in ((_LITE_X0, 1.0), (_LITE_X1, -1.0)):
            ins = end + way * _BEVEL
            line(P(ins, top), P(end, top - _BEVEL))
            line(P(end, top - _BEVEL), P(end, bot + _BEVEL))
            line(P(end, bot + _BEVEL), P(ins, bot))
        # 上沿、下沿，孔那一截断开；上沿下面一条细线（片的厚度示意）
        tops = [_LITE_X0 + _BEVEL]
        bots = [_LITE_X0 + _BEVEL]
        for c, (l, r) in zip(centers, walls):
            if sunk:
                tops += [c - _HALF_BIG, c + _HALF_BIG]
            else:
                tops += [l, r]
            bots += [l, r]
        tops.append(_LITE_X1 - _BEVEL)
        bots.append(_LITE_X1 - _BEVEL)
        for i in range(0, len(tops), 2):
            line(P(tops[i], top), P(tops[i + 1], top))
            line(P(bots[i], bot), P(bots[i + 1], bot))
            lo = _LITE_X0 if i == 0 else tops[i]
            hi = _LITE_X1 if i + 2 == len(tops) else tops[i + 1]
            line(P(lo, top - _BEVEL), P(hi, top - _BEVEL))
    for c, (l, r) in zip(centers, walls):
        line(P(c - _HALF_BIG, a_top), P(l, cone_bot))               # 喇叭口两面斜面
        line(P(c + _HALF_BIG, a_top), P(r, cone_bot))
        line(P(l, cone_bot), P(l, b_bot))                          # 直孔两壁（穿过两片之间）
        line(P(r, cone_bot), P(r, b_bot))
        line(P(l, cone_bot), P(r, cone_bot), dashed=True)          # 喇叭口到底那一圈
    msp.add_blockref(block.name, (0.0, 0.0), dxfattribs={"layer": row["layer"]})

    # 标注：真值，图上长度照示意
    big, small, bdia = got["big"], got["small"], got["b"]
    h_big, h_mid, h_small = std.n("dim.h_overall"), std.n("dim.h_detail"), std.n("dim.h_min")
    dims: list[Dim] = []
    for c, (l, r) in zip(centers, walls):
        span_big, span_small = 2 * _HALF_BIG * s, 2 * _HALF_SMALL * s
        dims.append(Dim("lin", P(c - _HALF_BIG, a_top), P(c + _HALF_BIG, a_top), P(c, a_top + 174.0), 0.0,
                        big, h_big, scale=span_big / big))
        dims.append(Dim("lin", P(l, b_top - 80.0), P(r, b_top - 80.0), P(c, b_top - 80.0), 0.0,
                        small, h_small, scale=span_small / small))
        dims.append(Dim("lin", P(l, b_bot), P(r, b_bot), P(c, b_bot - 246.0), 0.0,
                        bdia, h_mid, scale=span_small / bdia))
    angle = std.n("dim.countersink_angle")
    if angle > 0 and big > small:
        slant = (big - small) / 2.0 / math.sin(math.radians(angle) / 2.0)
        for c, (l, r) in zip(centers, walls):
            for top_x, bot_x in ((c - _HALF_BIG, l), (c + _HALF_BIG, r)):
                a, b = P(top_x, a_top), P(bot_x, cone_bot)
                out = g.left(g.unit(g.sub(b, a)))
                if g.dot(out, (top_x - c, 0.0)) < 0:                   # 往孔外那一侧让开
                    out = g.mul(out, -1.0)
                base = g.add(g.mul(g.add(a, b), 0.5), g.mul(out, 215.0 * s))
                dims.append(Dim("aligned", a, b, base, value=slant, h=h_mid, scale=g.dist(a, b) / slant))
    for d in dims:
        emit.add_dim(doc, msp, d, std)
        extra_dims.append(d)

    # 字与引线
    lab_h = std.n("text.label_h")
    dim_row = std.line("dim")
    mid_x = (_LITE_X0 + _LITE_X1) / 2.0
    outer, inner = _face(std.s("notes.outer")), _face(std.s("notes.inner"))
    if outer:
        emit.add_text(msp, outer, P(mid_x, a_top + 123.0), lab_h * 2.0, std, align="CENTER")
    if inner:
        emit.add_text(msp, inner, P(mid_x, b_bot - 405.0), lab_h * 2.0, std, align="CENTER")
    note = std.s("notes.countersink")
    if note:
        for c, way in ((centers[0], -1.0), (centers[1], 1.0)):
            tip = P(c + way * (_HALF_BIG + 37.0), a_top + 65.0)
            end = P(c + way * (_HALF_BIG + 320.0), a_top + 228.0)
            msp.add_lwpolyline([tip, end], dxfattribs=dict(dim_row))
            emit.add_text(msp, note, (end[0] + way * lab_h * 0.3, end[1] - lab_h * 0.2), lab_h, std,
                          align="LEFT" if way > 0 else "RIGHT")
    for key, y, ty in (("A", a_top - 20.0, a_top + 78.0), ("B", b_top - 66.0, b_top - 63.0)):
        word = labels.get(key, "")
        if not word:
            continue
        tip = P(_LITE_X1 - _BEVEL + 20.0, y)
        end = P(_LITE_X1 + 200.0, ty)
        msp.add_lwpolyline([tip, end], dxfattribs=dict(dim_row))
        emit.add_text(msp, word, (end[0] + lab_h * 0.3, end[1] - lab_h * 0.4), lab_h, std)
    return fw, fh

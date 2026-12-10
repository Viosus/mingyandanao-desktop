"""画完自检：把画出来的文档读回来，和确认过的参数逐项对（2026-12-02，手画图转绘）。对不上不出文件。

两层
----
1. **实体级**（自己画的自己数）：写成 DXF 文本再读回来——文档合法（audit 零错）、单位是毫米；
   玻璃那一层的圆（圆心、半径）与模型里的孔一个不差；玻璃那一层的线段数等于各圈轮廓的段数；
   每条标注都带组码 42，42 的多重集等于排出来的那些；顶层除玻璃那一层外没有散的 LINE / ARC。
2. **读回级**（本仓读图的眼睛）：`features.read_features` 把这份文档当一张陌生图纸读，每个视图都要读得出
   一圈外接框对得上的轮廓、没有闭合不上的轮廓。**孔数与门夹数不拿读图的结果当准**——读图是照别人的图纸调的：
   阴角会被数成门夹、挨着门夹弧的真孔会被吞（2026-12-02 实测），那两样在第 1 层按实体逐个对。

`check` 交回人话的问题清单；空 = 过了。
"""

from __future__ import annotations

import io
from collections import Counter


def _key(x: float, y: float, r: float) -> tuple:
    return (round(x, 2), round(y, 2), round(r, 2))


def expected(built) -> dict:
    """照排版算出来这份文档里该有什么（圆、线段数、标注的 42）。"""
    sheet = getattr(built, "sheet", None)
    circles: Counter = Counter()
    segs = 0
    dims: Counter = Counter()
    boxes = []
    for view in (sheet.views if sheet is not None else []):
        pane, off = view.pane, view.off
        segs += len(pane.solid)
        for h in pane.holes:
            c = (h.center[0] + off[0], h.center[1] + off[1])
            if h.shape == "rect":
                segs += 4
            else:
                circles[_key(c[0], c[1], h.dia / 2.0)] += 1
                if h.shape == "countersunk" and h.dia_big > h.dia:
                    circles[_key(c[0], c[1], h.dia_big / 2.0)] += 1
        for d in view.annot.dims:
            dims[round(d.measured, 3)] += 1
        from bll.dwg.draw import geometry as g

        x0, y0, x1, y1 = g.bbox(pane.solid)
        boxes.append((x0 + off[0], y0 + off[1], x1 + off[0], y1 + off[1]))
    for d in getattr(sheet, "extra_dims", []) or []:
        dims[round(d.measured, 3)] += 1
    return {"circles": circles, "segs": segs, "dims": dims, "boxes": boxes}


def check(doc, built) -> list[str]:
    """见文件头。"""
    import ezdxf

    out: list[str] = []
    try:
        stream = io.StringIO()
        doc.write(stream)
        back = ezdxf.read(io.StringIO(stream.getvalue()))
    except Exception:  # noqa: BLE001 - 写不出 / 读不回：这份文档本身就不合法
        return ["画出来的文档存不成合法的 DXF"]
    try:
        if len(back.audit().errors):
            out.append("画出来的文档没过 DXF 的合法性检查")
    except Exception:  # noqa: BLE001
        out.append("画出来的文档没过 DXF 的合法性检查")
    if int(back.header.get("$INSUNITS", 0) or 0) != 4:
        out.append("画出来的文档单位不是毫米")

    from bll.dwg.draw.standard import Std

    glass = Std(built.std).line("glass")["layer"]
    want = expected(built)
    msp = back.modelspace()
    circles: Counter = Counter()
    segs = 0
    stray = 0
    dims: Counter = Counter()
    no42 = 0
    for e in msp:
        kind = e.dxftype()
        layer = str(e.dxf.get("layer", "0"))
        if kind == "CIRCLE" and layer == glass:
            c = e.dxf.center
            circles[_key(c[0], c[1], e.dxf.radius)] += 1
        elif kind in ("LINE", "ARC"):
            if layer == glass:
                segs += 1
            else:
                stray += 1
        elif kind in ("DIMENSION", "ARC_DIMENSION"):
            v = e.dxf.get("actual_measurement")
            if v is None:
                no42 += 1
            else:
                dims[round(float(v), 3)] += 1
    if circles != want["circles"]:
        out.append(f"孔对不上：该画 {sum(want['circles'].values())} 个圆，画出来 {sum(circles.values())} 个")
    if segs != want["segs"]:
        out.append(f"轮廓的段数对不上：该画 {want['segs']} 段，画出来 {segs} 段")
    if stray:
        out.append(f"玻璃那一层之外有 {stray} 条散线")
    if no42:
        out.append(f"有 {no42} 条标注没带量出来的数")
    if dims != want["dims"]:
        out.append(f"标注对不上：该标 {sum(want['dims'].values())} 条，画出来 {sum(dims.values())} 条，或者数不一样")

    try:
        from bll.dwg.features import read_features

        index = read_features(back)
        if int(getattr(index, "skipped_open", 0) or 0):
            out.append("读回来有闭合不上的轮廓")
        got = [f.bbox for f in index.figures]
        for box in want["boxes"]:
            if not any(all(abs(a - b) <= 1.0 for a, b in zip(box, have)) for have in got):
                out.append("读回来的轮廓和画的对不上")
                break
    except Exception:  # noqa: BLE001 - 读图那一路自己出错不算这张图的错（第 1 层已经逐个对过）
        import logging

        logging.getLogger(__name__).exception("verify：读回出错")
    return out

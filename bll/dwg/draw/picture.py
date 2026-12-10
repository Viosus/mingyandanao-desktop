"""把一份内存里的图纸文档收成一张「画」：几条线、几块填充，带颜色与线宽（2026-12-02，手画图转绘）。

确认窗的实时预览与设置页「绘图标准」的示例图画的是**真文档**——和落盘的那一份是同一次 `draw.to_doc` 的产物，
不另写一套几何。这里把文档经 `to_pdf.record_doc` 录一遍，再让 `to_pdf.paint` 画到一块只记不画的「画布」上
（长得像 reportlab 画布的那几个方法），交回一份与界面无关的数据；界面那边（`ui/widgets/cad_preview.py`）拿 QPainter 画。

坐标是图纸自己的毫米坐标（y 朝上），`box` 是外接框。线宽是毫米（图层 / 标注样式里写的那个），界面按它分粗细。

零 Qt。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Tuple

Pt = Tuple[float, float]          # 运行时算的那一行：Python 3.8 上不能写 `tuple[...]`


@dataclass
class Stroke:
    pts: list[Pt]
    rgb: tuple[int, int, int]
    lw: float                    # 毫米


@dataclass
class Fill:
    rings: list[list[Pt]]        # 外圈与洞一起，奇偶规则
    rgb: tuple[int, int, int]


@dataclass
class Picture:
    strokes: list[Stroke] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)

    @property
    def empty(self) -> bool:
        return not self.strokes and not self.fills


class _Trace:
    """一条路径（reportlab 的 `beginPath()` 交回的那种对象的替身）。"""

    def __init__(self) -> None:
        self.rings: list[list[Pt]] = []

    def moveTo(self, x, y) -> None:  # noqa: N802 - reportlab 的方法名
        self.rings.append([(float(x), float(y))])

    def lineTo(self, x, y) -> None:  # noqa: N802
        self.rings[-1].append((float(x), float(y)))

    def close(self) -> None:
        if self.rings and self.rings[-1] and self.rings[-1][0] != self.rings[-1][-1]:
            self.rings[-1].append(self.rings[-1][0])


class _Tape:
    """只记不画的画布：`to_pdf.paint` 当它是 reportlab 的画布来用。"""

    def __init__(self, out: Picture) -> None:
        self.out = out
        self.rgb = (0, 0, 0)
        self.lw = 0.0

    def setStrokeColorRGB(self, r, g, b) -> None:  # noqa: N802
        self.rgb = (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))

    def setFillColorRGB(self, r, g, b) -> None:  # noqa: N802
        self.setStrokeColorRGB(r, g, b)

    def setLineWidth(self, w) -> None:  # noqa: N802
        self.lw = float(w) * 25.4 / 72.0          # `_Canvas` 给的是点，换回毫米

    def line(self, x1, y1, x2, y2) -> None:
        self.out.strokes.append(Stroke([(float(x1), float(y1)), (float(x2), float(y2))], self.rgb, self.lw))

    def circle(self, x, y, r, stroke=0, fill=1) -> None:
        return                                     # 点（POINT）不画：预览里没有用

    def beginPath(self) -> _Trace:  # noqa: N802
        return _Trace()

    def drawPath(self, p: _Trace, stroke=1, fill=0, fillMode=None) -> None:  # noqa: N802, N803
        if fill:
            rings = [r for r in p.rings if len(r) >= 3]
            if rings:
                self.out.fills.append(Fill(rings, self.rgb))
            return
        for ring in p.rings:
            if len(ring) >= 2:
                self.out.strokes.append(Stroke(ring, self.rgb, self.lw))


def picture_of(doc) -> Picture:
    """一份内存里的 ezdxf 文档 → 一张画。**会改交进来的这份文档**（换中文字体），所以交的应是只为画图建的那一份。
    画不出来抛原样的异常，调用方自己说人话。"""
    from bll.dwg import to_pdf

    player = to_pdf.record_doc(doc, color=True)
    out = Picture()
    box = player.bbox()
    if not box.has_data:
        return out
    out.box = (float(box.extmin.x), float(box.extmin.y), float(box.extmax.x), float(box.extmax.y))
    w, h = out.box[2] - out.box[0], out.box[3] - out.box[1]
    to_pdf.paint(_Tape(out), player, to_pdf.PageFit(w, h, 1.0, 0.0, 0.0))
    return out

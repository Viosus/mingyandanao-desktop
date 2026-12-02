"""一排控件：放得下就一行，放不下折行（2026-12-02）。

由来：claude-af 在 Win7 那套上量出来、用户拍板「现在就需要改」——套上真样式表之后，好几页的最窄宽度比工作区下限 600 宽：
资源页进了文件夹（合同预览那一行版式下拉、自动报价、表名、空着 N 格、四颗键排成一行，要 967）、AI审单那一排七颗分组键（920）、
Excel 页顶上那一行（902）、交付页四颗导出键（572 + 页边）、设置页「CAD 通道」三颗键与「外观」字体下拉。一排写死的横排
（QHBoxLayout）最窄 = 各项最窄之和，项一多就顶穿下限；一开明言AI，工作区只剩一半，页面被自己的最窄宽度撑出去、三栏互压
（2026-09-16 那次同一个病）。原先那几条半屏用例不套应用样式表，量的是离屏缺省字体，所以一直是绿的。

这一排的最窄宽度 = 最宽的那一项（不是加起来），宽度够时照旧一行，不够就往下折。规矩：
- `add_stretch()` 之后加的是**靠右的那一组**（原先横排里 addStretch 后面那几颗键）：和前面放在同一行放得下就靠右摆在这一行，
  放不下另起一行、照旧靠右；
- 藏着的项不占地方（也不多算一个间隔）；
- 一项的宽度 = 它想要的宽度，但不超过这一行能给的、不小于它自己的最窄宽度——所以给版式下拉这种设一个小的 `setMinimumWidth`，
  窄的时候它跟着缩、末尾省略，宽的时候照样摆全；
- `addWidget(w, stretch=1)` 的项是**能缩的**（一行灰字那种）：排行时按它的最窄宽度算，先缩它、缩到底还放不下才折行；
  排好之后这一行剩下的地方给它，最多给到它想要的宽度（原先横排里它带着 stretch 把右边的键推到最右，现在照样）；
- 同一行里各项竖着居中（键、下拉、勾选框高矮不一）。

接口照 QHBoxLayout 的几个常用名字：`addWidget(w, stretch=0, alignment=None)`（alignment 收下不用，各项一律竖着居中）、`addStretch()`，
换掉原先的横排只改建它那一行。PySide2 / PySide6 通用（Win7 那套是 Python 3.8）。
"""

from __future__ import annotations

from typing import Any, List, Optional, Tuple

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QWidget


class WrapRow(QLayout):
    """放不下就折行的一排；`add_stretch()` 之后的项靠右。"""

    def __init__(self, parent: Optional[QWidget] = None, *, spacing: int = 6, line_spacing: Optional[int] = None) -> None:
        super().__init__(parent)
        self._items: List[Any] = []
        #: 与 `_items` 一一对应：这一项能不能缩（`addWidget(..., stretch>0)`）
        self._elastic: List[bool] = []
        self._split: Optional[int] = None
        self._gap = int(spacing)
        self._vgap = int(spacing if line_spacing is None else line_spacing)
        self.setContentsMargins(0, 0, 0, 0)

    # ---- QLayout 的那几个 ----

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)
        self._elastic.append(False)

    def addWidget(self, widget, stretch: int = 0, alignment=None) -> None:  # noqa: N802, ARG002 - 同 QHBoxLayout 的签名
        super().addWidget(widget)
        if stretch and self._items:
            self._elastic[-1] = True

    def addStretch(self, stretch: int = 0) -> None:  # noqa: N802, ARG002 - 同 QHBoxLayout 的名字
        self.add_stretch()

    def add_stretch(self) -> None:
        """之后加的项靠右（只认第一次）。"""
        if self._split is None:
            self._split = len(self._items)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):  # noqa: N802
        if not 0 <= index < len(self._items):
            return None
        if self._split is not None and index < self._split:
            self._split -= 1
        self._elastic.pop(index)
        return self._items.pop(index)

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation.Horizontal

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize(0, 0)
        for item in self._shown():
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def sizeHint(self) -> QSize:  # noqa: N802
        shown = self._shown()
        width = sum(item.sizeHint().width() for item in shown) + self._gap * max(0, len(shown) - 1)
        height = max([item.sizeHint().height() for item in shown] or [0])
        m = self.contentsMargins()
        return QSize(width + m.left() + m.right(), height + m.top() + m.bottom())

    # ---- 摆 ----

    def _shown(self) -> List[Any]:
        return [item for item in self._items if not item.isEmpty()]

    def _parts(self) -> Tuple[List[Tuple[Any, bool]], List[Tuple[Any, bool]]]:
        split = len(self._items) if self._split is None else self._split
        pairs = list(zip(self._items, self._elastic))
        lead = [(item, el) for item, el in pairs[:split] if not item.isEmpty()]
        trail = [(item, el) for item, el in pairs[split:] if not item.isEmpty()]
        return lead, trail

    def _arrange(self, rect: QRect, *, apply: bool) -> int:
        m = self.contentsMargins()
        x0 = rect.x() + m.left()
        avail = max(1, rect.width() - m.left() - m.right())

        def width_of(item, elastic: bool) -> int:
            low = item.minimumSize().width()
            return low if elastic else max(low, min(item.sizeHint().width(), avail))

        def span(group) -> int:
            return sum(w for _, w, _ in group) + self._gap * max(0, len(group) - 1)

        def flow(pairs) -> List[List[Tuple[Any, int, bool]]]:
            rows: List[List[Tuple[Any, int, bool]]] = []
            cur: List[Tuple[Any, int, bool]] = []
            for item, elastic in pairs:
                w = width_of(item, elastic)
                if cur and span(cur) + self._gap + w > avail:
                    rows.append(cur)
                    cur = []
                cur.append((item, w, elastic))
            if cur:
                rows.append(cur)
            return rows

        # 每一行：(靠左的一组, 靠右的一组)，组里是 (项, 宽, 能不能缩)
        lead, trail = self._parts()
        lines = [(row, []) for row in flow(lead)]
        if trail:
            tail = [(item, width_of(item, el), el) for item, el in trail]
            if lines and span(lines[-1][0]) + self._gap + span(tail) <= avail:
                lines[-1] = (lines[-1][0], tail)          # 整组靠右摆在最后一行
            elif span(tail) <= avail or not lines:
                lines.extend(([], row) for row in flow(trail))   # 整组另起一行（一行放不下再折）
            else:
                # 一行都放不下这一组：先把最后一行剩下的地方用上，再往下折——少占一行高（页面竖着也紧）；
                # 这时那一行里能缩的项按它想要的宽度算（不为了多塞一颗键把那格灰字挤成三个字）
                last, shared, k = lines[-1][0], [], 0
                full = [(item, max(w, min(item.sizeHint().width(), avail)) if el else w, el) for item, w, el in last]
                while k < len(tail) and span(full) + self._gap + span(shared + [tail[k]]) <= avail:
                    shared.append(tail[k])
                    k += 1
                lines[-1] = (last, shared)
                rest = [(item, el) for item, _, el in tail[k:]]
                lines.extend(([], row) for row in flow(rest))
        # 能缩的项：这一行排好之后剩下的地方给它，最多给到它想要的宽度
        for left, right_group in lines:
            spare = avail - span(left) - (self._gap + span(right_group) if left and right_group else span(right_group))
            for group in (left, right_group):
                for k, (item, w, elastic) in enumerate(group):
                    if elastic and spare > 0:
                        grow = min(spare, max(0, item.sizeHint().width() - w))
                        group[k] = (item, w + grow, elastic)
                        spare -= grow

        y = rect.y() + m.top()
        right = x0 + avail
        for i, (left, right_group) in enumerate(lines):
            line_h = max(item.sizeHint().height() for item, _, _ in left + right_group)
            if apply:
                x = x0
                for item, w, _ in left:
                    h = item.sizeHint().height()
                    item.setGeometry(QRect(QPoint(x, y + (line_h - h) // 2), QSize(w, h)))
                    x += w + self._gap
                x = right - span(right_group)
                for item, w, _ in right_group:
                    h = item.sizeHint().height()
                    item.setGeometry(QRect(QPoint(x, y + (line_h - h) // 2), QSize(w, h)))
                    x += w + self._gap
            y += line_h + (self._vgap if i < len(lines) - 1 else 0)
        return y - rect.y() + m.bottom()

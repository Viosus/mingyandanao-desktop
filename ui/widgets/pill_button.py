"""两头半圆的描边键（2026-10-26 用户：资源页文件夹那一行的「信息收集完全」「做成圆形按键，蓝框白底蓝字，可以大一点」）。

为什么是画出来的、不是 QSS 的 border-radius：两头要一直是半圆，圆角就得等于高的一半；QSS 里的 border-radius
不随字号缩放（`loader._scale_px` 只缩 font-size 与 min/max-height），字号调到「大」时高长了、圆角还是原来那个数，
两头就成了圆角矩形。这里高、留白、字号都按 `T.px` 现算，圆角恒等于高的一半。

样子：底 `bg.card`（浅色主题下是白的）、1.5px 的 `accent.primary` 边、字 `accent.primary`；有键盘焦点时边加粗一倍
（底不铺色）；悬停铺 `accent.soft`，
按下铺 `bg.active`、字往下沉一格（`press_feedback.press_offset`，底不动）；灰着的时候边与字换成 `border.ctrl` /
`text.faint`——灰着不说为什么（铁律 12），但得看得出点不动。颜色画的时候现取（换主题只重抛光 QSS）。

仍是 QPushButton：`text()` 就是名字（读屏、用例、铁律 5 的扫描都认它），`clicked` / `setEnabled` 照旧。
纯界面元素，零 IO。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QPushButton, QSizePolicy, QWidget

from bll.widgets.theme import T
from ui.widgets.line_icons import token_color
from ui.widgets.press_feedback import press_offset

#: 高、左右留白、字号、边宽（像素，字号 1.0 时的基准）
HEIGHT_PX = 44
PAD_PX = 26
TEXT_PX = 16
BORDER_PX = 1.5


class PillButton(QPushButton):
    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("pillButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._hover = False

    # ---------------------------------------------------------------- 尺寸

    def text_font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(max(10, int(T.px(TEXT_PX))))
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = QFontMetrics(self.text_font())
        return QSize(fm.horizontalAdvance(self.text()) + 2 * int(T.px(PAD_PX)), int(T.px(HEIGHT_PX)))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    def radius(self) -> float:
        """圆角半径：恒等于高的一半（两头是半圆）。"""
        return self.height() / 2.0

    # ---------------------------------------------------------------- 悬停

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() in (QEvent.Type.EnabledChange, QEvent.Type.FontChange):
            self.updateGeometry()
            self.update()
        super().changeEvent(event)

    # ---------------------------------------------------------------- 画

    def colors(self) -> tuple:
        """(底, 边, 字) 此刻的颜色 token。"""
        if not self.isEnabled():
            return "bg.card", "border.ctrl", "text.faint"
        if self.isDown():
            return "bg.active", "accent.primary", "accent.primary"
        if self._hover:
            return "accent.soft", "accent.primary", "accent.primary"
        return "bg.card", "accent.primary", "accent.primary"

    def border_width(self) -> float:
        """边宽：有键盘焦点时加粗一倍（底照旧白——用户要的是「白底」，焦点不铺色）。"""
        width = max(1.0, float(T.px(BORDER_PX)))
        return width * 2 if self.hasFocus() and self.isEnabled() else width

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            fill, edge, ink = self.colors()
            width = self.border_width()
            half = width / 2.0
            r = QRectF(self.rect()).adjusted(half, half, -half, -half)
            radius = r.height() / 2.0
            painter.setPen(QPen(token_color(edge), width))
            painter.setBrush(token_color(fill))
            painter.drawRoundedRect(r, radius, radius)
            painter.translate(0, press_offset(self))
            painter.setFont(self.text_font())
            painter.setPen(token_color(ink))
            fm = painter.fontMetrics()
            pad = float(T.px(PAD_PX)) / 2.0
            avail = max(1, int(r.width() - 2 * pad))
            painter.drawText(r, int(Qt.AlignmentFlag.AlignCenter),
                             fm.elidedText(self.text(), Qt.TextElideMode.ElideRight, avail))
        finally:
            painter.end()

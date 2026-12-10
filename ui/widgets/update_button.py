"""标题栏右边那颗「更新到 X」（2026-11-26 用户：「很多用户反映自动更新的提示不明显，或者根本就没有自动更新」）。

原先有新版本只有启动 30 秒后弹的那一窗：人点了「稍后」、或那一窗压在别的程序后面没看见，界面上就再没有一处说
还有新版本（底栏那句几秒就没了、关于页那一行要自己去翻）。这颗键只要知道服务器上有更新的版本就一直摆着，
三种样子（字由 `activity/update_controller.py` 给，这里只画）：

- 「更新到 1.22.0」——点它下载（点这一下就是人同意，不再问一遍）；
- 「正在下载 37%」——底边一条主色从左往右走；
- 「安装 1.22.0」——下好了，点它走退出那道闸门去装。

画出来的：实心主色两头半圆（`accent.primary` 底、`text.inverse` 字，同主按钮那一身），下载时底换成
`accent.soft`、字换成 `accent.primary`、底边一条主色走进度。高、留白、字号按 `T.px` 现算，圆角恒等于高的一半（同 `pill_button` 的道理：
QSS 的 border-radius 不随字号缩放）。颜色画的时候现取（换主题只重抛光 QSS）。

仍是 QPushButton：`text()` 就是名字（读屏、用例、铁律 5 / 12 的扫描都认它）。纯界面元素，零 IO。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QPushButton, QSizePolicy, QWidget

from bll.widgets.theme import T
from ui.widgets.line_icons import token_color
from ui.widgets.press_feedback import press_offset

#: 高、左右留白、字号（像素，字号 1.0 时的基准）；标题栏 44 高，这颗落在正中
HEIGHT_PX = 30
PAD_PX = 14
TEXT_PX = 14


class UpdateButton(QPushButton):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("", parent)
        self.setObjectName("updateButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)        # 标题栏里的键都不抢键盘焦点
        self._hover = False
        #: 下载走到几分之几；None = 不在下载
        self._fraction = None
        # 按下的波纹：标题栏不在任何页面的 `wire_button_cursors` 射程里（同 ContentHeader 自己接）
        from ui.widgets import press_feedback

        press_feedback.attach(self)
        self.hide()

    # ---------------------------------------------------------------- 状态

    def show_text(self, text: str, fraction: float | None = None) -> None:
        """摆出来：名字 + （下载时）进度。"""
        self._fraction = None if fraction is None else max(0.0, min(1.0, float(fraction)))
        if text != self.text():
            self.setText(text)
            self.setAccessibleName(text)
            self.updateGeometry()
        self.update()
        self.show()

    def fraction(self) -> float | None:
        return self._fraction

    # ---------------------------------------------------------------- 尺寸

    def text_font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(max(10, int(T.px(TEXT_PX))))
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = QFontMetrics(self.text_font())
        # 宽按「正在下载 100%」与名字里长的那个算：下载时字一变宽，标题栏不跟着一跳一跳
        widest = max(fm.horizontalAdvance(self.text()), fm.horizontalAdvance("正在下载 100%"))
        return QSize(widest + 2 * int(T.px(PAD_PX)), int(T.px(HEIGHT_PX)))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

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
        if event.type() == QEvent.Type.FontChange:
            self.updateGeometry()
            self.update()
        super().changeEvent(event)

    # ---------------------------------------------------------------- 画

    def colors(self) -> tuple:
        """(底, 字) 此刻的颜色 token。下载时底是没走到那一截的颜色，走到的那一截另铺主色。"""
        if self._fraction is not None:
            return "accent.soft", "accent.primary"
        if self.isDown():
            return "accent.primary|darken", "text.inverse"
        return "accent.primary", "text.inverse"

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            fill, ink = self.colors()
            r = QRectF(self.rect())
            radius = r.height() / 2.0
            shape = QPainterPath()
            shape.addRoundedRect(r, radius, radius)
            painter.setPen(Qt.PenStyle.NoPen)
            base = token_color(fill.split("|", 1)[0])
            if fill.endswith("|darken"):
                base = base.darker(115)
            elif self._hover and self._fraction is None:
                base = base.lighter(112)
            painter.fillPath(shape, base)
            if self._fraction is not None:
                # 下载时底是浅色：描一圈主色边，标题栏的灰底上看得出这颗键的轮廓
                edge = max(1.0, float(T.px(1)))
                painter.setPen(QPen(token_color("accent.primary"), edge))
                half = edge / 2.0
                inner = r.adjusted(half, half, -half, -half)
                painter.drawRoundedRect(inner, inner.height() / 2.0, inner.height() / 2.0)
                painter.setPen(Qt.PenStyle.NoPen)
            if self._fraction:
                # 走到的那一截：底边一条主色（不往字底下铺色，字压在 accent.soft 上的对比度不变）
                painter.save()
                painter.setClipPath(shape)
                bar = max(2.0, float(T.px(3)))
                done = QRectF(r.x(), r.bottom() - bar, r.width() * self._fraction, bar)
                painter.fillRect(done, token_color("accent.primary"))
                painter.restore()
            painter.translate(0, press_offset(self))
            painter.setFont(self.text_font())
            painter.setPen(token_color(ink))
            fm = painter.fontMetrics()
            avail = max(1, int(r.width() - 2 * float(T.px(PAD_PX)) / 2.0))
            painter.drawText(r, int(Qt.AlignmentFlag.AlignCenter),
                             fm.elidedText(self.text(), Qt.TextElideMode.ElideRight, avail))
        finally:
            painter.end()

"""首页「你还可以」的卡片（照抄得到1：浅底圆角卡，淡紫圆底里一枚线条图标，下面标题与一行灰字）。

整张卡是一颗按钮（可 Tab 到、回车 / 空格按），悬停描边提一档。画出来的，颜色现取主题。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QFont, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QWidget

from bll.widgets.theme import T
from ui.widgets.line_icons import paint_icon, token_color
from ui.widgets.press_feedback import press_offset


class QuickActionCard(QAbstractButton):
    def __init__(self, key: str, title: str, subtitle: str, icon: str,
                 parent: QWidget | None = None, *, tooltip: str = "") -> None:
        super().__init__(parent)
        self.key = key
        self._title = title
        self._subtitle = subtitle
        self._icon = icon
        self.setText(title)                      # 读屏与测试按名字取
        self.setObjectName("quickActionCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(T.px(104), T.px(92))
        self.setToolTip(tooltip or title)
        self.setAccessibleName(title)

    def subtitle(self) -> str:
        return self._subtitle

    def icon_name(self) -> str:
        return self._icon

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(128), T.px(92))

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            hover = self.underMouse() or self.hasFocus()
            painter.setPen(QPen(token_color("accent.primary" if hover else "border.ctrl"), 1.0))
            painter.setBrush(token_color("bg.hover" if self.isDown() else "bg.card"))
            painter.drawRoundedRect(r, T.px(8), T.px(8))
            # 按下去圆底、图标与两行字一起往下挪一格，卡的底不动（2026-09-26「按键会往里凹」）
            painter.translate(0, press_offset(self))

            d = float(T.px(34))
            circle = QRectF((self.width() - d) / 2, T.px(14), d, d)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(token_color("accent.soft"))
            painter.drawEllipse(circle)
            s = d * 0.52
            paint_icon(painter, QRectF(circle.center().x() - s / 2, circle.center().y() - s / 2,
                                       s, s), self._icon, token_color("accent.icon"),
                       stroke=max(1.2, s * 0.085))

            font = QFont(self.font())
            font.setPixelSize(max(10, T.px(13)))
            painter.setFont(font)
            painter.setPen(token_color("text.primary"))
            y = circle.bottom() + T.px(8)
            fm = painter.fontMetrics()
            painter.drawText(QRectF(4, y, self.width() - 8, fm.height()),
                             int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
                             fm.elidedText(self._title, Qt.TextElideMode.ElideRight, self.width() - 8))
            if self._subtitle:
                small = QFont(font)
                small.setPixelSize(max(9, T.px(11)))
                painter.setFont(small)
                painter.setPen(token_color("text.faint"))
                sfm = painter.fontMetrics()
                painter.drawText(QRectF(4, y + fm.height() + T.px(2), self.width() - 8, sfm.height()),
                                 int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
                                 sfm.elidedText(self._subtitle, Qt.TextElideMode.ElideRight,
                                                self.width() - 8))
        finally:
            painter.end()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        """回车也按（2026-09-24 对抗式复核 #9）：`QAbstractButton` 只认空格，文件头答应的
        「回车 / 空格按」原先只兑现了一半——卡能 Tab 到、画着焦点描边，按回车却没反应。
        按住不放的自动重复不算，免得一按跳好几次页。"""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.click()
            event.accept()
            return
        super().keyPressEvent(event)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class QuickActionRow(QWidget):
    """一排等宽的卡（得到那样撑满一行）。卡是谁、点了做什么由首页给。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(T.px(10))
        self.cards: list[QuickActionCard] = []

    def set_cards(self, cards) -> None:
        for card in self.cards:
            self._row.removeWidget(card)
            card.setParent(None)
            card.deleteLater()
        self.cards = list(cards)
        for card in self.cards:
            self._row.addWidget(card, stretch=1)

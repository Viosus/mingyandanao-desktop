"""首页「你还可以」的卡片（照抄得到1：浅底圆角卡，淡紫圆底里一枚线条图标，下面是名字）。

整张卡是一颗按钮（可 Tab 到、回车 / 空格按），悬停描边提一档。画出来的，颜色现取主题。

2026-09-28 铁律 12：名字下面那一行灰字（照抄得到的副标题）与悬停说明都删了，卡上只有名字；
圆底与名字那一块在卡里上下居中（少了一行字，不居中就头重脚轻）。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QFont, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QWidget

from bll.widgets.theme import T
from ui.widgets.line_icons import paint_icon, token_color
from ui.widgets.press_feedback import press_offset

#: 卡的最小尺寸 / 提示尺寸、圆底直径、图标占圆底的比例（≈30px）、圆底与名字之间的空、名字字号、一排卡之间的缝
#: （像素，随字号缩放前；2026-10-12 第 2 条由 104×92 / 128×92 / 34 / 0.52 / 8 / 13 / 10 放大）
MIN_W, MIN_H = 124, 120
HINT_W, HINT_H = 168, 136
CIRCLE_PX = 56
ICON_FRACTION = 0.54
GAP_PX = 10
TITLE_PX = 16
ROW_SPACING_PX = 12


class QuickActionCard(QAbstractButton):
    def __init__(self, key: str, title: str, icon: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        self._title = title
        self._icon = icon
        self.setText(title)                      # 读屏与测试按名字取
        self.setObjectName("quickActionCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # 2026-10-12 第 2 条（用户「图标起码变大 1.5 倍，尤其是“你还可以”的几个按键」）：卡 104×92 改成 124×120、
        # 提示尺寸 128×92 改成 168×136、圆底 34 改成 56、图标 ≈18 改成 ≈30、标题 13 改成 16。四张卡 4×124 + 3×12 + 首页边距 48 = 580 ≤ 600
        self.setMinimumSize(T.px(MIN_W), T.px(MIN_H))
        self.setAccessibleName(title)

    def icon_name(self) -> str:
        return self._icon

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(HINT_W), T.px(HINT_H))

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            enabled = self.isEnabled()
            if not enabled:
                painter.setOpacity(0.45)     # 灰着（2026-10-20：只看标过「信息收集完全」的文件夹的账号，「新建订单文件夹」那张）
            hover = enabled and (self.underMouse() or self.hasFocus())
            painter.setPen(QPen(token_color("accent.primary" if hover else "border.ctrl"), 1.0))
            painter.setBrush(token_color("bg.hover" if self.isDown() else "bg.card"))
            painter.drawRoundedRect(r, T.px(8), T.px(8))
            # 按下去圆底、图标与名字一起往下挪一格，卡的底不动（2026-09-26「按键会往里凹」）
            painter.translate(0, press_offset(self))

            font = QFont(self.font())
            font.setPixelSize(max(10, T.px(TITLE_PX)))
            painter.setFont(font)
            fm = painter.fontMetrics()
            d = float(T.px(CIRCLE_PX))
            gap = float(T.px(GAP_PX))
            # 圆底 + 名字那一块在卡里上下居中
            top = max(0.0, (self.height() - (d + gap + fm.height())) / 2)
            circle = QRectF((self.width() - d) / 2, top, d, d)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(token_color("accent.soft"))
            painter.drawEllipse(circle)
            s = d * ICON_FRACTION
            paint_icon(painter, QRectF(circle.center().x() - s / 2, circle.center().y() - s / 2,
                                       s, s), self._icon, token_color("accent.icon"),
                       stroke=max(1.6, s * 0.085))

            painter.setPen(token_color("text.primary"))
            y = circle.bottom() + gap
            painter.drawText(QRectF(4, y, self.width() - 8, fm.height()),
                             int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
                             fm.elidedText(self._title, Qt.TextElideMode.ElideRight, self.width() - 8))
        finally:
            painter.end()

    def changeEvent(self, event) -> None:  # noqa: N802
        """灰着 / 亮着换了要重画（画出来的卡，Qt 不替它换样子）。"""
        from PySide6.QtCore import QEvent

        if event.type() == QEvent.Type.EnabledChange:
            self.update()
        super().changeEvent(event)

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
        self._row.setSpacing(T.px(ROW_SPACING_PX))
        self.cards: list[QuickActionCard] = []

    def set_cards(self, cards) -> None:
        for card in self.cards:
            self._row.removeWidget(card)
            card.setParent(None)
            card.deleteLater()
        self.cards = list(cards)
        for card in self.cards:
            self._row.addWidget(card, stretch=1)

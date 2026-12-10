"""标题栏右边那颗「公告」（2026-12-07 用户：「每一次发版都必须在标题栏右上角发布更新公告」）。

摆在「更新到 X」左边，一直在。这一版的公告这个人还没看过时右上角挂一个红点（`set_unread(True)`），点它开公告窗
（`ui/widgets/release_notes_dialog.py`），看过红点就没了。读哪一份、谁看过在 `bll/release_notes.py`，这里只画。

画出来的：没有底，悬停 `bg.captionHover`、按下 `bg.captionPress`，字 `text.secondary`，两头半圆（圆角恒等于高的一半）；
红点 `state.error`。颜色画的时候现取（换主题只重抛光 QSS）。仍是 QPushButton：`text()` 就是名字「公告」（读屏、用例、
铁律 5 / 12 的扫描都认它）；红点是界面元素，不是字。纯界面，零 IO。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPainterPath
from PySide6.QtWidgets import QPushButton, QSizePolicy, QWidget

from bll.release_notes import BUTTON_NAME
from bll.widgets.theme import T
from ui.widgets.line_icons import token_color
from ui.widgets.press_feedback import press_offset

#: 高、左右留白、字号、红点直径（像素，字号 1.0 时的基准）；同标题栏里那颗更新键一样高
HEIGHT_PX = 30
PAD_PX = 12
TEXT_PX = 14
DOT_PX = 8


class NoticeButton(QPushButton):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(BUTTON_NAME, parent)
        self.setObjectName("noticeButton")
        self.setAccessibleName(BUTTON_NAME)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)        # 标题栏里的键都不抢键盘焦点
        self._hover = False
        self._unread = False
        from ui.widgets import press_feedback

        press_feedback.attach(self)

    # ---------------------------------------------------------------- 状态

    def set_unread(self, on: bool) -> None:
        if bool(on) != self._unread:
            self._unread = bool(on)
            self.update()

    def unread(self) -> bool:
        return self._unread

    # ---------------------------------------------------------------- 尺寸

    def text_font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(max(10, int(T.px(TEXT_PX))))
        return font

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = QFontMetrics(self.text_font())
        return QSize(fm.horizontalAdvance(self.text()) + 2 * int(T.px(PAD_PX)) + int(T.px(DOT_PX)),
                     int(T.px(HEIGHT_PX)))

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

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            r = QRectF(self.rect())
            radius = r.height() / 2.0
            fill = "bg.captionPress" if self.isDown() else ("bg.captionHover" if self._hover else "")
            if fill:
                shape = QPainterPath()
                shape.addRoundedRect(r, radius, radius)
                painter.fillPath(shape, token_color(fill))
            painter.setFont(self.text_font())
            painter.setPen(token_color("text.secondary"))
            dot = float(T.px(DOT_PX))
            text_rect = r.adjusted(0, 0, -dot, 0)
            dy = press_offset(self)
            painter.drawText(text_rect.translated(0, dy), Qt.AlignmentFlag.AlignCenter, self.text())
            if self._unread:
                fm = QFontMetrics(self.text_font())
                right = text_rect.center().x() + fm.horizontalAdvance(self.text()) / 2.0
                top = text_rect.center().y() - fm.ascent() / 2.0
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(token_color("state.error"))
                painter.drawEllipse(QPointF(right + dot * 0.55, top + dy), dot / 2.0, dot / 2.0)
        finally:
            painter.end()

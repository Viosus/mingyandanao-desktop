"""自绘的箭头：返回键旁边那一枚、侧栏边上那一枚（2026-09-23 用户点名要箭头）。

用户原话：「会话管理栏太隐蔽了，藏在左边完全没有图标提示，来一个经典的左侧边栏小箭头
做提示。以及很多界面根本没有返回上一步的箭头，只能用返回键」。

**为什么是画出来的、不是打一个字符**（铁律 5 的边界，别踩错）：
`tests/test_plain_text_ui.py` 扫的是控件的**文字**（text / placeholder / tooltip），
U+2190–U+21FF（箭头）与 U+25A0–U+25FF（几何图形）在那条护栏里，把箭头字符写进 `setText`
当场就红。而 2026-09-15 用户拍板「禁 emoji 继续，只放行界面元素」——`busy_spinner`
那个 QPainter 自绘的转圈就是判例。所以箭头走 QPainter：**它是界面元素，不是文案**。
反过来说，这个模块里一个箭头字符都不许出现，`setText` 一律留给中文。

两个出口：
- `arrow_icon(...)`：给按钮配一枚箭头图标（返回键就是「箭头 + 返回」两样都在）；
- `EdgeArrowTab`：贴着边缘那条窄条上的小箭头，本身就是开关。

颜色**每次画的时候现取主题**（`T.token`），不缓存——设置页换主题 / 换字号时
`refresh_style_tree` 只重抛光 QSS，缓存下来的位图不会跟着变色，那就成了浅色主题里
一枚看不见的浅灰箭头。
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QPushButton, QWidget

from bll.widgets.theme import T

#: 认得的方向。`left` 是返回与「收起侧栏」，`right` 是「展开侧栏」。
DIRECTIONS = ("left", "right", "up", "down")


def _chevron_path(box: QRectF, direction: str) -> QPainterPath:
    """一段折线（两笔，像书名号的半边），不是实心三角。

    折线比实心三角轻，摆在文字旁边不抢戏；而且线宽随字号走，放大时不会糊成一块。
    """
    cx, cy = box.center().x(), box.center().y()
    half_w, half_h = box.width() / 2.0, box.height() / 2.0
    if direction in ("left", "right"):
        tip = -half_w if direction == "left" else half_w
        path = QPainterPath(QPointF(cx - tip, cy - half_h))
        path.lineTo(QPointF(cx + tip, cy))
        path.lineTo(QPointF(cx - tip, cy + half_h))
    else:
        tip = -half_h if direction == "up" else half_h
        path = QPainterPath(QPointF(cx - half_w, cy - tip))
        path.lineTo(QPointF(cx, cy + tip))
        path.lineTo(QPointF(cx + half_w, cy - tip))
    return path


def paint_chevron(painter: QPainter, box: QRectF, direction: str, color: QColor,
                  width: float) -> None:
    """把一个折线箭头画进 `box`。调用方负责 save/restore。"""
    pen = QPen(color)
    pen.setWidthF(max(1.0, width))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(_chevron_path(box, direction))


def arrow_pixmap(direction: str = "left", *, size: int = 0, token: str = "text.secondary",
                 ratio: float = 1.0) -> QPixmap:
    """一枚箭头位图。`size` 留 0 = 跟着字号走（`T.px`）。"""
    if direction not in DIRECTIONS:
        direction = "left"
    side = int(size or T.px(14))
    side = max(8, side)
    pm = QPixmap(int(side * ratio), int(side * ratio))
    pm.setDevicePixelRatio(ratio if ratio > 0 else 1.0)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # 留白：箭头占中间六成，两边各两成——贴边画出来会被按钮的圆角啃掉一角
        inset = side * 0.28
        box = QRectF(inset, inset * 0.8, side - inset * 2, side - inset * 1.6)
        paint_chevron(painter, box, direction, QColor(_color(token)), side * 0.11)
    finally:
        painter.end()
    return pm


def arrow_icon(direction: str = "left", *, size: int = 0,
               token: str = "text.secondary") -> QIcon:
    """给按钮配的箭头图标。**现取主题色**，换主题后重新调一次即可。"""
    return QIcon(arrow_pixmap(direction, size=size, token=token))


def _color(token: str) -> str:
    try:
        return T.token(token)
    except (KeyError, AttributeError):      # 配错 token 不该让按钮画不出来
        return "#aab4c5"


class EdgeArrowTab(QPushButton):
    """贴着边缘那条窄条上的小箭头——「这儿有个侧栏，点我」。

    2026-09-23 之前这个位置是一条 10px 宽、**什么都不画**的透明触发带：鼠标扫过去才
    浮出一颗「会话」按钮。用户的话是「藏在左边完全没有图标提示」——一个没有任何提示的
    热区，等于只有知道它在那儿的人才找得到，也就是只有写它的人找得到。

    现在它自己是一颗按钮：常显、画着箭头、点一下开合，鼠标靠近照旧把会话列表浮出来
    （那条悬浮逻辑一个字没动，只是触发它的东西从此看得见）。
    """

    #: 点了这个箭头（开 / 合由调用方定，本控件不猜）
    toggled_by_click = Signal()

    def __init__(self, parent: QWidget | None = None, *, width: int = 0) -> None:
        super().__init__(parent)
        self.setObjectName("sidebarEdge")
        self.setFlat(True)
        self.setFixedWidth(max(8, int(width or T.px(14))))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._direction = "right"
        self.clicked.connect(self.toggled_by_click)
        self._sync_tip()

    def set_direction(self, direction: str) -> None:
        """箭头指哪边。侧栏收着时指「展开」的方向，开着时指「收起」的方向。"""
        if direction not in DIRECTIONS or direction == self._direction:
            return
        self._direction = direction
        self._sync_tip()
        self.update()

    def direction(self) -> str:
        return self._direction

    def _sync_tip(self) -> None:
        # 纯中文，不写箭头字符（铁律 5：tooltip 也在那条护栏的射程里）
        self.setToolTip("展开对话历史列表" if self._direction == "right"
                        else "收起对话历史列表")

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            side = float(self.width())
            # 竖向居中的一小段；条子本身的底色交给 QSS（#sidebarEdge），这里只画箭头
            box = QRectF(side * 0.3, self.height() / 2 - side * 0.34,
                         side * 0.4, side * 0.68)
            token = "accent.primary" if self.underMouse() else "text.secondary"
            paint_chevron(painter, box, self._direction, QColor(_color(token)),
                          max(1.4, side * 0.13))
        finally:
            painter.end()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()                       # 悬停提亮：画出来的东西得自己重画
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)

"""自绘的箭头：返回键旁边那一枚（2026-09-23 用户点名要箭头）。

用户原话：「很多界面根本没有返回上一步的箭头，只能用返回键」。

**为什么是画出来的、不是打一个字符**（铁律 5 的边界，别踩错）：
`tests/test_plain_text_ui.py` 扫的是控件的**文字**（text / placeholder / tooltip），
U+2190–U+21FF（箭头）与 U+25A0–U+25FF（几何图形）在那条护栏里，把箭头字符写进 `setText`
当场就红。而 2026-09-15 用户拍板「禁 emoji 继续，只放行界面元素」——`busy_spinner`
那个 QPainter 自绘的转圈就是判例。所以箭头走 QPainter：**它是界面元素，不是文案**。
反过来说，这个模块里一个箭头字符都不许出现，`setText` 一律留给中文。

出口：`arrow_icon(...)` / `arrow_pixmap(...)`——给按钮配一枚箭头图标（返回键就是
「箭头 + 返回」两样都在）；`paint_chevron(...)` 是底下那一笔，自绘控件可以直接调。

**`EdgeArrowTab` 已删（2026-09-26）**：它是对话页最左边缘那条带子上的小箭头（同一天用户
「会话管理栏太隐蔽了……来一个经典的左侧边栏小箭头做提示」），而 2026-09-26 用户拍板
「对话历史的展开放到 ai 会话的右边」——列表进了消息流右边那一列，开关只剩面板头的
「对话历史」，左边缘那条带子整个退役，这枚箭头随之没有了宿主。

颜色**每次画的时候现取主题**（`T.token`），不缓存——设置页换主题 / 换字号时
`refresh_style_tree` 只重抛光 QSS，缓存下来的位图不会跟着变色，那就成了浅色主题里
一枚看不见的浅灰箭头。
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from bll.widgets.theme import T

#: 认得的方向。`left` 是返回键那一枚；四个都画得出来，给自绘控件留着。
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
    side = int(size or T.icon_px(14))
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

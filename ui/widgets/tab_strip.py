"""内容区顶上那排浏览器式的页签（2026-09-27 用户：「现在没有浏览器式的标签页系统，加一个」）。

**一页一签（用户拍板）**：页面仍是单例——`MainWindow._pages` 里每种页面只有一份控件，开过的页
在这排里各得一个页签，点一下就切过去，能关；页面的状态天然保得住（切走的时候控件只是藏在栈里，
什么都不销毁）。**不做多实例**：一份「资源」页开两签，两份「当前单」对不上是迟早的事
（同 `page_window.py` 那条「把页面控件搬家，不是新建一份」）。明言AI 不进这排——它占满工作区时
这条顶栏本来就藏着。

这个模块只管**画与点**，一件业务都不做：谁开着、谁是当前、关掉之后落在哪一页，全在
`activity/main_window.py`（`_open_tabs` / `close_tab` / `_sync_tabs`）；这里 `set_tabs` 给什么就摆什么。

**页签是画出来的按钮，不是带字的 QPushButton**：
- 铁律 5 扫的是控件的**文字**（text / placeholder / tooltip / accessibleName），标题放在
  `accessibleName` 与 tooltip 里（读屏与悬停都说得出是哪一页），按钮上不 `setText`；
- 右边那枚关闭标是 `line_icons.paint_icon(..., "close", ...)` 画的，**绝不打一个「×」字符**
  （象形字符进了文字就是违反铁律 5，`tests/test_tab_strip_offscreen.py` 扫着）；
- 标题在 `T.px(56)`（最窄）与 `T.px(140)`（最宽）之间按需要的宽度定，放不下的从右边省略；
- 悬停 `bg.hover`、按下 `bg.active`、当前 `bg.active` + 底边一道 `accent.primary`；
  按下去标题与关闭标往下挪一格（`press_feedback.press_offset`，底不动），
  颜色画的时候现取（换主题只重抛光 QSS，缓存的颜色不会跟着变——同 `arrow_marks`）；
- 关闭标的命中矩形在 `mouseReleaseEvent` 里认：按在标上、松在标上才算关，
  按在标上就不走 `QAbstractButton` 那一套（不会顺带把页签「点亮」）。中键松开也关（浏览器的习惯）。

- 悬停在关闭标上说的是「关掉「X」页签（中键也可以）」，签的别处才是签本身那句（`_TabButton.event`
  按 QHelpEvent 的位置分，同一颗按钮两句话；`tooltip_at` 给用例问）。

**放不下就横向滚，不换行、不缩到看不清**：页签按自己的宽度一个挨一个摆（不进布局，`_relayout`
按 `_offset` 挪），总宽超过这排时 `_offset` 往右滚；`set_current` 与 resize 之后都保证当前那一签
整个露着（`ensure_visible`）。滚轮横着滚。这排的 `minimumSizeHint` 只有一签那么窄——
工作区 600px 的下限（`_WORK_MIN_W`）不许被八个页签顶大。
**被裁掉的那一侧要看得出来还有签**（2026-09-27 复核）：哪一侧有被遮住的签，那一侧边缘就贴一小块
`_EdgeZone`——盖住底下那半截签、画一枚折线箭头（`line_icons` 的 chevron-left / right，画的、
不是字符），点一下往那边滚一签（`scroll_edge`）；两侧都露得全就一块都不摆。`ensure_visible`
给这两块让出地方，当前那一签不会有半截压在箭头底下。

每次重建完页签 `press_feedback.attach(self)` 一次（按下有波纹；`attach` 重复调无害）。
纯界面元素，不读库、不联网。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QToolTip, QWidget

from bll.widgets.theme import RADIUS, T
from ui.widgets import press_feedback
from ui.widgets.line_icons import paint_icon, token_color

#: 一签最窄 / 最宽（字号 1.0 时的基准，实际按 `T.px`）
TAB_MIN_W = 56
TAB_MAX_W = 140
#: 一签多高（内容区顶栏 36px 减上边距 4 之后剩 32，留 2px 呼吸）
TAB_H = 28
#: 标题左边留白 / 关闭标右边留白 / 标题与关闭标之间的缝
PAD_L = 10
PAD_R = 6
GAP = 6
#: 关闭标命中区的边长（图标画在它中间 50%）
CLOSE_SIDE = 16
#: 「开在单独窗口里」那枚小标的边长
MARK_SIDE = 13
#: 两签之间的缝
SPACING = 3
#: 页签状态：空串 = 普通；"window" = 这一页开在单独的窗口里
STATE_WINDOW = "window"
#: 滚轮一格滚多远（字号 1.0 时的基准）
WHEEL_STEP = 60
#: 放不下时贴在左 / 右边缘那一小块的宽，与它上面折线箭头的边长（字号 1.0 时的基准）
EDGE_ZONE_W = 18
EDGE_ICON = 14
#: 边缘那两块的悬停说明 / 读屏名（纯文字）
EDGE_TIPS = {"left": "左边还有被遮住的页签，点一下往左看", "right": "右边还有被遮住的页签，点一下往右看"}


def _clamp(value: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, value))


def close_tip(title: str) -> str:
    """悬停在某一签的关闭标上说的那句话。"""
    return f"关掉「{title}」页签（中键也可以）"


class _TabButton(QAbstractButton):
    """一个页签：画出来的标题 + 右边的关闭标。`close_clicked` = 人点了关闭标（不发 `clicked`）。"""

    close_clicked = Signal()

    def __init__(self, key: str, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._key = key
        self._title = ""
        self._state = ""
        self._current = False
        self._close_hover = False
        #: 按下那一下落在关闭标上（松开也落在标上才算关；落在别处就当没按）
        self._close_armed = False
        self.setObjectName("pageTab")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.set_title(title)

    # ---------------------------------------------------------------- 数据

    def key(self) -> str:
        return self._key

    def title(self) -> str:
        return self._title

    def set_title(self, title: str) -> None:
        title = str(title or "")
        if title == self._title:
            return
        self._title = title
        # 按钮上不写字（铁律 5 扫文字），读屏名就是标题
        self.setAccessibleName(title)
        self.updateGeometry()
        self.update()

    def state(self) -> str:
        return self._state

    def set_state(self, state: str) -> None:
        state = str(state or "")
        if state == self._state:
            return
        self._state = state
        self.updateGeometry()
        self.update()

    def is_current(self) -> bool:
        return self._current

    def set_current(self, current: bool) -> None:
        current = bool(current)
        if current == self._current:
            return
        self._current = current
        self.update()

    # ---------------------------------------------------------------- 几何

    def close_rect(self) -> QRect:
        """关闭标的命中矩形（本地坐标）。画与点都认这一个。"""
        side = int(T.px(CLOSE_SIDE))
        x = self.width() - int(T.px(PAD_R)) - side
        y = (self.height() - side) // 2
        return QRect(x, y, side, side)

    def tooltip_at(self, pos: QPoint) -> str:
        """鼠标停在本地坐标 `pos` 上该说哪句：关闭标上说「关掉」，别处说签本身那句（tooltip）。"""
        if self.close_rect().contains(QPoint(pos)):
            return close_tip(self._title)
        return self.toolTip()

    def event(self, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.ToolTip:
            # 同一颗按钮两句话，按停在哪儿分（Qt 自己只会拿整颗按钮的 toolTip 说一句）
            QToolTip.showText(event.globalPos(), self.tooltip_at(event.pos()), self)
            event.accept()
            return True
        return super().event(event)

    def _text_font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(max(10, int(T.px(13))))
        return font

    def _mark_width(self) -> int:
        """左边那枚「开在单独窗口」小标占的宽（含它右边的缝）；普通页签为 0。"""
        return int(T.px(MARK_SIDE) + T.px(GAP)) if self._state == STATE_WINDOW else 0

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = QFontMetrics(self._text_font())
        text_w = fm.horizontalAdvance(self._title)
        want = (int(T.px(PAD_L)) + self._mark_width() + text_w + int(T.px(GAP))
                + int(T.px(CLOSE_SIDE)) + int(T.px(PAD_R)))
        return QSize(_clamp(want, int(T.px(TAB_MIN_W)), int(T.px(TAB_MAX_W))), int(T.px(TAB_H)))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    # ---------------------------------------------------------------- 画

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            radius = float(T.px(RADIUS["button"]))
            hovered = self.isEnabled() and self.underMouse()
            if self._current or self.isDown():
                fill = "bg.active"
            elif hovered:
                fill = "bg.hover"
            else:
                fill = ""
            if fill:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(token_color(fill))
                painter.drawRoundedRect(r, radius, radius)
            if self._current:
                # 当前页签：底边一道强调色（浏览器那种「这一签是活的」）
                bar_h = max(2.0, float(T.px(2)))
                inset = float(T.px(8))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(token_color("accent.primary"))
                painter.drawRoundedRect(QRectF(r.left() + inset, r.bottom() - bar_h,
                                               max(0.0, r.width() - 2 * inset), bar_h),
                                        bar_h / 2, bar_h / 2)

            # 按下去内容往下挪一格、底不动（口径在 press_feedback）
            painter.save()
            painter.translate(0, press_feedback.press_offset(self))
            x = float(T.px(PAD_L))
            if self._state == STATE_WINDOW:
                s = float(T.px(MARK_SIDE))
                box = QRectF(x, (self.height() - s) / 2.0, s, s)
                paint_icon(painter, box, "window",
                           token_color("accent.primary" if self._current else "text.faint"))
                x += s + float(T.px(GAP))
            close = QRectF(self.close_rect())
            avail = max(0.0, close.left() - float(T.px(GAP)) - x)
            painter.setFont(self._text_font())
            painter.setPen(token_color("text.primary" if (self._current or hovered)
                                       else "text.secondary"))
            fm = painter.fontMetrics()
            text = fm.elidedText(self._title, Qt.TextElideMode.ElideRight, int(avail))
            painter.drawText(QRectF(x, 0.0, avail, float(self.height())),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)
            if self._close_hover:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(token_color("bg.hover" if self._current else "bg.active"))
                painter.drawEllipse(close)
            inset = close.width() * 0.25
            paint_icon(painter, close.adjusted(inset, inset, -inset, -inset), "close",
                       token_color("text.primary" if (self._close_hover or hovered) else "text.faint"))
            painter.restore()
        finally:
            painter.end()

    # ---------------------------------------------------------------- 鼠标

    def mousePressEvent(self, event) -> None:  # noqa: N802
        # 鼠标位置用 position()（Win7 垫片转成 Qt5 的 localPos()，同 card_grid 那条）
        on_close = self.close_rect().contains(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and on_close:
            # 按在关闭标上：不走 QAbstractButton 那一套（否则这一签会先被「点亮」再关掉）
            self._close_armed = True
            event.accept()
            return
        self._close_armed = False
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._close_armed:
            self._close_armed = False
            on_close = self.close_rect().contains(event.position().toPoint())
            if event.button() == Qt.MouseButton.LeftButton and on_close:
                self.close_clicked.emit()
            event.accept()
            return
        if event.button() == Qt.MouseButton.MiddleButton:
            # 浏览器的习惯：中键松在页签上 = 关掉它
            if self.rect().contains(event.position().toPoint()):
                self.close_clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        hover = self.close_rect().contains(event.position().toPoint())
        if hover != self._close_hover:
            self._close_hover = hover
            self.update()
        super().mouseMoveEvent(event)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()                       # 画出来的东西，悬停要自己重画
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._close_hover = False
        self.update()
        super().leaveEvent(event)


class _EdgeZone(QWidget):
    """放不下时贴在这排左 / 右边缘的那一小块：盖住被裁掉半截的那一签、画一枚折线箭头
    （`line_icons` 的 chevron-left / chevron-right，画的、不是字符），点一下往那边滚一签。
    只在那一侧真有被遮住的签时露出来（`TabStrip._sync_edges`）。不是 QAbstractButton
    （没有 pressed 信号，不进波纹那一套）——它是个指路标，不是一颗键。"""

    def __init__(self, direction: str, strip: QWidget) -> None:
        super().__init__(strip)
        self._direction = "left" if direction == "left" else "right"
        self.setObjectName("tabStripEdge")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        tip = EDGE_TIPS[self._direction]
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.hide()

    def direction(self) -> str:
        return self._direction

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            # 底用工作区的底色：这排自己是透明的，不铺底的话被裁的那半截签会从箭头底下透出来
            painter.fillRect(self.rect(), token_color("bg.work"))
            s = float(T.px(EDGE_ICON))
            box = QRectF((self.width() - s) / 2.0, (self.height() - s) / 2.0, s, s)
            paint_icon(painter, box, "chevron-" + self._direction,
                       token_color("text.primary" if self.underMouse() else "text.secondary"))
        finally:
            painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            strip = self.parentWidget()
            if isinstance(strip, TabStrip):
                strip.scroll_edge(self._direction)
            event.accept()
            return
        super().mousePressEvent(event)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class TabStrip(QWidget):
    """一排页签。`activated(key)` = 人点了某一签；`close_requested(key)` = 人点了它的关闭标。"""

    activated = Signal(str)
    close_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("tabStrip")
        self._buttons: dict = {}
        self._order: list = []
        self._current = ""
        #: 内容往左滚了多少像素（放不下时）
        self._offset = 0
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(int(T.px(TAB_H)))
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        #: 左 / 右边缘那两块「这边还有签」的指路标（放不下时才露出来，`_sync_edges`）
        self._edges: dict = {"left": _EdgeZone("left", self), "right": _EdgeZone("right", self)}

    # ---------------------------------------------------------------- 对外

    def set_tabs(self, items) -> None:
        """`items` = [(key, 标题, 悬停说明), ...]，按这个顺序摆。已有的签只改标题与说明，不重建
        （重建会把悬停状态与正在荡的波纹一起丢掉）；不在名单里的签删掉。"""
        wanted = []
        specs = []
        for item in items:
            key, title, tip = (list(item) + ["", ""])[:3]
            key = str(key or "")
            if not key or key in wanted:
                continue
            wanted.append(key)
            specs.append((key, str(title or key), str(tip or "")))
        for key in list(self._buttons):
            if key not in wanted:
                btn = self._buttons.pop(key)
                btn.hide()
                btn.setParent(None)
                btn.deleteLater()
        for key, title, tip in specs:
            btn = self._buttons.get(key)
            if btn is None:
                btn = _TabButton(key, title, self)
                btn.clicked.connect(self._activate_slot(key))
                btn.close_clicked.connect(self._close_slot(key))
                btn.show()
                self._buttons[key] = btn
            else:
                btn.set_title(title)
            btn.setToolTip(tip or f"切到「{title}」")
        self._order = wanted
        if self._current not in self._buttons:
            self._current = ""
        for key, btn in self._buttons.items():
            btn.set_current(key == self._current)
        # 签少了总宽会缩：滚过的那段要收回来，不然名单只剩一签时左边那块指路标还亮着、指着一片空
        self._clamp_offset()
        self._relayout()
        press_feedback.attach(self)

    def set_current(self, key: str) -> None:
        """把某一签点亮并保证它整个露着。不发信号（壳层按真实状态回写用）。"""
        key = str(key or "")
        self._current = key if key in self._buttons else ""
        for k, btn in self._buttons.items():
            btn.set_current(k == self._current)
        if self._current:
            self.ensure_visible(self._current)

    def set_tab_state(self, key: str, state: str) -> None:
        """`state` 空串 = 普通；"window" = 这一页开在单独的窗口里（签上多一枚小标）。"""
        btn = self._buttons.get(str(key or ""))
        if btn is None:
            return
        btn.set_state(state)
        self._clamp_offset()             # 小标收掉那一签变窄，总宽跟着缩
        self._relayout()

    def keys(self) -> list:
        return list(self._order)

    def current(self) -> str:
        return self._current

    def tab_button(self, key: str):
        """某一签的按钮（用例点它、看它）；没有给 None。"""
        return self._buttons.get(str(key or ""))

    def offset(self) -> int:
        """内容往左滚了多少像素。"""
        return self._offset

    def content_width(self) -> int:
        """所有签摆开一共多宽。"""
        widths = [self._buttons[k].sizeHint().width() for k in self._order]
        if not widths:
            return 0
        return sum(widths) + int(T.px(SPACING)) * (len(widths) - 1)

    def ensure_visible(self, key: str) -> None:
        """把某一签滚到看得见的地方：左边被遮就贴左边，右边被遮就贴右边，本来就露着不动。"""
        key = str(key or "")
        if key not in self._buttons or key not in self._order:
            return
        width = self.width()
        if width <= 0:
            return
        left = 0
        for k in self._order:
            if k == key:
                break
            left += self._buttons[k].sizeHint().width() + int(T.px(SPACING))
        right = left + self._buttons[key].sizeHint().width()
        if left < self._offset:
            self._offset = left
        elif right > self._offset + width:
            self._offset = right - width
        # 边缘那两块会盖住贴边的半截：不是第一签就给左块让出地方、不是最后一签就给右块让出地方
        # （第一签 / 最后一签贴到边上那一侧本来就没有块——滚到头了）
        zone = int(T.px(EDGE_ZONE_W))
        if 0 < left < self._offset + zone:
            self._offset = left - zone
        if right < self.content_width() and right > self._offset + width - zone:
            self._offset = right + zone - width
        self._clamp_offset()
        self._relayout()

    def scroll_by(self, dx: int) -> None:
        self._offset += int(dx)
        self._clamp_offset()
        self._relayout()

    def scroll_edge(self, side: str) -> None:
        """点了左 / 右边缘那一块：往那边滚一签（贴着那一侧、被遮住的那一签有多宽就滚多远）。"""
        step = self._edge_step(side)
        self.scroll_by(-step if side == "left" else step)

    def edge_zone(self, side: str):
        """左 / 右边缘那一块（用例点它、看它）；side 不是 left / right 给 None。"""
        return self._edges.get(str(side or ""))

    def edge_shown(self, side: str) -> bool:
        """那一侧此刻露着「还有签」的指路标没有。看 `isHidden()`——页面没 show 时 `isVisible` 恒假。"""
        zone = self._edges.get(str(side or ""))
        return zone is not None and not zone.isHidden()

    # ---------------------------------------------------------------- 尺寸

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(max(int(T.px(TAB_MIN_W)), self.content_width()), int(T.px(TAB_H)))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        """只有一签那么窄：放不下的滚，不许把工作区的下限顶大。"""
        return QSize(int(T.px(TAB_MIN_W)), int(T.px(TAB_H)))

    # ---------------------------------------------------------------- 内部

    def _activate_slot(self, key: str):
        # 闭包工厂，不用循环体里的 lambda（迟绑定会让每一签都发最后那一个 key）
        def _fire(*_args) -> None:
            self.activated.emit(key)

        return _fire

    def _close_slot(self, key: str):
        def _fire(*_args) -> None:
            self.close_requested.emit(key)

        return _fire

    def _clamp_offset(self) -> None:
        room = max(0, self.content_width() - max(0, self.width()))
        self._offset = _clamp(self._offset, 0, room)

    def _relayout(self) -> None:
        x = -self._offset
        h = self.height()
        for key in self._order:
            btn = self._buttons[key]
            size = btn.sizeHint()
            btn.resize(size)
            btn.move(x, max(0, (h - size.height()) // 2))
            x += size.width() + int(T.px(SPACING))
        self._sync_edges()

    def _sync_edges(self) -> None:
        """哪一侧有被遮住的签，那一侧的指路标就摆出来（盖在签上面）；都露得全就都藏。"""
        width = self.width()
        zone_w = int(T.px(EDGE_ZONE_W))
        shown = {"left": self._offset > 0,
                 "right": self.content_width() - self._offset > width}
        for side, x in (("left", 0), ("right", width - zone_w)):
            zone = self._edges[side]
            if shown[side] and width > 0:
                zone.setGeometry(x, 0, zone_w, self.height())
                zone.show()
                zone.raise_()            # 新建的签是后来的子控件，不抬一下就压在它们底下
            else:
                zone.hide()

    def _edge_step(self, side: str) -> int:
        """那一侧贴着边、被遮住的那一签有多宽（含缝）；没有这样的签就退回滚轮那一格。"""
        spacing = int(T.px(SPACING))
        x = 0
        hit = 0
        for key in self._order:
            w = self._buttons[key].sizeHint().width()
            if side == "left":
                if x < self._offset:
                    hit = w + spacing       # 最后一个左边还没露全的
            elif x + w > self._offset + self.width():
                hit = w + spacing           # 第一个右边没露全的
                break
            x += w + spacing
        return hit or int(T.px(WHEEL_STEP))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._clamp_offset()
        self._relayout()
        if self._current:
            self.ensure_visible(self._current)

    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = event.angleDelta().x() or event.angleDelta().y()
        if not delta:
            event.ignore()
            return
        # 往上滚 = 内容往回（左）滚
        self.scroll_by(int(-delta / 120.0 * T.px(WHEEL_STEP)))
        event.accept()

    def changeEvent(self, event) -> None:  # noqa: N802
        # 换字号之后每一签的宽高要重量（颜色不用管——画的时候现取）
        if event.type() == QEvent.Type.StyleChange:
            self.setFixedHeight(int(T.px(TAB_H)))
            for btn in self._buttons.values():
                btn.updateGeometry()
            self._clamp_offset()
            self._relayout()
            self.update()
        super().changeEvent(event)

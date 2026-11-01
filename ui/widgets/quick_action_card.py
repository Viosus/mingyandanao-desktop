"""首页「你还可以」的卡片（照抄得到1：浅底圆角卡，淡紫圆底里一枚线条图标，下面是名字）。

整张卡是一颗按钮（可 Tab 到、回车 / 空格按），悬停描边提一档。画出来的，颜色现取主题。

2026-09-28 铁律 12：名字下面那一行灰字（照抄得到的副标题）与悬停说明都删了，卡上只有名字；
圆底与名字那一块在卡里上下居中（少了一行字，不居中就头重脚轻）。

**一排放不下就左右滑（2026-10-26 用户「做成可以用滚轮左右滑动」）**：`QuickActionRow` 不再把卡一字排开撑满、
放不下就挤——卡照旧等宽撑满（够放的时候样子不变），挤到最窄（`MIN_W`）还放不下时这一排横着滑：
- 滚轮（竖着滚、横着滚都算）左右滑；滑到头再滚就不吃这一下（首页本来就不滚，交出去也没人接）；
- 被遮住的那一侧边上浮一枚**画出来的**圆钮（`_EdgeButton`，折线箭头是 `line_icons` 的 chevron，不是字符——铁律 5），
  点一下往那边滑一张；读屏名 / 悬停就是名字「向左滑」「向右滑」（铁律 12）；
- Tab 到一张被遮住的卡，自动滑到它整张露出来；
- **不套 QScrollArea**：首页「只有网格滚」那条（`tests/test_home_grid_offscreen.py::test_only_the_grid_scrolls`）照旧成立，
  这一排是自己按偏移摆卡（同顶上页签那一排 `tab_strip` 的做法）；它的最小宽度只有一张卡那么窄，
  工作区 600 的下限不会被卡的张数顶大。
卡片右键发 `menu_requested(key, 全局点)`：菜单（不显示这一张 / 管理…）由首页建，这里一个字不写。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QSizePolicy, QWidget

from bll.widgets.quick_actions import EDGE_NAMES
from bll.widgets.theme import T
from ui.widgets.line_icons import paint_icon, token_color
from ui.widgets.press_feedback import press_offset
from ui.widgets.tips import name_tip

#: 卡的最小尺寸 / 提示尺寸、圆底直径、图标占圆底的比例（≈30px）、圆底与名字之间的空、名字字号、一排卡之间的缝
#: （像素，随字号缩放前；2026-10-12 第 2 条由 104×92 / 128×92 / 34 / 0.52 / 8 / 13 / 10 放大）
MIN_W, MIN_H = 124, 120
HINT_W, HINT_H = 168, 136
CIRCLE_PX = 56
ICON_FRACTION = 0.54
GAP_PX = 10
TITLE_PX = 16
ROW_SPACING_PX = 12
#: 一排放不下时边上那枚圆钮的直径、离边多远；滚轮一格滑多远（像素，随字号缩放前）
EDGE_PX = 32
EDGE_INSET_PX = 4
WHEEL_STEP_PX = 90
#: 边上那两枚圆钮的名字（悬停与读屏名同一个，铁律 12：只是名字）在 `bll/widgets/quick_actions.EDGE_NAMES`（网页版同一份），
#: 上面 import 进来


class QuickActionCard(QAbstractButton):
    #: 右键这张卡：(key, 全局坐标)。菜单由首页建
    menu_requested = Signal(str, QPoint)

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

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        self.menu_requested.emit(self.key, event.globalPos())
        event.accept()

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


class _EdgeButton(QAbstractButton):
    """一排卡放不下时贴在被遮住那一侧的圆钮：一枚画出来的折线箭头，点一下往那边滑一张。"""

    def __init__(self, side: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.side = side
        self.setObjectName("quickActionEdge")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)        # 键盘走 Tab 到卡（自动滑过去），不停在这枚钮上
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        name_tip(self, EDGE_NAMES[side])
        side_px = T.px(EDGE_PX)
        self.setFixedSize(side_px, side_px)
        self.hide()

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
            hover = self.underMouse()
            painter.setPen(QPen(token_color("accent.primary" if hover else "border.ctrl"), 1.0))
            painter.setBrush(token_color("bg.hover" if self.isDown() else "bg.card"))
            painter.drawEllipse(r)
            painter.translate(0, press_offset(self))
            s = r.width() * 0.5
            box = QRectF(r.center().x() - s / 2, r.center().y() - s / 2, s, s)
            paint_icon(painter, box, f"chevron-{self.side}",
                       token_color("accent.primary" if hover else "text.secondary"))
        finally:
            painter.end()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class QuickActionRow(QWidget):
    """一排等宽的卡（得到那样撑满一行；放不下就左右滑，见文件头）。卡是谁、点了做什么由首页给。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("quickActionRow")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(T.px(HINT_H))
        #: 卡都摆在这一层上，这一层按偏移往左挪（`_relayout`）；够放的时候它就是这一排那么宽
        self._track = QWidget(self)
        self._row = QHBoxLayout(self._track)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(T.px(ROW_SPACING_PX))
        self.cards: list[QuickActionCard] = []
        #: 往左滑了多少像素
        self._offset = 0
        self._edges = {side: _EdgeButton(side, self) for side in ("left", "right")}
        for side, btn in self._edges.items():
            btn.clicked.connect(lambda _c=False, s=side: self.scroll_edge(s))

    # ---------------------------------------------------------------- 卡

    def set_cards(self, cards) -> None:
        for card in self.cards:
            card.removeEventFilter(self)
            self._row.removeWidget(card)
            card.setParent(None)
            card.deleteLater()
        self.cards = list(cards)
        for card in self.cards:
            self._row.addWidget(card, stretch=1)
            card.installEventFilter(self)              # Tab 到一张被遮住的卡：滑到它露出来
        self._offset = 0
        self.updateGeometry()
        self._relayout()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.FocusIn and obj in self.cards:
            self.ensure_visible(obj)
        return super().eventFilter(obj, event)

    # ---------------------------------------------------------------- 尺寸

    def needed_width(self) -> int:
        """卡都挤到最窄时一共多宽（比这一排宽就得滑）。"""
        if not self.cards:
            return 0
        gap = self._row.spacing()
        return sum(max(c.minimumWidth(), c.minimumSizeHint().width()) for c in self.cards) \
            + gap * (len(self.cards) - 1)

    def sizeHint(self) -> QSize:  # noqa: N802
        hint = sum(c.sizeHint().width() for c in self.cards) + self._row.spacing() * max(0, len(self.cards) - 1)
        return QSize(max(hint, T.px(MIN_W)), T.px(HINT_H))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        # 只有一张卡那么窄：卡再多也不把首页那一列（与工作区 600 的下限）顶大，放不下就滑
        return QSize(T.px(MIN_W), T.px(HINT_H))

    def max_offset(self) -> int:
        return max(0, self.needed_width() - self.width())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._relayout()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._relayout()

    def _relayout(self) -> None:
        avail = max(0, self.width())
        track_w = max(avail, self.needed_width())
        self._offset = max(0, min(self._offset, track_w - avail))
        self._track.setGeometry(QRect(-self._offset, 0, track_w, self.height()))
        self._sync_edges()

    def _sync_edges(self) -> None:
        inset = T.px(EDGE_INSET_PX)
        top = (self.height() - T.px(EDGE_PX)) // 2
        left, right = self._edges["left"], self._edges["right"]
        left.move(inset, top)
        right.move(self.width() - right.width() - inset, top)
        left.setVisible(self._offset > 0)
        right.setVisible(self._offset < self.max_offset())
        for btn in (left, right):
            if btn.isVisible():
                btn.raise_()

    # ---------------------------------------------------------------- 滑

    def scroll_to(self, offset: int) -> None:
        offset = max(0, min(int(offset), self.max_offset()))
        if offset != self._offset:
            self._offset = offset
            self._relayout()

    def stride(self) -> int:
        """滑一张多远：一张卡的宽 + 卡之间的缝。"""
        width = self.cards[0].width() if self.cards else T.px(MIN_W)
        return max(1, width + self._row.spacing())

    def scroll_edge(self, side: str) -> None:
        """边上那枚圆钮：往那边滑一张。"""
        self.scroll_to(self._offset + (self.stride() if side == "right" else -self.stride()))

    def ensure_visible(self, card) -> None:
        """滑到这张卡整张露出来（被边上的圆钮压着也不算露出来）。"""
        if card not in self.cards or self.max_offset() == 0:
            return
        geo = card.geometry()
        pad = T.px(EDGE_PX) + T.px(EDGE_INSET_PX)
        if geo.left() < self._offset + (pad if self._offset > 0 else 0):
            self.scroll_to(geo.left() - (pad if geo.left() > 0 else 0))
        elif geo.right() > self._offset + self.width() - pad:
            self.scroll_to(geo.right() - self.width() + pad + 1)

    def wheelEvent(self, event) -> None:  # noqa: N802
        """滚轮左右滑：横着滚按横着算，竖着滚（大多数鼠标只有这一种）往下滚 = 往右滑。滑不动就不吃这一下。"""
        top = self.max_offset()
        delta = event.angleDelta()
        units = delta.x() if abs(delta.x()) > abs(delta.y()) else delta.y()
        if top == 0 or not units:
            event.ignore()
            return
        step = T.px(WHEEL_STEP_PX) * units / 120.0
        want = int(round(self._offset - step))
        if (want <= 0 and self._offset == 0) or (want >= top and self._offset == top):
            event.ignore()                     # 已经滑到头了
            return
        self.scroll_to(want)
        event.accept()

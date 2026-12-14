"""明言AI 消息列与订单助手卡之间那根上下可拖的分隔条（2026-12-12 用户第 7 条：「订单助手卡太小，有时滚不动」）。

原先订单助手卡塞在输入框那一块里（`holder`），卡里面那一块定死最高 420 像素，AI 栏里折了行就装不下、滚动区又按
`sizeHint` 量（少算）——用户看到的就是「太小、有时滚不动」。现在：

- 消息列（`messages`，原来那个 `QScrollArea`）在上、卡在下，中间一根分隔条（objectName `chatAssistSplit`），
  输入框与它下面那一行结果照旧在分隔条外面（不跟着拖）；
- 卡多高由两样定：卡自己说想要多高（`OrderAssistCard.height_wanted(最矮, 最高)`，最高 = 按眼前这么宽折了行整张卡
  有多高）、这一块分给卡几成（ui.yaml `chat.assist_share`，缺省 0.55）。卡的高度 =
  `min(max(几成 × 这一块, 最矮), 最高, 这一块 − 消息列至少留的)`——内容少就只占内容那么高，内容多就占到那几成、
  再多在卡里面滚；消息列至少留 `chat.messages_min_px`。卡露出来、换了高度、收起 / 展开、这一块变大变小都照这一条重摆；
- **人拖了分隔条就记下拖到的那几成**（`splitterMoved` 只在人拖的时候发，程序 `setSizes` 不发）：当场改内存里那一份，
  停手半秒再写进 ui.yaml（`bll/widgets/chat_text.save_assist_share`）；
- 卡藏着（没开文件夹）那一格跟着藏，分隔条的把手也不露，消息列占满。

**2026-12-13 用户：「显示的窗口太小，需要能沾满整个ai会话框，且调整大小的方法要更清晰可见，比如在边框上加一个双向箭头按键
负责调整大小。」**

- 分隔条换成看得见的一根（`_GripHandle`，objectName `assistGrip`）：一条横线 + 正中一颗画出来的圆钮，里面一个上下双向箭头。
  按住这根条哪儿都能拖（光标是上下双箭头）；**点那颗圆钮或双击这根条：卡占满整个 AI 栏**（消息列收没了，`_full`），
  再点一下还原到原来那几成。占不占满记进 ui.yaml 的 `chat.assist_full`（`save_assist_full`）。
- **拖到顶（消息列收没了）也算占满**，从顶上往下拖就不占满了、照拖到的那几成记。
- 人这一回拖过（`_user_sized`）就照拖到的那几成摆、**不再压回内容那么高**（拖高了卡里面下面空着，照人拖的）；
  没拖过照原先：内容少只占内容那么高。收起的卡不跟着占满（只占收起那一行）。

这一块零业务、零 IO（只在建的时候读一次 ui.yaml 那几格）。字只有那根条的名字「调整大小」（铁律 12）；分隔条、圆钮与箭头
是画出来的界面元素（铁律 5）。
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QSplitter, QSplitterHandle, QWidget

from bll.widgets.chat_text import assist_layout, save_assist_full, save_assist_share
from bll.widgets.theme import T
from ui.widgets.line_icons import token_color
from ui.widgets.tips import name_tip

#: 人拖完停手多久才写进 ui.yaml（毫秒）：拖的那一路上 `splitterMoved` 一直在发，不每一下都写盘
SAVE_DELAY_MS = 500
#: 那根条多高、正中那颗圆钮多大（像素，按字号缩放）
GRIP_PX = 20
BUTTON_PX = 18
#: 那根条的名字（读屏名 = 悬停，铁律 12：名字本身）
GRIP_NAME = "调整大小"
_NO_LIMIT = 16777215


def _global_y(event) -> float:
    """鼠标事件的屏幕纵坐标（PySide6 `globalPosition`；Win7 那套 PySide2 `globalPos`）。"""
    pos = event.globalPosition() if hasattr(event, "globalPosition") else event.globalPos()
    return float(pos.y())


def _local(event) -> QPointF:
    pos = event.position() if hasattr(event, "position") else event.pos()
    return QPointF(pos)


class _GripHandle(QSplitterHandle):
    """消息列与卡之间那根条：一条横线 + 正中一颗圆钮（上下双向箭头）。按住哪儿都能拖（拖交给 `QSplitterHandle` 自己）；
    点圆钮、或双击这根条，发 `toggled`（卡占满 / 还原）。只画、只发信号，零业务。"""

    toggled = Signal()

    def __init__(self, orientation, parent) -> None:
        super().__init__(orientation, parent)
        self.setObjectName("assistGrip")
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        name_tip(self, GRIP_NAME)
        self._press_y: float | None = None
        self._press_on_button = False
        self._hover = False
        self._hover_button = False
        self._full = False

    # ---- 对外 ----

    def set_full(self, on: bool) -> None:
        on = bool(on)
        if on != self._full:
            self._full = on
            self.update()

    def full(self) -> bool:
        return self._full

    def button_rect(self) -> QRectF:
        """正中那颗圆钮占的方块（这根条自己的坐标）。"""
        d = float(min(T.px(BUTTON_PX), max(4, self.height() - 2)))
        return QRectF((self.width() - d) / 2.0, (self.height() - d) / 2.0, d, d)

    # ---- 鼠标 ----

    def _on_button(self, event) -> bool:
        return self.button_rect().adjusted(-2, -2, 2, 2).contains(_local(event))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_y = _global_y(event)
            self._press_on_button = self._on_button(event)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        over = self._on_button(event)
        if over != self._hover_button:
            self._hover_button = over
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        clicked = False
        if event.button() == Qt.MouseButton.LeftButton and self._press_y is not None:
            moved = abs(_global_y(event) - self._press_y)
            clicked = self._press_on_button and self._on_button(event) and moved < QApplication.startDragDistance()
        self._press_y = None
        self._press_on_button = False
        super().mouseReleaseEvent(event)
        if clicked:
            self.toggled.emit()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        """双击这根条切一次；圆钮上的双击不再切（前面那一下单击已经切过了）。不交给 Qt：它缺省把双击当成又按下一次，
        松手时又算一次单击，等于切回去。"""
        if event.button() == Qt.MouseButton.LeftButton and not self._on_button(event):
            self.toggled.emit()
        event.accept()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self._hover_button = False
        self.update()
        super().leaveEvent(event)

    # ---- 画 ----

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            hot = self._hover or self._press_y is not None
            line = token_color("accent.primary" if hot else "border.ctrl")
            mid = self.height() / 2.0
            pad = float(T.px(6))
            p.setPen(QPen(line, max(1.0, T.px(2) / 2.0)))
            p.drawLine(QPointF(pad, mid), QPointF(self.width() - pad, mid))
            rect = self.button_rect()
            p.setPen(QPen(token_color("accent.primary" if (self._hover_button or self._full) else "border.ctrl"), 1.0))
            p.setBrush(token_color("accent.soft" if self._hover_button else "bg.card"))
            p.drawEllipse(rect)
            self._paint_arrows(p, rect)
        finally:
            p.end()

    def _paint_arrows(self, p: QPainter, rect: QRectF) -> None:
        """圆钮里一个上下双向箭头（一竖 + 上下两个箭头）。占满时两个箭头朝里（点了收回去），没占满时朝外（点了撑开）。"""
        color = token_color("accent.primary" if (self._hover_button or self._full) else "text.secondary")
        pen = QPen(color, max(1.2, T.px(3) / 2.0))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        cx = rect.center().x()
        top = rect.top() + rect.height() * 0.24
        bottom = rect.bottom() - rect.height() * 0.24
        wing = rect.width() * 0.2
        p.drawLine(QPointF(cx, top), QPointF(cx, bottom))
        path = QPainterPath()
        if self._full:                      # 朝里：上面那个尖朝下、下面那个尖朝上
            path.moveTo(cx - wing, top)
            path.lineTo(cx, top + wing)
            path.lineTo(cx + wing, top)
            path.moveTo(cx - wing, bottom)
            path.lineTo(cx, bottom - wing)
            path.lineTo(cx + wing, bottom)
        else:                               # 朝外
            path.moveTo(cx - wing, top + wing)
            path.lineTo(cx, top)
            path.lineTo(cx + wing, top + wing)
            path.moveTo(cx - wing, bottom - wing)
            path.lineTo(cx, bottom)
            path.lineTo(cx + wing, bottom - wing)
        p.drawPath(path)


class AssistSplit(QSplitter):
    """上：消息列；下：装订单助手卡的那一格（`row()`）。卡由 `set_card` 交进来。"""

    def __init__(self, messages: QWidget, parent: QWidget | None = None, *,
                 margins: tuple = (28, 4, 28, 5), max_width: int = 0) -> None:
        super().__init__(Qt.Orientation.Vertical, parent)
        self.setObjectName("chatAssistSplit")
        self.setChildrenCollapsible(False)
        self.setHandleWidth(T.px(GRIP_PX))
        layout = assist_layout()
        self._share = float(layout["assist_share"])
        self._full = bool(layout.get("assist_full"))
        #: 人这一回拖过 / 点过那颗圆钮：照人定的那几成摆，不再压回内容那么高
        self._user_sized = False
        self._messages_min = T.px(int(layout["messages_min_px"]))
        self._card_min = T.px(int(layout["assist_min_px"]))
        self._messages = messages
        messages.setMinimumHeight(self._messages_min)
        self.addWidget(messages)
        self._row = QWidget()
        self._row.setObjectName("chatAssistRow")
        self._row_lay = QHBoxLayout(self._row)
        left, top, right, bottom = margins
        self._row_lay.setContentsMargins(left, top, right, bottom)
        self._row_lay.setSpacing(0)
        self._max_width = int(max_width or 0)
        self._row.hide()
        self.addWidget(self._row)
        self.setStretchFactor(0, 1)
        self.setStretchFactor(1, 0)
        # 消息列能收没（拖到顶 = 卡占满）；卡那一格照旧收不没
        self.setCollapsible(0, True)
        self.setCollapsible(1, False)
        self._card = None
        #: 卡想要的 (最矮, 最高)，还没交过是 None
        self._wanted = None
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self._save_share)
        self.splitterMoved.connect(self._on_moved)
        grip = self.grip()
        if grip is not None:
            grip.setObjectName("assistGrip")       # Qt 装把手时把它的名字改成 qt_splithandle_…，装好了再起回来
            grip.set_full(self._full)

    def createHandle(self) -> QSplitterHandle:  # noqa: N802
        handle = _GripHandle(self.orientation(), self)
        handle.toggled.connect(self.toggle_full)
        return handle

    # ---- 对外 ----

    def grip(self) -> _GripHandle | None:
        """消息列与卡之间那根条（只有一根）。"""
        h = self.handle(1)
        return h if isinstance(h, _GripHandle) else None

    def toggle_full(self) -> None:
        """点了那颗圆钮 / 双击那根条：卡占满整个 AI 栏 ↔ 还原到原来那几成。收着的卡点了先展开（收着占满没意义）。"""
        self.set_full(not self._full, save=True)

    def set_full(self, on: bool, *, save: bool = False) -> None:
        on = bool(on)
        if on and not self._full:
            self._sized_before = self._user_sized     # 还原时回到占满之前那样（没拖过的照旧只占内容那么高）
        if not on:
            self._user_sized = bool(getattr(self, "_sized_before", self._user_sized))
        self._full = on
        grip = self.grip()
        if grip is not None:
            grip.set_full(on)
        if on and self._card is not None and getattr(self._card, "folded", lambda: False)():
            self._card.set_folded(False)
        self._apply_row_bounds()
        self.fit()
        if save:
            save_assist_full(on)

    def set_card(self, card) -> None:
        """把订单助手卡装进下面那一格（只装一次）：跟着卡露 / 藏、照卡想要的高度摆。"""
        if self._card is not None:
            return
        self._card = card
        if self._max_width:
            card.setMaximumWidth(self._max_width)
        self._row_lay.addStretch()
        self._row_lay.addWidget(card, 1)
        self._row_lay.addStretch()
        if hasattr(card, "set_min_body"):
            card.set_min_body(self._card_min)
        card.height_wanted.connect(self._on_card_height)
        card.visibility_changed.connect(self._on_card_visible)
        if hasattr(card, "fold_toggled"):
            card.fold_toggled.connect(lambda _f: (self._apply_row_bounds(), self.fit()))
        self._row.setVisible(not card.isHidden())

    def fit(self) -> None:
        """照卡想要的高度与那几成重摆一次（`setSizes` 不发 `splitterMoved`，不写盘）。"""
        if self._card is None or self._row.isHidden():
            return
        sizes = self.sizes()
        area = sum(sizes) if len(sizes) == 2 else 0
        if area <= 0:
            return                                   # 还没排过：等第一次 resize 再摆
        m = self._row_lay.contentsMargins()
        extra = m.top() + m.bottom()
        low, high = self._row_bounds(extra)
        folded = self._folded()
        if self._full and not folded:
            want = area                              # 占满：消息列收没
        else:
            room = max(0, area - self._messages_min)
            want = int(round(self._share * area))
            want = max(want, low)
            if folded or not self._user_sized:
                want = min(want, high)               # 人没拖过：内容少就只占内容那么高
            want = min(want, max(room, min(low, area)))
        want = max(0, min(want, area))
        if sizes != [area - want, want]:
            self.setSizes([area - want, want])

    # ---- 内部 ----

    def _folded(self) -> bool:
        try:
            return bool(self._card is not None and self._card.folded())
        except Exception:  # noqa: BLE001
            return False

    def _row_bounds(self, extra: int) -> tuple:
        if self._wanted is None:
            return extra, _NO_LIMIT
        low, high = self._wanted
        return int(low) + extra, int(high) + extra

    def _apply_row_bounds(self) -> None:
        """那一格最矮 / 最高：收着的卡只许收起那一行那么高；不收的最高不设限（人要拖多高、占满都由人）。"""
        m = self._row_lay.contentsMargins()
        lo, hi = self._row_bounds(m.top() + m.bottom())
        self._row.setMinimumHeight(lo)
        self._row.setMaximumHeight(max(lo, hi) if self._folded() else _NO_LIMIT)

    def _on_card_height(self, low: int, high: int) -> None:
        self._wanted = (int(low), int(high))
        self._apply_row_bounds()
        self.fit()

    def _on_card_visible(self, on: bool) -> None:
        self._row.setVisible(bool(on))
        if on:
            self.fit()

    def _on_moved(self, _pos: int, _index: int) -> None:
        """人拖了：拖到顶（消息列收没了）就是占满；不然当场记下拖到的那几成（下一次重摆照它），停手半秒再写盘。"""
        sizes = self.sizes()
        area = sum(sizes)
        if self._row.isHidden() or area <= 0 or len(sizes) != 2:
            return
        self._user_sized = True
        if sizes[0] <= 0:
            if not self._full:
                self._full = True
                grip = self.grip()
                if grip is not None:
                    grip.set_full(True)
                save_assist_full(True)
            return
        was_full = self._full
        self._full = False
        grip = self.grip()
        if grip is not None:
            grip.set_full(False)
        self._share = sizes[1] / float(area)
        if was_full:
            save_assist_full(False)
        self._save_timer.start()

    def _save_share(self) -> None:
        # 内存里那一份照人拖到的留着（这一次就是拖到那么高），写盘的那一份夹进范围（`save_assist_share`）
        save_assist_share(self._share)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.fit()

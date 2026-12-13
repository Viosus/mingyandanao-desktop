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

这一块零业务、零 IO（只在建的时候读一次 ui.yaml 那三格）。字一个都没有（铁律 12）；分隔条是画出来的界面元素（铁律 5）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QSplitter, QWidget

from bll.widgets.chat_text import assist_layout, save_assist_share
from bll.widgets.theme import T

#: 人拖完停手多久才写进 ui.yaml（毫秒）：拖的那一路上 `splitterMoved` 一直在发，不每一下都写盘
SAVE_DELAY_MS = 500


class AssistSplit(QSplitter):
    """上：消息列；下：装订单助手卡的那一格（`row()`）。卡由 `set_card` 交进来。"""

    def __init__(self, messages: QWidget, parent: QWidget | None = None, *,
                 margins: tuple = (28, 4, 28, 5), max_width: int = 0) -> None:
        super().__init__(Qt.Orientation.Vertical, parent)
        self.setObjectName("chatAssistSplit")
        self.setChildrenCollapsible(False)
        layout = assist_layout()
        self._share = float(layout["assist_share"])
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
        self._card = None
        #: 卡想要的 (最矮, 最高)，还没交过是 None
        self._wanted = None
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self._save_share)
        self.splitterMoved.connect(self._on_moved)

    # ---- 对外 ----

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
        room = max(0, area - self._messages_min)
        want = int(round(self._share * area))
        want = max(want, low)
        want = min(want, high, max(room, min(low, area)))
        want = max(0, min(want, area))
        if sizes != [area - want, want]:
            self.setSizes([area - want, want])

    # ---- 内部 ----

    def _row_bounds(self, extra: int) -> tuple:
        if self._wanted is None:
            return extra, 16777215
        low, high = self._wanted
        return int(low) + extra, int(high) + extra

    def _on_card_height(self, low: int, high: int) -> None:
        self._wanted = (int(low), int(high))
        m = self._row_lay.contentsMargins()
        extra = m.top() + m.bottom()
        lo, hi = self._row_bounds(extra)
        self._row.setMinimumHeight(lo)
        self._row.setMaximumHeight(max(lo, hi))
        self.fit()

    def _on_card_visible(self, on: bool) -> None:
        self._row.setVisible(bool(on))
        if on:
            self.fit()

    def _on_moved(self, _pos: int, _index: int) -> None:
        """人拖了：当场记下拖到的那几成（下一次重摆照它），停手半秒再写盘。"""
        sizes = self.sizes()
        area = sum(sizes)
        if self._row.isHidden() or area <= 0 or len(sizes) != 2:
            return
        self._share = sizes[1] / float(area)
        self._save_timer.start()

    def _save_share(self) -> None:
        # 内存里那一份照人拖到的留着（这一次就是拖到那么高），写盘的那一份夹进范围（`save_assist_share`）
        save_assist_share(self._share)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.fit()

"""订单助手卡（2026-12-09，`bll/order_assist`）：摆在明言AI 消息列与输入框之间，绑资源页此刻打开的那个文件夹。

卡上摆的全是程序拼好的那一份（`bll/order_assist/card.Card`），这个控件一件业务都不做：点了哪个值、哪颗键，
发信号交给控制器（`activity/order_assist_controller.py`），控制器转给资源页现成的那几条路去写。

样子：一行能收起的标题（`FoldBar`「订单助手」，收着时后面一格摆这一单此刻的样子）→ 头一行（客户 · 项目 · 订单号）
→ 阶段条（五格，画出来的，当前那一格主色）→ 这一单此刻的样子（一行，数据）→ 开场一句（模型说的、程序核过）
→ 各组一项一块：名字与现值、一排能点的值（推荐那一个主色、后面「推荐」两个字）、推荐的理由（一行）、
「填写…」「不算缺…」「问 AI」→ 世上没有的玻璃、要核一下的（只看）→ 底下下一步那几颗键。
太长就在卡里面滚（最高 `MAX_BODY_PX`），不挤掉对话。

铁律 12：键上只有名字、能点的值是数据（`assistChoice`）；理由、开场一句是 AI 说的话（数据），不写「AI 推荐」（2026-10-15）。
铁律 5：阶段条与红点是画出来的界面元素，字里一个象形字符都没有。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

from bll.order_assist import text as TX
from bll.widgets import theme as T
from ui.styles.loader import set_btn_role
from ui.widgets.brain.choice_chips import FlowLayout
from ui.widgets.fold_bar import FoldBar
from ui.widgets.line_icons import token_color
from ui.widgets.note_line import NoteLine
from ui.widgets.tips import data_tip

#: 卡里面那一块最高多少（再多就在卡里面滚，不挤掉对话）
MAX_BODY_PX = 300


class _StepBar(QWidget):
    """五格阶段条：做过的格浅主色、当前那一格主色、没到的灰。字在格下面（名字）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("assistSteps")
        self._at = 0
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("阶段")

    def set_step(self, at: int) -> None:
        at = max(0, min(int(at), len(TX.STEPS)))
        if at != self._at:
            self._at = at
            self.update()

    def step(self) -> int:
        return self._at

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(260), self.fontMetrics().height() + T.px(10))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(120), self.sizeHint().height())

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            n = len(TX.STEPS)
            gap = float(T.px(3))
            w = (self.width() - gap * (n - 1)) / n
            bar_h = float(T.px(3))
            fm = self.fontMetrics()
            for i, name in enumerate(TX.STEPS):
                x = i * (w + gap)
                if i < self._at:
                    color, text_tok = token_color("accent.soft"), "text.secondary"
                elif i == self._at:
                    color, text_tok = token_color("accent.primary"), "accent.primary"
                else:
                    color, text_tok = token_color("border.ctrl"), "text.faint"
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(color)
                p.drawRoundedRect(QRectF(x, 0, w, bar_h), bar_h / 2, bar_h / 2)
                p.setPen(token_color(text_tok))
                label = fm.elidedText(name, Qt.TextElideMode.ElideRight, int(w))
                p.drawText(QRectF(x, bar_h + T.px(2), w, fm.height()),
                           int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop), label)
        finally:
            p.end()


class OrderAssistCard(QFrame):
    """订单助手卡。信号只说人点了什么，写库都在控制器那一侧。"""

    choice_picked = Signal(str, str)        # (项的键, 值)
    fill_requested = Signal(str)            # 项的键
    excuse_requested = Signal(str)
    ask_ai = Signal(str, str)               # (项的键, 名字)
    action_requested = Signal(str)          # copy_ask / complete / fill / refill / final / erp
    fold_toggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("orderAssistCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAccessibleName(TX.CARD_NAME)
        self._card = None
        self._busy = False
        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(10), T.px(6), T.px(10), T.px(8))
        v.setSpacing(T.px(4))

        self._fold = FoldBar(TX.FOLD)
        self._fold.fold_toggled.connect(self._on_fold)
        v.addWidget(self._fold)

        self._scroll = QScrollArea()
        self._scroll.setObjectName("assistScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._body = QWidget()
        self._body.setObjectName("assistBody")
        self._body_v = QVBoxLayout(self._body)
        self._body_v.setContentsMargins(0, 0, 0, 0)
        self._body_v.setSpacing(T.px(6))
        self._scroll.setWidget(self._body)
        v.addWidget(self._scroll)

        self._actions = QWidget()
        self._actions_row = QHBoxLayout(self._actions)
        self._actions_row.setContentsMargins(0, 0, 0, 0)
        self._actions_row.setSpacing(T.px(6))
        v.addWidget(self._actions)
        self.hide()

    # ---- 摆 ----

    def card(self):
        return self._card

    def order_id(self) -> int | None:
        return int(self._card.order_id) if self._card is not None else None

    def folded(self) -> bool:
        return self._fold.folded()

    def set_folded(self, on: bool) -> None:
        self._fold.set_folded(on)
        self._apply_fold()

    def set_busy(self, on: bool) -> None:
        """后台在问推荐 / 在写：选项与键先灰着（不说为什么，铁律 12）。"""
        self._busy = bool(on)
        for b in self.findChildren(QPushButton):
            b.setEnabled(not self._busy)

    def show_card(self, card) -> None:
        """照一张卡重摆（每次整块重建：卡上几项随审单详情变，没有要保留的选中状态）。没有要摆的就藏起来。"""
        self._card = card
        self._clear(self._body_v)
        self._clear(self._actions_row)
        if card is None or not (card.attention or card.items or card.glass):
            self.hide()
            return
        self._fold.set_summary(card.state_line or card.head)
        head = QLabel(card.head)
        head.setObjectName("assistHead")
        head.setWordWrap(True)
        self._body_v.addWidget(head)
        steps = _StepBar()
        steps.set_step(card.step)
        self._body_v.addWidget(steps)
        if card.state_line:
            state = NoteLine(card.state_line)
            state.setObjectName("assistState")
            self._body_v.addWidget(state)
        if card.opening:
            opening = QLabel(card.opening)
            opening.setObjectName("assistOpening")
            opening.setWordWrap(True)
            opening.setTextFormat(Qt.TextFormat.PlainText)
            self._body_v.addWidget(opening)
        for group, rows in card.groups():
            title = QLabel(group)
            title.setObjectName("assistGroup")
            self._body_v.addWidget(title)
            for it in rows:
                self._body_v.addWidget(self._item_block(it))
            if group == TX.GROUP_ASK:
                for line in card.glass:
                    lab = NoteLine(line)
                    lab.setObjectName("assistGlass")
                    self._body_v.addWidget(lab)
        if card.checks:
            title = QLabel(TX.GROUP_CHECK)
            title.setObjectName("assistGroup")
            self._body_v.addWidget(title)
            for line in card.checks:
                lab = NoteLine(line)
                lab.setObjectName("assistCheck")
                self._body_v.addWidget(lab)
        for act in card.actions:
            btn = QPushButton(TX.ACTION_NAMES.get(act, act))
            btn.setObjectName("assistAction")
            set_btn_role(btn, "primary" if act in ("final", "erp", "fill") else "outline")
            btn.clicked.connect(lambda _c=False, a=act: self.action_requested.emit(a))
            self._actions_row.addWidget(btn)
        self._actions_row.addStretch()
        self._actions.setVisible(bool(card.actions))
        self._apply_fold()
        self.show()
        self.set_busy(self._busy)

    def _item_block(self, it) -> QWidget:
        box = QFrame()
        box.setObjectName("assistItem")
        box.setProperty("important", "true" if it.important else "false")
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.px(2))
        top = QLabel(f"{it.label}：{it.value or TX.NOT_PROVIDED}")
        top.setObjectName("assistItemHead")
        top.setWordWrap(True)
        top.setTextFormat(Qt.TextFormat.PlainText)
        if it.note:
            data_tip(top, it.note)
        v.addWidget(top)
        if it.choices:
            chips = QWidget()
            flow = FlowLayout(chips, spacing=T.px(4))
            for c in it.choices:
                text = f"{c.label}（{TX.RECOMMENDED}）" if c.recommended else c.label
                btn = QPushButton(text)
                btn.setObjectName("assistChoice")
                btn.setProperty("class", "assistChoice")
                set_btn_role(btn, "primary" if c.recommended else "outline")
                tip = "\n".join(x for x in (c.source, c.quote) if x)
                if tip:
                    data_tip(btn, tip)
                btn.clicked.connect(lambda _c=False, k=it.key, val=c.value: self.choice_picked.emit(k, val))
                flow.addWidget(btn)
            v.addWidget(chips)
        rec = it.recommended
        if rec is not None and rec.why:
            why = NoteLine(rec.why)
            why.setObjectName("assistWhy")
            v.addWidget(why)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(T.px(6))
        for name, sig in ((TX.FILL, self.fill_requested), (TX.EXCUSE, self.excuse_requested)):
            if name == TX.EXCUSE and not it.excusable:
                continue
            b = QPushButton(name)
            b.setObjectName("assistItemBtn")
            set_btn_role(b, "ghost")
            b.clicked.connect(lambda _c=False, k=it.key, s=sig: s.emit(k))
            rl.addWidget(b)
        ask = QPushButton(TX.ASK_AI)
        ask.setObjectName("assistItemBtn")
        set_btn_role(ask, "ghost")
        ask.clicked.connect(lambda _c=False, k=it.key, lab=it.label: self.ask_ai.emit(k, lab))
        rl.addWidget(ask)
        rl.addStretch()
        v.addWidget(row)
        return box

    # ---- 内部 ----

    def _on_fold(self, folded: bool) -> None:
        self._apply_fold()
        self.fold_toggled.emit(bool(folded))

    def _apply_fold(self) -> None:
        folded = self._fold.folded()
        self._scroll.setVisible(not folded)
        self._actions.setVisible(not folded and bool(self._card is not None and self._card.actions))
        if not folded:
            self._body.adjustSize()
            want = self._body.sizeHint().height() + T.px(4)
            self._scroll.setFixedHeight(max(T.px(40), min(want, T.px(MAX_BODY_PX))))

    @staticmethod
    def _clear(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()

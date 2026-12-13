"""订单助手卡（2026-12-09，`bll/order_assist`）：摆在明言AI 消息列与输入框之间，绑资源页此刻打开的那个文件夹。

卡上摆的全是程序拼好的那一份（`bll/order_assist/card.Card` 与 `flow.View`），这个控件一件业务都不做：点了哪个值、哪颗键，
发信号交给控制器（`activity/order_assist_controller.py`），控制器转给资源页现成的那几条路去写。

2026-12-12 用户第 3 条起是「一次问一题」（`bll/order_assist/flow.py`）：卡上不再一组一组摆全部项，而是
一行能收起的标题（`FoldBar`「订单助手」，收着时后面一格摆这一单此刻的样子）→ 头一行（客户 · 项目 · 订单号）
→ 阶段条（六格，画出来的，当前那一格主色）→ 这一单此刻的样子（一行，数据）→ 开场一句（模型说的、程序核过）
→ **眼前这一题**（`ui/widgets/question_card.QuestionCard`：几个选项、最多一个推荐、「其他」自己写、「跳过」）
→「跳过的 N 题」（点了拿回来）→ 世上没有的玻璃、要核一下的（只看，排在题后面：题要一打开就看得见）。眼前这个对话不是这一单的订单助手对话时不摆题，只摆一颗
「订单助手」（点了回到那个对话）。太长就在卡里面滚（最高 `MAX_BODY_PX`），不挤掉对话。

铁律 12：键上只有名字、能点的值是数据（`assistChoice`）；理由、开场一句是 AI 说的话（数据），不写「AI 推荐」（2026-10-15）。
铁律 5：阶段条与红点是画出来的界面元素，字里一个象形字符都没有。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from bll.order_assist import text as TX
from bll.widgets import theme as T
from ui.styles.loader import set_btn_role
from ui.widgets.fold_bar import FoldBar
from ui.widgets.line_icons import token_color
from ui.widgets.note_line import NoteLine
from ui.widgets.question_card import QuestionCard

#: 卡里面那一块最高多少（再多就在卡里面滚，不挤掉对话）。2026-12-12 起卡上是眼前那一题与它的几个选项（原先 300，
#: 一题有冲突的几种说法连出处摆不下三个就要滚）
MAX_BODY_PX = 420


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

    #: (项的键, 值)：给某一项写一个值（控制器照审单详情那一格的下拉写，`assist_pick`）。2026-12-12 起卡上点的是题
    #: （`answered`），这一颗卡上不再发；用例照它直接写一项
    choice_picked = Signal(str, str)
    fold_toggled = Signal(bool)
    #: 2026-12-12「一次问一题」：答了眼前这一题（题, 选项键或 flow.OTHER, 「其他」里写的字）/ 跳过 / 跳过的拿回来 / 回到订单助手对话
    answered = Signal(str, str, str)
    skipped = Signal(str)
    bring_back = Signal()
    enter_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("orderAssistCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAccessibleName(TX.CARD_NAME)
        self._card = None
        self._view = None
        self._busy = False
        self._question: QuestionCard | None = None
        self._fitting = False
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
        self.hide()

    # ---- 摆 ----

    def card(self):
        return self._card

    def view(self):
        """眼下摆的那一份「一次问一题」（`flow.View`）；没交过是 None。"""
        return self._view

    def question_card(self) -> QuestionCard | None:
        """眼前这一题那一块（没在问回 None）。"""
        return self._question

    def order_id(self) -> int | None:
        return int(self._card.order_id) if self._card is not None else None

    def folded(self) -> bool:
        return self._fold.folded()

    def set_folded(self, on: bool) -> None:
        self._fold.set_folded(on)
        self._apply_fold()

    def set_busy(self, on: bool) -> None:
        """后台在问推荐（10～30 秒）：只记着，**选项与键照常能点**（2026-12-12）。

        原先问推荐那一阵整张卡的键全灰着——主色那几颗（推荐的、「放进已制合同」）样式表上没有灰着的样子，看着和能点的
        一模一样，点了什么都不发生，正是用户报的「选了什么都没发生」。人这时点了哪一个照常写进去（写是当场在界面线程上做完的），
        推荐回来再照新的那一份重摆。"""
        self._busy = bool(on)

    def show_card(self, card, view=None) -> None:
        """照一张卡与「一次问一题」那一份（`flow.View`；不给 = 不摆题也不摆回到对话那颗键）重摆。没有要摆的就藏起来。
        别的几行每次整块重建；**眼前这一题那一块留着不拆**（2026-12-12 复核）：资源页每一次后台重算、推荐回来都走到这里，
        整块重建的话「其他」里写了一半的字跟着没了、按着没松手的那颗键被删掉——交给它自己比样子、该换才换
        （`QuestionCard.set_question`）。"""
        self._card = card
        self._view = view
        in_flow = view is not None and getattr(view, "in_flow", False)
        q = view.question if in_flow else None
        keep = self._question if q is not None else None
        if keep is not None:
            self._body_v.removeWidget(keep)          # 先拿出来，不跟着别的几行一起拆
        self._question = None
        self._clear(self._body_v)
        if card is None or not (card.attention or card.items or card.glass):
            if keep is not None:
                keep.hide()
                keep.deleteLater()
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
        if in_flow:
            if q is not None:
                if keep is None:
                    keep = QuestionCard()
                    keep.answered.connect(self.answered)
                    keep.skipped.connect(self.skipped)
                keep.set_question(q, left=view.left)
                self._question = keep
                self._body_v.addWidget(keep)
                keep.show()
            if view.skipped:
                back = QPushButton(TX.SKIPPED.format(n=int(view.skipped)))
                back.setObjectName("assistSkipped")
                set_btn_role(back, "ghost")
                back.clicked.connect(lambda _c=False: self.bring_back.emit())
                self._body_v.addWidget(back, 0, Qt.AlignmentFlag.AlignLeft)
        elif view is not None:
            enter = QPushButton(TX.ENTER)
            enter.setObjectName("assistEnter")
            set_btn_role(enter, "primary")
            enter.clicked.connect(lambda _c=False: self.enter_requested.emit())
            self._body_v.addWidget(enter, 0, Qt.AlignmentFlag.AlignLeft)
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
        self._apply_fold()
        self.show()

    # ---- 内部 ----

    def _on_fold(self, folded: bool) -> None:
        self._apply_fold()
        self.fold_toggled.emit(bool(folded))

    def _apply_fold(self) -> None:
        """卡里面那一块多高：按眼前这么宽时折了行有多高算（选项键会折行，光看 sizeHint 会少算），不超过 `MAX_BODY_PX`。"""
        folded = self._fold.folded()
        self._scroll.setVisible(not folded)
        if folded or self._fitting:
            return
        self._fitting = True
        try:
            self._body.adjustSize()
            want = self._body.sizeHint().height()
            lay = self._body.layout()
            width = self._scroll.viewport().width() or (self.width() - T.px(20))
            if lay is not None and lay.hasHeightForWidth() and width > 0:
                want = max(want, lay.totalHeightForWidth(width))
            self._scroll.setFixedHeight(max(T.px(40), min(want + T.px(4), T.px(MAX_BODY_PX))))
        finally:
            self._fitting = False

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._card is not None and not self.isHidden():
            self._apply_fold()

    @staticmethod
    def _clear(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()

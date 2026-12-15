"""订单助手卡（2026-12-09，`bll/order_assist`）：摆在明言AI 消息列与输入框之间，绑资源页此刻打开的那个文件夹。

卡上摆的全是程序拼好的那一份（`bll/order_assist/card.Card` 与 `flow.View`），这个控件一件业务都不做：点了哪个值、哪颗键，
发信号交给控制器（`activity/order_assist_controller.py`），控制器转给资源页现成的那几条路去写。

2026-12-12 用户第 3 条起是「一次问一题」（`bll/order_assist/flow.py`）：卡上不再一组一组摆全部项，而是
一行能收起的标题（`FoldBar`「订单助手」，收着时后面一格摆这一单此刻的样子）→ 头一行（客户 · 项目 · 订单号）
→ 阶段条（六格，画出来的，当前那一格主色）→ 这一单此刻的样子（一行，数据）→ 开场一句（模型说的、程序核过）
→ **眼前这一题**（`ui/widgets/question_card.QuestionCard`：几个选项、最多一个推荐、「其他」自己写、「跳过」）
→「跳过的 N 题」（点了拿回来）→ 世上没有的玻璃、要核一下的（只看，排在题后面：题要一打开就看得见）。眼前这个对话不是这一单的订单助手对话时不摆题，只摆一颗
「订单助手」（点了回到那个对话）。

**多高**（2026-12-12 用户第 7 条：「订单助手卡太小，有时滚不动」）：原先卡里面那一块定死最高 `MAX_BODY_PX`（420），
在 AI 栏里折了行就不够、滚动区又按 `sizeHint` 量（选项键折行时少算）。现在卡不定高：卡自己说想要多高
（`height_wanted(最矮, 最高)`：最高 = 按眼前这么宽折了行整张卡有多高，`content_height`；最矮 = 收起那一行 +
min(内容, ui.yaml `chat.assist_min_px`)），对话页把它装在消息列下面那根上下可拖的分隔条里（`chatAssistSplit`，
`activity/chat_activity.py`），给多高由分隔条定，装不下就在卡里面滚。卡露没露出来另发 `visibility_changed`
（覆写 `setVisible`，`show()` / `hide()` 都走这里），对话页跟着藏 / 露那一格。
**重摆不跳**：样子一个字没变（同一单、同一样的头一行 / 阶段 / 状态 / 开场 / 题 / 跳过数 / 要核的几行）就什么都不拆；
同一单换了样子，卡里面滚到哪儿照留（换成别的单才回到顶上）。

一题点了没过去（2026-12-13，`bll/order_assist/stuck.py`）：控制器交来 `stuck`，转给眼前这一题那一块摆在题目下面，
那一块上的键发 `fix_picked`。

挂在项目里的一批（2026-12-14，`bll/order_assist/project_flow.py`）：阶段条照卡上交的那几格（`Card.steps`，五格）画；
这张卡读出来了就一直摆着（发货、对账、新建一批随时要用），不看有没有事要办。

铁律 12：键上只有名字、能点的值是数据（`assistChoice`）；理由、开场一句是 AI 说的话（数据），不写「AI 推荐」（2026-10-15）。
铁律 5：阶段条与红点是画出来的界面元素，字里一个象形字符都没有。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from bll.order_assist import text as TX
from bll.widgets import theme as T
from ui.styles.loader import set_btn_role
from ui.widgets.fold_bar import FoldBar
from ui.widgets.line_icons import token_color
from ui.widgets.note_line import NoteLine
from ui.widgets.question_card import QuestionCard

#: 卡里面那一块（不收起时）最矮多少像素的代码缺省，同 `bll/widgets/chat_text.ASSIST_LAYOUT_DEFAULT["assist_min_px"]`
#: （对话页读 ui.yaml 后经 `set_min_body` 交进来；单独建这张卡时照它）
MIN_BODY_PX = 140
#: 卡里面那一块装内容时多留的几像素（滚动区的边、最后一行下面那一点空）
_BODY_SLACK = 4


class _StepBar(QWidget):
    """阶段条：做过的格浅主色、当前那一格主色、没到的灰。字在格下面（名字）。几格、叫什么照卡上交的（`set_names`，
    缺省 `text.STEPS` 六格；项目里的一批五格）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("assistSteps")
        self._at = 0
        self._names: tuple = tuple(TX.STEPS)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("阶段")

    def set_names(self, names) -> None:
        names = tuple(str(n) for n in (names or ()) if str(n or "").strip()) or tuple(TX.STEPS)
        if names != self._names:
            self._names = names
            self._at = min(self._at, len(names))
            self.update()

    def names(self) -> tuple:
        return self._names

    def set_step(self, at: int) -> None:
        at = max(0, min(int(at), len(self._names)))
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
            n = len(self._names)
            gap = float(T.px(3))
            w = (self.width() - gap * (n - 1)) / n
            bar_h = float(T.px(3))
            fm = self.fontMetrics()
            for i, name in enumerate(self._names):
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
    #: 2026-12-13「这一题没过去」那一块上的键：(题, 做什么, 选项键, 名字)（`stuck.Fix`，控制器照资源页现成的路走）
    fix_picked = Signal(str, str, str, str)
    #: (最矮, 最高)：整张卡想要多高（像素）。收着时两个都是收起那一行；不收时最高 = 按眼前这么宽折了行整张卡有多高
    #: （`content_height`），最矮 = 收起那一行 + min(内容, `min_body`)。只在变了时发（对话页的分隔条照它给高度）
    height_wanted = Signal(int, int)
    #: 卡露出来 / 藏起来了（`show()` / `hide()` / `setVisible` 都发）：对话页跟着藏 / 露装它的那一格
    visibility_changed = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("orderAssistCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAccessibleName(TX.CARD_NAME)
        self._card = None
        self._view = None
        self._busy = False
        self._question: QuestionCard | None = None
        #: 想要多高排到下一拍才算（`_queue_height`）；`_force_height` = 这一拍宽度没变也要重算（内容变了）
        self._height_timer = QTimer(self)
        self._height_timer.setSingleShot(True)
        self._height_timer.setInterval(0)
        self._height_timer.timeout.connect(self._emit_height)
        self._force_height = False
        #: 上一次摆出来的样子（`_shape`）：一个字没变就不拆不建
        self._shape: tuple = ()
        #: 上一次发出去的 (最矮, 最高)，与那时的宽度（只在宽度变了时重算，免得 resize 与 heightForWidth 来回）
        self._wanted: tuple = ()
        self._fit_width = -1
        self._min_body = T.px(MIN_BODY_PX)
        #: 同一单换了样子重摆之后，卡里面要滚回到的位置（滚动条的范围排好之后放回去一次）
        self._restore_to: int | None = None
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
        # 不定高：给多高由外面（对话页那根分隔条）定，装不下就在这里面滚
        self._scroll.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        self._scroll.setMinimumHeight(T.px(40))
        self._body = QWidget()
        self._body.setObjectName("assistBody")
        self._body_v = QVBoxLayout(self._body)
        self._body_v.setContentsMargins(0, 0, 0, 0)
        self._body_v.setSpacing(T.px(6))
        self._scroll.setWidget(self._body)
        vbar = self._scroll.verticalScrollBar()
        vbar.rangeChanged.connect(self._on_range_changed)
        # 人自己滚了（拖滚动条、滚轮、点箭头）：重摆之前那个位置不再替他放回去
        vbar.actionTriggered.connect(self._forget_restore)
        self._body.installEventFilter(self)
        v.addWidget(self._scroll, 1)
        self.hide()

    # ---- 露 / 藏 ----

    def setVisible(self, visible: bool) -> None:  # noqa: N802 - show() / hide() 都走这里
        was = not self.isHidden()
        super().setVisible(visible)
        now = not self.isHidden()
        if now != was:
            self.visibility_changed.emit(now)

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

    def set_min_body(self, px: int) -> None:
        """卡里面那一块（不收起时）最矮多少像素（对话页照 ui.yaml `chat.assist_min_px` 交进来，已按字号缩放）。"""
        px = max(T.px(40), int(px))
        if px != self._min_body:
            self._min_body = px
            self._queue_height(force=True)

    def head_height(self) -> int:
        """收起时整张卡多高：上下留白 + 收起那一行。"""
        m = self.layout().contentsMargins()
        return m.top() + self._fold.sizeHint().height() + m.bottom()

    def content_height(self, width: int | None = None) -> int:
        """整张卡在 `width` 宽（缺省眼前这么宽）时**不滚**要多高：收起那一行 + 卡里面那一块按这么宽折了行有多高。
        收着时就是收起那一行。卡里面那一块问 `heightForWidth`（选项键、开场一句都会折行，光看 sizeHint 会少算）。"""
        head = self.head_height()
        if self.folded():
            return head
        lay = self.layout()
        m = lay.contentsMargins()
        w = int(width if width is not None else self.width())
        inner = max(T.px(80), w - m.left() - m.right())
        body = self._body_v
        if body.hasHeightForWidth():
            body_h = body.totalHeightForWidth(inner)
        else:
            body_h = body.totalSizeHint().height()
        return head + lay.spacing() + max(0, body_h) + T.px(_BODY_SLACK)

    def wanted_heights(self, width: int | None = None) -> tuple:
        """(最矮, 最高)：见 `height_wanted`。"""
        full = self.content_height(width)
        if self.folded():
            return full, full
        head = self.head_height()
        low = head + min(full - head, self._min_body)
        return low, full

    def set_busy(self, on: bool) -> None:
        """后台在问推荐（10～30 秒）：只记着，**选项与键照常能点**（2026-12-12）。

        原先问推荐那一阵整张卡的键全灰着——主色那几颗（推荐的、「放进已制合同」）样式表上没有灰着的样子，看着和能点的
        一模一样，点了什么都不发生，正是用户报的「选了什么都没发生」。人这时点了哪一个照常写进去（写是当场在界面线程上做完的），
        推荐回来再照新的那一份重摆。"""
        self._busy = bool(on)

    @staticmethod
    def _shape_of(card, view) -> tuple:
        """一张卡摆出来的样子（题本身不算：眼前这一题那一块自己比样子，`QuestionCard.set_question`）。"""
        if card is None:
            return ()
        in_flow = view is not None and getattr(view, "in_flow", False)
        q = view.question if in_flow else None
        return (int(card.order_id), str(card.head or ""), int(card.step or 0), str(card.state_line or ""),
                tuple(getattr(card, "steps", ()) or ()), str(getattr(card, "project", "") or ""),
                str(card.opening or ""), tuple(str(x) for x in (card.glass or ())),
                tuple(str(x) for x in (card.checks or ())),
                bool(card.attention or card.items or card.glass), view is None, bool(in_flow), q is None,
                int(getattr(view, "skipped", 0) or 0) if in_flow else 0)

    def show_card(self, card, view=None, *, stuck=None) -> None:
        """照一张卡与「一次问一题」那一份（`flow.View`；不给 = 不摆题也不摆回到对话那颗键）重摆。没有要摆的就藏起来。
        **样子一个字没变就什么都不拆**（`_shape_of`，2026-12-12 用户第 7 条：资源页每一次后台重算、推荐回来都走到这里，
        原先每次整块重建，卡里面滚到哪儿跟着回到顶上）；样子变了才重建别的几行，同一单滚到哪儿照留、换成别的单回到顶上。
        **眼前这一题那一块留着不拆**（2026-12-12 复核）：整块重建的话「其他」里写了一半的字跟着没了、按着没松手的那颗键
        被删掉——交给它自己比样子、该换才换（`QuestionCard.set_question`）。"""
        in_flow = view is not None and getattr(view, "in_flow", False)
        q = view.question if in_flow else None
        shape = self._shape_of(card, view)
        if shape and shape == self._shape and not self.isHidden():
            self._card = card
            self._view = view
            if q is not None and self._question is not None:
                self._question.set_question(q, left=view.left, stuck=stuck)
            return
        same_order = (self._card is not None and card is not None
                      and int(card.order_id) == int(self._card.order_id) and bool(self._shape))
        vbar = self._scroll.verticalScrollBar()
        self._restore_to = int(vbar.value()) if same_order else 0
        if not same_order:
            # 换了一单就先回到顶上：两张卡一样高时滚动范围不变、`rangeChanged` 不发，光等它会停在上一单的位置
            # （Win7 那套 PySide2 全套跑时实见，2026-12-13）
            vbar.setValue(0)
        self._card = card
        self._view = view
        keep = self._question if q is not None else None
        if keep is not None:
            self._body_v.removeWidget(keep)          # 先拿出来，不跟着别的几行一起拆
        self._question = None
        self._clear(self._body_v)
        if card is None or not (card.attention or card.items or card.glass or getattr(card, "project", "")):
            if keep is not None:
                keep.hide()
                keep.deleteLater()
            self._shape = ()
            self._restore_to = None
            self.hide()
            return
        self._shape = shape
        self._fold.set_summary(card.state_line or card.head)
        head = QLabel(card.head)
        head.setObjectName("assistHead")
        head.setWordWrap(True)
        self._body_v.addWidget(head)
        steps = _StepBar()
        steps.set_names(getattr(card, "steps", ()) or ())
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
                    keep.fix_picked.connect(self.fix_picked)
                keep.set_question(q, left=view.left, stuck=stuck)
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
        self.show()
        self._apply_fold()

    # ---- 内部 ----

    def _on_fold(self, folded: bool) -> None:
        self._apply_fold()
        self.fold_toggled.emit(bool(folded))

    def _apply_fold(self) -> None:
        """收着就藏起卡里面那一块；再告诉外面想要多高（`height_wanted`）。"""
        self._scroll.setVisible(not self._fold.folded())
        self._queue_height(force=True)

    def _queue_height(self, force: bool = False) -> None:
        """排到下一拍再算想要多高（几下并成一次）。**不当场发**：这一下常常是在这张卡自己的 resize 事件里、
        或卡刚露出来那一刻补发的那次 resize 里，当场去改外面的高度，卡的新尺寸那一次 resize 会被 Qt 吞掉
        （`sendPendingMoveAndResizeEvents` 发完才清标记），卡里面的布局就停在旧的高度上——量出来视口只剩 40 像素。"""
        self._force_height = self._force_height or bool(force)
        self._height_timer.start()

    def _emit_height(self) -> None:
        """想要的 (最矮, 最高) 变了才发（同一个宽度下内容没变不发，免得分隔条与 resize 来回）。"""
        force, self._force_height = self._force_height, False
        try:
            if self._card is None or self.isHidden():
                return
            width = self.width()
            if not force and width == self._fit_width:
                return
            wanted = self.wanted_heights(width)
            self._fit_width = width
            if wanted != self._wanted:
                self._wanted = wanted
                self.height_wanted.emit(int(wanted[0]), int(wanted[1]))
        except RuntimeError:                 # 这张卡在等的时候已经拆掉了
            return

    def _on_range_changed(self, _lo: int, hi: int) -> None:
        """重摆之后卡里面的滚动范围排好了：滚回重摆之前那个位置（同一单）或顶上（别的单）；
        卡里面的内容变了（「其他」露出来、换了一题）也顺手重算想要多高。"""
        target = self._restore_to
        if target is not None:
            vbar = self._scroll.verticalScrollBar()
            vbar.setValue(min(int(target), int(hi)))
            if hi >= target:
                self._restore_to = None
        self._queue_height(force=True)

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802 - 卡里面那一块的内容变了（换题、「其他」露出来）：重算想要多高
        if obj is self._body and ev.type() == QEvent.Type.LayoutRequest and self._card is not None:
            self._queue_height(force=True)
        return super().eventFilter(obj, ev)

    def _forget_restore(self, _action: int = 0) -> None:
        self._restore_to = None

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._card is not None and self.width() != self._fit_width:
            self._queue_height()

    @staticmethod
    def _clear(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()

"""订单助手卡上的「一次问一题」（2026-12-12 用户第 3 条，`bll/order_assist/flow.py`）。

用户原话：订单助手要像 Claude Code 那样——程序定步骤的先后，对话一次只问一题：几个选项、最多一个标「推荐」、「其他」自己写。

样子（从上往下）：第几步 · 还有几题（一行灰字，数据）→ 题目（一句问话，数据）→ 这一项此刻的样子（一行灰字，数据）
→ 一竖排选项：每个选项一颗键（键上是值本身或动作的名字，推荐的那一个主色、后面「（推荐）」），下面一行灰字是出处，
推荐的那一个再一行理由（AI 说的话，程序核过 = 数据）→「其他」（点了下面露出一个三行的框，写了字「确定」才亮）→「跳过」。

**点一个选项就是答了**（不再另点一次「确定」：2026-11-05 用户「最好让用户尽量少点按钮」，人点的那一下就是确认，铁律 2）；
只有「其他」要先写字再「确定」。这个控件一件业务都不做：发 `answered(题, 选项键, 写的字)` / `skipped(题)`，
控制器（`activity/order_assist_controller.py`）照资源页现成的那几条路去写。

选项键会折行（长的地址、配置在 320px 的 AI 栏里照样看得全），借明言AI 空对话那几颗示例问题的折行键（`SuggestChip`）。
铁律 12：键上只有名字或值，灰字是数据；铁律 13：「其他」那一格起码三行（`keep_lines`）；铁律 5：纯文字。

**人手底下不换题**（2026-12-12 复核）：卡片跟着资源页每一次后台重算、推荐回来重摆，原先每次整题拆掉重建——「其他」里写了一半的字
跟着没了，按下去还没松开的那颗键被删掉、`clicked` 不发。现在 `set_question` 摆的样子一个字没变就什么都不动；同一项的题变了
（推荐回来、材料变了）重摆时把「其他」开没开、写的字、光标带过去；有键正按着、或「其他」里有字有光标而换成了别的项的题，
先攒着（`_pending`），隔一会儿再看，松手 / 写完 / 光标离开了再摆。

`FlowAnswerLine`：对话里那一行「订单助手：磨边：精磨四边」（人在卡上点过的，`chat_activity._turn_widgets` 摆）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout,
                               QWidget)

from bll.order_assist import flow as F
from bll.order_assist import text as TX
from bll.widgets import theme as T
from ui.styles.loader import set_btn_role
from ui.widgets.chat_bubbles import SuggestChip
from ui.widgets.min_rows import keep_lines
from ui.widgets.note_line import NoteLine
from ui.widgets.tips import data_tip


#: 人手底下正忙着、这一次先不重摆时隔多久再看一次（毫秒）
_RETRY_MS = 250


def _sig(q, left: int) -> tuple:
    """一题摆出来的样子（一个字没变就不重摆）。"""
    if q is None:
        return ()
    return (q.qid, q.title, q.head, q.step_name, int(left or 0), bool(q.other),
            tuple((o.key, o.label, o.note, o.quote, bool(o.recommended), o.why) for o in q.options))


class QuestionCard(QFrame):
    """一题。`set_question(题, left=还有几题)` 重摆；`answered` / `skipped` 只说人点了什么。"""

    answered = Signal(str, str, str)        # (题, 选项键或 flow.OTHER, 「其他」里写的字)
    skipped = Signal(str)                   # 题

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("questionCard")
        self._q: F.Question | None = None
        self._sig: tuple = ()
        self._pending = None                # 人手底下正忙着时攒着的那一份 (题, 还有几题)
        self._dying: list = []              # 刚拆下来、等 deleteLater 的那几行（`_clear`）
        self._v = QVBoxLayout(self)
        self._v.setContentsMargins(0, 0, 0, 0)
        self._v.setSpacing(T.px(4))
        self._other_box: QWidget | None = None
        self._other_edit: QPlainTextEdit | None = None
        self._other_ok: QPushButton | None = None

    # ---- 摆 ----

    def question(self) -> F.Question | None:
        return self._q

    def _pressed(self) -> bool:
        """有一颗键正按着（还没松手）：这时重摆会把它删掉，松手时 `clicked` 不发。"""
        return any(b.isDown() for b in self.findChildren(QAbstractButton))

    def _typing(self) -> bool:
        """「其他」里写着字、光标还在里面。"""
        edit = self._other_edit
        return edit is not None and edit.hasFocus() and bool(edit.toPlainText().strip())

    def set_question(self, q: F.Question | None, *, left: int = 0) -> None:
        sig = _sig(q, left)
        if sig and sig == self._sig:
            self._q = q                     # 摆的样子一个字没变：只换成这一份，键与「其他」一个都不动
            self._pending = None
            return
        same_item = (q is not None and self._q is not None and q.item_key == self._q.item_key
                     and q.step == self._q.step)
        if self._pressed() or (self._typing() and not same_item):
            # 人手底下正忙着：先攒着，过一会儿再看（松手、写完、光标离开了再摆）
            first = self._pending is None
            self._pending = (q, left)
            if first:
                QTimer.singleShot(_RETRY_MS, self._apply_pending)
            return
        self._pending = None
        carry = self._other_state() if same_item else None
        self._q = q
        self._sig = sig
        self._clear()
        if q is None:
            return
        self._render(q, left)
        if carry is not None:
            self._restore_other(*carry)

    def _apply_pending(self) -> None:
        try:
            pending, self._pending = self._pending, None
            if pending is not None:
                self.set_question(pending[0], left=pending[1])
        except RuntimeError:            # 这一块在等的时候已经拆掉了
            return

    def _other_state(self):
        """「其他」此刻的样子：(开着没有, 写的字, 光标在不在里面)；没开也没写回 None。"""
        box, edit = self._other_box, self._other_edit
        if box is None or edit is None:
            return None
        text = edit.toPlainText()
        if box.isHidden() and not text:
            return None
        return not box.isHidden(), text, edit.hasFocus()

    def _restore_other(self, opened: bool, text: str, focused: bool) -> None:
        if self._other_box is None or self._other_edit is None:
            return
        if opened:
            self._other_box.show()
        self._other_edit.setPlainText(text)
        self._other_edit.moveCursor(QTextCursor.MoveOperation.End)
        if focused:
            self._other_edit.setFocus()

    def _render(self, q: F.Question, left: int) -> None:
        step = NoteLine(f"{q.step_name} · {TX.LEFT.format(n=max(1, int(left or 0)))}")
        step.setObjectName("questionStep")
        self._v.addWidget(step)
        title = QLabel(q.title)
        title.setObjectName("questionTitle")
        title.setWordWrap(True)
        title.setTextFormat(Qt.TextFormat.PlainText)
        self._v.addWidget(title)
        if q.head:
            head = NoteLine(q.head)
            head.setObjectName("questionHead")
            self._v.addWidget(head)
        for opt in q.options:
            self._v.addWidget(self._option(opt))
        if q.other:
            self._v.addWidget(self._other())
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(T.px(6))
        skip = QPushButton(TX.SKIP)
        skip.setObjectName("questionSkip")
        set_btn_role(skip, "ghost")
        skip.clicked.connect(lambda _c=False, qid=q.qid: self.skipped.emit(qid))
        rl.addWidget(skip)
        rl.addStretch()
        self._v.addWidget(row)

    def _option(self, opt: F.Option) -> QWidget:
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.px(1))
        text = f"{opt.label}（{TX.RECOMMENDED}）" if opt.recommended else opt.label
        btn = SuggestChip(text)
        btn.setObjectName("assistChoice")
        btn.setProperty("class", "assistChoice")
        set_btn_role(btn, "primary" if opt.recommended else "outline")
        tip = "\n".join(x for x in (opt.note, opt.quote) if x)
        if tip:
            data_tip(btn, tip)
        qid = self._q.qid if self._q is not None else ""
        btn.clicked.connect(lambda _c=False, k=opt.key, q=qid: self.answered.emit(q, k, ""))
        v.addWidget(btn)
        if opt.note:
            note = NoteLine(opt.note)
            note.setObjectName("questionNote")
            v.addWidget(note)
        if opt.recommended and opt.why:
            why = NoteLine(opt.why)
            why.setObjectName("questionWhy")
            v.addWidget(why)
        return box

    def _other(self) -> QWidget:
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.px(4))
        btn = QPushButton(TX.OTHER_OPTION)
        btn.setObjectName("questionOther")
        set_btn_role(btn, "outline")
        btn.clicked.connect(self._open_other)
        v.addWidget(btn)
        self._other_box = QWidget()
        ov = QVBoxLayout(self._other_box)
        ov.setContentsMargins(0, 0, 0, 0)
        ov.setSpacing(T.px(4))
        self._other_edit = QPlainTextEdit()
        self._other_edit.setObjectName("questionOtherEdit")
        self._other_edit.setAccessibleName(TX.OTHER_OPTION)
        keep_lines(self._other_edit)
        ov.addWidget(self._other_edit)
        okrow = QHBoxLayout()
        okrow.setContentsMargins(0, 0, 0, 0)
        self._other_ok = QPushButton(TX.OK)
        self._other_ok.setObjectName("questionOtherOk")
        set_btn_role(self._other_ok, "primary")
        self._other_ok.setEnabled(False)
        self._other_ok.clicked.connect(self._send_other)
        self._other_edit.textChanged.connect(self._sync_other_ok)
        okrow.addWidget(self._other_ok)
        okrow.addStretch()
        ov.addLayout(okrow)
        self._other_box.hide()
        v.addWidget(self._other_box)
        return box

    # ---- 「其他」 ----

    def _open_other(self) -> None:
        if self._other_box is None or self._other_edit is None:
            return
        self._other_box.show()
        self._other_edit.setFocus()

    def _sync_other_ok(self) -> None:
        if self._other_ok is not None and self._other_edit is not None:
            self._other_ok.setEnabled(bool(self._other_edit.toPlainText().strip()))

    def _send_other(self) -> None:
        if self._q is None or self._other_edit is None:
            return
        text = " ".join(self._other_edit.toPlainText().split())
        if text:
            self.answered.emit(self._q.qid, F.OTHER, text)

    # ---- 内部 ----

    def _clear(self) -> None:
        """拆掉眼前这一题的那几行。拆下来的先摘出这一块（不再是它的子控件：这一块留着接着用，按名字找键的找不到旧的），
        Python 这边攥着到下一次拆时再放（正在发 `clicked` 的那颗键这时候不能被回收），真删交给 `deleteLater`。"""
        self._other_box = None
        self._other_edit = None
        self._other_ok = None
        self._dying = []
        while self._v.count():
            item = self._v.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                self._dying.append(w)
                w.deleteLater()


class FlowAnswerLine(QLabel):
    """对话里那一行「订单助手：磨边：精磨四边」：人在订单助手卡上点过的（数据，不问模型）。"""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("flowAnswer")
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

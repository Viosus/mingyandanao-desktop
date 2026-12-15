"""对话里那张「启用某个助手？」的小卡（2026-12-14 用户第 3 条：「当提起任何工作相关的流程的时候，相关的助手已经可以跳出来
和用户确认要不要启用助手了。」）。

明言AI 听出人说的事对得上某个助手时调 `assistant_offer`（`bll/ai/assistant_tools.py`），对话页把它交回的那一项摆成这张卡：
一行问题（「启用订单助手：客户 · 项目 · 订单号？」）+「启用」「不用」两颗键。人点「启用」才换（对话页 `_accept_offer`），
点了之后两颗键收起、那一行写结果；「不用」整张收起。确认框只剩问题 + 对象名（铁律 12）。纯界面：只摆、只发信号。
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from bll.widgets.theme import T
from ui.styles.loader import mark_card, set_btn_role, wire_button_cursors

ACCEPT = "启用"
DECLINE = "不用"


def question(offer: dict) -> str:
    """那一行问题：启用 X：对象？（对象就是那一单的客户 · 项目 · 订单号；别的助手没有对象）"""
    name = str((offer or {}).get("name") or "").strip() or "助手"
    title = str((offer or {}).get("title") or "").strip()
    return f"启用{name}：{title}？" if title else f"启用{name}？"


class AssistantOfferCard(QFrame):
    """一张「启用 X？」的小卡。点「启用」发 `accepted(那一项)`，点「不用」发 `declined()` 并收起。"""

    accepted = Signal(dict)
    declined = Signal()

    def __init__(self, offer: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("assistantOfferCard")
        mark_card(self)
        self.offer = dict(offer or {})
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(14), T.px(10), T.px(14), T.px(10))
        col.setSpacing(T.px(6))
        self._question = QLabel(question(self.offer))
        self._question.setObjectName("assistantOfferQuestion")
        self._question.setWordWrap(True)
        col.addWidget(self._question)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(T.px(8))
        self._said = QLabel("")
        self._said.setObjectName("assistantOfferSaid")
        self._said.setWordWrap(True)
        self._said.hide()
        row.addWidget(self._said, 1)
        row.addStretch()
        self._no = QPushButton(DECLINE)
        self._no.setObjectName("assistantOfferNo")
        set_btn_role(self._no, "ghost")
        self._no.clicked.connect(self._decline)
        row.addWidget(self._no)
        self._yes = QPushButton(ACCEPT)
        self._yes.setObjectName("assistantOfferYes")
        set_btn_role(self._yes, "primary")
        self._yes.clicked.connect(lambda: self.accepted.emit(dict(self.offer)))
        row.addWidget(self._yes)
        col.addLayout(row)
        wire_button_cursors(self)

    def _decline(self) -> None:
        self.declined.emit()
        self.hide()

    def show_said(self, text: str, *, done: bool) -> None:
        """点了「启用」之后的结果：成了收起两颗键；没成留着键能再点，那一句写原因。"""
        try:
            self._said.setText(str(text or ""))
            self._said.setVisible(bool(text))
            self._yes.setVisible(not done)
            self._no.setVisible(not done)
        except RuntimeError:
            pass

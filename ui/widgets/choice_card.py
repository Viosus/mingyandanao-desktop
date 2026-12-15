"""对话里那几颗可点的选项（2026-12-15「助手」：明言AI 问话时带上几个答案）。

用户 2026-12-15 要「系统性构建一套 agent 创建的 0 学习成本的模式」，问「明言AI 问你的时候你怎么答」时选了「再加可点的选项」
（做成通用的，别的对话也能用）。明言AI 调 `ask_choices`（`bll/ai/agent_tools.py`），对话页把它交回的那一项摆成这张卡：
一行问题（模型写的，数据）+ 一排选项键（放不下折行，`ui/widgets/wrap_row.WrapRow`）。**点一颗 = 那几个字当他的下一句发出去**
（对话页 `send_choice`）；他自己打字也行。这一轮之后他发出任何一句，这张卡就灰掉（`retire`），点不了老问题。
键上只有选项本身（铁律 5、12）；纯界面：只摆、只发信号。
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout, QWidget

from bll.widgets.theme import T
from ui.styles.loader import mark_card, set_btn_role, wire_button_cursors
from ui.widgets.wrap_row import WrapRow


class ChoiceCard(QFrame):
    """一张选项卡。点一颗发 `chosen(那几个字)`；`retire()` 之后全灰。"""

    chosen = Signal(str)

    def __init__(self, question: str, options, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("choiceCard")
        mark_card(self)
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(14), T.px(10), T.px(14), T.px(10))
        col.setSpacing(T.px(6))
        text = " ".join(str(question or "").split())
        self._question = QLabel(text)
        self._question.setObjectName("choiceCardQuestion")
        self._question.setWordWrap(True)
        self._question.setVisible(bool(text))
        col.addWidget(self._question)
        row = WrapRow(spacing=T.px(8))
        self._buttons: list[QPushButton] = []
        for option in options or ():
            label = " ".join(str(option or "").split())
            if not label:
                continue
            btn = QPushButton(label)
            btn.setObjectName("choiceCardOption")
            set_btn_role(btn, "outline")
            btn.clicked.connect(lambda _=False, t=label: self._pick(t))
            row.addWidget(btn)
            self._buttons.append(btn)
        col.addLayout(row)
        wire_button_cursors(self)

    def options(self) -> list[str]:
        return [b.text() for b in self._buttons]

    def _pick(self, text: str) -> None:
        if self.is_retired():
            return
        self.chosen.emit(text)

    def retire(self) -> None:
        """他已经往下说了：这几颗不再能点（卡留着，看得到当时问了什么）。"""
        for btn in self._buttons:
            try:
                btn.setEnabled(False)
            except RuntimeError:
                pass

    def is_retired(self) -> bool:
        return not any(b.isEnabled() for b in self._buttons)

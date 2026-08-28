"""阶段底栏：本阶段摘要 + 一枚「下一步」按钮 + 一枚「问 AI」。

定位（2026-08-28 用户反馈第 9 条）：阶段条告诉你「在第几步」，这条底栏告诉你
「这步怎么样了、接下来干什么」。两个加起来才算把用户领着走，而不是丢在页面里。

「下一步」按的是 `stage_states()` 算出来的当前阶段，**不是**页面顺序——核对卡住
时它会一直指着核对，不会让人往下走（铁律 1）。
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from bll.widgets.theme import T
from bll.workflow.stages import StageState, current_stage, summary_text
from ui.styles.loader import refresh_style, set_btn_role, wire_button_cursors


class StageFooter(QFrame):
    """一行摘要 + 两枚按钮。没有阶段数据时整条隐藏。"""

    #: 请求跳到某页（与 PageActivity.navigate 同签名）
    navigate = Signal(str, object)
    #: 请求把这句话丢给 AI 问
    ask_ai = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("stageFooter")
        # 48 而不是 40：按钮 min-height 32 加上下 4px 边距，40 会把按钮下沿裁掉
        self.setFixedHeight(T.px(48))

        row = QHBoxLayout(self)
        row.setContentsMargins(T.px(16), T.px(4), T.px(16), T.px(4))
        row.setSpacing(T.px(10))

        self._text = QLabel("")
        self._text.setObjectName("stageFooterText")
        row.addWidget(self._text, stretch=1)

        self._next = QPushButton("")
        set_btn_role(self._next, "outline")
        self._next.clicked.connect(self._on_next)
        self._next.hide()
        row.addWidget(self._next)

        self._ask = QPushButton("问 AI")
        set_btn_role(self._ask, "muted")
        self._ask.clicked.connect(self._on_ask)
        row.addWidget(self._ask)

        self._target: tuple[str, dict] | None = None
        self._question = ""
        wire_button_cursors(self)

    def set_states(self, states: list[StageState]) -> None:
        self._text.setText(summary_text(states))
        cur = current_stage(states)

        tone = "blocked" if cur is not None and cur.state == "blocked" else "normal"
        self._text.setProperty("tone", tone)
        refresh_style(self._text)

        if cur is None or not cur.next_hint:
            self._target = None
            self._next.hide()
        else:
            # 用 hint_target 而不是 page：引导的落点常常不是本阶段的页面
            # （图纸缺料单时要去接单页导入）
            self._target = cur.hint_target
            self._next.setText(cur.next_hint)
            self._next.show()

        # 「问 AI」问的是当前这步的实际情况，不是一句泛泛的「怎么办」
        self._question = (
            f"我现在在「{cur.title}」这一步：{cur.detail}我该怎么做？"
            if cur is not None else "我现在该做什么？")

    def _on_next(self) -> None:
        if self._target is not None:
            self.navigate.emit(self._target[0], self._target[1])

    def _on_ask(self) -> None:
        self.ask_ai.emit(self._question)

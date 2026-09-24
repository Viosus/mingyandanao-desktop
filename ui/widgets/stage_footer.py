"""阶段底栏：一枚「下一步」按钮 + 一枚「问 AI」，卡住时另加一句原因。

定位（2026-08-28 用户反馈第 9 条）：阶段条告诉你「在第几步」，这条底栏告诉你
「接下来干什么」。

「下一步」按的是 `stage_states()` 算出来的当前阶段，**不是**页面顺序——核对卡住
时它会一直指着核对，不会让人往下走（铁律 1）。

2026-09-08：原先这里常显 `summary_text()` 那句「N/5 步已完成 · 当前：…」，用户点名
要删（每页都挂着、每次刷新都变）。现在**只有卡住时**说一句为什么卡住——那种时候不说话，
人会以为是自己的操作没生效。`bll.workflow.stages.summary_text()` 本身留着给 AI 答话用。
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from bll.widgets.theme import T
from bll.workflow.stages import StageState, current_stage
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
        self.hide()             # 还没算过阶段就不说话（set_states 之后按实际情况出来）

    def set_states(self, states: list[StageState]) -> None:
        cur = current_stage(states)
        # 2026-09-08 用户第 2 条：「2/5 步已完成 · 当前：…」这句每页都挂着、每次刷新都变，
        # 属于用户点名要删的那一类提示，**只在卡住时留一句**——被拦下来的时候不说话，
        # 人会以为是自己操作没生效（铁律 3、6）。其余情况这一栏只剩右边两枚按钮。
        blocked = cur is not None and cur.state == "blocked"
        self._text.setText(f"{cur.title}这一步卡住了：{cur.detail}" if blocked else "")
        self._text.setProperty("tone", "blocked" if blocked else "normal")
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
        self._sync_visibility(blocked)

    def _sync_visibility(self, blocked: bool) -> None:
        """没卡住、也没有「下一步」可指的时候，整条收起来（2026-09-24 改版）。

        得到式外壳的内容区底下不该常挂一条只有「问 AI」的色带——那颗键平时的活儿已经由
        内容区顶上的明言AI 开关接了；**卡住时与有下一步可指时照旧出来**（被拦下来不说话，
        人会以为是自己的操作没生效）。
        """
        self.setVisible(bool(blocked or self._target is not None))

    def _on_next(self) -> None:
        if self._target is not None:
            self.navigate.emit(self._target[0], self._target[1])

    def _on_ask(self) -> None:
        self.ask_ai.emit(self._question)

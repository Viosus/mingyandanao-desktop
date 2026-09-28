"""提示条：刚做那一下的结果（一句话）+ 至多两枚动作键。

**2026-09-28 铁律 12 起它只装结果**：人刚做的那一下成没成、做到哪、做不成的原因——一句话说完就停；
闲着时不露面（`clear()`），不写「先去资源页导入」这类指路的话。**只为指路的跳转键不再摆**
（「去核对页」「去资源页导入」都删了）；留下的动作键只有「重试」这种重做刚才那一下的，
和报价页「报价完成，回去出…」那颗（它是回程动作，不是指路）。API 一个字没改——各页的 `_hint` /
`_bar` 对象与 Win7 弹窗排查读的都是它。

用法：
    bar = HintBar()
    bar.show_hint("列不出订单：打不开数据库——原因", alt_action="重试", alt_signal="retry")
    bar.triggered.connect(page._on_bar_action)

样式在 base.qss 的 #hintBar 段；纯文字按钮，无图标（铁律 5）。
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from ui.styles.loader import set_btn_role, wire_button_cursors


class HintBar(QFrame):
    """一行提示 + 至多两个跳转/动作按钮。无内容时自动隐藏。"""

    #: (page_key, params) —— 与 PageActivity.navigate 同签名，可直接 connect 过去
    navigate = Signal(str, object)
    #: 自定义动作（不跳页的那种，如「立即重跑核对」）
    triggered = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("hintBar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(10)

        self._text = QLabel("")
        self._text.setObjectName("hintBarText")
        self._text.setWordWrap(True)
        layout.addWidget(self._text, stretch=1)

        self._action = QPushButton("")
        set_btn_role(self._action, "outline")
        self._action.clicked.connect(self._on_action)
        self._action.hide()
        layout.addWidget(self._action)

        self._alt = QPushButton("")
        set_btn_role(self._alt, "muted")
        self._alt.clicked.connect(self._on_alt)
        self._alt.hide()
        layout.addWidget(self._alt)

        self._target: tuple[str, dict | None] | None = None
        self._alt_signal = ""
        wire_button_cursors(self)
        self.hide()

    # ---- 展示 ----

    def show_hint(
        self,
        text: str,
        *,
        action: str = "",
        page: str = "",
        params: dict | None = None,
        alt_action: str = "",
        alt_signal: str = "",
        kind: str = "info",
    ) -> None:
        """显示一条提示。

        `action` + `page` 给出跳转按钮；`alt_action` + `alt_signal` 给出
        不跳页的动作按钮（点了发 triggered 信号）。两者都可省。
        `kind`: info | warn —— 决定左边线颜色。
        """
        self._text.setText(text)
        self.setProperty("kind", kind)

        if action and page:
            self._target = (page, params)
            self._action.setText(action)
            self._action.show()
        else:
            self._target = None
            self._action.hide()

        if alt_action and alt_signal:
            self._alt_signal = alt_signal
            self._alt.setText(alt_action)
            self._alt.show()
        else:
            self._alt_signal = ""
            self._alt.hide()

        self.show()
        from ui.styles.loader import refresh_style

        refresh_style(self)

    def clear(self) -> None:
        self._text.clear()
        self._target = None
        self._alt_signal = ""
        self.hide()

    # ---- 交互 ----

    def _on_action(self) -> None:
        if self._target is not None:
            self.navigate.emit(self._target[0], self._target[1])

    def _on_alt(self) -> None:
        if self._alt_signal:
            self.triggered.emit(self._alt_signal)

"""对话页的消息组件：用户/助手气泡、工具调用卡、写操作确认卡（UI 纯文字，禁图标）。

样式在 ui/styles/pages/chat.qss；本文件只搭结构与交互。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ui.styles.loader import set_btn_role, wire_button_cursors

_BUBBLE_MAX_WIDTH = 760
_TOOL_RESULT_LIMIT = 400


def _selectable(label: QLabel) -> QLabel:
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class MessageBubble(QFrame):
    """一条消息气泡。role: user / assistant。append_text 供流式增量。"""

    def __init__(self, role: str, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.role = role
        self.setObjectName("chatUserBubble" if role == "user" else "chatAssistantBubble")
        self.setMaximumWidth(_BUBBLE_MAX_WIDTH)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        self._label = _selectable(QLabel(text))
        layout.addWidget(self._label)

    def text(self) -> str:
        return self._label.text()

    def set_text(self, text: str) -> None:
        self._label.setText(text)

    def append_text(self, piece: str) -> None:
        self._label.setText(self._label.text() + piece)


class ToolCard(QFrame):
    """工具调用透明卡：名称 + 参数 +（结果到达后）结果摘要。"""

    def __init__(self, name: str, arguments: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("toolCard")
        self.setMaximumWidth(_BUBBLE_MAX_WIDTH)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(2)
        title = QLabel(f"工具调用 · {name}")
        title.setProperty("class", "toolTitle")
        layout.addWidget(title)
        args = (arguments or "").strip()
        if args and args != "{}":
            body = _selectable(QLabel(args if len(args) <= 200 else args[:200] + "…"))
            body.setProperty("class", "toolBody")
            layout.addWidget(body)
        self._result = _selectable(QLabel(""))
        self._result.setProperty("class", "toolBody")
        self._result.hide()
        layout.addWidget(self._result)

    def set_result(self, result: str) -> None:
        text = (result or "").strip()
        if len(text) > _TOOL_RESULT_LIMIT:
            text = text[:_TOOL_RESULT_LIMIT] + "…（已截断）"
        self._result.setText(f"结果：{text}")
        self._result.show()


class ConfirmCard(QFrame):
    """写操作确认卡（铁律 2 的 UI 落点）：参数原值回显，点确认才执行。"""

    decided = Signal(bool)

    def __init__(self, name: str, description: str, arguments: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("confirmCard")
        self.setMaximumWidth(_BUBBLE_MAX_WIDTH)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(4)
        title = QLabel(f"待确认的写操作 · {name}")
        title.setProperty("class", "confirmTitle")
        layout.addWidget(title)
        if description:
            desc = _selectable(QLabel(description))
            desc.setProperty("class", "confirmBody")
            layout.addWidget(desc)
        args = _selectable(QLabel(f"参数原值：\n{arguments}"))
        args.setProperty("class", "confirmBody")
        layout.addWidget(args)

        row = QHBoxLayout()
        row.setSpacing(8)
        self._ok = QPushButton("确认执行")
        set_btn_role(self._ok, "primary")
        self._cancel = QPushButton("取消")
        set_btn_role(self._cancel, "muted")
        row.addWidget(self._ok)
        row.addWidget(self._cancel)
        row.addStretch()
        layout.addLayout(row)

        self._state = QLabel("")
        self._state.setProperty("class", "confirmState")
        self._state.hide()
        layout.addWidget(self._state)

        self._ok.clicked.connect(lambda: self._decide(True))
        self._cancel.clicked.connect(lambda: self._decide(False))
        wire_button_cursors(self)

    def _decide(self, approved: bool) -> None:
        self._ok.setEnabled(False)
        self._cancel.setEnabled(False)
        self._state.setText("已确认，执行中…" if approved else "已取消，未执行。")
        self._state.show()
        self.decided.emit(approved)

    def mark_done(self, result: str) -> None:
        text = (result or "").strip()
        if len(text) > _TOOL_RESULT_LIMIT:
            text = text[:_TOOL_RESULT_LIMIT] + "…"
        self._state.setText(text)
        self._state.show()

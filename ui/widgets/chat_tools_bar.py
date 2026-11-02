"""明言AI 的常用工具栏（2026-11-01）。

用户原话：「这个功能带来的还有ai会话窗口的常用工具栏，平常收起为一个图标，点击可以展开。」
拍板：工具栏先只放「优化转换规则」一样，以后新工具往 `TOOLS` 里加。

- 收起的时候就是输入框那一排的一枚图标键（「常用工具」，`toolbox`，在对话页 `chat_activity` 里建）；
  点一下这一条在输入框上面露出来，再点收起。点了其中一样也收起（「平常收起」）。
- 每一样是一颗「图标 + 名字」的键（铁律 12：键上只有名字，不挂悬停说明）；图标画出来（铁律 5 的界面元素）。
- 窄的时候（右半边 AI 栏 320、眼睛小窗）折行摆，不撑宽输入框（`brain/choice_chips.FlowLayout`）。
- 这里只管摆与发信号（`picked(工具键)`），点了之后做什么是对话页的事。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QPushButton, QWidget

from bll.widgets.chat_text import CHAT_TOOLS
from bll.widgets.theme import T
from ui.widgets.brain.choice_chips import FlowLayout
from ui.widgets.line_icons import bind_icon

#: 工具栏里的几样：(键, 名字, 图标)。键交给对话页（`ChatActivity.use_tool`）；名册在 bll 一份（网页版同用）
TOOLS = CHAT_TOOLS


class ChatToolsBar(QWidget):
    """输入框上面那一条常用工具。缺省藏着（收起），由对话页那颗「常用工具」键开合。"""

    #: 点了哪一样（`TOOLS` 里的键）
    picked = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("chatToolsBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        flow = FlowLayout(self, spacing=T.px(6))
        self._keys: dict[str, QPushButton] = {}
        for key, name, icon in TOOLS:
            btn = QPushButton(name)
            btn.setObjectName("chatToolChip")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setAccessibleName(name)
            bind_icon(btn, icon, token="accent.icon")
            btn.clicked.connect(lambda _=False, k=key: self.picked.emit(k))
            flow.addWidget(btn)
            self._keys[key] = btn
        self.hide()

    def button(self, key: str) -> QPushButton | None:
        """某一样那颗键（对话页给它挂新手引导的锚）。"""
        return self._keys.get(key)

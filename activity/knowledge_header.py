"""知识库的页头：「知识库」四个字 + 一排四段页签（2026-09-24 明言大脑电脑版改版「并页」）。

用户定的侧栏上只有一项「知识库」，原先分开的两页收进它下面：
- 记录库 = kb 页（`activity/kb_activity.py`）；
- 话术库 / 归一词典 / AI 规矩 = dict 页的三个页签（`activity/dict_activity.py`）。

两页顶上摆**同一个**页头，人看到的是一个知识库、四段内容；点到另一页的那一段就是一次跳转
（`go`），点同一页的那一段就是切页签。怎么跳由各页自己在 `on_pick` 里定——这里零业务、零导航，
只管摆出来和挪高亮。

**AI 契约不动**（「改名就是改名」）：`KNOWLEDGE_SEGMENTS` 里后三段的 key 就是 dict 页
`_TAB_INDEX` 的 key（`focus_dict` 用的那三个），显示名就是那三个页签原来的名字；
第一段的 key 就是 kb 页的页面 key。页面 key、页签名、动作名一个都没改。
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from bll.widgets.theme import T
from ui.widgets.segmented_tabs import SegmentedTabs

#: 知识库的五段，自左而右：(key, 显示名)。第一段是 kb 页，后四段是 dict 页的四个页签
#: （第五段「公司知识」2026-09-26 加：AI 在所有功能里按键取用的公司内容页；前四段的 key 一个没动）。
KNOWLEDGE_SEGMENTS = (
    ("kb", "记录库"),
    ("remarks", "话术库"),
    ("normalize", "归一词典"),
    ("skills", "AI 规矩"),
    ("pages", "公司知识"),
    # 2026-10-06：一个人自己记下的习惯与常用值（activity/memory_panel.py）。页头上只写两个字：
    # 写「我的记忆」时六段加起来 615px，超过工作区下限 600（AI 栏五五分会把对话栏往右挤）
    ("memory", "记忆"),
)

#: 页头上那一行大字（= 侧栏上那一项的名字）
KNOWLEDGE_TITLE = "知识库"


class KnowledgeHeader(QWidget):
    """`KnowledgeHeader("kb", on_pick)`：亮着 `current` 那一段；人点了哪段就调 `on_pick(key)`。"""

    def __init__(self, current: str, on_pick: Callable[[str], None],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("knowledgeHeader")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(T.px(16))

        self.title = QLabel(KNOWLEDGE_TITLE)
        self.title.setProperty("class", "pageTitle")
        row.addWidget(self.title)

        self.tabs = SegmentedTabs(list(KNOWLEDGE_SEGMENTS))
        self.tabs.set_current(current)
        self.tabs.picked.connect(on_pick)
        row.addWidget(self.tabs)
        row.addStretch()

    def set_current(self, key: str) -> None:
        """只挪高亮，不触发 `on_pick`（页面按自己的内容同步高亮时用）。"""
        self.tabs.set_current(key)

    def current(self) -> str:
        return self.tabs.current()

"""知识库的页头：「知识库」三个字 + 一排页签（2026-09-24 明言大脑电脑版改版「并页」）。

用户定的侧栏上只有一项「知识库」。2026-10-08 起它只剩一页（dict 页，`activity/dict_activity.py`）的几个页签：
归一词典 / AI 规矩 / 公司知识 / 行业通识（2026-10-26 加） / 用户记忆。原先第一段「常用功能」（原名记录库，kb 页）当天整个删了
（用户：「常用功能这个库直接删掉，用户的操作习惯可以 ai 总结直接存进个人记忆」）；`kb` 这个页面 key 仍在
（AI 契约、侧栏那一项），打开它落到 dict 页。点哪段怎么办由页面自己在 `on_pick` 里定——这里零业务、零导航，
只管摆出来和挪高亮。

**AI 契约不动**（「改名就是改名」）：`KNOWLEDGE_SEGMENTS` 的 key 就是 dict 页 `_TAB_INDEX` 的 key
（`focus_dict` 用的那几个）。
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from bll.widgets.theme import T
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.segmented_tabs import SegmentedTabs

#: 知识库的五段（2026-10-26 加行业通识），自左而右：(key, 显示名)，都是 dict 页的页签。
#: 2026-10-08：「话术库」撤了（与 AI 规矩重合）；「常用功能」（原记录库）删了（操作习惯改由 AI 在后台总结进用户记忆，
#: `bll/knowledge/profile.py`）；「记忆」改叫「用户记忆」（用户：「记忆的功能要写清是用户记忆」）。key 一个没动（AI 契约）。
#: 2026-10-26 挪进 `activity/nav_map.py`（网页版服务端同一份，那边 import 不了 Qt），这里照旧同名引用
from activity.nav_map import KNOWLEDGE_SEGMENTS  # noqa: E402,F401

#: 页头上那一行大字（= 侧栏上那一项的名字）
KNOWLEDGE_TITLE = "知识库"


class KnowledgeHeader(QWidget):
    """`KnowledgeHeader("normalize", on_pick)`：亮着 `current` 那一段；人点了哪段就调 `on_pick(key)`。"""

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
        mark_anchor(self.tabs, "tabs")              # 新手引导的锚（config/prompt_tour.md `page:dict`）
        self.tabs.set_current(current)
        self.tabs.picked.connect(on_pick)
        row.addWidget(self.tabs)
        row.addStretch()

    def set_current(self, key: str) -> None:
        """只挪高亮，不触发 `on_pick`（页面按自己的内容同步高亮时用）。"""
        self.tabs.set_current(key)

    def current(self) -> str:
        return self.tabs.current()

    def set_hidden(self, keys) -> None:
        """这几段不摆（看不到公司知识库 / AI 规则的人，`bll/auth/limits.hidden_tabs`）。"""
        self.tabs.set_hidden(keys)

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

from PySide6.QtCore import QRect, QSize
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLayout, QPushButton, QWidget

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.segmented_tabs import SegmentedTabs

#: 知识库的五段（2026-10-26 加行业通识），自左而右：(key, 显示名)，都是 dict 页的页签。
#: 2026-10-08：「话术库」撤了（与 AI 规矩重合）；「常用功能」（原记录库）删了（操作习惯改由 AI 在后台总结进用户记忆，
#: `bll/knowledge/profile.py`）；「记忆」改叫「用户记忆」（用户：「记忆的功能要写清是用户记忆」）。key 一个没动（AI 契约）。
#: 2026-10-26 挪进 `activity/nav_map.py`（网页版服务端同一份，那边 import 不了 Qt），这里照旧同名引用
from activity.nav_map import KNOWLEDGE_SEGMENTS  # noqa: E402,F401

#: 页头上那一行大字（= 侧栏上那一项的名字）
KNOWLEDGE_TITLE = "知识库"
#: 页头最右边那颗键「引导录入」（2026-11-22）：点了在明言AI 里开一个「知识库引导」对话，一类一类问该放什么。
#: 名字在 `activity/nav_map.py`（网页版同一份）
from activity.nav_map import KNOWLEDGE_GUIDE_NAME as GUIDE_NAME  # noqa: E402
#: 它左边那颗「AI 维护」（2026-11-24）：点了在右半边明言AI 里开一个「知识库维护」对话（不替人发话）
from activity.nav_map import KNOWLEDGE_MAINTAIN_NAME as MAINTAIN_NAME  # noqa: E402


class _TrailingRow(QLayout):
    """一排：第一样（标题 + 页签）靠左，后面几样（「AI 维护」「引导录入」，2026-11-24 起两颗）连成一组靠右、竖着居中；
    这一排放不下时后面那一组折到下一行（组里照旧并排）。最小宽度只算宽的那一样——标题 + 五段页签已经接近工作区下限 600
    （右半边开着明言AI 时就是这么宽），再并排摆键，这一页会把对话栏往右挤。藏着的当它不在。"""

    def __init__(self, parent: QWidget, *, spacing: int) -> None:
        super().__init__(parent)
        self._items: list = []
        self._gap = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def _shown(self) -> list:
        return [i for i in self._items if not i.isEmpty()]

    def _trail_width(self, trail: list) -> int:
        return sum(i.sizeHint().width() for i in trail) + self._gap * max(0, len(trail) - 1)

    def _wraps(self, width: int) -> bool:
        shown = self._shown()
        return len(shown) > 1 and width < sum(i.sizeHint().width() for i in shown) + self._gap * (len(shown) - 1)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        shown = self._shown()
        if not shown:
            return 0
        if self._wraps(width):
            return shown[0].sizeHint().height() + self._gap + max(i.sizeHint().height() for i in shown[1:])
        return max(i.sizeHint().height() for i in shown)

    def sizeHint(self) -> QSize:  # noqa: N802
        shown = self._shown()
        if not shown:
            return QSize(0, 0)
        return QSize(sum(i.sizeHint().width() for i in shown) + self._gap * (len(shown) - 1),
                     max(i.sizeHint().height() for i in shown))

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize(0, 0)
        for item in self._shown():
            size = size.expandedTo(item.minimumSize())
        return size

    def setGeometry(self, rect) -> None:  # noqa: N802
        super().setGeometry(rect)
        shown = self._shown()
        if not shown:
            return
        first, trail = shown[0], shown[1:]
        if self._wraps(rect.width()):
            hint = first.sizeHint()
            first.setGeometry(QRect(rect.x(), rect.y(), min(hint.width(), rect.width()), hint.height()))
            y = rect.y() + hint.height() + self._gap
            row_h = max(i.sizeHint().height() for i in trail)
            x = rect.x()
            for item in trail:
                hint = item.sizeHint()
                w = min(hint.width(), max(0, rect.x() + rect.width() - x))
                item.setGeometry(QRect(x, y + (row_h - hint.height()) // 2, w, hint.height()))
                x += hint.width() + self._gap
            return
        row_h = max(i.sizeHint().height() for i in shown)
        trail_w = self._trail_width(trail) if trail else 0
        first_w = rect.width() - (trail_w + self._gap if trail else 0)
        h = first.sizeHint().height()
        first.setGeometry(QRect(rect.x(), rect.y() + (row_h - h) // 2, max(0, first_w), h))
        x = rect.x() + rect.width() - trail_w
        for item in trail:
            hint = item.sizeHint()
            item.setGeometry(QRect(x, rect.y() + (row_h - hint.height()) // 2, hint.width(), hint.height()))
            x += hint.width() + self._gap


class KnowledgeHeader(QWidget):
    """`KnowledgeHeader("normalize", on_pick)`：亮着 `current` 那一段；人点了哪段就调 `on_pick(key)`。"""

    def __init__(self, current: str, on_pick: Callable[[str], None],
                 parent: QWidget | None = None, *, on_guide: Callable[[], None] | None = None,
                 on_maintain: Callable[[], None] | None = None, segments=None) -> None:
        super().__init__(parent)
        self.setObjectName("knowledgeHeader")
        outer = _TrailingRow(self, spacing=T.px(10))
        lead = QWidget()
        outer.addWidget(lead)
        row = QHBoxLayout(lead)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(T.px(16))

        self.title = QLabel(KNOWLEDGE_TITLE)
        self.title.setProperty("class", "pageTitle")
        row.addWidget(self.title)

        # `segments`（2026-12-11 知识库「原件」页签）：电脑版页头比网页版多一段时由页面自己交来；
        # 不给 = 网页版同一份的 `KNOWLEDGE_SEGMENTS`
        self.tabs = SegmentedTabs(list(segments if segments is not None else KNOWLEDGE_SEGMENTS))
        mark_anchor(self.tabs, "tabs")              # 新手引导的锚（config/prompt_tour.md `page:dict`）
        self.tabs.set_current(current)
        self.tabs.picked.connect(on_pick)
        row.addWidget(self.tabs)
        row.addStretch()
        # 「AI 维护」（见 `MAINTAIN_NAME`，2026-11-24）：页面不给 `on_maintain` 就不摆；摆在「引导录入」左边、和它一起折行
        self.maintain_btn = QPushButton(MAINTAIN_NAME)
        self.maintain_btn.setObjectName("knowledgeMaintain")
        self.maintain_btn.setAccessibleName(MAINTAIN_NAME)
        set_btn_role(self.maintain_btn, "outline")
        mark_anchor(self.maintain_btn, "maintain")
        if on_maintain is not None:
            self.maintain_btn.clicked.connect(lambda _=False: on_maintain())
        self.maintain_btn.setVisible(on_maintain is not None)
        self._maintain_wired = on_maintain is not None
        outer.addWidget(self.maintain_btn)
        # 「引导录入」（见 `GUIDE_NAME`）：页面不给 `on_guide` 就不摆；这一排放不下时折到下一行（`_TrailingRow`）
        self.guide_btn = QPushButton(GUIDE_NAME)
        self.guide_btn.setObjectName("knowledgeGuide")
        self.guide_btn.setAccessibleName(GUIDE_NAME)
        set_btn_role(self.guide_btn, "outline")
        mark_anchor(self.guide_btn, "guide")        # 新手引导的锚（config/prompt_tour.md `page:dict`）
        if on_guide is not None:
            self.guide_btn.clicked.connect(lambda _=False: on_guide())
        self.guide_btn.setVisible(on_guide is not None)
        self._guide_wired = on_guide is not None
        outer.addWidget(self.guide_btn)

    def set_current(self, key: str) -> None:
        """只挪高亮，不触发 `on_pick`（页面按自己的内容同步高亮时用）。"""
        self.tabs.set_current(key)

    def current(self) -> str:
        return self.tabs.current()

    def set_guide_shown(self, shown: bool) -> None:
        """「引导录入」摆不摆（看不到公司知识库、岗位用不了知识库或明言AI 的人不摆；页面没接它时恒不摆）。"""
        self.guide_btn.setVisible(bool(shown) and self._guide_wired)

    def set_maintain_shown(self, shown: bool) -> None:
        """「AI 维护」摆不摆（`work_modes.kb_maintain_allowed` 且岗位用得了明言AI；页面没接它时恒不摆）。"""
        self.maintain_btn.setVisible(bool(shown) and self._maintain_wired)

    def set_hidden(self, keys) -> None:
        """这几段不摆（看不到公司知识库 / AI 规则的人，`bll/auth/limits.hidden_tabs`）。"""
        self.tabs.set_hidden(keys)

"""知识库的页头：「知识库」三个字 + 一排页签（2026-09-24 明言大脑电脑版改版「并页」）。

用户定的侧栏上只有一项「知识库」。2026-10-08 起它只剩一页（dict 页，`activity/dict_activity.py`）的几个页签：
归一词典 / AI 规矩 / 公司知识 / 行业通识（2026-10-26 加） / 用户记忆。原先第一段「常用功能」（原名记录库，kb 页）当天整个删了
（用户：「常用功能这个库直接删掉，用户的操作习惯可以 ai 总结直接存进个人记忆」）；`kb` 这个页面 key 仍在
（AI 契约、侧栏那一项），打开它落到 dict 页。点哪段怎么办由页面自己在 `on_pick` 里定——这里零业务、零导航，
只管摆出来和挪高亮。

**AI 契约不动**（「改名就是改名」）：`KNOWLEDGE_SEGMENTS` 的 key 就是 dict 页 `_TAB_INDEX` 的 key
（`focus_dict` 用的那几个）。电脑版页头 2026-12-11 起多一段「原件」（页面交 `segments`，网页版没有这一页签）。

这一排放不下就折行（`ui/widgets/wrap_row.WrapRow`，2026-12-12）：最窄宽度只算最宽的那一样，页签一颗都不挤窄。
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.segmented_tabs import SegmentedTabs
from ui.widgets.wrap_row import WrapRow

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


class KnowledgeHeader(QWidget):
    """`KnowledgeHeader("normalize", on_pick)`：亮着 `current` 那一段；人点了哪段就调 `on_pick(key)`。"""

    def __init__(self, current: str, on_pick: Callable[[str], None],
                 parent: QWidget | None = None, *, on_guide: Callable[[], None] | None = None,
                 on_maintain: Callable[[], None] | None = None, segments=None) -> None:
        super().__init__(parent)
        self.setObjectName("knowledgeHeader")
        # 一排（`ui/widgets/wrap_row.WrapRow`，2026-12-12 复核换的）：标题 + 页签靠左，「AI 维护」「引导录入」一组靠右；
        # 放不下就折行——先把那一组折到页签下面一行（整组照旧并排、靠右），标题 + 页签也放不下时页签再折到标题下面一行。
        # 最窄 = 最宽的那一样（页签那一排），不是加起来：六段（2026-12-11 加「原件」）照样塞得进工作区下限 600，
        # 页签一颗都不被挤窄（`tests/test_min_width_real_style_offscreen.py`）。原先自己写的那一排（`_TrailingRow`）只会折后面那一组，
        # 六段一加整页最窄顶到 643，那一回改的是 SegmentedTabs 谎报最窄宽度——缩到 600 时字被裁掉
        outer = WrapRow(self, spacing=T.px(10))

        self.title = QLabel(KNOWLEDGE_TITLE)
        self.title.setProperty("class", "pageTitle")
        # 标题与页签之间比别的间隔宽一点（原先那一排是 16）：多出来的那几像素放在标题右边
        self.title.setContentsMargins(0, 0, T.px(6), 0)
        outer.addWidget(self.title)

        # `segments`（2026-12-11 知识库「原件」页签）：电脑版页头比网页版多一段时由页面自己交来；
        # 不给 = 网页版同一份的 `KNOWLEDGE_SEGMENTS`
        self.tabs = SegmentedTabs(list(segments if segments is not None else KNOWLEDGE_SEGMENTS))
        mark_anchor(self.tabs, "tabs")              # 新手引导的锚（config/prompt_tour.md `page:dict`）
        self.tabs.set_current(current)
        self.tabs.picked.connect(on_pick)
        outer.addWidget(self.tabs)
        outer.add_stretch()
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
        # 「引导录入」（见 `GUIDE_NAME`）：页面不给 `on_guide` 就不摆；这一排放不下时折到下一行（`WrapRow`）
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

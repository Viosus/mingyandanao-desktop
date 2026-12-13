"""知识库里的几个页签：归一词典、AI 规矩、公司知识、用户记忆（页面 key 仍是 `dict`）。

本页操作由人直接发起，不走 AI 确认卡片（人已在环）。

**话术库 2026-10-08 撤掉**（用户：「话术库的功能和ai规矩重合了，可以直接砍掉」）：页签、AI 工具（检索 / 入库 / 确认话术）、
导入时往话术库播种那一步一起删了；备注怎么写归 AI 规矩。`remark_templates` 表留着（共库不能 DROP，老客户端还核它），
程序不再读写。AI 的 `focus_dict remarks` 落到「AI 规矩」并说一句话术库已撤。「我的记忆」页签同日改叫「用户记忆」
（用户：「记忆的功能要写清是用户记忆」），key `memory` 不变。

2026-09-24 明言大脑电脑版改版「并页」：侧栏上只剩一项「知识库」，本页的三个页签是它的
后三段。顶上换成与记录库页共用的页头（`activity/knowledge_header.py`），自己的 tabBar 藏起来
——同一排东西摆两遍，人会以为是两层导航。**`_tabs`、`_TAB_INDEX`、`_TAB_ZH` 与原来三个页签名
一个字没动**：AI 的 `focus_dict` 按它们定位（AI 契约，「改名就是改名」）。页头的高亮跟着
`_tabs.currentChanged` 走，所以 AI 切页签时页头一起挪。

**2026-10-08「常用功能」（原记录库，kb 页）整个删了**：知识库从此就是这一页，`page_title` 跟着侧栏叫「知识库」；
`kb` 这个页面 key 还在（AI 契约），打开它落到这一页（`ui_actions._OPEN_PAGE_ALIASES`）。

2026-09-26 加第四个页签「公司知识」（key `pages`）：公司知识层（`bll/knowledge/`）的页在这里维护，
AI 在对话 / 转格式 / 核对 / 识图里按键取用。前三个页签的 key 与名字照旧。

2026-09-30「AI 规矩」（key `skills`）换了底子：AI 规则并进规则库（公司知识表里「类型 = 规矩」的页，
格式页原先那份「个人转换规则」也在这里），两个页签是同一个编辑器
（`activity/knowledge_pages_panel.PagesPanel`）的两个实例，只差列哪一类。

2026-10-04 收件规则：资源页「AI收件箱」页签的「收件规则」键与行上的「看规则」跳过来时带 `feature="inbox"`
（只列收件规则，那句话说「收件核对用的」）与 `select=规则编号`（刷完选中那一条，状态筛选先放回「全部状态」）。

2026-10-13 拖进「公司知识」（用户：「加一个功能：让用户可以直接把文件拖进知识库里的公司知识，拖进之后默认全阶段
和版式和应带级别。只要弹窗出一个确认导入就行。ai就可以开始整理进入的文档了。」）：「公司知识」页签收拖放与 Ctrl+V
（本机文件、资源页的库里的文件），问一句「确认导入」，点了交给那个页签在后台整理（`PagesPanel.import_dropped` →
`bll/knowledge/doc_digest`：全文存一页参考资料、AI 写一页要点）。别的页签不收、不亮。
- 确认窗排到下一轮才弹（`QTimer.singleShot(0, …)`）：在落下那一下当场弹模态，拖文件的那个程序（资源管理器）
  要等这扇窗关了才缓过来；
- 那一页里几个输入框收文件时交给页面（`_FilesToPage`）：不然 QLineEdit / QPlainTextEdit 把文件路径当一段字插进去，
  人以为导入了；拖一段字照旧交给输入框。

2026-10-26 加「行业通识」页签（key `industry`，排在公司知识后面；用户：「要给国标的文档打标签，要和公司内容分开管理，
这属于行业通识」）：同一个编辑器的第三个实例（`PagesPanel(industry=True)`），列的是打了行业通识标签的参考资料
（`model.is_industry`）。拖放与 Ctrl+V 照公司知识那样收，拖进这里的一律存成行业通识、不写要点（`doc_digest`）。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from activity.knowledge_header import KnowledgeHeader
from activity.knowledge_pages_panel import PagesPanel
from activity.nav_map import KNOWLEDGE_SEGMENTS
from bll import errtext
from bll.widgets.knowledge_text import NORMALIZE_NOTHING_PICKED as NOTHING_PICKED_SAID
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.drag_feedback import PageDragFeedback
from ui.widgets.line_icons import IconButton
from ui.widgets.paste_files import files_in
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import bare_placeholder


class _FilesToPage(QObject):
    """「公司知识」页签里的输入框收到带文件的拖放时交给页面（见文件头）；拖一段字照旧交给输入框。"""

    def __init__(self, page) -> None:
        super().__init__(page)
        self._page = page

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        kind = event.type()
        if kind in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
            rows, paths = files_in(event.mimeData())
            if rows or paths:
                if kind == QEvent.Type.Drop:
                    self._page.dropEvent(event)
                elif kind == QEvent.Type.DragEnter:
                    self._page.dragEnterEvent(event)
                else:
                    self._page.dragMoveEvent(event)
                return True
        elif kind == QEvent.Type.DragLeave:
            self._page.page_drag_over(False)
        return False


class DictActivity(PageDragFeedback, PageActivity):
    page_key = "dict"
    #: 2026-10-08 起知识库只剩这一页，名字跟侧栏那一项一样（原先叫「规则与知识」，那时知识库第一段在 kb 页）
    page_title = "知识库"

    #: 测试时置 False：删除不弹确认框、直接放行（同资源页的 `_confirm_dialogs`）
    _confirm_dialogs = True
    #: 测试时置 False：确认框只建不 exec、按「取消」算——离屏跑模态会卡住，而没人点确认就不该删
    _exec_dialogs = True

    #: 壳层 → 页面（2026-11-22「引导录入」）：在明言AI 里开一个「知识库引导」对话，返回空串 = 开始了，否则是为什么没开始。
    #: 单独建这一页的用例里没有壳层，是 None——那时退回把头一句填进对话框（不替人发）
    guide_starter = None
    #: 壳层 → 页面（2026-11-24「AI 维护」）：在右半边明言AI 里开一个「知识库维护」对话；返回同上。没有壳层时什么都不开、照实说
    maintain_starter = None

    def _build(self) -> None:
        #: 最近一次开库失败的原因（空串 = 上次开成了）。apply_params 回给 AI 的那句话据此说实话
        self._db_why = ""
        #: 最近一次删除确认框（离屏用例看它说了什么）
        self._last_confirm = None
        layout = QVBoxLayout(self)
        # 左右留白 12（同整理页 2026-09-16 那次）：带样式时话术库那一排原先要 643px，
        # 超过工作区下限 600——AI 栏五五分一开，这一页就把对话栏往右挤（2026-09-24 P5 量出来的）
        layout.setContentsMargins(12, 20, 12, 20)
        layout.setSpacing(10)
        # 页头多摆一段「原件」（2026-12-11）：只在电脑版——网页版的段名单还是 nav_map 那五段（那边没有这一页签）
        self._header = KnowledgeHeader("normalize", self._on_pick_segment, on_guide=self.start_guide,
                                       on_maintain=self.start_maintain,
                                       segments=(*KNOWLEDGE_SEGMENTS, ("originals", "原件")))
        layout.addWidget(self._header)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_dict_tab(), "归一词典")
        # AI 规矩与公司知识是同一张表、同一个编辑器（2026-09-30，AI 规则并进规则库），只差列哪一类
        self._rules = PagesPanel(self, rules=True)
        self._pages = PagesPanel(self, rules=False)
        self._industry = PagesPanel(self, rules=False, industry=True)
        self._tabs.addTab(self._rules, "AI 规矩")
        self._tabs.addTab(self._pages, "公司知识")
        self._tabs.addTab(self._industry, "行业通识")
        # 我的记忆（2026-10-06）：一个人自己记下的习惯与常用值，只列自己的（`activity/memory_panel.py`）
        from activity.memory_panel import MemoryPanel

        self._memory = MemoryPanel(self)
        self._tabs.addTab(self._memory, "用户记忆")
        # 原件（2026-12-11）：像资源管理器一样列知识库全部原件、多选批量管理（`activity/knowledge_originals_panel.py`）
        from activity.knowledge_originals_panel import OriginalsPanel

        self._originals = OriginalsPanel(self)
        self._tabs.addTab(self._originals, "原件")
        # 页签条藏起来、换成页头那一排（页签名还在，AI 契约按它们认）；documentMode 去掉
        # 页签区的外框，不然藏了页签条还剩一圈空框
        self._tabs.tabBar().hide()
        self._tabs.setDocumentMode(True)
        # 三个页签页的左右边距归零：页头已经在这一页的留白里了，页签页再缩 9px，
        # 下面的内容就比页头往右错开一截（切段时看得见跳一下）
        for i in range(self._tabs.count()):
            inner = self._tabs.widget(i).layout()
            if inner is not None:
                m = inner.contentsMargins()
                inner.setContentsMargins(0, m.top(), 0, m.bottom())
        #: 程序切页签时不顺手读（`_apply_tab` 先摆好筛选再自己读一遍）；建页那一下也不读（建窗口不碰库）
        self._quiet_switch = True
        self._tabs.currentChanged.connect(self._sync_header)
        self._sync_header(self._tabs.currentIndex())
        self._quiet_switch = False
        layout.addWidget(self._tabs, stretch=1)
        wire_button_cursors(self)
        # 拖进「公司知识」（2026-10-13）：页面收拖放；那一页里的输入框收到文件时交给页面（见文件头）
        self.setAcceptDrops(True)
        self._files_to_page = _FilesToPage(self)
        for panel in (self._pages, self._industry):
            for edit in panel.findChildren(QLineEdit):
                edit.installEventFilter(self._files_to_page)
            for edit in [*panel.findChildren(QPlainTextEdit), *panel.findChildren(QTextEdit)]:
                edit.viewport().installEventFilter(self._files_to_page)

    #: 页签 key → 索引（AI 用 focus_dict 定位时按 key 找）
    #: 「remarks」（话术库）2026-10-08 撤了：AI 还按老名字带过来时落到「AI 规矩」（`apply_params`）
    #: 「originals」（原件）2026-12-11 加：知识库全部原件的管理页签
    _TAB_INDEX = {"normalize": 0, "skills": 1, "pages": 2, "industry": 3, "memory": 4, "originals": 5}
    _TAB_ZH = {"normalize": "归一词典", "skills": "AI 规矩", "pages": "公司知识", "industry": "行业通识",
               "memory": "用户记忆", "originals": "原件"}

    def _tab_key(self, index: int) -> str:
        return next((k for k, i in self._TAB_INDEX.items() if i == index), "")

    def _sync_header(self, index: int) -> None:
        """页签换了（人点页头、AI `focus_dict`、apply_params）→ 页头的高亮跟过去，并把换到的那一格读一遍
        （2026-10-12 用户报「AI 规矩一进来是空白，跳到公司共享再调回来才显示」：原先切页签只刷「用户记忆」，
        AI 规矩、公司知识、归一词典要等人动一下筛选才读）。`_apply_tab` 切的时候不在这里读——它先摆好筛选再自己读。"""
        self._header.set_current(self._tab_key(index))
        if not getattr(self, "_quiet_switch", True):
            self._refresh_tab(self._tab_key(index))

    # ---- 哪几段摆（两道门：限制 `limits` 2026-11-01、岗位 `features` 2026-11-02，任一不过就藏） ----

    def _hidden_segments(self) -> set:
        """这个人看不到的那几段：看不到公司知识库 / AI 规则的（`limits.hidden_tabs`）∪ 岗位用不了的（`kb.<段>`）。
        「原件」（2026-12-11）只在电脑版页头，门 = 公司知识与行业通识两段都看不见时一起藏。"""
        from bll.auth import features, limits

        try:
            hidden = set(limits.hidden_tabs())
        except Exception:  # noqa: BLE001 - 判不出来就当都看得见（同 limits 那边：判不出不另加限制）
            hidden = set()
        hidden.update(k for k, _zh in KNOWLEDGE_SEGMENTS if not features.allowed(f"kb.{k}"))
        if "pages" in hidden and "industry" in hidden:
            hidden.add("originals")
        return hidden

    def _segment_shown(self, key: str) -> bool:
        """这一段这个人看不看得见（两道门都过）。「原件」= 公司知识或行业通识至少一段看得见。"""
        from bll.auth import features, limits

        if key == "originals":
            return self._segment_shown("pages") or self._segment_shown("industry")
        return bool(key) and limits.tab_visible(key) and features.allowed(f"kb.{key}")

    @staticmethod
    def _segment_hidden_said(key: str) -> str:
        """硬走到看不见的那一段时说的那一句（岗位那一道先说——那一段根本不摆）。
        「原件」没有自己的门（不在功能目录里、`limits` 也不认这一段）：照公司知识、行业通识那两段的原因说
        （2026-12-12 复核：原先两道门都说不出原因，只交回一个「。」）。"""
        from bll.auth import features, limits

        if key == "originals":
            said = DictActivity._segment_hidden_said("pages")
            return said if said.strip("。") else DictActivity._segment_hidden_said("industry")
        if not features.allowed(f"kb.{key}"):
            return features.hidden_said(f"kb.{key}") + "。"
        return limits.tab_hidden_said(key) + "。"

    def _sync_views(self) -> str:
        """看不到公司知识库 / AI 规则的人（2026-11-01 权限管理，`bll/auth/limits.hidden_tabs`）与岗位用不了那几段的
        （2026-11-02，`bll/auth/features`）：那几段整个不摆；眼前这一段看不见就换到第一段看得见的。
        返回现在摆着的那一段。进门、读、`apply_params`、换账号都先过它。"""
        from activity.nav_map import KNOWLEDGE_SEGMENTS

        hidden = self._hidden_segments()
        self._header.set_hidden(hidden)
        self._header.set_guide_shown(self._guide_allowed())
        self._header.set_maintain_shown(self._maintain_allowed())
        shown = self._tab_key(self._tabs.currentIndex())
        if shown in hidden:
            first = next((k for k, _zh in KNOWLEDGE_SEGMENTS if k not in hidden), "memory")
            self._quiet_switch = True
            try:
                self._tabs.setCurrentIndex(self._TAB_INDEX[first])
            finally:
                self._quiet_switch = False
            self._header.set_current(first)
            shown = first
        return shown

    def on_identity_changed(self) -> None:
        """换了账号 / 刷了令牌：看得见哪几段可能变了（只摆，不读库——下次进门再读）。"""
        self._sync_views()

    # ---- 「引导录入」（2026-11-22）：明言AI 一类一类问该往知识库里放什么 ----

    @staticmethod
    def _guide_allowed() -> bool:
        """「引导录入」摆不摆：用得了知识库引导（`work_modes.kb_guide_allowed`），岗位也用得了明言AI。判不出来照旧摆着。"""
        try:
            from bll.ai import work_modes
            from bll.auth import features

            return work_modes.kb_guide_allowed() and features.allowed("chat")
        except Exception:  # noqa: BLE001
            return True

    def start_guide(self) -> str:
        """点了「引导录入」：请壳层在明言AI 里开一个「知识库引导」对话。返回空串 = 开始了；否则是为什么没开始
        （壳层同时写在底栏上）。没有壳层时把头一句填进对话框、不替人发。"""
        from bll.ai import work_modes

        why = work_modes.kb_guide_refusal()
        if why:
            # 页头那颗键丢掉返回值（`knowledge_header`）：这一页自己拒的，写在眼前这一段的结果那一行，
            # 不然点了一个字都没有（2026-11-26）。壳层拒的它自己写在底栏上，这里不再写一遍
            self._say_here(why)
            return why
        starter = self.guide_starter
        if callable(starter):
            return str(starter() or "")
        self.ask_ai.emit(work_modes.KB_GUIDE_OPENING)
        return ""

    # ---- 「AI 维护」（2026-11-24）：右半边明言AI 的知识库维护模式 ----

    @staticmethod
    def _maintain_allowed() -> bool:
        """「AI 维护」摆不摆：用得了知识库维护（`work_modes.kb_maintain_allowed`），岗位也用得了明言AI。判不出来照旧摆着。"""
        try:
            from bll.ai import work_modes
            from bll.auth import features

            return work_modes.kb_maintain_allowed() and features.allowed("chat")
        except Exception:  # noqa: BLE001
            return True

    def start_maintain(self) -> str:
        """点了「AI 维护」：请壳层在右半边明言AI 里开一个「知识库维护」对话（不替人发话，光标放进对话框）。
        返回空串 = 开始了；否则是为什么没开始（壳层同时写在底栏上）。"""
        from bll.ai import work_modes

        why = work_modes.kb_maintain_refusal()
        if not why:
            starter = self.maintain_starter
            if callable(starter):
                return str(starter() or "")
            why = "这里打不开明言AI，没开始知识库维护。"
        self._say_here(why)                       # 同 `start_guide`：这一页自己拒的写在眼前这一段的结果那一行
        return why

    def _say_here(self, text: str) -> None:
        """把一句结果写在眼前这一段的结果那一行（归一词典 / AI 规矩 / 公司知识 / 行业通识 / 用户记忆 / 原件各有一行）。"""
        key = self._tab_key(self._tabs.currentIndex())
        label = {"skills": self._rules.hint, "pages": self._pages.hint, "industry": self._industry.hint,
                 "memory": self._memory.hint, "originals": self._originals.hint}.get(key, self._d_hint)
        label.setText(str(text or ""))

    def env_focus(self) -> dict:
        """环境快照要的（2026-11-24，`bll/agent/env.Snapshot`）：人正看着知识库的哪个页签、那个页签里选中的是哪一条。
        只读界面上已经有的，不连库。"""
        key = self._tab_key(self._tabs.currentIndex())
        out = {"knowledge_tab": self._TAB_ZH.get(key, "")}
        panel = {"skills": self._rules, "pages": self._pages, "industry": self._industry}.get(key)
        picked = panel.selected() if panel is not None else []
        if picked:
            first = picked[0]
            label = f"「{str(getattr(first, 'title', '') or '').strip() or '未提供'}」（编号 {getattr(first, 'id', '')}）"
            out["knowledge_item"] = label + (f" 等 {len(picked)} 条" if len(picked) > 1 else "")
        return out

    def _refresh_tab(self, key: str) -> None:
        """读一个页签的数据。进门、切页签、`apply_params` 都走这里，一次进门只读一遍。看不见的那一段不读。"""
        if not self._segment_shown(key):
            return
        if key == "skills":
            self._rules.refresh()
        elif key == "pages":
            self._pages.refresh()
        elif key == "industry":
            self._industry.refresh()
        elif key == "memory":
            self._memory.refresh()
        elif key == "originals":
            self._originals.refresh()
        else:
            self.refresh_dict()

    def refresh(self) -> None:
        """读眼前这一格（基类的 `refresh` 是空的，原先进门什么都不读）。"""
        self._refresh_tab(self._sync_views() or "normalize")

    def on_enter(self, params: dict | None = None) -> str:
        """带参数时只走 `apply_params`（它把摆出来的那一格读一遍）；不带就读眼前这一格。
        基类是先 `refresh()` 再 `apply_params()`——那样眼前这一格先按旧筛选读一遍，切过去又读一遍。"""
        if params:
            return self.apply_params(params)
        self.refresh()
        return ""

    def _on_pick_segment(self, key: str) -> None:
        """页头上点了哪一段：四段都是本页的页签，只切不跳。"""
        if key in self._TAB_INDEX and self._segment_shown(key):
            self._tabs.setCurrentIndex(self._TAB_INDEX[key])
            return
        self._sync_header(self._tabs.currentIndex())

    def apply_params(self, params: dict) -> str:
        """切到某个页签并按关键词检索。

        这是用户反馈第 5 条的落点：「话术库和归一词典的操作逻辑不明显」——
        AI 至少要能把人直接带到对的页签上，而不是丢一句「你去词典页看看」。
        """
        tab = str(params.get("focus") or params.get("tab") or "").strip()
        retired = ""
        if tab == "remarks":
            # 话术库 2026-10-08 撤了（与 AI 规矩重合）：落到 AI 规矩，并说一句（回给 AI 的话）
            tab, retired = "skills", "话术库已经撤掉，备注怎么写记在 AI 规矩里。"
        if tab and tab not in self._TAB_INDEX:
            # 2026-09-24 并页：这一页在界面上叫知识库，「词典页」这个名字人已经找不到了
            # （常用功能 2026-10-08 删了，用户的操作习惯在「用户记忆」里）
            return f"知识库里只有归一词典、AI 规矩、公司知识、行业通识、用户记忆、原件六栏，没有「{tab}」。"
        shown = self._sync_views()
        if tab and not self._segment_shown(tab):
            # 看不到公司知识库 / AI 规则的人（2026-11-01）、岗位用不了那一段的（2026-11-02）：那一段不摆，照实说一句、不切过去
            self._refresh_tab(shown)
            return self._segment_hidden_said(tab)
        keyword = str(params.get("keyword") or "").strip()
        if not tab and keyword:
            # 没说哪个页签、只带了关键词：下面在归一词典里找，就把归一词典摆出来（别让检索跑在看不见的页签上）
            tab = "normalize"
            if not self._segment_shown(tab):
                self._refresh_tab(shown)
                return self._segment_hidden_said(tab)
        said = self._apply_tab(tab, keyword, params)
        return f"{retired}{said}" if retired else said

    def _apply_tab(self, tab: str, keyword: str, params: dict) -> str:
        """`apply_params` 的后半：切到 `tab`、按 `keyword` 找。**每一支都把摆出来的那一格读一遍**（进门带参数时
        `on_enter` 只走这里）。"""
        if tab:
            self._quiet_switch = True
            try:
                self._tabs.setCurrentIndex(self._TAB_INDEX[tab])
            finally:
                self._quiet_switch = False

        if tab == "originals":
            # 原件管理（2026-12-11）：没有检索框，读一遍、说一共有几份。读不出时照实说原因（2026-12-12 复核：原先只认开库那一种，
            # 库读出错时拿表上上一回的条数说「共 N 份」）
            why = self._originals.refresh()
            n = self._originals.table.rowCount()
            if self._db_why:
                return f"已打开知识库的「原件」，但列不出原件：打不开数据库——{self._db_why}"
            if why:
                return f"已打开知识库的「原件」，但列不出原件：{why}"
            return f"已打开知识库的「原件」，共 {n} 份。"

        if tab in ("pages", "skills", "industry"):
            # AI 规矩 / 公司知识：不带关键词也要刷一遍再说话——连不上公司库这件事得当场说出来（铁律 6）。
            # `feature`：格式页「转换规则」那颗键跳过来时带 format，只列转格式用的规则（2026-09-30）；
            # 收件箱「收件规则」/「看规则」跳过来时带 inbox，只列收件规则（2026-10-04）。
            # `select`：收件箱「看规则」给的规则编号，刷完选中那一条（状态筛选先放回「全部状态」，不然可能筛掉它）
            panel, zh, unit = {"pages": (self._pages, "公司知识", "页"),
                               "industry": (self._industry, "行业通识", "页")}.get(tab, (self._rules, "AI 规矩", "条"))
            panel.keyword.setText(keyword)
            feature = str(params.get("feature") or "").strip()
            select = params.get("select")
            panel.feature_filter.blockSignals(True)
            panel.set_feature_filter(feature)
            panel.feature_filter.blockSignals(False)
            if select not in (None, ""):
                panel.status.blockSignals(True)
                panel.status.setCurrentIndex(0)
                panel.status.blockSignals(False)
            pane = getattr(panel, "classify_pane", None)
            if pane is not None:
                # 带参数进来（2026-11-08）：树退回「全部」、标签退回「全部标签」，别让上一回点的那一格筛掉要找的页
                pane.reset()
            panel.refresh()
            folder = str(params.get("folder") or "").strip() if pane is not None else ""
            in_folder = missing = ""
            if folder:
                # `focus_dict` 的 `folder`：选中树上那一格（「全部」「未分类」也认）；没有这个文件夹照实说回给 AI
                found, path = panel.show_folder(folder)
                if found:
                    in_folder = f"「{path}」里" if path else ""
                else:
                    # 两张分类表读不出（没建 / 没权限 / 读库没成）时照那一句说：文件夹可能在，只是读不出，
                    # 说「没有这个文件夹」是假话（2026-11-08 复核）
                    missing = pane.unavailable_said() or f"没有「{folder}」这个文件夹。"
                    # 页面上也说这一句（结果，同网页版：AI 带着文件夹跳过来、那个文件夹找不着，人看到的是列着全部的表）
                    panel.hint.setText(" ".join(s for s in (panel.hint.text().strip(), missing) if s))
            if self._db_why:
                # 文件里的条目（随程序发的 + 本机文件，2026-09-28 起分两档）不看库，照常列着
                return (f"已打开「{zh}」，但列不出公司库里的{unit}：打不开数据库——{self._db_why}"
                        f"（知识文件里的{unit}照常列着）")
            n = panel.table.rowCount()
            from bll.knowledge.model import FEATURE_ZH

            # 只有真筛上了才说「X 用的」（「都适用」这种筛不了的不说）
            scope = (f"{FEATURE_ZH.get(feature, feature)}用的"
                     if feature and panel.feature_filter.currentData() == feature else "")
            picked = ""
            if select not in (None, ""):
                # 点名要看这一条（收件箱「看规则」）：选中并把编辑小窗打开（2026-10-20）
                if panel.select_page(select, open_editor=True):
                    row = next((p for p in panel.rows if str(p.db_id) == str(select).strip()), None)
                    picked = f"，选中了「{row.title}」（编号 {row.db_id}）" if row is not None else ""
                else:
                    picked = f"，编号 {select} 不在这个列表里"
            if not keyword:
                return f"已打开知识库的「{zh}」{in_folder}，{scope}共 {n} {unit}{picked}。{missing}"
            return f"已打开「{zh}」{in_folder}并检索「{keyword}」，找到{scope} {n} {unit}{picked}。{missing}"

        # 没指定页签时说真正摆着的那一个
        shown = tab or self._tab_key(self._tabs.currentIndex()) or "normalize"
        where = self._TAB_ZH.get(shown, "归一词典")
        if not keyword:
            self._refresh_tab(shown)
            return f"已打开知识库的「{where}」。"

        # 归一词典是全量表、没有检索框，改成在表里找并选中第一条
        self.refresh_dict()
        if self._db_why:
            return f"已打开「{where}」，但列不出内容：打不开数据库——{self._db_why}"
        for r in range(self._d_table.rowCount()):
            row_text = " ".join(
                (self._d_table.item(r, c).text() if self._d_table.item(r, c) else "")
                for c in range(self._d_table.columnCount()))
            if keyword in row_text:
                self._d_table.selectRow(r)
                self._d_table.scrollToItem(self._d_table.item(r, 0))
                variant = self._d_table.item(r, 2)
                standard = self._d_table.item(r, 3)
                return (f"已打开「{where}」并定位到"
                        f"「{variant.text() if variant else keyword}」那一条（统一写成"
                        f"「{standard.text() if standard else '未提供'}」）。")
        return f"已打开「{where}」，但表里没有含「{keyword}」的映射。"

    def _open_db(self, hint):
        """开库；连不上就把原因写到 `hint` 上并返回 None。

        2026-09-15 起公司库要登录才连（`db.company_db_login_gate`），没登录时 `db.connect()`
        抛 DbUnavailable。本页原先有 8 处 `conn = db.connect()` 没包 try——在此之前它只在
        磁盘坏掉时才抛，没人撞上；现在点「确认 / 删除 / 添加」会直接在 Qt 槽里抛，表现就是
        「点了没反应」（只在 stderr 留个栈，CLAUDE.md Win7 那条）。统一走这里：原因原样给用户。
        """
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            hint.setText(f"打不开数据库：{errtext.said(exc)}")
            self._db_why = errtext.said(exc)
            return None
        self._db_why = ""
        return conn

    def _confirm_delete(self, body: str, *, title: str = "确认删除", confirm_text: str = "删除",
                        cancel_text: str = "取消") -> bool:
        """删之前问一句（AI 规矩、公司知识两个页签共用）。QDialog 不是 QMessageBox（2026-09-24）：后者在
        PySide2 + offscreen 上必段错误，Win7 弹窗关里这两扇确认框一直验不到
        （`ui/widgets/confirm_dialog.py` 文件头）。

        危险动作：确认键红、缺省焦点在「取消」。`_confirm_dialogs=False` 直接放行（测试用）；
        `_exec_dialogs=False` 只建不弹、按没确认算——没人点「删除」就不该删。
        `title` / `confirm_text`：窗题与确认键照动作写（「AI 规矩」页签的「驳回选中」借这一扇时写「确认驳回」「驳回」，
        2026-10-04 复核：驳回与删除是用户分开的两件事、要的权限也不一样）。`cancel_text`（2026-12-11 原件管理）：
        第二问「连着知识页一起删？」时取消键写「只删原件」——按取消 = 继续删、只是不删页。
        """
        if not self._confirm_dialogs:
            return True
        from ui.widgets.confirm_dialog import ConfirmDialog

        dlg = ConfirmDialog(self, title, body, confirm_text=confirm_text,
                            cancel_text=cancel_text, danger=True)
        if not self._exec_dialogs:
            if self._last_confirm is not None:
                self._last_confirm.deleteLater()
            self._last_confirm = dlg
            return False
        try:
            # 直接比 1（= Accepted）：枚举转 int 在 PySide2 / PySide6 上口径不一
            return int(dlg.exec()) == 1
        finally:
            dlg.deleteLater()

    # ---------------- AI 规矩 / 公司知识（activity/knowledge_pages_panel.py） ----------------

    def stop_workers(self) -> None:
        """关窗时：「AI 规矩」页签在后台让 AI 查冲突、「公司知识」页签在后台整理拖进来的文件，都请它停下并等到停
        （同核对页那条：还在跑的 QThread 被析构就是 0xC0000409）。"""
        self._rules.stop_workers()
        self._pages.stop_workers()
        self._industry.stop_workers()

    def workers_running(self) -> bool:
        return any(p.workers_running() for p in (self._rules, self._pages, self._industry))

    def importing_files(self) -> bool:
        """「公司知识」「行业通识」页签还在整理拖进来的文件（壳层退出时说一句）。"""
        return self._pages.importing() or self._industry.importing()

    def _drop_panel(self):
        """眼前收拖放的那个页签（公司知识 / 行业通识）；别的页签是 None。"""
        key = self._tab_key(self._tabs.currentIndex())
        return {"pages": self._pages, "industry": self._industry}.get(key)

    # ---------------- 拖进「公司知识」（2026-10-13，见文件头） ----------------

    def _accept_drag(self, event) -> None:
        """只有「公司知识」「行业通识」两个页签收文件（拖进来就是导入到那一栏）；别的页签不亮、不收。"""
        if self._drop_panel() is None:
            event.ignore()
            return
        super()._accept_drag(event)

    def on_files_dropped(self, paths: list[str]) -> None:
        """本机文件落在这一页上：排到下一轮再问「确认导入」（见文件头第一条）。"""
        QTimer.singleShot(0, lambda: self.take_files([], list(paths)))

    def on_library_files_dropped(self, rows: list[dict]) -> None:
        """资源页的文件拖过来：同上。"""
        QTimer.singleShot(0, lambda: self.take_files(list(rows), []))

    def paste_files(self, rows: list[dict], paths: list[str]) -> str:
        """Ctrl+V 收文件（口径在 `ui/widgets/paste_files`）：「公司知识」页签同拖进来；别的页签什么都不做。"""
        return self.take_files(rows, paths)

    def take_files(self, rows, paths, folder_id=None) -> str:
        """拖进 / 粘进「公司知识」的文件：问一句「确认导入」，点了交给那个页签在后台整理。
        返回中文一句话；不在「公司知识」页签上、或者点了取消，是空串。
        `folder_id`（2026-11-08）：文件直接拖到了文件夹树的某一格上（0 = 「未分类」）；不给 = 树上选中的那一格
        （「全部」「未分类」= 不放进文件夹）。问句里写进哪个文件夹。"""
        panel = self._drop_panel()
        if panel is None:
            return ""
        from bll.knowledge.doc_digest import Item

        items = []
        for row in rows or ():
            if isinstance(row, dict) and row.get("id") is not None:
                try:
                    items.append(Item(name=str(row.get("name") or ""), file_id=int(row["id"])))
                except (TypeError, ValueError):
                    continue
        items += [Item(name=Path(p).name, path=str(p)) for p in paths or () if p]
        if not items:
            return ""
        if panel.importing():
            from bll.knowledge.maintain import IMPORT_BUSY

            said = IMPORT_BUSY           # 先说，不先问「确认导入」再拒
            panel.hint.setText(said)
            return said
        pane = getattr(panel, "classify_pane", None)
        fid = pane.folder_for_import(folder_id) if pane is not None else None
        folder = pane.folder_text(fid) if pane is not None else ""
        if not self._confirm_import([i.name or "文件" for i in items], where=panel._noun,  # noqa: SLF001
                                    folder=folder):
            return ""
        return panel.import_dropped(items, folder_id=fid)

    def _confirm_import(self, names: list[str], *, where: str = "公司知识", folder: str = "") -> bool:
        """导入之前问一句（用户：「只要弹窗出一个确认导入就行」）。正文只有问题与文件名（铁律 12）。
        `folder`（2026-11-08）：导进哪个文件夹的路径（问句写「导入公司知识「工艺 / 钢化」？」）。
        `_confirm_dialogs=False` 直接放行（测试用）；`_exec_dialogs=False` 只建不弹、按没确认算（同 `_confirm_delete`）。"""
        if not self._confirm_dialogs:
            return True
        from bll.knowledge.maintain import IMPORT_OK, import_question
        from ui.widgets.confirm_dialog import ConfirmDialog

        title, body = import_question(names, where, folder)  # 那一扇的字在 `maintain.import_question`（网页版同一份）
        dlg = ConfirmDialog(self, title, body, confirm_text=IMPORT_OK, cancel_text="取消")
        if not self._exec_dialogs:
            if self._last_confirm is not None:
                self._last_confirm.deleteLater()
            self._last_confirm = dlg
            return False
        try:
            return int(dlg.exec()) == 1
        finally:
            dlg.deleteLater()

    # ---------------- 归一词典 ----------------

    def _build_dict_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)

        bar = QHBoxLayout()
        self._d_type = QComboBox()
        from bll.widgets.knowledge_text import DICT_TYPES, NORMALIZE_COLUMNS   # 网页版同一份（2026-10-26）

        for t in DICT_TYPES:
            self._d_type.addItem(t)
        # 哪家的写法（2026-12-05 术语库）：空着 = 本厂 / 不分哪家；写了就只在认得出原件是那家的时候才用
        self._d_scope = QLineEdit()
        bare_placeholder(self._d_scope, "哪家的写法")
        self._d_variant = QLineEdit()
        bare_placeholder(self._d_variant, "变体写法")
        self._d_standard = QLineEdit()
        bare_placeholder(self._d_standard, "标准名")
        # 添加 / 刷新 2026-09-26 起是图标键（加号 / 转圈箭头），读屏名与悬停都只是「添加」「刷新」
        add = IconButton("plus", label="添加")
        add.clicked.connect(self._add_dict_entry)
        refresh = IconButton("refresh", label="刷新")
        refresh.clicked.connect(self.refresh_dict)
        # 确认选中（2026-09-29）：没有「维护 AI 规则」的人添加的是待确认的提议，要有人确认才生效
        confirm = QPushButton("确认选中")
        set_btn_role(confirm, "primary")
        confirm.clicked.connect(self._confirm_dict_selected)
        delete = QPushButton("删除选中")
        set_btn_role(delete, "fail")
        delete.clicked.connect(self._delete_dict_selected)
        self._d_confirm_btn, self._d_delete_btn = confirm, delete      # 按权限开关（_sync_caps）
        for w in (self._d_type, self._d_scope, self._d_variant, self._d_standard, add, refresh):
            bar.addWidget(w)
        bar.addStretch()
        v.addLayout(bar)
        # 自动整理（2026-10-08 用户「归一词典可以做一些自动化的总结，自动的去整理一些名词的替代写法，然后让人工确认」）：
        # 程序从库里找可能是同一个东西的写法，AI 判，记成待确认（`bll/store/normalize_suggest`）。人人可点：
        # 记的全是提议，确认要「审核确认」。按钮另起一排——塞进上面那一排，这一页最小宽度顶过工作区下限 600
        acts = QHBoxLayout()
        tidy = QPushButton("自动整理")
        set_btn_role(tidy, "ghost")
        tidy.clicked.connect(self.auto_tidy)
        self._d_tidy_btn = tidy
        for w in (tidy, confirm, delete):
            acts.addWidget(w)
        acts.addStretch()
        v.addLayout(acts)

        self._d_table = QTableWidget(0, len(NORMALIZE_COLUMNS))
        self._d_table.setHorizontalHeaderLabels(NORMALIZE_COLUMNS)
        self._d_table.verticalHeader().setVisible(False)
        self._d_table.setAlternatingRowColors(True)
        self._d_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._d_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._d_table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._d_table)
        self._d_rows: list[dict] = []
        self._d_menu = install_row_menu(
            self._d_table, kind="normalize_dict", label="归一映射",
            row_getter=lambda i: self._d_rows[i] if 0 <= i < len(self._d_rows) else None,
            on_result=lambda t: self._d_hint.setText(t))
        self._d_menu.ask_ai.connect(self.ask_ai)
        v.addWidget(self._d_table, stretch=1)

        # 开页空着，只写动作的结果（2026-09-28 铁律 12）
        self._d_hint = QLabel("")
        self._d_hint.setObjectName("dictNormalizeHint")
        self._d_hint.setProperty("class", "infoText")
        v.addWidget(self._d_hint)
        return page

    def refresh_dict(self) -> None:
        """本厂的词条（公司库）在前、随程序发的在后（`bll/terms/library.listing`）。连不上公司库时照旧说原因，
        随程序发的那一批照摆——它们不在库里。"""
        self._sync_caps()
        from bll.terms import library as terms
        from bll.widgets.knowledge_text import normalize_note, normalize_values

        conn = self._open_db(self._d_hint)
        own, why = [], ""
        if conn is not None:
            try:
                own, why = terms.company_rows(conn)
            finally:
                conn.close()
        rows = terms.listing(own)
        self._d_rows = rows
        self._d_table.setRowCount(len(rows))
        for i, r in enumerate(self._d_rows):
            for c, value in enumerate(normalize_values(r)):
                self._d_table.setItem(i, c, QTableWidgetItem(str(value)))
        self._d_table.resizeColumnsToContents()
        if conn is None:
            return                                  # 连不上库的原因已经写在那一行上了
        self._d_hint.setText(f"本厂的词条没读出来：{why}" if why else
                             normalize_note(len(own), len(rows) - len(own)))

    def auto_tidy(self) -> str:
        """「自动整理」：后台找候选、问 AI、记成待确认（`normalize_suggest.tidy`），回来重列。返回中文一句话。"""
        from activity import upload_tasks

        if getattr(self, "_d_tidying", False):
            said = "上一次自动整理还在跑。"
            self._d_hint.setText(said)
            return said
        self._d_tidying = True
        self._d_tidy_btn.setEnabled(False)
        outcome: list = []

        def job(conn, _report):
            from bll.store.normalize_suggest import tidy

            return tidy(conn), "", True

        def on_done(said, why, _ok):
            self._d_tidying = False
            try:
                self._d_tidy_btn.setEnabled(True)
            except RuntimeError:
                return                              # 页面已经没了
            text = str(said or why or "自动整理没跑成。") if isinstance(said, str) else str(why or "自动整理没跑成。")
            self.refresh_dict()
            self._d_hint.setText(text)
            outcome.append(text)

        upload_tasks.run_task(self, job, label="正在整理归一词典", on_done=on_done, transfer=False,
                              ask_on_quit=False)
        if outcome:                                 # 当场跑完了（SYNC）
            return outcome[0]
        said = "正在自动整理……"
        self._d_hint.setText(said)
        return said

    def _picked_dict_ids(self) -> list:
        """归一词典表上选中的那几条的编号（行号对不上行缓存的不算）。"""
        model = self._d_table.selectionModel()
        rows = model.selectedRows() if model is not None else []
        d_rows = getattr(self, "_d_rows", [])
        return [d_rows[ix.row()]["id"] for ix in rows
                if 0 <= ix.row() < len(d_rows) and d_rows[ix.row()].get("id")]

    def _picked_only_shipped(self) -> bool:
        """选中了行、可全是随程序发的那一批（没有编号，不在公司库里）。"""
        model = self._d_table.selectionModel()
        return bool(model is not None and model.selectedRows()) and not self._picked_dict_ids()

    def _nothing_picked_said(self) -> str:
        from bll.widgets.knowledge_text import NORMALIZE_SHIPPED_PICKED

        return NORMALIZE_SHIPPED_PICKED if self._picked_only_shipped() else NOTHING_PICKED_SAID

    def _confirm_dict_selected(self) -> None:
        """待确认的映射 → 生效（2026-09-29）。要「审核确认」，闸门在 bll/store/normalize_dict。"""
        ids = self._picked_dict_ids()
        if not ids:
            # 一行没选也说一句结果（2026-11-26 用户报「删除选中」这类键点了没有任何反应），同 AI 规矩那几颗
            self._d_hint.setText(self._nothing_picked_said())
            return
        conn = self._open_db(self._d_hint)
        if conn is None:
            return
        from bll.store import normalize_dict

        try:
            said = normalize_dict.confirm(conn, ids)
        finally:
            conn.close()
        self.refresh_dict()
        self._d_hint.setText(said)

    def _sync_caps(self) -> None:
        """按这个人的维护权限开关按钮（2026-09-29，判据在 `bll/auth/caps.py`）。灰着不写原因（铁律 12）；
        bll 那道闸照样兜底，右键菜单走的也是那道闸。"""
        try:
            from bll.auth import caps

            review, rules = caps.has(caps.KB_REVIEW), caps.has(caps.RULES_EDIT)
        except Exception:  # noqa: BLE001 - 判不出来就当没有（往紧的方向错）
            review = rules = False
        for name, on in (("_d_confirm_btn", review), ("_d_delete_btn", rules)):
            btn = getattr(self, name, None)
            if btn is not None:
                btn.setEnabled(on)
        for panel in (getattr(self, "_rules", None), getattr(self, "_pages", None)):
            if panel is not None:
                panel.sync_caps()

    def _add_dict_entry(self) -> None:
        variant = self._d_variant.text().strip()
        standard = self._d_standard.text().strip()
        if not variant or not standard:
            self._d_hint.setText("变体与标准名都要填。")
            return
        conn = self._open_db(self._d_hint)
        if conn is None:
            return
        # 写入口收在 bll/store/normalize_dict（2026-09-29）：没有「维护 AI 规则」存成待确认的提议
        from bll.store import normalize_dict

        try:
            ok, said = normalize_dict.add(conn, self._d_type.currentText(), variant, standard,
                                          scope=self._d_scope.text().strip())
        finally:
            conn.close()
        if ok:
            self._d_variant.clear()
            self._d_standard.clear()
        self.refresh_dict()
        self._d_hint.setText(said)

    def _delete_dict_selected(self) -> None:
        ids = self._picked_dict_ids()
        if not ids:
            self._d_hint.setText(self._nothing_picked_said())
            return
        conn = self._open_db(self._d_hint)
        if conn is None:
            return
        from bll.store import normalize_dict   # 删要「维护 AI 规则」（2026-09-29）

        try:
            said = normalize_dict.delete(conn, ids)
        finally:
            conn.close()
        self.refresh_dict()
        self._d_hint.setText(said)

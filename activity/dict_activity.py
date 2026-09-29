"""词典页：备注话术库维护（种子/待确认/已确认）+ 归一化词典维护。

话术库是运营部维护的核心数据资产（工厂考察清单 C18 口径）：
- AI/导入产生的新话术标「待确认」，本页人工确认后转正；
- 槽位 JSON 只读展示（槽位词表在 config/remark_slots.yaml，改词表即时生效）。
本页操作由人直接发起，不走 AI 确认卡片（人已在环）。

2026-09-24 明言大脑电脑版改版「并页」：侧栏上只剩一项「知识库」，本页的三个页签是它的
后三段。顶上换成与记录库页共用的页头（`activity/knowledge_header.py`），自己的 tabBar 藏起来
——同一排东西摆两遍，人会以为是两层导航。**`_tabs`、`_TAB_INDEX`、`_TAB_ZH` 与原来三个页签名
一个字没动**：AI 的 `focus_dict` 按它们定位（AI 契约，「改名就是改名」）。页头的高亮跟着
`_tabs.currentChanged` 走，所以 AI 切页签时页头一起挪；点「记录库」那一段跳回 kb 页。

2026-09-26 加第四个页签「公司知识」（key `pages`）：公司知识层（`bll/knowledge/`）的页在这里维护，
AI 在对话 / 转格式 / 核对 / 识图里按键取用。前三个页签的 key 与名字照旧。
"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from activity.knowledge_header import KnowledgeHeader
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.line_icons import IconButton
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import bare_placeholder

_STATUS_ZH = {"seed": "种子", "pending": "待确认", "confirmed": "已确认"}

#: 列表一条都没有、也没带任何筛选条件时底下那一行写的事实（空着只说事实，2026-09-28 铁律 12）。
#: 带了关键词 / 状态时这两句不成立（筛掉了不等于没有），改说「没有匹配…」（`_pages_empty_fact`）
_NO_PAGES = "没有公司知识页。"
_NO_SKILLS = "没有规矩。"


def _pages_empty_fact(keyword: str, status_zh: str) -> str:
    """「公司知识」列表空着时那一句事实：没带筛选才说「没有公司知识页」，带了就照筛选条件说。"""
    if keyword and status_zh:
        return f"没有匹配「{keyword}」、{status_zh}的页。"
    if keyword:
        return f"没有匹配「{keyword}」的页。"
    if status_zh:
        return f"没有{status_zh}的页。"
    return _NO_PAGES


def _say_state(hint, text: str, last: str) -> str:
    """把列表刷新得出的那一句状态（空着的事实 / 开库失败 / 读页出的问题）写到 `hint` 上，返回这回写的字。

    这一句只在它还成立时挂着：这回没什么要说、而那一行上还是上一回刷新写的那句，就清掉——
    否则加了一条、或把筛选条件清掉之后，表里明明有行，底下还写着「没有…」（2026-09-28 复核，
    同报价页 `_NO_ORDERS` 那条）。那一行上是别的字（动作的结果）时不碰它。
    """
    if text:
        hint.setText(text)
        return text
    if last and hint.text() == last:
        hint.setText("")
    return ""


def _library_processes() -> list[str]:
    """工序名册（配置驱动，改 config/remark_slots.yaml 即生效）。

    读不到配置就退回下面这份内置顺序——**宁可少几个选项，也不让页面建不出来**；
    真正的校验在 `bll/remarks/library.add_template` 里，那里读的是同一份配置。
    """
    try:
        from bll.remarks.library import known_processes

        names = known_processes()
        if names:
            return names
    except Exception:  # noqa: BLE001 - 配置坏了不该让词典页打不开
        pass
    return ["切割", "切边", "磨边", "打孔", "彩釉", "钢化", "均质", "夹层", "中空",
            "粘副框", "U槽", "膜系", "标签", "包装", "注"]


#: 文件里的页按来源怎么称呼（与表里「来源」那一列同一份叫法：随程序发 / 本机文件）
_FILE_SOURCE_SAID = {"shipped": "随程序发的", "local": "本机文件里的"}


def _file_pages_said(pages) -> str:
    """几页**文件里的页**按来源数一数：「随程序发的 2 页、本机文件里的 1 页」。

    文件里的页有两种（2026-09-28 起分两档）：随程序发的（安装目录里）与本机文件（数据盘 config 下，
    只在这一台机器上）。两种都**在应用里删不了、只能关掉**，所以「删不了 / 本来就在生效」这类结果
    要对两种都成立，并照实说是哪一种（表里「来源」那一列写什么，这里就说什么）。
    认 `Page`，也认右键菜单交来的行 dict（带 "source"）。
    """
    from bll.knowledge.model import SOURCE_ZH

    counts: dict[str, int] = {}
    for p in pages:
        src = p.get("source") if isinstance(p, dict) else getattr(p, "source", "")
        src = str(src or "")
        counts[src] = counts.get(src, 0) + 1
    order = [s for s in _FILE_SOURCE_SAID if s in counts] + \
            [s for s in counts if s not in _FILE_SOURCE_SAID]
    parts = []
    for src in order:
        head = _FILE_SOURCE_SAID.get(src) or (f"{SOURCE_ZH.get(src, src)}的" if src else "文件里的")
        parts.append(f"{head} {counts[src]} 页")
    return "、".join(parts)


class DictActivity(PageActivity):
    page_key = "dict"
    theme_key = "order"
    page_title = "词典与话术库"

    #: 测试时置 False：删除不弹确认框、直接放行（同资源页的 `_confirm_dialogs`）
    _confirm_dialogs = True
    #: 测试时置 False：确认框只建不 exec、按「取消」算——离屏跑模态会卡住，而没人点确认就不该删
    _exec_dialogs = True

    def _build(self) -> None:
        #: 最近一次开库失败的原因（空串 = 上次开成了）。apply_params 回给 AI 的那句话据此说实话
        self._db_why = ""
        #: 「公司知识」「AI 规矩」两个列表上一回刷新时写在底下那一行的状态（`_say_state`）
        self._p_state_said = ""
        self._s_state_said = ""
        #: 最近一次删除确认框（离屏用例看它说了什么）
        self._last_confirm = None
        layout = QVBoxLayout(self)
        # 左右留白 12（同整理页 2026-09-16 那次）：带样式时话术库那一排原先要 643px，
        # 超过工作区下限 600——AI 栏五五分一开，这一页就把对话栏往右挤（2026-09-24 P5 量出来的）
        layout.setContentsMargins(12, 20, 12, 20)
        layout.setSpacing(10)
        self._header = KnowledgeHeader("remarks", self._on_pick_segment)
        layout.addWidget(self._header)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_remarks_tab(), "话术库")
        self._tabs.addTab(self._build_dict_tab(), "归一词典")
        self._tabs.addTab(self._build_skills_tab(), "AI 规矩")
        self._tabs.addTab(self._build_pages_tab(), "公司知识")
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
        self._tabs.currentChanged.connect(self._sync_header)
        self._sync_header(self._tabs.currentIndex())
        layout.addWidget(self._tabs, stretch=1)
        wire_button_cursors(self)

    #: 页签 key → 索引（AI 用 focus_dict 定位时按 key 找）
    _TAB_INDEX = {"remarks": 0, "normalize": 1, "skills": 2, "pages": 3}
    _TAB_ZH = {"remarks": "话术库", "normalize": "归一词典", "skills": "AI 规矩", "pages": "公司知识"}

    def _tab_key(self, index: int) -> str:
        return next((k for k, i in self._TAB_INDEX.items() if i == index), "")

    def _sync_header(self, index: int) -> None:
        """页签换了（人点页头、AI `focus_dict`、apply_params）→ 页头的高亮跟过去。"""
        self._header.set_current(self._tab_key(index))

    def _on_pick_segment(self, key: str) -> None:
        """页头上点了哪一段。「记录库」在 kb 页，跳过去；另外三段是本页的页签，只切不跳。

        跳之前把高亮放回本页正摆着的那个页签：跳过去之后本页未必就从人眼前消失了
        （它可能开在单独的窗口里），页头不能亮着一段本页没有的内容。
        """
        if key in self._TAB_INDEX:
            self._tabs.setCurrentIndex(self._TAB_INDEX[key])
            return
        self._sync_header(self._tabs.currentIndex())
        if key == "kb":
            self.go("kb")

    def apply_params(self, params: dict) -> str:
        """切到某个页签并按关键词检索。

        这是用户反馈第 5 条的落点：「话术库和归一词典的操作逻辑不明显」——
        AI 至少要能把人直接带到对的页签上，而不是丢一句「你去词典页看看」。
        """
        tab = str(params.get("focus") or params.get("tab") or "").strip()
        if tab and tab not in self._TAB_INDEX:
            # 2026-09-24 并页：这一页在界面上叫知识库，「词典页」这个名字人已经找不到了
            # 页头上摆着四段（含记录库），所以要说清记录库是另一页、怎么去（P5 复核）
            return (f"知识库里这一页只有话术库、归一词典、AI 规矩、公司知识四栏，没有「{tab}」；"
                    "记录库是另一页（open_page kb）。")
        keyword = str(params.get("keyword") or "").strip()
        if not tab and keyword:
            # 没说哪个页签、只带了关键词：下面按话术库检索，就把话术库摆出来。原先不切，
            # 检索跑在一个看不见的页签上，回的话却说「已打开话术库」（2026-09-24 页头会亮着
            # 真正摆着的那一段，这句假话就当面对不上了）
            tab = "remarks"
        if tab:
            self._tabs.setCurrentIndex(self._TAB_INDEX[tab])

        if tab == "pages":
            # 公司知识：不带关键词也要刷一遍再说话——连不上公司库这件事得当场说出来（铁律 6）
            self._p_keyword.setText(keyword)
            self.refresh_pages()
            if self._db_why:
                # 文件里的页（随程序发的 + 本机文件，2026-09-28 起分两档）不看库，照常列着
                return (f"已打开「公司知识」，但列不出公司库里的页：打不开数据库——{self._db_why}"
                        "（知识文件里的页照常列着）")
            n = self._p_table.rowCount()
            if not keyword:
                return f"已打开知识库的「公司知识」，共 {n} 页。"
            return f"已打开「公司知识」并检索「{keyword}」，找到 {n} 页。"

        # 没指定页签时说真正摆着的那一个，不一律说「话术库」
        where = self._TAB_ZH.get(tab or self._tab_key(self._tabs.currentIndex()), "话术库")
        if not keyword:
            return f"已打开知识库的「{where}」。"

        if tab == "skills":
            self.refresh_skills()
            if self._db_why:
                return f"已打开「AI 规矩」，但列不出内容：打不开数据库——{self._db_why}"
            keyword_note = (f"（这个页签不能按「{keyword}」定位）"
                            if keyword else "")
            n = self._s_table.rowCount()
            return f"已打开「AI 规矩」，共 {n} 条规矩。{keyword_note}"

        if (tab or "remarks") == "remarks":
            # 话术库有检索框，直接填进去查
            self._r_keyword.setText(keyword)
            self.refresh_remarks()
            if self._db_why:
                # 这句回给 AI 转述：库没打开时说「没有匹配的话术」是假话（2026-09-15，
                # 两轮扫描里独立反驳后仍成立的一条），模型会照铁律二原样转述给用户
                return f"已打开「{where}」，但没能检索「{keyword}」：打不开数据库——{self._db_why}"
            n = self._r_table.rowCount()
            if not n:
                return f"已打开「{where}」，但没有匹配「{keyword}」的话术。"
            return f"已打开「{where}」并检索「{keyword}」，找到 {n} 条。"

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
                        f"「{variant.text() if variant else keyword}」→"
                        f"「{standard.text() if standard else '未提供'}」。")
        return f"已打开「{where}」，但表里没有含「{keyword}」的映射。"

    # ---------------- 话术库 ----------------

    def _build_remarks_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)

        bar = QHBoxLayout()
        self._r_process = QComboBox()
        self._r_process.addItem("全部工序", "")
        for p in [*_library_processes(), ""]:
            self._r_process.addItem(p or "（全局行）", p)
        self._r_status = QComboBox()
        self._r_status.addItem("全部状态", "")
        for k, zh in _STATUS_ZH.items():
            self._r_status.addItem(zh, k)
        self._r_keyword = QLineEdit()
        # 占位与图标键的悬停只写名字（2026-09-28 铁律 12：界面上不写提示）
        bare_placeholder(self._r_keyword, "搜索")
        # 检索 2026-09-26 起是放大镜图标键（读屏名仍是「检索」）；确认 / 删除选中带字——它们改库
        search = IconButton("search", label="检索")
        search.clicked.connect(self.refresh_remarks)
        confirm = QPushButton("确认选中")
        set_btn_role(confirm, "primary")
        confirm.clicked.connect(self._confirm_selected)
        delete = QPushButton("删除选中")
        set_btn_role(delete, "fail")
        delete.clicked.connect(self._delete_selected)
        self._r_confirm_btn, self._r_delete_btn = confirm, delete      # 按权限开关（_sync_caps）
        for combo in (self._r_process, self._r_status):
            # 按内容最窄能摆多窄就多窄（选中项仍完整显示在下拉里），这一排才进得了 600
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(4)
        for w in (self._r_process, self._r_status, self._r_keyword, search, confirm, delete):
            bar.addWidget(w)
        bar.addStretch()
        v.addLayout(bar)

        self._r_table = QTableWidget(0, 6)
        self._r_table.setHorizontalHeaderLabels(("编号", "工序", "状态", "出现次数", "来源合同号", "话术正文"))
        self._r_table.verticalHeader().setVisible(False)
        self._r_table.setAlternatingRowColors(True)
        self._r_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._r_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._r_table.horizontalHeader().setStretchLastSection(True)
        self._r_table.itemSelectionChanged.connect(self._show_slots)
        mark_table(self._r_table)
        # 右键菜单（用户反馈第 7 条）。话术条目**本来就不属于任何文件**，
        # 「打开所属文件」会自动置灰（见 links.NO_FILE_KINDS）。
        self._r_rows: list[dict] = []
        self._r_menu = install_row_menu(
            self._r_table, kind="remark_template", label="话术",
            row_getter=lambda i: self._r_rows[i] if 0 <= i < len(self._r_rows) else None,
            on_delete=self._menu_delete_remarks,
            on_result=lambda t: self._r_hint.setText(t))
        self._r_menu.ask_ai.connect(self.ask_ai)
        v.addWidget(self._r_table, stretch=1)

        # 开页空着，选中一行才写那一条的槽位（数据）
        self._r_slots = QLabel("")
        self._r_slots.setObjectName("dictSlots")
        self._r_slots.setProperty("class", "infoText")
        self._r_slots.setWordWrap(True)
        v.addWidget(self._r_slots)

        # 录入区（用户反馈第 1 条：话术库没有添加项功能）。
        # 归一词典页签一直有完整的增删改，话术库页签却只能查和删——两边能力不对称。
        add_box = QFrame()
        add_box.setProperty("zjRole", "infoBox")
        av = QVBoxLayout(add_box)
        av.setSpacing(6)
        cap = QLabel("新增话术")
        cap.setProperty("class", "panelCaption")
        av.addWidget(cap)

        row = QHBoxLayout()
        self._r_new_process = QComboBox()
        self._r_new_process.addItem("（全局说明行）", "")
        for name in _library_processes():
            self._r_new_process.addItem(name, name)
        self._r_new_text = QLineEdit()
        bare_placeholder(self._r_new_text, "话术正文")
        self._r_new_text.returnPressed.connect(self._add_remark)
        add_btn = QPushButton("新增话术")
        set_btn_role(add_btn, "primary")
        add_btn.clicked.connect(self._add_remark)
        row.addWidget(self._r_new_process)
        row.addWidget(self._r_new_text, stretch=1)
        row.addWidget(add_btn)
        av.addLayout(row)
        v.addWidget(add_box)

        # 开页空着，只写动作的结果（2026-09-28 铁律 12）
        self._r_hint = QLabel("")
        self._r_hint.setObjectName("dictRemarksHint")
        self._r_hint.setProperty("class", "infoText")
        v.addWidget(self._r_hint)
        return page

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
            hint.setText(f"打不开数据库：{exc}")
            self._db_why = str(exc)
            return None
        self._db_why = ""
        return conn

    def _menu_delete_remarks(self, rows: list[dict]) -> str:
        """右键删除选中的话术（确认框由菜单负责弹）。"""
        from bll.remarks.library import delete_templates

        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        conn = self._open_db(self._r_hint)
        if conn is None:
            return self._r_hint.text()
        try:
            said = delete_templates(conn, ids)
        finally:
            conn.close()
        self.refresh_remarks()
        return said

    def _add_remark(self) -> None:
        """把录入区的内容写进话术库。查重与工序校验在 bll 层，这里只管界面。"""
        text = self._r_new_text.text().strip()
        if not text:
            self._r_hint.setText("话术正文是空的，没法入库。")
            return
        from bll.remarks.library import add_template
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._r_hint.setText(f"打不开数据库：{exc}")
            return
        try:
            created, said = add_template(
                conn, str(self._r_new_process.currentData() or ""), text,
                source_ref="词典页手工新增")
        finally:
            conn.close()
        self._r_hint.setText(said)
        if created:
            self._r_new_text.clear()
        # 不论新建还是命中已有，都刷新一次——让用户当场看到那一条在哪
        self._r_keyword.setText(text[:12])
        self.refresh_remarks()

    def refresh_remarks(self) -> None:
        self._sync_caps()
        conn = self._open_db(self._r_hint)
        if conn is None:
            return
        try:
            sql = ("SELECT id, process, status, seen_count, source_ref, text, slots_json"
                   " FROM remark_templates WHERE 1=1")
            params: list = []
            process = self._r_process.currentData()
            if self._r_process.currentIndex() > 0:
                sql += " AND process = ?"
                params.append(process)
            status = self._r_status.currentData()
            if status:
                sql += " AND status = ?"
                params.append(status)
            keyword = self._r_keyword.text().strip()
            if keyword:
                sql += " AND text LIKE ?"
                params.append(f"%{keyword}%")
            sql += " ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, seen_count DESC LIMIT 500"
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()
        self._r_rows = [dict(r) for r in rows]
        self._r_table.setRowCount(len(rows))
        for i, r in enumerate(self._r_rows):
            values = (str(r["id"]), r["process"] or "（全局行）",
                      _STATUS_ZH.get(r["status"], r["status"]), str(r["seen_count"]),
                      r["source_ref"], r["text"])
            for c, value in enumerate(values):
                self._r_table.setItem(i, c, QTableWidgetItem(str(value)))
        self._r_table.resizeColumnsToContents()
        self._r_table.setColumnWidth(5, 620)
        self._r_hint.setText(f"共 {len(rows)} 条（最多显示 500）。")

    def _show_slots(self) -> None:
        rows = self._r_table.selectionModel().selectedRows() if self._r_table.selectionModel() else []
        if not rows or not hasattr(self, "_r_rows"):
            return
        # 越界要挡住（2026-09-12 Win7 排查扫出来）：表格行数与行缓存是分两步换的，
        # 选中信号在中间那一刻触发就会 IndexError——而 Qt 槽里抛异常的表现正是
        # 「点了没反应」（只在 stderr 留个栈）。同文件 172 行本来就是这么防的。
        i = rows[0].row()
        if not 0 <= i < len(self._r_rows):
            return
        r = self._r_rows[i]
        slots = json.loads(r.get("slots_json") or "{}")
        if slots:
            text = "；".join(f"{k}＝{v}" for k, v in slots.items())
            self._r_slots.setText(f"参数槽位：{text}")
        else:
            self._r_slots.setText("参数槽位：未抽取到")

    def _selected_ids(self) -> list[int]:
        rows = self._r_table.selectionModel().selectedRows() if self._r_table.selectionModel() else []
        return [self._r_rows[ix.row()]["id"] for ix in rows] if hasattr(self, "_r_rows") else []

    def _confirm_selected(self) -> None:
        ids = self._selected_ids()
        if not ids:
            return
        conn = self._open_db(self._r_hint)
        if conn is None:
            return
        # 走 bll/remarks/library（2026-09-29 维护权限：确认要「审核确认」，闸门只在那一处）
        from bll.remarks.library import confirm_templates

        try:
            said = confirm_templates(conn, ids)
        finally:
            conn.close()
        self.refresh_remarks()
        self._r_hint.setText(said)

    def _confirm_delete(self, body: str) -> bool:
        """删之前问一句（话术、规矩两处共用）。QDialog 不是 QMessageBox（2026-09-24）：后者在
        PySide2 + offscreen 上必段错误，Win7 弹窗关里这两扇确认框一直验不到
        （`ui/widgets/confirm_dialog.py` 文件头）。

        危险动作：确认键红、缺省焦点在「取消」。`_confirm_dialogs=False` 直接放行（测试用）；
        `_exec_dialogs=False` 只建不弹、按没确认算——没人点「删除」就不该删。
        """
        if not self._confirm_dialogs:
            return True
        from ui.widgets.confirm_dialog import ConfirmDialog

        dlg = ConfirmDialog(self, "确认删除", body, confirm_text="删除",
                            cancel_text="取消", danger=True)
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

    def _delete_selected(self) -> None:
        ids = self._selected_ids()
        if not ids:
            return
        if not self._confirm_delete(f"删除选中的 {len(ids)} 条话术？删除后不可恢复。"):
            return
        conn = self._open_db(self._r_hint)
        if conn is None:
            return
        from bll.remarks.library import delete_templates   # 删要「维护 AI 规则」（2026-09-29）

        try:
            said = delete_templates(conn, ids)
        finally:
            conn.close()
        self.refresh_remarks()
        self._r_hint.setText(said)

    # ---------------- AI 规矩（skill，用户反馈第 13、14 条） ----------------

    def _build_skills_tab(self) -> QWidget:
        """管理「AI 的规矩」。**界面上的确认/删除不要口令**——口令挡的是**对话里的 AI**，
        不是坐在机器前的人。但 2026-09-29 起按人的**维护权限**管（用户：维护要有权限、权限能分发）：
        确认要「审核确认」、删要「维护 AI 规则」，没有就置灰（`_sync_caps`），bll 那道闸兜底。
        """
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)

        bar = QHBoxLayout()
        self._s_keyword = QLineEdit()
        bare_placeholder(self._s_keyword, "搜索")
        search = IconButton("search", label="检索")
        search.clicked.connect(self.refresh_skills)
        confirm = QPushButton("确认选中")
        set_btn_role(confirm, "primary")
        confirm.clicked.connect(self._confirm_skills)
        delete = QPushButton("删除选中")
        set_btn_role(delete, "fail")
        delete.clicked.connect(self._delete_skills)
        self._s_confirm_btn, self._s_delete_btn = confirm, delete      # 按权限开关（_sync_caps）
        regen = QPushButton("重新生成规矩文件")
        set_btn_role(regen, "ghost")
        regen.clicked.connect(self._regen_skills)
        for w in (self._s_keyword, search, confirm, delete, regen):
            bar.addWidget(w)
        bar.addStretch()
        v.addLayout(bar)

        self._s_table = QTableWidget(0, 8)
        self._s_table.setHorizontalHeaderLabels(
            ("编号", "阶段", "类别", "级别", "状态", "出现次数", "来源", "标题"))
        self._s_table.verticalHeader().setVisible(False)
        self._s_table.setAlternatingRowColors(True)
        self._s_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._s_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._s_table.horizontalHeader().setStretchLastSection(True)
        self._s_table.itemSelectionChanged.connect(self._show_skill_body)
        mark_table(self._s_table)
        from ui.widgets.table_menu import install_row_menu

        self._s_rows: list[dict] = []
        s_menu = install_row_menu(
            self._s_table, kind="skill_entry", label="规矩",
            row_getter=lambda i: self._s_rows[i] if 0 <= i < len(self._s_rows) else None,
            on_delete=self._menu_delete_skills,
            on_result=lambda t: self._s_hint.setText(t))
        s_menu.ask_ai.connect(self.ask_ai)
        v.addWidget(self._s_table, stretch=1)

        # 两行都开页空着：选中一行才写正文（数据），动作做完才写结果（2026-09-28 铁律 12）
        self._s_body = QLabel("")
        self._s_body.setObjectName("dictSkillBody")
        self._s_body.setProperty("class", "infoText")
        self._s_body.setWordWrap(True)
        v.addWidget(self._s_body)
        self._s_hint = QLabel("")
        self._s_hint.setObjectName("dictSkillsHint")
        self._s_hint.setProperty("class", "infoText")
        self._s_hint.setWordWrap(True)
        v.addWidget(self._s_hint)
        return page

    def refresh_skills(self) -> None:
        from bll.skills.store import SEVERITY_ZH, STAGE_ZH, STATUS_ZH, list_entries
        self._sync_caps()
        conn = self._open_db(self._s_hint)
        if conn is None:
            self._s_state_said = self._s_hint.text()       # 库好了之后下一回刷新要能把它收回来
            return
        keyword = self._s_keyword.text().strip()
        try:
            rows = list_entries(conn, keyword=keyword)
        finally:
            conn.close()
        self._s_rows = rows
        self._s_table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            values = (str(r["id"]), STAGE_ZH.get(r["stage"], r["stage"]),
                      r["category"], SEVERITY_ZH.get(r["severity"], r["severity"]),
                      STATUS_ZH.get(r["status"], r["status"]),
                      str(r["seen_count"]), r["source_ref"], r["title"])
            for c, value in enumerate(values):
                self._s_table.setItem(i, c, QTableWidgetItem(str(value)))
        self._s_table.resizeColumnsToContents()
        empty = "" if rows else (f"没有匹配「{keyword}」的规矩。" if keyword else _NO_SKILLS)
        self._s_state_said = _say_state(self._s_hint, empty, self._s_state_said)

    def _show_skill_body(self) -> None:
        model = self._s_table.selectionModel()
        sel = model.selectedRows() if model else []
        if sel and 0 <= sel[0].row() < len(self._s_rows):
            r = self._s_rows[sel[0].row()]
            self._s_body.setText(f"{r['title']}：{r['body']}")

    def _selected_skill_ids(self) -> list[int]:
        model = self._s_table.selectionModel()
        sel = model.selectedRows() if model else []
        return [int(self._s_rows[ix.row()]["id"]) for ix in sel
                if 0 <= ix.row() < len(self._s_rows)]

    def _confirm_skills(self) -> None:
        from bll.skills.store import confirm_entries

        ids = self._selected_skill_ids()
        if not ids:
            self._s_hint.setText("没有选中规矩。")
            return
        conn = self._open_db(self._s_hint)
        if conn is None:
            return
        try:
            said = confirm_entries(conn, ids)
        finally:
            conn.close()
        self.refresh_skills()
        self._s_hint.setText(said)
        self._regen_skills(quiet=True)

    def _delete_skills(self) -> None:
        ids = self._selected_skill_ids()
        if not ids:
            return
        if not self._confirm_delete(f"删除选中的 {len(ids)} 条规矩？删除后不可恢复。"):
            return
        self._menu_delete_skills([{"id": i} for i in ids])

    def _menu_delete_skills(self, rows: list[dict]) -> str:
        from bll.skills.store import delete_entries

        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        conn = self._open_db(self._s_hint)
        if conn is None:
            return self._s_hint.text()
        try:
            said = delete_entries(conn, ids)
        finally:
            conn.close()
        self.refresh_skills()
        self._regen_skills(quiet=True)
        self._s_hint.setText(said)
        return said

    def _regen_skills(self, quiet: bool = False) -> None:
        from bll.skills.render import generate
        from bll.store import db

        try:
            conn = db.connect()
            try:
                _files, said = generate(conn)
            finally:
                conn.close()
        except OSError as exc:
            said = f"规矩文件没生成出来：{exc}"
        if not quiet:
            self._s_hint.setText(said)

    # ---------------- 公司知识（knowledge_pages，2026-09-26） ----------------

    def _build_pages_tab(self) -> QWidget:
        """「公司知识」：AI 在对话 / 转格式 / 核对 / 识图里按键取用的公司内容页
        （`bll/knowledge/`，2026-09-26 用户「让 ai 在所有的功能里记住更多公司相关的内容」）。

        表里同时列**文件里的页**（来源「随程序发」或「本机文件」：原件在应用里改不了、删不了，
        能关掉、能另存一页盖住它）与**公司库里的页**。在这里新加、改过的页一律先是「待确认」，确认之后下一次装配才带
        （三态口径同话术库 / AI 规矩）。界面上的确认 / 关掉 / 删除不要口令——人已在环。
        每次改动后顺手把库里的页写成本机快照（转格式那条路只读快照、不连库）。
        """
        from bll.knowledge.model import FEATURE_ZH, KIND_ZH, LAYOUT_ZH, PRIORITY_ZH, STAGE_ZH, STATUS_ZH

        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)

        # 按钮分两排：一排九颗会把这一页的最小宽度顶到 800 多，超过工作区的下限 600
        # （2026-09-24 P5 量出来的那条：这一页一宽，明言AI 栏一开三栏互压）
        bar = QHBoxLayout()
        self._p_keyword = QLineEdit()
        bare_placeholder(self._p_keyword, "搜索")
        self._p_keyword.returnPressed.connect(self.refresh_pages)
        search = IconButton("search", label="检索")
        search.clicked.connect(self.refresh_pages)
        self._p_status = self._narrow_combo()
        self._p_status.addItem("全部状态", "")
        for key, zh in STATUS_ZH.items():
            self._p_status.addItem(zh, key)
        self._p_status.currentIndexChanged.connect(lambda _i: self.refresh_pages())
        new = QPushButton("新增一页")
        set_btn_role(new, "ghost")
        new.clicked.connect(self._new_page)
        for w in (self._p_keyword, search, self._p_status, new):
            bar.addWidget(w)
        bar.addStretch()
        v.addLayout(bar)

        acts = QHBoxLayout()
        confirm = QPushButton("确认选中")
        set_btn_role(confirm, "primary")
        confirm.clicked.connect(self._confirm_pages)
        hide = QPushButton("关掉选中")
        set_btn_role(hide, "ghost")
        hide.clicked.connect(self._hide_pages)
        delete = QPushButton("删除选中")
        set_btn_role(delete, "fail")
        delete.clicked.connect(self._delete_pages)
        export = QPushButton("导出给别人")
        set_btn_role(export, "ghost")
        export.clicked.connect(self._export_pages)
        imp = QPushButton("从文件导入")
        set_btn_role(imp, "ghost")
        imp.clicked.connect(self._import_pages)
        # 按权限开关（_sync_caps）。自己的个人页 bll 那道闸不拦，右键删除照样走得通
        self._p_confirm_btn, self._p_hide_btn, self._p_delete_btn, self._p_import_btn = \
            confirm, hide, delete, imp
        for w in (confirm, hide, delete, export, imp):
            acts.addWidget(w)
        acts.addStretch()
        v.addLayout(acts)

        self._p_table = QTableWidget(0, 10)
        self._p_table.setHorizontalHeaderLabels(
            ("编号", "适用", "版式", "阶段", "客户", "类型", "级别", "状态", "来源", "标题"))
        self._p_table.verticalHeader().setVisible(False)
        self._p_table.setAlternatingRowColors(True)
        self._p_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._p_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._p_table.horizontalHeader().setStretchLastSection(True)
        self._p_table.itemSelectionChanged.connect(self._show_page)
        mark_table(self._p_table)
        self._p_rows: list = []            # bll.knowledge.model.Page，与表格行一一对应
        p_menu = install_row_menu(
            self._p_table, kind="knowledge_page", label="知识页",
            row_getter=self._page_row_dict,
            on_delete=self._menu_delete_pages,
            on_result=lambda t: self._p_hint.setText(t))
        p_menu.ask_ai.connect(self.ask_ai)
        v.addWidget(self._p_table, stretch=1)

        # 编辑区：选中一行就摆进来改；「新增一页」清空它
        edit = QFrame()
        e = QVBoxLayout(edit)
        e.setContentsMargins(0, 0, 0, 0)
        e.setSpacing(6)
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("标题"))
        # 旁边已经摆着字段名，输入框不另写占位（2026-09-28 铁律 12）
        self._p_title = QLineEdit()
        row1.addWidget(self._p_title, 1)
        e.addLayout(row1)
        # 六个键分两排、下拉按内容取最小宽（同格式页那两个下拉的做法），不然这一排就要 700 多
        self._p_feature = self._combo_of(FEATURE_ZH)
        self._p_layout = self._combo_of(LAYOUT_ZH)
        self._p_stage = self._combo_of(STAGE_ZH)
        self._p_kind = self._combo_of(KIND_ZH)
        self._p_priority = self._narrow_combo()
        for n, zh in PRIORITY_ZH.items():
            self._p_priority.addItem(zh, n)
        self._p_priority.setCurrentIndex(1)
        self._p_owner = self._narrow_combo()
        self._p_owner.addItem("公司共享", "")
        for group in ((("适用", self._p_feature), ("版式", self._p_layout), ("阶段", self._p_stage)),
                      (("类型", self._p_kind), ("级别", self._p_priority), ("归属", self._p_owner))):
            row2 = QHBoxLayout()
            for lab, combo in group:
                row2.addWidget(QLabel(lab))
                row2.addWidget(combo)
            row2.addStretch()
            e.addLayout(row2)
        row3 = QHBoxLayout()
        row3.addWidget(QLabel("客户"))
        self._p_customer = QLineEdit()
        row3.addWidget(self._p_customer, 1)
        row3.addWidget(QLabel("命中词"))
        self._p_terms = QLineEdit()
        row3.addWidget(self._p_terms, 1)
        e.addLayout(row3)
        self._p_body = QPlainTextEdit()
        bare_placeholder(self._p_body, "正文")
        self._p_body.setTabChangesFocus(True)
        self._p_body.setMaximumHeight(140)
        e.addWidget(self._p_body)
        row4 = QHBoxLayout()
        save = QPushButton("保存这一页")
        set_btn_role(save, "primary")
        save.clicked.connect(self._save_page)
        row4.addWidget(save)
        self._p_editing = QLabel("新的一页")
        self._p_editing.setObjectName("dictPageEditing")     # 编辑区现在是哪一页（状态）
        self._p_editing.setProperty("class", "infoText")
        self._p_editing.setWordWrap(True)
        row4.addWidget(self._p_editing, 1)
        e.addLayout(row4)
        v.addWidget(edit)

        self._p_edit_id = ""          # "" 新页 / "db:12" / "shipped:…"
        self._last_export_text = ""   # 离屏用例看导出的内容（不弹文件框时）
        # 开页空着，只写动作的结果（2026-09-28 铁律 12）
        self._p_hint = QLabel("")
        self._p_hint.setObjectName("dictPagesHint")
        self._p_hint.setProperty("class", "infoText")
        self._p_hint.setWordWrap(True)
        v.addWidget(self._p_hint)
        return page

    @staticmethod
    def _narrow_combo() -> QComboBox:
        """按内容取最小宽的下拉（缺省策略会按最长一项撑开，几个并排就把页面顶宽）。"""
        combo = QComboBox()
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(4)
        return combo

    @classmethod
    def _combo_of(cls, words: dict) -> QComboBox:
        combo = cls._narrow_combo()
        for key, zh in words.items():
            combo.addItem(zh, key)
        return combo

    @staticmethod
    def _pick(combo: QComboBox, key) -> None:
        for i in range(combo.count()):
            if combo.itemData(i) == key:
                combo.setCurrentIndex(i)
                return
        combo.setCurrentIndex(0)

    @staticmethod
    def _page_owner_name() -> str:
        from bll.knowledge.sources import current_owner_name

        return current_owner_name()

    def _page_row_dict(self, i: int):
        if not (0 <= i < len(self._p_rows)):
            return None
        p = self._p_rows[i]
        return {"id": p.db_id, "title": p.title, "source": p.source, "page_id": p.id}

    def refresh_pages(self) -> None:
        self._sync_caps()
        from bll.knowledge import store
        from bll.knowledge.model import (FEATURE_ZH, KIND_ZH, LAYOUT_ZH, PRIORITY_ZH, SOURCE_ZH,
                                         STAGE_ZH, STATUS_ZH)
        from bll.knowledge.sources import load_shipped

        keyword = self._p_keyword.text().strip()
        status = str(self._p_status.currentData() or "")
        owner = self._page_owner_name()
        if self._p_owner.count() == 1 and owner:
            self._p_owner.addItem(f"我自己（{owner}）", owner)
        shipped, problems = load_shipped()
        rows = [p for p in shipped
                if (not status or p.status == status)
                and (not keyword or keyword in (p.title + p.body + p.customer + "、".join(p.match_terms)))]
        why = ""
        conn = self._open_db(self._p_hint)
        # 开库失败那句（`_open_db` 刚写上）也算这回的状态：下面若还有别的要说，别把它盖掉
        db_said = self._p_hint.text() if conn is None else ""
        if conn is not None:
            try:
                got, why = store.list_pages(conn, owner=owner, status=status, keyword=keyword)
            finally:
                conn.close()
            # 库里的页按 (owner, slug) 盖掉同名的文件里的页——显示上也一样，不然人看到两条
            keys = {(p.owner, p.slug) for p in got}
            rows = [p for p in rows if (p.owner, p.slug) not in keys] + got
        self._p_rows = rows
        self._p_table.setRowCount(len(rows))
        for i, p in enumerate(rows):
            values = (p.db_id if p.db_id is not None else "",
                      FEATURE_ZH.get(p.feature, p.feature), LAYOUT_ZH.get(p.layout, p.layout),
                      STAGE_ZH.get(p.stage, p.stage), p.customer, KIND_ZH.get(p.kind, p.kind),
                      PRIORITY_ZH.get(int(p.priority or 2), str(p.priority)),
                      STATUS_ZH.get(p.status, p.status), SOURCE_ZH.get(p.source, p.source), p.title)
            for c, value in enumerate(values):
                self._p_table.setItem(i, c, QTableWidgetItem(str(value)))
        self._p_table.resizeColumnsToContents()
        said = [s for s in (db_said, why) if s]
        if problems:
            # 每一条自己点名是哪一份（本机数据盘上的那几份带「本机数据盘上的」），这里不再冠「随程序发的」
            said.append("知识文件里有几页没接进去：" + "；".join(problems))
        if not rows and not said:
            # 库没开成时 db_said 已在 said 里，走不到这儿：没读到库就不说「没有」
            said.append(_pages_empty_fact(keyword, STATUS_ZH.get(status, status)))
        self._p_state_said = _say_state(self._p_hint, " ".join(said), self._p_state_said)

    def _show_page(self) -> None:
        model = self._p_table.selectionModel()
        sel = model.selectedRows() if model else []
        if not sel or not (0 <= sel[0].row() < len(self._p_rows)):
            return
        from bll.knowledge.model import SOURCE_ZH, STATUS_ZH

        p = self._p_rows[sel[0].row()]
        self._p_edit_id = p.id
        self._p_title.setText(p.title)
        self._pick(self._p_feature, p.feature)
        self._pick(self._p_layout, p.layout)
        self._pick(self._p_stage, p.stage)
        self._pick(self._p_kind, p.kind)
        self._pick(self._p_priority, int(p.priority or 2))
        self._pick(self._p_owner, p.owner)
        self._p_customer.setText(p.customer)
        self._p_terms.setText("、".join(p.match_terms))
        self._p_body.setPlainText(p.body)
        self._p_editing.setText(f"正在改：{p.title}（{SOURCE_ZH.get(p.source, p.source)}，"
                                f"{STATUS_ZH.get(p.status, p.status)}）")

    def _new_page(self) -> None:
        self._p_edit_id = ""
        self._p_table.clearSelection()
        for box in (self._p_title, self._p_customer, self._p_terms):
            box.clear()
        self._p_body.clear()
        for combo in (self._p_feature, self._p_layout, self._p_stage, self._p_kind, self._p_owner):
            combo.setCurrentIndex(0)
        self._p_priority.setCurrentIndex(1)
        self._p_editing.setText("新的一页")
        self._p_title.setFocus()

    def _page_from_editor(self):
        from bll.knowledge.model import Page, slugify, split_terms

        title = self._p_title.text().strip()
        slug = ""
        if self._p_edit_id.startswith(("shipped:", "local:")):
            slug = self._p_edit_id.split("/", 1)[-1]       # 同 slug 才盖得住文件里的那页
        elif self._p_edit_id.startswith("db:"):
            row = next((p for p in self._p_rows if p.id == self._p_edit_id), None)
            slug = row.slug if row is not None else ""
        return Page(slug=slug or slugify(title), title=title, body=self._p_body.toPlainText(),
                    feature=str(self._p_feature.currentData() or "any"),
                    layout=str(self._p_layout.currentData() or "any"),
                    stage=str(self._p_stage.currentData() or "global"),
                    kind=str(self._p_kind.currentData() or "rule"),
                    priority=int(self._p_priority.currentData() or 2),
                    owner=str(self._p_owner.currentData() or ""),
                    customer=self._p_customer.text().strip(),
                    match_terms=split_terms(self._p_terms.text()),
                    status="pending", source="db")

    def _snapshot_said(self, conn) -> str:
        """改完顺手刷本机快照；刷成了不说话，没刷成说一句。"""
        from bll.knowledge.sources import refresh_snapshot

        ok, said = refresh_snapshot(conn, self._page_owner_name())
        return "" if ok else said

    def _save_page(self) -> None:
        from bll.knowledge import store
        from bll.knowledge.lint import lint_pages, say

        page = self._page_from_editor()
        conn = self._open_db(self._p_hint)
        if conn is None:
            return
        who = self._page_owner_name() or "本机"
        try:
            if self._p_edit_id.startswith("db:"):
                ok, said = store.update_page(conn, int(self._p_edit_id[3:]), page, updated_by=who)
            else:
                ok, said = store.add_page(conn, page, updated_by=who)
            if ok:
                said += " " + self._snapshot_said(conn)
        finally:
            conn.close()
        if ok:
            said += say(lint_pages([page]))
            self.refresh_pages()
            if page.id:
                self._p_edit_id = page.id
        self._p_hint.setText(said.strip())

    def _selected_pages(self) -> list:
        model = self._p_table.selectionModel()
        sel = model.selectedRows() if model else []
        return [self._p_rows[ix.row()] for ix in sel if 0 <= ix.row() < len(self._p_rows)]

    def _confirm_pages(self) -> None:
        from bll.knowledge import store

        pages = self._selected_pages()
        if not pages:
            self._p_hint.setText("没有选中页。")
            return
        ids = [p.db_id for p in pages if p.db_id is not None]
        in_files = [p for p in pages if p.db_id is None]      # 随程序发的 + 本机文件
        said = []
        if ids:
            conn = self._open_db(self._p_hint)
            if conn is None:
                return
            try:
                said.append(store.set_status(conn, ids, "confirmed",
                                             updated_by=self._page_owner_name() or "本机"))
                said.append(self._snapshot_said(conn))
            finally:
                conn.close()
        if in_files:
            said.append(f"{_file_pages_said(in_files)}本来就在生效。")
        self.refresh_pages()
        self._p_hint.setText(" ".join(s for s in said if s))

    def _hide_pages(self) -> None:
        from bll.knowledge import store
        from bll.knowledge.model import Page

        pages = self._selected_pages()
        if not pages:
            self._p_hint.setText("没有选中页。")
            return
        conn = self._open_db(self._p_hint)
        if conn is None:
            return
        who = self._page_owner_name() or "本机"
        said = []
        try:
            ids = [p.db_id for p in pages if p.db_id is not None]
            if ids:
                said.append(store.set_status(conn, ids, "hidden", updated_by=who))
            for p in pages:
                if p.db_id is not None:
                    continue
                # 文件里的页（随程序发的 / 本机文件）：另存一行同 slug 的「已关掉」公司页盖住它
                # （原件在安装目录或数据盘上，应用里不改它）
                src_said = _FILE_SOURCE_SAID.get(p.source, "文件里的")
                mask = Page(slug=p.slug, title=p.title, body=p.body, feature=p.feature,
                            layout=p.layout, stage=p.stage, kind=p.kind, priority=p.priority,
                            customer=p.customer, match_terms=p.match_terms, owner="",
                            status="hidden", source="db", source_ref=f"关掉{src_said} {p.id}")
                ok, s = store.add_page(conn, mask, updated_by=who)
                said.append(f"已关掉「{p.title}」。" if ok else s)
            said.append(self._snapshot_said(conn))
        finally:
            conn.close()
        self.refresh_pages()
        self._p_hint.setText(" ".join(s for s in said if s))

    def _delete_pages(self) -> None:
        pages = self._selected_pages()
        if not pages:
            return
        ids = [p.db_id for p in pages if p.db_id is not None]
        in_files = [p for p in pages if p.db_id is None]      # 随程序发的 + 本机文件：删不了，只能关掉
        if not ids:
            self._p_hint.setText(f"{_file_pages_said(in_files)}删不了。")
            return
        if not self._confirm_delete(f"删除选中的 {len(ids)} 页公司知识？删除后不可恢复。"):
            return
        said = self._menu_delete_pages([{"id": i} for i in ids])
        if in_files:
            said += f" 另外{_file_pages_said(in_files)}删不了。"
        self._p_hint.setText(said)

    def _menu_delete_pages(self, rows: list[dict]) -> str:
        from bll.knowledge import store

        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        if not ids:
            # 右键点在文件里的页上（随程序发的 / 本机文件）：行 dict 带着 "source"，照实说是哪一种
            said = f"{_file_pages_said(rows) or '文件里的页'}删不了。"
            self._p_hint.setText(said)
            return said
        conn = self._open_db(self._p_hint)
        if conn is None:
            return self._p_hint.text()
        try:
            said = store.delete_pages(conn, ids)
            note = self._snapshot_said(conn)
        finally:
            conn.close()
        # 右键一次选了库里的页和文件里的页：文件里那几页没删，照实说（不许让人以为全删了）
        in_files = [r for r in rows if r.get("id") is None]
        if in_files:
            said += f" 另外{_file_pages_said(in_files)}删不了。"
        self.refresh_pages()
        self._p_hint.setText((said + " " + note).strip())
        return said

    def _export_pages(self) -> None:
        from bll.knowledge.pagefile import EXPORT_SUFFIX, export_text

        pages = self._selected_pages() or list(self._p_rows)
        if not pages:
            self._p_hint.setText("表里没有可导出的页。")
            return
        text = export_text(pages, who=self._page_owner_name() or "本机")
        if not self._exec_dialogs:
            self._last_export_text = text
            self._p_hint.setText(f"（离屏）已备好 {len(pages)} 页的导出内容。")
            return
        from PySide6.QtWidgets import QFileDialog

        path, _f = QFileDialog.getSaveFileName(self, "导出公司知识页", f"公司知识{EXPORT_SUFFIX}",
                                               f"公司知识页 (*{EXPORT_SUFFIX})")
        if not path:
            return
        try:
            Path(path).write_text(text, encoding="utf-8")
        except OSError as exc:
            self._p_hint.setText(f"没写成：{exc}")
            return
        self._p_hint.setText(f"已把 {len(pages)} 页写到 {path}。")

    def _import_pages(self) -> None:
        if not self._exec_dialogs:
            return
        from PySide6.QtWidgets import QFileDialog

        from bll.knowledge.pagefile import EXPORT_SUFFIX

        path, _f = QFileDialog.getOpenFileName(self, "导入公司知识页", "",
                                               f"公司知识页 (*{EXPORT_SUFFIX});;所有文件 (*)")
        if path:
            self.import_pages_from(path)

    def import_pages_from(self, path: str) -> str:
        """读一份 .erpfkb.md 放进公司库（待确认）。返回说给人听的一句。"""
        from bll.knowledge import store
        from bll.knowledge.pagefile import parse_export

        try:
            text = Path(path).read_text(encoding="utf-8-sig")
        except OSError as exc:
            said = f"读不出这份文件：{exc}"
            self._p_hint.setText(said)
            return said
        pages, problems, origin = parse_export(text)
        conn = self._open_db(self._p_hint)
        if conn is None:
            return self._p_hint.text()
        try:
            _kept, _skipped, said = store.import_pages(
                conn, pages, owner=str(self._p_owner.currentData() or ""), status="pending",
                updated_by=self._page_owner_name() or "本机")
        finally:
            conn.close()
        if origin:
            said = f"来历：{origin}。" + said
        if problems:
            said += " 有几页没进来：" + "；".join(problems)
        self.refresh_pages()
        self._p_hint.setText(said)
        return said

    # ---------------- 归一词典 ----------------

    def _build_dict_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)

        bar = QHBoxLayout()
        self._d_type = QComboBox()
        for t in ("客户名", "品名", "工序名", "膜系", "胶片", "单位", "其他"):
            self._d_type.addItem(t)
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
        for w in (self._d_type, self._d_variant, self._d_standard, add, refresh, confirm, delete):
            bar.addWidget(w)
        bar.addStretch()
        v.addLayout(bar)

        self._d_table = QTableWidget(0, 5)
        self._d_table.setHorizontalHeaderLabels(("编号", "类型", "变体", "标准名", "状态"))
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
        self._sync_caps()
        conn = self._open_db(self._d_hint)
        if conn is None:
            return
        try:
            rows = conn.execute(
                "SELECT id, dict_type, variant, standard, status FROM normalize_dict ORDER BY dict_type, id"
            ).fetchall()
        finally:
            conn.close()
        from bll.store.normalize_dict import STATUS_ZH as _NORM_STATUS

        self._d_rows = [dict(r) for r in rows]
        self._d_table.setRowCount(len(rows))
        for i, r in enumerate(self._d_rows):
            status = _NORM_STATUS.get(str(r.get("status") or "confirmed"), "生效")
            for c, value in enumerate((str(r["id"]), r["dict_type"], r["variant"], r["standard"], status)):
                self._d_table.setItem(i, c, QTableWidgetItem(str(value)))
        self._d_table.resizeColumnsToContents()
        self._d_hint.setText(f"共 {len(rows)} 条映射。")

    def _confirm_dict_selected(self) -> None:
        """待确认的映射 → 生效（2026-09-29）。要「审核确认」，闸门在 bll/store/normalize_dict。"""
        rows = self._d_table.selectionModel().selectedRows() if self._d_table.selectionModel() else []
        ids = [self._d_rows[ix.row()]["id"] for ix in rows if 0 <= ix.row() < len(self._d_rows)]
        if not ids:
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

            review, rules, kb = (caps.has(caps.KB_REVIEW), caps.has(caps.RULES_EDIT),
                                 caps.has(caps.KB_EDIT))
        except Exception:  # noqa: BLE001 - 判不出来就当没有（往紧的方向错）
            review = rules = kb = False
        for name, on in (("_r_confirm_btn", review), ("_s_confirm_btn", review), ("_p_confirm_btn", review),
                         ("_d_confirm_btn", review), ("_r_delete_btn", rules), ("_s_delete_btn", rules),
                         ("_d_delete_btn", rules), ("_p_hide_btn", kb), ("_p_delete_btn", kb),
                         ("_p_import_btn", kb)):
            btn = getattr(self, name, None)
            if btn is not None:
                btn.setEnabled(on)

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
            ok, said = normalize_dict.add(conn, self._d_type.currentText(), variant, standard)
        finally:
            conn.close()
        if ok:
            self._d_variant.clear()
            self._d_standard.clear()
        self.refresh_dict()
        self._d_hint.setText(said)

    def _delete_dict_selected(self) -> None:
        rows = self._d_table.selectionModel().selectedRows() if self._d_table.selectionModel() else []
        ids = [self._d_rows[ix.row()]["id"] for ix in rows] if hasattr(self, "_d_rows") else []
        if not ids:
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

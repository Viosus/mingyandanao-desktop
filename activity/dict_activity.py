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

2026-09-30「AI 规矩」（key `skills`）换了底子：AI 规则并进规则库（公司知识表里「类型 = 规矩」的页，
格式页原先那份「个人转换规则」也在这里），两个页签是同一个编辑器
（`activity/knowledge_pages_panel.PagesPanel`）的两个实例，只差列哪一类。

2026-10-04 收件规则：资源页「AI收件箱」页签的「收件规则」键与行上的「看规则」跳过来时带 `feature="inbox"`
（只列收件规则，那句话说「收件核对用的」）与 `select=规则编号`（刷完选中那一条，状态筛选先放回「全部状态」）。
"""

from __future__ import annotations

import json

from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from activity.knowledge_header import KnowledgeHeader
from activity.knowledge_pages_panel import _NO_PAGES, _NO_RULES, PagesPanel  # noqa: F401 - 测试按老名字取
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.line_icons import IconButton
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import bare_placeholder

_STATUS_ZH = {"seed": "种子", "pending": "待确认", "confirmed": "已确认"}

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


class DictActivity(PageActivity):
    page_key = "dict"
    page_title = "词典与话术库"

    #: 测试时置 False：删除不弹确认框、直接放行（同资源页的 `_confirm_dialogs`）
    _confirm_dialogs = True
    #: 测试时置 False：确认框只建不 exec、按「取消」算——离屏跑模态会卡住，而没人点确认就不该删
    _exec_dialogs = True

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
        self._header = KnowledgeHeader("remarks", self._on_pick_segment)
        layout.addWidget(self._header)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_remarks_tab(), "话术库")
        self._tabs.addTab(self._build_dict_tab(), "归一词典")
        # AI 规矩与公司知识是同一张表、同一个编辑器（2026-09-30，AI 规则并进规则库），只差列哪一类
        self._rules = PagesPanel(self, rules=True)
        self._pages = PagesPanel(self, rules=False)
        self._tabs.addTab(self._rules, "AI 规矩")
        self._tabs.addTab(self._pages, "公司知识")
        # 我的记忆（2026-10-06）：一个人自己记下的习惯与常用值，只列自己的（`activity/memory_panel.py`）
        from activity.memory_panel import MemoryPanel

        self._memory = MemoryPanel(self)
        self._tabs.addTab(self._memory, "我的记忆")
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
    _TAB_INDEX = {"remarks": 0, "normalize": 1, "skills": 2, "pages": 3, "memory": 4}
    _TAB_ZH = {"remarks": "话术库", "normalize": "归一词典", "skills": "AI 规矩", "pages": "公司知识",
               "memory": "我的记忆"}

    def _tab_key(self, index: int) -> str:
        return next((k for k, i in self._TAB_INDEX.items() if i == index), "")

    def _sync_header(self, index: int) -> None:
        """页签换了（人点页头、AI `focus_dict`、apply_params）→ 页头的高亮跟过去。
        切到「我的记忆」时现读一遍（记忆可能刚在对话或整理里记下）。"""
        self._header.set_current(self._tab_key(index))
        memory = getattr(self, "_memory", None)
        if memory is not None and self._tab_key(index) == "memory":
            memory.refresh()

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
            return (f"知识库里这一页只有话术库、归一词典、AI 规矩、公司知识、记忆五栏，没有「{tab}」；"
                    "记录库是另一页（open_page kb）。")
        keyword = str(params.get("keyword") or "").strip()
        if not tab and keyword:
            # 没说哪个页签、只带了关键词：下面按话术库检索，就把话术库摆出来。原先不切，
            # 检索跑在一个看不见的页签上，回的话却说「已打开话术库」（2026-09-24 页头会亮着
            # 真正摆着的那一段，这句假话就当面对不上了）
            tab = "remarks"
        if tab:
            self._tabs.setCurrentIndex(self._TAB_INDEX[tab])

        if tab in ("pages", "skills"):
            # AI 规矩 / 公司知识：不带关键词也要刷一遍再说话——连不上公司库这件事得当场说出来（铁律 6）。
            # `feature`：格式页「转换规则」那颗键跳过来时带 format，只列转格式用的规则（2026-09-30）；
            # 收件箱「收件规则」/「看规则」跳过来时带 inbox，只列收件规则（2026-10-04）。
            # `select`：收件箱「看规则」给的规则编号，刷完选中那一条（状态筛选先放回「全部状态」，不然可能筛掉它）
            panel, zh, unit = ((self._pages, "公司知识", "页") if tab == "pages"
                               else (self._rules, "AI 规矩", "条"))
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
            panel.refresh()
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
                if panel.select_page(select):
                    row = next((p for p in panel.rows if str(p.db_id) == str(select).strip()), None)
                    picked = f"，选中了「{row.title}」（编号 {row.db_id}）" if row is not None else ""
                else:
                    picked = f"，编号 {select} 不在这个列表里"
            if not keyword:
                return f"已打开知识库的「{zh}」，{scope}共 {n} {unit}{picked}。"
            return f"已打开「{zh}」并检索「{keyword}」，找到{scope} {n} {unit}{picked}。"

        # 没指定页签时说真正摆着的那一个，不一律说「话术库」
        where = self._TAB_ZH.get(tab or self._tab_key(self._tabs.currentIndex()), "话术库")
        if not keyword:
            return f"已打开知识库的「{where}」。"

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

    def _confirm_delete(self, body: str, *, title: str = "确认删除", confirm_text: str = "删除") -> bool:
        """删之前问一句（话术、规矩两处共用）。QDialog 不是 QMessageBox（2026-09-24）：后者在
        PySide2 + offscreen 上必段错误，Win7 弹窗关里这两扇确认框一直验不到
        （`ui/widgets/confirm_dialog.py` 文件头）。

        危险动作：确认键红、缺省焦点在「取消」。`_confirm_dialogs=False` 直接放行（测试用）；
        `_exec_dialogs=False` 只建不弹、按没确认算——没人点「删除」就不该删。
        `title` / `confirm_text`：窗题与确认键照动作写（「AI 规矩」页签的「驳回选中」借这一扇时写「确认驳回」「驳回」，
        2026-10-04 复核：驳回与删除是用户分开的两件事、要的权限也不一样）。
        """
        if not self._confirm_dialogs:
            return True
        from ui.widgets.confirm_dialog import ConfirmDialog

        dlg = ConfirmDialog(self, title, body, confirm_text=confirm_text,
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

    # ---------------- AI 规矩 / 公司知识（activity/knowledge_pages_panel.py） ----------------

    def refresh_skills(self) -> None:
        """「AI 规矩」页签刷新（key `skills` 是 AI 契约，名字不动）。"""
        self._rules.refresh()

    def refresh_pages(self) -> None:
        self._pages.refresh()

    def stop_workers(self) -> None:
        """关窗时：「AI 规矩」页签在后台让 AI 查冲突的线程，停下并等到它停（同核对页那条）。"""
        self._rules.stop_workers()

    def workers_running(self) -> bool:
        return self._rules.workers_running()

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

            review, rules = caps.has(caps.KB_REVIEW), caps.has(caps.RULES_EDIT)
        except Exception:  # noqa: BLE001 - 判不出来就当没有（往紧的方向错）
            review = rules = False
        for name, on in (("_r_confirm_btn", review), ("_d_confirm_btn", review),
                         ("_r_delete_btn", rules), ("_d_delete_btn", rules)):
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

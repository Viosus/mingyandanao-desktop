"""词典页：备注话术库维护（种子/待确认/已确认）+ 归一化词典维护。

话术库是运营部维护的核心数据资产（工厂考察清单 C18 口径）：
- AI/导入产生的新话术标「待确认」，本页人工确认后转正；
- 槽位 JSON 只读展示（槽位词表在 config/remark_slots.yaml，改词表即时生效）。
本页操作由人直接发起，不走 AI 确认卡片（人已在环）。
"""

from __future__ import annotations

import json

from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from ui.styles.loader import apply_message_box_style, mark_table, set_btn_role, wire_button_cursors
from ui.widgets.table_menu import install_row_menu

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
    theme_key = "order"
    page_title = "词典与话术库"

    def _build(self) -> None:
        #: 最近一次开库失败的原因（空串 = 上次开成了）。apply_params 回给 AI 的那句话据此说实话
        self._db_why = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        layout.addWidget(title)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_remarks_tab(), "话术库")
        self._tabs.addTab(self._build_dict_tab(), "归一词典")
        self._tabs.addTab(self._build_skills_tab(), "AI 规矩")
        layout.addWidget(self._tabs, stretch=1)
        wire_button_cursors(self)

    #: 页签 key → 索引（AI 用 focus_dict 定位时按 key 找）
    _TAB_INDEX = {"remarks": 0, "normalize": 1, "skills": 2}
    _TAB_ZH = {"remarks": "话术库", "normalize": "归一词典", "skills": "AI 规矩"}

    def apply_params(self, params: dict) -> str:
        """切到某个页签并按关键词检索。

        这是用户反馈第 5 条的落点：「话术库和归一词典的操作逻辑不明显」——
        AI 至少要能把人直接带到对的页签上，而不是丢一句「你去词典页看看」。
        """
        tab = str(params.get("focus") or params.get("tab") or "").strip()
        if tab and tab not in self._TAB_INDEX:
            return f"词典页只有话术库、归一词典、AI 规矩三个页签，没有「{tab}」。"
        if tab:
            self._tabs.setCurrentIndex(self._TAB_INDEX[tab])

        keyword = str(params.get("keyword") or "").strip()
        where = self._TAB_ZH.get(tab or "remarks", "话术库")
        if not keyword:
            return f"已打开词典与话术库页的「{where}」。"

        if tab == "skills":
            self.refresh_skills()
            if self._db_why:
                return f"已打开「AI 规矩」，但列不出内容：打不开数据库——{self._db_why}"
            keyword_note = (f"（这个页签暂不支持按「{keyword}」定位，请在表里找）"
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
        self._r_keyword.setPlaceholderText("话术关键词…")
        search = QPushButton("检索")
        set_btn_role(search, "ghost")
        search.clicked.connect(self.refresh_remarks)
        confirm = QPushButton("确认选中")
        set_btn_role(confirm, "primary")
        confirm.clicked.connect(self._confirm_selected)
        delete = QPushButton("删除选中")
        set_btn_role(delete, "fail")
        delete.clicked.connect(self._delete_selected)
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
        # 「打开所属文件」会自动置灰并把原因写进 tooltip（见 links.NO_FILE_KINDS）。
        self._r_rows: list[dict] = []
        self._r_menu = install_row_menu(
            self._r_table, kind="remark_template", label="话术",
            row_getter=lambda i: self._r_rows[i] if 0 <= i < len(self._r_rows) else None,
            on_delete=self._menu_delete_remarks,
            on_result=lambda t: self._r_hint.setText(t))
        self._r_menu.ask_ai.connect(self.ask_ai)
        v.addWidget(self._r_table, stretch=1)

        self._r_slots = QLabel("选中一行可查看抽取出的参数槽位。")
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
        self._r_new_text.setPlaceholderText("话术正文，例：充氩气、黑色结构胶")
        self._r_new_text.returnPressed.connect(self._add_remark)
        add_btn = QPushButton("新增话术")
        set_btn_role(add_btn, "primary")
        add_btn.clicked.connect(self._add_remark)
        row.addWidget(self._r_new_process)
        row.addWidget(self._r_new_text, stretch=1)
        row.addWidget(add_btn)
        av.addLayout(row)
        tip = QLabel("新增的话术一律标「待确认」，在上表里选中后点「确认选中」才转正。")
        tip.setProperty("class", "infoText")
        tip.setWordWrap(True)
        av.addWidget(tip)
        v.addWidget(add_box)

        self._r_hint = QLabel("点「检索」加载话术库。")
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
            self._r_slots.setText("参数槽位：未抽取到（词表未覆盖，可在 config/remark_slots.yaml 补正则）")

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
        try:
            conn.executemany(
                "UPDATE remark_templates SET status='confirmed',"
                " updated_at=datetime('now', '+8 hours') WHERE id=?",
                [(i,) for i in ids])
            conn.commit()
        finally:
            conn.close()
        self.refresh_remarks()

    def _delete_selected(self) -> None:
        ids = self._selected_ids()
        if not ids:
            return
        box = QMessageBox(self)
        box.setWindowTitle("确认删除")
        box.setText(f"删除选中的 {len(ids)} 条话术？删除后不可恢复。")
        box.setStandardButtons(QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok)
        box.button(QMessageBox.StandardButton.Ok).setText("删除")
        box.button(QMessageBox.StandardButton.Cancel).setText("取消")
        apply_message_box_style(box)
        if box.exec() != QMessageBox.StandardButton.Ok:
            return
        conn = self._open_db(self._r_hint)
        if conn is None:
            return
        try:
            conn.executemany("DELETE FROM remark_templates WHERE id=?", [(i,) for i in ids])
            conn.commit()
        finally:
            conn.close()
        self.refresh_remarks()

    # ---------------- AI 规矩（skill，用户反馈第 13、14 条） ----------------

    def _build_skills_tab(self) -> QWidget:
        """管理「AI 的规矩」。**界面上的确认/删除不要口令**——人直接在界面上操作
        本来就是最高权限（与话术库页「人已在环」的口径一致，见文件头）；
        口令挡的是**对话里的 AI**，不是坐在机器前的人。这条口径如有异议再收紧。
        """
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)

        bar = QHBoxLayout()
        self._s_keyword = QLineEdit()
        self._s_keyword.setPlaceholderText("规矩关键词…")
        search = QPushButton("检索")
        set_btn_role(search, "ghost")
        search.clicked.connect(self.refresh_skills)
        confirm = QPushButton("确认选中")
        set_btn_role(confirm, "primary")
        confirm.clicked.connect(self._confirm_skills)
        delete = QPushButton("删除选中")
        set_btn_role(delete, "fail")
        delete.clicked.connect(self._delete_skills)
        regen = QPushButton("重新生成规矩文件")
        set_btn_role(regen, "ghost")
        regen.setToolTip("把库里已确认的规矩重新生成为按阶段分的 md 文件")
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

        self._s_body = QLabel("选中一行可查看规矩的完整正文。")
        self._s_body.setProperty("class", "infoText")
        self._s_body.setWordWrap(True)
        v.addWidget(self._s_body)
        self._s_hint = QLabel("发现 AI 哪里做错了，在对话里说「记一条规矩」即可（AI 会"
                              "记成待确认）；在这里确认后才真正开始约束 AI。")
        self._s_hint.setProperty("class", "infoText")
        self._s_hint.setWordWrap(True)
        v.addWidget(self._s_hint)
        return page

    def refresh_skills(self) -> None:
        from bll.skills.store import SEVERITY_ZH, STAGE_ZH, STATUS_ZH, list_entries
        conn = self._open_db(self._s_hint)
        if conn is None:
            return
        try:
            rows = list_entries(conn, keyword=self._s_keyword.text().strip())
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
        if not rows:
            self._s_hint.setText("还没有任何规矩。发现 AI 哪里做错了，"
                                 "在对话里让它「记一条规矩」就会出现在这里。")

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
            self._s_hint.setText("先选中要确认的规矩。")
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
        box = QMessageBox(self)
        box.setWindowTitle("确认删除")
        box.setText(f"删除选中的 {len(ids)} 条规矩？删除后不可恢复，"
                    "AI 从下一轮对话起就不再受它们约束。")
        box.setStandardButtons(QMessageBox.StandardButton.Cancel
                               | QMessageBox.StandardButton.Ok)
        box.button(QMessageBox.StandardButton.Ok).setText("删除")
        box.button(QMessageBox.StandardButton.Cancel).setText("取消")
        apply_message_box_style(box)
        if box.exec() != QMessageBox.StandardButton.Ok:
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
        self._d_variant.setPlaceholderText("变体写法（如：歇甲城）")
        self._d_standard = QLineEdit()
        self._d_standard.setPlaceholderText("标准名（如：昌平区北七家镇歇甲庄村(A地块)）")
        add = QPushButton("添加")
        set_btn_role(add, "primary")
        add.clicked.connect(self._add_dict_entry)
        refresh = QPushButton("刷新")
        set_btn_role(refresh, "ghost")
        refresh.clicked.connect(self.refresh_dict)
        delete = QPushButton("删除选中")
        set_btn_role(delete, "fail")
        delete.clicked.connect(self._delete_dict_selected)
        for w in (self._d_type, self._d_variant, self._d_standard, add, refresh, delete):
            bar.addWidget(w)
        bar.addStretch()
        v.addLayout(bar)

        self._d_table = QTableWidget(0, 4)
        self._d_table.setHorizontalHeaderLabels(("编号", "类型", "变体", "标准名"))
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

        self._d_hint = QLabel("同物异名的归一映射：解析与核对时按此表把变体折到标准名。")
        self._d_hint.setProperty("class", "infoText")
        v.addWidget(self._d_hint)
        return page

    def refresh_dict(self) -> None:
        conn = self._open_db(self._d_hint)
        if conn is None:
            return
        try:
            rows = conn.execute(
                "SELECT id, dict_type, variant, standard FROM normalize_dict ORDER BY dict_type, id"
            ).fetchall()
        finally:
            conn.close()
        self._d_rows = [dict(r) for r in rows]
        self._d_table.setRowCount(len(rows))
        for i, r in enumerate(self._d_rows):
            for c, value in enumerate((str(r["id"]), r["dict_type"], r["variant"], r["standard"])):
                self._d_table.setItem(i, c, QTableWidgetItem(str(value)))
        self._d_table.resizeColumnsToContents()
        self._d_hint.setText(f"共 {len(rows)} 条映射。")

    def _add_dict_entry(self) -> None:
        variant = self._d_variant.text().strip()
        standard = self._d_standard.text().strip()
        if not variant or not standard:
            self._d_hint.setText("变体与标准名都要填。")
            return
        conn = self._open_db(self._d_hint)
        if conn is None:
            return
        try:
            conn.execute(
                "INSERT INTO normalize_dict(dict_type, variant, standard) VALUES(?,?,?)",
                (self._d_type.currentText(), variant, standard))
            conn.commit()
        finally:
            conn.close()
        self._d_variant.clear()
        self._d_standard.clear()
        self.refresh_dict()

    def _delete_dict_selected(self) -> None:
        rows = self._d_table.selectionModel().selectedRows() if self._d_table.selectionModel() else []
        ids = [self._d_rows[ix.row()]["id"] for ix in rows] if hasattr(self, "_d_rows") else []
        if not ids:
            return
        conn = self._open_db(self._d_hint)
        if conn is None:
            return
        try:
            conn.executemany("DELETE FROM normalize_dict WHERE id=?", [(i,) for i in ids])
            conn.commit()
        finally:
            conn.close()
        self.refresh_dict()

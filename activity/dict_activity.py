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

_STATUS_ZH = {"seed": "种子", "pending": "待确认", "confirmed": "已确认"}


class DictActivity(PageActivity):
    page_key = "dict"
    theme_key = "order"
    page_title = "词典与话术库"

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        layout.addWidget(title)

        tabs = QTabWidget()
        tabs.addTab(self._build_remarks_tab(), "话术库")
        tabs.addTab(self._build_dict_tab(), "归一词典")
        layout.addWidget(tabs, stretch=1)
        wire_button_cursors(self)

    # ---------------- 话术库 ----------------

    def _build_remarks_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)

        bar = QHBoxLayout()
        self._r_process = QComboBox()
        self._r_process.addItem("全部工序", "")
        for p in ("切割", "切边", "磨边", "打孔", "彩釉", "钢化", "均质", "夹层", "中空",
                  "粘副框", "U槽", "膜系", "标签", "包装", "注", ""):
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
        self._r_table.setHorizontalHeaderLabels(("编号", "工序", "状态", "出现次数", "来源单号", "话术正文"))
        self._r_table.verticalHeader().setVisible(False)
        self._r_table.setAlternatingRowColors(True)
        self._r_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._r_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._r_table.horizontalHeader().setStretchLastSection(True)
        self._r_table.itemSelectionChanged.connect(self._show_slots)
        mark_table(self._r_table)
        v.addWidget(self._r_table, stretch=1)

        self._r_slots = QLabel("选中一行可查看抽取出的参数槽位。")
        self._r_slots.setProperty("class", "infoText")
        self._r_slots.setWordWrap(True)
        v.addWidget(self._r_slots)
        self._r_hint = QLabel("点「检索」加载话术库。")
        self._r_hint.setProperty("class", "infoText")
        v.addWidget(self._r_hint)
        return page

    def refresh_remarks(self) -> None:
        try:
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            self._r_hint.setText(f"打不开数据库：{exc}")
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
        r = self._r_rows[rows[0].row()]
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
        from bll.store import db

        conn = db.connect()
        try:
            conn.executemany(
                "UPDATE remark_templates SET status='confirmed',"
                " updated_at=datetime('now','localtime') WHERE id=?",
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
        from bll.store import db

        conn = db.connect()
        try:
            conn.executemany("DELETE FROM remark_templates WHERE id=?", [(i,) for i in ids])
            conn.commit()
        finally:
            conn.close()
        self.refresh_remarks()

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
        v.addWidget(self._d_table, stretch=1)

        self._d_hint = QLabel("同物异名的归一映射：解析与核对时按此表把变体折到标准名。")
        self._d_hint.setProperty("class", "infoText")
        v.addWidget(self._d_hint)
        return page

    def refresh_dict(self) -> None:
        from bll.store import db

        conn = db.connect()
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
        from bll.store import db

        conn = db.connect()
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
        from bll.store import db

        conn = db.connect()
        try:
            conn.executemany("DELETE FROM normalize_dict WHERE id=?", [(i,) for i in ids])
            conn.commit()
        finally:
            conn.close()
        self.refresh_dict()

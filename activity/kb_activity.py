"""记录库页：常用功能与罕见情况的知识条目维护。

定位（用户需求 4 的落地形态）：用户想"用 AI 添加小功能"，插件机制维护成本高且与
"规则>AI、人在环"铁律冲突，故 MVP 退化为记录库——
- kind=note「罕见情况」：遇到过的特殊单据/处理办法，AI 对话可检索（kb_search）；
- kind=action「常用功能」：把一段常做的操作记下来（含步骤/参数），下次让 AI 照做。
AI 也能通过 kb_add 工具往这里写，但那条路径要过确认卡片；本页是人直接操作（人已在环）。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtCore import Qt

from activity._base import PageActivity
from ui.styles.loader import apply_message_box_style, mark_table, set_btn_role, wire_button_cursors
from ui.widgets.table_menu import install_row_menu

_KIND_ZH = {"note": "罕见情况", "action": "常用功能"}


def _as_int(value) -> int | None:
    """条目编号；认不成整数（空、None、乱写的串）一律当没有。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class KbActivity(PageActivity):
    page_key = "kb"
    theme_key = "order"
    page_title = "记录库"

    def _build(self) -> None:
        self._rows: list[dict] = []
        self._editing_id: int | None = None
        #: 上一次 refresh 为什么没列出来（空串 = 列出来了）
        self._db_why = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        self._search = QLineEdit()
        self._search.setPlaceholderText("按标题或正文检索…")
        self._search.setFixedWidth(240)
        self._search.returnPressed.connect(self.refresh)
        head.addWidget(self._search)
        btn_search = QPushButton("检索")
        set_btn_role(btn_search, "ghost")
        btn_search.clicked.connect(self.refresh)
        head.addWidget(btn_search)
        head.addWidget(self._make_btn("删除选中", "fail", self._delete_selected))
        layout.addLayout(head)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(("编号", "类型", "标题", "更新时间"))
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.itemSelectionChanged.connect(self._on_select)
        mark_table(self._table)
        # 右键菜单（用户反馈第 7 条）。记录库条目是人自己写的，不属于任何文件，
        # 「打开所属文件」会置灰并说明原因。
        self._rows: list[dict] = []
        self._menu = install_row_menu(
            self._table, kind="kb_entry", label="记录",
            row_getter=lambda i: self._rows[i] if 0 <= i < len(self._rows) else None,
            on_delete=self._menu_delete, on_result=lambda t: self._hint.setText(t))
        self._menu.ask_ai.connect(self.ask_ai)
        splitter.addWidget(self._table)

        editor = QWidget()
        ev = QVBoxLayout(editor)
        ev.setContentsMargins(10, 0, 0, 0)
        ev.setSpacing(6)
        row = QHBoxLayout()
        self._kind = QComboBox()
        for k, zh in _KIND_ZH.items():
            self._kind.addItem(zh, k)
        self._kind.currentIndexChanged.connect(self._sync_action_row)
        row.addWidget(self._kind)
        self._title = QLineEdit()
        self._title.setPlaceholderText("标题（如：客户带料单怎么开）")
        row.addWidget(self._title, stretch=1)
        ev.addLayout(row)
        self._body = QPlainTextEdit()
        self._body.setPlaceholderText(
            "正文：把情况说清楚——遇到什么、怎么判断、怎么处理。\n"
            "AI 对话检索到这条时会照着回答，所以写清前提条件。")
        ev.addWidget(self._body, stretch=1)

        # 常用功能的页面绑定（用户反馈第 8 条）。action_json 这一列建了两个版本
        # **从来没有任何写入方**——右栏与索引栏的「常用功能」因此永远是纯文本。
        # 绑定 = 选一个页面 + 可选关键词，点这条常用功能就带参数跳过去。
        action_row = QHBoxLayout()
        self._action_label = QLabel("点击后打开")
        action_row.addWidget(self._action_label)
        self._action_page = QComboBox()
        self._action_page.addItem("（不绑定页面，点了把正文交给 AI）", "")
        from activity.ui_actions import KNOWN_PAGES, PAGE_TITLES

        for key in KNOWN_PAGES:
            if key == "chat":
                continue          # 明言AI 随时能在右边打开，绑它没有意义
            # 直接用页面名，不再拼「页」字：2026-09-24 加了「首页」，拼出来就是「首页页」
            self._action_page.addItem(PAGE_TITLES[key], key)
        action_row.addWidget(self._action_page)
        self._action_keyword = QLineEdit()
        self._action_keyword.setPlaceholderText("定位关键词（可留空），如客户名或合同号")
        action_row.addWidget(self._action_keyword, stretch=1)
        ev.addLayout(action_row)
        btn_row = QHBoxLayout()
        self._editing_hint = QLabel("新建条目")
        self._editing_hint.setProperty("class", "infoText")
        btn_row.addWidget(self._editing_hint)
        btn_row.addStretch()
        btn_row.addWidget(self._make_btn("清空", "muted", self._clear_editor))
        btn_row.addWidget(self._make_btn("保存", "primary", self._save))
        ev.addLayout(btn_row)
        splitter.addWidget(editor)
        splitter.setSizes([420, 560])
        layout.addWidget(splitter, stretch=1)

        self._hint = QLabel("记录库为空时，AI 检索不到内容会如实说「没有相关条目」，不会编造。")
        self._hint.setProperty("class", "infoText")
        layout.addWidget(self._hint)
        wire_button_cursors(self)
        self._sync_action_row()

    def _make_btn(self, text: str, role: str, slot) -> QPushButton:
        btn = QPushButton(text)
        set_btn_role(btn, role)
        btn.clicked.connect(slot)
        return btn

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._rows:
            self.refresh()

    # ---- 数据 ----

    def refresh(self) -> None:
        try:
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            # 记下来给 apply_params 用：列不出来的时候不能说「没找到那一条」（铁律：列不出 ≠ 没有）
            self._db_why = str(exc)
            return
        self._db_why = ""
        try:
            keyword = self._search.text().strip()
            if keyword:
                rows = conn.execute(
                    "SELECT id, kind, title, body, action_json, updated_at FROM kb_entries"
                    " WHERE title LIKE ? OR body LIKE ? ORDER BY updated_at DESC, id DESC",
                    (f"%{keyword}%", f"%{keyword}%"),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, kind, title, body, action_json, updated_at FROM kb_entries"
                    " ORDER BY updated_at DESC, id DESC"
                ).fetchall()
        finally:
            conn.close()
        self._rows = [dict(r) for r in rows]
        self._table.setRowCount(len(self._rows))
        for i, r in enumerate(self._rows):
            values = (str(r["id"]), _KIND_ZH.get(r["kind"], r["kind"]), r["title"], r["updated_at"])
            for c, value in enumerate(values):
                self._table.setItem(i, c, QTableWidgetItem(str(value)))
        self._table.resizeColumnsToContents()
        self._hint.setText(
            f"共 {len(self._rows)} 条记录。" if self._rows
            else "记录库为空。写下常用做法与罕见情况，AI 对话就能检索到并照着回答。")

    def _on_select(self) -> None:
        model = self._table.selectionModel()
        rows = model.selectedRows() if model else []
        if not rows:
            return
        self._load_row(rows[0].row())

    def _load_row(self, i: int) -> None:
        """把第 i 行装进编辑区（点选与 apply_params 的 entry_id 共用这一份）。"""
        # 越界要挡住（2026-09-12 Win7 排查扫出来）：表格行数与行缓存分两步换，
        # 选中信号在中间那一刻触发就 IndexError；Qt 槽里抛异常 = 用户看到「点了没反应」。
        if not 0 <= i < len(self._rows):
            return
        r = self._rows[i]
        self._editing_id = int(r["id"])
        idx = self._kind.findData(r["kind"])
        if idx >= 0:
            self._kind.setCurrentIndex(idx)
        self._title.setText(r["title"])
        self._body.setPlainText(r["body"])
        # 回填页面绑定（action_json → 下拉与关键词）
        import json as _json

        try:
            action = _json.loads(r.get("action_json") or "{}")
        except ValueError:
            action = {}
        page_idx = self._action_page.findData(str(action.get("page") or ""))
        self._action_page.setCurrentIndex(max(0, page_idx))
        self._action_keyword.setText(
            str((action.get("params") or {}).get("keyword") or ""))
        self._sync_action_row()
        self._editing_hint.setText(f"正在编辑条目 {r['id']}")

    def _clear_editor(self) -> None:
        self._editing_id = None
        self._title.clear()
        self._body.clear()
        self._action_page.setCurrentIndex(0)
        self._action_keyword.clear()
        self._editing_hint.setText("新建条目")
        self._table.clearSelection()

    # ---- 别的页 / 首页 / Ctrl+K / AI 跳过来 ----

    def apply_params(self, params: dict) -> str:
        """按参数定位。返回中文人话（AI 跳过来时回灌给模型，首页写在卡片下面）。

        2026-09-24 对抗式复核 #5 / #24 / #36：这一页原先**没有** apply_params，带什么参数都只回
        一句「已打开」——
        - 首页「添加知识库」带的 `focus=new` 被丢掉，而编辑区可能还停在上一回点选的条目上
          （「正在编辑条目 1」）：人照着卡片名字写一条新的、点保存，走的是 UPDATE，
          **把条目 1 覆盖掉了**。所以 `new` 必须先清编辑区（`_editing_id` 归 None，保存才是 INSERT）；
        - Ctrl+K 的知识库结果带的 `keyword` / `entry_id` 也被丢掉，那一组只是个开页按钮。

        认得的几样：
        - `focus="new"`：清空编辑区、光标放进标题；可带 `kind` / `title` / `body` 预填；
        - `keyword`：填进检索框再列一遍；
        - `entry_id`：选中那一条并装进编辑区，找没找到都说；只给 id 不给关键词时先清掉检索框
          （框里留着上一回的字，那一条就可能被筛掉，说成「没找到」是假话）。
        其余交给基类（只说已打开）。
        """
        params = params or {}
        name = self.page_title or self.page_key
        focus = str(params.get("focus") or "").strip()
        if focus == "new":
            self._clear_editor()
            kind = str(params.get("kind") or "").strip()
            if kind:
                idx = self._kind.findData(kind)
                if idx >= 0:
                    self._kind.setCurrentIndex(idx)
            title = str(params.get("title") or "").strip()
            body = str(params.get("body") or "").strip()
            if title:
                self._title.setText(title)
            if body:
                self._body.setPlainText(body)
            self._title.setFocus()
            if title or body:
                return f"已打开「{name}」页，新建一条：标题与正文已经填好，看一眼再点「保存」。"
            return f"已打开「{name}」页，编辑区已清空，可以新建一条：写好标题和正文点「保存」。"

        keyword = str(params.get("keyword") or "").strip()
        entry_id = _as_int(params.get("entry_id"))
        if not keyword and entry_id is None:
            return super().apply_params(params)
        self._search.setText(keyword)
        self.refresh()
        if self._db_why:
            # 列不出来 ≠ 没有：库没打开时不许说「没找到那一条」（铁律）
            return f"已打开「{name}」页，但列不出条目：打不开数据库——{self._db_why}"
        said: list[str] = []
        if keyword:
            said.append(f"已按「{keyword}」检索，列出 {len(self._rows)} 条" if self._rows
                        else f"没有标题或正文含「{keyword}」的条目")
        if entry_id is not None:
            i = next((k for k, r in enumerate(self._rows)
                      if _as_int(r.get("id")) == entry_id), -1)
            if i < 0:
                said.append(f"列出来的条目里没有编号 {entry_id} 的那一条（可能已经删了或改过）")
            else:
                self._select_row(i)
                if self._editing_id != entry_id:
                    self._load_row(i)
                said.append(f"已选中条目 {entry_id}「{self._rows[i].get('title') or '未提供'}」，"
                            "内容在右边的编辑区")
        return f"已打开「{name}」页，" + "，".join(said) + "。"

    def _select_row(self, i: int) -> None:
        """只选这一行（不受键盘修饰键影响——`selectRow` 在 Shift 按着时会变成扩选）。"""
        from PySide6.QtCore import QItemSelectionModel

        index = self._table.model().index(i, 0)
        flags = (QItemSelectionModel.SelectionFlag.ClearAndSelect
                 | QItemSelectionModel.SelectionFlag.Rows)
        self._table.selectionModel().setCurrentIndex(index, flags)
        self._table.scrollTo(index)

    def _save(self) -> None:
        title = self._title.text().strip()
        body = self._body.toPlainText().strip()
        if not title or not body:
            self._hint.setText("标题与正文都要填。")
            return
        kind = self._kind.currentData()
        from bll.store import db

        action_json = self._collect_action_json(kind)
        try:
            conn = db.connect()
        except OSError as exc:
            # 没登录时这里原先直接在「保存」的槽里抛，表现是「点了没反应」（2026-09-15）
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            if self._editing_id is None:
                conn.execute(
                    "INSERT INTO kb_entries(kind, title, body, action_json)"
                    " VALUES(?,?,?,?)",
                    (kind, title, body, action_json))
            else:
                conn.execute(
                    "UPDATE kb_entries SET kind=?, title=?, body=?, action_json=?,"
                    " updated_at=datetime('now', '+8 hours') WHERE id=?",
                    (kind, title, body, action_json, self._editing_id))
            conn.commit()
        finally:
            conn.close()
        self._clear_editor()
        self.refresh()

    def _collect_action_json(self, kind: str) -> str:
        """编辑区的页面绑定 → action_json。罕见情况（note）恒空——绑定没有意义。"""
        if kind != "action":
            return ""
        page = str(self._action_page.currentData() or "")
        if not page:
            return ""
        params: dict = {}
        keyword = self._action_keyword.text().strip()
        if keyword:
            params["keyword"] = keyword
        import json as _json

        return _json.dumps({"page": page, "params": params}, ensure_ascii=False)

    def _sync_action_row(self) -> None:
        """罕见情况不需要页面绑定，把那一行藏起来免得误会。"""
        is_action = self._kind.currentData() == "action"
        for w in (self._action_label, self._action_page, self._action_keyword):
            w.setVisible(is_action)

    def _menu_delete(self, rows: list[dict]) -> str:
        """右键删除（确认框由菜单负责弹，这里只管落库）。"""
        from bll.store import db

        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        if not ids:
            return "选中的行没有带出主键，删不了。"
        try:
            conn = db.connect()
        except OSError as exc:
            return f"打不开数据库：{exc}"
        try:
            conn.executemany("DELETE FROM kb_entries WHERE id=?", [(i,) for i in ids])
            conn.commit()
        finally:
            conn.close()
        self._clear_editor()
        self.refresh()
        return f"已删除 {len(ids)} 条记录。"

    def _delete_selected(self) -> None:
        model = self._table.selectionModel()
        rows = model.selectedRows() if model else []
        ids = [self._rows[ix.row()]["id"] for ix in rows]
        if not ids:
            return
        box = QMessageBox(self)
        box.setWindowTitle("确认删除")
        box.setText(f"删除选中的 {len(ids)} 条记录？删除后不可恢复。")
        box.setStandardButtons(QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok)
        box.button(QMessageBox.StandardButton.Ok).setText("删除")
        box.button(QMessageBox.StandardButton.Cancel).setText("取消")
        apply_message_box_style(box)
        if box.exec() != QMessageBox.StandardButton.Ok:
            return
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            conn.executemany("DELETE FROM kb_entries WHERE id=?", [(i,) for i in ids])
            conn.commit()
        finally:
            conn.close()
        self._clear_editor()
        self.refresh()

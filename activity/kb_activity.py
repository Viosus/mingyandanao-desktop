"""记录库页：常用功能与罕见情况的知识条目维护。

定位（用户需求 4 的落地形态）：用户想"用 AI 添加小功能"，插件机制维护成本高且与
"规则>AI、人在环"铁律冲突，故 MVP 退化为记录库——
- kind=note「罕见情况」：遇到过的特殊单据/处理办法，AI 对话可检索（kb_search）；
- kind=action「常用功能」：把一段常做的操作记下来（含步骤/参数），下次让 AI 照做。
AI 也能通过 kb_add 工具往这里写，但那条路径要过确认卡片；本页是人直接操作（人已在环）。

2026-09-24 明言大脑电脑版改版「并页」：侧栏上只剩一项「知识库」，本页是它的第一段「记录库」，
顶上换成与词典页共用的页头（`activity/knowledge_header.py`：知识库 + 四段页签）。
点另外三段 = 跳到词典页那个页签（`go("dict", {"focus": ...})`），页面 key、动作名、
AI 契约一个都没改；`page_title` 跟着侧栏叫「知识库」。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtCore import Qt, QTimer

from activity._base import PageActivity
from activity.knowledge_header import KnowledgeHeader
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.line_icons import IconButton
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import bare_placeholder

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
    #: 2026-09-24 改版：侧栏上叫「知识库」，本页是它的第一段「记录库」（段名在页头上）
    page_title = "知识库"

    #: 测试时置 False：删除不弹确认框、直接放行（同资源页的 `_confirm_dialogs`）
    _confirm_dialogs = True
    #: 测试时置 False：确认框只建不 exec、按「取消」算——离屏跑模态会卡住，而没人点确认就不该删
    _exec_dialogs = True

    def _build(self) -> None:
        self._rows: list[dict] = []
        self._editing_id: int | None = None
        #: 上一次 refresh 为什么没列出来（空串 = 列出来了）
        self._db_why = ""
        #: showEvent 刚列过、紧跟着的 on_enter 不再列（2026-10-04 W10，见 showEvent）
        self._entry_refreshed = False
        #: 最近一次删除确认框（离屏用例看它说了什么）
        self._last_confirm = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        # 页头单独占一行、检索那一排挪到它下面（2026-09-24）：「知识库」+ 四段页签 + 240 宽的
        # 检索框 + 两颗键挤在一行要七百多像素，而工作区的下限是 600（`main_window._WORK_MIN_W`），
        # 一开右半边的明言AI 页面就被顶宽、互相压住（格式页 2026-09-16 那次就是这么坏的）。
        self._header = KnowledgeHeader("kb", self._on_pick_segment)
        layout.addWidget(self._header)

        head = QHBoxLayout()
        self._search = QLineEdit()
        # 占位与图标键的悬停只写名字（2026-09-28 铁律 12：界面上不写提示）
        bare_placeholder(self._search, "搜索")
        self._search.setFixedWidth(240)
        self._search.returnPressed.connect(self.refresh)
        head.addWidget(self._search)
        # 2026-09-26 起是放大镜图标键，读屏名仍是「检索」
        btn_search = IconButton("search", label="检索")
        btn_search.clicked.connect(self.refresh)
        head.addWidget(btn_search)
        head.addStretch()
        # 确认选中（2026-09-29 维护权限）：没有「维护知识库」的人新增的是待确认的提议，要有人确认才生效
        self._confirm_btn = self._make_btn("确认选中", "primary", self._confirm_selected)
        head.addWidget(self._confirm_btn)
        self._delete_btn = self._make_btn("删除选中", "fail", self._delete_selected)
        head.addWidget(self._delete_btn)
        layout.addLayout(head)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(("编号", "类型", "标题", "更新时间", "状态"))
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.itemSelectionChanged.connect(self._on_select)
        mark_table(self._table)
        # 右键菜单（用户反馈第 7 条）。记录库条目是人自己写的，不属于任何文件，
        # 「打开所属文件」会置灰。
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
        bare_placeholder(self._title, "标题")
        row.addWidget(self._title, stretch=1)
        ev.addLayout(row)
        self._body = QPlainTextEdit()
        bare_placeholder(self._body, "正文")
        ev.addWidget(self._body, stretch=1)

        # 常用功能的页面绑定（用户反馈第 8 条）。action_json 这一列建了两个版本
        # **从来没有任何写入方**——右栏与索引栏的「常用功能」因此永远是纯文本。
        # 绑定 = 选一个页面 + 可选关键词，点这条常用功能就带参数跳过去。
        action_row = QHBoxLayout()
        # 字段名只写名字（原先叫「点击后打开」，是在说用法；2026-09-28 铁律 12 改叫「绑定页面」）
        self._action_label = QLabel("绑定页面")
        action_row.addWidget(self._action_label)
        self._action_page = QComboBox()
        self._action_page.addItem("不绑定页面", "")
        from activity.ui_actions import KNOWN_PAGES, PAGE_TITLES

        for key in KNOWN_PAGES:
            if key == "chat":
                continue          # 明言AI 随时能在右边打开，绑它没有意义
            # 直接用页面名，不再拼「页」字：2026-09-24 加了「首页」，拼出来就是「首页页」
            self._action_page.addItem(PAGE_TITLES[key], key)
        action_row.addWidget(self._action_page)
        self._action_keyword = QLineEdit()
        bare_placeholder(self._action_keyword, "定位关键词")
        action_row.addWidget(self._action_keyword, stretch=1)
        ev.addLayout(action_row)
        btn_row = QHBoxLayout()
        self._editing_hint = QLabel("新建条目")
        self._editing_hint.setObjectName("kbEditing")        # 编辑区现在是哪一条（状态）
        self._editing_hint.setProperty("class", "infoText")
        btn_row.addWidget(self._editing_hint)
        btn_row.addStretch()
        btn_row.addWidget(self._make_btn("清空", "muted", self._clear_editor))
        btn_row.addWidget(self._make_btn("保存", "primary", self._save))
        ev.addLayout(btn_row)
        splitter.addWidget(editor)
        splitter.setSizes([420, 560])
        layout.addWidget(splitter, stretch=1)

        # 开页空着，只写动作的结果（2026-09-25 用户拍板：常驻的备注全砍）。
        # 「记录库为空」那句是 `refresh()` 查完库之后写的结果，不是这里的静态说明。
        self._hint = QLabel("")
        self._hint.setObjectName("kbHint")
        self._hint.setProperty("class", "infoText")
        layout.addWidget(self._hint)
        wire_button_cursors(self)
        self._sync_action_row()

    def _make_btn(self, text: str, role: str, slot) -> QPushButton:
        btn = QPushButton(text)
        set_btn_role(btn, role)
        btn.clicked.connect(slot)
        return btn

    def _on_pick_segment(self, key: str) -> None:
        """页头上点了哪一段。「记录库」就是本页，什么都不做；另外三段在词典页，跳过去。

        高亮先放回「记录库」再跳：这一页摆的永远是记录库，而跳过去之后本页未必就从人眼前
        消失了（它可能开在单独的窗口里，词典页出现在主窗口），页头不能亮着一段本页没有的内容。
        """
        if key == "kb":
            return
        self._header.set_current("kb")
        self.go("dict", {"focus": key})

    def showEvent(self, event) -> None:  # noqa: N802
        """没进过门就露出来的那几条路（分屏副格、从单独窗口拖回来）也要有东西看，所以空着就列一遍。

        2026-10-04 W10：切栈时 showEvent 先于 on_enter 触发，第一次进来原先连库两次、同一条查询跑两遍
        （库空着时每次进来都是两次）。这里列过就记一笔「这一趟进门已经刷过」，紧跟着的 on_enter 认它、
        不再刷；事件循环转过一圈就作废——没有 on_enter 跟上来时，下一次进门照常刷新。"""
        super().showEvent(event)
        if not self._rows:
            self.refresh()
            self._entry_refreshed = True
            QTimer.singleShot(0, self._forget_entry_refresh)

    def _forget_entry_refresh(self) -> None:
        self._entry_refreshed = False

    def on_enter(self, params: dict | None = None) -> str:
        """进页：刷新一次再按参数定位（返回值仍是 apply_params 那一句）。

        showEvent 刚列过（`_entry_refreshed`）就不再列；带检索词 / 条目编号的参数由 apply_params 自己
        按新的检索词重列，这里也不先列一遍。"""
        fresh = bool(getattr(self, "_entry_refreshed", False))
        self._entry_refreshed = False
        p = params or {}
        relists = (str(p.get("focus") or "").strip() != "new"
                   and (bool(str(p.get("keyword") or "").strip()) or _as_int(p.get("entry_id")) is not None))
        if not fresh and not relists:
            self.refresh()
        return self.apply_params(params) if params else ""

    # ---- 数据 ----

    def _sync_caps(self) -> None:
        """按维护权限开关按钮（2026-09-29，判据在 `bll/auth/caps.py`）：删要「维护知识库」、确认要「审核确认」。
        「保存」不置灰——新增人人可（没有维护权限时存成待确认的提议），改那一条由 bll 那道闸拦。"""
        try:
            from bll.auth import caps

            kb, review = caps.has(caps.KB_EDIT), caps.has(caps.KB_REVIEW)
        except Exception:  # noqa: BLE001 - 判不出来就当没有（往紧的方向错）
            kb = review = False
        self._delete_btn.setEnabled(kb)
        self._confirm_btn.setEnabled(review)

    def _confirm_selected(self) -> None:
        model = self._table.selectionModel()
        rows = model.selectedRows() if model else []
        ids = [self._rows[ix.row()]["id"] for ix in rows if 0 <= ix.row() < len(self._rows)]
        if not ids:
            return
        from bll.store import db, kb_entries

        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            said = kb_entries.confirm(conn, ids)
        finally:
            conn.close()
        self.refresh()
        self._hint.setText(said)

    def refresh(self) -> None:
        self._sync_caps()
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
                    "SELECT id, kind, title, body, action_json, updated_at, status FROM kb_entries"
                    " WHERE title LIKE ? OR body LIKE ? ORDER BY updated_at DESC, id DESC",
                    (f"%{keyword}%", f"%{keyword}%"),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, kind, title, body, action_json, updated_at, status FROM kb_entries"
                    " ORDER BY updated_at DESC, id DESC"
                ).fetchall()
        finally:
            conn.close()
        from bll.store.kb_entries import STATUS_ZH as _KB_STATUS

        self._rows = [dict(r) for r in rows]
        self._table.setRowCount(len(self._rows))
        for i, r in enumerate(self._rows):
            values = (str(r["id"]), _KIND_ZH.get(r["kind"], r["kind"]), r["title"], r["updated_at"],
                      _KB_STATUS.get(str(r.get("status") or "active"), "生效"))
            for c, value in enumerate(values):
                self._table.setItem(i, c, QTableWidgetItem(str(value)))
        self._table.resizeColumnsToContents()
        # 空着只说事实，不接「写下什么」这类引导（2026-09-28 铁律 12）。带着关键词时说的是检索的结果：
        # 没检索到不等于记录库是空的（2026-09-28 复核），检索到的条数也不是全库的条数
        n = len(self._rows)
        if keyword:
            self._hint.setText(f"标题或正文含「{keyword}」的记录共 {n} 条。" if n
                               else f"没有标题或正文含「{keyword}」的记录。")
        else:
            self._hint.setText(f"共 {n} 条记录。" if n else "记录库为空。")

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
        """按参数定位。返回中文人话（AI 跳过来时回灌给模型；首页 2026-09-28 起不再把它写在卡片下面）。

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
            # 只说结果、不接「再点保存」这类下一步（2026-09-28 铁律 12；这句回给模型，模型会转述）
            if title or body:
                return f"已打开「{name}」页，新建一条：标题与正文已经填好。"
            return f"已打开「{name}」页，编辑区已清空。"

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
                said.append(f"已选中条目 {entry_id}「{self._rows[i].get('title') or '未提供'}」")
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
        # 写入口收在 bll/store/kb_entries（2026-09-29 维护权限）：没有「维护知识库」时新增存成待确认、改不了
        from bll.store import kb_entries

        try:
            if self._editing_id is None:
                new_id, said = kb_entries.add(conn, kind, title, body, action_json)
                ok = new_id is not None
            else:
                ok, said = kb_entries.update(conn, self._editing_id, kind, title, body, action_json)
        finally:
            conn.close()
        if not ok:
            self._hint.setText(said)
            return
        self._clear_editor()
        self.refresh()
        self._hint.setText(said)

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
        from bll.store import kb_entries

        try:
            said = kb_entries.delete(conn, ids)
        finally:
            conn.close()
        self._clear_editor()
        self.refresh()
        return said

    def _confirm_delete(self, body: str) -> bool:
        """删之前问一句。QDialog 不是 QMessageBox（2026-09-24）：后者在 PySide2 + offscreen 上
        必段错误，Win7 弹窗关里这扇确认框一直验不到（`ui/widgets/confirm_dialog.py` 文件头）。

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
        model = self._table.selectionModel()
        rows = model.selectedRows() if model else []
        ids = [self._rows[ix.row()]["id"] for ix in rows]
        if not ids:
            return
        if not self._confirm_delete(f"删除选中的 {len(ids)} 条记录？删除后不可恢复。"):
            return
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        from bll.store import kb_entries

        try:
            said = kb_entries.delete(conn, ids)
        finally:
            conn.close()
        self._clear_editor()
        self.refresh()
        self._hint.setText(said)

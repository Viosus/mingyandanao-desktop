"""侧栏「权限管理」页（2026-11-01）：本厂管理员一页管每个人的全部权限，外加每个订单文件夹和谁相关。

由来
----
用户 2026-11-01：「给工厂的管理员做一个权限管理系统，管理所有业务人员和营运人员的访问权限：每一个人能看到和多少人
相关的云文件夹。管理系统需要在侧边栏上作为单独一个功能出现。」又「能否看到公司知识库和 ai 规则也是需要做权限管理的。
这个权限管理需要手机版和电脑版共用。」拍板：文件夹和谁相关 = 自动认（更改记录里谁建的、谁往里放过文件）+ 管理员补；
认不出和谁相关的，有范围的人看不见；全部权限一页管；知识库与规则「只管看」。

两段（页头一排分段，`SegmentedTabs`）
------------------------------------
- **人员**：本公司每个人一行——账号、姓名、等级、能看到的文件夹（全部 / 只看自己的 / 自己 + 某某…）、看公司知识库、
  看 AI 规则、只看收集完全、维护知识库、维护 AI 规则、审核确认。勾选框直接勾；「能看到的文件夹」那一格双击或点
  「改能看到的文件夹…」开挑人的小窗（`ui/widgets/people_picker_dialog.py`）。「保存」只发改过的那几个人
  （`bll/auth/access_admin.changes` / `save_many`，一个人没存成不拦其余的人、逐个说）。管理员那几行恒全有、恒全部，不给改。
  数据在明之言的账号服务里（`D:\\GlassApp\\server\\access.py`），随登录令牌下发——**被改的人重启程序或点「刷新配置」才生效**，
  电脑版、网页版、手机版同一份。
- **文件夹**：每个订单文件夹和谁相关——「相关的人」是更改记录里认出来的（`bll/store/folder_people.py`），「指定的人」是
  管理员补的（存在公司库 `form_drafts`，零 DDL）。筛「认不出和谁相关的」，多选几个、「指定相关的人…」一次改完。

只给用公司账号登录的管理员：侧栏上那一项只对他们摆（`MainWindow._sync_admin_items`）；别人进来（AI、旧调用）照实说一句。
建页不联网、不连库：进门那一刻才在后台取（账号服务走 `BrainTask`，公司库走 `upload_tasks.run_task`），测试缝同设置页
（`upload_tasks.SYNC`）。字只有名字、数据与结果（铁律 12）；纯文字（铁律 5）。
"""

from __future__ import annotations

import logging
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from bll.widgets.theme import T
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.line_icons import IconButton
from ui.widgets.segmented_tabs import SegmentedTabs

_log = logging.getLogger(__name__)

SEGMENTS = (("people", "人员"), ("folders", "文件夹"))
FOLDER_FILTERS = (("all", "全部文件夹"), ("unknown", "认不出和谁相关的"))
NOT_ADMIN = "这个账号不是本厂管理员。"
SCOPE_COL = 3                 # 「能看到的文件夹」那一列
TOGGLE_COL0 = 4               # 三个「看 / 只看」开关从这一列起，后面接三项维护权限
_QUIT_SAID = "{label}，还没做完。"


def is_admin() -> bool:
    """用公司账号登录的管理员（单机模式没有公司账号服务可分配，不算）。"""
    try:
        from bll.auth.service import current_identity

        ident = current_identity()
        return ident.via == "cloud" and ident.authenticated and str(ident.membership) == "admin"
    except Exception:  # noqa: BLE001 - 判不出来就不摆
        return False


class AccessActivity(PageActivity):
    page_key = "access"
    page_title = "权限管理"

    #: 测试里置 False：挑人的小窗只建不 exec（`_last_dialog` 留着给用例填）
    _exec_dialogs = True

    def _build(self) -> None:
        from bll.auth import access_admin

        self._jobs: dict = {}
        self._members: list = []          # 手上正在改的那一份（access_admin.Member）
        self._loaded: list = []           # 读回来那一刻的样子（比出改过的那几个人）
        self._seen: list[str] = []        # 公司库里出现过的人
        self._people: list = []           # 能选的人（access_admin.Person）
        self._folders: list[dict] = []    # 文件夹那一段的每一行
        self._last_dialog = None
        self._filling = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(T.px(24), T.px(20), T.px(24), T.px(20))
        layout.setSpacing(T.px(10))

        head = QHBoxLayout()
        head.setSpacing(T.px(12))
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        self._tabs = SegmentedTabs(list(SEGMENTS))
        self._tabs.set_current("people")
        self._tabs.picked.connect(self._on_segment)
        head.addWidget(self._tabs)
        head.addStretch(1)
        self._refresh_btn = IconButton("refresh", label="刷新")
        self._refresh_btn.clicked.connect(self.refresh)
        head.addWidget(self._refresh_btn)
        layout.addLayout(head)

        self._state = QLabel("")
        self._state.setObjectName("accessState")             # 这个账号不是管理员 / 读不出来：一句事实
        self._state.setProperty("class", "infoText")
        self._state.setWordWrap(True)
        layout.addWidget(self._state)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_people(access_admin))
        self._stack.addWidget(self._build_folders(access_admin))
        layout.addWidget(self._stack, 1)
        wire_button_cursors(self)
        self._sync_buttons()

    # ---------------------------------------------------------------- 人员

    def _build_people(self, access_admin) -> QWidget:
        panel = QWidget()
        col = QVBoxLayout(panel)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(8))
        headers = access_admin.member_columns()
        self._people_table = QTableWidget(0, len(headers))
        self._people_table.setObjectName("accessPeopleTable")
        self._people_table.setHorizontalHeaderLabels(list(headers))
        self._people_table.verticalHeader().setVisible(False)
        self._people_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._people_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._people_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._people_table.horizontalHeader().setStretchLastSection(True)
        self._people_table.itemChanged.connect(self._on_people_item)
        self._people_table.cellDoubleClicked.connect(self._on_people_double)
        self._people_table.itemSelectionChanged.connect(self._sync_buttons)
        mark_table(self._people_table)
        from ui.widgets.table_menu import install_row_menu

        self._people_menu = install_row_menu(
            self._people_table, kind="account", label="账号",
            row_getter=lambda i: self._member_row(i),
            on_result=lambda t: self._people_hint.setText(t))
        self._people_menu.ask_ai.connect(self.ask_ai)
        col.addWidget(self._people_table, 1)

        row = QHBoxLayout()
        self._scope_btn = QPushButton("改能看到的文件夹…")
        set_btn_role(self._scope_btn, "ghost")
        self._scope_btn.clicked.connect(self.edit_scope)
        self._save_btn = QPushButton("保存")
        set_btn_role(self._save_btn, "primary")
        self._save_btn.clicked.connect(self.save_people)
        row.addWidget(self._scope_btn)
        row.addStretch(1)
        row.addWidget(self._save_btn)
        col.addLayout(row)
        self._people_hint = QLabel("")
        self._people_hint.setObjectName("accessPeopleHint")   # 读回来几个人 / 存了几个人 / 没存成的原因
        self._people_hint.setProperty("class", "infoText")
        self._people_hint.setWordWrap(True)
        col.addWidget(self._people_hint)
        return panel

    def _member_row(self, i: int) -> dict | None:
        if not (0 <= i < len(self._members)):
            return None
        m = self._members[i]
        return {"username": m.username, "name": m.name, "membership": m.membership_label}

    # ---------------------------------------------------------------- 文件夹

    def _build_folders(self, access_admin) -> QWidget:
        panel = QWidget()
        col = QVBoxLayout(panel)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(8))
        bar = QHBoxLayout()
        self._folder_filter = QComboBox()
        self._folder_filter.setObjectName("accessFolderFilter")
        for key, zh in FOLDER_FILTERS:
            self._folder_filter.addItem(zh, key)
        self._folder_filter.currentIndexChanged.connect(lambda _i: self._fill_folders())
        bar.addWidget(self._folder_filter)
        bar.addStretch(1)
        self._assign_btn = QPushButton("指定相关的人…")
        set_btn_role(self._assign_btn, "ghost")
        self._assign_btn.clicked.connect(self.assign_people)
        bar.addWidget(self._assign_btn)
        col.addLayout(bar)
        headers = access_admin.folder_columns()
        self._folder_table = QTableWidget(0, len(headers))
        self._folder_table.setObjectName("accessFolderTable")
        self._folder_table.setHorizontalHeaderLabels(list(headers))
        self._folder_table.verticalHeader().setVisible(False)
        self._folder_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._folder_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._folder_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._folder_table.horizontalHeader().setStretchLastSection(True)
        self._folder_table.itemSelectionChanged.connect(self._sync_buttons)
        self._folder_table.cellDoubleClicked.connect(lambda _r, _c: self.assign_people())
        mark_table(self._folder_table)
        from ui.widgets.table_menu import install_row_menu

        self._folder_menu = install_row_menu(
            self._folder_table, kind="order", label="订单号",
            row_getter=lambda i: self._shown_folder(i),
            on_result=lambda t: self._folder_hint.setText(t))
        self._folder_menu.ask_ai.connect(self.ask_ai)
        col.addWidget(self._folder_table, 1)
        self._folder_hint = QLabel("")
        self._folder_hint.setObjectName("accessFolderHint")   # 几个文件夹 / 改了几个 / 没改成的原因
        self._folder_hint.setProperty("class", "infoText")
        self._folder_hint.setWordWrap(True)
        col.addWidget(self._folder_hint)
        return panel

    # ---------------------------------------------------------------- 进门 / 刷新

    def on_enter(self, params: dict | None = None) -> str:
        self.refresh()
        return self.apply_params(params or {}) if params else ""

    def apply_params(self, params: dict) -> str:
        seg = str(params.get("focus") or "").strip()
        if seg in dict(SEGMENTS):
            self._on_segment(seg)
        return ""

    def on_identity_changed(self) -> None:
        """换了账号：上一个人那份名单不许留在页上。"""
        self._members, self._loaded, self._people, self._folders = [], [], [], []
        self._fill_people()
        self._fill_folders()
        self._state.setText("" if is_admin() else NOT_ADMIN)

    def refresh(self) -> None:
        if not is_admin():
            self.on_identity_changed()
            return
        self._state.setText("")
        self._load_members()
        self._load_folders()

    def _on_segment(self, key: str) -> None:
        keys = [k for k, _zh in SEGMENTS]
        if key not in keys:
            return
        self._tabs.set_current(key)
        self._stack.setCurrentIndex(keys.index(key))
        self._sync_buttons()

    # ---------------------------------------------------------------- 后台活

    def _run_net(self, key: str, job, *, label: str, writes: bool, on_done) -> bool:
        """要走网络（账号服务）的那一段放后台，跑完在界面线程上调 `on_done(结果, 出错了没有)`。
        同设置页 `_run_job`：BrainTask、退出时等它、`upload_tasks.SYNC` 时当场跑完。同一个 key 在跑时不再起第二件。"""
        if key in self._jobs:
            return False
        from activity import brain_tasks, upload_tasks

        if brain_tasks.quitting():
            return False
        self._jobs[key] = None
        self._sync_buttons()

        def finish(result, failed: bool) -> None:
            self._jobs.pop(key, None)
            try:
                self._sync_buttons()
                if not brain_tasks.quitting():
                    on_done(result, failed)
            except RuntimeError:
                pass

        if upload_tasks.SYNC:
            try:
                result, failed = job(), False
            except Exception as exc:  # noqa: BLE001 - 堆栈只进日志，界面给人话
                print(f"[access] 「{label}」出错：{exc!r}", file=sys.stderr, flush=True)
                result, failed = None, True
            finish(result, failed)
            return True
        task = brain_tasks.BrainTask(
            lambda _client, _cancel, _progress: job(), client_factory=lambda: None,
            label=label, writes=writes, quit_note=_QUIT_SAID.format(label=label) if writes else "")
        task.done.connect(lambda result, err: finish(result, err is not None))
        self._jobs[key] = task
        task.start()
        return True

    def _run_db(self, key: str, job, *, label: str, on_done) -> bool:
        """要连公司库的那一段放后台（`upload_tasks.run_task`）：`job(conn)` 回结果，`on_done(结果, 那一句)`。"""
        if key in self._jobs:
            return False
        from activity import upload_tasks

        self._jobs[key] = None
        self._sync_buttons()

        def done(payload, said, _flag) -> None:
            self._jobs.pop(key, None)
            try:
                self._sync_buttons()
                on_done(payload, said)
            except RuntimeError:
                pass

        task = upload_tasks.run_task(self, lambda conn, _report: job(conn), label=label, on_done=done,
                                     transfer=False, ask_on_quit=False)
        if key in self._jobs:
            self._jobs[key] = task
        return True

    def stop_workers(self) -> None:
        """关窗时（壳层收尾）：等后台那几件停。BrainTask 由 `brain_tasks.wait_all` 统一等，这里只等库的那一件。"""
        for task in list(self._jobs.values()):
            if task is not None and hasattr(task, "wait"):
                try:
                    task.wait()
                except RuntimeError:
                    pass

    # ---------------------------------------------------------------- 人员：读

    def _load_members(self) -> str:
        from bll.auth import access_admin

        self._people_hint.setText("正在读取…")
        if not self._run_net("members", access_admin.list_members, label="正在列出本公司的人", writes=False,
                             on_done=self._on_members):
            self._people_hint.setText("上一次还没做完。")
        return self._people_hint.text()

    def _on_members(self, result, failed: bool, said: str = "") -> None:
        from bll.auth import access_admin

        if failed or not isinstance(result, tuple):
            self._people_hint.setText(said or "读取时出了内部错误。")
            return
        members, why = result
        if members is None:
            self._people_hint.setText(said or why)
            return
        self._members = members
        self._loaded = [_copy(m) for m in members]
        self._rebuild_people()
        self._fill_people()
        self._fill_folders()
        if not members:
            self._people_hint.setText(said or access_admin.NO_MEMBERS)
            return
        self._people_hint.setText(said or access_admin.members_note(len(members), len(self._people)))

    def _rebuild_people(self) -> None:
        from bll.auth import access_admin

        self._people = access_admin.roster(self._members, self._seen)

    def _fill_people(self) -> None:
        from bll.auth import access_admin
        from bll.auth.caps import CAPS

        t = self._people_table
        self._filling = True
        try:
            t.setRowCount(len(self._members))
            for i, m in enumerate(self._members):
                for c, value in enumerate((m.username, m.name, m.membership_label,
                                           access_admin.scope_text(m, self._people, self._members))):
                    t.setItem(i, c, QTableWidgetItem(value))
                switches = [access_admin.view_on(m, k) for k, _zh in access_admin.VIEW_COLUMNS]
                if m.fixed:
                    switches = [True, True, False]           # 管理员：恒看得见、恒不受「只看收集完全」管
                switches += [(c in m.caps) or m.fixed for c in CAPS]
                for j, on in enumerate(switches):
                    item = QTableWidgetItem("")
                    flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                    if not m.fixed:
                        flags |= Qt.ItemFlag.ItemIsUserCheckable
                    item.setFlags(flags)
                    item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
                    t.setItem(i, TOGGLE_COL0 + j, item)
            t.resizeColumnsToContents()
        finally:
            self._filling = False
        self._sync_buttons()

    # ---------------------------------------------------------------- 人员：改

    def _on_people_item(self, item: QTableWidgetItem) -> None:
        """勾选框改了：只改手上那一份（存的时候再发）。"""
        if self._filling or item.column() < TOGGLE_COL0:
            return
        i = item.row()
        if not (0 <= i < len(self._members)) or self._members[i].fixed:
            return
        from bll.auth import access_admin
        from bll.auth.caps import CAPS

        m = self._members[i]
        on = item.checkState() == Qt.CheckState.Checked
        j = item.column() - TOGGLE_COL0
        views = [k for k, _zh in access_admin.VIEW_COLUMNS]
        if j < len(views):
            access_admin.set_view(m, views[j], on)
        else:
            cap = CAPS[j - len(views)]
            m.caps = tuple(c for c in CAPS if (c in m.caps and c != cap) or (c == cap and on))
        self._sync_buttons()

    def _on_people_double(self, row: int, column: int) -> None:
        if column == SCOPE_COL:
            self._people_table.selectRow(row)
            self.edit_scope()

    def edit_scope(self) -> str:
        """「改能看到的文件夹…」：给选中那个人挑「全部 / 只看和这些人相关的」。返回结果那一句。"""
        from ui.widgets.people_picker_dialog import PeoplePickerDialog

        i = self._people_table.currentRow()
        if not (0 <= i < len(self._members)):
            return ""
        m = self._members[i]
        if m.fixed:
            self._people_hint.setText("管理员恒看全部文件夹。")
            return self._people_hint.text()
        dlg = PeoplePickerDialog(self._people, set(m.scope or ()), title=f"{m.name or m.username}能看到的文件夹",
                                 scope_mode=True, all_on=m.scope is None, fixed_keys={m.key},
                                 parent=self.dialog_parent())
        self._last_dialog = dlg
        if self._exec_dialogs and dlg.exec() != dlg.DialogCode.Accepted:
            return ""
        return self.apply_scope_dialog(i, dlg)

    def apply_scope_dialog(self, i: int, dlg) -> str:
        """把挑人小窗里的选择记到第 i 个人手上那一份（还没存）。用例填完小窗直接调它。"""
        from bll.auth import access_admin

        if not (0 <= i < len(self._members)):
            return ""
        all_on, picked = dlg.values()
        m = self._members[i]
        m.scope = None if all_on else tuple(picked)
        item = self._people_table.item(i, SCOPE_COL)
        if item is not None:
            item.setText(access_admin.scope_text(m, self._people, self._members))
        self._sync_buttons()
        return item.text() if item is not None else ""

    def pending(self) -> list:
        from bll.auth import access_admin

        return access_admin.changes(self._loaded, self._members)

    def save_people(self) -> str:
        """「保存」：只发改过的那几个人；发完再取一遍名单。返回此刻那一行字（测试里当场跑完时就是结果）。"""
        from bll.auth import access_admin

        changed = self.pending()
        if not changed:
            self._people_hint.setText(access_admin.NO_CHANGE)
            return access_admin.NO_CHANGE
        self._people_hint.setText("正在保存…")

        def job():
            return access_admin.save_many(changed), access_admin.list_members()

        def done(result, failed: bool) -> None:
            if failed or not isinstance(result, tuple):
                self._people_hint.setText("保存时出了内部错误。")
                return
            said, listed = result
            self._on_members(listed, False, said=said)

        if not self._run_net("save", job, label="正在保存权限", writes=True, on_done=done):
            self._people_hint.setText("上一次还没做完。")
        return self._people_hint.text()

    def unsaved_reason(self) -> str:
        """退出时问一句用（同客户页）：手上有改过还没存的权限。"""
        n = len(self.pending())
        return f"权限管理里有 {n} 个人的权限改了还没保存" if n else ""

    # ---------------------------------------------------------------- 文件夹：读

    def _load_folders(self) -> None:
        from bll.store import folder_people

        def job(conn):
            rows = [dict(r) for r in conn.execute(
                "SELECT id, order_no, customer, project_name FROM orders ORDER BY updated_at DESC, id DESC")]
            people = folder_people.order_people(conn, [r["id"] for r in rows]) if rows else {}
            # 交回一个 dict：`upload_tasks` 把恰好三格的元组当成（结果, 那一句, 标志）拆开
            return {"rows": rows, "people": people, "seen": folder_people.seen_names(conn)}

        self._folder_hint.setText("正在读取…")
        if not self._run_db("folders", job, label="正在列出订单文件夹", on_done=self._on_folders):
            self._folder_hint.setText("上一次还没做完。")

    def _on_folders(self, payload, said: str) -> None:
        if not isinstance(payload, dict):
            self._folder_hint.setText(said or "读取时出了内部错误。")
            return
        rows, people, seen = payload["rows"], payload["people"], payload["seen"]
        for r in rows:
            auto, manual = people.get(int(r["id"]), ([], []))
            r["auto"], r["manual"] = list(auto), list(manual)
        self._folders = rows
        self._seen = list(seen)
        self._rebuild_people()
        self._fill_people()
        self._fill_folders()

    def _shown_folders(self) -> list[dict]:
        want = self._folder_filter.currentData() or "all"
        if want == "unknown":
            return [r for r in self._folders if not r.get("auto") and not r.get("manual")]
        return list(self._folders)

    def _shown_folder(self, i: int) -> dict | None:
        shown = self._shown_folders()
        return shown[i] if 0 <= i < len(shown) else None

    def _fill_folders(self) -> None:
        from bll.auth import access_admin
        from bll.store.order_ops import order_no_text

        shown = self._shown_folders()
        t = self._folder_table
        t.setRowCount(len(shown))
        for i, r in enumerate(shown):
            values = (order_no_text(r), str(r.get("customer") or ""), str(r.get("project_name") or ""),
                      "、".join(access_admin.labels(r.get("auto"), self._people, self._members)),
                      "、".join(access_admin.labels(r.get("manual"), self._people, self._members)))
            for c, value in enumerate(values):
                t.setItem(i, c, QTableWidgetItem(value))
        t.resizeColumnsToContents()
        unknown = sum(1 for r in self._folders if not r.get("auto") and not r.get("manual"))
        if self._folders:
            self._folder_hint.setText(access_admin.folders_note(len(self._folders), unknown))
        self._sync_buttons()

    def _selected_folders(self) -> list[dict]:
        rows = sorted({ix.row() for ix in self._folder_table.selectionModel().selectedRows()})
        shown = self._shown_folders()
        return [shown[i] for i in rows if 0 <= i < len(shown)]

    # ---------------------------------------------------------------- 文件夹：改

    def assign_people(self) -> str:
        """「指定相关的人…」：给选中的几个文件夹整份换掉「指定的人」（一个都不勾 = 清掉）。返回结果那一句。"""
        from ui.widgets.people_picker_dialog import PeoplePickerDialog

        picked = self._selected_folders()
        if not picked:
            return ""
        common = set(picked[0].get("manual") or ())
        for r in picked[1:]:
            common &= set(r.get("manual") or ())
        dlg = PeoplePickerDialog(self._people, common, title="相关的人", scope_mode=False,
                                 parent=self.dialog_parent())
        self._last_dialog = dlg
        if self._exec_dialogs and dlg.exec() != dlg.DialogCode.Accepted:
            return ""
        return self.apply_assign_dialog(picked, dlg)

    def apply_assign_dialog(self, folders: list[dict], dlg) -> str:
        """把小窗里勾的人写进这几个文件夹（后台连库）。用例填完小窗直接调它。返回此刻那一行字。"""
        from bll.auth import access_admin
        from bll.store import folder_people

        _all, keys = dlg.values()
        ids = [int(r["id"]) for r in folders]
        names = "、".join(access_admin.labels(keys, self._people, self._members))

        def job(conn):
            return folder_people.set_manual(conn, ids, keys, said_people=names)

        def done(payload, said: str) -> None:
            if isinstance(payload, int):
                self._load_folders_then(access_admin.assigned_said(payload))
            else:
                self._folder_hint.setText(said or "保存时出了内部错误。")

        self._folder_hint.setText("正在保存…")
        if not self._run_db("assign", job, label="正在指定相关的人", on_done=done):
            self._folder_hint.setText("上一次还没做完。")
        return self._folder_hint.text()

    def _load_folders_then(self, said: str) -> None:
        """改完再列一遍；列完那一行字换成刚才的结果。"""
        def after(payload, why: str) -> None:
            self._on_folders(payload, why)
            if isinstance(payload, dict):
                self._folder_hint.setText(said)

        from bll.store import folder_people

        def job(conn):
            rows = [dict(r) for r in conn.execute(
                "SELECT id, order_no, customer, project_name FROM orders ORDER BY updated_at DESC, id DESC")]
            people = folder_people.order_people(conn, [r["id"] for r in rows]) if rows else {}
            return {"rows": rows, "people": people, "seen": folder_people.seen_names(conn)}

        if not self._run_db("folders", job, label="正在列出订单文件夹", on_done=after):
            self._folder_hint.setText(said)

    # ---------------------------------------------------------------- 键的灰亮

    def _sync_buttons(self) -> None:
        admin = is_admin()
        busy = bool(self._jobs)
        i = self._people_table.currentRow() if hasattr(self, "_people_table") else -1
        selected = 0 <= i < len(self._members) and not self._members[i].fixed
        for btn, on in ((getattr(self, "_scope_btn", None), admin and selected),
                        (getattr(self, "_save_btn", None), admin and not busy and bool(self._members)),
                        (getattr(self, "_assign_btn", None),
                         admin and "assign" not in self._jobs and bool(self._folders)
                         and bool(self._folder_table.selectionModel().selectedRows())),
                        (getattr(self, "_refresh_btn", None), admin)):
            if btn is not None:
                btn.setEnabled(bool(on))


def _copy(m):
    from dataclasses import replace

    return replace(m)

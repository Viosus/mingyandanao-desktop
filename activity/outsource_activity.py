"""侧栏「外协管理」页（2026-11-02 外协）：有「外发给外协」权限的人把某个订单文件夹里勾中的几份文件发给勾中的几个外协人员，或收回。

由来
----
用户 2026-11-02：「制作一个外协管理界面，让用户可以把指定的云文件夹里的指定文件变得"外协人员可见"。由于每个厂都有不同数量的
外协人员，需要能选择哪个或者哪几个外协人员可见。在外协人员的界面里，他只能在资源界面看到被允许看到的文件夹和文件，也只能
使用这一个功能。」谁是外协人员、谁能外发归明之言的账号服务（`bll/auth/limits.SHARED_ONLY` / `bll/auth/caps.SHARE_OUT`）；
**哪份文件发给了谁**的判据与写法只在 `bll/store/file_shares.py`，这一页只摆、只调它。

两张表
------
- 左边：订单文件夹（`customer_overview.list_orders`，照这个人的限制列）+ 发出去的文件份数（`file_shares.shared_counts`）；
  上面一个「搜索」框按订单号 / 客户 / 项目名称筛**已经读回来的行**，不再查库；单选，选中一行右边就读这一单的文件。
- 右边：这一单的文件（`order_file_rows(include_outputs=True)`，与 `set_shares` 认「在这一单名下」是同一份判据）+ 单据类型 +
  登记时间 + 外协可见（账号翻成姓名，`outsource_admin.labels_of`）；多选。下面一颗「外协可见…」：开挑人的小窗
  （`ui/widgets/people_picker_dialog.py`，`scope_mode=False` 那一种），名单是账号服务给的本公司外协人员，先勾着的是选中那几份
  文件**都**发给了的人；点确定 → `file_shares.set_shares` 整份换（一个都不勾 = 收回）。名单里没有的账号（已经不是外协的）
  小窗里摆不出来，确定之后也就不再给他——这是 `set_shares`「整份换」的本意。

写法照 `activity/access_activity.py`：建页不联网、不连库，进门才在后台取（账号服务走 `BrainTask`，公司库走
`upload_tasks.run_task`；`upload_tasks.SYNC` 是唯一的测试缝）；没有「外发给外协」权限的人进来一次请求都不发、一行库都不读，
状态行只写 `caps.denied_said(caps.SHARE_OUT)`。切了别的单，晚回来的文件列表不摆（代次 `_files_gen`）。关窗时 `stop_workers`
等库的那几件停，正在写的那一件退出确认里会问一句（`ask_on_quit=True`）。
字只有名字、数据与结果（铁律 12），都取自 `bll/auth/outsource_admin`；纯文字（铁律 5）；悬停 / 读屏名走 `ui/widgets/tips.py`。
"""

from __future__ import annotations

import sys
from collections import namedtuple

from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from activity._base import PageActivity
from bll.auth import caps, outsource_admin
from bll.store import file_shares
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.details_table import DetailsTable
from ui.widgets.line_icons import IconButton
from ui.widgets.tips import bare_placeholder

#: 挑人小窗要的形状：`.key` = 账号、`.label` = 姓名（没有姓名摆账号，`Outsourcer.label`）
_Pick = namedtuple("_Pick", "key label")


def can_share() -> bool:
    """这个人能不能外发（判据只在 `bll/auth/caps.has`）。"""
    return caps.has(caps.SHARE_OUT)


def _folder_rows(conn) -> dict:
    """左边那张表的每一行：这个人看得见的订单文件夹 + 各发出去几份文件。交回 dict（三格的元组会被 `upload_tasks` 拆开）。"""
    from bll.store.customer_overview import list_orders
    from bll.store.order_filter import LedgerFilter

    rows = list_orders(conn, LedgerFilter())
    counts = file_shares.shared_counts(conn, [r["id"] for r in rows]) if rows else {}
    for r in rows:
        r["shared"] = counts.get(int(r["id"]), 0)
    return {"rows": rows}


def _file_rows(conn, order_id: int) -> dict:
    """右边那张表：这一单名下的文件（含本系统出的产物，与 `set_shares` 同一份判据）+ 每份发给了谁。"""
    from bll.store.customer_overview import order_file_rows

    return {"order_id": int(order_id),
            "files": order_file_rows(conn, int(order_id), include_outputs=True),
            "shares": file_shares.shares_of_order(conn, int(order_id))}


def _matches(row: dict, needle: str) -> bool:
    """搜索框那几个字落在订单号 / 客户 / 项目名称里（不分大小写）。空着 = 都算。"""
    if not needle:
        return True
    from bll.store.order_ops import order_no_text

    hay = " ".join(str(x or "") for x in (order_no_text(row), row.get("order_no"), row.get("customer"),
                                          row.get("project_name"))).casefold()
    return needle in hay


class OutsourceActivity(PageActivity):
    page_key = "outsource"
    page_title = outsource_admin.PAGE_TITLE

    #: 测试里置 False：挑人的小窗只建不 exec（`_last_dialog` 留着给用例填）
    _exec_dialogs = True

    def _build(self) -> None:
        self._jobs: dict = {}
        self._loading: set = set()          # 进门那两件读取还有哪件没回来（都回来了状态行上的「正在读取」才清）
        self._people: list = []             # outsource_admin.Outsourcer
        self._people_said = ""              # 名单没取到 / 一个都没有时那一句
        self._folders: list[dict] = []      # 读回来的订单文件夹（带 shared 份数）
        self._shown: list[dict] = []        # 筛过之后摆着的那几行（表格行号 ↔ 它的下标）
        self._order_id: int | None = None   # 选中的那一单
        self._files: list[dict] = []        # 这一单的文件（files 行；表格行号 ↔ 它的下标）
        self._shares: dict[int, list[str]] = {}
        self._files_gen = 0                 # 换一单加一：晚回来的文件列表按它作废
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
        head.addStretch(1)
        self._refresh_btn = IconButton("refresh", label="刷新")
        self._refresh_btn.clicked.connect(self.refresh)
        head.addWidget(self._refresh_btn)
        layout.addLayout(head)

        self._state = QLabel("")
        self._state.setObjectName("outsourceState")      # 没权限那一句 / 名单读不出来的原因 / 刚做的那一下的结果
        self._state.setProperty("class", "infoText")
        self._state.setWordWrap(True)
        layout.addWidget(self._state)

        body = QHBoxLayout()
        body.setSpacing(T.px(12))

        left = QVBoxLayout()
        left.setSpacing(T.px(8))
        self._search = QLineEdit()
        self._search.setObjectName("outsourceSearch")
        bare_placeholder(self._search, "搜索")
        self._search.textChanged.connect(lambda _t: self._fill_folders())
        left.addWidget(self._search)
        headers = outsource_admin.FOLDER_COLUMNS
        self._folder_table = DetailsTable(0, len(headers))
        self._folder_table.setObjectName("outsourceFolderTable")
        self._folder_table.setHorizontalHeaderLabels(list(headers))
        self._folder_table.set_key_columns(0, 1, 2)
        self._folder_table.set_number_columns(3)
        self._folder_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._folder_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        # 多选整行（`tests/test_table_menu.py`：装了右键菜单的表都要能多选，「全选」「问 AI」是批量的）；
        # 右边摆的是当前那一行（`_on_folder_row`）
        self._folder_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._folder_table.itemSelectionChanged.connect(self._on_folder_row)
        from ui.widgets.table_menu import install_row_menu

        self._folder_menu = install_row_menu(
            self._folder_table, kind="order", label="订单文件夹",
            row_getter=lambda i: self._shown[i] if 0 <= i < len(self._shown) else None,
            on_result=self._state.setText)
        self._folder_menu.ask_ai.connect(self.ask_ai)
        left.addWidget(self._folder_table, 1)
        self._folders_note = QLabel("")
        self._folders_note.setObjectName("outsourceFoldersNote")   # 几个文件夹、几个有发给外协的文件（数据）
        self._folders_note.setProperty("class", "infoText")
        self._folders_note.setWordWrap(True)
        left.addWidget(self._folders_note)
        body.addLayout(left, 2)

        right = QVBoxLayout()
        right.setSpacing(T.px(8))
        headers = outsource_admin.FILE_COLUMNS
        self._file_table = DetailsTable(0, len(headers))
        self._file_table.setObjectName("outsourceFileTable")
        self._file_table.setHorizontalHeaderLabels(list(headers))
        self._file_table.set_key_columns(0, 3)
        self._file_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._file_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._file_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._file_table.itemSelectionChanged.connect(self._sync_buttons)
        self._file_table.itemDoubleClicked.connect(lambda _item: self.share_files())
        # 右键同资源页文件列表那一份（预览 / 打开所属文件 / 另存为 / 复制 / 问 AI）
        self._file_menu = install_row_menu(
            self._file_table, kind="file", label="文件",
            row_getter=lambda i: self._files[i] if 0 <= i < len(self._files) else None,
            on_result=self._state.setText)
        self._file_menu.ask_ai.connect(self.ask_ai)
        right.addWidget(self._file_table, 1)
        self._files_note = QLabel("")
        self._files_note.setObjectName("outsourceFilesNote")       # 这一单几份文件、几份发给了外协（数据）
        self._files_note.setProperty("class", "infoText")
        self._files_note.setWordWrap(True)
        right.addWidget(self._files_note)
        row = QHBoxLayout()
        row.addStretch(1)
        self._share_btn = QPushButton(outsource_admin.SHARE_BTN)
        self._share_btn.setObjectName("outsourceShareBtn")
        set_btn_role(self._share_btn, "primary")
        self._share_btn.clicked.connect(self.share_files)
        row.addWidget(self._share_btn)
        right.addLayout(row)
        body.addLayout(right, 3)
        layout.addLayout(body, 1)
        wire_button_cursors(self)
        self._sync_buttons()

    # ---------------------------------------------------------------- 进门 / 刷新

    def on_enter(self, params: dict | None = None) -> str:
        self.refresh()
        return self.apply_params(params or {}) if params else ""

    def apply_params(self, params: dict) -> str:
        return ""

    def on_identity_changed(self) -> None:
        """换了账号：上一个人那份名单与文件夹不许留在页上。"""
        self._people, self._people_said = [], ""
        self._folders, self._shown = [], []
        self._loading = set()
        self._set_order(None)
        self._fill_folders()
        self._state.setText("" if can_share() else caps.denied_said(caps.SHARE_OUT))

    def refresh(self) -> None:
        if not can_share():
            self.on_identity_changed()
            return
        self._state.setText(outsource_admin.LOADING)
        self._loading = {"people", "folders"}
        self._load_people()
        self._load_folders()

    def _done_loading(self, key: str) -> None:
        self._loading.discard(key)
        if not self._loading and self._state.text() == outsource_admin.LOADING:
            self._state.setText("")

    # ---------------------------------------------------------------- 后台活

    def _run_net(self, key: str, job, *, label: str, on_done) -> bool:
        """要走网络（账号服务）的那一段放后台，跑完在界面线程上调 `on_done(结果, 出错了没有)`。
        同权限管理页 `_run_net`：BrainTask、退出时等它、`upload_tasks.SYNC` 时当场跑完。同一个 key 在跑时不再起第二件。"""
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
                print(f"[outsource] 「{label}」出错：{exc!r}", file=sys.stderr, flush=True)
                result, failed = None, True
            finish(result, failed)
            return True
        task = brain_tasks.BrainTask(
            lambda _client, _cancel, _progress: job(), client_factory=lambda: None, label=label, writes=False)
        task.done.connect(lambda result, err: finish(result, err is not None))
        self._jobs[key] = task
        task.start()
        return True

    def _run_db(self, key: str, job, *, label: str, on_done, ask_on_quit: bool = False) -> bool:
        """要连公司库的那一段放后台（`upload_tasks.run_task`）：`job(conn)` 回结果，`on_done(结果, 那一句)`。
        写的那一件传 `ask_on_quit=True`：关窗时先问一句（照样等它停）。"""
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
                                     transfer=False, ask_on_quit=ask_on_quit)
        if key in self._jobs:
            self._jobs[key] = task
        return True

    def stop_workers(self) -> None:
        """关窗时（壳层收尾）：等后台那几件停。BrainTask 由 `brain_tasks.wait_all` 统一等，这里只等库的那几件。"""
        for task in list(self._jobs.values()):
            if task is not None and hasattr(task, "wait"):
                try:
                    task.wait()
                except RuntimeError:
                    pass

    # ---------------------------------------------------------------- 外协名单

    def _load_people(self) -> None:
        def done(result, failed: bool) -> None:
            if failed or not isinstance(result, tuple):
                self._people, self._people_said = [], outsource_admin.READ_ERROR_SAID
                self._state.setText(outsource_admin.READ_ERROR_SAID)
            else:
                people, why = result
                self._people = list(people or ())
                self._people_said = str(why or "")
                if why:
                    self._state.setText(why)           # 连不上 / 一个外协都没有：原因照说，页照摆
            self._done_loading("people")
            self._fill_files()                         # 「外协可见」那一列按姓名重写

        if not self._run_net("people", lambda: outsource_admin.list_outsourcers(),
                             label=outsource_admin.LIST_PEOPLE_LABEL, on_done=done):
            self._state.setText(outsource_admin.BUSY_SAID)

    # ---------------------------------------------------------------- 文件夹

    def _load_folders(self, then: str = "") -> None:
        """列这个人看得见的订单文件夹；`then` 不空就在列完之后把它写回状态行（改完外协可见重列用）。"""
        def done(payload, said: str) -> None:
            if not isinstance(payload, dict):
                self._state.setText(said or outsource_admin.READ_ERROR_SAID)
                self._done_loading("folders")
                return
            self._folders = list(payload["rows"])
            self._fill_folders()
            self._done_loading("folders")
            if then:
                self._state.setText(then)

        if not self._run_db("folders", _folder_rows, label=outsource_admin.LIST_FOLDERS_LABEL, on_done=done):
            self._state.setText(outsource_admin.BUSY_SAID)

    def _fill_folders(self) -> None:
        from bll.store.order_ops import order_no_text

        needle = self._search.text().strip().casefold()
        shown = [r for r in self._folders if _matches(r, needle)]
        self._shown = shown
        t = self._folder_table
        self._filling = True
        try:
            t.setRowCount(len(shown))
            for i, r in enumerate(shown):
                n = int(r.get("shared") or 0)
                values = (order_no_text(r), str(r.get("customer") or ""), str(r.get("project_name") or ""),
                          outsource_admin.SHARED_COUNT_TEXT.format(n=n) if n else "")
                for c, value in enumerate(values):
                    t.setItem(i, c, QTableWidgetItem(value))
            t.fit_columns()
            row = next((i for i, r in enumerate(shown)
                        if self._order_id is not None and int(r["id"]) == self._order_id), -1)
            if row >= 0:
                t.selectRow(row)
            else:
                t.clearSelection()
                t.setCurrentCell(-1, -1)
        finally:
            self._filling = False
        shared = sum(1 for r in self._folders if int(r.get("shared") or 0))
        self._folders_note.setText(
            outsource_admin.FOLDERS_NOTE.format(n=len(self._folders), shared=shared) if self._folders else "")
        if row < 0 and self._order_id is not None:
            self._set_order(None)                      # 选中那一单被筛掉了：右边跟着清
        self._sync_buttons()

    def _on_folder_row(self) -> None:
        if self._filling:
            return
        rows = sorted(ix.row() for ix in self._folder_table.selectionModel().selectedRows())
        cur = self._folder_table.currentRow()
        i = cur if cur in rows else (rows[0] if rows else -1)     # 多选时摆当前那一行
        self._set_order(int(self._shown[i]["id"]) if 0 <= i < len(self._shown) else None)

    def _set_order(self, order_id: int | None) -> None:
        """换到另一单：右边清空、代次加一、再去读它的文件（None = 没选中）。"""
        if order_id == self._order_id:
            return
        self._order_id = order_id
        self._files, self._shares = [], {}
        self._files_gen += 1
        self._fill_files()
        if order_id is not None:
            self._load_files()
        self._sync_buttons()

    # ---------------------------------------------------------------- 文件

    def _load_files(self, then: str = "") -> None:
        oid, gen = self._order_id, self._files_gen
        if oid is None:
            return

        def done(payload, said: str) -> None:
            if gen != self._files_gen:
                return                                 # 晚回来的：人已经切了别的单
            if not isinstance(payload, dict) or payload.get("order_id") != oid:
                self._state.setText(said or outsource_admin.READ_ERROR_SAID)
                return
            self._files = list(payload["files"])
            self._shares = {int(k): list(v) for k, v in dict(payload["shares"]).items()}
            self._fill_files()
            if then:
                self._state.setText(then)

        if not self._run_db(f"files:{gen}", lambda conn: _file_rows(conn, oid),
                            label=outsource_admin.LIST_FILES_LABEL, on_done=done):
            self._state.setText(outsource_admin.BUSY_SAID)

    def _fill_files(self) -> None:
        from bll.ai.tools import name_of
        from bll.store.customer_overview import doc_kind_zh

        keep = set(self._selected_file_ids())
        t = self._file_table
        self._filling = True
        try:
            t.setRowCount(len(self._files))
            for i, f in enumerate(self._files):
                fid = int(f["id"])
                values = (name_of(f) or outsource_admin.NO_FILE_NAME,
                          doc_kind_zh(f.get("doc_kind")),
                          str(f.get("created_at") or ""),
                          "、".join(outsource_admin.labels_of(self._shares.get(fid, []), self._people)))
                for c, value in enumerate(values):
                    t.setItem(i, c, QTableWidgetItem(value))
            t.fit_columns()
            model = t.selectionModel()
            model.clearSelection()
            for i, f in enumerate(self._files):
                if int(f["id"]) in keep:
                    model.select(t.model().index(i, 0),
                                 QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        finally:
            self._filling = False
        shared = sum(1 for f in self._files if self._shares.get(int(f["id"])))
        self._files_note.setText(
            outsource_admin.FILES_NOTE.format(n=len(self._files), shared=shared) if self._files else "")
        self._sync_buttons()

    def _selected_file_ids(self) -> list[int]:
        table = getattr(self, "_file_table", None)
        if table is None:
            return []
        rows = sorted({ix.row() for ix in table.selectionModel().selectedRows()})
        return [int(self._files[i]["id"]) for i in rows if 0 <= i < len(self._files)]

    def _file_label(self, file_id: int) -> str:
        from bll.ai.tools import name_of

        for f in self._files:
            if int(f["id"]) == int(file_id):
                return name_of(f) or outsource_admin.NO_FILE_NAME
        return outsource_admin.NO_FILE_NAME

    # ---------------------------------------------------------------- 外协可见

    def share_files(self) -> str:
        """「外协可见…」：给选中那几份文件挑外协人员（先勾着的是它们都发给了的人）。返回此刻那一行字。"""
        from ui.widgets.people_picker_dialog import PeoplePickerDialog

        if self._order_id is None:
            self._state.setText(outsource_admin.NO_FOLDER)
            return self._state.text()
        fids = self._selected_file_ids()
        if not fids:
            self._state.setText(outsource_admin.NO_FILES_PICKED)
            return self._state.text()
        if not self._people:
            self._state.setText(self._people_said or outsource_admin.NO_OUTSOURCERS)
            return self._state.text()
        common = set(self._shares.get(fids[0], ()))
        for fid in fids[1:]:
            common &= set(self._shares.get(fid, ()))
        name = (self._file_label(fids[0]) if len(fids) == 1
                else outsource_admin.FILES_COUNT_TEXT.format(n=len(fids)))
        title = outsource_admin.SHARE_TITLE.format(name=name)
        people = [_Pick(p.username, p.label) for p in self._people]
        dlg = PeoplePickerDialog(people, common, title=title, scope_mode=False, parent=self.dialog_parent())
        self._last_dialog = dlg
        if self._exec_dialogs and dlg.exec() != dlg.DialogCode.Accepted:
            return ""
        return self.apply_share_dialog(dlg)

    def apply_share_dialog(self, dlg, file_ids=None) -> str:
        """把小窗里勾的人写进这一单选中的那几份文件（后台连库；`file_ids` 不给就按此刻选中的）。
        用例填完小窗直接调它。返回此刻那一行字（测试里当场跑完时就是结果）。"""
        oid = self._order_id
        if oid is None:
            self._state.setText(outsource_admin.NO_FOLDER)
            return self._state.text()
        fids = [int(f) for f in file_ids] if file_ids is not None else self._selected_file_ids()
        if not fids:
            self._state.setText(outsource_admin.NO_FILES_PICKED)
            return self._state.text()
        _all, keys = dlg.values()
        names = "、".join(outsource_admin.labels_of(keys, self._people))

        def job(conn):
            return file_shares.set_shares(conn, oid, fids, keys, said_people=names)

        def done(payload, said: str) -> None:
            if isinstance(payload, tuple) and len(payload) == 2:
                ok, msg = payload
                self._state.setText(msg)
                if ok and msg != file_shares.NO_CHANGE_SAID:
                    self._load_folders(then=msg)         # 左边那一格份数
                    self._load_files(then=msg)           # 右边「外协可见」那一列
            else:
                self._state.setText(said or outsource_admin.SAVE_ERROR_SAID)

        self._state.setText(outsource_admin.SAVING)
        if not self._run_db("share", job, label=outsource_admin.SHARE_LABEL, on_done=done, ask_on_quit=True):
            self._state.setText(outsource_admin.BUSY_SAID)
        return self._state.text()

    # ---------------------------------------------------------------- 键的灰亮

    def _sync_buttons(self) -> None:
        allowed = can_share()
        refresh = getattr(self, "_refresh_btn", None)
        if refresh is not None:
            refresh.setEnabled(allowed)
        share = getattr(self, "_share_btn", None)
        if share is not None:
            share.setEnabled(allowed and "share" not in self._jobs and self._order_id is not None
                             and bool(self._selected_file_ids()))

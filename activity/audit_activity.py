"""「AI审单」页（2026-11-08 用户「AI审单没有一个单独的界面，也没有在侧边栏里显而易见。……AI审单不仅仅审理已经建好的单子，
随便放进去几个文件也应该能审，所以需要单独界面」）。

两个页签：
- **云文件夹**：订单文件夹按收件状态「谁来补」分好的几组（`card_text.INBOX_GROUPS`）各几单，点一组 = 去资源页、检索栏「收件状态」
  选好那一组（同一张网格、同一个判据，不另列一份）；下面是资源页那一份订单文件夹（同一个模型，卡片右上角挂着角标），双击进那一单的
  「审单详情」。状态是资源页的 AI 收件箱后台一单一单算的（`activity/inbox_board`），这里只数、不算。
- **审几个文件**：几份文件拖进「要审的文件」→ 登记成不属于任何一单的散件（`loose.register_paths`，后台、带上传进度）→ 后台读一轮
  （`activity/audit_board.LooseBoard`）→ 下面的审单详情（只读：只许打开出处文件）；看着没问题点「放进云文件夹」，追加进已有或新建一单
  （`loose.put_into_folder`，不建空壳单），放完那一单照常核对、读过的不再读。

用不了的不摆（岗位 `bll/auth/features`，同各页 `_apply_features`）：云文件夹要「审单详情」（`orders.inbox`）；审几个文件要 `audit.files`
且不是只读账号；放进云文件夹要「导入资料」（`orders.import`）；新建要「新建订单」（`orders.new`）且不是只看收集完全的账号。
界面上只写名字、数据、结果（铁律 12），说明在使用手册与新手引导里。
"""

from __future__ import annotations

import sys

from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMenu, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from activity._base import PageActivity
from bll.widgets import audit_text as at
from bll.widgets import card_text as ct
from bll.widgets import format_text as ft
from bll.widgets.theme import T
from ui.styles.loader import wire_button_cursors
from ui.widgets.card_grid import CardGridView
from ui.widgets.check_drop_box import CheckDropBox
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.inbox_panel import InboxPanel
from ui.widgets.segmented_tabs import SegmentedTabs


def _username() -> str:
    try:
        from bll.auth.service import current_identity

        return str(current_identity().username or "")
    except Exception:  # noqa: BLE001 - 认不出人就当没登录（单机 / 离屏）
        return ""


class AuditActivity(PageActivity):
    page_key = "audit"
    page_title = at.PAGE_TITLE

    #: 测试缝：False = 挑一单 / 新建那一扇只建不弹，当取消（同首页 `_exec_dialogs`）
    _exec_dialogs = True

    def _build(self) -> None:
        from activity.audit_board import LooseBoard

        self._feed = None
        self._paths: dict[str, int] = {}      # 框里那几份本机路径 → 登记好的散件编号
        self._inflight: set[str] = set()      # 正在登记的那几份（又改了框不再登一遍）
        self._registering = 0                 # 在跑的登记任务几件
        #: 各组几单从哪儿数（壳层接上资源页的 `inbox_group_counts`：筛之前的全部订单；没接上就数网格里那一份）
        self.counts_source = None
        #: 框里这几份是在哪个库、哪个账号下登记的（换了账号 / 库就清掉，见 `on_identity_changed`）
        self._owner: tuple | None = None
        self._packing = False
        self._last_order = None               # 刚放进去的那一单（「打开文件夹」用）
        self._board = LooseBoard(self)
        self._board.changed.connect(self._on_result)
        self._board.busy_changed.connect(self._on_busy)
        self._board.failed.connect(self._say)
        self._board.said.connect(self._say)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(T.px(24), T.px(20), T.px(24), T.px(20))
        layout.setSpacing(T.px(10))
        head = QHBoxLayout()
        title = QLabel(at.PAGE_TITLE)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch(1)
        self._tabs = SegmentedTabs(list(at.SEGMENTS))
        self._tabs.picked.connect(self._on_tab)
        files_btn = self._tabs.buttons.get("files")
        if files_btn is not None:
            mark_anchor(files_btn, "files")      # 新手引导（config/prompt_tour.md `page:audit`）：缺省停在云文件夹，框看不见
        head.addWidget(self._tabs)
        layout.addLayout(head)
        self._note = QLabel("")
        self._note.setObjectName("auditNote")
        self._note.setProperty("class", "infoText")
        self._note.setWordWrap(True)
        self._note.hide()
        layout.addWidget(self._note)
        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_folders())
        self._stack.addWidget(self._build_files())
        layout.addWidget(self._stack, 1)
        self._tabs.set_current("folders")
        self._apply_features()
        wire_button_cursors(self)           # 手形光标与按下的波纹（同各页）

    # ------------------------------------------------------------ 云文件夹

    def _build_folders(self) -> QWidget:
        w = QWidget()
        col = QVBoxLayout(w)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(8))
        row = QHBoxLayout()
        row.setSpacing(T.px(6))
        self._group_btns: dict[str, QPushButton] = {}
        for key, name in [("", at.ALL)] + [(k, n) for k, n, _lv in ct.INBOX_GROUPS]:
            btn = QPushButton(at.group_label(name, 0))
            btn.setObjectName(f"auditGroup_{key or 'all'}")
            btn.clicked.connect(lambda _=False, k=key: self.open_group(k))
            row.addWidget(btn)
            self._group_btns[key] = btn
        row.addStretch(1)
        groups = QWidget()
        groups.setLayout(row)
        mark_anchor(groups, "groups")           # 新手引导的锚（config/prompt_tour.md `page:audit`）
        col.addWidget(groups)
        self._grid_host = QVBoxLayout()
        self._grid = self._new_grid()
        self._grid_host.addWidget(self._grid)
        col.addLayout(self._grid_host, 1)
        return w

    def _new_grid(self) -> CardGridView:
        from ui.widgets.table_menu import install_card_menu

        grid = CardGridView(kind="folder")
        grid.setAcceptDrops(False)
        grid.viewport().setAcceptDrops(False)
        grid.open_requested.connect(self._on_card_open)
        # 页面上每一张网格都要有右键菜单（`tests/test_table_menu.py`）：还没接资源页那一份时装一份空的
        self._grid_menu = install_card_menu(grid, kind="order", on_result=self._say)
        return grid

    def bind_folder_feed(self, feed) -> None:
        """接上资源页那一份订单文件夹（同首页：同一个模型、资源页那一份菜单；只接线、不列）。"""
        if feed is None or feed is self._feed:
            return
        grid = CardGridView(kind="folder")
        grid.setAcceptDrops(False)
        grid.viewport().setAcceptDrops(False)
        grid.open_requested.connect(self._on_card_open)
        grid.setModel(feed.model)
        self._grid_menu = feed.install_menu(grid, on_result=self._say)
        old = self._grid
        self._grid_host.removeWidget(old)
        old.hide()
        old.setParent(None)
        old.deleteLater()
        self._grid_host.addWidget(grid)
        self._grid = grid
        self._feed = feed
        feed.changed.connect(self._count_groups)
        feed.model.modelReset.connect(self._count_groups)
        feed.model.dataChanged.connect(lambda *_a: self._count_groups())
        self._count_groups()
        wire_button_cursors(self)

    def group_counts(self) -> list:
        """各组几单（`card_text.inbox_group_counts`）：接上了资源页就照它筛之前的全部订单数（检索栏筛过的网格不算数）；
        没接上（单页跑、离屏）按网格里此刻那一份卡片的状态片级别数。"""
        source = self.counts_source
        if callable(source):
            try:
                return list(source())
            except Exception:  # noqa: BLE001 - 数不出就退回数网格
                pass
        model = self._grid.model()
        items = model.items() if model is not None and hasattr(model, "items") else []
        return ct.inbox_group_counts([it.status_level for it in items if getattr(it, "kind", "") == "folder"])

    def _count_groups(self) -> None:
        counts = self.group_counts()
        total = sum(n for *_x, n in counts)
        self._group_btns[""].setText(at.group_label(at.ALL, total))
        for key, name, _level, n in counts:
            btn = self._group_btns.get(key)
            if btn is not None:
                btn.setText(at.group_label(name, n))

    def open_group(self, key: str) -> None:
        """点一组：去资源页、检索栏「收件状态」选好那一组（「全部」= 不筛）。"""
        self.go("orders", {"inbox": str(key or ""), "focus": "orders"})

    def _on_card_open(self, item) -> None:
        key = getattr(item, "key", None)
        if isinstance(key, int):
            self.go("orders", {"order_id": key, "focus": "inbox"})

    # ------------------------------------------------------------ 审几个文件

    def _build_files(self) -> QWidget:
        w = QWidget()
        col = QVBoxLayout(w)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(8))
        self._box = CheckDropBox(at.FILES_BOX)
        self._box.setObjectName("auditFilesBox")
        self._box.changed.connect(self._on_box_changed)
        self._box.clicked.connect(self.pick_files)
        # 资源页复制 / 拖来的库里的文件、右键「粘贴」（2026-11-24 用户「在所有可以放文件的框里加上黏贴功能」）
        self._box.library_handler = self.take_library_files
        self._box.paste_handler = self._paste_into_box
        self._box.notice.connect(self._say)
        col.addWidget(self._box)
        row = QHBoxLayout()
        row.setSpacing(T.px(6))
        self._pick_btn = QPushButton(at.PICK_FILES)
        self._pick_btn.clicked.connect(self.pick_files)
        row.addWidget(self._pick_btn)
        self._into_btn = QPushButton(at.INTO_FOLDER)
        self._into_btn.setObjectName("auditIntoFolder")
        self._into_menu = QMenu(self._into_btn)
        self._into_existing = self._into_menu.addAction(ft.INTO_EXISTING)
        self._into_existing.triggered.connect(lambda: self.into_folder("existing"))
        self._into_new = self._into_menu.addAction(ft.TO_FOLDER_NEW)
        self._into_new.triggered.connect(lambda: self.into_folder("new"))
        self._into_btn.setMenu(self._into_menu)
        row.addWidget(self._into_btn)
        self._open_btn = QPushButton(at.OPEN_FOLDER)
        self._open_btn.clicked.connect(self._open_last_order)
        self._open_btn.hide()
        row.addWidget(self._open_btn)
        self._clear_btn = QPushButton(at.CLEAR)
        self._clear_btn.clicked.connect(self.clear_files)
        row.addWidget(self._clear_btn)
        row.addStretch(1)
        col.addLayout(row)
        self._panel = InboxPanel()
        self._panel.setObjectName("auditInboxPanel")
        self._panel.set_read_only(True)
        self._panel.read_requested.connect(self._board.reread)
        self._panel.recheck_requested.connect(self._board.recheck)
        self._panel.stop_requested.connect(self._board.stop)
        self._panel.said.connect(self._say)
        self._panel.open_file_requested.connect(self._open_file)
        self._panel.show_empty("")
        col.addWidget(self._panel, 1)
        self._sync_buttons()
        return w

    def pick_files(self) -> None:
        """「选文件」：本机挑几份放进框里（框自己去重；变了就登记、审）。"""
        from PySide6.QtWidgets import QFileDialog

        if not self._exec_dialogs:
            return
        paths, _f = QFileDialog.getOpenFileNames(self.dialog_parent(), at.PICK_FILES)
        if paths:
            self.add_paths(paths)

    def add_paths(self, paths) -> str:
        """往框里放几份（拖进来、选进来、AI 点名都走这里）。返回框说的那一句。"""
        _n, said = self._box.add_paths(list(paths or ()))
        return said

    def on_files_dropped(self, paths) -> str:
        """壳层把拖到这一页上的文件交过来：切到「审几个文件」放进框里。"""
        self._show_files_tab()
        return self.add_paths(paths)

    def on_library_files_dropped(self, rows) -> str:
        """资源页的文件拖到这一页上（没落在框上）：同落在框上。"""
        self._show_files_tab()
        return self.take_library_files(rows)

    def _show_files_tab(self) -> None:
        self._tabs.set_current("files")
        self._stack.setCurrentIndex(1)

    # ---- 粘贴（2026-11-24，口径在 `ui/widgets/paste_files`）

    def paste_files(self, rows: list[dict], paths: list[str]) -> str:
        """Ctrl+V 收文件：切到「审几个文件」，库里的文件按编号取回、本机文件直接放进「要审的文件」。返回中文一句话。"""
        self._show_files_tab()
        return self._paste_into_box(rows, paths)

    def paste_image(self, image) -> str:
        """Ctrl+V 时剪贴板上只有一张截图：存成一份 PNG 放进「要审的文件」。"""
        self._show_files_tab()
        return self._paste_into_box([], [], image)

    def _paste_into_box(self, rows: list[dict], paths: list[str], image=None) -> str:
        if rows:
            return self.take_library_files(rows)
        if not paths and image is not None:
            from ui.widgets.paste_files import save_image

            path, why = save_image(image)
            if not path:
                self._say(why)
                return why
            paths = [path]
        said = self.add_paths(paths) if paths else ""
        if said:
            self._say(said)
        return said

    def take_library_files(self, rows) -> str:
        """库里的这几份文件（资源页复制 / 拖来的，{id, name}）放进框：后台取回本机（核对文件那一步读本机那份），
        它们本来就在库里、不再登记一份（编号直接当散件编号用）。没带编号的不收；取不回来的点名。返回中文一句话。"""
        from activity import upload_tasks

        picked = []
        for r in rows or ():
            try:
                picked.append({"id": int(r["id"]), "name": str(r.get("name") or "")})
            except (KeyError, TypeError, ValueError):
                continue
        if not picked:
            said = at.NO_LIBRARY_ID
            self._say(said)
            return said

        def job(conn, _report):
            from bll.store import blobs

            got, names, failed = [], {}, []
            for r in picked:
                try:
                    local, why = blobs.ensure_local(conn, r)
                except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
                    print(f"[audit] 取文件失败 {r['id']}: {exc!r}", file=sys.stderr, flush=True)
                    local, why = "", "取这份文件时出错了"
                if local:
                    got.append((str(local), r["id"]))
                    if r["name"]:
                        names[str(local)] = r["name"]
                else:
                    failed.append(f"{r['name'] or r['id']}（{why or '找不到实体'}）")
            return {"got": got, "names": names, "failed": failed}, "", True

        outcome: list = []

        def on_done(payload, said, ok):
            if not ok or not isinstance(payload, dict):
                text = str(said or "") or at.NOT_FETCHED
                self._say(text)
                outcome.append(text)
                return
            for local, fid in payload["got"]:
                self._paths[local] = int(fid)       # 已经在库里：不再登记（`_on_box_changed` 看它在不在这里）
            text = ""
            if payload["got"]:
                _n, text = self._box.add_paths([p for p, _fid in payload["got"]], names=payload["names"])
            if payload["failed"]:
                text = "；".join(x for x in (text, at.not_fetched(payload["failed"])) if x)
            self._say(text)
            outcome.append(text)

        upload_tasks.run_task(self, job, label="正在取回", on_done=on_done, transfer=True, ask_on_quit=False)
        return outcome[0] if outcome else ""

    def _on_box_changed(self) -> None:
        paths = list(self._box.paths())
        for gone in [p for p in self._paths if p not in paths]:
            self._paths.pop(gone, None)
        todo = [p for p in paths if p not in self._paths and p not in self._inflight]
        if paths and self._owner is None:
            self._owner = self._who()
        self._last_order = None
        self._open_btn.hide()
        if todo:
            self._register(todo)
        else:
            self._restart()
        self._sync_buttons()

    def _register(self, paths: list[str]) -> None:
        """后台把新放进来的几份登记成散件（带上传进度），登记好了接着审。"""
        from activity import upload_tasks

        user = _username()
        self._inflight.update(paths)

        def job(conn, _report):
            from bll.inbox import loose

            got: dict = {}
            ids, said = loose.register_paths(conn, paths, username=user, by_path=got)
            return {"ids": ids, "by_path": got}, "；".join(said), True

        def on_done(payload, said, ok):
            self._registering = max(0, self._registering - 1)
            self._inflight.difference_update(paths)
            if ok and isinstance(payload, dict):
                for p, fid in (payload.get("by_path") or {}).items():
                    if p in self._box.paths():
                        self._paths[p] = int(fid)
            if said:
                self._say(str(said))
            elif payload:
                self._say(at.registered(len(payload.get("ids") or ())))
            self._restart()
            self._sync_buttons()

        self._registering += 1
        self._sync_buttons()
        upload_tasks.run_task(self, job, label="正在上传", on_done=on_done, transfer=True, ask_on_quit=True)

    def file_ids(self) -> list[int]:
        """框里这几份登记好的散件编号（照框里的先后）。"""
        return [self._paths[p] for p in self._box.paths() if p in self._paths]

    def _restart(self) -> None:
        ids = self.file_ids()
        if ids:
            self._board.start(ids, username=_username())
        else:
            self._board.clear()

    def clear_files(self) -> None:
        self._board.clear()
        self._paths.clear()
        self._owner = None
        self._box.clear_files()
        self._last_order = None
        self._open_btn.hide()
        self._sync_buttons()

    def _on_result(self, res) -> None:
        if res is None:
            self._panel.show_empty("")
        else:
            self._panel.show_result(res)
            said = at.not_taken(self._board.dropped())
            if said:
                self._say(said)               # 超了一次能审的份数、不是客户资料、看不见的：照实说，不悄悄少审
        self._sync_buttons()

    def _on_busy(self, busy: bool) -> None:
        self._panel.set_busy(bool(busy))
        self._sync_buttons()

    def _open_file(self, fid: int, quote: str = "") -> str:
        """「打开出处文件」：后台取回原件（`file_fetch.fetch_then`，同资源页），交给系统程序打开。返回中文结果。"""
        from activity.file_fetch import fetch_then
        from bll.files_open import open_file

        def ready(path, note, _extra):
            _ok, said = open_file(path)
            text = f"{note} {said}".strip() if note else str(said or "")
            self._say(text)
            return text

        return fetch_then(self, {"id": int(fid)}, ready, say=self._say, key=("audit-open", int(fid)))

    # ------------------------------------------------------------ 放进云文件夹

    def into_folder(self, how: str) -> str:
        """「放进云文件夹」菜单里那一项（`existing` 追加进已有 / `new` 新建文件夹）：后台列订单文件夹或客户名册，回来弹挑一单 / 新建那一扇，
        定了再在后台放（`loose.put_into_folder`）。返回中文一句话（也写进页上那一行）。"""
        from activity import upload_tasks

        if self._packing:
            self._say(ft.TO_FOLDER_BUSY)
            return ft.TO_FOLDER_BUSY
        ids = self.file_ids()
        if not ids:
            self._say(ft.TO_FOLDER_NOTHING)
            return ft.TO_FOLDER_NOTHING

        def job(conn, _report):
            from bll.store import customer_overview, order_ops

            orders = order_ops.orders_for_selector(conn, []) if how == "existing" else []
            customers = list(customer_overview.customer_choices(conn)) if how == "new" else []
            return {"orders": orders, "customers": customers}, "", True

        outcome: list = []

        def on_done(payload, said, ok):
            self._set_packing(False)
            if not ok or not isinstance(payload, dict):
                text = ft.to_folder_list_failed(str(said or "").strip() or ft.TO_FOLDER_CANCELLED)
                self._say(text)
                outcome.append(text)
                return
            outcome.append(self._on_folders_listed(how, payload, ids))

        self._set_packing(True)
        upload_tasks.run_task(self, job, label="正在列订单文件夹", on_done=on_done, transfer=False, ask_on_quit=False)
        return outcome[0] if outcome else ""

    def _on_folders_listed(self, how: str, payload: dict, ids: list[int]) -> str:
        if how == "existing":
            oid = self._ask_folder(list(payload.get("orders") or ()))
            if oid is not None:
                return self.put_into(ids, order_id=oid)
        elif how == "new":
            fields = self._ask_new_folder(list(payload.get("customers") or ()))
            if fields is not None:
                return self.put_into(ids, new_order=fields)
        self._say(ft.TO_FOLDER_CANCELLED)
        return ft.TO_FOLDER_CANCELLED

    def _ask_folder(self, orders: list) -> int | None:
        if not self._exec_dialogs:
            return None
        from ui.widgets.order_picker_dialog import OrderPickerDialog

        dlg = OrderPickerDialog(orders, self.dialog_parent(), title=ft.TO_FOLDER_TITLE, confirm_text=ft.TO_FOLDER_CONFIRM)
        try:
            if not dlg.exec():
                return None
            try:
                return int((dlg.chosen() or {})["id"])
            except (KeyError, TypeError, ValueError):
                return None
        finally:
            dlg.deleteLater()

    def _ask_new_folder(self, customers: list) -> dict | None:
        if not self._exec_dialogs:
            return None
        from bll.inbox import loose
        from ui.widgets.new_order_dialog import NewOrderDialog

        prefill = loose.new_order_fields(self._board.result())
        dlg = NewOrderDialog(self.dialog_parent(), title=ft.NEW_FOLDER_TITLE, confirm_text=ft.NEW_FOLDER_CREATE,
                             customers=customers, customer=prefill.get("customer") or "")
        try:
            return dlg.values() if dlg.exec() else None
        finally:
            dlg.deleteLater()

    def put_into(self, ids: list[int], *, order_id: int | None = None, new_order: dict | None = None) -> str:
        """在后台把这几份散件放进那一单（`loose.put_into_folder`）。放成了：那一单照常核对（资源页那一份收件箱补读、重算）、
        框清空、亮「打开文件夹」。返回中文一句话。"""
        from activity import upload_tasks

        self._board.stop()
        user = _username()

        def job(conn, _report):
            from bll.inbox import loose

            packed = loose.put_into_folder(conn, ids, username=user, order_id=order_id, new_order=new_order)
            return packed, packed.said, bool(packed.ok)

        outcome: list = []

        def on_done(packed, said, ok):
            self._set_packing(False)
            text = str(said or "") or ft.TO_FOLDER_CANCELLED
            self._say(text)
            outcome.append(text)
            if ok and packed is not None and getattr(packed, "order", None):
                # 先清框（清框会发 changed、把「刚放进去的那一单」清掉），再记下那一单、亮「打开文件夹」
                self._board.clear()
                self._paths.clear()
                self._box.clear_files()
                self._last_order = dict(packed.order)
                self.stage_changed.emit()
                self._recheck_order(int(self._last_order.get("order_id") or 0))
                self._open_btn.show()
            self._sync_buttons()

        self._set_packing(True)
        upload_tasks.run_task(self, job, label="正在放进云文件夹", on_done=on_done, transfer=False, ask_on_quit=True)
        return outcome[0] if outcome else ""

    def _recheck_order(self, oid: int) -> None:
        """放进去的那一单交给资源页那一份收件箱重算（读过的不再读）。资源页没接上（单页跑、离屏）就不管。"""
        board = getattr(self, "inbox_board", None)
        if oid > 0 and board is not None and hasattr(board, "recheck"):
            try:
                board.recheck(oid)
            except Exception:  # noqa: BLE001 - 重算是旁路：资源页下一轮扫到照样算
                pass

    def _open_last_order(self) -> None:
        oid = int((self._last_order or {}).get("order_id") or 0)
        if oid > 0:
            self.go("orders", {"order_id": oid, "focus": "inbox"})

    def _set_packing(self, on: bool) -> None:
        self._packing = bool(on)
        self._sync_buttons()

    # ------------------------------------------------------------ 杂项

    def _on_tab(self, key: str) -> None:
        self._stack.setCurrentIndex(1 if key == "files" else 0)

    def _say(self, text: str) -> None:
        text = str(text or "")
        self._note.setText(text)
        self._note.setVisible(bool(text))

    def note_text(self) -> str:
        return self._note.text()

    def _sync_buttons(self) -> None:
        has = bool(self.file_ids())
        busy = bool(self._registering) or self._packing
        self._into_btn.setEnabled(has and not busy)
        self._clear_btn.setEnabled(bool(self._box.paths()) and not busy)

    def _apply_features(self) -> None:
        """用不了的不摆（见文件头）。"""
        try:
            from bll.auth import features, limits

            folders = features.allowed("orders.inbox")
            files = features.allowed("audit.files") and not limits.read_only()
            importing = features.allowed("orders.import")
            creating = features.allowed("orders.new") and not limits.confirmed_only()
        except Exception:  # noqa: BLE001 - 判不出就照全有摆（单机 / 离屏）
            folders = files = importing = creating = True
        hidden = [k for k, ok in (("folders", folders), ("files", files)) if not ok]
        self._tabs.set_hidden(hidden)
        if self._tabs.current() in hidden:
            visible = [k for k in self._tabs.keys() if k not in hidden]
            if visible:
                self._tabs.set_current(visible[0])
                self._on_tab(visible[0])
        self._into_btn.setVisible(importing)
        self._into_existing.setVisible(importing)
        self._into_new.setVisible(importing and creating)

    def _who(self) -> tuple:
        try:
            from bll.store.db_identity import db_key

            key = db_key()
        except Exception:  # noqa: BLE001
            key = ""
        return key, _username()

    def on_identity_changed(self) -> None:
        """换了账号 / 公司：框里那几份是在别的库、别人名下登记的，清掉（这一下每次进设置页也会调，先比再清）。"""
        self._apply_features()
        if self._owner is not None and self._owner != self._who():
            self.clear_files()

    # ------------------------------------------------------------ 生命周期

    def refresh(self) -> None:
        if self._feed is not None:
            try:
                self._feed.refresh()
            except Exception:  # noqa: BLE001
                pass
        self._apply_features()
        self._count_groups()

    def apply_params(self, params: dict) -> str:
        """`focus`：folders（缺省）/ files；`group`：云文件夹那几组之一（= 去资源页按它筛）。返回中文一句话。"""
        params = params or {}
        focus = str(params.get("focus") or "").strip()
        if focus == "files":
            self._tabs.set_current("files")
            self._on_tab("files")
        elif focus in ("folders", ""):
            self._tabs.set_current("folders")
            self._on_tab("folders")
        group = str(params.get("group") or "").strip()
        if group:
            self.open_group(group)
        counts = self.group_counts()
        return at.opened(counts, sum(n for *_x, n in counts))

    def is_busy(self) -> bool:
        return self._board.is_busy() or bool(self._registering) or self._packing

    def shutdown(self) -> None:
        self._board.shutdown()


__all__ = ["AuditActivity"]

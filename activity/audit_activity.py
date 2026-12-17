"""「AI审单」页（2026-11-08 用户「AI审单没有一个单独的界面，也没有在侧边栏里显而易见。……AI审单不仅仅审理已经建好的单子，
随便放进去几个文件也应该能审，所以需要单独界面」）。

两个页签：
- **云文件夹**：订单文件夹按收件状态「谁来补」分好的几组（`card_text.INBOX_GROUPS`）各几单，点一组 = 去资源页、检索栏「收件状态」
  选好那一组（同一张网格、同一个判据，不另列一份）；下面是资源页那一份订单文件夹（同一个模型，卡片右上角挂着角标），双击进那一单的
  「审单详情」。状态是资源页的 AI 收件箱后台一单一单算的（`activity/inbox_board`），这里只数、不算。
- **审几个文件**：几份文件拖进「要审的文件」→ 登记成不属于任何一单的散件（`loose.register_paths`，后台、带上传进度）→ 下面一排
  **三步工作流程**（2026-11-24 用户：「把ai审单界面做成用户可以看到过程的工作流程，先用核对功能确认文件之间信息对称，然后提取信息
  找出缺少的项，最后工艺审核」；判据在 `bll/inbox/audit_flow.py`，那一排是 `ui/widgets/step_row.WorkflowSteps`）：
  1. 核对文件：`activity/audit_check.CheckStepWorker`（按框核对，一份文件一个框，只读）；对不上就**停在这一步**（拍板），人点「接着审」才往下；
  2. 找缺项 / 3. 工艺审核：后台读一轮（`activity/audit_board.LooseBoard`，`phase_changed` 告诉这里走到哪一截），
     下面那个审单详情分两段摆（`InboxPanel.set_sections`）。
  审单详情能答（2026-12-12 用户：「审单查出几份文件说法不一样时，人要能在审单里挑对的那一个」，取代原先的只读）：
  `InboxPanel.set_loose`——有冲突的那一行下拉里挑几份资料各写的那一种、或「其他…」自己写，没收到的填、推断的确认、撤回；
  写进去走 `bll/inbox/actions.write_loose` / `fill_many_loose`（按审单键存，`bll/inbox/loose_answers`），当场零模型重算这几份、
  换进 `LooseBoard.put_result`。框里的文件变了，上一组人填的答案抄给新那一组（`LooseBoard.start(carry_from=)`）；放进云文件夹时
  那一单还没有的项带进去（`loose.put_into_folder`）。「不算缺」「还是要问」照旧只有订单才有。
  点哪一步看哪一步；人没点过时跟着正在做 / 刚做完的那一步走。框里的文件一变、点「从头再审」，从第 1 步重来。
  看着没问题点「放进云文件夹」，追加进已有或新建一单（`loose.put_into_folder`，不建空壳单），放完那一单照常核对、读过的不再读。

用不了的不摆（岗位 `bll/auth/features`，同各页 `_apply_features`）：云文件夹要「审单详情」（`orders.inbox`）；审几个文件要 `audit.files`
且不是只读账号；放进云文件夹要「导入资料」（`orders.import`）；新建要「新建订单」（`orders.new`）且不是只看收集完全的账号。
界面上只写名字、数据、结果（铁律 12），说明在使用手册与新手引导里。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QFont
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from activity._base import PageActivity
from bll.widgets import audit_text as at
from bll.widgets import card_text as ct
from bll.widgets import format_text as ft
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.card_grid import CardGridView
from ui.widgets.check_drop_box import CheckDropBox
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.inbox_panel import InboxPanel
from ui.widgets.segmented_tabs import SegmentedTabs
from ui.widgets.step_row import NOW, PROBLEM, TODO, WorkflowSteps
from ui.widgets.tips import item_data_tip
from ui.widgets.wrap_row import WrapRow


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
        self._board.phase_changed.connect(self._on_phase)
        # 三步工作流程（2026-11-24，见文件头）：这一组文件是第几趟、第 1 步那一趟与结果、过没过第 1 步、读那一轮起没起
        self._flow_gen = 0
        self._check_worker = None
        self._check_run = None
        self._check_rows: list = []
        self._check_passed = False
        self._board_gen = -1
        self._user_picked = False           # 这一趟人点过哪一步：点过就不跟着跑
        #: 上一份结论的审单键（2026-12-12）：框里的文件变了，这一组还没有人填的答案时从它那儿抄过来
        self._carry_key = ""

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
        # 七颗分组键放不下就折行（2026-12-02：排成一行要 920，超过工作区下限 600）
        row = WrapRow(spacing=T.px(6))
        self._group_btns: dict[str, QPushButton] = {}
        for key, name in [("", at.ALL)] + [(k, n) for k, n, _lv in ct.INBOX_GROUPS]:
            btn = QPushButton(at.group_label(name, 0))
            btn.setObjectName(f"auditGroup_{key or 'all'}")
            btn.clicked.connect(lambda _=False, k=key: self.open_group(k))
            row.addWidget(btn)
            self._group_btns[key] = btn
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
        # 双击一行 / 右键「预览」进右半屏那扇预览窗（2026-12-16 用户「双击任何文件以后默认半屏预览」）
        from activity.file_preview import box_handler

        self._box.preview_handler = box_handler(self)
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
        self._restart_btn = QPushButton(at.RESTART)
        self._restart_btn.setObjectName("auditRestart")
        self._restart_btn.clicked.connect(self.restart_flow)
        row.addWidget(self._restart_btn)
        col.addLayout(row)
        # 三步工作流程（见文件头）：一排三张卡片，下面摆点中的那一步
        self._steps = WorkflowSteps(at.STEPS)
        self._steps.picked.connect(self._on_step_picked)
        col.addWidget(self._steps)
        self._step_stack = QStackedWidget()
        self._step_stack.addWidget(self._build_check_view())
        self._panel = InboxPanel()
        self._panel.setObjectName("auditInboxPanel")
        self._panel.set_loose(True)                 # 能答（2026-12-12），只有填写、确认、撤回
        self._panel.fill_requested.connect(lambda key, value: self._loose_write(key, "fill", value))
        self._panel.confirm_requested.connect(lambda key, shown: self._loose_write(key, "confirm", shown))
        self._panel.clear_requested.connect(lambda key: self._loose_write(key, "clear"))
        self._panel.answers_requested.connect(self._loose_fill_many)
        self._panel.read_requested.connect(self._board.reread)
        self._panel.recheck_requested.connect(self._board.recheck)
        self._panel.stop_requested.connect(self._board.stop)
        self._panel.said.connect(self._say)
        self._panel.open_file_requested.connect(self._open_file)
        self._panel.show_empty("")
        self._step_stack.addWidget(self._panel)
        col.addWidget(self._step_stack, 1)
        self._show_step(at.STEP_CHECK)
        self._sync_buttons()
        return w

    def _build_check_view(self) -> QWidget:
        """第 1 步那一页：核对报告（一行一条，对不上的那几条标红）+ 停下来时那一颗「接着审」。"""
        w = QWidget()
        col = QVBoxLayout(w)
        col.setContentsMargins(0, T.px(8), 0, 0)
        col.setSpacing(T.px(6))
        self._check_list = QListWidget()
        self._check_list.setObjectName("auditCheckReport")
        self._check_list.setWordWrap(True)
        self._check_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._check_list.itemDoubleClicked.connect(self._open_check_line)
        col.addWidget(self._check_list, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self._continue_btn = QPushButton(at.CONTINUE)
        self._continue_btn.setObjectName("auditContinue")
        set_btn_role(self._continue_btn, "primary")
        self._continue_btn.clicked.connect(self.continue_audit)
        self._continue_btn.hide()
        row.addWidget(self._continue_btn)
        col.addLayout(row)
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
        self._start_flow()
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
            self._maybe_start_board()           # 第 1 步过了、都登记好了才往下（`_maybe_start_board`）
            self._sync_buttons()

        self._registering += 1
        self._sync_buttons()
        upload_tasks.run_task(self, job, label="正在上传", on_done=on_done, transfer=True, ask_on_quit=True)

    def file_ids(self) -> list[int]:
        """框里这几份登记好的散件编号（照框里的先后）。"""
        return [self._paths[p] for p in self._box.paths() if p in self._paths]

    # ------------------------------------------------------------ 三步工作流程（2026-11-24，见文件头）

    def restart_flow(self) -> None:
        """「从头再审」：从第 1 步重来（读过的文件不再读，同「重新核对」）。"""
        self._start_flow()

    def _start_flow(self) -> None:
        """框里的文件变了 / 从头再审：作废上一趟，第 1 步按框里此刻这几份开核对。"""
        from activity.audit_check import CheckStepWorker, jobs_for, use_ai

        self._flow_gen += 1
        gen = self._flow_gen
        self._stop_check()
        self._board.clear()
        self._check_run, self._check_rows = None, []
        self._check_passed = False
        self._board_gen = -1
        self._user_picked = False
        self._check_list.clear()
        self._continue_btn.hide()
        for key, _name in at.STEPS:
            self._steps.set_state(key, TODO, "")
        paths = list(self._box.paths())
        self._show_step(at.STEP_CHECK, auto=True)
        if not paths:
            self._sync_buttons()
            return
        self._steps.set_state(at.STEP_CHECK, NOW, at.CHECK_CHECKING)
        jobs = jobs_for(paths, {p: self._box.display_name(p) for p in paths})
        worker = CheckStepWorker(jobs, ai=use_ai(), parent=self)
        worker.done.connect(lambda run, g=gen, n=len(jobs): self._on_check_done(g, run, n))
        worker.finished.connect(lambda w=worker: self._on_check_finished(w))
        self._check_worker = worker
        self._sync_buttons()
        worker.start()

    def _stop_check(self) -> None:
        worker = self._check_worker
        if worker is not None:
            try:
                worker.requestInterruption()
            except RuntimeError:
                pass

    def _on_check_finished(self, worker) -> None:
        if worker is self._check_worker:
            self._check_worker = None
        try:
            worker.deleteLater()
        except RuntimeError:
            pass

    def _on_check_done(self, gen: int, run, n_files: int) -> None:
        """第 1 步跑完：摆报告、标这一步；对不上就停下等人（「接着审」），不然往下（都登记好了就起读那一轮）。"""
        if gen != self._flow_gen:
            return                              # 框里的文件早换了：这一趟作废
        from bll.inbox import audit_flow

        self._check_run = run
        self._render_check(run)
        self._settle_box(run)
        status, said = audit_flow.check_result(run, n_files)
        self._steps.set_state(at.STEP_CHECK, status, said)
        if audit_flow.blocks(status):
            self._continue_btn.show()
            self._show_step(at.STEP_CHECK, auto=True)
            self._sync_buttons()
            return
        self._check_passed = True
        self._maybe_start_board()
        self._sync_buttons()

    def _settle_box(self, run) -> None:
        """框里那句「N 份文件，正在读…」换成读完的样子：每一份读出了什么 / 为什么没读（第 1 步按框读的那一份，
        `BoxFile.note`）。不收的话那句一直挂着（CLAUDE.md 2026-09-16「屏幕上的『正在读…』必须有人收」）。"""
        import os

        def key(path) -> str:
            return os.path.normcase(os.path.abspath(str(path)))

        notes = {}
        for box in getattr(run, "boxes", None) or ():
            for f in getattr(box, "files", None) or ():
                notes[key(getattr(f, "path", ""))] = str(getattr(f, "note", "") or "")
        now = list(self._box.paths())
        self._box.set_result(f"{len(now)} 份文件", [(p, notes.get(key(p), "")) for p in now])

    def continue_audit(self) -> str:
        """「接着审」：第 1 步对不上、人看过了，往下做第 2、3 步。返回中文一句话（空 = 不用接着）。"""
        if self._check_passed or self._steps.state(at.STEP_CHECK) != PROBLEM:
            return ""
        self._check_passed = True
        self._continue_btn.hide()
        self._maybe_start_board()
        self._sync_buttons()
        return ""

    def _maybe_start_board(self) -> None:
        """第 1 步过了、框里那几份都登记好了，才起读那一轮（这一趟只起一次）。"""
        if not self._check_passed or self._registering or self._inflight or self._board_gen == self._flow_gen:
            return
        ids = self.file_ids()
        if not ids:
            return                              # 一份都没登记上（原因已经说了）：第 2、3 步留在待做
        self._board_gen = self._flow_gen
        self._board.start(ids, username=_username(), carry_from=self._carry_key)

    def _on_phase(self, phase: str) -> None:
        """读那一轮走到哪一截：items（读文件、套清单）→ review（工艺那一截）→ done。"""
        from bll.inbox import audit_flow

        res = self._board.result()
        if phase == "items":
            self._steps.set_state(at.STEP_ITEMS, NOW, at.ITEMS_READING)
            self._steps.set_state(at.STEP_REVIEW, TODO, "")
            self._show_step(at.STEP_ITEMS, auto=True)
        elif phase == "review":
            self._steps.set_state(at.STEP_ITEMS, *audit_flow.items_result(res))
            self._steps.set_state(at.STEP_REVIEW, NOW, at.REVIEW_JUDGING)
            self._show_step(at.STEP_REVIEW, auto=True)
        elif phase == "done":
            self._sync_result_steps(res)
            self._show_step(at.STEP_REVIEW, auto=True)

    def _sync_result_steps(self, res) -> None:
        from bll.inbox import audit_flow

        if res is None:
            return
        self._steps.set_state(at.STEP_ITEMS, *audit_flow.items_result(res))
        self._steps.set_state(at.STEP_REVIEW, *audit_flow.review_result(res))

    def _on_step_picked(self, key: str) -> None:
        self._user_picked = True
        self._show_step(key)

    def _show_step(self, key: str, *, auto: bool = False) -> None:
        """摆那一步的内容：第 1 步是核对报告，第 2、3 步是同一个审单详情只摆那几组。`auto` = 跟着跑的（人点过就不动）。"""
        if auto and self._user_picked:
            return
        self._steps.set_current(key)
        if key == at.STEP_CHECK:
            self._step_stack.setCurrentIndex(0)
        else:
            self._panel.set_sections(key)
            self._step_stack.setCurrentIndex(1)

    def _render_check(self, run) -> None:
        """第 1 步的报告（`orchestrate.report_lines`，同核对页那一份）。对不上的那几条标红；每一条的全文在悬停里（数据）。"""
        from bll.check import orchestrate
        from bll.check.from_files import describe_boxes
        from bll.inbox import audit_flow
        from ui.widgets.line_icons import token_color

        self._check_list.clear()
        report = getattr(run, "report", None)
        if report is None:
            self._check_list.addItem(at.check_failed(getattr(run, "error", "") or ""))
            return
        rows = [f.model_dump() for f in report.findings]
        self._check_rows = rows
        bad = {id(f) for f in audit_flow.problem_findings(report)}
        bad_at = {i for i, f in enumerate(report.findings) if id(f) in bad}
        lines = orchestrate.report_lines(rows, rules=report.checked_rules, tallies=getattr(report, "tallies", []) or [],
                                         scope=describe_boxes(run.boxes), heading=orchestrate.BOX_HEADING,
                                         focus_lines=getattr(run, "focus_lines", []) or [])
        for ln in lines:
            item = QListWidgetItem(str(ln.text))
            idx = int(getattr(ln, "finding", -1))
            if getattr(ln, "kind", "") in ("title", "head"):
                font = QFont(item.font())
                font.setBold(True)
                item.setFont(font)
            if 0 <= idx < len(rows):
                item.setData(Qt.ItemDataRole.UserRole, idx)
                item_data_tip(item, orchestrate.finding_tip(rows[idx]))
                if idx in bad_at:
                    item.setForeground(QBrush(token_color("state.error")))
            elif getattr(ln, "tip", ""):
                item_data_tip(item, ln.tip)
            self._check_list.addItem(item)

    def _open_check_line(self, item) -> None:
        """双击报告里的一条：打开那一条说的那份文件（`locate.plan_for`，同核对页；框里的文件都在本机）。
        2026-12-16 起进右半屏那扇预览窗（用户「双击任何文件以后默认半屏预览」）：PDF 停到那一页、点亮那串字，图片点亮那一块，
        表格 / 文字照样看；CAD 与认不出的照旧交给 CAD 程序 / 电脑上的程序（`activity/file_preview`）。"""
        idx = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not isinstance(idx, int) or not 0 <= idx < len(self._check_rows):
            return
        from activity import file_preview
        from bll.check import orchestrate
        from bll.check.locate import plan_for

        plan = plan_for(self._check_rows[idx], None, cfg=orchestrate.report_cfg())
        if not getattr(plan, "ok", False) or not getattr(plan, "path", ""):
            self._say(str(getattr(plan, "said", "") or ""))
            return
        head = str(getattr(plan, "said", "") or "")
        exec_ = bool(getattr(self, "_exec_dialogs", True))
        parent = self.dialog_parent()
        said = ""
        if plan.kind == "pdf":
            def later(note: str, head=head) -> None:
                self._say(head + note)

            ok, _why, note = file_preview.show_pdf(parent, plan.path, page=plan.page, highlight=plan.highlight,
                                                   rects=plan.rects, exec_=exec_, later=later)
            if ok:
                self._say(head + note)
                return
        elif plan.kind == "image":
            ok, said = file_preview.show_image(parent, plan.path, rects=plan.rects, exec_=exec_)
            if ok:
                self._say(head or said)
                return
        said = file_preview.show_preview(parent, plan.path, exec_=exec_)
        self._say(str(said or head))

    def clear_files(self) -> None:
        self._board.clear()
        self._carry_key = ""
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
            self._carry_key = str(getattr(res, "audit_key", "") or "") or self._carry_key
            self._panel.show_result(res)
            if self._board.phase() == "done":
                self._sync_result_steps(res)    # 跑完之后又交来一份（人点了「重新核对」那一类）：两步那一句跟着换
            said = at.not_taken(self._board.dropped())
            if said:
                self._say(said)               # 超了一次能审的份数、不是客户资料、看不见的：照实说，不悄悄少审
        self._sync_buttons()

    # ---- 审单详情上人填的那几下（2026-12-12，见文件头）

    def _loose_write(self, key: str, action: str, value: str = "") -> str:
        """补答一格（填写 / 确认推断 / 撤回）：按审单键存、当场零模型重算这几份（`actions.write_loose`）。返回那一句。
        页面上摆的不是这几份文件（框里的文件刚换过）就不写、照实说。"""
        from bll.inbox import actions

        shown = self._panel.result()
        if shown is None:
            return ""
        out = actions.write_loose(self._board.ids(), str(getattr(shown, "audit_key", "") or ""), shown, key, action,
                                  value, username=_username())
        return self._loose_apply(out)

    def _loose_fill_many(self, picks) -> str:
        """「是」那扇小窗里保存的几项：{项的键: (值, 具体)}，一次写下（`actions.fill_many_loose`）。返回那一句。"""
        from bll.inbox import actions

        shown = self._panel.result()
        picks = {str(k): v for k, v in dict(picks or {}).items()}
        if shown is None or not picks:
            return ""
        out = actions.fill_many_loose(self._board.ids(), str(getattr(shown, "audit_key", "") or ""), shown, picks,
                                      username=_username())
        return self._loose_apply(out)

    def _loose_apply(self, out) -> str:
        """当场算好的那一份换进 `LooseBoard`（照常发 `changed` 摆上页面），那一句写进页上那一行。"""
        if out.result is not None:
            self._board.put_result(out.result)
        self._say(out.said)
        return out.said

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
                self._carry_key = ""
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
        restart = getattr(self, "_restart_btn", None)
        if restart is not None:
            restart.setEnabled(bool(self._box.paths()) and not self._packing)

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
        return (self._board.is_busy() or bool(self._registering) or self._packing
                or self._check_worker is not None)

    def shutdown(self) -> None:
        worker = self._check_worker
        self._flow_gen += 1                     # 还在路上的第 1 步结果一律不收
        self._stop_check()
        if worker is not None:
            try:
                if worker.isRunning():
                    worker.wait(3000)
            except RuntimeError:
                pass
        self._board.shutdown()


__all__ = ["AuditActivity"]

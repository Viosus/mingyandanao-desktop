"""眼睛泡上的「新建订单文件夹」小窗（2026-10-08 用户：「在眼睛悬浮气泡的功能列表里面加一个新建订单文件夹的
功能，也是小窗口，有放文件的框和几个可填项的文本框。」）。

和整理 / 核对那两个小窗不一样：那两件是**借**页面控件（`eye_dock` 文件头），这一件没有页面可借——资源页的
「新建订单」（原「新建合同号」）是一扇模态对话框，借不出来，而且模态框里放不了文件。所以这里自己摆一块面板，
但**业务一行不另写**：

- 建单走 `bll.store.order_ops.create_order`（与资源页「新建订单」、AI 的 `create_order` 同一个函数，
  订单号的形态、查重、日期格式、撞号翻成人话都在它里面）；
- 放进来的文件走 `bll.sources.importer.import_paths(order_id=新单)`（与资源页拖文件进文件夹同一条路，
  汇总那句由它说）；
- 字段与资源页那扇对话框一样：客户、订单号、项目、下单日期、交货日期；**订单号可以空着**（2026-10-23 只用订单号：
  ERP 里还没开单就没有 JX 号，不再预填 LS 临时号），下单日期预填今天（同那扇对话框），客户有补全。

几条口径：
1. **建单与导入在后台跑**（`upload_tasks.run_task`）：连云库、上传都不许卡界面（卡顿与瘦身那一族）。
   预填（客户名册）也在后台读，读回来摆进补全。
2. **没登录 / 连不上库**：照 `create_order` / `db.connect` 的原因说，不另编。
3. **建成了**：小窗上说一句结果（建了哪个号、放进几份、落到哪儿——导入汇总原样接上），框与各格清空、
   重新预填，好接着建下一单；多一颗「打开文件夹」（真动作：回到主窗口、进这一单的文件夹）。
   壳层收到 `created` 去刷新阶段与首页文件夹（库里多了一单）、并把那句结果写进底栏（小窗关了也看得到）。
4. 字只有名字与结果（铁律 12）：标签是字段名，框只叫「文件」，按钮叫「新建」，不写说明、不挂悬停。
5. 点框弹「选择文件」（离屏用例 `_exec_dialogs = False` 时不弹）；资源页拖来的库里的文件不收
   （那些已经挂在别的单上，新建一单不该顺手把它们挪过来）。

纯文字，无 emoji 无象形字符（铁律 5）。
"""

from __future__ import annotations

from PySide6.QtCore import QStringListModel, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QCompleter,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll import clock, errtext
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.date_field import DateField
from ui.widgets.busy_spinner import BusySpinner
from ui.widgets.check_drop_box import CheckDropBox

#: 小窗标题（`eye_dock._TITLE` 与 `eye_bubbles.BUBBLES` 用同一个名字）
TITLE = "新建订单文件夹"

#: 放文件的框在小窗里至少多高（同 `eye.panel.min_box_height` 那条：框里那张清单是竖向 Ignored，外面不给高度就是 0）
_BOX_MIN_PX = 120


class NewFolderPanel(QWidget):
    """一块面板：文件框 + 五格 + 「新建」。没有页面可借，由 `EyeController` 养着、交给 `EyeDock` 摆。"""

    #: 建成了一单：(order_id, 那一句结果)
    created = Signal(int, str)
    #: 「打开文件夹」：请壳层回到主窗口、进这一单的文件夹
    open_folder = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("eyeNewFolder")
        #: 离屏用例置 False：点框不弹选择文件的窗
        self._exec_dialogs = True
        #: 正在建（后台那一趟没回来）
        self._busy = False
        #: 最近建成的那一单（「打开文件夹」用）
        self._last_oid: int | None = None
        #: 预填那一趟的代次：建成之后重新预填，晚回来的旧一趟不许盖新的
        self._prefill_gen = 0
        #: 壳层注入的上传进度口（同各页面的 `progress_sink` / `progress_done`）
        self.progress_sink = None
        self.progress_done = None

        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(8))

        self._box = CheckDropBox("文件", self)
        self._box.setMinimumHeight(T.px(_BOX_MIN_PX))
        self._box.changed.connect(self._on_box_changed)
        self._box.clicked.connect(self._choose_files)
        self._box.notice.connect(self._say)          # 右键一份文件「另存为…」的结果（2026-10-26）
        # 右键「粘贴」（2026-11-24 所有文件框都能粘贴）：同 Ctrl+V，库里的文件不收（`library_handler` 没设）
        self._box.paste_handler = lambda rows, paths, image: (
            self.paste_image(image) if image is not None else self.paste_files(rows, paths))
        # 双击一行 / 右键「预览」进右半屏那扇预览窗（2026-12-16 用户「双击任何文件以后默认半屏预览」）
        from activity.file_preview import box_handler

        self._box.preview_handler = box_handler(self)
        col.addWidget(self._box, 1)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(T.px(6))
        self._customer = QLineEdit()
        self._customer_model = QStringListModel([], self)
        completer = QCompleter(self._customer_model, self)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._customer.setCompleter(completer)
        self._order_no = QLineEdit()
        self._project = QLineEdit()
        # 两个日期点选（2026-10-12「日期都变成日历选择格式」）：只读、点开月历
        self._order_date = DateField()
        self._delivery = DateField()
        for label, edit, name in (("客户", self._customer, "newFolderCustomer"),
                                  ("订单号", self._order_no, "newFolderOrderNo"),
                                  ("项目", self._project, "newFolderProject"),
                                  ("下单日期", self._order_date, "newFolderOrderDate"),
                                  ("交货日期", self._delivery, "newFolderDelivery")):
            edit.setObjectName(name)
            edit.setAccessibleName(label)
            form.addRow(label, edit)
        # 「不公开」（2026-12-08，`bll/store/order_private.py`）：只给登录了公司账号的人摆（露面时 `_sync_create_btn` 对一遍）
        from bll.widgets import folder_text as _fo

        self._private = QCheckBox(_fo.PRIVATE_CHECK)
        self._private.setObjectName("newFolderPrivate")
        self._private.hide()
        form.addRow("", self._private)
        col.addLayout(form)

        keys = QHBoxLayout()
        keys.setSpacing(T.px(6))
        self._create_btn = QPushButton("新建")
        self._create_btn.setObjectName("newFolderCreate")
        set_btn_role(self._create_btn, "primary")
        self._create_btn.clicked.connect(self._on_create)
        keys.addWidget(self._create_btn)
        self._spinner = BusySpinner(self)
        keys.addWidget(self._spinner)
        keys.addStretch()
        self._open_btn = QPushButton("打开文件夹")
        self._open_btn.setObjectName("newFolderOpen")
        set_btn_role(self._open_btn, "ghost")
        self._open_btn.clicked.connect(self._on_open)
        self._open_btn.hide()
        keys.addWidget(self._open_btn)
        col.addLayout(keys)

        #: 结果那一句（建成了没有、为什么没建成、正在建）——数据 / 结果，闲着时藏着
        self._note = QLabel("")
        self._note.setObjectName("eyeNewFolderNote")
        self._note.setWordWrap(True)
        self._note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._note.hide()
        col.addWidget(self._note)

        wire_button_cursors(self)
        self._reset_fields()

    # ---------------------------------------------------------------- 对外（壳层调）

    def prepare(self) -> None:
        """小窗一打开：后台读客户名册，回来摆进补全。正在建的时候不动。"""
        if self._busy:
            return
        self._start_prefill()

    # ---------------------------------------------------------------- 内部

    def _say(self, text: str) -> None:
        self._note.setText(str(text or ""))
        self._note.setVisible(bool(text))

    def _reset_fields(self) -> None:
        for edit in (self._customer, self._order_no, self._project, self._delivery):
            edit.clear()
        self._order_date.setText(clock.today_str())
        self._private.setChecked(False)

    def _on_box_changed(self) -> None:
        """框里的文件变了：照实摆出来（几份、哪几份）。这一页不读文件，只在建单之后导入。"""
        paths = self._box.paths()
        if paths:
            self._box.set_result(f"{len(paths)} 份文件", [(p, "") for p in paths])

    def paste_files(self, rows: list[dict], paths: list[str]) -> str:
        """小窗里按 Ctrl+V（口径在 `ui/widgets/paste_files`）：从资源管理器复制的本机文件放进框里；
        资源页复制的库里的文件不收（同第 5 条：那些已经挂在别的单上）。正在建的时候不收。"""
        del rows
        if self._busy or not paths:
            return ""
        _n, said = self._box.add_paths(paths)
        self._say(said)
        return said

    def paste_image(self, image) -> str:
        """Ctrl+V 时剪贴板上只有一张图（截图，2026-10-21）：存成一份 PNG 放进框里，建单时同别的文件一起导入。"""
        if self._busy:
            return ""
        from ui.widgets.paste_files import save_image

        path, why = save_image(image)
        if not path:
            self._say(why)
            return why
        return self.paste_files([], [path])

    def _choose_files(self) -> None:
        if not self._exec_dialogs or self._busy:
            return
        from PySide6.QtWidgets import QFileDialog

        paths, _filter = QFileDialog.getOpenFileNames(self, "选择文件")
        if paths:
            _n, said = self._box.add_paths(paths)
            self._say(said)

    def _start_prefill(self) -> None:
        from activity import upload_tasks

        self._prefill_gen += 1
        gen = self._prefill_gen

        def job(conn, _report):
            from bll.store import customer_overview

            return list(customer_overview.customer_choices(conn)), "", True

        def done(payload, _said, ok, _gen=gen):
            if _gen != self._prefill_gen or not ok or payload is None:
                return                   # 读不出就不预填（建的时候连库的原因由建单那一趟说）
            try:
                self._customer_model.setStringList([str(c) for c in payload])
            except RuntimeError:
                pass                     # 面板已经没了（关主窗口时）

        upload_tasks.run_task(self, job, label="正在读客户名册", on_done=done,
                              transfer=False, ask_on_quit=False)

    def _sync_create_btn(self) -> None:
        """「新建」那颗：正在建时灰着；只看标过「信息收集完全」的文件夹的账号也灰着（2026-10-20，`bll/auth/limits.py`——
        建出来是草稿、他自己看不见）。灰着不说为什么（铁律 12）；闸门本身在 `order_ops.create_order`。"""
        from bll.auth import limits

        self._create_btn.setEnabled(not self._busy and not limits.confirmed_only())
        self._private.setVisible(limits.private_applies())

    def showEvent(self, event) -> None:  # noqa: N802
        self._sync_create_btn()          # 登录换人之后再露面要对一遍
        super().showEvent(event)

    def _on_create(self) -> None:
        if self._busy:
            return
        from activity import upload_tasks

        customer = self._customer.text().strip()
        order_no = self._order_no.text().strip()
        project = self._project.text().strip()
        order_date = self._order_date.text().strip()
        delivery = self._delivery.text().strip()
        private = (not self._private.isHidden()) and self._private.isChecked()
        paths = self._box.paths()
        sheets = self._box.sheet_picks()          # 框里每份 Excel 勾了哪几张表（2026-10-21）

        def job(conn, report):
            from bll.formats import sheet_pick
            from bll.sources import importer
            from bll.store.order_ops import create_order

            try:
                oid, no = create_order(conn, customer=customer, order_no=order_no,
                                       project_name=project, order_date=order_date,
                                       delivery_date=delivery, private=private)
            except ValueError as exc:
                return None, errtext.said(exc), False
            said = f"已新建一单（订单号「{no}」）。" if no else "已新建一单（订单号未提供）。"
            if not paths:
                return (oid, no), said, True
            fn = importer.import_paths      # 调用那一刻才取，用例 monkeypatch 得进来
            with sheet_pick.only(sheets):    # 解析料单 / 合同时只读勾上的那几张表
                _results, summary, _parsed = fn(conn, list(paths), customer=customer, order_id=oid,
                                                progress=report)
            return (oid, no), (f"{said}{summary}" if summary else said), True

        self._busy = True
        self._sync_create_btn()
        self._spinner.start()
        self._say("正在新建")
        upload_tasks.run_task(self, job, label="正在新建订单文件夹", on_done=self._on_created)

    def _on_created(self, payload, said: str, ok: bool) -> None:
        try:
            self._busy = False
            self._sync_create_btn()
            self._spinner.stop()
        except RuntimeError:
            return                       # 面板已经没了（关主窗口时）
        if not ok or not payload:
            self._say(said or "没有新建。")
            return
        oid, _no = payload
        self._last_oid = int(oid)
        self._say(said)
        self._open_btn.show()
        # 接着建下一单：框与各格清空、重新读一遍客户名册（这一单的客户可能是新的）
        self._box.clear_files()
        self._reset_fields()
        self._start_prefill()
        self.created.emit(int(oid), said)

    def _on_open(self) -> None:
        if self._last_oid is not None:
            self.open_folder.emit(self._last_oid)

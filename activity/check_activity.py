"""核对页：把要对的单据拖进核对框，框与框之间当场对一遍；发现如实列出（不遮不掩）。

2026-09-11 用户改了这一页的使用逻辑
-----------------------------------
原话：「去掉跑核对按键，把文件拖进核对框1、核对框2进行自动核对，点击核对框可以打开
当前订单文件夹或者选择一个订单文件夹，以选择其中文件，设置一个右上角按钮增加核对框
数量。这一步如果有图片或者cad，最好能先提取其中信息、转成文本形式再进行核对。
这部分最好少用 ai 辅助，能用模块用模块。」

落地成四条：

1. **没有「跑核对」按钮了**。框里文件一变就自动重跑（`_schedule_check`，隔一拍合并
   连续拖入，避免拖三份文件跑三遍）。`run_check()` 这个方法**留着**——补件导入之后
   要重跑库里那一单，AI 的 run_check 工具也走同一条路（`bll/check/from_db.py`）。
2. **点框 = 选文件**：菜单第一项是「从这一单的文件里选（含云端）」——按 `files` 表里的
   记录挑，取件走 `blobs.materialize`，因此不受归档目录对不对得上影响；单号取壳层
   `order_context()` 给的那一单，本页不自己另存单号状态。其余几条走目录：「从本机备份
   文件夹里选」「选别的订单文件夹」「从已链接的客户文件夹里选」「在文件管理器里打开」。
   没锁定单号时如实说并指去接单页，**不猜**（铁律 3）。
3. **右上角「增加核对框」**：想三份四份一起对就加框，两两都会比。
4. **图片与 CAD 先转文字再对**：DXF/DWG 走 `bll/drawings.open_any_drawing` 读图内
   文字与图号（确定性解析，零 AI）；文字版 PDF 读文字层。**扫描件与手绘照片没有可靠
   的自动读取路径**（CLAUDE.md 实测：6 个字段最好只对 1 个），框里如实写明读不出、
   并指去格式页做「识别 + 逐格人工核对」，绝不偷偷叫模型编一份出来。

两套核对并存，互不替换：
- **按框核对**（本页主路，`bll/check/from_files.py`）：只读文件，**不落库**。
- **按库里的单核对**（`bll/check/from_db.py`）：AI 工具、导入后自动重跑、阶段条角标
  都靠它。进本页时先显示它最近一次的结果；一旦框里有了文件，表格换成按框比对的结果。

2026-08-29 按用户反馈补的两条仍然有效：规则列显示中文名（`rule_title`，原始 rule_id
留在 UserRole 里供筛选与追溯）、右键能打开出问题的那份文件（靠 `check_findings.file_id`）。
按框比对的发现**没有库里的主键**，所以「忽略」对它们不适用——界面如实说，不假装忽略了。

2026-09-08 的「订单云文件夹」导入口原样保留（导完自动重跑落到的那一单）。
"""

from __future__ import annotations

import json

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from bll.widgets.theme import T
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.check_drop_box import CheckDropBox
from ui.widgets.hint_bar import HintBar
from ui.widgets.table_menu import install_row_menu

_COLUMNS = ("级别", "规则", "位置", "说明", "期望", "实际")
_SEVERITY_ZH = {"error": "错误", "warning": "提醒", "info": "说明"}
#: 与接单页「导入资料」同一份（`activity/orders_activity._IMPORT_FILTER`）
_IMPORT_FILTER = ("单据与图纸 (*.xls *.xlsx *.pdf *.docx *.dwg *.dxf *.png *.jpg *.jpeg *.bmp)"
                  ";;所有文件 (*.*)")
#: 开页时摆几个框，也是最少留几个（用户说的「核对框1、核对框2」；
#: 少于两个就没有「框对框」这回事了）
_MIN_BOXES = 2
#: 连续拖入合并成一次核对的等待毫秒数。不是业务限值，是「别跑三遍」的手感参数。
_DEBOUNCE_MS = 250


class _RunCheckWorker(QThread):
    """跑核对跑在工作线程：真实数据是 380 张任务单 + 150 行料单，
    十条规则跑下来会卡住界面几秒。本线程不碰任何 Qt 控件（公司 worker 范式）。"""

    done = Signal(object, str)      # (check_run_id | None, 中文人话)

    def __init__(self, order_id: int | None = None, parent=None) -> None:
        super().__init__(parent)
        self._order_id = order_id

    def run(self) -> None:  # noqa: D102
        try:
            from bll.check.from_db import run_check_from_db
            from bll.store import db

            conn = db.connect()
            try:
                run_id, said = run_check_from_db(conn, self._order_id)
            finally:
                conn.close()
            self.done.emit(run_id, said)
        except OSError as e:
            self.done.emit(None, f"打不开数据库：{e}")
        except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[check] 跑核对异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit(None, "跑核对时出错了，请重试；若反复出现请联系管理员")


class _BoxCheckWorker(QThread):
    """按框核对：读文件 + 跑规则。读一份 380 页的任务单要几秒，绝不能卡界面。

    **只读文件，一个字节都不写**（不落库、不归档、不上云）——要留档走导入那条路。
    线程里不碰任何 Qt 控件，结果整包 emit 回主线程。
    """

    done = Signal(object, object, str)   # (boxes | None, CheckReport | None, 中文人话)

    def __init__(self, jobs: list[tuple[str, list[str]]], parent=None) -> None:
        super().__init__(parent)
        self._jobs = jobs

    def run(self) -> None:  # noqa: D102
        try:
            from bll.check.from_files import read_box, run_box_check

            boxes = [read_box(paths, label=label) for label, paths in self._jobs]
            report = run_box_check(boxes)
            self.done.emit(boxes, report, "")
        except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[check] 按框核对异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit(None, None,
                           "读这些文件时出错了，请重试；若反复出现请联系管理员")


class CheckActivity(PageActivity):
    page_key = "check"
    theme_key = "check"
    page_title = "信息核对"

    def _build(self) -> None:
        #: 当前只看哪一级（""=看全部）。AI 跳转与阶段条都通过 apply_params 设它。
        self._filter = ""
        self._severities: list[str] = []
        self._run_worker: _RunCheckWorker | None = None
        self._box_worker: _BoxCheckWorker | None = None
        #: 框里的文件变了但上一次还在跑：跑完再补一次（别丢掉这次改动）
        self._box_rerun_pending = False
        #: 显示已忽略的发现（v0.4.1：右键可忽略，这个开关把它们找回来看）
        self._show_dismissed = False
        #: 表格现在显示的是按框比对的结果还是库里那一次的结果
        self._showing_boxes = False
        #: 上次导入停在哪个目录（同接单页；只是省一次点击，不参与任何判定）
        self._last_import_dir = ""
        #: 测试时置 False：文件对话框与云文件夹菜单只建不弹（模态会把离屏测试卡死）
        self._exec_dialogs = True
        self._boxes: list[CheckDropBox] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        self._filter_hint = QLabel("")
        self._filter_hint.setProperty("class", "infoText")
        head.addWidget(self._filter_hint)
        self._clear_filter_btn = QPushButton("看全部")
        set_btn_role(self._clear_filter_btn, "ghost")
        self._clear_filter_btn.clicked.connect(self._clear_filter)
        self._clear_filter_btn.hide()
        head.addWidget(self._clear_filter_btn)
        self._summary = QLabel("")
        self._summary.setProperty("class", "infoText")
        head.addWidget(self._summary)
        refresh = QPushButton("刷新")
        set_btn_role(refresh, "ghost")
        refresh.setToolTip("重读库里最近一次核对的结果（核对框里的比对是即时的，不用刷新）")
        refresh.clicked.connect(self._refresh_clicked)
        head.addWidget(refresh)
        # 订单云文件夹（2026-09-08 用户第 4 条）：核对页当场补件，不用退回接单页
        self._folder_btn = QPushButton("订单云文件夹")
        set_btn_role(self._folder_btn, "ghost")
        self._folder_btn.setToolTip("把缺的合同、料单、图纸补进当前单：落库、归档到"
                                    "客户/项目/合同号 三层、同时上云；导完自动重跑核对")
        self._folder_btn.clicked.connect(self.show_folder_menu)
        head.addWidget(self._folder_btn)
        self._dismissed_btn = QPushButton("看已忽略")
        set_btn_role(self._dismissed_btn, "muted")
        self._dismissed_btn.setToolTip("忽略过的发现不在列表里，点这里找回来看或恢复")
        self._dismissed_btn.clicked.connect(self._toggle_dismissed)
        head.addWidget(self._dismissed_btn)
        # 右上角「增加核对框」（2026-09-11 用户）：三份四份一起对时两两都比
        self._add_box_btn = QPushButton("增加核对框")
        set_btn_role(self._add_box_btn, "primary")
        self._add_box_btn.setToolTip("再加一个框；框与框之间两两都会比对")
        self._add_box_btn.clicked.connect(lambda: self.add_box())
        head.addWidget(self._add_box_btn)
        layout.addLayout(head)

        #: 框里文件变动后的合并计时器（拖三份文件只跑一次）。**必须建在加框之前**
        #: ——框一建好就连着 changed → _schedule_check，计时器还没有就会炸。
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(_DEBOUNCE_MS)
        self._debounce.timeout.connect(self.run_box_check)

        # 核对框一排（框多了横向滚动，不挤扁）
        self._box_area = QScrollArea()
        self._box_area.setObjectName("checkBoxArea")
        self._box_area.setWidgetResizable(True)
        self._box_area.setFrameShape(QFrame.Shape.NoFrame)
        self._box_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        self._box_row = QHBoxLayout(holder)
        self._box_row.setContentsMargins(0, 0, 0, 0)
        self._box_row.setSpacing(10)
        self._box_row.addStretch()          # 框靠左排，别被拉伸成满屏一个
        self._box_area.setWidget(holder)
        self._box_area.setFixedHeight(T.px(196))
        layout.addWidget(self._box_area)
        for _ in range(_MIN_BOXES):
            self.add_box(quiet=True)

        # 总结（2026-09-11 用户：「核对功能没有出总结，很难一眼看出问题在哪里」）。
        # 摆在发现表**正上方**：一眼看见「错在哪一类、几处、举个例」，不用自己去表里翻。
        # 内容由 bll/check/engine.highlights 归组，数字与措辞全用发现本身带的，一个字不编。
        self._digest = QLabel("")
        self._digest.setProperty("class", "infoText")
        self._digest.setWordWrap(True)
        self._digest.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._digest.hide()                 # 没跑过核对就什么都不说
        layout.addWidget(self._digest)

        self._table = QTableWidget(0, len(_COLUMNS))
        self._table.setHorizontalHeaderLabels(_COLUMNS)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setWordWrap(False)
        mark_table(self._table)
        layout.addWidget(self._table, stretch=1)

        # 右键打开出问题的那份文件（用户反馈第 4 条）
        self._rows: list[dict] = []
        self._menu = install_row_menu(
            self._table, kind="check_finding", label="核对发现",
            row_getter=lambda i: self._rows[i] if 0 <= i < len(self._rows) else None,
            on_ask=self._ask_about, on_result=lambda s: self._hint.setText(s),
            extra=self._extend_menu)
        self._menu.ask_ai.connect(self.ask_ai)

        self._bar = HintBar()
        self._bar.navigate.connect(self.navigate)
        layout.addWidget(self._bar)

        self._hint = QLabel("把要对的单据拖进上面的核对框，放下就自动核对。")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)
        wire_button_cursors(self)

    # ---- 核对框 ----

    def add_box(self, *, quiet: bool = False) -> CheckDropBox:
        """加一个核对框。返回新框（测试与 AI 都可能要拿它）。"""
        box = CheckDropBox(f"核对框 {len(self._boxes) + 1}", self)
        box.changed.connect(self._schedule_check)
        box.clicked.connect(lambda b=box: self.show_box_menu(b))
        self._boxes.append(box)
        # 插在末尾那根 stretch 之前——直接 addWidget 会排到 stretch 后面，看着像没加上
        self._box_row.insertWidget(self._box_row.count() - 1, box)
        wire_button_cursors(box)
        if not quiet:
            self._hint.setText(f"已加到 {len(self._boxes)} 个核对框；"
                               "框与框之间两两都会比对。")
        return box

    def remove_box(self, box: CheckDropBox) -> str:
        """去掉一个框。**至少留两个**——少于两个就没有「框对框」这回事了。"""
        if len(self._boxes) <= _MIN_BOXES:
            said = f"至少要留 {_MIN_BOXES} 个核对框，不能再少了。"
            self._hint.setText(said)
            return said
        self._boxes.remove(box)
        self._box_row.removeWidget(box)
        box.setParent(None)
        box.deleteLater()
        for i, b in enumerate(self._boxes, start=1):
            b.set_title(f"核对框 {i}")
        self._schedule_check()
        said = f"已去掉一个框，现在有 {len(self._boxes)} 个。"
        self._hint.setText(said)
        return said

    def box_paths(self) -> list[list[str]]:
        return [b.paths() for b in self._boxes]

    def _refresh_clicked(self) -> None:
        """「刷新」= 回到库里那一次的结果。框里有东西时顺手再比一遍。"""
        self._showing_boxes = False
        self.refresh()
        if any(b.paths() for b in self._boxes):
            self._schedule_check()

    def _schedule_check(self) -> None:
        """框里的文件变了：隔一拍再跑，把连续拖入合并成一次。"""
        self._debounce.start()

    def run_box_check(self) -> str:
        """按框核对一次。返回中文人话（AI 走这条路时这句会回灌给模型）。"""
        jobs = [(b.title(), b.paths()) for b in self._boxes if b.paths()]
        if not jobs:
            self._showing_boxes = False
            self._hint.setText("核对框都是空的。把要对的单据拖进框里，放下就自动核对。")
            self.refresh()
            return "核对框都是空的，没有可核对的文件。"
        if self._box_worker is not None:
            self._box_rerun_pending = True     # 上一次还在跑，跑完再补一次，不丢这次改动
            return "上一次按框核对还在跑，等它跑完会自动再对一遍。"
        for b in self._boxes:
            if b.paths():
                b.show_reading()
        self._hint.setText("正在读这些文件并逐项比对…")
        self._box_worker = _BoxCheckWorker(jobs, self)
        self._box_worker.done.connect(self._on_box_checked)
        self._box_worker.finished.connect(self._clear_box_worker)
        self._box_worker.start()
        return "已开始按核对框比对，比完会在下面列出结果。"

    def _clear_box_worker(self) -> None:
        self._box_worker = None
        if self._box_rerun_pending:
            self._box_rerun_pending = False
            self._schedule_check()

    def _on_box_checked(self, boxes, report, error: str) -> None:
        if report is None:
            self._hint.setText(error or "按框核对没有出结果。")
            return
        from bll.check.from_files import describe_boxes

        filled = [b for b in boxes if b.files]
        for widget in self._boxes:
            box = next((b for b in boxes if b.label == widget.title()), None)
            if box is None:
                continue
            widget.set_result(box.summary_text(),
                              [(f.name, f.note) for f in box.files])

        self._showing_boxes = True
        self._show_findings([f.model_dump() for f in report.findings])
        self._summary.setText(f"按框核对 · {len(filled)} 个框 · "
                              + ("通过" if report.passed else "未通过"))
        self._summary.setToolTip("这一次用的是：" + describe_boxes(boxes))
        # **不落库**要说在明处：人会拿这一页当台账，得知道这些发现关页就没了
        self._hint.setText(
            f"{report.summary}这一次用的是：{describe_boxes(boxes)}"
            "　（按框比对是即时的，不写进数据库；要留档请用「订单云文件夹」导入这一单。）")
        self._bar.hide()

    # ---- 点框：从哪儿选文件 ----

    def show_box_menu(self, box: CheckDropBox | None = None):
        """点了某个框：给「从哪儿选文件」的选项。返回菜单（测试查项目用）。

        `box=None` 时用第一个框——`main.py --selftest` 的菜单闸门要能零参数把这个菜单
        **真的 exec 一遍**（Win7 那次「点了没反应」就是栽在模态菜单从没被真正调用过，
        见 main.py 的 `_selftest_menus`）。
        """
        from PySide6.QtWidgets import QMenu

        box = box or self._boxes[0]
        ctx = self.order_context()
        has_order = ctx.get("order_id") is not None
        menu = QMenu(self)
        # 排在最前：按**库里**这一单名下的文件挑，只在云端的也拉得回来。
        # 2026-09-11 用户报「核对功能没法从云数据库里拉文件」——查实核对页从头到尾没有
        # 一行走云端，三条挑文件的路全是在本机目录里翻，而真库 79 份文件里 78 份
        # 本机根本没有实体（都在 OSS 上）。别的路照旧留着，它们各有各的用处。
        act = menu.addAction("从这一单的文件里选（含云端）")
        act.setEnabled(has_order)
        act.setToolTip("按库里这一单名下的文件挑；只在云端的会先拉回本机再读"
                       if has_order else "还没锁定合同号——先到接单页锁定这一单")
        act.triggered.connect(lambda _=False: self._pick_from_order_files(box))
        act = menu.addAction("从本机备份文件夹里选")
        act.setEnabled(has_order)
        act.setToolTip("打开这一单的归档文件夹（客户/项目/合同号 三层）挑文件"
                       if has_order else "还没锁定合同号——先到接单页锁定这一单")
        act.triggered.connect(lambda _=False: self._pick_from_order_folder(box))
        for text, handler, tip in (
                ("选择一个订单文件夹…", self._pick_from_any_folder,
                 "换一个订单文件夹，从里面挑要对的文件"),
                ("整个文件夹都放进来…", self._pick_whole_folder,
                 "选一个文件夹，把里面认得出的单据一次全收进这个框"),
                ("从已链接的客户文件夹里选", self._pick_from_sources,
                 "从设置页链接过的客户资料文件夹里挑")):
            a = menu.addAction(text)
            a.setToolTip(tip)
            a.triggered.connect(lambda _=False, h=handler, b=box: h(b))
        menu.addSeparator()
        a = menu.addAction("在文件管理器里打开当前单文件夹")
        a.setEnabled(has_order)
        a.triggered.connect(lambda _=False: self._open_order_folder())
        a = menu.addAction("清空这个框")
        a.setEnabled(bool(box.paths()))
        a.triggered.connect(lambda _=False, b=box: b.clear_files())
        a = menu.addAction("去掉这个框")
        a.setEnabled(len(self._boxes) > _MIN_BOXES)
        a.triggered.connect(lambda _=False, b=box: self.remove_box(b))
        if self._exec_dialogs:
            menu.exec(box.mapToGlobal(box.rect().bottomLeft()))
        return menu

    def order_folder(self) -> tuple[str, str]:
        """当前单的归档文件夹。返回 (目录, 拿不到时的中文原因)。**不猜是哪一单**。"""
        from bll.files_open import order_folder_of

        ctx = self.order_context()
        if ctx.get("order_id") is None:
            return "", ("还没锁定合同号，不知道该打开哪一单的文件夹。"
                        "先到接单页在检索栏填上合同号（或点某一行订单），再回来选。")
        folder, why = order_folder_of({"order_id": ctx.get("order_id")})
        return folder, why

    def _pick_from_order_folder(self, box: CheckDropBox) -> str:
        folder, why = self.order_folder()
        if not folder:
            self._hint.setText(why)
            # 「去接单页」只在**真的没锁定单**时给，判据是上下文里的 order_id，
            # **不是**去 why 里搜文案（2026-09-11 审出来的）。原先写的是
            # `if "还没锁定合同号" in why`，而 why 有两个产地：这里第 400 行那句，
            # 和跨模块的 `files_open.order_folder_of`。哪天谁把措辞改一个字
            # （当天就有一轮「单号」→「合同号」扫过这个文件 5 处），`in` 就静默不成立，
            # 按钮无声消失——不报错、不红测试，正是本项目最忌讳的那种失败。
            if self.order_context().get("order_id") is None:
                self._bar.show_hint(why, action="去接单页", page="orders", kind="warn")
            return why
        return self._pick_files(box, folder)

    def _pick_from_any_folder(self, box: CheckDropBox) -> str:
        return self._pick_files(box, self._last_import_dir)

    def order_file_rows(self) -> list[dict]:
        """当前单名下、**库里**登记的单据文件（不含导出产物与台账）。

        认的是 `files` 表而不是某个目录——这条路因此不受「归档目录对不上」影响
        （改过客户名/项目名、换号没搬目录、数据盘从 D 换到 E 都一样），
        也是唯一一条能看见**只在云端**那些文件的路。
        """
        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            return []
        from bll.store import blobs, db
        from bll.store.customer_overview import DOC_KIND_ZH

        try:
            conn = db.connect()
        except OSError:
            return []
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT id, src_path, archive_path, oss_key, kind, doc_kind"
                " FROM files WHERE order_id = ? AND doc_kind NOT IN ('export', 'ledger')"
                " ORDER BY id", (int(oid),))]
        finally:
            conn.close()
        from pathlib import Path

        for r in rows:
            raw = str(r.get("archive_path") or r.get("src_path") or "")
            r["name"] = Path(raw.replace("\\", "/")).name or "（无文件名）"
            r["kind_zh"] = DOC_KIND_ZH.get(str(r.get("doc_kind") or ""),
                                           str(r.get("doc_kind") or "")) or "未分类"
            # 「在哪儿」分三种说法（2026-09-12 取件改成云端为真之后）：
            # 本机缓存 = 已经取回来过、点了马上能用；本机备份 = 导入时留的那一份；
            # 云端 = 要现取。**这只是给人看的标注**，真取件一律走 blobs.materialize。
            r["cached"] = blobs.is_cached(r)
            r["backup"] = bool(next((p for p in (r.get("archive_path"), r.get("src_path"))
                                     if p and Path(str(p)).is_file()), None))
            r["local"] = r["cached"] or r["backup"]
        return rows

    def _pick_from_order_files(self, box: CheckDropBox) -> str:
        """「从这一单的文件里选（含云端）」：按库里的记录挑，只在云端的先拉回来再读。"""
        from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel,
                                       QListWidget, QVBoxLayout)

        ctx = self.order_context()
        no = str(ctx.get("order_no") or "")
        if ctx.get("order_id") is None:
            said = ("还没锁定合同号，不知道该看哪一单的文件。"
                    "先到接单页在检索栏填上合同号（或点某一行订单），再回来选。")
            self._hint.setText(said)
            return said
        rows = self.order_file_rows()
        if not rows:
            said = (f"合同号「{no}」名下库里还没有登记任何单据文件。"
                    "先在接单页把文件导进来，或用下面那几条从文件夹里挑。")
            self._hint.setText(said)
            return said
        if not self._exec_dialogs:
            return f"{len(rows)} 份可选。"

        dlg = QDialog(self)
        dlg.setWindowTitle(f"从这一单的文件里选（放进「{box.title()}」）")
        v = QVBoxLayout(dlg)
        n_cloud = sum(1 for r in rows if not r["local"])
        tail = f"，其中 {n_cloud} 份本机没有、要从云端拉回来" if n_cloud else ""
        v.addWidget(QLabel(f"合同号「{no}」名下共 {len(rows)} 份{tail}。可多选："))
        lst = QListWidget()
        lst.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        for r in rows:
            if r["cached"]:
                where = "本机缓存"
            elif r.get("oss_key"):
                where = "云端"
            elif r["backup"]:
                where = "本机备份（还没上云）"
            else:
                where = "找不到实体"
            lst.addItem(f"{r['kind_zh']}　{r['name']}　（{where}）")
        lst.setCurrentRow(0)
        v.addWidget(lst)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("放进核对框")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        v.addWidget(buttons)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            self._hint.setText("没有选择文件。")
            return "没有选择文件。"
        picked = [rows[i.row()] for i in lst.selectedIndexes()]
        if not picked:
            self._hint.setText("没有选择文件。")
            return "没有选择文件。"
        return self._take_order_files(box, picked)

    def _take_order_files(self, box: CheckDropBox, rows: list[dict]) -> str:
        """把库里选中的这几份文件拉到本机再放进框。拉不回来的**如实点名**（铁律 3）。"""
        from bll.store import blobs, db

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，取不了文件：{exc}"
            self._hint.setText(said)
            return said
        paths: list[str] = []
        failed: list[str] = []
        try:
            for r in rows:
                try:
                    local, why = blobs.ensure_local(conn, r)
                except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
                    import sys

                    print(f"[check] 取文件失败 {r.get('id')}: {exc!r}", file=sys.stderr, flush=True)
                    local, why = "", "取这份文件时出错了，请重试"
                if local:
                    paths.append(local)
                else:
                    failed.append(f"{r['name']}（{why or '找不到实体'}）")
        finally:
            conn.close()
        if not paths:
            said = "选中的文件一份都没取回来：" + "；".join(failed)
            self._hint.setText(said)
            return said
        said = self._take(box, paths)
        if failed:
            said += f"　另有 {len(failed)} 份没取回来：" + "；".join(failed)
            self._hint.setText(said)
        return said

    def _pick_files(self, box: CheckDropBox, start_dir: str) -> str:
        from PySide6.QtWidgets import QFileDialog

        if not self._exec_dialogs:
            return ""
        paths, _flt = QFileDialog.getOpenFileNames(
            self, f"选择要放进「{box.title()}」的文件", start_dir, _IMPORT_FILTER)
        if not paths:
            self._hint.setText("没有选择文件。")
            return "没有选择文件。"
        from pathlib import Path

        self._last_import_dir = str(Path(paths[0]).parent)
        return self._take(box, paths)

    def _pick_whole_folder(self, box: CheckDropBox) -> str:
        from PySide6.QtWidgets import QFileDialog

        if not self._exec_dialogs:
            return ""
        folder = QFileDialog.getExistingDirectory(
            self, f"选一个文件夹放进「{box.title()}」", self._last_import_dir)
        if not folder:
            self._hint.setText("没有选择文件夹。")
            return "没有选择文件夹。"
        self._last_import_dir = folder
        return self._take(box, [folder])

    def _pick_from_sources(self, box: CheckDropBox) -> str:
        from ui.widgets.file_drop import SourcePicker

        if not self._exec_dialogs:
            return ""
        dialog = SourcePicker(self)
        if dialog.exec() and dialog.picked():
            return self._take(box, dialog.picked())
        self._hint.setText("没有选择文件。")
        return "没有选择文件。"

    def _take(self, box: CheckDropBox, paths: list[str]) -> str:
        _n, said = box.add_paths(paths)
        self._hint.setText(said)
        return said

    # ---- 跑库里那一单的核对（补件之后用；AI 的 run_check 工具走 bll 同一条路） ----

    def run_check(self, order_id: int | None = None) -> str:
        """发起一次**按库里那一单**的核对。返回中文人话——AI 走这条路时会回灌给模型。

        页面上已经没有「跑核对」按钮了（2026-09-11 用户），但这条路留着：
        「订单云文件夹」补件之后必须重跑，不重跑界面上还是补件之前的发现。
        跑在工作线程里，所以这里只返回「已开始」，**不假装同步完成**（铁律 3）。
        """
        if self._run_worker is not None:
            return "上一次核对还在跑，等它跑完再来。"
        self._hint.setText("正在重新核对这一单：先补任务单归属，再逐条跑规则。")
        self._run_worker = _RunCheckWorker(order_id, self)
        self._run_worker.done.connect(self._on_checked)
        self._run_worker.finished.connect(self._clear_run_worker)
        self._run_worker.start()
        return "已开始重新核对，跑完会在核对页列出结果。"

    def _clear_run_worker(self) -> None:
        self._run_worker = None

    # ---- 订单云文件夹（2026-09-08 用户第 4 条） ----

    def show_folder_menu(self):
        """「订单云文件夹」的选项。没锁定单号时不弹菜单，如实说并指路（铁律 3）。"""
        from PySide6.QtWidgets import QMenu

        ctx = self.order_context()
        if ctx.get("order_id") is None:
            said = ("还没锁定合同号，不知道该把文件导到哪一单。"
                    "先到接单页在检索栏填上合同号（或点某一行订单），再回来导。")
            self._hint.setText(said)
            self._bar.show_hint(said, action="去接单页", page="orders", kind="warn")
            return None
        # 手工 QMenu，不用 setMenu（Qt 会画三角箭头，违反铁律 5；同接单页「导入资料」）
        menu = QMenu(self)
        for text, handler in (
                ("导入文件到这一单", self._import_from_disk),
                ("从已链接的客户文件夹里选", self._import_from_sources),
                ("打开这一单的文件夹", self._open_order_folder)):
            act = menu.addAction(text)
            act.triggered.connect(lambda _=False, h=handler: h())
        if self._exec_dialogs:
            menu.exec(self._folder_btn.mapToGlobal(
                self._folder_btn.rect().bottomLeft()))
        return menu

    def _import_from_disk(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        if not self._exec_dialogs:
            return
        paths, _flt = QFileDialog.getOpenFileNames(
            self, "选择要补进这一单的资料", self._last_import_dir, _IMPORT_FILTER)
        if not paths:
            self._hint.setText("没有选择文件。")
            return
        from pathlib import Path

        self._last_import_dir = str(Path(paths[0]).parent)
        self.import_paths(paths)

    def _import_from_sources(self) -> None:
        from ui.widgets.file_drop import SourcePicker

        if not self._exec_dialogs:
            return
        dialog = SourcePicker(self)
        if dialog.exec() and dialog.picked():
            self.import_paths(dialog.picked())
        else:
            self._hint.setText("没有选择文件。")

    def _open_order_folder(self) -> str:
        """打开当前单的归档文件夹（客户/项目/单号 那一层）。返回中文结果。"""
        from bll.files_open import open_order_folder

        ctx = self.order_context()
        _ok, said = open_order_folder({"order_id": ctx.get("order_id")})
        self._hint.setText(said)
        return said

    def import_paths(self, paths: list[str]) -> str:
        """把文件导进当前单（与接单页同一条路），导完重跑核对。返回中文结果。

        重跑是要紧的一步：补了件不重跑，界面上还是补件之前的发现，人会以为没修好。

        **重跑的是文件真正落到的那一单**（2026-09-08 审出来的）：合同不认传进去的 order_id，
        它按合同上的合同号自己找单（`importer._import_contract`，口径 5），而 ERPF 自建单的
        单号是 JX / LS 号，与纸面合同号不是一个号段——所以导合同十有八九落在另一张单上。
        照着当前单号盲目重跑，等于对一张什么都没收到的单跑核对，还报「补件成功」。
        """
        from bll.sources.importer import import_paths as do_import, landed_orders
        from bll.store import db

        ctx = self.order_context()
        oid = ctx.get("order_id")
        if oid is None:
            said = "还没锁定合同号，先到接单页锁定这一单再导。"
            self._hint.setText(said)
            return said
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{exc}"
            self._hint.setText(said)
            return said
        try:
            res, said, parsed_any = do_import(
                conn, paths, customer=str(ctx.get("customer") or ""),
                order_id=int(oid), order_no=str(ctx.get("order_no") or ""))
        finally:
            conn.close()
        self._hint.setText(said)
        self.notify_stage_changed()
        if parsed_any:
            # 只跑收到了单据的那一单，别把全库再跑一次；合同另落一单时跑的是它落到的那一单
            landed = landed_orders(res)
            target = int(oid) if int(oid) in landed else (landed[0] if landed else int(oid))
            said += " " + self.run_check(target)
            self._hint.setText(said)
        else:
            self._bar.show_hint("这批文件没有解析出可核对的内容（只登记了档案）。",
                                kind="warn")
        return said

    def _on_checked(self, run_id, said: str) -> None:
        self._showing_boxes = False
        self.refresh()
        self._hint.setText(said)
        self.notify_stage_changed()

    # ---- 表格 ----

    def refresh(self) -> None:
        """读库里最近一次核对的结果。按框比对正显示着时不动表格（别把结果冲掉）。"""
        if self._showing_boxes:
            return
        try:
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            run = conn.execute(
                "SELECT id, started_at, passed, summary, checked_rules_json,"
                " inputs_json FROM check_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if run is None:
                self._hint.setText("")
                self._bar.show_hint(
                    "还没有核对记录。把要对的单据拖进上面的核对框，放下就自动核对；"
                    "也可以先把单据导进某一单再核对。",
                    action="去导入单据", page="chat", params={"focus": "import"})
                self._table.setRowCount(0)
                self._rows = []
                self._severities = []
                return
            wanted = 1 if self._show_dismissed else 0
            findings = conn.execute(
                "SELECT id, file_id, severity, rule_id, where_text, message,"
                " expected, actual"
                " FROM check_findings WHERE check_run_id = ? AND dismissed = ?"
                " ORDER BY CASE severity WHEN 'error' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, id",
                (run["id"], wanted),
            ).fetchall()
            n_dismissed = conn.execute(
                "SELECT COUNT(*) FROM check_findings WHERE check_run_id = ?"
                " AND dismissed = 1", (run["id"],)).fetchone()[0]
        finally:
            conn.close()

        from bll.check.rules import rule_title

        rules = json.loads(run["checked_rules_json"] or "[]")
        verdict = "通过" if run["passed"] else "未通过"
        # 汇总行也把规则名翻成中文列出来（第 9 条：不知道触发了什么规则）
        names = "、".join(rule_title(r) for r in rules[:6])
        more = f" 等 {len(rules)} 条" if len(rules) > 6 else ""
        self._summary.setText(
            f"{run['started_at']} · 核对 {len(rules)} 条规则 · {verdict}")
        # tooltip 两段：查了什么规则（第 9 条那层）+ 拿什么单据跑的（输入清单）。
        # **追加不替换**——规则名那半是先交付的功能。
        tip = f"这一次查了：{names}{more}" if names else ""
        tip_inputs = self._describe_run_inputs(run)
        if tip_inputs:
            tip = f"{tip}{chr(10)}{tip_inputs}" if tip else tip_inputs
        self._summary.setToolTip(tip)

        self._show_findings([dict(f) for f in findings])
        if self._show_dismissed:
            self._hint.setText(f"这里是被忽略的 {len(findings)} 条发现——"
                               "右键可以恢复显示。" if findings
                               else "没有被忽略的发现。")
        else:
            base = run["summary"] or (f"共 {len(findings)} 条发现。" if findings
                                      else "全部规则通过，无发现。")
            if n_dismissed:
                base += f"　另有 {n_dismissed} 条已忽略（点「看已忽略」查看）。"
            self._hint.setText(base)

    def _show_findings(self, rows: list[dict]) -> None:
        """把一批发现摆进表格，并在表上方出一段总结。
        按框比对与按库核对共用这一份（列与总结的口径都只有一份）。"""
        from bll.check.rules import rule_desc, rule_title

        self._fill_digest(rows)
        self._rows = rows
        self._table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            rid = str(row.get("rule_id") or "")
            values = (
                _SEVERITY_ZH.get(row.get("severity"), row.get("severity") or ""),
                rule_title(rid),
                row.get("where_text", row.get("where", "")),
                row.get("message", ""), row.get("expected", ""), row.get("actual", ""),
            )
            for c, value in enumerate(values):
                item = QTableWidgetItem(str(value if value is not None else ""))
                if c == 1:
                    # 中文给人看，原 id 留在数据里供筛选与追溯
                    item.setData(Qt.ItemDataRole.UserRole, rid)
                    desc = rule_desc(rid)
                    item.setToolTip(f"{desc}（规则 {rid}）" if desc else f"规则 {rid}")
                self._table.setItem(r, c, item)
        self._table.resizeColumnsToContents()
        self._severities = [str(row.get("severity") or "") for row in rows]
        if self._filter:
            self._apply_filter()

    @staticmethod
    def _describe_run_inputs(run) -> str:
        """把这次核对的输入清单翻成中文（「没查出问题」很可能只是没喂进去）。"""
        from bll.check.from_db import describe_inputs

        try:
            inputs = json.loads(run["inputs_json"] or "[]")
        except (ValueError, TypeError, KeyError, IndexError):
            return ""
        if not isinstance(inputs, dict) or not inputs:
            return "这条记录没有留下输入清单（v0.3 之前跑的）。"
        return f"这一次用的是：{describe_inputs(inputs)}"

    def _toggle_dismissed(self) -> None:
        self._show_dismissed = not self._show_dismissed
        self._dismissed_btn.setText("回到未忽略" if self._show_dismissed else "看已忽略")
        if self._showing_boxes:
            # 按框比对的发现不落库，没有「已忽略」这回事。如实说，不假装切过去了。
            self._showing_boxes = False
            self._hint.setText("按框比对的发现不写进数据库，也就没有「已忽略」一说；"
                               "下面显示的是库里最近一次核对的结果。")
        self.refresh()

    def _extend_menu(self, menu, rows: list[dict]) -> None:
        """右键补「忽略/恢复」（v0.4.1 用户拍板：右键错误和提醒就能有选项）。

        按框比对的发现没有库里的主键，忽略无从谈起——那种情况**不加这两项**，
        免得点了之后弹一句「没有带出主键」（铁律 6：别把内部术语甩给用户）。
        """
        if not rows or not any(r.get("id") is not None for r in rows):
            return
        menu.addSeparator()
        zh = {"error": "错误", "warning": "提醒", "info": "说明"}
        kinds = "、".join(sorted({zh.get(str(r.get("severity")), "发现")
                                  for r in rows}))
        if self._show_dismissed:
            menu.addAction(f"恢复这 {len(rows)} 条的显示" if len(rows) > 1
                           else "恢复显示",
                           lambda: self._dismiss_rows(rows, restore=True))
        else:
            act = menu.addAction(f"忽略这 {len(rows)} 条{kinds}" if len(rows) > 1
                                 else f"忽略这条{kinds}",
                                 lambda: self._dismiss_rows(rows, restore=False))
            act.setToolTip("忽略后重跑核对也不再列出；「看已忽略」里随时能恢复")

    def _dismiss_rows(self, rows: list[dict], *, restore: bool) -> None:
        from bll.check.dismiss import dismiss_findings, restore_findings
        from bll.store import db

        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        if not ids:
            self._hint.setText("这些行没有带出主键，忽略不了。")
            return
        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            said = (restore_findings if restore else dismiss_findings)(conn, ids)
        finally:
            conn.close()
        self.refresh()
        self.notify_stage_changed()      # 角标里的错误数会变
        self._hint.setText(said)

    def _fill_digest(self, rows: list[dict]) -> None:
        """表格上方那段总结：先一句结论，再逐类列「哪一类、几处、举个例」。

        全通过时也要说一句——「跑完了、没问题」和「根本没跑」在界面上必须分得出来。
        """
        from bll.check.engine import highlights

        n_err = sum(1 for r in rows if str(r.get("severity") or "") == "error")
        n_warn = sum(1 for r in rows if str(r.get("severity") or "") == "warning")
        if not rows:
            self._digest.setText("总结：这一次没有发现问题。")
            self._digest.show()
            return
        counts = "、".join(p for p in (f"{n_err} 处错误" if n_err else "",
                                      f"{n_warn} 处提醒" if n_warn else "") if p)
        lines = [f"总结：{counts or f'{len(rows)} 处说明'}，最集中的几类——"]
        lines += [f"　· {line}" for line in highlights(rows)]
        self._digest.setText(chr(10).join(lines))
        self._digest.show()

    def _ask_about(self, rows: list[dict]) -> str:
        """「问 AI」的问句：用中文规则名，别把英文 id 甩给用户看。"""
        from bll.check.rules import rule_title

        names = []
        for row in rows[:3]:
            name = rule_title(str(row.get("rule_id") or ""))
            if name and name not in names:
                names.append(name)
        where = str(rows[0].get("where_text") or rows[0].get("where") or "").strip()
        head = "、".join(names) or "这几条核对发现"
        tail = f"（位置：{where}）" if where else ""
        return f"核对里的「{head}」{tail}是什么意思？我该怎么处理？"

    # ---- 定位（AI 跳转与阶段条都走这里） ----

    def apply_params(self, params: dict) -> str:
        """按级别过滤并定位。返回中文人话——AI 跳转后这句会回灌给模型。"""
        severity = str(params.get("severity") or "").strip()
        if severity and severity not in _SEVERITY_ZH:
            # 认不出的级别不静默忽略，也不猜（铁律 3）
            return f"「{severity}」不是有效的级别，核对页只认错误、提醒、说明三级。"

        self._filter = severity
        # focus=errors 是阶段条的口径，等同于只看错误
        if not severity and str(params.get("focus") or "") == "errors":
            self._filter = "error"
        self._apply_filter()

        total = len(self._severities)
        if not total:
            return "已打开核对页，但还没有核对结果——把要对的单据拖进核对框就会自动核对。"
        if not self._filter:
            return f"已打开核对页，共 {total} 条发现都列在这里。"
        shown = sum(1 for s in self._severities if s == self._filter)
        zh = _SEVERITY_ZH.get(self._filter, self._filter)
        if not shown:
            return f"已打开核对页；这一次没有{zh}级的发现，{total} 条其他发现仍列着。"
        return f"已打开核对页，已筛出 {shown} 条{zh}（共 {total} 条发现）。"

    def _apply_filter(self) -> None:
        """按当前级别隐藏不相干的行（不动数据，只动可见性）。"""
        for r, sev in enumerate(self._severities):
            self._table.setRowHidden(r, bool(self._filter) and sev != self._filter)
        self._filter_hint.setText(
            f"当前只看「{_SEVERITY_ZH.get(self._filter, self._filter)}」——点「看全部」恢复"
            if self._filter else "")
        self._clear_filter_btn.setVisible(bool(self._filter))
        if self._filter:
            for r, sev in enumerate(self._severities):
                if sev == self._filter:
                    self._table.scrollToItem(self._table.item(r, 0))
                    self._table.selectRow(r)
                    break

    def _clear_filter(self) -> None:
        self._filter = ""
        self._apply_filter()

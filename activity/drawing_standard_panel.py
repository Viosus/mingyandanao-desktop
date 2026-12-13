"""设置页「绘图标准」那一组：这家公司画玻璃加工图的那套规矩，在这里看、逐项改（2026-12-02，手画图转绘 CAD；
2026-12-10 起对内 / 对外两份标准，顶上「哪一份」下拉切换）。

用户：「绘制的标准我会发给你，先按照我给你的来，以后会有公司需要以其他标准绘制，所以要留一个口子给公司管理。」
拍板：标准只属于那一家，存它自己的公司库（「AI 规矩」里程序执行的规则，`bll/dwg/draw/company.py`），
公司自己在这一组里逐项改；对内（`drawing-standard`）与对外（`drawing-standard-out`）各自独立交版、审核、回滚。

摆什么
------
- 顶上一行「哪一份」下拉（对内标准 / 对外标准）：切换时各自的没保存改动都留着；还没读过的那一份后台现读。
- 上半：现用的是哪一版、谁交的、什么时候（一份都没有写「未提供」）；有等审的改法时多一行「待确认」。
  键：新建（从中性基线起一份，对外那一份从公共格式起）、从文件导入、导出、历史（列每一版、能回滚）、保存——键上的名字不带省略号
  （护栏把「…」当句读，露着的键上不许有）。
- 下半（手上有一份标准时才摆）：左边分组，中间这一组的每一格（名字 + 控件，照 `standard.FIELDS` 生成），
  右边一张示例图——参数（`bll/dwg/draw/examples.py`）+ 眼前这份标准现画的真文档，改一格等 `REDRAW_MS` 重画。

口径（别退回去）
----------------
- **这里一件判据都不写**：哪几格、敲的字读成什么值、落不落、五金预设怎么加减，全在 `bll/dwg/draw/standard_form.py`；
  值对不对只问 `standard.problems`。改一格值不对就不落，那一句写在设置页底下那一行（`said`），眼前这份不变；
  失焦时这一格摆回眼前这份里的值。
- **连库都在后台**（设置页的 `_run_job`）：读现状、保存、读历史、回滚。测试缝只有 `upload_tasks.SYNC`。
  保存 = `company.save`：有「审核确认」的当场生效，没有的停在待确认，由它自己判；回滚要「审核确认」，由
  `rules.store.rollback` 自己判。
- **没保存的改动不丢**：换到别的组再回来，眼前这份照旧（重读只在没改动时换成库里的那一版）；退出时壳层问一句
  （设置页的 `unsaved_reason`）；「新建」「从文件导入」要顶掉没保存的改动时先问。
  连的公司库换了（换了账号）时手上这一份是上一家的：丢掉并说一句——一家的标准不带到另一家。
- 界面上只有名字、数据、结果（铁律 12）：键与标签就是名字，灰字是数据，结果一句写进设置页底下那一行。
- 示例图画的是真文档（`draw.to_doc`），不另写一套几何；画不出来时预览空着，下面那一行写原因（标准里空着哪一样）。
"""

from __future__ import annotations

import copy
import logging
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll import errtext
from bll.dwg.draw import company, examples, standard
from bll.dwg.draw import standard_form as form
from bll.widgets.theme import T
from ui.styles.loader import mark_panel, mark_table, set_btn_role, wire_button_cursors
from ui.widgets.brain.choice_chips import FlowLayout
from ui.widgets.cad_preview import CadPreview
from ui.widgets.nav_rail import NavRail
from ui.widgets.note_line import NoteLine
from ui.widgets.tips import item_data_tip

log = logging.getLogger(__name__)

#: 改一格之后等多久重画示例图（连着敲几个字只画最后那一下；界面节拍，不是业务限值）
REDRAW_MS = 150
#: 设置页 `_run_job` 里这一组的活共用的那一把（读现状、保存、读历史、回滚不并着跑）
JOB_KEY = "drawing_std"
#: 一格一行时名字那一列至少多宽、多行文字那一格多高（界面尺寸，随字号缩放）
_LABEL_W = 56
_LINES_H = 104
#: 格子那一栏至少多宽多高、示例图至少多大；这一组多宽起格子与示例图左右并排
_FORM_MIN_W = 360
_FORM_MIN_H = 240
_PREVIEW_MIN = 240
_WIDE_FROM = 820

BUSY = "上一次还没做完。"
READ_FAILED = "读绘图标准时出错了。"
READ_TROUBLE = "读不出绘图标准：{why}"
SAVE_FAILED = "保存绘图标准时出错了。"
ROLLBACK_FAILED = "回滚绘图标准时出错了。"
NO_STANDARD = "还没有绘图标准。"
NO_HISTORY = "还没有历史版本。"
NO_PRESET_PICKED = "没有选中的预设。"
SWITCHED = "连的公司库换了，上一家没保存的绘图标准没有带过来。"
PREVIEW_FAILED = "这张示例图没画成。"
UNSAVED = "绘图标准改了还没保存"
ASK_TITLE = "绘图标准"
ASK_NEW = "丢掉没保存的改动，新建一份？"
ASK_IMPORT = "丢掉没保存的改动，换成「{name}」？"
FILE_KINDS = "绘图标准 (*.json *.yaml *.yml);;所有文件 (*)"

#: 哪一份标准（2026-12-10 对内 / 对外两份）下拉摆的 (值, 名字)
WHICH_CHOICES = (("in", "对内标准"), ("out", "对外标准"))


def _connect():
    """后台活里开一条库连接；连不上回 (None, 原因)。"""
    from bll.store import db

    try:
        return db.connect(), ""
    except OSError as exc:
        return None, errtext.said(exc)


def _read_state(which: str):
    """读公司库里这一条现在什么样（后台跑）。连不上时 `trouble` 是原因。"""
    conn, why = _connect()
    if conn is None:
        return company.State(trouble=why)
    try:
        return company.state(conn, which=which)
    finally:
        conn.close()


def _save_job(std: dict, note: str, which: str):
    """交一版（后台跑）：(成没成, 那一句, 交完之后库里的样子)。"""
    conn, why = _connect()
    if conn is None:
        return False, f"{company.which_zh(which)}没存：{why}", None
    try:
        ok, said = company.save(conn, std, which=which, note=note)
        return ok, said, company.state(conn, which=which)
    finally:
        conn.close()


def _history_job(which: str):
    """读这一条的每一版（后台跑）：(每一版, 现在生效的那一版的编号, 读不出的原因)。"""
    conn, why = _connect()
    if conn is None:
        return [], None, why
    try:
        from bll.rules import store

        rule = store.find_slot(conn, "", company.SLUGS.get(which, company.SLUG))
        if rule is None:
            return [], None, ""
        live = rule.live_version_id if not rule.closed else None
        return store.versions_of(conn, rule.id), live, ""
    except Exception as exc:  # noqa: BLE001 - 规则中心那几张表读不出：照实说原因
        return [], None, errtext.said(exc)
    finally:
        conn.close()


def _rollback_job(rule_ref: str, version_id: int, which: str):
    """回滚到某一版（后台跑，要「审核确认」——`rules.store.rollback` 自己判）：(成没成, 那一句, 之后库里的样子)。"""
    conn, why = _connect()
    if conn is None:
        return False, why, None
    try:
        from bll.knowledge.sources import current_proposer_label, refresh_snapshot
        from bll.rules import store

        ok, said = store.rollback(conn, rule_ref, int(version_id), updated_by=current_proposer_label())
        if ok:
            try:
                refresh_snapshot(conn)        # 画图读的是本机快照（`company.active`）
            except Exception:  # noqa: BLE001 - 快照没刷成：下一次刷快照时自然带上
                log.exception("绘图标准：回滚完刷快照出错")
        return ok, said, company.state(conn, which=which)
    finally:
        conn.close()


class StandardHistoryDialog(QDialog):
    """「历史」：这一条的每一版（新的在上）；选中生效过、又不是现在生效的那一版能回滚。只挑、不写库。"""

    def __init__(self, rows: list, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("drawingStdHistory")
        self.setWindowTitle("绘图标准的历史")
        self.setModal(True)
        self._rows = list(rows)
        self._chosen: int | None = None
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(10))

        self._table = QTableWidget(len(self._rows), len(form.HISTORY_COLUMNS))
        self._table.setObjectName("drawingStdHistoryTable")
        self._table.setHorizontalHeaderLabels(list(form.HISTORY_COLUMNS))
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._table)
        for r, row in enumerate(self._rows):
            for c, text in enumerate(row.cells):
                item = QTableWidgetItem(text)
                item_data_tip(item, text)        # 交的人那一格常被截短：悬停是这一格的全文（数据）
                self._table.setItem(r, c, item)
        self._table.resizeColumnsToContents()
        self._table.itemSelectionChanged.connect(self._sync)
        col.addWidget(self._table, 1)

        keys = QHBoxLayout()
        keys.addStretch()
        close = QPushButton("关闭")
        set_btn_role(close, "muted")
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        keys.addWidget(close)
        self._back_btn = QPushButton("回滚到这一版")
        set_btn_role(self._back_btn, "outline")
        self._back_btn.setAutoDefault(False)
        self._back_btn.clicked.connect(self._pick)
        keys.addWidget(self._back_btn)
        col.addLayout(keys)
        self.resize(T.px(760), T.px(380))
        self._sync()
        wire_button_cursors(self)

    def _current(self):
        r = self._table.currentRow()
        return self._rows[r] if 0 <= r < len(self._rows) else None

    def _sync(self) -> None:
        row = self._current()
        self._back_btn.setEnabled(bool(row is not None and row.can_rollback))

    def _pick(self) -> None:
        row = self._current()
        if row is None or not row.can_rollback:
            return
        self._chosen = row.version_id
        self.accept()

    def chosen(self) -> int | None:
        """人点了「回滚到这一版」的那一版的编号；没点回 None。"""
        return self._chosen


class DrawingStandardPanel(QFrame):
    """设置页「绘图标准」那一组。`host` 是设置页（借它的 `_run_job` / `dialog_parent` / `_exec_dialogs`）。"""

    #: 一句结果（设置页写到底下那一行）
    said = Signal(str)

    def __init__(self, host) -> None:
        super().__init__()
        self._host = host
        self.setObjectName("drawingStandardPanel")
        mark_panel(self)
        #: 现在在看哪一份（`company.WHICH` 之一）
        self._which = "in"
        #: 每一份各自的样子：{"in"/"out": {"state": company.State|None, "draft": dict|None, "base": dict|None,
        #:   "origin": str, "preset": str}}。没保存的改动各自留着，切换不丢。
        self._data: dict[str, dict] = {}
        #: 手上这一份是连着哪个库时拿到的（`db_identity.db_key`）
        self._db_key = ""
        self._busy = False
        self._loading = False
        self._widgets: dict[str, QWidget] = {}
        self._param_edits: dict[str, QLineEdit] = {}
        self._history_dialog: StandardHistoryDialog | None = None

        self._redraw_timer = QTimer(self)
        self._redraw_timer.setSingleShot(True)
        self._redraw_timer.setInterval(REDRAW_MS)
        self._redraw_timer.timeout.connect(self._redraw)

        col = QVBoxLayout(self)
        col.setContentsMargins(14, 10, 14, 12)
        col.setSpacing(8)
        cap_row = QHBoxLayout()
        cap_row.setSpacing(8)
        cap = QLabel("绘图标准")
        cap.setProperty("class", "formSectionTitle")
        cap_row.addWidget(cap)
        cap_row.addStretch()
        # ---- 哪一份（2026-12-10 对内 / 对外两份标准），与标题同一行（不把这一组的最小高度顶大）
        cap_row.addWidget(self._row_label("哪一份"))
        self._which_box = QComboBox()
        self._which_box.setAccessibleName("哪一份标准")
        self._calm(self._which_box)
        for key, zh in WHICH_CHOICES:
            self._which_box.addItem(zh, key)
        self._which_box.activated.connect(self._switch_which)
        cap_row.addWidget(self._which_box)
        col.addLayout(cap_row)

        # ---- 上半：那几行数据
        rows = QGridLayout()
        rows.setHorizontalSpacing(10)
        rows.setVerticalSpacing(4)
        rows.setColumnStretch(1, 1)
        self._live_label = self._row_label("现用标准")
        self._live_line = self._data_line()
        self._pending_label = self._row_label("待确认")
        self._pending_line = self._data_line()
        rows.addWidget(self._live_label, 0, 0)
        rows.addWidget(self._live_line, 0, 1)
        rows.addWidget(self._pending_label, 1, 0)
        rows.addWidget(self._pending_line, 1, 1)
        self._pending_label.hide()
        self._pending_line.hide()
        col.addLayout(rows)

        # ---- 键（放不下就折行：这一组窄的时候「保存」不许落到看不见的地方）
        keys_host = QWidget()
        keys = FlowLayout(keys_host, spacing=6)
        for text, role, slot in (("新建", "outline", self.new_standard), ("从文件导入", "outline", self._pick_import),
                                 ("导出", "outline", self._pick_export), ("历史", "outline", self.show_history),
                                 ("保存", "primary", self.save)):
            btn = QPushButton(text)
            set_btn_role(btn, role)
            btn.clicked.connect(lambda _=False, fn=slot: fn())
            keys.addWidget(btn)
        col.addWidget(keys_host)

        # ---- 下半：逐项编辑器。自己套一层滚动区：三栏要七八百宽，这一组窄的时候它自己滚，不把设置页的下限顶过工作区
        self._editor = QScrollArea()
        self._editor.setObjectName("drawingStdEditor")
        self._editor.setWidgetResizable(True)
        self._editor.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        body = QHBoxLayout(inner)
        body.setContentsMargins(0, 4, 0, 0)
        body.setSpacing(12)
        self._rail = NavRail([(g, g) for g in form.groups()], min_width=96)
        self._rail.selected.connect(self.show_group)
        body.addWidget(self._rail)
        #: 格子与示例图：宽的时候左右并排，窄的时候上下摞（`resizeEvent`）
        self._split = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._split.setSpacing(12)
        self._stack = QStackedWidget()
        self._stack.setMinimumSize(T.px(_FORM_MIN_W), T.px(_FORM_MIN_H))
        self._pages: dict[str, QWidget] = {}
        for group in form.groups():
            page = self._build_hardware_page() if form.is_hardware_group(group) else self._build_group_page(group)
            self._pages[group] = page
            self._stack.addWidget(page)
        self._split.addWidget(self._stack, 1)

        side = QVBoxLayout()
        side.setSpacing(6)
        pick = QHBoxLayout()
        pick.setSpacing(8)
        pick.addWidget(self._row_label("示例图"))
        self._example_box = QComboBox()
        self._example_box.setAccessibleName("示例图")
        self._calm(self._example_box)
        self._example_box.activated.connect(lambda _i: self._redraw())
        pick.addWidget(self._example_box, 1)
        side.addLayout(pick)
        self._preview = CadPreview()
        self._preview.setMinimumSize(T.px(_PREVIEW_MIN), T.px(_PREVIEW_MIN))
        side.addWidget(self._preview, 1)
        self._preview_line = self._data_line()
        side.addWidget(self._preview_line)
        self._split.addLayout(side, 1)
        body.addLayout(self._split, 1)
        self._editor.setWidget(inner)
        col.addWidget(self._editor, 1)
        self._editor.hide()
        col.addStretch(0)

        self.show_group(form.groups()[0])
        wire_button_cursors(self)

    # ================================================================ 哪一份（对内 / 对外，2026-12-10）

    def _cell(self) -> dict:
        """眼前这一份各自的数据格（state / draft / base / origin / preset）。"""
        return self._data.setdefault(
            self._which, {"state": None, "draft": None, "base": None, "origin": "", "preset": ""})

    @property
    def _state(self):
        return self._cell()["state"]

    @_state.setter
    def _state(self, value) -> None:
        self._cell()["state"] = value

    @property
    def _draft(self) -> dict | None:
        return self._cell()["draft"]

    @_draft.setter
    def _draft(self, value) -> None:
        self._cell()["draft"] = value

    @property
    def _base(self) -> dict | None:
        return self._cell()["base"]

    @_base.setter
    def _base(self, value) -> None:
        self._cell()["base"] = value

    @property
    def _origin(self) -> str:
        return self._cell()["origin"]

    @_origin.setter
    def _origin(self, value: str) -> None:
        self._cell()["origin"] = value

    @property
    def _preset(self) -> str:
        return self._cell()["preset"]

    @_preset.setter
    def _preset(self, value: str) -> None:
        self._cell()["preset"] = value

    def _switch_which(self, _i: int = 0) -> None:
        """换一份标准：两份各自的没保存改动都留着；这一份还没读过就后台现读。"""
        which = str(self._which_box.currentData() or "in")
        if which == self._which:
            return
        self._which = which
        self._fill_rows()
        self._put_draft(self._draft)
        if self._state is None:
            self._run(lambda w=which: _read_state(w), label="读取绘图标准", writes=False,
                      on_done=lambda result, failed, w=which: self._on_state(result, failed, w), quiet=True)

    def resizeEvent(self, event) -> None:  # noqa: N802
        """这一组够宽就把格子与示例图左右并排，不够就上下摞（开着明言AI 那一栏时工作区只有一半宽）。"""
        super().resizeEvent(event)
        wide = self.width() >= T.px(_WIDE_FROM)
        want = QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom
        if self._split.direction() != want:
            self._split.setDirection(want)

    # ================================================================ 小件

    @staticmethod
    def _row_label(text: str) -> QLabel:
        lab = QLabel(text)
        lab.setProperty("class", "fieldLabel")
        lab.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return lab

    @staticmethod
    def _data_line() -> NoteLine:
        """一行数据（现用的是哪一版、示例图画不出来的原因）；护栏按这个名字认它是数据（铁律 12）。"""
        line = NoteLine("")
        line.setObjectName("settingsValue")
        return line

    def _calm(self, box: QComboBox) -> None:
        """下拉上的滚轮只在点过它时才算数（借设置页那一道闸，W12）：这一组的格子在滚动区里，滚过去不许换格。"""
        box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        guard = getattr(self._host, "_wheel_guard", None)
        if guard is not None:
            box.installEventFilter(guard)

    def _say(self, text: str) -> str:
        self.said.emit(text or "")
        return text or ""

    def _may_exec(self) -> bool:
        """弹不弹窗（设置页的 `_exec_dialogs`；测试里关着：只建不弹）。"""
        return bool(getattr(self._host, "_exec_dialogs", True))

    def _dialog_parent(self):
        parent = getattr(self._host, "dialog_parent", None)
        return parent() if callable(parent) else self

    def _run(self, job, *, label: str, writes: bool, on_done, quiet: bool = False) -> bool:
        """把要连库的那一段放到后台跑（设置页的 `_run_job`）。上一件还没做完就不起，说一句（`quiet` 时不说）。"""
        runner = getattr(self._host, "_run_job", None)
        if self._busy or not callable(runner):
            if not quiet:
                self._say(BUSY)
            return False
        self._busy = True

        def done(result, failed: bool) -> None:
            self._busy = False
            on_done(result, failed)

        started = bool(runner(JOB_KEY, job, label=label, writes=writes, on_done=done))
        if not started:
            self._busy = False
        return started

    # ================================================================ 读现状

    def refresh(self) -> None:
        """这一组露出来时读一遍库里的样子（后台）。有没保存的改动时只换上半那几行，眼前这份不动。"""
        self._check_company()
        which = self._which
        self._run(lambda w=which: _read_state(w), label="读取绘图标准", writes=False,
                  on_done=lambda result, failed, w=which: self._on_state(result, failed, w), quiet=True)

    def on_identity_changed(self) -> None:
        """换了账号 / 刷了令牌：连的公司库换了就把上一家的那一份丢掉；这一组正露着就重读。"""
        if self._check_company() and self.isVisible():
            self.refresh()

    def _check_company(self) -> bool:
        """连的库是不是换了。换了：手上这两份都是上一家的，丢掉（有没保存的改动说一句）。返回换没换。"""
        from bll.store.db_identity import db_key

        key = db_key()
        if not self._db_key:
            self._db_key = key
            return False
        if key == self._db_key:
            return False
        lost = self._dirty_any()
        self._db_key = key
        self._data = {}
        self._fill_rows()
        self._put_draft(None)
        if lost:
            self._say(SWITCHED)
        return True

    def _on_state(self, state, failed: bool, which: str | None = None) -> None:
        w = which or self._which
        self._data.setdefault(w, {"state": None, "draft": None, "base": None, "origin": "", "preset": ""})["state"] = state
        if w != self._which:
            return                    # 迟到的结果：存进它自己的格子，不摆眼前
        if failed or state is None:
            self._say(READ_FAILED)
            return
        self._fill_rows()
        if state.trouble:
            self._say(READ_TROUBLE.format(why=state.trouble))
            return
        self._follow_library()

    def _follow_library(self) -> None:
        """眼前这份没改过时，跟着库里的走（等审的那一版，没有就是生效的那一版）。"""
        if self._state is None or self._dirty():
            return
        latest = self._state.pending or self._state.live
        if not form.same(latest, self._base) or (latest is None) != (self._draft is None):
            self._adopt(latest)

    def _fill_rows(self) -> None:
        rows = form.state_rows(self._state) if self._state is not None else []
        self._live_line.setText(rows[0][1] if rows else "")
        pending = rows[1][1] if len(rows) > 1 else ""
        self._pending_line.setText(pending)
        self._pending_label.setVisible(bool(pending))
        self._pending_line.setVisible(bool(pending))

    # ================================================================ 眼前这一份

    def _dirty(self) -> bool:
        return self._draft is not None and not form.same(self._draft, self._base)

    def _dirty_any(self) -> bool:
        """两份标准里哪一份有没保存的改动（退出时那一问看它）。"""
        for cell in self._data.values():
            d, b = cell.get("draft"), cell.get("base")
            if d is not None and not form.same(d, b):
                return True
        return False

    def unsaved_reason(self) -> str:
        """有没保存的改动时说一句（设置页转给壳层的退出确认）。"""
        return UNSAVED if self._dirty_any() else ""

    def _adopt(self, std: dict | None) -> None:
        """换成库里的这一份（None = 一份都没有）。"""
        self._base = copy.deepcopy(std) if std is not None else None
        self._origin = ""
        self._put_draft(copy.deepcopy(std) if std is not None else None)

    def _put_draft(self, std: dict | None) -> None:
        """换掉眼前这一份：每一格重摆、示例图重画。"""
        self._draft = std
        self._editor.setVisible(std is not None)
        if std is None:
            self._preview.set_picture(None)
            self._preview_line.setText("")
            return
        if self._preset not in form.presets(std):
            self._preset = next(iter(form.preset_names(std)), "")
        self._fill_form()
        self._redraw_timer.start()

    def _changed(self, std: dict) -> None:
        """人改了一格：记下新的一份，等一下重画示例图。"""
        self._draft = std
        self._redraw_timer.start()

    def _confirm_drop(self, question: str) -> bool:
        """要顶掉没保存的改动：先问。没有改动、或测试里不弹窗时直接放行。"""
        if not self._dirty() or not self._may_exec():
            return True
        from ui.widgets.confirm_dialog import ask

        return ask(self._dialog_parent(), ASK_TITLE, question, confirm_text="丢掉", danger=True)

    def new_standard(self) -> str:
        """「新建」：从中性基线起一份（还没保存）；对外那一份从公共格式起。"""
        if not self._confirm_drop(ASK_NEW):
            return ""
        self._origin = ""
        self._put_draft(form.new_standard(self._which))
        return self._say(form.NEW_MADE)

    def _pick_import(self) -> None:
        if not self._may_exec():
            return
        path, _f = QFileDialog.getOpenFileName(self._dialog_parent(), "导入绘图标准", "", FILE_KINDS)
        if path:
            self.import_from(path)

    def import_from(self, path) -> str:
        """「从文件导入」挑的那一份：是一份合法的标准才换上（还没保存），不是就照实说哪儿不对。"""
        name = Path(str(path)).name
        std, why = form.load_file(path)
        if std is None:
            return self._say(why)
        if not self._confirm_drop(ASK_IMPORT.format(name=name)):
            return ""
        self._origin = f"从文件导入：{name}"
        self._put_draft(std)
        return self._say(form.IMPORTED.format(name=name))

    def _pick_export(self) -> None:
        if self._draft is None:
            self._say(NO_STANDARD)
            return
        if not self._may_exec():
            return
        path, _f = QFileDialog.getSaveFileName(self._dialog_parent(), "导出绘图标准", form.export_name(self._draft),
                                               "绘图标准 (*.json)")
        if path:
            self.export_to(path)

    def export_to(self, path) -> str:
        """「导出」：眼前这一份（含没保存的改动）存成 JSON 文件。"""
        if self._draft is None:
            return self._say(NO_STANDARD)
        _ok, said = form.save_file(self._draft, path)
        return self._say(said)

    # ================================================================ 保存、历史、回滚

    def save(self) -> str:
        """「保存」= 交一版（`company.save`，后台）。有没有审核权由它自己判；一字没改它回「没有改动」。"""
        if self._draft is None:
            return self._say(NO_STANDARD)
        draft, origin = copy.deepcopy(self._draft), self._origin
        which = self._which

        def done(result, failed: bool) -> None:
            if failed or result is None:
                self._say(SAVE_FAILED)
                return
            ok, said, state = result
            if state is not None:
                self._state = state
                self._fill_rows()
            if ok:
                self._base = draft
                self._origin = ""
            self._say(said)

        self._run(lambda: _save_job(draft, origin, which), label="保存绘图标准", writes=True, on_done=done)
        return ""

    def show_history(self) -> None:
        """「历史」：后台读每一版，读回来弹那一扇窗；点了「回滚到这一版」才回滚。"""
        which = self._which
        self._run(lambda: _history_job(which), label="读取绘图标准的历史", writes=False, on_done=self._on_history)

    def _on_history(self, result, failed: bool) -> None:
        if failed or result is None:
            self._say(READ_FAILED)
            return
        versions, live_id, why = result
        if why:
            self._say(READ_TROUBLE.format(why=why))
            return
        from bll.auth import caps

        rows = form.history_rows(versions, live_id, review=caps.has(caps.KB_REVIEW))
        if not rows:
            self._say(NO_HISTORY)
            return
        dlg = StandardHistoryDialog(rows, self._dialog_parent())
        self._history_dialog = dlg
        if not self._may_exec():
            return
        accepted = int(dlg.exec()) == 1
        self._history_dialog = None
        picked = dlg.chosen() if accepted else None
        dlg.deleteLater()
        if picked is not None:
            self.rollback_to(picked)

    def rollback_to(self, version_id: int) -> None:
        """回滚到这一条的某一版（后台）。眼前这份没改过就跟着换成回滚之后的那一版。"""
        ref = self._state.rule_ref if self._state is not None else ""
        if not ref:
            self._say(NO_HISTORY)
            return
        which = self._which

        def done(result, failed: bool) -> None:
            if failed or result is None:
                self._say(ROLLBACK_FAILED)
                return
            _ok, said, state = result
            if state is not None:
                self._state = state
                self._fill_rows()
                if not state.trouble:
                    self._follow_library()
            self._say(said)

        self._run(lambda: _rollback_job(ref, int(version_id), which), label="回滚绘图标准", writes=True, on_done=done)

    # ================================================================ 逐项编辑器：分组与每一格

    def show_group(self, group: str) -> None:
        page = self._pages.get(group)
        if page is None:
            return
        self._stack.setCurrentWidget(page)
        self._rail.set_current(group)

    @staticmethod
    def _scroll_page() -> tuple[QScrollArea, QVBoxLayout]:
        """一组的那一页：格子多了自己滚（不把设置页撑高）。"""
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(0, 0, T.px(8), 0)
        col.setSpacing(6)
        area.setWidget(inner)
        return area, col

    def _build_group_page(self, group: str) -> QWidget:
        """一组的那一页：照 `form.blocks_of` 摆——一格一行，或者一张小表（行是哪一种线、列是图层 / 颜色 / 线宽）。"""
        area, col = self._scroll_page()
        plain: QGridLayout | None = None        # 连着的几格一行的共用一张表（名字那一列对得齐）
        row = 0
        for block in form.blocks_of(group):
            if block.heads:
                plain = None
                grid = self._new_grid()
                self._fill_matrix(grid, block)
                col.addLayout(grid)
                continue
            if plain is None:
                plain, row = self._new_grid(), 0
                plain.setColumnStretch(1, 1)
                col.addLayout(plain)
            self._fill_row(plain, row, block.rows[0][1][0])
            row += 1
        col.addStretch(1)
        return area

    @staticmethod
    def _new_grid() -> QGridLayout:
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        return grid

    def _fill_row(self, grid: QGridLayout, row: int, f) -> None:
        """一格一行：名字 + 控件。"""
        lab = self._row_label(f.label)
        lab.setMinimumWidth(T.px(_LABEL_W))
        w = self._make_control(f)
        lab.setBuddy(w)
        grid.addWidget(lab, row, 0)
        if f.kind == "lines":
            lab.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            # 行高钉在布局上：输入框的最小高度被样式表压成一行，滚动区又只按最小高度摆，不钉就塌成一行
            grid.setRowMinimumHeight(row, T.px(_LINES_H))
            grid.addWidget(w, row, 1)
        elif f.kind in ("num", "int", "color", "bool"):
            grid.addWidget(w, row, 1, Qt.AlignmentFlag.AlignLeft)      # 数与勾不拉满一行
        else:
            grid.addWidget(w, row, 1)
        self._widgets[f.path] = w

    def _fill_matrix(self, grid: QGridLayout, block) -> None:
        """一张小表：第一行是各列的名字，下面每行一种（行名 + 这一行的几格）。"""
        for c, head in enumerate(block.heads, start=1):
            grid.addWidget(self._row_label(head), 0, c, Qt.AlignmentFlag.AlignLeft)
        stretched = False
        for r, (name, fields) in enumerate(block.rows, start=1):
            lab = self._row_label(name)
            lab.setMinimumWidth(T.px(_LABEL_W))
            grid.addWidget(lab, r, 0)
            for c, f in enumerate(fields, start=1):
                w = self._make_control(f, compact=True)
                grid.addWidget(w, r, c)
                self._widgets[f.path] = w
                if f.kind == "text" and not stretched:
                    grid.setColumnStretch(c, 1)          # 写字的那一列吃掉多出来的宽度
                    stretched = True
        if not stretched:
            grid.setColumnStretch(len(block.heads) + 1, 1)

    def _make_control(self, f, *, compact: bool = False) -> QWidget:
        """照这一格的类型造控件；人动了它就交给 `_on_field`。`compact`：摆在小表里的，数那一格窄一些。"""
        path = f.path
        if f.kind == "bool":
            box = QCheckBox()
            box.setAccessibleName(f.label)
            # 值从控件上取，不靠信号带来的参数：PySide2 对带缺省参数的槽会不带参数地调（Win7 那一版）
            box.clicked.connect(lambda _=False, p=path, b=box: self._on_field(p, b.isChecked()))
            return box
        if f.kind in ("lw", "choice"):
            combo = QComboBox()
            combo.setAccessibleName(f.label)
            for key, zh in form.choices_of(f):
                combo.addItem(zh, key)
            self._calm(combo)
            if compact:
                combo.setFixedWidth(T.px(96))
            combo.activated.connect(lambda _i=0, p=path, c=combo: self._on_field(p, c.currentData()))
            return combo
        if f.kind == "lines":
            edit = QPlainTextEdit()
            edit.setAccessibleName(f.label)
            edit.setTabChangesFocus(True)
            edit.setMaximumHeight(T.px(_LINES_H))
            edit.textChanged.connect(lambda p=path, e=edit: self._on_field(p, e.toPlainText()))
            # 多行输入框没有「改完了」的信号：失焦时由 `eventFilter` 把它摆回眼前这份里的值（同一行字那种格子）
            edit.setProperty("stdPath", path)
            edit.installEventFilter(self)
            return edit
        line = QLineEdit()
        line.setAccessibleName(f.label)
        if f.kind == "text":
            line.setMaxLength(int(f.max_len))
            line.setMinimumWidth(T.px(72))
        else:
            line.setFixedWidth(T.px(72 if compact else 120))
        line.textEdited.connect(lambda _t="", p=path, e=line: self._on_field(p, e.text()))
        line.editingFinished.connect(lambda p=path: self._show_field(p))
        return line

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        """多行输入框失焦：摆回眼前这份里的值（没落的那几个字不留在格子里）。只看、不拦事件。"""
        if event.type() == QEvent.Type.FocusOut and isinstance(obj, QPlainTextEdit):
            path = obj.property("stdPath")
            if path:
                self._show_field(str(path))
        return False

    def _on_field(self, path: str, raw) -> None:
        """人改了一格：值对就落、等一下重画；不对就不落，那一句写在结果行。"""
        if self._loading or self._draft is None:
            return
        edit = form.set_field(self._draft, path, raw)
        self._say(edit.said)
        if edit.changed:
            self._changed(edit.std)

    def _show_field(self, path: str) -> None:
        """把这一格摆成眼前这份里的值（没落的那几个字不留在格子里）。"""
        w = self._widgets.get(path)
        f = standard.field(path)
        if w is None or f is None or self._draft is None:
            return
        value = form.shown(self._draft, f)
        was, self._loading = self._loading, True
        try:
            if isinstance(w, QCheckBox):
                w.setChecked(bool(value))
            elif isinstance(w, QComboBox):
                w.setCurrentIndex(w.findData(value))
            elif isinstance(w, QPlainTextEdit):
                if w.toPlainText() != value:
                    w.setPlainText(value)
            elif w.text() != value:
                w.setText(value)
        finally:
            self._loading = was

    def _fill_form(self) -> None:
        for path in self._widgets:
            self._show_field(path)
        self._fill_presets()

    # ================================================================ 逐项编辑器：五金预设

    def _build_hardware_page(self) -> QWidget:
        area, col = self._scroll_page()
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        self._preset_box = QComboBox()
        self._preset_box.setAccessibleName("预设")
        self._calm(self._preset_box)
        self._preset_box.activated.connect(lambda _i: self._show_preset(str(self._preset_box.currentData() or "")))
        grid.addWidget(self._row_label("预设"), 0, 0)
        grid.addWidget(self._preset_box, 0, 1)
        keys = QHBoxLayout()
        keys.setSpacing(6)
        add = QPushButton("加预设")
        set_btn_role(add, "outline")
        add.clicked.connect(lambda _=False: self._add_preset())
        keys.addWidget(add)
        remove = QPushButton("删除预设")
        set_btn_role(remove, "ghost")
        remove.clicked.connect(lambda _=False: self._remove_preset())
        keys.addWidget(remove)
        keys.addStretch()
        grid.addLayout(keys, 1, 1)
        self._preset_name = QLineEdit()
        self._preset_name.setAccessibleName("名字")
        self._preset_name.setMaxLength(20)
        self._preset_name.editingFinished.connect(self._rename_preset)
        self._name_label = self._row_label("名字")
        grid.addWidget(self._name_label, 2, 0)
        grid.addWidget(self._preset_name, 2, 1)
        self._family_box = QComboBox()
        self._family_box.setAccessibleName("类型")
        for key, zh in form.family_choices():
            self._family_box.addItem(zh, key)
        self._calm(self._family_box)
        self._family_box.activated.connect(lambda _i: self._set_family(str(self._family_box.currentData() or "")))
        self._family_label = self._row_label("类型")
        grid.addWidget(self._family_label, 3, 0)
        grid.addWidget(self._family_box, 3, 1)
        col.addLayout(grid)
        #: 尺寸那几行接在同一张表的下面（名字那一列对得齐）；换了预设、换了类型就拆了重摆
        self._param_grid = grid
        self._param_from = 4
        self._param_widgets: list[QWidget] = []
        col.addStretch(1)
        return area

    def _fill_presets(self) -> None:
        """五金预设那一组照眼前这份重摆：下拉里的名字、眼前那一个的名字 / 类型 / 每个尺寸。"""
        std = self._draft or {}
        names = form.preset_names(std)
        if self._preset not in names:
            self._preset = names[0] if names else ""
        was, self._loading = self._loading, True
        try:
            self._preset_box.clear()
            for name in names:
                self._preset_box.addItem(name, name)
            self._preset_box.setCurrentIndex(self._preset_box.findData(self._preset))
            has = bool(self._preset)
            for w in (self._name_label, self._preset_name, self._family_label, self._family_box):
                w.setVisible(has)
            self._preset_name.setText(self._preset)
            self._family_box.setCurrentIndex(self._family_box.findData(form.preset_family(std, self._preset)))
            self._fill_params()
        finally:
            self._loading = was

    def _fill_params(self) -> None:
        """眼前那个预设的每个尺寸一行（换了预设、换了类型就重摆）。"""
        for w in self._param_widgets:
            self._param_grid.removeWidget(w)
            w.hide()                     # 先藏再拆：不藏就成了没有主人的小窗
            w.setParent(None)
            w.deleteLater()
        self._param_widgets = []
        self._param_edits = {}
        rows = form.param_rows(self._draft or {}, self._preset)
        for r, (key, zh, text) in enumerate(rows, start=self._param_from):
            lab = self._row_label(zh)
            edit = QLineEdit(text)
            edit.setAccessibleName(zh)
            edit.setFixedWidth(T.px(120))
            edit.textEdited.connect(lambda _t="", k=key, e=edit: self._set_param(k, e.text()))
            edit.editingFinished.connect(lambda k=key: self._show_param(k))
            lab.setBuddy(edit)
            self._param_grid.addWidget(lab, r, 0)
            self._param_grid.addWidget(edit, r, 1, Qt.AlignmentFlag.AlignLeft)
            self._param_edits[key] = edit
            self._param_widgets += [lab, edit]

    def _show_preset(self, name: str) -> None:
        self._preset = name
        self._fill_presets()

    def _apply_presets(self, edit, *, select: str | None = None) -> None:
        """五金预设那一组的一下改动：落了就重摆、重画；那一句（没落的原因 / 还差什么）写在结果行。"""
        self._say(edit.said)
        if not edit.changed:
            return
        if select is not None:
            self._preset = select
        self._changed(edit.std)
        self._fill_presets()

    def _add_preset(self) -> None:
        if self._draft is None:
            return
        edit, name = form.add_preset(self._draft)
        self._apply_presets(edit, select=name or None)

    def _remove_preset(self) -> None:
        if self._draft is None or not self._preset:
            self._say(NO_PRESET_PICKED)
            return
        self._apply_presets(form.remove_preset(self._draft, self._preset), select="")

    def _rename_preset(self) -> None:
        if self._loading or self._draft is None or not self._preset:
            return
        new = self._preset_name.text().strip()
        edit = form.rename_preset(self._draft, self._preset, new)
        if edit.changed:
            self._apply_presets(edit, select=new)
            return
        if edit.said:
            self._say(edit.said)
        was, self._loading = self._loading, True
        try:
            self._preset_name.setText(self._preset)      # 没改成：摆回原来的名字
        finally:
            self._loading = was

    def _set_family(self, family: str) -> None:
        if self._loading or self._draft is None or not self._preset:
            return
        self._apply_presets(form.set_family(self._draft, self._preset, family))

    def _set_param(self, key: str, raw: str) -> None:
        if self._loading or self._draft is None or not self._preset:
            return
        edit = form.set_param(self._draft, self._preset, key, raw)
        self._say(edit.said)
        if edit.changed:
            self._changed(edit.std)

    def _show_param(self, key: str) -> None:
        """失焦时把这个尺寸摆成眼前这份里的值。"""
        box = self._param_edits.get(key)
        if box is None or self._draft is None:
            return
        text = dict((k, t) for k, _zh, t in form.param_rows(self._draft, self._preset)).get(key, "")
        if box.text() != text:
            box.setText(text)

    # ================================================================ 示例图

    def _sync_examples(self) -> str:
        """下拉里只摆这份标准现在出得了的那几张；选着的那一张还在就留着。返回现在选着的名字。"""
        names = examples.names(self._draft)
        have = [self._example_box.itemText(i) for i in range(self._example_box.count())]
        current = self._example_box.currentText()
        if names != have:
            self._example_box.blockSignals(True)
            try:
                self._example_box.clear()
                self._example_box.addItems(names)
                self._example_box.setCurrentIndex(max(0, names.index(current)) if current in names else 0)
            finally:
                self._example_box.blockSignals(False)
        return self._example_box.currentText()

    def _redraw(self) -> None:
        """照眼前这份标准把选着的那张示例图重画一遍：参数 + 标准 → 真文档 → 画 → 预览。"""
        self._redraw_timer.stop()
        if self._draft is None:
            self._preview.set_picture(None)
            self._preview_line.setText("")
            return
        name = self._sync_examples()
        picture, why = None, ""
        try:
            from bll.dwg import draw
            from bll.dwg.draw.picture import picture_of

            spec = examples.spec(name, self._draft)
            if spec is not None:
                built = draw.build(spec, self._draft)
                if built.ok:
                    picture = picture_of(draw.to_doc(built))
                else:
                    why = "；".join(built.problems) + "。"
        except Exception:  # noqa: BLE001 - 示例图画不出来不该拦住改标准：照实说没画成，细节进日志
            log.exception("绘图标准：示例图没画成")
            picture, why = None, PREVIEW_FAILED
        self._preview.set_picture(picture)
        self._preview_line.setText(why)

"""AI收件箱「检查项」窗（2026-10-14）。

用户原话：「起码要能自由的加新的检查项，而且最后不能说只用于玻璃行业。」
页签上那颗「检查项」打开这一扇：一张表列出收件清单上的每一项（随程序发的在前、本厂加的在后），能：

- **新增**：名字、类型（填空 / 单选 / 附件）、选项、必答、什么时候问、怎么认、理由——交给规则中心，
  有「审核确认」的人存了当场生效，没有的交成待确认（判据在 `bll/inbox/custom_items`，这里一件不做）；
- **修改**：本厂加的那一项交一份改法；
- **停用**：随程序发的那几项，一次可以选好几项（别的行业整份停掉）；停用一项连带停掉条件里用到它的那几项，
  表上写「跟着停用」；
- **恢复** / **删除**：撤掉一条停用 / 删掉本厂加的项（规则中心删，要「维护 AI 规则」）。
- **级别**（2026-10-14）：选几项定成重要 / 必答 / 可不填（重要的没收到时资源页卡片标红；可不填的没收到不催），
  随程序发的、本厂加的都能定；「恢复」也撤掉定过的级别、回到缺省。

**零业务逻辑**：数据与动作由资源页交进来（`activity/inbox_items_flow.py`）——`save(草稿, 改的是哪一条, 编号)`、
`stop(键)`、`withdraw(编号)`、`reload()`、`check(草稿, 编号)` 回 [存不进去的原因]、
`levels([(键, 定级别那一条的编号), …], 级别, 理由)` 回那一句。
界面照铁律 12：只有名字、数据、结果；灰着的键不说为什么。QDialog 不是 QMessageBox（Win7 模态那一关真 exec 得到）；
`demo_kwargs()` 给那一关与界面护栏建窗用（不连库、不调模型，名字是通用写法，不是哪一家厂的）。纯文字（铁律 5）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll import errtext
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors

_COLUMNS = ("名字", "类型", "级别", "什么时候问", "来源", "状态")
_KIND_ZH = {"text": "填空", "choice": "单选", "file": "附件"}
_KINDS = (("text", "填空"), ("choice", "单选"), ("file", "附件"))
#: 来源 / 状态那两格的字（同 `bll/inbox/custom_items` 的 SOURCE_* / ST_*，这里只认不判）
SOURCE_OWN = "本厂加的"
_ON, _OFF, _OFF_PENDING = "在用", "停用", "停用待确认"
#: 在用的几种（改过级别、级别待确认也是在用）：能停用、能定级别
_LIVE = (_ON, "改过级别", "级别待确认")
NO_CONDITION = "无"
#: 级别（同 `bll/inbox/custom_items.LEVELS`，这里只认不判）
LEVELS = ("重要", "必答", "可不填")


def _data_label(object_name: str) -> QLabel:
    label = QLabel()
    label.setObjectName(object_name)
    label.setProperty("class", "infoText")
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class InboxItemEditDialog(QDialog):
    """新加 / 改一项。`exec()` 之后看 `draft()`。

    `controls`：((键, 名字, (选项, …)), …)——「什么时候问」能挑的单选题；`item`：改的那一项（Row 或 CustomItem，
    有 label / kind / options / required / conds / hint / reason 这几格），不给 = 新加；
    `check(草稿)` → [存不进去的原因]（同 store 写入口那一道），有原因时「保存」灰着、原因摆在下面。"""

    def __init__(self, parent: QWidget | None, *, controls=(), item=None, check=None, own_key: str = "") -> None:
        super().__init__(parent)
        self.setObjectName("inboxItemEditDialog")
        self.setWindowTitle(f"改检查项：{item.label}" if item is not None else "新加检查项")
        self.setModal(True)
        self.setMinimumWidth(T.px(460))
        self._check = check
        self._controls = [(str(k), str(n), tuple(str(o) for o in opts)) for k, n, opts in controls or ()
                          if str(k) != own_key]
        conds = tuple(getattr(item, "conds", ()) or ())
        self._extra = conds[1:]            # 只摆第一条条件，后面几条存的时候照留（「AI 规矩」里手写的那种）
        self._opt_boxes: list = []

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(20), T.px(18), T.px(20), T.px(16))
        col.setSpacing(T.px(10))
        grid = QGridLayout()
        grid.setHorizontalSpacing(T.px(10))
        grid.setVerticalSpacing(T.px(8))
        row = 0

        grid.addWidget(QLabel("名字"), row, 0)
        self.name = QLineEdit(str(getattr(item, "label", "") or ""))
        self.name.setObjectName("inboxItemName")
        self.name.setMaxLength(20)
        grid.addWidget(self.name, row, 1)
        row += 1

        grid.addWidget(QLabel("类型"), row, 0)
        self.kind = QComboBox()
        self.kind.setObjectName("inboxItemKind")
        for code, zh in _KINDS:
            self.kind.addItem(zh, code)
        want = str(getattr(item, "kind", "") or "text")
        self.kind.setCurrentIndex(max(0, [c for c, _z in _KINDS].index(want) if want in dict(_KINDS) else 0))
        grid.addWidget(self.kind, row, 1)
        row += 1

        grid.addWidget(QLabel("选项"), row, 0, Qt.AlignmentFlag.AlignTop)
        self.options = QPlainTextEdit("\n".join(str(o) for o in getattr(item, "options", ()) or ()))
        self.options.setObjectName("inboxItemOptions")
        self.options.setFixedHeight(T.px(84))
        grid.addWidget(self.options, row, 1)
        row += 1

        self.required = QCheckBox("必答")
        self.required.setObjectName("inboxItemRequired")
        self.required.setChecked(bool(getattr(item, "required", True)))
        grid.addWidget(self.required, row, 1)
        row += 1

        grid.addWidget(QLabel("什么时候问"), row, 0, Qt.AlignmentFlag.AlignTop)
        when_col = QVBoxLayout()
        when_col.setSpacing(T.px(4))
        self.when = QComboBox()
        self.when.setObjectName("inboxItemWhen")
        self.when.addItem(NO_CONDITION, "")
        for key, name, _opts in self._controls:
            self.when.addItem(name, key)
        when_col.addWidget(self.when)
        self._opt_host = QWidget()
        self._opt_row = QHBoxLayout(self._opt_host)
        self._opt_row.setContentsMargins(0, 0, 0, 0)
        self._opt_row.setSpacing(T.px(8))
        self._opt_row.addStretch(1)
        when_col.addWidget(self._opt_host)
        self._extra_label = _data_label("inboxItemEditMore")
        when_col.addWidget(self._extra_label)
        grid.addLayout(when_col, row, 1)
        row += 1

        grid.addWidget(QLabel("怎么认"), row, 0)
        self.hint = QLineEdit(str(getattr(item, "hint", "") or ""))
        self.hint.setObjectName("inboxItemHint")
        self.hint.setMaxLength(80)
        grid.addWidget(self.hint, row, 1)
        row += 1

        grid.addWidget(QLabel("理由"), row, 0)
        self.reason = QLineEdit(str(getattr(item, "reason", "") or ""))
        self.reason.setObjectName("inboxItemReason")
        grid.addWidget(self.reason, row, 1)
        grid.setColumnStretch(1, 1)
        col.addLayout(grid)

        self._problems = _data_label("inboxItemEditProblems")
        col.addWidget(self._problems)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("取消")
        set_btn_role(cancel, "ghost")
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        self._save = QPushButton("保存")
        set_btn_role(self._save, "primary")
        self._save.clicked.connect(self.accept)
        btns.addWidget(self._save)
        col.addLayout(btns)
        wire_button_cursors(self)

        first = conds[0] if conds else None
        if first is not None:
            i = self.when.findData(str(first[0]))
            if i >= 0:
                self.when.setCurrentIndex(i)
        self._fill_options(tuple(first[1]) if first is not None else ())
        if self._extra:
            names = {k: n for k, n, _o in self._controls}
            self._extra_label.setText("另有条件：" + "；".join(
                f"{names.get(c, c)}是{'、'.join(o)}" for c, o in self._extra))
        self._extra_label.setVisible(bool(self._extra))

        self.name.textChanged.connect(self._refresh)
        self.kind.currentIndexChanged.connect(self._refresh)
        self.options.textChanged.connect(self._refresh)
        self.required.toggled.connect(self._refresh)
        self.when.currentIndexChanged.connect(lambda _i: (self._fill_options(()), self._refresh()))
        self.hint.textChanged.connect(self._refresh)
        self.reason.textChanged.connect(self._refresh)
        self._refresh()

    def _fill_options(self, picked: tuple) -> None:
        for box in self._opt_boxes:
            self._opt_row.removeWidget(box)
            box.deleteLater()
        self._opt_boxes = []
        key = str(self.when.currentData() or "")
        opts = next((o for k, _n, o in self._controls if k == key), ())
        for n, opt in enumerate(opts):
            box = QCheckBox(opt)
            box.setObjectName("inboxItemWhenOption")
            box.setChecked(opt in picked)
            box.toggled.connect(self._refresh)
            self._opt_row.insertWidget(n, box)        # 末尾那一格是弹簧
            self._opt_boxes.append(box)
        self._opt_host.setVisible(bool(opts))

    def draft(self) -> dict:
        """人填的这一份：{label, kind, options, required, conds, hint, reason}。"""
        kind = str(self.kind.currentData() or "text")
        opts = [ln.strip() for ln in self.options.toPlainText().splitlines() if ln.strip()] if kind == "choice" else []
        conds: list = []
        key = str(self.when.currentData() or "")
        picked = [b.text() for b in self._opt_boxes if b.isChecked()]
        if key and picked:
            conds.append((key, tuple(picked)))
        conds += [(c, tuple(o)) for c, o in self._extra]
        return {"label": self.name.text().strip(), "kind": kind, "options": opts,
                "required": self.required.isChecked(), "conds": conds,
                "hint": self.hint.text().strip(), "reason": self.reason.text().strip()}

    def _refresh(self, *_a) -> None:
        kind = str(self.kind.currentData() or "text")
        self.options.setEnabled(kind == "choice")
        draft = self.draft()
        problems: list = []
        if draft["label"] and self._check is not None:
            try:
                problems = list(self._check(draft) or [])
            except Exception:  # noqa: BLE001 - 查不了就不拦，存的那一步还有 store 那道闸
                problems = []
        key = str(self.when.currentData() or "")
        if key and not any(b.isChecked() for b in self._opt_boxes):
            problems = problems + ["「什么时候问」一个选项都没勾"]
        self._problems.setText("存不进去：" + "；".join(str(p).rstrip("。") for p in problems) if problems else "")
        self._problems.setVisible(bool(problems))
        picked_ok = not key or any(b.isChecked() for b in self._opt_boxes)
        self._save.setEnabled(bool(draft["label"]) and not problems and picked_ok)


class InboxLevelDialog(QDialog):
    """给选中的几项定级别：一格级别 + 一格理由。`exec()` 之后看 `level()` / `reason()`。
    缺省停在这几项现在一样的那个级别，不一样就空着（不替人挑）。"""

    def __init__(self, parent: QWidget | None, *, names=(), current: str = "") -> None:
        super().__init__(parent)
        self.setObjectName("inboxLevelDialog")
        names = [str(n) for n in names or ()]
        self.setWindowTitle(f"定级别：{'、'.join(names[:3])}{' 等' if len(names) > 3 else ''}")
        self.setModal(True)
        self.setMinimumWidth(T.px(380))
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(20), T.px(18), T.px(20), T.px(16))
        col.setSpacing(T.px(10))
        grid = QGridLayout()
        grid.setHorizontalSpacing(T.px(10))
        grid.setVerticalSpacing(T.px(8))
        grid.addWidget(QLabel("级别"), 0, 0)
        self._level = QComboBox()
        self._level.setObjectName("inboxLevelCombo")
        self._level.addItems(list(LEVELS))
        self._level.setCurrentIndex(LEVELS.index(current) if current in LEVELS else -1)
        grid.addWidget(self._level, 0, 1)
        grid.addWidget(QLabel("理由"), 1, 0)
        self._reason = QLineEdit()
        self._reason.setObjectName("inboxLevelReason")
        grid.addWidget(self._reason, 1, 1)
        grid.setColumnStretch(1, 1)
        col.addLayout(grid)
        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("取消")
        set_btn_role(cancel, "ghost")
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        self._save = QPushButton("保存")
        set_btn_role(self._save, "primary")
        self._save.clicked.connect(self.accept)
        btns.addWidget(self._save)
        col.addLayout(btns)
        self._level.currentIndexChanged.connect(self._sync)
        self._sync()
        wire_button_cursors(self)

    def _sync(self, *_a) -> None:
        self._save.setEnabled(self.level() in LEVELS)

    def level(self) -> str:
        return self._level.currentText().strip() if self._level.currentIndex() >= 0 else ""

    def reason(self) -> str:
        return self._reason.text().strip()


class InboxItemsDialog(QDialog):
    """「收件检查项」：一张表 + 新增 / 修改 / 停用 / 恢复 / 删除。动作交给资源页给的回调，做完重读一遍摆上。"""

    #: 测试缝：False = 编辑窗不 exec，改由 `edit_hook(编辑窗)` 替人填、回 True / False（同收件箱补答窗）
    exec_dialogs = True

    def __init__(self, parent: QWidget | None, *, rows=(), controls=(), save=None, stop=None, withdraw=None,
                 reload=None, check=None, levels=None) -> None:
        super().__init__(parent)
        self.setObjectName("inboxItemsDialog")
        self.setWindowTitle("收件检查项")
        self.setModal(True)
        self.resize(T.px(760), T.px(520))
        self._rows: list = []
        self._controls = list(controls or ())
        self._save_cb, self._stop_cb, self._withdraw_cb = save, stop, withdraw
        self._reload_cb, self._check_cb = reload, check
        self._levels_cb = levels
        self.edit_hook = None
        #: 测试缝（同 `edit_hook`）：`exec_dialogs=False` 时定级别那扇小窗交给它替人挑、回 True / False
        self.level_hook = None

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(12))
        col.setSpacing(T.px(8))

        bar = QHBoxLayout()
        bar.setSpacing(T.px(6))
        self._add = QPushButton("新增")
        self._edit = QPushButton("修改")
        self._level = QPushButton("级别")
        self._stop = QPushButton("停用")
        self._restore = QPushButton("恢复")
        self._delete = QPushButton("删除")
        for b in (self._add, self._edit, self._level, self._stop, self._restore, self._delete):
            set_btn_role(b, "outline")
            bar.addWidget(b)
        bar.addStretch(1)
        col.addLayout(bar)

        self._table = QTableWidget(0, len(_COLUMNS))
        self._table.setObjectName("inboxItemsTable")
        self._table.setHorizontalHeaderLabels(list(_COLUMNS))
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        head = self._table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        head.setStretchLastSection(True)
        col.addWidget(self._table, stretch=1)

        self._said = _data_label("inboxItemsSaid")
        col.addWidget(self._said)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close = QPushButton("关闭")
        set_btn_role(close, "ghost")
        close.clicked.connect(self.accept)
        foot.addWidget(close)
        col.addLayout(foot)
        wire_button_cursors(self)

        self._add.clicked.connect(lambda: self.edit(None))
        self._edit.clicked.connect(self._edit_selected)
        self._level.clicked.connect(self.level_selected)
        self._stop.clicked.connect(self.stop_selected)
        self._restore.clicked.connect(self.restore_selected)
        self._delete.clicked.connect(self.delete_selected)
        self._table.itemSelectionChanged.connect(self._sync_buttons)
        self._table.itemDoubleClicked.connect(lambda _it: self._edit_selected())
        self.show_rows(rows, controls)

    # ------------------------------------------------------------ 摆

    def show_rows(self, rows, controls=None) -> None:
        if controls is not None:
            self._controls = list(controls)
        keep = {r.key for r in self.selected()}
        self._rows = list(rows or [])
        self._table.setRowCount(len(self._rows))
        for i, r in enumerate(self._rows):
            level = str(getattr(r, "level", "") or "") or ("必答" if r.required else "可不填")
            cells = (r.label, _KIND_ZH.get(r.kind, r.kind), level, r.when or NO_CONDITION, r.source, r.status)
            for j, text in enumerate(cells):
                item = QTableWidgetItem(str(text or ""))
                self._table.setItem(i, j, item)
        self._table.resizeColumnsToContents()
        self._table.clearSelection()
        for i, r in enumerate(self._rows):
            if r.key in keep:
                self._table.selectRow(i)
        self._sync_buttons()

    def selected(self) -> list:
        model = self._table.selectionModel()
        if model is None:
            return []
        idx = sorted({i.row() for i in model.selectedRows()})
        return [self._rows[i] for i in idx if 0 <= i < len(self._rows)]

    def _sync_buttons(self) -> None:
        rows = self.selected()
        own = [r for r in rows if r.source == SOURCE_OWN]
        shipped = [r for r in rows if r.source != SOURCE_OWN]
        self._edit.setEnabled(len(rows) == 1 and bool(own))
        # 定级别：在用的（含改过级别的），本厂加的有改法在等也行；停用了的、还没生效的新项不行
        self._level.setEnabled(bool(rows) and all(r.status in _LIVE or (r.source == SOURCE_OWN and r.status == "改法待确认")
                                                  for r in rows))
        self._stop.setEnabled(bool(rows) and not own and all(r.status in _LIVE for r in shipped))
        self._restore.setEnabled(bool(rows) and all(self._restore_ref(r) for r in rows))
        self._delete.setEnabled(bool(rows) and not shipped and all(r.ref for r in own))

    @staticmethod
    def _restore_ref(r) -> str:
        """「恢复」撤哪一条：随程序发的停用了的撤停用；别的撤定过的级别（2026-10-14）。没有可撤的回空串。"""
        if r.source != SOURCE_OWN and r.status in (_OFF, _OFF_PENDING) and r.ref:
            return r.ref
        return str(getattr(r, "level_ref", "") or "")

    def _say(self, text: str) -> None:
        self._said.setText(str(text or ""))

    def _reload(self) -> None:
        if self._reload_cb is None:
            return
        try:
            rows, controls = self._reload_cb()
        except Exception as exc:  # noqa: BLE001 - 读不出就留着手上那一份
            self._say(f"没重读出来：{errtext.said(exc)}")
            return
        self.show_rows(rows, controls)

    # ------------------------------------------------------------ 动作

    def _edit_selected(self) -> None:
        rows = self.selected()
        if len(rows) == 1 and rows[0].source == SOURCE_OWN:
            self.edit(rows[0])

    def edit(self, row) -> bool:
        """新加（`row` 为 None）或改一项。返回存没存。"""
        item = getattr(row, "item", None) if row is not None else None
        own_key = str(getattr(row, "key", "") or "")
        ref = str(getattr(row, "ref", "") or "")

        def check(draft):
            return self._check_cb(draft, ref) if self._check_cb is not None else []

        dlg = InboxItemEditDialog(self, controls=self._controls, item=item if item is not None else row,
                                  check=check, own_key=own_key)
        try:
            if self.exec_dialogs:
                ok = dlg.exec() == QDialog.DialogCode.Accepted
            else:
                ok = bool(self.edit_hook(dlg)) if self.edit_hook is not None else False
            if not ok or self._save_cb is None:
                return False
            done, said = self._save_cb(dlg.draft(), ref)
        finally:
            dlg.deleteLater()
        self._say(said)
        self._reload()
        return bool(done)

    def level_selected(self) -> str:
        """给选中的几项定级别（2026-10-14）。返回那一句（没定 = 空串）。"""
        rows = self.selected()
        if not rows or self._levels_cb is None or not self._level.isEnabled():
            return ""
        now = {str(getattr(r, "level", "") or "") for r in rows}
        dlg = InboxLevelDialog(self, names=[r.label for r in rows], current=now.pop() if len(now) == 1 else "")
        try:
            if self.exec_dialogs:
                ok = dlg.exec() == QDialog.DialogCode.Accepted
            else:
                ok = bool(self.level_hook(dlg)) if self.level_hook is not None else False
            if not ok or not dlg.level():
                return ""
            level, reason = dlg.level(), dlg.reason()
        finally:
            dlg.deleteLater()
        said = self._levels_cb([(r.key, str(getattr(r, "level_ref", "") or "")) for r in rows], level, reason)
        self._say(said)
        self._reload()
        return said

    def stop_selected(self) -> str:
        rows = [r for r in self.selected() if r.source != SOURCE_OWN and r.status in _LIVE]
        if not rows or self._stop_cb is None:
            return ""
        said = self._stop_cb([r.key for r in rows])
        self._say(said)
        self._reload()
        return said

    def restore_selected(self) -> str:
        refs = [ref for ref in (self._restore_ref(r) for r in self.selected()) if ref]
        if not refs or self._withdraw_cb is None:
            return ""
        said = self._withdraw_cb(refs)
        self._say(said)
        self._reload()
        return said

    def delete_selected(self) -> str:
        rows = [r for r in self.selected() if r.source == SOURCE_OWN and r.ref]
        if not rows or self._withdraw_cb is None:
            return ""
        # 定过级别的连那一条一起删：项都没了，留着那一条只会在说明里报「没用上」
        refs = [r.ref for r in rows] + [str(r.level_ref) for r in rows if getattr(r, "level_ref", "")]
        said = self._withdraw_cb(refs)
        self._say(said)
        self._reload()
        return said


# ---------------------------------------------------------------- 给 Win7 模态那一关与界面护栏建窗用

def demo_kwargs() -> dict:
    """示例数据（不连库、不调模型）：两项随程序发的（一项停用了）、一项本厂加的单选。名字是通用写法。"""
    from bll.inbox.custom_items import CustomItem, Row

    paid = CustomItem(label="付款方式", kind="choice", options=("现金", "转账"), required=True,
                      hint="合同末尾写的付款方式", page_id=7, status="confirmed")
    rows = [
        Row(key="customer", label="客户名称", kind="text", required=True, when="", source="随程序发",
            status=_ON, level="重要"),
        Row(key="gas", label="充气", kind="choice", required=False, when="", source="随程序发",
            status="改过级别", level="必答", level_ref="rule:8", options=("氩气", "否", "其他")),
        Row(key="transport", label="运输方式", kind="choice", required=True, when="", source="随程序发",
            status=_OFF, ref="rule:6", options=("客户自提", "我司送货（附位置）")),
        Row(key="c7", label=paid.label, kind=paid.kind, required=True, when="", source=SOURCE_OWN, status=_ON,
            ref="rule:7", item=paid, hint=paid.hint, options=paid.options),
    ]
    controls = [("c7", "付款方式", ("现金", "转账"))]
    return {"rows": rows, "controls": controls, "save": lambda _d, _r: (False, ""), "stop": lambda _k: "",
            "withdraw": lambda _r: "", "reload": lambda: (rows, controls), "check": lambda _d, _r: [],
            "levels": lambda _p, _l, _r: ""}


__all__ = ["InboxItemsDialog", "InboxItemEditDialog", "InboxLevelDialog", "demo_kwargs"]

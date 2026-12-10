"""「核对明细」：扫描件读出来的合同录进 ERP 之前，人逐行改、逐行勾「核对过」（2026-11-21，业务在 `bll/erp_api/scan_review.py`）。

用户拍板「窗里能改、逐行勾核对」（同 2026-08-27「扫描件识别结果必须人工逐项核对后才入库」）。摆法：
- 上面「抬头」几格（需方、项目名称、订货 / 交货日期）能改，一格「抬头核对过」；
- 「逐片明细」一行一片：第一列「核对过」（缺省不勾），编号、产品名称、宽、高、数量、单价能改；面积、金额两列只摆
  （合同上写的数；ERP 照尺寸单价自己算），对不上宽 × 高 × 数量、面积 × 单价的那一格铺淡红底（只标、不拦）；
  「加一行」「删掉选中的行」（扫描件漏认、多认一行时用；打在最后选过的那张表上，逐片明细或附加计费，
  一行都没选中说「没有选中行。」——2026-11-26 查无反应的键）；
- 有附加计费时下面一张同样的表。
- 「确定」：抬头勾了、每一行都勾了、写的数认得出才关窗，不然那一句写在窗底下（这一下的结果）。

一件业务都不做：`result()` 交回改好的待录入单（`scan_review.apply`），读 ERP、录 ERP 由 `activity/erp_push_flow` 办。
铁律 12：窗上的字只有名字（表头、键、「核对过」）、数据（格子里的字）与这一下的结果。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll.erp_api import scan_review as sr
from ui.styles.loader import set_btn_role
from ui.widgets.line_icons import token_color
from ui.widgets.min_rows import keep_rows

#: 每一行认的是原待录入单里的第几行（新加的行是 None）
_INDEX_ROLE = Qt.ItemDataRole.UserRole + 51


def _text_item(text: str, *, editable: bool) -> QTableWidgetItem:
    it = QTableWidgetItem(str(text if text is not None else ""))
    flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
    if editable:
        flags |= Qt.ItemFlag.ItemIsEditable
    it.setFlags(flags)
    return it


def _check_item(index) -> QTableWidgetItem:
    it = QTableWidgetItem("")
    it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
    it.setCheckState(Qt.CheckState.Unchecked)
    it.setData(_INDEX_ROLE, index)
    return it


class _RowsTable(QTableWidget):
    """一张核对表：第 0 列「核对过」，后面是能改的几列，再后面是只摆的几列。"""

    def __init__(self, name: str, fields, shown, numbers: set, flagger, parent=None) -> None:
        super().__init__(0, 1 + len(fields) + len(shown), parent)
        self.setObjectName(name)
        self._fields = tuple(fields)
        self._shown = tuple(shown)
        self._numbers = set(numbers)
        self._flagger = flagger
        self._filling = False
        self.setHorizontalHeaderLabels([sr.CHECK_COLUMN] + [n for _k, n in self._fields] + [n for _k, n in self._shown])
        self.verticalHeader().setVisible(False)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
                             | QAbstractItemView.EditTrigger.AnyKeyPressed)
        self.itemChanged.connect(self._on_changed)
        keep_rows(self)                                  # 起码看得见三行（铁律 13）

    def fill(self, rows: list[dict]) -> None:
        self._filling = True
        try:
            self.setRowCount(0)
            for i, row in enumerate(rows):
                self._append(row, i)
        finally:
            self._filling = False
        self.resizeColumnsToContents()

    def add_blank(self) -> None:
        self._filling = True
        try:
            self._append({}, None)
        finally:
            self._filling = False
        self.setCurrentCell(self.rowCount() - 1, 1)

    def _append(self, row: dict, index) -> None:
        r = self.rowCount()
        self.insertRow(r)
        self.setItem(r, 0, _check_item(index))
        for c, (key, _name) in enumerate(self._fields, start=1):
            self.setItem(r, c, _text_item(row.get(key, ""), editable=True))
        base = 1 + len(self._fields)
        for c, (key, _name) in enumerate(self._shown, start=base):
            self.setItem(r, c, _text_item(row.get(key, ""), editable=False))
        self._paint(r)

    def selected_rows(self) -> list[int]:
        return sorted({i.row() for i in self.selectedIndexes()})

    def drop_selected(self) -> int:
        """删掉选中的那几行；回删了几行（0 = 没有选中）。"""
        rows = self.selected_rows()
        for r in reversed(rows):
            self.removeRow(r)
        return len(rows)

    def row_values(self, r: int) -> dict:
        out: dict = {}
        for c, (key, _name) in enumerate(list(self._fields) + list(self._shown), start=1):
            it = self.item(r, c)
            out[key] = it.text() if it is not None else ""
        chk = self.item(r, 0)
        out["_index"] = chk.data(_INDEX_ROLE) if chk is not None else None
        return out

    def rows(self) -> list[dict]:
        return [self.row_values(r) for r in range(self.rowCount())]

    def unchecked(self) -> int:
        return sum(1 for r in range(self.rowCount())
                   if self.item(r, 0) is None or self.item(r, 0).checkState() != Qt.CheckState.Checked)

    def _paint(self, r: int) -> None:
        flags = self._flagger(self.row_values(r))
        red = QBrush(token_color("state.errorSoft"))
        cols = {key: c for c, (key, _n) in enumerate(list(self._fields) + list(self._shown), start=1)}
        for key, c in cols.items():
            it = self.item(r, c)
            if it is None:
                continue
            bad = key in flags or (key in self._numbers and not sr.is_number(it.text()))
            it.setBackground(red if bad else QBrush())

    def _on_changed(self, item: QTableWidgetItem) -> None:
        if self._filling or item is None or item.column() == 0:
            return
        self._filling = True
        try:
            self._paint(item.row())
        finally:
            self._filling = False


class ErpScanReviewDialog(QDialog):
    """`exec()` 回 1 = 人点了「确定」、而且抬头与每一行都勾了核对过；`result_draft()` 交回改好的那一份。"""

    def __init__(self, draft: dict, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("erpScanReviewDialog")
        self.setWindowTitle(sr.TITLE)
        self.setModal(True)
        self.resize(960, 640)
        self._draft = dict(draft or {})
        self._result: dict | None = None
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)

        v.addWidget(QLabel(sr.FIELD_HEAD))
        form = QFormLayout()
        form.setSpacing(6)
        self._head: dict[str, QLineEdit] = {}
        for key, name in sr.HEAD_FIELDS:
            edit = QLineEdit(str(self._draft.get(key) or ""))
            edit.setObjectName(f"erpScanHead_{key}")
            edit.setAccessibleName(name)
            form.addRow(name, edit)
            self._head[key] = edit
        self._head_check = QCheckBox(sr.HEAD_CHECK)
        self._head_check.setObjectName("erpScanHeadCheck")
        form.addRow("", self._head_check)
        v.addLayout(form)

        v.addWidget(QLabel(sr.FIELD_ITEMS))
        self._items = _RowsTable("erpScanItems", sr.ITEM_FIELDS, sr.ITEM_SHOWN, sr.ITEM_NUMBERS, sr.item_flags, self)
        self._items.fill(list(self._draft.get("items") or []))
        v.addWidget(self._items, 3)
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        add = QPushButton(sr.ADD_ROW)
        add.setObjectName("erpScanAddRow")
        set_btn_role(add, "ghost")
        add.clicked.connect(lambda _=False: self.add_row())
        h.addWidget(add)
        drop = QPushButton(sr.DROP_ROWS)
        drop.setObjectName("erpScanDropRows")
        set_btn_role(drop, "ghost")
        drop.clicked.connect(lambda _=False: self.drop_rows())
        h.addWidget(drop)
        h.addStretch(1)
        v.addWidget(row)

        extras = list(self._draft.get("contract_extras") or [])
        self._extras = _RowsTable("erpScanExtras", sr.EXTRA_FIELDS, sr.EXTRA_SHOWN, sr.EXTRA_NUMBERS,
                                  sr.extra_flags, self)
        self._extras.fill(extras)
        self._extras_title = QLabel(sr.FIELD_EXTRAS)
        v.addWidget(self._extras_title)
        v.addWidget(self._extras, 1)
        self._extras_title.setVisible(bool(extras))
        self._extras.setVisible(bool(extras))
        # 「加一行」「删掉选中的行」打在人最后在哪张表上选的那一张（2026-11-26：原先只认逐片那张，在附加计费那张表上
        # 选了一行点「删掉选中的行」什么都不发生）；在一张表上选中时另一张的选中清掉，免得一下删了两张表上的行
        self._active = self._items
        self._items.itemSelectionChanged.connect(lambda: self._on_selected(self._items))
        self._extras.itemSelectionChanged.connect(lambda: self._on_selected(self._extras))

        self._status = QLabel("")
        self._status.setObjectName("erpScanStatus")
        self._status.setWordWrap(True)
        v.addWidget(self._status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText(sr.OK_TEXT)
        ok.setObjectName("erpScanOk")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(sr.CANCEL_TEXT)
        buttons.accepted.connect(self.try_accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    # ---- 加行 / 删行 ----
    def _on_selected(self, table: _RowsTable) -> None:
        if not table.selectedIndexes():
            return
        self._active = table
        other = self._extras if table is self._items else self._items
        if other.selectedIndexes():
            other.blockSignals(True)
            try:
                other.clearSelection()
            finally:
                other.blockSignals(False)
            other.viewport().update()

    def add_row(self) -> None:
        """「加一行」：加在人最后选过的那张表上（缺省逐片明细）。"""
        table = self._active if not self._active.isHidden() else self._items
        table.add_blank()
        self._status.setText("")

    def drop_rows(self) -> int:
        """「删掉选中的行」：删人选中的那几行（逐片明细或附加计费）；一行都没选中说一句。回删了几行。"""
        for table in (self._active, self._items, self._extras):
            if table.selected_rows():
                n = table.drop_selected()
                self._status.setText("")
                return n
        self._status.setText(sr.NO_ROW_SELECTED)
        return 0

    # ---- 点 ----
    def try_accept(self) -> bool:
        """点「确定」：还没勾的、写了不是数的、一行都没有，说在窗底下、不关窗。"""
        said = self._problem()
        if said:
            self._status.setText(said)
            return False
        self._result = sr.apply(self._draft, {k: e.text() for k, e in self._head.items()},
                                self._items.rows(), self._extras.rows())
        self.accept()
        return True

    def _problem(self) -> str:
        if self._items.rowCount() == 0:
            return sr.NO_PIECES
        bad = (sr.bad_numbers(self._items.rows(), sr.ITEM_NUMBERS, sr.ITEM_FIELDS)
               + sr.bad_numbers(self._extras.rows(), sr.EXTRA_NUMBERS, sr.EXTRA_FIELDS))
        if bad:
            return bad[0]
        if not self._head_check.isChecked():
            return sr.HEAD_NOT_CHECKED
        left = self._items.unchecked() + self._extras.unchecked()
        if left:
            return sr.NOT_CHECKED.format(n=left)
        return ""

    def result_draft(self) -> dict | None:
        return self._result

# -*- coding: utf-8 -*-
"""客户页的两扇窗（明言大脑手机版服务器契约 v0.31）：「从执照读出来的」核对窗、「开票申请」明细窗。

- `LicenseReadDialog`：读出来的三格（名称 / 统一社会信用代码 / 住所）每格一行勾选框 + 读出来的字 + 表单里现在的字；
  缺省勾哪几格由 `bll.brain.invoice_form.default_checked` 定（校验位对不上的信用代码不勾、和表单一样的不给勾）；
  服务器给的那几句提醒（`warnings`）原样摆（数据）。点「填进表单」→ `chosen()` 是勾上的那几格，还没保存。
- `InvoiceRequestDialog`：上面购买方五格（服务器预检回的，没填的格写「没填」）、服务器的提醒、申请人与日期，
  下面客户项目名称 / 备注 / 明细表（可一行不填）/ 加工费，「出 Excel」把表翻成请求体（`invoice_form.build_body`，
  认不出的格当场说是哪一格、窗不关）→ `body()`。金额不在这里算（服务器算、写进表里）。

界面只摆名字、数据与结果（铁律 12）：数据那几枚标签都挂 `customerHint`（`tests/hint_allowlist.py` 的数据标签）。
QDialog 不是 QMessageBox（后者在 PySide2 离屏上段错误）；测试直接建出来、用 `set_cell` / `make` 替人填、替人点。
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll.brain import invoice_form as F
from bll.brain import present
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors


def _data(text: str) -> QLabel:
    lab = QLabel(present.plain(text))
    lab.setObjectName("customerHint")
    lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setWordWrap(True)
    return lab


def _name(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("customerFieldLabel")
    return lab


def _buttons(parent: QDialog, ok_text: str, on_ok) -> QHBoxLayout:
    row = QHBoxLayout()
    row.addStretch()
    cancel = QPushButton("取消")
    set_btn_role(cancel, "ghost")
    cancel.clicked.connect(lambda _c=False: parent.reject())
    ok = QPushButton(ok_text)
    set_btn_role(ok, "primary")
    ok.clicked.connect(lambda _c=False: on_ok())
    ok.setDefault(True)
    row.addWidget(cancel)
    row.addWidget(ok)
    parent._ok_btn = ok                    # 测试替人点
    return row


class LicenseReadDialog(QDialog):
    """核对读出来的三格。`chosen()`：勾上的 {键: 读出来的字}。"""

    def __init__(self, parent: Optional[QWidget], result: Mapping[str, Any], current: Mapping[str, str]) -> None:
        super().__init__(parent)
        self.setWindowTitle(F.READ_TITLE)
        self.setObjectName("licenseReadDialog")
        self._values = F.read_values(result)
        checked = F.default_checked(result, current)
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(20), T.px(18), T.px(20), T.px(16))
        col.setSpacing(T.px(10))
        for w in result.get("warnings") or ():
            col.addWidget(_data(str(w)))
        self._boxes: Dict[str, QCheckBox] = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(T.px(12))
        grid.setVerticalSpacing(T.px(8))
        for i, key in enumerate(F.READ_KEYS):
            value = self._values.get(key, "")
            now = str(current.get(key) or "").strip()
            box = QCheckBox(F.READ_LABELS[key])
            box.setChecked(key in checked)
            box.setEnabled(bool(value) and value != now)
            self._boxes[key] = box
            grid.addWidget(box, i, 0)
            grid.addWidget(_data(value or F.EMPTY_CELL), i, 1)
            grid.addWidget(_data(f"现在：{now}" if now and now != value else ""), i, 2)
        grid.setColumnStretch(1, 1)
        col.addLayout(grid)
        col.addLayout(_buttons(self, F.READ_APPLY, self.accept))
        wire_button_cursors(self)
        self.resize(T.px(560), self.sizeHint().height())

    def chosen(self) -> Dict[str, str]:
        return {k: self._values[k] for k, b in self._boxes.items() if b.isChecked() and b.isEnabled()}


class InvoiceRequestDialog(QDialog):
    """开票申请明细。`body()`：点「出 Excel」认过的请求体（没点 / 取消 = None）。"""

    def __init__(self, parent: Optional[QWidget], draft: Mapping[str, Any]) -> None:
        super().__init__(parent)
        name = str(draft.get("customer_name") or "")
        self.setWindowTitle(f"{F.INVOICE_TITLE} · {present.plain(name)}" if name else F.INVOICE_TITLE)
        self.setObjectName("invoiceRequestDialog")
        self._draft = dict(draft)
        self._body: Optional[Dict[str, Any]] = None
        self._rate = F.percent_text(draft.get("tax_rate_default"))
        self._max = int(draft.get("max_items") or 20)
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(20), T.px(18), T.px(20), T.px(16))
        col.setSpacing(T.px(10))

        # 购买方五格（数据）
        buyer = draft.get("buyer") if isinstance(draft.get("buyer"), Mapping) else {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(T.px(12))
        grid.setVerticalSpacing(T.px(6))
        for i, (key, label) in enumerate(F.BUYER_ROWS):
            grid.addWidget(_name(label), i, 0)
            grid.addWidget(_data(str(buyer.get(key) or "").strip() or F.EMPTY_CELL), i, 1)
        grid.setColumnStretch(1, 1)
        col.addLayout(grid)
        for w in draft.get("warnings") or ():
            col.addWidget(_data(str(w)))
        missing = [str(x) for x in draft.get("missing") or ()]
        if missing:
            col.addWidget(_data("没填：" + "、".join(missing)))
        col.addWidget(_data(f"申请人：{draft.get('applicant') or ''} · 申请日期：{draft.get('date') or ''}"))

        form = QGridLayout()
        form.setHorizontalSpacing(T.px(12))
        form.setVerticalSpacing(T.px(6))
        self._project = QLineEdit()
        self._project.setObjectName("invoiceProject")
        self._remark = QPlainTextEdit()
        self._remark.setObjectName("invoiceRemark")
        self._remark.setFixedHeight(T.px(56))
        self._fee = QLineEdit()
        self._fee.setObjectName("invoiceFee")
        form.addWidget(_name(F.FIELD_PROJECT), 0, 0)
        form.addWidget(self._project, 0, 1)
        form.addWidget(_name(F.FIELD_REMARK), 1, 0)
        form.addWidget(self._remark, 1, 1)
        form.setColumnStretch(1, 1)
        col.addLayout(form)

        self._table = QTableWidget(0, len(F.ITEM_COLUMNS))
        self._table.setObjectName("invoiceItems")
        self._table.setHorizontalHeaderLabels([n for _k, n in F.ITEM_COLUMNS])
        self._table.verticalHeader().setVisible(False)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setMinimumHeight(T.px(160))
        col.addWidget(self._table, stretch=1)
        rows = QHBoxLayout()
        self._add_btn = QPushButton(F.INVOICE_ADD_ROW)
        set_btn_role(self._add_btn, "ghost")
        self._add_btn.clicked.connect(lambda _c=False: self.add_row())
        self._drop_btn = QPushButton(F.INVOICE_DROP_ROW)
        set_btn_role(self._drop_btn, "ghost")
        self._drop_btn.clicked.connect(lambda _c=False: self._drop_row())
        rows.addWidget(self._add_btn)
        rows.addWidget(self._drop_btn)
        rows.addStretch()
        rows.addWidget(_name(F.FIELD_FEE))
        rows.addWidget(self._fee)
        col.addLayout(rows)

        self._error = _data("")
        self._error.hide()
        col.addWidget(self._error)
        col.addLayout(_buttons(self, F.INVOICE_MAKE, self._make))
        wire_button_cursors(self)
        self.add_row()
        self.resize(T.px(900), T.px(620))

    # ---------------------------------------------------------------- 表

    def add_row(self) -> int:
        if self._table.rowCount() >= self._max:
            return -1
        r = self._table.rowCount()
        self._table.insertRow(r)
        for c, (key, _n) in enumerate(F.ITEM_COLUMNS):
            self._table.setItem(r, c, QTableWidgetItem(self._rate if key == "tax_rate" else ""))
        self._add_btn.setEnabled(self._table.rowCount() < self._max)
        return r

    def _drop_row(self) -> None:
        r = self._table.currentRow()
        if r < 0:
            r = self._table.rowCount() - 1
        if r >= 0:
            self._table.removeRow(r)
        self._add_btn.setEnabled(self._table.rowCount() < self._max)

    def set_cell(self, row: int, key: str, text: str) -> None:
        c = [k for k, _n in F.ITEM_COLUMNS].index(key)
        self._table.item(row, c).setText(str(text))

    def _rows(self) -> List[Dict[str, str]]:
        out = []
        for r in range(self._table.rowCount()):
            out.append({key: (self._table.item(r, c).text() if self._table.item(r, c) else "")
                        for c, (key, _n) in enumerate(F.ITEM_COLUMNS)})
        return out

    # ---------------------------------------------------------------- 出

    def _make(self) -> None:
        body, err = F.build_body(self._rows(), project=self._project.text(),
                                 remark=self._remark.toPlainText(), fee=self._fee.text())
        if body is None:
            self._error.setText(err)
            self._error.show()
            return
        self._body = body
        self.accept()

    def make(self) -> None:
        """替人点「出 Excel」（测试）。"""
        self._make()

    def body(self) -> Optional[Dict[str, Any]]:
        return self._body

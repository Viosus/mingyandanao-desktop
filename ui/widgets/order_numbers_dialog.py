"""「订单号」那一窗（2026-12-12 用户第 1 条：「一个订单文件夹可以对应几个 ERP 的订单号……『订单号』那一格能写几个号，
哪一个都能删，哪一个当订单号由人挑（第一个）」）。资源页「填订单号 / 改订单号」（订单概况那颗键、订单右键）弹它。

摆法：两列小表「用作 | 号」——第一行「用作」写「订单号」（`orders.order_no`），后面几行写「另记」（这个文件夹另记的号，
`order-jx:<号>`）；「号」那一列能改。几颗键：「加一个号」（末尾加一行、当场编辑）、「删掉选中的号」、「设为订单号」
（选中那一行挪到最上面）、「取消」「确定」。一个号都没有时开出来就是一行空着、在编辑。

「确定」之前核一遍形态与重复（`order_ops.numbers_problem`，不连库）：不对的那一句（这一下的结果）写在窗底下、窗不关；
一个号是不是在别的单上要连库查，窗关了之后由 `order_ops.set_order_numbers` 判、照实说。

零业务逻辑：`numbers()` 交回人填的那几个号（照表上的先后，去掉空着的），整组换由调用方做。字只有名字（铁律 12，在
`bll/store/folder_actions.py`），表格起码看得见三行（铁律 13，`keep_rows`）。QDialog 不是 QMessageBox（后者在 PySide2 +
offscreen 上必段错误），Win7 弹窗关真 exec 得到。
"""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll.store import folder_actions as fa
from bll.widgets import format_text as _ft
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.min_rows import keep_rows

#: 「号」那一列（下标）
NO_COL = 1


def _role_item(text: str) -> QTableWidgetItem:
    it = QTableWidgetItem(text)
    it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
    return it


def _no_item(text: str) -> QTableWidgetItem:
    it = QTableWidgetItem(str(text or ""))
    it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEditable)
    return it


class OrderNumbersDialog(QDialog):
    """`OrderNumbersDialog(["JX…", "JX…"], title="改订单号").exec()`；确定之后 `numbers()` 交回那一组号。"""

    def __init__(self, numbers=(), *, title: str = fa.CHANGE_NO_LABEL, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("orderNumbersDialog")
        self.setWindowTitle(title or fa.CHANGE_NO_LABEL)
        self.setModal(True)
        self.setMinimumWidth(T.px(380))

        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(12))
        v.setSpacing(T.px(8))

        self._table = QTableWidget(0, len(fa.ORDER_NOS_COLUMNS))
        self._table.setObjectName("orderNosTable")
        self._table.setHorizontalHeaderLabels(list(fa.ORDER_NOS_COLUMNS))
        self._table.verticalHeader().setVisible(False)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                    | QAbstractItemView.EditTrigger.EditKeyPressed
                                    | QAbstractItemView.EditTrigger.AnyKeyPressed)
        head = self._table.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(NO_COL, QHeaderView.ResizeMode.Stretch)
        keep_rows(self._table)                            # 起码看得见三行（铁律 13）
        v.addWidget(self._table)

        keys = QHBoxLayout()
        self._add = QPushButton(fa.ORDER_NO_ADD)
        self._add.setObjectName("orderNosAdd")
        self._drop = QPushButton(fa.ORDER_NO_DROP)
        self._drop.setObjectName("orderNosDrop")
        self._primary = QPushButton(fa.ORDER_NO_MAKE_PRIMARY)
        self._primary.setObjectName("orderNosPrimary")
        for b in (self._add, self._drop, self._primary):
            set_btn_role(b, "outline")
            b.setAutoDefault(False)
            keys.addWidget(b)
        keys.addStretch()
        v.addLayout(keys)
        self._add.clicked.connect(self.add_number)
        self._drop.clicked.connect(self.drop_selected)
        self._primary.clicked.connect(self.make_primary)

        # 这一下的结果（形态不对、写了两遍、没有选中号）；闲着为空（铁律 12）
        self._status = QLabel("")
        self._status.setObjectName("orderNosStatus")
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        v.addWidget(self._status)

        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton(_ft.CANCEL)
        set_btn_role(cancel, "muted")
        cancel.setAutoDefault(False)
        cancel.setDefault(False)
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self._ok = QPushButton(fa.ORDER_NO_OK)
        self._ok.setObjectName("orderNosOk")
        set_btn_role(self._ok, "primary")
        self._ok.setAutoDefault(False)              # 在「号」那一格里按回车是交这一格，不是关窗
        self._ok.clicked.connect(self.try_accept)
        row.addWidget(self._ok)
        v.addLayout(row)

        for no in [str(n).strip() for n in numbers or () if str(n or "").strip()]:
            self._append(no)
        if self._table.rowCount() == 0:
            self.add_number()
        else:
            self._table.selectRow(0)
        wire_button_cursors(self)

    # ---- 表 ----
    def _append(self, no: str) -> int:
        r = self._table.rowCount()
        self._table.insertRow(r)
        self._table.setItem(r, 0, _role_item(""))
        self._table.setItem(r, NO_COL, _no_item(no))
        self._sync_roles()
        return r

    def _sync_roles(self) -> None:
        """「用作」那一格跟着先后写：第一行「订单号」，后面几行「另记」。"""
        for r in range(self._table.rowCount()):
            it = self._table.item(r, 0)
            if it is None:
                it = _role_item("")
                self._table.setItem(r, 0, it)
            it.setText(fa.ORDER_NO_PRIMARY if r == 0 else fa.ORDER_NO_EXTRA)

    def _picked(self) -> int:
        rows = sorted({i.row() for i in self._table.selectedIndexes()})
        if rows:
            return rows[0]
        cur = self._table.currentRow()
        return cur if 0 <= cur < self._table.rowCount() else -1

    def _commit_editor(self) -> None:
        """正在编辑的那一格先交上（人可能还在格子里打字就点了键）：当前格换走一下，视图就把编辑器里的字交上、关掉编辑器
        （`QAbstractItemView.currentChanged`），再换回来。"""
        state = getattr(self._table, "state", None)          # 受保护的成员：两套绑定都给 Python 建的对象开着，拿不到就照交一遍
        if callable(state) and state() != QAbstractItemView.State.EditingState:
            return
        idx = self._table.currentIndex()
        if not idx.isValid():
            return
        self._table.setCurrentIndex(QModelIndex())
        self._table.setCurrentIndex(idx)

    def add_number(self) -> None:
        """「加一个号」：末尾加一行空着的、当场编辑。"""
        self._commit_editor()
        r = self._append("")
        self._table.setCurrentCell(r, NO_COL)
        self._table.selectRow(r)
        self._table.editItem(self._table.item(r, NO_COL))
        self._status.setText("")

    def drop_selected(self) -> None:
        """「删掉选中的号」：删掉选中那一行（删的是第一行，下一行就成了订单号）。"""
        self._commit_editor()
        r = self._picked()
        if r < 0:
            self._status.setText(fa.ORDER_NO_NONE_PICKED)
            return
        self._table.removeRow(r)
        self._sync_roles()
        if self._table.rowCount():
            self._table.selectRow(min(r, self._table.rowCount() - 1))
        self._status.setText("")

    def make_primary(self) -> None:
        """「设为订单号」：选中那一行挪到最上面（它就成了订单号，原来的订单号挪到「另记」里）。"""
        self._commit_editor()
        r = self._picked()
        if r < 0:
            self._status.setText(fa.ORDER_NO_NONE_PICKED)
            return
        if r > 0:
            it = self._table.item(r, NO_COL)
            no = it.text() if it is not None else ""
            self._table.removeRow(r)
            self._table.insertRow(0)
            self._table.setItem(0, 0, _role_item(""))
            self._table.setItem(0, NO_COL, _no_item(no))
            self._sync_roles()
        self._table.selectRow(0)
        self._status.setText("")

    # ---- 交回去 ----
    def raw_numbers(self) -> list[str]:
        """表上那几格的字（照先后、去掉首尾空白，空着的也在）。"""
        out = []
        for r in range(self._table.rowCount()):
            it = self._table.item(r, NO_COL)
            out.append(it.text().strip() if it is not None else "")
        return out

    def numbers(self) -> list[str]:
        """人填的那一组号（照表上的先后，去掉空着的；第一个当订单号）。"""
        return [n for n in self.raw_numbers() if n]

    def try_accept(self) -> bool:
        """「确定」：形态与重复都对才关窗；不对把原因写在窗底下、窗不关。"""
        from bll.store.order_ops import numbers_problem

        self._commit_editor()
        problem = numbers_problem(self.raw_numbers())
        if problem:
            self._status.setText(problem)
            return False
        self._status.setText("")
        self.accept()
        return True

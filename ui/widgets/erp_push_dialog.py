"""「录进 ERP」那一窗（2026-11-18，`bll/erp_api`）：把合同对上 ERP 的客户、项目、产品、销售合同摆给人看，
对不上的就地挑，点「录进 ERP」才录（铁律 2：参数原值回显、点了才执行）。

零业务逻辑：对法、问题、怎么录都在 `bll/erp_api/order_push.py`；这扇窗只摆 `Plan`、把人挑的交回 `order_push.choose_*`。
人挑过的客户 / 产品 / 项目由 `choose_*` 记进公司库（下次同名直接对上），所以要一个 `conn_factory`（开一次库、用完关）；
换了客户要按新客户重取项目与销售合同，所以要 `session`（ERP 会话，调用方开好、用完关）。

铁律 12：窗上只有名字、数据（ERP 那边的东西、合同上的值、「未对上」这种状态）与点完之后的一句结果
（`erpPushStatus`，没录成的原因）；不写怎么用、不在灰着的东西旁边说为什么。字在 `bll/widgets/erp_text.py`。
`QDialog` 不是 `QMessageBox`（后者在 PySide2 + offscreen 上必段错误，这扇窗要进 Win7 弹窗关）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from bll.widgets import erp_text as _et
from ui.widgets.cell_widgets import fit_rows, put_cell_widget


def _item(text: str, *, editable: bool = False) -> QTableWidgetItem:
    it = QTableWidgetItem(str(text))
    flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
    if editable:
        flags |= Qt.ItemFlag.ItemIsEditable
    it.setFlags(flags)
    return it


class ErpPushDialog(QDialog):
    """`plan()` 交回人挑过的那一份；`exec()` 回 1 = 点了「录进 ERP」、而且 `plan.problems()` 是空的。"""

    def __init__(self, plan, *, session=None, conn_factory=None, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("erpPushDialog")
        self.setWindowTitle(_et.PUSH_TITLE)
        self.setModal(True)
        self.resize(900, 640)
        self._plan = plan
        self._session = session
        self._conn_factory = conn_factory
        self._filling = False
        self._build()
        self._fill()

    # ---- 摆 ----
    def _build(self) -> None:
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)
        form = QFormLayout()
        form.setSpacing(6)
        self._customer = QComboBox()
        self._customer.setObjectName("erpPushCustomer")
        self._customer.setAccessibleName(_et.FIELD_CUSTOMER)
        self._customer.activated.connect(self._on_customer)
        form.addRow(_et.FIELD_CUSTOMER, self._customer)
        self._project = QComboBox()
        self._project.setObjectName("erpPushProject")
        self._project.setAccessibleName(_et.FIELD_PROJECT)
        self._project.activated.connect(self._on_project)
        form.addRow(_et.FIELD_PROJECT, self._project)
        self._salesman = QLabel()
        self._salesman.setObjectName("erpPushSalesman")
        form.addRow(_et.FIELD_SALESMAN, self._salesman)
        self._delivery = QLabel()
        self._delivery.setObjectName("erpPushDelivery")
        form.addRow(_et.FIELD_DELIVERY, self._delivery)
        self._pack = QLabel()
        self._pack.setObjectName("erpPushPack")
        form.addRow(_et.FIELD_PACK, self._pack)
        self._fh = QLabel()
        self._fh.setObjectName("erpPushFh")
        form.addRow(_et.FIELD_FH, self._fh)
        self._contract = QComboBox()
        self._contract.setObjectName("erpPushContract")
        self._contract.setAccessibleName(_et.FIELD_CONTRACT)
        self._contract.activated.connect(self._on_contract)
        self._contract_label = QLabel(_et.FIELD_CONTRACT)
        form.addRow(self._contract_label, self._contract)
        self._approve = QComboBox()
        self._approve.setObjectName("erpPushApprove")
        self._approve.setAccessibleName(_et.FIELD_APPROVE)
        for value, name in _et.APPROVE_LEVELS:
            self._approve.addItem(name, value)
        self._approve.activated.connect(self._on_approve)
        form.addRow(_et.FIELD_APPROVE, self._approve)
        v.addLayout(form)

        self._new_title = QLabel(_et.FIELD_NEW_CONTRACT)
        self._new_title.setObjectName("erpPushNewTitle")
        v.addWidget(self._new_title)
        self._new = QTableWidget(0, len(_et.NEW_CONTRACT_COLUMNS))
        self._new.setObjectName("erpPushNewContract")
        self._new.setHorizontalHeaderLabels(list(_et.NEW_CONTRACT_COLUMNS))
        self._new.verticalHeader().setVisible(False)
        self._new.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        self._new.itemChanged.connect(self._on_new_cell)
        v.addWidget(self._new, 1)

        v.addWidget(QLabel(_et.FIELD_LINES))
        self._lines = QTableWidget(0, len(_et.LINE_COLUMNS))
        self._lines.setObjectName("erpPushLines")
        self._lines.setHorizontalHeaderLabels(list(_et.LINE_COLUMNS))
        self._lines.verticalHeader().setVisible(False)
        self._lines.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        v.addWidget(self._lines, 2)

        self._status = QLabel("")
        self._status.setObjectName("erpPushStatus")
        self._status.setWordWrap(True)
        v.addWidget(self._status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self._ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._ok.setText(_et.PUSH_OK)
        self._ok.setObjectName("erpPushOk")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_et.PUSH_CANCEL)
        buttons.accepted.connect(self.try_accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    def _fill(self) -> None:
        plan = self._plan
        self._filling = True
        try:
            self._customer.clear()
            options = ([plan.customer] if plan.customer is not None else []) + [
                c for c in plan.customer_candidates if plan.customer is None or c.get("CTNo") != plan.customer.get("CTNo")]
            for c in options:
                self._customer.addItem(str(c.get("CTName") or c.get("CTNo")), c)
            self._customer.setCurrentIndex(0 if plan.customer is not None else -1)
            self._project.clear()
            projects = ([plan.project] if plan.project else []) + [
                p for p in plan.project_candidates if not plan.project or p.get("ProjectCode") != plan.project.get("ProjectCode")]
            for p in projects:
                self._project.addItem(str(p.get("ProjectName") or p.get("ProjectCode")), p)
            self._project.addItem(_et.NO_PROJECT, None)
            self._project.setCurrentIndex(0 if plan.project else self._project.count() - 1)
            who = plan.salesman or _et.NOT_GIVEN
            self._salesman.setText(f"{who}（{plan.salesman_from}）" if plan.salesman and plan.salesman_from else who)
            self._delivery.setText(plan.delivery_date or _et.NOT_GIVEN)
            self._pack.setText(plan.pack_type or (_et.UNMATCHED if plan.pack_text else _et.NOT_GIVEN))
            self._fh.setText(plan.fh_type or _et.NOT_GIVEN)
            self._fill_contract()
            self._approve.setCurrentIndex(max(0, self._approve.findData(plan.approve_until)))
            self._fill_new()
            self._fill_lines()
        finally:
            self._filling = False

    def _fill_contract(self) -> None:
        from bll.erp_api import sales_contract

        plan = self._plan
        shown = bool(plan.contract_required)
        self._contract.setVisible(shown)
        self._contract_label.setVisible(shown)
        self._contract.clear()
        if not shown:
            return
        for choice in plan.contract_candidates:
            self._contract.addItem(sales_contract.describe(choice), choice)
        self._contract.addItem(_et.NEW_CONTRACT, None)
        if plan.contract_mode == "existing" and plan.contract is not None:
            idx = next((i for i, c in enumerate(plan.contract_candidates) if c.djno == plan.contract.djno), -1)
            if idx < 0:
                self._contract.insertItem(0, sales_contract.describe(plan.contract), plan.contract)
                idx = 0
            self._contract.setCurrentIndex(idx)
        elif plan.contract_mode == "new":
            self._contract.setCurrentIndex(self._contract.count() - 1)
        else:
            self._contract.setCurrentIndex(-1)

    def _fill_new(self) -> None:
        plan = self._plan
        shown = plan.contract_required and plan.contract_mode == "new"
        self._new_title.setVisible(shown)
        self._new.setVisible(shown)
        self._new.setRowCount(len(plan.new_contract) if shown else 0)
        if not shown:
            return
        for r, row in enumerate(plan.new_contract):
            cells = (row.item.get("ItemName") or row.product, _et.num(row.area), _et.num(row.price),
                     _et.num(row.amount), row.commission, row.rebate)
            for c, text in enumerate(cells):
                self._new.setItem(r, c, _item(text, editable=c in _et.NEW_CONTRACT_EDITABLE))
        self._new.resizeColumnsToContents()

    def _fill_lines(self) -> None:
        from bll.erp_api import sales_contract

        plan = self._plan
        self._lines.setRowCount(len(plan.lines))
        by_lid = {c["LID"]: c for c in (plan.contract.lines if plan.contract is not None else [])}
        for r, line in enumerate(plan.lines):
            cells = (line["glass_no"], line["product"], "", _et.num(line["width"]), _et.num(line["height"]),
                     _et.num(line["qty"]), _et.num(line["price"]), "")
            for c, text in enumerate(cells):
                self._lines.setItem(r, c, _item(text))
            if line["item"] is not None:
                self._lines.setItem(r, 2, _item(line["item"].get("ItemName", "")))
            elif line["candidates"]:
                box = QComboBox()
                box.setObjectName("erpPushProductPick")
                box.setAccessibleName(_et.LINE_COLUMNS[2])
                for cand in line["candidates"]:
                    box.addItem(str(cand.get("ItemName")), cand)
                box.setCurrentIndex(-1)
                box.activated.connect(lambda i, row=r, b=box: self._on_product(row, b.itemData(i)))
                put_cell_widget(self._lines, r, 2, box)
            else:
                self._lines.setItem(r, 2, _item(_et.UNMATCHED))
            if plan.contract_mode == "existing" and plan.contract is not None:
                if r in plan.contract.links and plan.contract.links[r] in by_lid:
                    self._lines.setItem(r, 7, _item(sales_contract.line_text(by_lid[plan.contract.links[r]])))
                elif r in plan.contract.ambiguous:
                    box = QComboBox()
                    box.setObjectName("erpPushContractLinePick")
                    box.setAccessibleName(_et.LINE_COLUMNS[7])
                    for lid in plan.contract.ambiguous[r]:
                        box.addItem(sales_contract.line_text(by_lid.get(lid) or {}), lid)
                    box.setCurrentIndex(-1)
                    box.activated.connect(lambda i, row=r, b=box: self._on_contract_line(row, b.itemData(i)))
                    put_cell_widget(self._lines, r, 7, box)
                else:
                    self._lines.setItem(r, 7, _item(_et.UNMATCHED))
        self._lines.resizeColumnsToContents()
        fit_rows(self._lines)

    # ---- 人挑 ----
    def _with_conn(self, fn) -> None:
        conn = self._conn_factory() if self._conn_factory is not None else None
        try:
            fn(conn)
        finally:
            if conn is not None:
                conn.close()

    def _on_customer(self, index: int) -> None:
        from bll.erp_api import order_push
        from bll.erp_api.session import ErpError

        customer = self._customer.itemData(index)
        if not customer or (self._plan.customer and customer.get("CTNo") == self._plan.customer.get("CTNo")):
            return
        try:
            self._with_conn(lambda conn: order_push.choose_customer(self._session, self._plan, customer, conn=conn))
        except ErpError as exc:
            self._status.setText(exc.said)
            return
        self._fill()

    def _on_project(self, index: int) -> None:
        from bll.erp_api import order_push

        project = self._project.itemData(index)
        self._with_conn(lambda conn: order_push.choose_project(self._plan, project, conn=conn))

    def _on_contract(self, index: int) -> None:
        from bll.erp_api import order_push

        order_push.choose_contract(self._plan, self._contract.itemData(index))
        self._fill()

    def _on_approve(self, index: int) -> None:
        self._plan.approve_until = str(self._approve.itemData(index) or "T")

    def _on_product(self, row: int, item) -> None:
        from bll.erp_api import order_push

        if not item:
            return
        self._with_conn(lambda conn: order_push.choose_product(self._plan, row, item, conn=conn))
        self._fill()

    def _on_contract_line(self, row: int, lid) -> None:
        from bll.erp_api import order_push

        if lid is not None:
            order_push.choose_contract_line(self._plan, row, lid)

    def _on_new_cell(self, cell: QTableWidgetItem) -> None:
        from bll.erp_api import order_push

        if self._filling or cell.column() not in _et.NEW_CONTRACT_EDITABLE:
            return
        key = "commission" if cell.column() == _et.NEW_CONTRACT_EDITABLE[0] else "rebate"
        order_push.set_new_contract_line(self._plan, cell.row(), **{key: cell.text()})

    # ---- 点 ----
    def try_accept(self) -> bool:
        """点「录进 ERP」：还有不录的理由就把它说在窗底下（这一下的结果），不关窗。"""
        problems = self._plan.problems()
        if problems:
            self._status.setText(_et.not_pushed(problems))
            return False
        self.accept()
        return True

    def plan(self):
        return self._plan

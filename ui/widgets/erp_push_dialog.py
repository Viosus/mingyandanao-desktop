"""「录进 ERP」那一窗（2026-11-18，`bll/erp_api`）：把合同对上 ERP 的客户、项目、产品、销售合同摆给人看，
对不上的就地挑，点「录进 ERP」才录（铁律 2：参数原值回显、点了才执行）。

零业务逻辑：对法、问题、怎么录都在 `bll/erp_api/order_push.py`；这扇窗只摆 `Plan`、把人挑的交回 `order_push.choose_*`。
人挑过的客户 / 产品 / 项目由 `choose_*` 记进公司库（下次同名直接对上），所以要一个 `conn_factory`（开一次库、用完关）；
换了客户要按新客户重取项目与销售合同，所以要 `session`（ERP 会话，调用方开好、用完关）。

铁律 12：窗上只有名字、数据（ERP 那边的东西、合同上的值、「未对上」这种状态）与点完之后的一句结果
（`erpPushStatus`，没录成的原因）；不写怎么用、不在灰着的东西旁边说为什么。字在 `bll/widgets/erp_text.py`。
`QDialog` 不是 `QMessageBox`（后者在 PySide2 + offscreen 上必段错误，这扇窗要进 Win7 弹窗关）。

「加工要求」那一格能改（2026-11-23 用户：营运平时在 ERP 的「编辑加工要求」里把合同上没写全的补上，
「可以给营运人员在明言大脑上直接给出这个选项，填写完之后连着编辑的加工要求一起录入」）：窗右上一个多行框，一行一条
（就是 ERP 那一格里 `&` 隔开的一条），开窗时摆合同上读出来的那几行。人停手 `_REQ_DEBOUNCE_MS` 之后交给
`order_push.set_requirements`（包装方式、运输方式、工序、胶深对的产品跟着重推），再重摆别的格——**框里的字不重摆**
（重摆就把光标甩回开头）。点「录进 ERP」与取 `plan()` 之前先把还没交的那一下交掉。「还原」放回合同上原来那几行，
和原来一样时灰着。界面线程上等 ERP 的那几下（换客户、新建客户、胶深换了重拼新建产品）最多等 `UI_WAIT_S` 秒。

能新建、能搜（2026-11-24 用户：「需要能在erp里新建客户而不是只能对应已有客户，产品也要能新建」；拍板「能搜全部客户」）：
- 客户那一格能打字搜 ERP 全部客户（`plan.all_customers`，按包含、不分大小写），选中一家同下拉里挑；「新建客户」**永远是最后一项**
  （需方空着、或 ERP 里已有同名的写「新建客户」，名称在那一块里填）。没对上时那一格空着、占位「搜索」。
- 明细每一行的「ERP 产品」都是下拉（原先对上了的是死字、换不了）：对上的那一个、候选、「新建产品」（ERP 里没有启用着的同名产品才有，
  `order_push.may_create_product`），也能打字搜 ERP 全部产品。点「新建产品」那一刻才拼草稿（`order_push.plan_new_product`，对上了的行
  开窗时不算）；拼不成在窗底下说是哪一层、下拉退回原来那一个。
"""

from __future__ import annotations

from contextlib import contextmanager

from PySide6.QtCore import QStringListModel, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll.widgets import erp_text as _et
from ui.styles.loader import set_btn_role
from ui.widgets.cell_widgets import fit_rows, put_cell_widget
from ui.widgets.tips import bare_placeholder, data_tip, item_data_tip

#: 人在「加工要求」框里停手多久才照新的几行重推（毫秒）
_REQ_DEBOUNCE_MS = 350


def _entries(rows, label) -> dict[str, dict]:
    """能搜的那几样：{摆在搜索里的字: 那一条}。同名的几条接上编号分开（铁律 3：不替人挑同名里的哪一家）。"""
    out: dict[str, dict] = {}
    counts: dict[str, int] = {}
    for row in rows or ():
        if not isinstance(row, dict) or str(row.get("Placed") or "T") == "F":
            continue
        text = label(row)
        if text:
            counts[text] = counts.get(text, 0) + 1
    for row in rows or ():
        if not isinstance(row, dict) or str(row.get("Placed") or "T") == "F":
            continue
        text = label(row)
        if not text:
            continue
        if counts.get(text, 0) > 1:
            text = f"{text}（{row.get('CTNo') or row.get('ItemNo') or row.get('ItemID') or ''}）"
        out.setdefault(text, row)
    return out


def _customer_label(c: dict) -> str:
    name = str(c.get("CTName") or "").strip()
    short = str(c.get("CTFName") or "").strip()
    return f"{name}（{short}）" if short and short != name else name


def _product_label(p: dict) -> str:
    return str(p.get("ItemName") or "").strip()


def _searchable(box: QComboBox, model: QStringListModel, on_pick) -> None:
    """下拉能打字搜：补全按包含、不分大小写，选中一条交给 `on_pick(字)`；打的字对不上就当没挑（不往下拉里加）。"""
    box.setEditable(True)
    box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    completer = QCompleter(model, box)
    completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    completer.setFilterMode(Qt.MatchFlag.MatchContains)
    completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
    completer.activated[str].connect(on_pick)
    box.setCompleter(completer)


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
        self.resize(1000, 660)
        self._plan = plan
        self._session = session
        self._conn_factory = conn_factory
        self._filling = False
        self._options: dict | None = None        # 新建客户那几格能挑的（第一次点「新建客户」时从 ERP 取）
        #: 能搜的 ERP 客户 / 产品（`_entries`）与补全用的字（几行产品下拉共用一份）
        self._customer_index = _entries(plan.all_customers, _customer_label)
        self._product_index = _entries(plan.catalog, _product_label)
        self._product_words = QStringListModel(list(self._product_index), self)
        self._req_timer = QTimer(self)
        self._req_timer.setSingleShot(True)
        self._req_timer.setInterval(_REQ_DEBOUNCE_MS)
        self._req_timer.timeout.connect(self._apply_requirements)
        self._build()
        self._put_requirements(plan.draft.get("requirements"))
        self._fill()

    # ---- 摆 ----
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)
        # 上面那几块放进一个能滚的区里，窗底下那一句结果与「录进 ERP」「取消」钉在外面（2026-11-26：新建客户那一块、
        # 新建销售合同、附加计费、工序几张表一起露出来时窗的最小高度到 950 像素上下，1366×768 的屏幕上那一句与两颗键
        # 落在屏幕外面——点了「录进 ERP」不录的原因写在看不见的地方，就是「点了没反应」）
        self._body = QWidget()
        self._body.setObjectName("erpPushBody")
        v = QVBoxLayout(self._body)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        scroll = QScrollArea()
        scroll.setObjectName("erpPushScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self._body)
        outer.addWidget(scroll, 1)
        form = QFormLayout()
        form.setSpacing(6)
        self._customer = QComboBox()
        self._customer.setObjectName("erpPushCustomer")
        self._customer.setAccessibleName(_et.FIELD_CUSTOMER)
        self._customer.activated.connect(self._on_customer)
        _searchable(self._customer, QStringListModel(list(self._customer_index), self), self._on_customer_search)
        bare_placeholder(self._customer.lineEdit(), "搜索")
        self._customer.lineEdit().editingFinished.connect(self._sync_customer_text)
        form.addRow(_et.FIELD_CUSTOMER, self._customer)
        self._build_new_customer()
        form.addRow(self._new_cust)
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
        top = QHBoxLayout()
        top.setSpacing(16)
        top.addLayout(form, 3)
        top.addLayout(self._build_requirements(), 2)
        v.addLayout(top)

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

        self._fees_title = QLabel(_et.FIELD_FEES)
        self._fees_title.setObjectName("erpPushFeesTitle")
        v.addWidget(self._fees_title)
        self._fees = QTableWidget(0, len(_et.FEE_COLUMNS))
        self._fees.setObjectName("erpPushFees")
        self._fees.setHorizontalHeaderLabels(list(_et.FEE_COLUMNS))
        self._fees.verticalHeader().setVisible(False)
        self._fees.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        v.addWidget(self._fees, 1)

        self._procs_title = QLabel(_et.FIELD_PROCESSES)
        self._procs_title.setObjectName("erpPushProcessesTitle")
        v.addWidget(self._procs_title)
        self._procs = QTableWidget(0, len(_et.PROCESS_COLUMNS))
        self._procs.setObjectName("erpPushProcesses")
        self._procs.setHorizontalHeaderLabels(list(_et.PROCESS_COLUMNS))
        self._procs.verticalHeader().setVisible(False)
        self._procs.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        v.addWidget(self._procs, 1)

        self._status = QLabel("")
        self._status.setObjectName("erpPushStatus")
        self._status.setWordWrap(True)
        outer.addWidget(self._status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self._ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._ok.setText(_et.PUSH_OK)
        self._ok.setObjectName("erpPushOk")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_et.PUSH_CANCEL)
        buttons.accepted.connect(self.try_accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

    def _build_requirements(self) -> QVBoxLayout:
        """右上那一块：「加工要求」名字 + 「还原」+ 多行框（一行一条；没有占位字，铁律 12）。"""
        box = QVBoxLayout()
        box.setSpacing(6)
        head = QHBoxLayout()
        title = QLabel(_et.FIELD_REQUIREMENTS)
        title.setObjectName("erpPushRequirementsTitle")
        head.addWidget(title)
        head.addStretch(1)
        self._req_reset = QPushButton(_et.REQ_RESET)
        self._req_reset.setObjectName("erpPushRequirementsReset")
        self._req_reset.setAutoDefault(False)          # 不然在别的格里按回车就按下了它
        set_btn_role(self._req_reset, "ghost")
        self._req_reset.clicked.connect(self._reset_requirements)
        head.addWidget(self._req_reset)
        box.addLayout(head)
        self._req = QPlainTextEdit()
        self._req.setObjectName("erpPushRequirements")
        self._req.setAccessibleName(_et.FIELD_REQUIREMENTS)
        self._req.setTabChangesFocus(True)
        self._req.setMinimumHeight(120)
        self._req.textChanged.connect(self._on_requirements_text)
        box.addWidget(self._req, 1)
        return box

    def _build_new_customer(self) -> None:
        """新建客户那一块：人点了客户下拉里的「新建客户」才露出来；几格的值改了就交回 `order_push.choose_new_customer`。"""
        names = _et.NEW_CUSTOMER_FIELDS
        self._new_cust = QGroupBox(_et.FIELD_NEW_CUSTOMER)
        self._new_cust.setObjectName("erpPushNewCustomer")
        grid = QFormLayout(self._new_cust)
        grid.setSpacing(6)
        self._nc: dict = {}
        for key in ("name", "fcat", "province", "city", "region", "salesman", "contract", "linkman", "tel"):
            if key == "contract":
                w = QCheckBox(names[key])
                w.toggled.connect(self._on_new_customer_field)
            elif key in ("fcat", "province", "region", "salesman"):
                w = QComboBox()
                w.activated.connect(self._on_new_customer_field)
            else:
                w = QLineEdit()
                w.editingFinished.connect(self._on_new_customer_field)
            w.setObjectName(f"erpPushNewCustomer_{key}")
            w.setAccessibleName(names[key])
            self._nc[key] = w
            if key == "contract":
                grid.addRow(w)
            else:
                grid.addRow(names[key], w)
        self._new_cust.hide()

    def _fill(self) -> None:
        plan = self._plan
        self._filling = True
        try:
            self._customer.clear()
            options = ([plan.customer] if plan.customer is not None else []) + [
                c for c in plan.customer_candidates if plan.customer is None or c.get("CTNo") != plan.customer.get("CTNo")]
            for c in options:
                self._customer.addItem(str(c.get("CTName") or c.get("CTNo")), c)
            wanted = str(plan.draft.get("customer") or "").strip()
            from bll.erp_api import match

            same = bool(wanted) and any(match.norm(c.get("CTName")) == match.norm(wanted)
                                        or match.norm(c.get("CTFName")) == match.norm(wanted)
                                        for c in [*options, *plan.all_customers])
            name = "" if same else wanted
            if plan.customer is None and plan.new_customer is not None:
                name = str(plan.new_customer.name or "").strip()
            # 「新建客户」永远是最后一项（2026-11-24）：需方空着、ERP 里已有同名的也有，名称在那一块里填
            self._customer.addItem(_et.new_customer(name), {_et.NEW_CUSTOMER_KEY: "" if same else wanted})
            if plan.customer is not None:
                self._customer.setCurrentIndex(0)
            elif plan.new_customer is not None:
                self._customer.setCurrentIndex(self._customer.count() - 1)
            else:
                self._customer.setCurrentIndex(-1)
            self._new_cust.setVisible(plan.customer is None and plan.new_customer is not None)
            self._project.clear()
            # 对上的那一个、候选，再接这个客户名下别的项目（2026-11-26：对上了 / 记住过一个时候选是空的，原先下拉里只有它和
            # 「不挂项目」——对错了换不了）；按项目编号去重
            projects: list = []
            seen: set = set()
            for p in ([plan.project] if plan.project else []) + list(plan.project_candidates) + list(plan.all_projects):
                code = str((p or {}).get("ProjectCode") or "")
                if not p or code in seen:
                    continue
                seen.add(code)
                projects.append(p)
            for p in projects:
                self._project.addItem(str(p.get("ProjectName") or p.get("ProjectCode")), p)
            wanted = str(plan.draft.get("project_name") or "").strip()
            new_at = -1
            if plan.customer is not None and wanted and not any(
                    str(p.get("ProjectName") or "").strip() == wanted for p in projects):
                new_at = self._project.count()
                self._project.addItem(_et.new_project(wanted), {_et.NEW_PROJECT_KEY: wanted})
            self._project.addItem(_et.NO_PROJECT, None)
            if plan.project:
                self._project.setCurrentIndex(0)
            elif plan.new_project and new_at >= 0:
                self._project.setCurrentIndex(new_at)
            else:
                self._project.setCurrentIndex(self._project.count() - 1)
            fresh = plan.customer is None and plan.new_customer is not None
            if fresh:                               # 新客户：第一个项目跟客户一起建，这一单挂它
                self._project.clear()
                self._project.addItem(_et.new_project(plan.new_customer.first_project()), None)
            self._project.setEnabled(not fresh)
            who = plan.salesman or _et.NOT_GIVEN
            self._salesman.setText(f"{who}（{plan.salesman_from}）" if plan.salesman and plan.salesman_from else who)
            self._delivery.setText(plan.delivery_date or _et.NOT_GIVEN)
            self._pack.setText(plan.pack_type or (_et.UNMATCHED if plan.pack_text else _et.NOT_GIVEN))
            self._fh.setText(plan.fh_type or _et.NOT_GIVEN)
            self._fill_contract()
            self._approve.setCurrentIndex(max(0, self._approve.findData(plan.approve_until)))
            self._fill_new()
            self._fill_lines()
            self._fill_fees()
            self._fill_processes()
        finally:
            self._filling = False

    def _fill_processes(self) -> None:
        needs = self._plan.processes
        self._procs_title.setVisible(bool(needs))
        self._procs.setVisible(bool(needs))
        self._procs.setRowCount(len(needs))
        for r, need in enumerate(needs):
            quote = _item(need.quote)
            item_data_tip(quote, need.quote)
            for c, cell in enumerate((_item(need.wip), _item(need.product), quote)):
                self._procs.setItem(r, c, cell)
            box = QComboBox()
            box.setObjectName("erpPushProcessPick")
            box.setAccessibleName(_et.PROCESS_COLUMNS[3])
            for target, label in need.options:
                box.addItem(label, target)
            box.setCurrentIndex(box.findData(need.target) if need.target else -1)
            box.activated.connect(lambda i, row=r, b=box: self._on_process(row, b.itemData(i)))
            put_cell_widget(self._procs, r, 3, box)
        self._procs.resizeColumnsToContents()
        fit_rows(self._procs)

    def _fill_fees(self) -> None:
        fees = self._plan.fees
        self._fees_title.setVisible(bool(fees))
        self._fees.setVisible(bool(fees))
        self._fees.setRowCount(len(fees))
        for r, fee in enumerate(fees):
            for c, text in enumerate((fee.name, _et.num(fee.qty) + (fee.unit if fee.qty is not None else ""),
                                      _et.num(fee.price), _et.num(fee.amount))):
                self._fees.setItem(r, c, _item(text))
            box = QComboBox()
            box.setObjectName("erpPushFeePick")
            box.setAccessibleName(_et.FEE_COLUMNS[4])
            for target, label in fee.options:
                box.addItem(label, target)
            box.setCurrentIndex(box.findData(fee.target) if fee.target else -1)
            box.activated.connect(lambda i, row=r, b=box: self._on_fee(row, b.itemData(i)))
            put_cell_widget(self._fees, r, 4, box)
        self._fees.resizeColumnsToContents()
        fit_rows(self._fees)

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
            put_cell_widget(self._lines, r, 2, self._product_box(r, line))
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

    def _product_box(self, row: int, line: dict) -> QComboBox:
        """第 row 行的「ERP 产品」下拉（2026-11-24 每一行都是下拉）：对上的那一个、候选、「新建产品」；能打字搜 ERP 全部产品。"""
        from bll.erp_api import match, order_push

        plan = self._plan
        box = QComboBox()
        box.setObjectName("erpPushProductPick")
        box.setAccessibleName(_et.LINE_COLUMNS[2])
        current = line["item"]
        if order_push.is_new_item(current):
            box.addItem(_et.new_product(current.get("ItemName", "")), current)
            draft = plan.product_drafts.get(match.norm(line["product"]))
            data_tip(box, draft.summary() if draft is not None else "")
        elif current is not None:
            box.addItem(str(current.get("ItemName") or ""), current)
        for cand in line["candidates"]:
            if current is not None and cand.get("ItemID") == current.get("ItemID"):
                continue
            box.addItem(str(cand.get("ItemName")), cand)
        if order_push.may_create_product(plan, row):
            draft = plan.product_drafts.get(match.norm(line["product"]))
            label = (draft.form.get("itemname") if draft is not None and draft.form else "") or line["product"]
            box.addItem(_et.new_product(label), {_et.NEW_PRODUCT_KEY: row})
        box.setCurrentIndex(0 if current is not None else -1)
        box.activated.connect(lambda i, r=row, b=box: self._on_product(r, b.itemData(i), b))
        _searchable(box, self._product_words, lambda text, r=row, b=box: self._on_product_search(r, text, b))
        if current is None:
            bare_placeholder(box.lineEdit(), "搜索")
        return box

    # ---- 加工要求 ----
    def _put_requirements(self, lines) -> None:
        """把几行摆进框里（不算人改的：不起计时、不重推）。"""
        from bll.erp_api import order_push

        self._req.blockSignals(True)
        try:
            self._req.setPlainText("\n".join(order_push.requirement_lines(lines)))
        finally:
            self._req.blockSignals(False)
        self._sync_requirements_reset()

    def _sync_requirements_reset(self) -> None:
        from bll.erp_api import order_push

        now = order_push.requirement_lines(self._req.toPlainText(),
                                           str(self._plan.settings.get("requirements_join") or ""))
        self._req_reset.setEnabled(now != order_push.requirements_source(self._plan))

    def _on_requirements_text(self) -> None:
        self._req_timer.start()
        self._sync_requirements_reset()

    def _apply_requirements(self) -> None:
        """框里现在的几行交给 `order_push.set_requirements`；变了就重摆别的格（框里的字不动）。"""
        from bll.erp_api import order_push
        from bll.erp_api.session import ErpError

        self._req_timer.stop()
        try:
            with self._waiting():
                changed = order_push.set_requirements(self._plan, self._req.toPlainText(), session=self._session)
        except ErpError as exc:
            self._status.setText(exc.said)
            changed = True
        if changed:
            self._fill()
        self._sync_requirements_reset()

    def _reset_requirements(self) -> None:
        """「还原」：放回合同上原来那几行。"""
        from bll.erp_api import order_push

        self._put_requirements(order_push.requirements_source(self._plan))
        self._apply_requirements()

    # ---- 人挑 ----
    @contextmanager
    def _waiting(self):
        """界面线程上等 ERP 的那几下少等一些（`ErpSession.waiting`；没有会话、假会话照常走）。"""
        from bll.erp_api.session import UI_WAIT_S

        waiting = getattr(self._session, "waiting", None)
        if callable(waiting):
            with waiting(UI_WAIT_S):
                yield
        else:
            yield

    def _with_conn(self, fn) -> None:
        conn = self._conn_factory() if self._conn_factory is not None else None
        try:
            with self._waiting():
                fn(conn)
        finally:
            if conn is not None:
                conn.close()

    def _on_customer(self, index: int) -> None:
        from bll.erp_api import order_push
        from bll.erp_api.session import ErpError

        customer = self._customer.itemData(index)
        if isinstance(customer, dict) and _et.NEW_CUSTOMER_KEY in customer:
            self._start_new_customer(customer[_et.NEW_CUSTOMER_KEY])
            return
        if not customer or (self._plan.customer and customer.get("CTNo") == self._plan.customer.get("CTNo")):
            return
        try:
            self._with_conn(lambda conn: order_push.choose_customer(self._session, self._plan, customer, conn=conn))
        except ErpError as exc:
            self._status.setText(exc.said)
            return
        self._fill()

    def _on_customer_search(self, text: str) -> None:
        """在客户那一格打字搜到一家、选中了：同在下拉里挑（`choose_customer`）。"""
        from bll.erp_api import order_push
        from bll.erp_api.session import ErpError

        customer = self._customer_index.get(str(text or ""))
        if not customer:
            return
        if not (self._plan.customer and customer.get("CTNo") == self._plan.customer.get("CTNo")):
            try:
                self._with_conn(lambda conn: order_push.choose_customer(self._session, self._plan, customer, conn=conn))
            except ErpError as exc:
                self._status.setText(exc.said)
        self._fill()

    def _sync_customer_text(self) -> None:
        """打了几个字没挑就走开：那一格摆回现在挑着的那一项（没挑着就空着）。"""
        if self._filling:
            return
        box = self._customer
        shown = box.itemText(box.currentIndex()) if box.currentIndex() >= 0 else ""
        if box.lineEdit().text() != shown:
            box.lineEdit().setText(shown)

    def _start_new_customer(self, name: str) -> None:
        """点了「新建客户」：取 ERP 里能挑的那几样（第一次）、照 ERP 已有客户档案预填省市与地区，摆出那一块。"""
        from bll.erp_api import catalog, masterdata, order_push
        from bll.erp_api.session import ErpError

        plan = self._plan
        if plan.new_customer is None or plan.customer is not None:
            try:
                with self._waiting():
                    if self._options is None:
                        self._options = masterdata.customer_options(self._session)
                    known = catalog.customers(self._session, max_hours=plan.settings.get("catalog_hours") or 24)
            except ErpError as exc:
                self._status.setText(exc.said)
                return
            province, city = masterdata.guess_place(name, known)
            new = masterdata.NewCustomer(
                name=name, province=province, city=city, region=masterdata.region_of(province, known),
                salesman=plan.salesman if any(n == plan.salesman for n, _i in self._options["salesmen"]) else "",
                linkman=str(plan.draft.get("customer_rep") or "").strip(),
                tel=str(plan.draft.get("customer_tel") or "").strip())
            new.salesman_id = dict(self._options["salesmen"]).get(new.salesman, "")
            order_push.choose_new_customer(plan, new)
            self._put_new_customer(new)
        self._fill()

    def _put_new_customer(self, new) -> None:
        """把 `NewCustomer` 摆进那一块（下拉里没有的值也摆上，人一眼看得到填的是什么）。"""
        opts = self._options or {"fcats": [], "regions": [], "provinces": [], "salesmen": []}
        lists = {"fcat": opts["fcats"], "province": opts["provinces"], "region": opts["regions"],
                 "salesman": [n for n, _i in opts["salesmen"]]}
        self._filling = True
        try:
            for key, values in lists.items():
                box = self._nc[key]
                box.clear()
                current = str(getattr(new, key) or "")
                for v in values:
                    box.addItem(v, v)
                if current and box.findData(current) < 0:
                    box.addItem(current, current)
                box.setCurrentIndex(box.findData(current) if current else -1)
            for key in ("name", "city", "linkman", "tel"):
                self._nc[key].setText(str(getattr(new, key) or ""))
            self._nc["contract"].setChecked(bool(new.contract))
        finally:
            self._filling = False

    def _on_new_customer_field(self, *_args) -> None:
        """那一块里改了一格：照窗里现在的值重交一份（省份换了、地区没动过就照同省客户重填地区）。"""
        from bll.erp_api import catalog, masterdata, order_push

        plan = self._plan
        if self._filling or plan.new_customer is None or plan.customer is not None:
            return
        old = plan.new_customer
        pick = {k: (self._nc[k].currentData() or "") for k in ("fcat", "province", "region", "salesman")}
        new = masterdata.NewCustomer(
            name=self._nc["name"].text().strip(), fcat=pick["fcat"], province=pick["province"],
            city=self._nc["city"].text().strip(), region=pick["region"], salesman=pick["salesman"],
            salesman_id=dict((self._options or {}).get("salesmen") or []).get(pick["salesman"], ""),
            contract=self._nc["contract"].isChecked(), linkman=self._nc["linkman"].text().strip(),
            tel=self._nc["tel"].text().strip(), project=old.project)
        if new.province != old.province and new.region == old.region:
            try:
                with self._waiting():
                    known = catalog.customers(self._session, max_hours=plan.settings.get("catalog_hours") or 24)
            except Exception:                                      # noqa: BLE001 - 取不到就不替人改地区
                known = []
            new.region = masterdata.region_of(new.province, known) or new.region
            self._put_new_customer(new)
        order_push.choose_new_customer(plan, new)
        self._fill()

    def _on_project(self, index: int) -> None:
        from bll.erp_api import order_push

        project = self._project.itemData(index)
        if isinstance(project, dict) and _et.NEW_PROJECT_KEY in project:
            order_push.choose_new_project(self._plan, project[_et.NEW_PROJECT_KEY])
            return
        self._with_conn(lambda conn: order_push.choose_project(self._plan, project, conn=conn))

    def _on_contract(self, index: int) -> None:
        from bll.erp_api import order_push

        order_push.choose_contract(self._plan, self._contract.itemData(index))
        self._fill()

    def _on_approve(self, index: int) -> None:
        self._plan.approve_until = str(self._approve.itemData(index) or "T")

    def _on_product(self, row: int, item, box: QComboBox | None = None) -> None:
        from bll.erp_api import match, order_push
        from bll.erp_api.session import ErpError

        if not item:
            return
        line = self._plan.lines[row]
        if isinstance(item, dict) and _et.NEW_PRODUCT_KEY in item:
            try:
                with self._waiting():
                    made = order_push.choose_new_product(self._plan, row, session=self._session)
            except ErpError as exc:
                self._status.setText(exc.said)
                made = False
            else:
                if not made:
                    draft = self._plan.product_drafts.get(match.norm(line["product"]))
                    why = draft.problems[0] if draft is not None and draft.problems else ""
                    self._status.setText(_et.product_not_made(line["product"], why))
            if not made:
                if box is not None:                     # 下拉退回原来那一个
                    box.setCurrentIndex(0 if line["item"] is not None else -1)
                return
        else:
            if line["item"] is not None and item.get("ItemID") == line["item"].get("ItemID"):
                return
            self._with_conn(lambda conn: order_push.choose_product(self._plan, row, item, conn=conn))
        self._fill()

    def _on_product_search(self, row: int, text: str, box: QComboBox) -> None:
        """在产品那一格打字搜到一个、选中了：同在下拉里挑。"""
        item = self._product_index.get(str(text or ""))
        if item:
            self._on_product(row, item, box)

    def _on_process(self, row: int, target) -> None:
        if self._filling or target is None:
            return
        from bll.erp_api import order_push

        order_push.choose_process(self._plan, row, str(target))
        self._fill()                                    # 做在哪几片换了：ERP 产品可能跟着换（带这道工序的现成产品）

    def _on_fee(self, row: int, target) -> None:
        from bll.erp_api import order_push

        if target:
            order_push.choose_fee(self._plan, row, str(target))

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
        self._flush_requirements()
        problems = self._plan.problems()
        if problems:
            self._status.setText(_et.not_pushed(problems))
            return False
        self.accept()
        return True

    def _flush_requirements(self) -> None:
        """人刚改完加工要求、还没到停手那一下就点了键：先把这一下交掉（不然录进去的是改之前的）。"""
        if self._req_timer.isActive():
            self._apply_requirements()

    def plan(self):
        self._flush_requirements()
        return self._plan

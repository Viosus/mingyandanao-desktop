"""价目表与加价规则（2026-10-22 从报价页搬进设置页「价目表」那一组）。

用户 2026-10-22：「现在的报价界面太复杂，用户用起来只有两个板块」，问到价目表与加价规则放哪，答「挪到知识库或设置里」。
放进设置：它们是「价怎么算」的底，不是每单都动的东西；知识库那一页的页头已经挤到工作区下限了。

这一块的东西与原先报价页上那两段逐字一样（代码是搬过来的，判据一处没改）：
- 价目表下拉 + 四颗建表键（从合同建表 / 从料单建表 / 导入成本模型价表 / 新建空表）；
- 「基价」「加价规则」两张表，添加、删除选中（删只给管理员，`bll/pricing/engine.delete_price_rows` 一处拦）；
- 成本模型那本（内部成本价）只给管理员看：下拉里不摆、规则表里那几格不摆；导入成本模型价表要管理员；
- 看不到价的账号进来只写那一句没权限，一个数都不摆。

只有一处是新的：设置页里没有「当前单」，从合同 / 从料单建表先弹一扇挑单的窗（`OrderPickerDialog`）。

2026-12-02 成本模型那本能改价（用户：「原片的价格和玻璃辅材的价格是浮动的，需要有办法去实时更新」；只有管理员）：
选中那本时「加价规则」那张表换成一格一行（`books.COST_COLUMNS`：哪一格、金额、厂家、生效日期、现在作数、最近改动），
**双击「金额」那一格直接改**（回车写库，改了全公司立刻用新价，`price_updates.edit_amount` 记一笔历史）；选中一格，表下面
「改动记录」摆它的历史；「导入调价单…」弹 `ui/widgets/price_notice_dialog.py`（文件或粘贴的调价通知 → 哪几格从多少改到多少，
勾着的点「改价」才写）。判据与写库都在 `bll/pricing/books.py` / `price_updates.py`（网页版同一份）。

2026-10-27 网页版第 6 期：读写价目表的 SQL、看价与管理员的判据、列名与每一格、添加之前查什么都挪进了
`bll/pricing/books.py`（网页版设置页「价目表」同一份）；这里只摆、只把人点的交过去。下面三个名字留着转引（报价页还按它们取）。

界面上只有名字、数据、结果（铁律 12）：灰着的键不说为什么，结果一句写进设置页底下那一行（`said`）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll import errtext
from bll.pricing import books
from bll.pricing.books import can_admin, can_edit_prices, can_see_price, price_denied_text  # noqa: F401 - 报价页按这几个名字取
from bll.widgets.theme import T
from ui.styles.loader import mark_panel, mark_table, set_btn_role
from ui.widgets.note_line import NoteLine
from ui.widgets.segmented_tabs import SegmentedTabs
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import bare_placeholder, name_tip

#: 两张表（`show_tab` 认这两个 key；AI 的 `open_page pricing focus=items|rules` 落到这里）
TABS = books.TABS


class PriceBooksPanel(QFrame):
    """设置页「价目表」那一组。`host` 是设置页（借它的 dialog_parent / `_exec_dialogs`）。"""

    #: 一句结果（设置页写到底下那一行）
    said = Signal(str)
    #: 表格右键「问 AI」那一句
    ask_ai = Signal(str)

    def __init__(self, host) -> None:
        super().__init__()
        self._host = host
        self._book_id: int | None = None
        self._loading_books = False
        #: 「加价规则」那张表眼下摆的是不是成本模型那本（一格一行、金额能改）
        self._cost_mode = False
        self._filling_rules = False
        self.setObjectName("priceBooksPanel")
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(6)
        self._book_box = QComboBox()
        self._book_box.setMinimumWidth(T.px(200))
        name_tip(self._book_box, "价目表")
        self._book_box.currentIndexChanged.connect(self._on_book_changed)
        top.addWidget(self._book_box, 1)
        col.addLayout(top)

        # 四颗建表键摆成两行两列：一行摆不下，会把设置页撑过工作区下限 600
        seed = QGridLayout()
        seed.setHorizontalSpacing(6)
        seed.setVerticalSpacing(6)
        from_contract = QPushButton("从合同建表")
        set_btn_role(from_contract, "primary")
        from_contract.clicked.connect(lambda: self._seed_from_contract())
        seed.addWidget(from_contract, 0, 0)
        from_material = QPushButton("从料单建表")
        set_btn_role(from_material, "ghost")
        from_material.clicked.connect(lambda: self._seed_from_material_list())
        seed.addWidget(from_material, 0, 1)
        cost_model = QPushButton("导入成本模型价表")
        set_btn_role(cost_model, "ghost")
        cost_model.clicked.connect(self._seed_cost_model)
        seed.addWidget(cost_model, 1, 0)
        new_book = QPushButton("新建空表")
        set_btn_role(new_book, "ghost")
        new_book.clicked.connect(self._new_book)
        seed.addWidget(new_book, 1, 1)
        # 2026-12-03 工厂自己改价：系数、舍入口径、起算面积 / 起步价 / 让价上限按公司存进公司库；成本模型价表能加新的一格
        # （有「维护价格」的人才摆，`books.can_edit_prices`）
        self._params_btn = QPushButton("成本模型系数…")
        self._params_btn.setObjectName("costParamsBtn")
        set_btn_role(self._params_btn, "ghost")
        self._params_btn.clicked.connect(self.open_cost_params)
        seed.addWidget(self._params_btn, 2, 0)
        self._add_cell_btn = QPushButton("加一格…")
        self._add_cell_btn.setObjectName("costAddCellBtn")
        set_btn_role(self._add_cell_btn, "ghost")
        self._add_cell_btn.clicked.connect(self.add_cost_cell)
        seed.addWidget(self._add_cell_btn, 2, 1)
        col.addLayout(seed)

        self._tabs = SegmentedTabs(list(TABS))
        self._tabs.setObjectName("priceBookTabs")
        self._tabs.picked.connect(self.show_tab)
        col.addWidget(self._tabs)
        self._stack = QStackedWidget()
        self._pages = {"items": self._build_items(), "rules": self._build_rules()}
        for page in self._pages.values():
            self._stack.addWidget(page)
        col.addWidget(self._stack, 1)
        self.show_tab("items")

    # ================================================================ 对外

    def show_tab(self, key: str) -> None:
        page = self._pages.get(key)
        if page is None:
            return
        self._stack.setCurrentWidget(page)
        self._tabs.set_current(key)

    def refresh(self) -> None:
        """重读一遍（一条库连接）。看不到价时清空并说那一句。"""
        admin = can_edit_prices()
        self._remove_item_btn.setEnabled(admin)
        self._remove_rule_btn.setEnabled(admin)
        self._params_btn.setVisible(admin)
        self._add_cell_btn.setVisible(admin)
        if not can_see_price():
            self._book_box.clear()
            self._items_table.setRowCount(0)
            self._rules_table.setRowCount(0)
            self._item_rows, self._rule_rows = [], []
            self.said.emit(price_denied_text())
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            self._reload_books(conn)
            self._reload_items(conn)
            self._reload_rules(conn)
        finally:
            conn.close()

    # ================================================================ 共用

    def _connect(self):
        from bll.store import db

        try:
            return db.connect()
        except OSError as exc:
            self.said.emit(f"打不开数据库：{errtext.said(exc)}")
            return None

    def _reload_books(self, conn) -> None:
        # 成本模型那本是内部成本价（元/吨、各加工费），只给管理员看（2026-10-21 堵外泄；判据在 books.list_books）
        rows = books.list_books(conn, admin=can_edit_prices())
        current = self._book_id
        self._loading_books = True
        try:
            self._book_box.clear()
            for r in rows:
                self._book_box.addItem(r["label"], int(r["id"]))
            if current is not None:
                idx = self._book_box.findData(current)
                if idx >= 0:
                    self._book_box.setCurrentIndex(idx)
        finally:
            self._loading_books = False
        self._book_id = self._book_box.currentData()

    def _on_book_changed(self) -> None:
        if self._loading_books:
            return
        self._book_id = self._book_box.currentData()
        conn = self._connect()
        if conn is None:
            return
        try:
            self._reload_items(conn)
            self._reload_rules(conn)
        finally:
            conn.close()

    def _pick_order(self) -> int | None:
        """设置页里没有当前单：挑一单（取消 = None）。测试里不弹窗，调用方直接给 order_id。"""
        if not getattr(self._host, "_exec_dialogs", True):
            return None
        conn = self._connect()
        if conn is None:
            return None
        try:
            from bll.store import order_ops
            from ui.widgets.order_picker_dialog import OrderPickerDialog

            orders = order_ops.orders_for_selector(conn, [])
        finally:
            conn.close()
        dlg = OrderPickerDialog(orders, self._host.dialog_parent(), title=books.NAMES["pick_title"],
                                confirm_text=books.NAMES["pick_ok"])
        if not dlg.exec():
            return None
        try:
            return int((dlg.chosen() or {})["id"])
        except (KeyError, TypeError, ValueError):
            self.said.emit(books.PICK_NO_ID)
            return None

    def _seed(self, fn, order_id) -> None:
        conn = self._connect()
        if conn is None:
            return
        try:
            book_id, said = fn(conn, order_id) if order_id is not None else fn(conn)
            if book_id is not None:
                self._book_id = book_id
            self._reload_books(conn)
            if book_id is not None:
                self._reload_items(conn)
                self._reload_rules(conn)
        finally:
            conn.close()
        self.said.emit(said)

    def _seed_from_contract(self, order_id: int | None = None) -> None:
        """从已签合同的价档建价目表（合同里本来就写着谈定的单价，不用手敲）。"""
        from bll.pricing.engine import seed_book_from_contract

        oid = order_id if order_id is not None else self._pick_order()
        if oid is None:
            return
        self._seed(seed_book_from_contract, oid)

    def _seed_from_material_list(self, order_id: int | None = None) -> None:
        """从一单带单价的料单建价目表（很多单只有带价料单、没有合同价档）。"""
        from bll.pricing.engine import seed_book_from_material_list

        oid = order_id if order_id is not None else self._pick_order()
        if oid is None:
            return
        self._seed(seed_book_from_material_list, oid)

    def _seed_cost_model(self) -> None:
        """把 config/cost_model.yaml 的价表导入「成本模型」价目表。**要管理员**（2026-09-12 那道 admin 门）：
        那份价表是内部成本价，一导就是整表刷新。单机模式仍然放行。"""
        from bll.pricing.engine import seed_cost_model_book

        if not can_edit_prices():
            self.said.emit(books.COST_ADMIN_ONLY)
            return
        self._seed(seed_cost_model_book, None)

    # ================================================================ 成本模型系数、加一格（2026-12-03）

    def open_cost_params(self) -> None:
        """「成本模型系数…」：摆现在报价用的那一份，「存」写进公司库（`company_params.save` 判权限、核、记历史）。"""
        from bll.pricing import company_params

        if not can_edit_prices():
            self.said.emit(books.NO_PRICE_EDIT)
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            values = company_params.form_values(conn)
            history = company_params.history_lines(conn)
        finally:
            conn.close()
        from ui.widgets.cost_params_dialog import CostParamsDialog

        dlg = CostParamsDialog(values, history, self.save_cost_params, self._host.dialog_parent())
        self._last_params_dialog = dlg
        if not getattr(self._host, "_exec_dialogs", True):
            return
        dlg.exec()

    def save_cost_params(self, params: dict) -> tuple[bool, str]:
        from bll.pricing import company_params

        conn = self._connect()
        if conn is None:
            return False, company_params.NO_DB
        try:
            ok, said = company_params.save(conn, params)
            if ok:
                self._reload_books(conn)
                self._reload_rules(conn)
        finally:
            conn.close()
        self.said.emit(said)
        return ok, said

    def add_cost_cell(self) -> None:
        """「加一格…」：成本模型那张表上选中了一格就照它先填好。"""
        from bll.pricing import price_updates as pu

        if not can_edit_prices():
            self.said.emit(books.NO_PRICE_EDIT)
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            book = pu.cost_book_id(conn)
            cells = pu.book_cells(conn, book) if book is not None else []
        finally:
            conn.close()
        template = None
        if self._cost_mode:
            r = self._rules_table.currentRow()
            if 0 <= r < len(self._rule_rows):
                rid = int(self._rule_rows[r]["id"])
                template = next((c for c in cells if int(c["rule_id"]) == rid), None)
        from ui.widgets.cost_cell_dialog import CostCellDialog

        dlg = CostCellDialog(cells, template, self.save_cost_cell, self._host.dialog_parent())
        self._last_cell_dialog = dlg
        if not getattr(self._host, "_exec_dialogs", True):
            return
        dlg.exec()

    def save_cost_cell(self, charge: str, values: dict, amount) -> tuple[int | None, str]:
        from bll.pricing import price_updates as pu

        conn = self._connect()
        if conn is None:
            return None, "打不开数据库。"
        try:
            rule_id, said = pu.add_cell(conn, charge, values, amount)
            if rule_id is not None:
                self._book_id = pu.cost_book_id(conn)
                self._reload_books(conn)
                self._reload_items(conn)
                self._reload_rules(conn)
                self.show_tab("rules")
                for i, row in enumerate(self._rule_rows):
                    if int(row["id"]) == int(rule_id):
                        self._rules_table.setCurrentCell(i, books.COST_AMOUNT_COL)
                        break
        finally:
            conn.close()
        self.said.emit(said)
        return rule_id, said

    def _new_book(self) -> None:
        conn = self._connect()
        if conn is None:
            return
        try:
            self._book_id, said = books.new_book(conn)
            self._reload_books(conn)
            self._reload_items(conn)
            self._reload_rules(conn)
        finally:
            conn.close()
        self.show_tab("items")
        self.said.emit(said)

    def _delete_row(self, table_name: str, table: QTableWidget) -> None:
        row = table.currentRow()
        if row < 0:
            self.said.emit(books.NO_ROW)
            return
        item = table.item(row, 0)
        if item is None:
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            # 删的那一句在 bll（明言AI 也走它）：只给管理员删、每条记一笔更改记录，都在那一处
            from bll.pricing.engine import delete_price_rows

            said = delete_price_rows(conn, table_name, [int(item.text())])
            if table_name == "price_items":
                self._reload_items(conn)
            else:
                self._reload_rules(conn)
        finally:
            conn.close()
        self.said.emit(said)

    # ================================================================ 基价

    def _build_items(self) -> QWidget:
        page = QFrame()
        mark_panel(page)
        col = QVBoxLayout(page)
        col.setContentsMargins(14, 10, 14, 12)
        col.setSpacing(8)

        # 七个输入框两个一行：一行摆不下，会把设置页撑过工作区的下限 600
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        f = dict(books.ITEM_FIELDS)
        self._i_config = QLineEdit()
        bare_placeholder(self._i_config, f["product_config"])
        self._i_pattern = QLineEdit()
        bare_placeholder(self._i_pattern, f["config_pattern"])
        self._i_thickness = _spin(f["thickness_mm"], 0, 100, 1)
        self._i_price = _spin(f["unit_price"], 0, 99999, 2)
        self._i_area_min = _spin(f["area_min_m2"], 0, 999, 2)
        self._i_area_max = _spin(f["area_max_m2"], 0, 999, 2)
        self._i_min_charge = _spin(f["min_charge_m2"], 0, 999, 2)
        for i, w in enumerate((self._i_config, self._i_pattern, self._i_thickness, self._i_price,
                               self._i_area_min, self._i_area_max, self._i_min_charge)):
            grid.addWidget(w, i // 2, i % 2)
        acts = QHBoxLayout()
        acts.setSpacing(6)
        add = QPushButton("添加")
        set_btn_role(add, "primary")
        add.clicked.connect(self._add_item)
        acts.addWidget(add)
        remove = QPushButton("删除选中")
        set_btn_role(remove, "fail")
        remove.clicked.connect(lambda: self._delete_row("price_items", self._items_table))
        acts.addWidget(remove)
        #: 删价目行只给管理员（2026-10-14 用户「只给管理员删」）：没有权限就灰着（铁律 12：灰着不说为什么）
        self._remove_item_btn = remove
        grid.addLayout(acts, 3, 1)
        col.addLayout(grid)

        self._items_table = QTableWidget(0, len(books.ITEM_COLUMNS))
        self._items_table.setObjectName("priceItemsTable")
        self._items_table.setHorizontalHeaderLabels(books.ITEM_COLUMNS)
        self._items_table.verticalHeader().setVisible(False)
        self._items_table.setAlternatingRowColors(True)
        self._items_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._items_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._items_table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._items_table)
        self._item_rows: list[dict] = []
        _menu = install_row_menu(
            self._items_table, kind="price_item", label="价目行",
            row_getter=lambda i: self._item_rows[i] if 0 <= i < len(self._item_rows) else None)
        _menu.ask_ai.connect(self.ask_ai)
        col.addWidget(self._items_table, stretch=1)
        return page

    def _reload_items(self, conn) -> None:
        rows = books.list_items(conn, self._book_id)
        self._item_rows = rows
        self._items_table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(books.item_cells(row)):
                self._items_table.setItem(r, c, QTableWidgetItem(value))
        self._items_table.resizeColumnsToContents()

    def _add_item(self) -> None:
        if self._book_id is None:
            self.said.emit(books.NO_BOOK)
            return
        values = dict(product_config=self._i_config.text(), config_pattern=self._i_pattern.text(),
                      thickness_mm=self._i_thickness.value(), unit_price=self._i_price.value(),
                      area_min_m2=self._i_area_min.value(), area_max_m2=self._i_area_max.value(),
                      min_charge_m2=self._i_min_charge.value())
        why = books.item_problem(values["product_config"], values["config_pattern"], values["unit_price"])
        if why:
            self.said.emit(why)       # 不连库就能说的（与 books.add_item 同一份判据）
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            ok, said = books.add_item(conn, self._book_id, **values)
            if ok:
                self._reload_items(conn)
        finally:
            conn.close()
        if ok:
            self._i_config.clear()
            self._i_pattern.clear()
        self.said.emit(said)

    # ================================================================ 加价规则

    def _build_rules(self) -> QWidget:
        page = QFrame()
        mark_panel(page)
        col = QVBoxLayout(page)
        col.setContentsMargins(14, 10, 14, 12)
        col.setSpacing(8)

        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        f = dict(books.RULE_FIELDS)
        self._r_name = QLineEdit()
        bare_placeholder(self._r_name, f["name"])
        self._r_kind = QComboBox()
        for kind, zh in books.rule_kinds():
            self._r_kind.addItem(zh, kind)
        self._r_amount = _spin(f["amount"], 0, 99999, 2)
        self._r_trigger = QLineEdit()
        bare_placeholder(self._r_trigger, f["trigger"])
        for i, w in enumerate((self._r_name, self._r_kind, self._r_amount, self._r_trigger)):
            grid.addWidget(w, i // 2, i % 2)
        acts = QHBoxLayout()
        acts.setSpacing(6)
        acts.addStretch()
        add = QPushButton("添加")
        set_btn_role(add, "primary")
        add.clicked.connect(self._add_rule)
        acts.addWidget(add)
        remove = QPushButton("删除选中")
        set_btn_role(remove, "fail")
        remove.clicked.connect(lambda: self._delete_row("price_rules", self._rules_table))
        acts.addWidget(remove)
        self._remove_rule_btn = remove
        grid.addLayout(acts, 2, 0, 1, 2)
        col.addLayout(grid)
        self._rule_form = [self._r_name, self._r_kind, self._r_amount, self._r_trigger, add]

        # 成本模型那本（2026-12-02）：导入调价单；表下面摆选中那一格的改动记录
        notice_row = QHBoxLayout()
        notice_row.addStretch()
        self._notice_btn = QPushButton(books.NAMES["notice"])
        self._notice_btn.setObjectName("priceNoticeBtn")
        set_btn_role(self._notice_btn, "primary")
        self._notice_btn.clicked.connect(self.import_notice)
        notice_row.addWidget(self._notice_btn)
        self._notice_btn.hide()
        col.addLayout(notice_row)

        self._rules_table = QTableWidget(0, len(books.RULE_COLUMNS))
        self._rules_table.setObjectName("priceRulesTable")
        self._rules_table.setHorizontalHeaderLabels(books.RULE_COLUMNS)
        self._rules_table.verticalHeader().setVisible(False)
        self._rules_table.setAlternatingRowColors(True)
        self._rules_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._rules_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._rules_table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._rules_table)
        self._rule_rows: list[dict] = []
        _menu = install_row_menu(
            self._rules_table, kind="price_rule", label="加价规则",
            row_getter=lambda i: self._rule_rows[i] if 0 <= i < len(self._rule_rows) else None)
        _menu.ask_ai.connect(self.ask_ai)
        self._rules_table.itemChanged.connect(self._on_cost_cell_edited)
        self._rules_table.itemSelectionChanged.connect(self._show_cost_history)
        col.addWidget(self._rules_table, stretch=1)
        self._history_title = NoteLine(books.NAMES["history"])
        col.addWidget(self._history_title)
        self._history = QListWidget()
        self._history.setObjectName("priceCostHistory")
        self._history.setMaximumHeight(T.px(110))
        col.addWidget(self._history)
        self._history_title.hide()
        self._history.hide()
        return page

    def _reload_rules(self, conn) -> None:
        # 成本模型价表格子只给管理员看（判据在 books.list_rules）；那本选中时一格一行、金额能改（2026-12-02）
        admin = can_edit_prices()
        self._cost_mode = bool(admin and books.is_cost_book(conn, self._book_id))
        self._filling_rules = True
        try:
            if self._cost_mode:
                from bll import clock

                rows = books.cost_rows(conn, self._book_id, today=clock.now().date())
                columns, cells_of = books.COST_COLUMNS, (lambda row: row["cells"])
            else:
                rows = books.list_rules(conn, self._book_id, admin=admin)
                columns, cells_of = books.RULE_COLUMNS, books.rule_cells
            self._rule_rows = rows
            self._rules_table.clear()
            self._rules_table.setColumnCount(len(columns))
            self._rules_table.setHorizontalHeaderLabels(columns)
            self._rules_table.setRowCount(len(rows))
            for r, row in enumerate(rows):
                for c, value in enumerate(cells_of(row)):
                    item = QTableWidgetItem(value)
                    if not (self._cost_mode and c == books.COST_AMOUNT_COL):
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    self._rules_table.setItem(r, c, item)
            self._rules_table.setEditTriggers(
                (QTableWidget.EditTrigger.DoubleClicked | QTableWidget.EditTrigger.EditKeyPressed)
                if self._cost_mode else QTableWidget.EditTrigger.NoEditTriggers)
            self._rules_table.resizeColumnsToContents()
        finally:
            self._filling_rules = False
        for w in self._rule_form:
            w.setVisible(not self._cost_mode)
        self._notice_btn.setVisible(self._cost_mode)
        self._history_title.setVisible(self._cost_mode)
        self._history.setVisible(self._cost_mode)
        self._show_cost_history()

    def _show_cost_history(self) -> None:
        """选中成本模型的一格：表下面摆它的改动记录（数据，新的在前）。"""
        self._history.clear()
        if not self._cost_mode:
            return
        r = self._rules_table.currentRow()
        if 0 <= r < len(self._rule_rows):
            for line in self._rule_rows[r].get("history") or []:
                self._history.addItem(line)

    def _on_cost_cell_edited(self, item: QTableWidgetItem) -> None:
        """双击「金额」改完回车：写库（只给管理员，`price_updates.edit_amount` 记历史），再重读这张表。"""
        if self._filling_rules or not self._cost_mode or item.column() != books.COST_AMOUNT_COL:
            return
        r = item.row()
        if not (0 <= r < len(self._rule_rows)):
            return
        row = self._rule_rows[r]
        self.edit_cost_amount(int(row["id"]), item.text())

    def edit_cost_amount(self, rule_id: int, text: str) -> None:
        conn = self._connect()
        if conn is None:
            return
        try:
            _ok, said = books.edit_cost(conn, rule_id, text)
            self._reload_rules(conn)
            for i, row in enumerate(self._rule_rows):
                if int(row["id"]) == int(rule_id):
                    self._rules_table.setCurrentCell(i, books.COST_AMOUNT_COL)
                    break
        finally:
            conn.close()
        self.said.emit(said)

    # ================================================================ 导入调价单（2026-12-02）

    def _notice_planner(self, path: str, text: str, supplier: str, valid_from: str):
        """调价单那扇窗的读法：文件或粘贴的字 → (几格怎么改, 通篇的厂家, 通篇的日期, 一句)。不写库。"""
        from bll import clock

        conn = self._connect()
        if conn is None:
            return [], "", "", ""
        try:
            return books.notice_plan(conn, path=path, text=text, supplier=supplier, valid_from=valid_from,
                                     today=clock.now().date())
        finally:
            conn.close()

    def import_notice(self) -> None:
        """「导入调价单…」：弹窗读、人勾、点「改价」才写。"""
        if not can_edit_prices():
            self.said.emit(books.COST_ADMIN_ONLY)
            return
        from ui.widgets.price_notice_dialog import PriceNoticeDialog

        conn = self._connect()
        if conn is None:
            return
        try:
            sups = books.cost_suppliers(conn, self._book_id)
        finally:
            conn.close()
        dlg = PriceNoticeDialog(self._notice_planner, sups, self._host.dialog_parent())
        self._last_notice_dialog = dlg
        if not getattr(self._host, "_exec_dialogs", True):
            return
        if dlg.exec():
            self.apply_notice(dlg.picked())

    def apply_notice(self, planned) -> None:
        from bll.pricing import price_updates as pu

        conn = self._connect()
        if conn is None:
            return
        try:
            _n, said = pu.apply(conn, list(planned or []), source=pu.SOURCE_IMPORT, note="调价单")
            self._reload_rules(conn)
        finally:
            conn.close()
        self.said.emit(said)

    def _add_rule(self) -> None:
        if self._book_id is None:
            self.said.emit(books.NO_BOOK)
            return
        name = self._r_name.text().strip()
        why = books.rule_problem(name, self._r_kind.currentData(), self._r_amount.value())
        if why:
            self.said.emit(why)
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            ok, said = books.add_rule(conn, self._book_id, name=name, kind=self._r_kind.currentData(),
                                      amount=self._r_amount.value(), trigger=self._r_trigger.text())
            if ok:
                self._reload_rules(conn)
        finally:
            conn.close()
        if ok:
            self._r_name.clear()
            self._r_trigger.clear()
        self.said.emit(said)


def _spin(name: str, lo: float, hi: float, decimals: int) -> QDoubleSpinBox:
    """数字框旁边没有字段名，悬停与读屏名就是它的名字本身（「厚度mm」「单价」，铁律 12）。"""
    box = QDoubleSpinBox()
    box.setRange(lo, hi)
    box.setDecimals(decimals)
    name_tip(box, name)
    box.setSpecialValueText("—")      # 0 显示成「—」，表示不限
    return box

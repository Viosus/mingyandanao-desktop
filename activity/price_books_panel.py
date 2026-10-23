"""价目表与加价规则（2026-10-22 从报价页搬进设置页「价目表」那一组）。

用户 2026-10-22：「现在的报价界面太复杂，用户用起来只有两个板块」，问到价目表与加价规则放哪，答「挪到知识库或设置里」。
放进设置：它们是「价怎么算」的底，不是每单都动的东西；知识库那一页的页头已经挤到工作区下限了。

这一块的东西与原先报价页上那两段逐字一样（代码是搬过来的，判据一处没改）：
- 价目表下拉 + 四颗建表键（从合同建表 / 从料单建表 / 导入成本模型价表 / 新建空表）；
- 「基价」「加价规则」两张表，添加、删除选中（删只给管理员，`bll/pricing/engine.delete_price_rows` 一处拦）；
- 成本模型那本（内部成本价）只给管理员看：下拉里不摆、规则表里那几格不摆；导入成本模型价表要管理员；
- 看不到价的账号进来只写那一句没权限，一个数都不摆。

只有一处是新的：设置页里没有「当前单」，从合同 / 从料单建表先弹一扇挑单的窗（`OrderPickerDialog`）。

界面上只有名字、数据、结果（铁律 12）：灰着的键不说为什么，结果一句写进设置页底下那一行（`said`）。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll import errtext
from bll.numfmt import fmt_num
from bll.pricing.engine import RULE_KINDS, rule_kind_zh
from bll.widgets.theme import T
from ui.styles.loader import mark_panel, mark_table, set_btn_role
from ui.widgets.segmented_tabs import SegmentedTabs
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import bare_placeholder, name_tip

#: 两张表（`show_tab` 认这两个 key；AI 的 `open_page pricing focus=items|rules` 落到这里）
TABS = (("items", "基价"), ("rules", "加价规则"))


def can_see_price() -> bool:
    """**导不进账号模块 = 状态不明 = 不放行**（2026-09-13 erpf-49 审出，原先是 fail-open）。
    单机模式的信号是 `auth.yaml` 的 `enabled: false`，`can_see_price()` 自己就处理了单机。"""
    try:
        from bll.auth.service import can_see_price as _can

        return _can()
    except ImportError as exc:
        print(f"[pricing] 账号模块导入失败，按无权限处理: {exc!r}", file=sys.stderr, flush=True)
        return False


def can_admin() -> bool:
    """改价盘要管理员。判据只在 `bll.auth.service.can_admin`（单机模式恒为真）；导入链坏了不放行。"""
    try:
        from bll.auth.service import can_admin as _can

        return _can()
    except ImportError as exc:
        print(f"[pricing] 账号模块导入失败，按无权限处理: {exc!r}", file=sys.stderr, flush=True)
        return False


def price_denied_text() -> str:
    """看不到价的原因分「没登录」和「等级不够」（铁律 12：只说原因，不接下一步）。"""
    try:
        from bll.auth.service import current_identity

        who = current_identity()
        if not who.authenticated:
            return "未登录：单价与金额不可见，报价内容不予显示。" + (f"{who.why_not}" if who.why_not else "")
    except Exception:  # noqa: BLE001 - 判不出来就按等级不够说
        pass
    return "当前账号没有查看价格的权限，报价内容不予显示。"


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
        admin = can_admin()
        self._remove_item_btn.setEnabled(admin)
        self._remove_rule_btn.setEnabled(admin)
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
        from bll.pricing.cost_model import COST_BOOK_NAME

        rows = [dict(r) for r in conn.execute(
            "SELECT b.id, b.name, COALESCE(c.name,'') AS customer FROM price_books b"
            " LEFT JOIN customers c ON c.id = b.customer_id"
            " WHERE b.enabled = 1 ORDER BY b.id")]
        if not can_admin():
            # 成本模型那本是内部成本价（元/吨、各加工费），只给管理员看（2026-10-21 堵外泄）
            rows = [r for r in rows if r["name"] != COST_BOOK_NAME]
        current = self._book_id
        self._loading_books = True
        try:
            self._book_box.clear()
            for r in rows:
                label = r["name"] + (f"（{r['customer']}）" if r["customer"] else "（通用）")
                self._book_box.addItem(label, int(r["id"]))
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
        dlg = OrderPickerDialog(orders, self._host.dialog_parent(), title="价目表 · 选一单", confirm_text="照这一单建表")
        if not dlg.exec():
            return None
        try:
            return int((dlg.chosen() or {})["id"])
        except (KeyError, TypeError, ValueError):
            self.said.emit("挑中的这一单没有带出编号。")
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

        if not can_admin():
            self.said.emit("导入成本模型价表需要管理员权限。")
            return
        self._seed(seed_cost_model_book, None)

    def _new_book(self) -> None:
        conn = self._connect()
        if conn is None:
            return
        try:
            n = conn.execute("SELECT COUNT(*) FROM price_books").fetchone()[0]
            cur = conn.execute("INSERT INTO price_books(name, enabled) VALUES(?, 1)", (f"价目表 {n + 1}",))
            self._book_id = int(cur.lastrowid)
            conn.commit()
            self._reload_books(conn)
            self._reload_items(conn)
            self._reload_rules(conn)
        finally:
            conn.close()
        self.show_tab("items")
        self.said.emit("已新建一张通用价目表。")

    def _delete_row(self, table_name: str, table: QTableWidget) -> None:
        row = table.currentRow()
        if row < 0:
            self.said.emit("没有选中要删的行。")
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
        self._i_config = QLineEdit()
        bare_placeholder(self._i_config, "玻璃配置")
        self._i_pattern = QLineEdit()
        bare_placeholder(self._i_pattern, "配置正则")
        self._i_thickness = _spin("厚度mm", 0, 100, 1)
        self._i_price = _spin("单价", 0, 99999, 2)
        self._i_area_min = _spin("面积下限", 0, 999, 2)
        self._i_area_max = _spin("面积上限", 0, 999, 2)
        self._i_min_charge = _spin("最小计费面积", 0, 999, 2)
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

        self._items_table = QTableWidget(0, 8)
        self._items_table.setObjectName("priceItemsTable")
        self._items_table.setHorizontalHeaderLabels(
            ("编号", "配置", "配置正则", "厚度", "面积下限", "面积上限", "单价", "最小计费"))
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
        if self._book_id is None:
            self._items_table.setRowCount(0)
            self._item_rows = []
            return
        rows = [dict(r) for r in conn.execute(
            "SELECT id, product_config, config_pattern, thickness_mm, area_min_m2,"
            " area_max_m2, unit_price, min_charge_m2 FROM price_items"
            " WHERE price_book_id = ? ORDER BY id", (self._book_id,))]
        self._item_rows = rows
        self._items_table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, key in enumerate(("id", "product_config", "config_pattern", "thickness_mm", "area_min_m2",
                                     "area_max_m2", "unit_price", "min_charge_m2")):
                self._items_table.setItem(r, c, QTableWidgetItem(_fmt(row[key])))
        self._items_table.resizeColumnsToContents()

    def _add_item(self) -> None:
        if self._book_id is None:
            self.said.emit("还没有价目表。")
            return
        config = self._i_config.text().strip()
        pattern = self._i_pattern.text().strip()
        if not config and not pattern:
            self.said.emit("配置与配置正则至少填一个。")
            return
        price = self._i_price.value()
        if price <= 0:
            self.said.emit("单价要大于 0。")
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            conn.execute(
                "INSERT INTO price_items(price_book_id, product_config, config_pattern,"
                " thickness_mm, area_min_m2, area_max_m2, unit_price, min_charge_m2)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (self._book_id, config, pattern,
                 _none_if_zero(self._i_thickness.value()), _none_if_zero(self._i_area_min.value()),
                 _none_if_zero(self._i_area_max.value()), price, _none_if_zero(self._i_min_charge.value())))
            conn.commit()
            self._reload_items(conn)
        finally:
            conn.close()
        self._i_config.clear()
        self._i_pattern.clear()
        self.said.emit("已添加一条基价。")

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
        self._r_name = QLineEdit()
        bare_placeholder(self._r_name, "规则名")
        self._r_kind = QComboBox()
        for kind in RULE_KINDS:
            self._r_kind.addItem(rule_kind_zh(kind), kind)
        self._r_amount = _spin("金额", 0, 99999, 2)
        self._r_trigger = QLineEdit()
        bare_placeholder(self._r_trigger, "触发词")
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

        self._rules_table = QTableWidget(0, 5)
        self._rules_table.setObjectName("priceRulesTable")
        self._rules_table.setHorizontalHeaderLabels(("编号", "规则名", "计价方式", "金额", "触发条件"))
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
        col.addWidget(self._rules_table, stretch=1)
        return page

    def _reload_rules(self, conn) -> None:
        import json

        if self._book_id is None:
            self._rules_table.setRowCount(0)
            self._rule_rows = []
            return
        rows = [dict(r) for r in conn.execute(
            "SELECT id, name, kind, amount, condition_json FROM price_rules"
            " WHERE price_book_id = ? ORDER BY seq, id", (self._book_id,))]
        if not can_admin():
            from bll.pricing.cost_model import is_cost_cell

            rows = [r for r in rows if not is_cost_cell(r)]     # 成本模型价表格子只给管理员看
        self._rule_rows = rows
        self._rules_table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            try:
                cond = json.loads(row["condition_json"] or "{}")
            except ValueError:
                cond = {}
            words = "、".join(cond.get("remark_contains", []) or []) or "每一行都加"
            for c, value in enumerate((str(row["id"]), row["name"], rule_kind_zh(row["kind"]),
                                       _fmt(row["amount"]), words)):
                self._rules_table.setItem(r, c, QTableWidgetItem(value))
        self._rules_table.resizeColumnsToContents()

    def _add_rule(self) -> None:
        import json

        if self._book_id is None:
            self.said.emit("还没有价目表。")
            return
        name = self._r_name.text().strip()
        if not name:
            self.said.emit("规则名没填。")
            return
        amount = self._r_amount.value()
        if amount <= 0:
            self.said.emit("金额要大于 0。")
            return
        trigger = self._r_trigger.text().strip()
        cond = {"remark_contains": [trigger]} if trigger else {}
        conn = self._connect()
        if conn is None:
            return
        try:
            conn.execute(
                "INSERT INTO price_rules(price_book_id, name, kind, amount,"
                " condition_json, enabled, seq) VALUES(?,?,?,?,?,1,0)",
                (self._book_id, name, self._r_kind.currentData(), amount, json.dumps(cond, ensure_ascii=False)))
            conn.commit()
            self._reload_rules(conn)
        finally:
            conn.close()
        self._r_name.clear()
        self._r_trigger.clear()
        self.said.emit(f"已添加规则「{name}」。")


def _spin(name: str, lo: float, hi: float, decimals: int) -> QDoubleSpinBox:
    """数字框旁边没有字段名，悬停与读屏名就是它的名字本身（「厚度mm」「单价」，铁律 12）。"""
    box = QDoubleSpinBox()
    box.setRange(lo, hi)
    box.setDecimals(decimals)
    name_tip(box, name)
    box.setSpecialValueText("—")      # 0 显示成「—」，表示不限
    return box


def _none_if_zero(value: float):
    return None if value == 0 else value


def _fmt(value) -> str:
    """表格里的数字：空值显示「未提供」，整数不带尾零（铁律 3：缺值如实说）。数的写法是 `bll/numfmt.fmt_num`
    那一份（4 位小数）；**文字格子原样摆**——配置名、编号读成数会把「001」摆成「1」。"""
    if value is None or value == "":
        return "未提供"
    if isinstance(value, (int, float)):
        return fmt_num(value, 4) or "未提供"
    return str(value)

"""报价页「价目表」→「加工费」那一页：成本模型那本里剩下的格子（钢化、中空、磨边、打孔……）。

2026-12-06 收成只管加工费（用户：「基价与加价规则的界面太过于抽象，人类无法理解使用逻辑」）：原先一个类摆两个页签
（`part="books"`「基价与加价规则」/ `part="fees"`「加工费」），「基价与加价规则」那一半整页重排成「约定价」、搬去了
`activity/agreed_prices_panel.py`——价目表下拉、三颗建表键、内层页签、基价那一页、规则的输入格都跟着走了，这里不再有 `part`。
文件名与类名没改（报价页、几份测试按这个名字取）。同一天加了搜索（`set_query`，框在 `activity/price_maintenance.py`）。

这一页摆什么（判据与写库都在 `bll/pricing/books.py` / `price_updates.py`，网页版同一份）：
- 一格一行（`books.COST_COLUMNS`：哪一格、金额、单位、厂家、生效日期、现在作数、最近改动；流动价格表那几类与退役的老格子不摆，
  `books.cost_rows`）；**双击「金额」那一格直接改**（回车写库，改了全公司立刻用新价，记一笔历史）；
- 选中一格，表下面「改动记录」摆它的历史（数据，新的在前）；
- 「加一格…」（表上选中了一格就照它先填好，`ui/widgets/cost_cell_dialog.py`）、「导入成本模型价表」、「删除选中」。

加工费是内部成本价：只给有「维护价格」的人（`books.can_edit_prices`，同流动价格表）；没有的人进来只说那一句，一格都不摆。

搜索：全量存在 `_all_rows`，表上摆的是 `_rule_rows = find.keep(...)`（搜「哪一格」与「厂家」，`books.COST_FIND_COLS`）；
双击改金额、加一格、删除都照 `_rule_rows[r]` 取编号，筛着的时候不会改错行。新加的那一格被搜索词筛掉时发 `query_dropped`。

下面四个名字留着转引（报价页与几份测试按它们取）。界面上只有名字、数据、结果（铁律 12）：灰着的键不说为什么，
结果一句写进报价页底下那一行（`said`）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QListWidget, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout

from bll import errtext
from bll.pricing import books, find
from bll.pricing.books import can_admin, can_edit_prices, can_see_price, price_denied_text  # noqa: F401 - 报价页按这几个名字取
from bll.widgets.theme import T
from ui.styles.loader import mark_table, set_btn_role
from ui.widgets.min_rows import keep_rows
from ui.widgets.note_line import NoteLine
from ui.widgets.table_menu import install_row_menu
from ui.widgets.wrap_row import WrapRow


class PriceBooksPanel(QFrame):
    """报价页「价目表」里的「加工费」。`host` 是报价页（借它的 dialog_parent / `_exec_dialogs`）。"""

    #: 一句结果（报价页写到底下那一行）
    said = Signal(str)
    #: 表格右键「问 AI」那一句
    ask_ai = Signal(str)
    #: 价改了（加 / 删 / 改一格、导入）——报价页切回「报价」时按新的重算（2026-12-04）
    priced = Signal()
    #: 刚加的那一格被搜索词筛掉了：外面把搜索框清空（2026-12-06）
    query_dropped = Signal()

    def __init__(self, host) -> None:
        super().__init__()
        self._host = host
        #: 成本模型那本的编号（没有那一本是 None）
        self._book_id: int | None = None
        #: 眼下摆的是不是成本模型那本（一格一行、金额能改）
        self._cost_mode = False
        self._filling_rules = False
        self._query = ""
        #: 全部格子（没筛过的）与表上摆的那几行（筛过的；与表格行一一对应）
        self._all_rows: list[dict] = []
        self._rule_rows: list[dict] = []
        self.setObjectName("priceBooksPanel")
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)

        acts = WrapRow()
        # 2026-12-03 成本模型价表能加新的一格（有「维护价格」的人才摆，`books.can_edit_prices`）
        self._add_cell_btn = QPushButton("加一格…")
        self._add_cell_btn.setObjectName("costAddCellBtn")
        set_btn_role(self._add_cell_btn, "ghost")
        self._add_cell_btn.clicked.connect(self.add_cost_cell)
        self._add_cell_btn.hide()                # `refresh` 按权限摆
        acts.addWidget(self._add_cell_btn)
        self._cost_model_btn = QPushButton(books.NAMES["cost_model"])
        set_btn_role(self._cost_model_btn, "ghost")
        self._cost_model_btn.clicked.connect(self._seed_cost_model)
        acts.addWidget(self._cost_model_btn)
        acts.add_stretch()
        #: 删一格只给有「维护价格」的人：没有权限就灰着（铁律 12：灰着不说为什么）
        self._remove_btn = QPushButton(books.NAMES["delete"])
        set_btn_role(self._remove_btn, "fail")
        self._remove_btn.clicked.connect(self._delete_row)
        acts.addWidget(self._remove_btn)
        col.addLayout(acts)

        self._rules_table = QTableWidget(0, len(books.COST_COLUMNS))
        self._rules_table.setObjectName("priceRulesTable")
        self._rules_table.setHorizontalHeaderLabels(list(books.COST_COLUMNS))
        self._rules_table.verticalHeader().setVisible(False)
        self._rules_table.setAlternatingRowColors(True)
        self._rules_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._rules_table.setEditTriggers(QTableWidget.EditTrigger.DoubleClicked
                                          | QTableWidget.EditTrigger.EditKeyPressed)
        self._rules_table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._rules_table)
        keep_rows(self._rules_table)
        _menu = install_row_menu(
            self._rules_table, kind="price_rule", label="加工费",
            row_getter=lambda i: self._rule_rows[i] if 0 <= i < len(self._rule_rows) else None)
        _menu.ask_ai.connect(self.ask_ai)
        self._rules_table.itemChanged.connect(self._on_cost_cell_edited)
        self._rules_table.itemSelectionChanged.connect(self._show_cost_history)
        col.addWidget(self._rules_table, 1)

        # 表下面摆选中那一格的改动记录（调价单 2026-12-04 起改投到流动价格表）
        self._history_title = NoteLine(books.NAMES["history"])
        col.addWidget(self._history_title)
        self._history = QListWidget()
        self._history.setObjectName("priceCostHistory")
        self._history.setMaximumHeight(T.px(130))
        keep_rows(self._history)
        col.addWidget(self._history)

    # ================================================================ 对外

    def refresh(self) -> None:
        """重读一遍（一条库连接）。没有「维护价格」、看不到价时清空并说那一句。"""
        editor = can_edit_prices()
        self._remove_btn.setEnabled(editor)
        self._add_cell_btn.setVisible(editor)
        if not editor or not can_see_price():
            # 加工费是内部成本价：只给有「维护价格」的人（同流动价格表）
            self._all_rows, self._cost_mode = [], False
            self._fill_rules()
            self.said.emit(books.NO_PRICE_EDIT if not editor else price_denied_text())
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            self._reload_rules(conn)
        finally:
            conn.close()

    def set_query(self, text: str) -> None:
        """搜索词变了：照它筛（不连库；搜「哪一格」与「厂家」）。"""
        text = str(text or "")
        if text == self._query:
            return
        self._query = text
        self._fill_rules()

    # ================================================================ 共用

    def _connect(self):
        from bll.store import db

        try:
            return db.connect()
        except OSError as exc:
            self.said.emit(f"打不开数据库：{errtext.said(exc)}")
            return None

    def _reload_rules(self, conn, *, select: int | None = None) -> None:
        """读成本模型那本的格子（只给有「维护价格」的人），再照搜索词摆。`select`：摆完选中这个编号的那一格。"""
        from bll import clock
        from bll.pricing import price_updates as pu

        self._book_id = pu.cost_book_id(conn)
        self._cost_mode = bool(can_edit_prices() and self._book_id is not None)
        self._all_rows = (books.cost_rows(conn, self._book_id, today=clock.now().date())
                          if self._cost_mode else [])
        self._fill_rules(select=select)

    def env_item(self) -> str:
        """环境快照要的（`bll/agent/env.Snapshot.pricing_item`，2026-12-06「价目表维护」）：选中的是哪一格。
        只给名字与编号、不给价；只读行缓存，不连库。没选中回空串。"""
        r = self._rules_table.currentRow()
        if not (0 <= r < len(self._rule_rows)):
            return ""
        row = self._rule_rows[r]
        picked = len({i.row() for i in self._rules_table.selectionModel().selectedRows()})
        return f"「{row.get('name') or ''}」（编号 {row['id']}）" + (f" 等 {picked} 行" if picked > 1 else "")

    def _fill_rules(self, *, select: int | None = None) -> None:
        """把 `_all_rows` 照搜索词筛成 `_rule_rows` 摆上表（行缓存与表格行一一对应）。"""
        if select is None:
            r = self._rules_table.currentRow()
            select = int(self._rule_rows[r]["id"]) if 0 <= r < len(self._rule_rows) else None
        self._rule_rows = find.keep(self._all_rows, self._query,
                                    lambda row: [row["cells"][i] for i in books.COST_FIND_COLS])
        self._filling_rules = True
        try:
            self._rules_table.setRowCount(len(self._rule_rows))
            for r, row in enumerate(self._rule_rows):
                for c, value in enumerate(row["cells"]):
                    item = QTableWidgetItem(value)
                    if c != books.COST_AMOUNT_COL:
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    self._rules_table.setItem(r, c, item)
            self._rules_table.resizeColumnsToContents()
        finally:
            self._filling_rules = False
        if select is not None:
            for r, row in enumerate(self._rule_rows):
                if int(row["id"]) == int(select):
                    self._rules_table.setCurrentCell(r, books.COST_AMOUNT_COL)
                    break
        self._show_cost_history()

    def _seed_cost_model(self) -> None:
        """把 config/cost_model.yaml 的价表导入「成本模型」价目表。**要「维护价格」**（2026-09-12 那道 admin 门，
        2026-12-03 放宽到管理员 + 授权的人）：那份价表是内部成本价。单机模式仍然放行。"""
        from bll.pricing.engine import seed_cost_model_book

        if not can_edit_prices():
            self.said.emit(books.COST_ADMIN_ONLY)
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            _book_id, said = seed_cost_model_book(conn)
            self._reload_rules(conn)
        finally:
            conn.close()
        self.said.emit(said)
        self.priced.emit()

    # ================================================================ 加一格（2026-12-03）

    def add_cost_cell(self) -> None:
        """「加一格…」：表上选中了一格就照它先填好。"""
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
                self._reload_rules(conn, select=int(rule_id))
        finally:
            conn.close()
        if rule_id is not None and self._query \
                and all(int(row["id"]) != int(rule_id) for row in self._rule_rows):
            # 新加的那一格被搜索词筛掉了：请外面清空搜索框（清空会重摆），再选中它
            self.query_dropped.emit()
            self._fill_rules(select=int(rule_id))
        self.said.emit(said)
        self.priced.emit()
        return rule_id, said

    def _delete_row(self) -> None:
        """「删除选中」：删表上当前那一格（`engine.delete_price_rows`：要「维护价格」、每条记一笔更改记录）。"""
        r = self._rules_table.currentRow()
        if not (0 <= r < len(self._rule_rows)):
            self.said.emit(books.NO_ROW)
            return
        rule_id = int(self._rule_rows[r]["id"])
        conn = self._connect()
        if conn is None:
            return
        try:
            # 删的那一句在 bll（明言AI 也走它）：只给有「维护价格」的人删、每条记一笔更改记录，都在那一处
            from bll.pricing.engine import delete_price_rows

            said = delete_price_rows(conn, "price_rules", [rule_id])
            self._reload_rules(conn)
        finally:
            conn.close()
        self.said.emit(said)
        self.priced.emit()

    # ================================================================ 改金额、改动记录

    def _show_cost_history(self) -> None:
        """选中一格：表下面摆它的改动记录（数据，新的在前）。"""
        self._history.clear()
        r = self._rules_table.currentRow()
        if 0 <= r < len(self._rule_rows):
            for line in self._rule_rows[r].get("history") or []:
                self._history.addItem(line)

    def _on_cost_cell_edited(self, item: QTableWidgetItem) -> None:
        """双击「金额」改完回车：写库（`price_updates.edit_amount` 记历史），再重读这张表。"""
        if self._filling_rules or not self._cost_mode or item.column() != books.COST_AMOUNT_COL:
            return
        r = item.row()
        if not (0 <= r < len(self._rule_rows)):
            return
        self.edit_cost_amount(int(self._rule_rows[r]["id"]), item.text())

    def edit_cost_amount(self, rule_id: int, text: str) -> None:
        conn = self._connect()
        if conn is None:
            return
        try:
            _ok, said = books.edit_cost(conn, rule_id, text)
            self._reload_rules(conn, select=int(rule_id))
        finally:
            conn.close()
        self.said.emit(said)
        self.priced.emit()


__all__ = ["PriceBooksPanel"]

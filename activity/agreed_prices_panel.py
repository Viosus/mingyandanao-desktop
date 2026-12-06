"""报价页「价目表」→「约定价」那一页（2026-12-06，原「基价与加价规则」整页重排）。

用户原话：「基价与加价规则的界面太过于抽象，人类无法理解使用逻辑。」原先是一个价目表下拉、两张八列 / 五列的表、
一排没有名字的输入框；看不出哪一本在用、一条规则什么时候加、几条凑在一起怎么算。现在：

- **左边「价目表」**：每一本一行——价目表 / 给谁用 / 现在（在用、被哪一本顶掉、空的、停用……，判据 `engine.book_standings`，
  与报价时挑表同一份）；下面三颗建表键（从合同建表 / 从料单建表 / 新建空表）。
- **右边是选中那一本**：抬头一行（名字、给谁用、现在）+「改这一本…」；「单价」「另加的费用」两张表，每条读成一句话
  （`agreed.item_sentence` / `rule_sentence`）；各有 新增… / 修改… / 删除，双击一行 = 修改，右键多 修改… / 删除。
- **试算**：填一个规格（同报价页「规格」那一格的写法）照这一本算一遍，几行结果摆在下面，对上的单价与加上的费用在两张表里选中。
- 小窗是流动价格表那一扇通吃的 `FieldsDialog`，格子取 `agreed.item_form / rule_form / book_form`（网页版同一份）。

权限（用户 2026-12-06 拍板）：新增与建表照旧（能看价的人都能）；**修改、删除、改这一本要「维护价格」**——没有的人那几颗键灰着
（铁律 12：灰着不说为什么），硬走到只说那一句。看不到价的账号进来一行都不摆、只说那一句。

600 宽时价目表在上、条目在下；够宽（`T.px(760)`）左右并排（`resizeEvent` 换 `QBoxLayout` 的方向，同绘图标准那一组），
左边那一栏占这一页的三成多（夹在 `LEFT_MIN_W`～`LEFT_MAX_W` 之间）。三张表都是三列：一列吃掉剩下的宽度（放不下末尾省略、
全文在那一格的悬停里），别的列照内容——三列恒在表里摆全，不出横向滚动条（「现在」那一列不许靠横着滚才看得到）。
整块套一层能竖着滚的区：四张表各守三行（铁律 13），摆得下就不滚（`_Table` 把「想要的高度」定成三行的下限），
矮窗口里滚，不把报价页的下限顶高；试算完把那几行滚到眼前。

搜索（`set_query`，框在 `activity/price_maintenance.py` 页签条右边）：左边只留对得上的那几本，右边只摆对得上的条目
（`agreed.page`）。三张表都照 `page()` 交来的那几行填，行缓存与表格行一一对应，筛着的时候改的、删的也是眼前那一行。
新增（或改完）的那一条被搜索词筛掉时发 `query_dropped`，外面把搜索框清空。

零业务逻辑：读、句子、小窗的格子与存法在 `bll/pricing/agreed.py`，试算在 `bll/quote/trial.py`，删在 `engine.delete_price_rows`。
只有名字、数据、结果（铁律 12）。
"""

from __future__ import annotations

from PySide6.QtCore import QItemSelectionModel, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll import errtext
from bll.pricing import agreed, books
from bll.widgets.theme import T
from ui.styles.loader import mark_panel, mark_table, set_btn_role
from ui.widgets.min_rows import keep_rows
from ui.widgets.note_line import NoteLine
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import bare_placeholder, item_data_tip
from ui.widgets.wrap_row import WrapRow

#: 两张条目表在库里叫什么（`engine.delete_price_rows` 只认这两个）
ITEMS, RULES = "price_items", "price_rules"
#: 这一页够这么宽就左右并排，不够就价目表在上、条目在下
WIDE_FROM = 760
#: 并排时左边那一栏占这一页多宽（夹在最窄、最宽之间）：三列「价目表 / 给谁用 / 现在」要一眼看全，不许靠横着滚
LEFT_SHARE, LEFT_MIN_W, LEFT_MAX_W = 0.34, 240, 380
#: 上下摞着时左表最高摆多高（再多在它自己里面滚，别把条目挤到屏幕外面）
BOOKS_MAX_H = 190
#: 不拉伸的那几列最宽摆多宽（放不下末尾省略，全文在那一格的悬停里）
COL_CAP_W = 240
_NO_CAP = 16777215
#: 试算那几行最高摆多高（再多就在它自己里面滚）
TRIAL_MAX_H = 170

NO_PICK = "没有选中要改的那一条。"
DB_CLOSED = "打不开数据库。"


class AgreedPricesPanel(QFrame):
    """「约定价」那一页。`host` 是报价页（借它的 dialog_parent / `_exec_dialogs`）。"""

    said = Signal(str)
    ask_ai = Signal(str)
    #: 价改了（加 / 改 / 删一条、建表、改一本）——报价页切回「报价」时按新的重算
    priced = Signal()
    #: 刚加（或刚改）的那一条被搜索词筛掉了：外面把搜索框清空
    query_dropped = Signal()

    def __init__(self, host) -> None:
        super().__init__()
        self._host = host
        self._snap: agreed.Snapshot | None = None
        self._book_id: int | None = None
        self._query = ""
        self._book_rows: list[dict] = []
        self._item_rows: list[dict] = []
        self._rule_rows: list[dict] = []
        self._filling = False
        #: 老的 `focus=items|rules` 要滚到哪张表（`show_part`）
        self._part = ""
        self.setObjectName("agreedPricesPanel")
        n = agreed.NAMES

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._scroll = QScrollArea()
        self._scroll.setObjectName("agreedScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        #: 价目表与条目：先上下摞（最窄宽度一开始就过得了工作区下限），够宽了在 `resizeEvent` 里改左右
        self._split = QBoxLayout(QBoxLayout.Direction.TopToBottom, inner)
        self._split.setContentsMargins(0, 0, 0, 0)
        self._split.setSpacing(10)

        # ---- 左：价目表
        self._left = QFrame()
        mark_panel(self._left)
        left = QVBoxLayout(self._left)
        left.setContentsMargins(14, 10, 14, 12)
        left.setSpacing(8)
        left.addWidget(_caption(n["books"]))
        self._book_table = self._table("agreedBookTable", agreed.BOOK_COLUMNS, stretch=1)
        self._book_table.setMaximumHeight(T.px(BOOKS_MAX_H))
        self._book_table.itemSelectionChanged.connect(self._on_book_picked)
        # 每张表都要有右键菜单（复制 / 问 AI；`tests/test_table_menu.py`）；这一张多一项「改这一本…」
        book_menu = install_row_menu(self._book_table, kind="price_item", label=n["books"],
                                     row_getter=self._book_at, extra=self._book_menu_extra)
        book_menu.ask_ai.connect(self.ask_ai)
        left.addWidget(self._book_table, 1)
        seeds = WrapRow()
        for text, role, slot in ((n["from_contract"], "primary", self.seed_from_contract),
                                 (n["from_material"], "ghost", self.seed_from_material),
                                 (n["new_book"], "ghost", self.new_book)):
            btn = QPushButton(text)
            set_btn_role(btn, role)
            btn.clicked.connect(lambda _=False, fn=slot: fn())
            seeds.addWidget(btn)
        left.addLayout(seeds)
        self._split.addWidget(self._left, 1)

        # ---- 右：选中那一本
        self._right = QFrame()
        mark_panel(self._right)
        right = QVBoxLayout(self._right)
        right.setContentsMargins(14, 10, 14, 12)
        right.setSpacing(8)
        head = WrapRow()
        self._head = NoteLine()
        self._head.setObjectName("agreedBookHead")
        head.addWidget(self._head, 1)
        head.add_stretch()
        self._edit_book_btn = self._key(n["edit_book"], "ghost", self.edit_book)
        head.addWidget(self._edit_book_btn)
        right.addLayout(head)

        self._items_table = self._table("agreedItemsTable", agreed.ITEM_COLUMNS, stretch=2)
        self._item_edit_btn, self._item_del_btn = self._section(right, n["items"], ITEMS, self._items_table)
        self._rules_table = self._table("agreedRulesTable", agreed.RULE_COLUMNS, stretch=2)
        self._rule_edit_btn, self._rule_del_btn = self._section(right, n["rules"], RULES, self._rules_table)
        for table, kind, label in ((self._items_table, "price_item", "约定单价"),
                                   (self._rules_table, "price_rule", n["rules"])):
            name = ITEMS if table is self._items_table else RULES
            menu = install_row_menu(table, kind=kind, label=label,
                                    row_getter=lambda i, t=name: self._row_at(t, i),
                                    extra=lambda m, rows, t=name: self._menu_extra(t, m, rows))
            menu.ask_ai.connect(self.ask_ai)
            table.cellDoubleClicked.connect(lambda r, _c, t=name: self.edit_row(t, r))

        trial = QHBoxLayout()
        trial.setSpacing(6)
        self._trial_edit = QLineEdit()
        self._trial_edit.setObjectName("agreedTrialSpec")
        bare_placeholder(self._trial_edit, n["spec"])
        self._trial_edit.setAccessibleName(n["spec"])
        self._trial_edit.returnPressed.connect(self.run_trial)
        trial.addWidget(self._trial_edit, 1)
        trial.addWidget(self._key(n["trial"], "outline", self.run_trial))
        right.addLayout(trial)
        self._trial_list = _Lines()
        self._trial_list.setObjectName("agreedTrialLines")
        self._trial_list.setWordWrap(True)
        self._trial_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._trial_list.setMaximumHeight(T.px(TRIAL_MAX_H))
        keep_rows(self._trial_list)
        right.addWidget(self._trial_list, 2)
        self._split.addWidget(self._right, 3)

        self._scroll.setWidget(inner)
        outer.addWidget(self._scroll)
        self._sync_keys()

    # ================================================================ 搭

    def _table(self, name: str, columns, *, stretch: int) -> QTableWidget:
        """一张三列的表。第 `stretch` 列吃掉剩下的宽度（放不下末尾省略），别的列照内容、封顶 `COL_CAP_W`
        ——三列恒在表里摆全，不出横向滚动条。"""
        table = _Table(0, len(columns))
        table.setObjectName(name)
        table.setHorizontalHeaderLabels(list(columns))
        table.verticalHeader().setVisible(False)
        table.setAlternatingRowColors(True)
        table.setWordWrap(False)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        mark_table(table)
        head = table.horizontalHeader()
        head.setMaximumSectionSize(-1)           # `mark_table` 给每一列封了顶；这里拉伸的那一列要能比它宽
        head.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
        keep_rows(table)
        return table

    def _key(self, text: str, role: str, slot) -> QPushButton:
        btn = QPushButton(text)
        set_btn_role(btn, role)
        btn.clicked.connect(lambda _=False: slot())
        return btn

    def _section(self, col: QVBoxLayout, title: str, table_name: str, table: QTableWidget):
        """一张条目表：名字那一行（靠右 新增… / 修改… / 删除）+ 表。回（修改键, 删除键）。"""
        n = agreed.NAMES
        row = WrapRow()
        row.addWidget(_caption(title))
        row.add_stretch()
        row.addWidget(self._key(n["add"], "primary", lambda: self.add_row(table_name)))
        edit = self._key(n["edit"], "ghost", lambda: self.edit_row(table_name))
        row.addWidget(edit)
        remove = self._key(n["delete"], "fail", lambda: self.delete_rows(table_name))
        row.addWidget(remove)
        col.addLayout(row)
        col.addWidget(table, 3)
        return edit, remove

    def resizeEvent(self, event) -> None:  # noqa: N802
        """够宽就把价目表与条目左右并排，不够就上下摞（开着明言AI 那一栏时工作区只有一半宽）。"""
        super().resizeEvent(event)
        wide = self.width() >= T.px(WIDE_FROM)
        want = QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom
        if self._split.direction() != want:
            self._split.setDirection(want)
            self._book_table.setMaximumHeight(_NO_CAP if wide else T.px(BOOKS_MAX_H))
        if wide:
            w = max(T.px(LEFT_MIN_W), min(T.px(LEFT_MAX_W), int(self.width() * LEFT_SHARE)))
            self._left.setFixedWidth(w)
        else:
            self._left.setMinimumWidth(0)
            self._left.setMaximumWidth(_NO_CAP)

    # ================================================================ 读

    def _connect(self):
        from bll.store import db

        try:
            return db.connect()
        except OSError as exc:
            self.said.emit(f"打不开数据库：{errtext.said(exc)}")
            return None

    def _gate(self) -> bool:
        """看得到价才往下做；看不到说那一句。"""
        if books.can_see_price():
            return True
        self.said.emit(books.price_denied_text())
        return False

    def _sync_keys(self) -> None:
        """没有「维护价格」：修改…、删除、改这一本… 灰着（新增与建表键照旧）。"""
        editor = books.can_edit_prices()
        for btn in (self._edit_book_btn, self._item_edit_btn, self._item_del_btn,
                    self._rule_edit_btn, self._rule_del_btn):
            btn.setEnabled(editor)

    def refresh(self) -> None:
        """重读一遍（一条库连接）。看不到价时清空并说那一句。"""
        self._sync_keys()
        if not books.can_see_price():
            self._snap = None
            self._trial_list.clear()
            self._show_page()
            self.said.emit(books.price_denied_text())
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            self._reload(conn)
        finally:
            conn.close()
        self._reveal_part()

    def _reload(self, conn, *, book_id: int | None = None) -> None:
        self._snap = agreed.snapshot(conn)
        if book_id is not None:
            self._book_id = int(book_id)
        self._trial_list.clear()
        self._show_page()

    def set_query(self, text: str) -> None:
        """搜索词变了：照它筛（不连库）。"""
        text = str(text or "")
        if text == self._query:
            return
        self._query = text
        if self._snap is not None:
            self._show_page()

    def _show_page(self, *, left: bool = True) -> None:
        """照快照、选着的那一本与搜索词把三张表摆出来（`left=False`：只换右边，人刚在左表上点了一行）。"""
        page = (agreed.page(self._snap, self._book_id, self._query) if self._snap is not None
                else {"books": [], "book_id": None, "head": "", "items": [], "rules": []})
        self._book_id = page["book_id"]
        self._item_rows, self._rule_rows = list(page["items"]), list(page["rules"])
        self._filling = True
        try:
            if left:
                self._book_rows = list(page["books"])
                self._put(self._book_table, self._book_rows)
                for r, row in enumerate(self._book_rows):
                    if row["id"] == self._book_id:
                        self._book_table.selectRow(r)
                        break
            self._head.setText(page["head"])
            self._put(self._items_table, self._item_rows)
            self._put(self._rules_table, self._rule_rows)
        finally:
            self._filling = False

    @staticmethod
    def _put(table: QTableWidget, rows: list[dict]) -> None:
        table.clearSelection()
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row["cells"]):
                item = QTableWidgetItem(str(value))
                # 放不下时末尾省略：全文在这一格的悬停里（数据）——条目那两张表是整句，价目表那张是这一格自己
                item_data_tip(item, (row.get("text") or str(value)) if c else "")
                table.setItem(r, c, item)
        # 一列一列量（`resizeColumnsToContents()` 会连拉伸的那一列一起按内容定宽，剩下的宽度就空着了）
        head = table.horizontalHeader()
        cap = T.px(COL_CAP_W)
        for c in range(table.columnCount()):
            if head.sectionResizeMode(c) == QHeaderView.ResizeMode.Stretch:
                continue
            table.resizeColumnToContents(c)
            if table.columnWidth(c) > cap:
                table.setColumnWidth(c, cap)

    def _on_book_picked(self) -> None:
        if self._filling:
            return
        r = self._book_table.currentRow()
        if not (0 <= r < len(self._book_rows)) or self._book_rows[r]["id"] == self._book_id:
            return
        self._book_id = int(self._book_rows[r]["id"])
        self._trial_list.clear()
        self._show_page(left=False)

    def show_part(self, key: str) -> None:
        """把「单价」或「另加的费用」那张表滚到眼前（老的 `focus=items|rules` 落到这里）。"""
        self._part = key if key in ("items", "rules") else ""
        self._reveal_part()
        QTimer.singleShot(0, self._reveal_part)          # 这一页刚露出来时排版还没做完，下一轮再滚一次

    def _reveal_part(self) -> None:
        table = {"items": self._items_table, "rules": self._rules_table}.get(self._part)
        if table is not None:
            self._scroll.ensureWidgetVisible(table, 0, T.px(48))

    # ================================================================ 眼前这一本、这一行

    def _book(self) -> dict | None:
        if self._snap is None or self._book_id is None:
            return None
        return next((b for b in self._snap.books if int(b["id"]) == self._book_id), None)

    def _raw_rows(self, table_name: str) -> list:
        """快照里这一本的原始行（没筛过的）。"""
        if self._snap is None or self._book_id is None:
            return []
        return (self._snap.items if table_name == ITEMS else self._snap.rules).get(self._book_id, [])

    def _shown(self, table_name: str) -> tuple[QTableWidget, list[dict]]:
        return (self._items_table, self._item_rows) if table_name == ITEMS else (self._rules_table, self._rule_rows)

    def _book_at(self, r: int) -> dict | None:
        return self._book_rows[r] if 0 <= r < len(self._book_rows) else None

    def _book_menu_extra(self, menu: QMenu, rows: list[dict]) -> None:
        """价目表那张表右键多的一项：改这一本…（点中的那一本；没有「维护价格」灰着）。"""
        row = getattr(menu, "anchor_row", None) or (rows[0] if len(rows) == 1 else None)
        menu.addSeparator()
        act = menu.addAction(agreed.NAMES["edit_book"], lambda: self._edit_book_of(row))
        act.setEnabled(books.can_edit_prices() and row is not None)

    def _edit_book_of(self, row: dict | None) -> None:
        if row is None:
            return
        if int(row["id"]) != self._book_id:
            self._book_id = int(row["id"])
            self._trial_list.clear()
            self._show_page(left=True)
        self.edit_book()

    def _row_at(self, table_name: str, r: int) -> dict | None:
        _table, rows = self._shown(table_name)
        return rows[r] if 0 <= r < len(rows) else None

    def _picked(self, table_name: str) -> list[dict]:
        """这张表上选中的那几行（照表上的先后）；一行都没选中时算当前行。"""
        table, rows = self._shown(table_name)
        picked = sorted({i.row() for i in table.selectionModel().selectedRows()})
        if not picked and table.currentRow() >= 0:
            picked = [table.currentRow()]
        return [rows[r] for r in picked if 0 <= r < len(rows)]

    def env_item(self) -> str:
        """环境快照要的（`bll/agent/env.Snapshot.pricing_item`，2026-12-06「价目表维护」）：眼前是哪一本价目表、
        选中的是哪一条单价 / 另加的费用。只给名字与编号、不给价；只读行缓存，不连库。没有价目表回空串。"""
        book = self._book()
        if book is None:
            return ""
        said = f"价目表「{str(book.get('name') or '')}」（编号 {int(book['id'])}）"
        chosen = {name: sorted({i.row() for i in self._shown(name)[0].selectionModel().selectedRows()})
                  for name in (ITEMS, RULES)}
        # 两张表都选着东西时，照焦点在哪张表上；都没焦点先说单价
        name = RULES if chosen[RULES] and (not chosen[ITEMS] or self._rules_table.hasFocus()) else ITEMS
        rows = [self._shown(name)[1][r] for r in chosen[name] if 0 <= r < len(self._shown(name)[1])]
        if not rows:
            return said
        first = rows[0]
        if name == ITEMS:
            what = f"单价「{str(first['cells'][1])}」"
        else:
            what = f"另加的费用「{str(first.get('name') or '')}」"
        return f"{said}的{what}（编号 {int(first['id'])}）" + (f" 等 {len(rows)} 条" if len(rows) > 1 else "")

    def _select_ids(self, table_name: str, ids) -> None:
        """在表上选中这几个编号的行（筛掉了的选不中）。"""
        table, rows = self._shown(table_name)
        want = {int(i) for i in ids or ()}
        table.clearSelection()
        flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        first = None
        for r, row in enumerate(rows):
            if int(row["id"]) in want:
                table.selectionModel().select(table.model().index(r, 0), flags)
                first = r if first is None else first
        if first is not None:
            table.scrollToItem(table.item(first, 0))

    def _reveal_row(self, table_name: str, row_id) -> None:
        """刚存的那一条：被搜索词筛掉了就请外面清空搜索框，再在表上选中它。"""
        if row_id is None:
            return
        if self._query and all(int(r["id"]) != int(row_id) for r in self._shown(table_name)[1]):
            self.query_dropped.emit()
        self._select_ids(table_name, [row_id])

    # ================================================================ 小窗

    def _dialog_parent(self):
        fn = getattr(self._host, "dialog_parent", None)
        return fn() if callable(fn) else self.window()

    def _exec(self) -> bool:
        return bool(getattr(self._host, "_exec_dialogs", True))

    def _dialog(self, form: dict, saver):
        from ui.widgets.brand_row_dialog import Field, FieldsDialog

        dlg = FieldsDialog(form["title"], [Field(**f) for f in form["fields"]], saver, ok_text=form["ok"],
                           parent=self._dialog_parent())
        self._last_dialog = dlg
        if self._exec():
            dlg.exec()
        return dlg

    def _saver(self, fn, table_name: str = "", row_id=None):
        """小窗的 saver：连库做 → 成了重读并发 `priced`；回 (成没成, 一句)。没成留着窗。"""
        def save(values):
            conn = self._connect()
            if conn is None:
                return False, DB_CLOSED
            before = {int(r["id"]) for r in self._raw_rows(table_name)} if table_name else set()
            try:
                ok, said = fn(conn, values)
                if ok:
                    self._reload(conn)
            finally:
                conn.close()
            self.said.emit(said)
            if ok:
                self.priced.emit()
                if table_name:
                    new = [int(r["id"]) for r in self._raw_rows(table_name) if int(r["id"]) not in before]
                    self._reveal_row(table_name, row_id if row_id is not None else (new[-1] if new else None))
            return ok, said
        return save

    def add_row(self, table_name: str):
        """「新增…」：这一本里加一条单价 / 另加的费用（能看价的人都能加）。"""
        if not self._gate():
            return None
        if self._book_id is None:
            self.said.emit(books.NO_BOOK)
            return None
        book_id = self._book_id
        if table_name == ITEMS:
            return self._dialog(agreed.item_form(), self._saver(
                lambda conn, v: agreed.save_item(conn, book_id, v), ITEMS))
        return self._dialog(agreed.rule_form(), self._saver(
            lambda conn, v: agreed.save_rule(conn, book_id, v), RULES))

    def edit_row(self, table_name: str, at: int | None = None, row_id: int | None = None):
        """「修改…」（双击一行、右键也到这里）：要「维护价格」。`at` 是表上第几行，不给用选中的那一行。"""
        if not self._gate():
            return None
        if not books.can_edit_prices():
            self.said.emit(books.NO_PRICE_EDIT)
            return None
        if row_id is None:
            row = self._row_at(table_name, at) if at is not None else next(iter(self._picked(table_name)), None)
            row_id = int(row["id"]) if row else None
        raw = next((r for r in self._raw_rows(table_name) if int(r["id"]) == row_id), None)
        if raw is None:
            self.said.emit(NO_PICK)
            return None
        book_id, rid = self._book_id, int(row_id)
        if table_name == ITEMS:
            return self._dialog(agreed.item_form(raw), self._saver(
                lambda conn, v: agreed.save_item(conn, book_id, v, rid), ITEMS, rid))
        return self._dialog(agreed.rule_form(raw), self._saver(
            lambda conn, v: agreed.save_rule(conn, book_id, v, rid), RULES, rid))

    def edit_book(self):
        """「改这一本…」：名字 / 给谁用 / 用不用（要「维护价格」）。"""
        if not self._gate():
            return None
        if not books.can_edit_prices():
            self.said.emit(books.NO_PRICE_EDIT)
            return None
        book = self._book()
        if book is None:
            self.said.emit(books.NO_BOOK)
            return None
        conn = self._connect()
        if conn is None:
            return None
        try:
            customers = agreed.customer_names(conn)
        finally:
            conn.close()
        book_id = int(book["id"])
        return self._dialog(agreed.book_form(book, customers), self._saver(
            lambda conn, v: agreed.save_book(conn, book_id, v)))

    # ================================================================ 删

    def _ask_delete(self, table_name: str, rows: list[dict]) -> bool:
        from ui.widgets.confirm_dialog import ConfirmDialog

        if not self._exec():
            return True
        n = agreed.NAMES
        what = n["items"] if table_name == ITEMS else n["rules"]
        body = f"删除「{rows[0]['text']}」？" if len(rows) == 1 else f"删除选中的 {len(rows)} 条{what}？"
        dlg = ConfirmDialog(self._dialog_parent(), n["delete"], body, confirm_text=n["delete"], danger=True)
        return bool(dlg.exec())

    def delete_rows(self, table_name: str, rows: list[dict] | None = None) -> None:
        """「删除」：选中的那几条（先问一句；要「维护价格」，`engine.delete_price_rows` 那一处判、每条记一笔更改记录）。"""
        if not self._gate():
            return
        if not books.can_edit_prices():
            self.said.emit(books.NO_PRICE_EDIT)
            return
        rows = list(rows) if rows is not None else self._picked(table_name)
        if not rows:
            self.said.emit(books.NO_ROW)
            return
        if not self._ask_delete(table_name, rows):
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            from bll.pricing.engine import delete_price_rows

            said = delete_price_rows(conn, table_name, [int(r["id"]) for r in rows])
            self._reload(conn)
        finally:
            conn.close()
        self.said.emit(said)
        self.priced.emit()

    def _menu_extra(self, table_name: str, menu: QMenu, rows: list[dict]) -> None:
        """右键菜单里这张表自己的两样：修改…（点中的那一行）、删除（选中的那几行）。没有「维护价格」灰着。"""
        n = agreed.NAMES
        row = getattr(menu, "anchor_row", None) or (rows[0] if len(rows) == 1 else None)
        editor = books.can_edit_prices()
        menu.addSeparator()
        act = menu.addAction(n["edit"], lambda: row is not None and self.edit_row(table_name, row_id=int(row["id"])))
        act.setEnabled(editor and row is not None)
        act = menu.addAction(n["delete"], lambda: self.delete_rows(table_name, rows))
        act.setEnabled(editor and bool(rows))

    # ================================================================ 建表

    def _pick_order(self) -> int | None:
        """从合同 / 料单建表先挑一单（取消 = None）。测试里不弹窗，调用方直接给 order_id。"""
        if not self._exec():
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
        dlg = OrderPickerDialog(orders, self._dialog_parent(), title=books.NAMES["pick_title"],
                                confirm_text=books.NAMES["pick_ok"])
        if not dlg.exec():
            return None
        try:
            return int((dlg.chosen() or {})["id"])
        except (KeyError, TypeError, ValueError):
            self.said.emit(books.PICK_NO_ID)
            return None

    def _seed(self, fn) -> None:
        """建一本（`fn(conn) -> (编号或 None, 一句)`）→ 重读、选中它、说那一句。"""
        conn = self._connect()
        if conn is None:
            return
        try:
            book_id, said = fn(conn)
            self._reload(conn, book_id=book_id)
        finally:
            conn.close()
        self.said.emit(said)
        if book_id is None:
            return
        self.priced.emit()
        if self._query and self._book_id != int(book_id):
            # 新建的那一本被搜索词筛掉了：请外面清空搜索框，再选中它
            self.query_dropped.emit()
            self._book_id = int(book_id)
            self._show_page()

    def seed_from_contract(self, order_id: int | None = None) -> None:
        """从已签合同的价档建价目表（合同里本来就写着谈定的单价，不用手敲）。"""
        from bll.pricing.engine import seed_book_from_contract

        if not self._gate():
            return
        oid = order_id if order_id is not None else self._pick_order()
        if oid is not None:
            self._seed(lambda conn: seed_book_from_contract(conn, oid))

    def seed_from_material(self, order_id: int | None = None) -> None:
        """从一单带单价的料单建价目表（很多单只有带价料单、没有合同价档）。"""
        from bll.pricing.engine import seed_book_from_material_list

        if not self._gate():
            return
        oid = order_id if order_id is not None else self._pick_order()
        if oid is not None:
            self._seed(lambda conn: seed_book_from_material_list(conn, oid))

    def new_book(self) -> None:
        if self._gate():
            self._seed(books.new_book)

    # ================================================================ 试算

    def run_trial(self) -> None:
        """「试算」：照选中的这一本把「规格」那一格算一遍；几行结果摆在下面，对上的单价与加上的费用在两张表里选中。"""
        from bll.quote import trial

        if not self._gate():
            return
        if self._book_id is None:
            self.said.emit(books.NO_BOOK)
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            got = trial.book_trial(conn, self._book_id, self._trial_edit.text())
        finally:
            conn.close()
        self._trial_list.clear()
        for line in got["lines"]:
            item = QListWidgetItem(line)
            item_data_tip(item, line)
            self._trial_list.addItem(item)
        self._select_ids(ITEMS, got["item_ids"])
        self._select_ids(RULES, got["rule_ids"])
        self._scroll.ensureWidgetVisible(self._trial_list, 0, T.px(12))    # 那几行在最下面：滚到眼前
        self.said.emit(got["said"])


class _Table(QTableWidget):
    """「想要的高度」= 三行的下限（`keep_rows` 定的最小高度），不是 Qt 缺省的 192。

    这一页套在能滚的区里，里面有折行的排（`WrapRow`，高度随宽度变），滚动区就按各件「想要的高度」之和摆——
    四张表各要 192，矮一点的窗口里明明摆得下（各守三行）也滚出一条滚动条、试算那几行落到屏幕外面。
    想要的 = 下限之后，摆得下就不滚，多出来的地方照拉伸比例分。（竖向记成 Ignored 不行：外层按「想要的高度」
    给每一块定下限，Ignored 的算 0，窄的时候表会被压到三行以下、和下面的键叠在一起——离屏截图实见。）"""

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(super().sizeHint().width(), self.minimumHeight())


class _Lines(QListWidget):
    """试算那几行：同上，想要的高度 = 三行的下限。"""

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(super().sizeHint().width(), self.minimumHeight())


def _caption(text: str) -> QLabel:
    """一块的名字（「价目表」「单价」「另加的费用」）。"""
    lab = QLabel(text)
    lab.setProperty("class", "formSectionTitle")
    return lab


__all__ = ["AgreedPricesPanel", "ITEMS", "RULES"]

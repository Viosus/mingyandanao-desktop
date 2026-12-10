"""报价页「价目表」→「流动价格」那一张表（2026-12-04 报价改版）。

用户原话：「需要有一张和我给你的图片相似的表格，专门用来维护流动的价格。所有的『其他』虽然都算作一个价格，但是『其他』需要可以展开，
让用户可以写明其他里面具体包含什么品牌，未来如果有一个品牌价格变动，可以通过单独改动单列出来。」

摆法（列照 `brand_table.COLUMNS`：序号 / 材料类别 / 厂家品牌 / 价格 / 单位 / 生效日期 / 最近改动）：
- 一类一块，类别那一格只在这一类第一行写；「其他」能展开（右键「展开」或双击品牌那一格），成员一行一行摆在它下面、价格写「同其他」；
- **双击「价格」那一格直接改**（回车写库，历史记一笔）；在成员那一行改价 = 把它从「其他」里**单列出来**、带上这个价；
- 右键：改价…（能写以后的生效日期）/ 展开、收起 / 单列出来 / 并回其他 / 设为缺省 / 改名… / 其他里包含… / 上移 / 下移 /
  改这一类… / 删除（品牌或这一类）/ 问 AI；
- 顶上一排：加一类… / 加一个品牌… / 导入调价单…（调价单 2026-12-04 起改投到这张表）；
- 表下面「改动记录」摆选中那一行的历史（数据，新的在前）。

只给有「维护价格」的人（元/吨是成本价；`books.can_edit_prices`）；没有的人进来只说那一句，一个数都不摆。

搜索（2026-12-06，`set_query`，框在 `activity/price_maintenance.py` 页签条右边）：`_rows` 就是 `bt.flat_rows(…, query=…)`
筛过的那一份，与表格行一一对应——筛着的时候双击改价、右键改的都是眼前那一行；搜的是类别名、品牌名、「其他」的成员名（不搜价）。
新加的那一类 / 那个品牌被搜索词筛掉时发 `query_dropped`，外面把搜索框清空。
零业务逻辑：读写都在 `bll/pricing/brand_table.py`（网页版、手机经桥同一份）。只有名字、数据、结果（铁律 12）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QListWidget, QMenu, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout

from bll import errtext
from bll.pricing import books
from bll.pricing import brand_table as bt
from bll.widgets.theme import T
from ui.styles.loader import mark_table, set_btn_role
from ui.widgets.min_rows import keep_rows
from ui.widgets.note_line import NoteLine
from ui.widgets.table_menu import install_row_menu
from ui.widgets.wrap_row import WrapRow

#: 「价格」是第几列
PRICE_COL = bt.COLUMNS.index("价格")
BRAND_COL = bt.COLUMNS.index("厂家品牌")


class BrandTablePanel(QFrame):
    """「流动价格」那一页。`host` 是报价页（借它的 dialog_parent / `_exec_dialogs`）。"""

    said = Signal(str)
    ask_ai = Signal(str)
    #: 表上的价变了（报价页切回「报价」时重算）
    changed = Signal()
    #: 刚加的那一行被搜索词筛掉了：外面把搜索框清空（2026-12-06）
    query_dropped = Signal()

    def __init__(self, host) -> None:
        super().__init__()
        self._host = host
        self._blocks: list = []
        self._rows: list[dict] = []
        self._expanded: set = set()
        self._filling = False
        self._query = ""
        self.setObjectName("brandTablePanel")
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)

        acts = WrapRow()
        self._add_cat_btn = QPushButton(bt.NAMES["add_category"] + "…")
        self._add_cat_btn.setObjectName("brandAddCategory")
        set_btn_role(self._add_cat_btn, "ghost")
        self._add_cat_btn.clicked.connect(self.add_category)
        acts.addWidget(self._add_cat_btn)
        self._add_brand_btn = QPushButton(bt.NAMES["add_brand"] + "…")
        self._add_brand_btn.setObjectName("brandAddBrand")
        set_btn_role(self._add_brand_btn, "ghost")
        self._add_brand_btn.clicked.connect(self.add_brand)
        acts.addWidget(self._add_brand_btn)
        acts.add_stretch()
        self._notice_btn = QPushButton(books.NAMES["notice"])
        self._notice_btn.setObjectName("priceNoticeBtn")
        set_btn_role(self._notice_btn, "primary")
        self._notice_btn.clicked.connect(self.import_notice)
        acts.addWidget(self._notice_btn)
        col.addLayout(acts)

        self._table = QTableWidget(0, len(bt.COLUMNS))
        self._table.setObjectName("brandTable")
        self._table.setHorizontalHeaderLabels(list(bt.COLUMNS))
        self._table.verticalHeader().setVisible(False)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.DoubleClicked | QTableWidget.EditTrigger.EditKeyPressed)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.itemChanged.connect(self._on_item_edited)
        self._table.itemSelectionChanged.connect(self._show_history)
        self._table.cellDoubleClicked.connect(self._on_double_click)
        mark_table(self._table)
        keep_rows(self._table)
        # 公用的右键菜单（复制、全选、问 AI；同每一张表）+ 这张表自己的那几样（`fill_menu`，打在右键点中的那一行上）
        self._row_menu = install_row_menu(self._table, kind="brand", label="流动价格", row_getter=self._row_at,
                                          on_ask=self._ask_text, extra=self._menu_extra)
        self._row_menu.ask_ai.connect(self.ask_ai)
        col.addWidget(self._table, 1)

        self._history_title = NoteLine(bt.NAMES["history"])
        col.addWidget(self._history_title)
        self._history = QListWidget()
        self._history.setObjectName("brandTableHistory")
        self._history.setMaximumHeight(T.px(130))
        keep_rows(self._history)
        col.addWidget(self._history)

    # ================================================================ 读

    def _connect(self):
        from bll.store import db

        try:
            return db.connect()
        except OSError as exc:
            self.said.emit(f"打不开数据库：{errtext.said(exc)}")
            return None

    def refresh(self) -> None:
        """重读一遍（一条库连接）。没有「维护价格」时清空并说那一句。"""
        if not books.can_edit_prices():
            self._blocks, self._rows = [], []
            self._table.setRowCount(0)
            self._history.clear()
            self.said.emit(books.NO_PRICE_EDIT)
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            self._reload(conn)
        finally:
            conn.close()

    def _reload(self, conn, *, select: tuple | None = None) -> None:
        from bll import clock

        self._blocks = bt.table(conn, clock.now().date())
        self._fill(select=select)

    def _fill(self, *, select: tuple | None = None) -> None:
        keep = select or self._current_key()
        self._rows = bt.flat_rows(self._blocks, expanded=self._expanded, query=self._query)
        self._filling = True
        try:
            self._table.setRowCount(len(self._rows))
            for r, row in enumerate(self._rows):
                for c, value in enumerate(row["cells"]):
                    item = QTableWidgetItem(str(value))
                    if not (c == PRICE_COL and row["kind"] in ("brand", "member")):
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    self._table.setItem(r, c, item)
            self._table.resizeColumnsToContents()
        finally:
            self._filling = False
        if keep is not None:
            for r, row in enumerate(self._rows):
                if (row["kind"], row["rule_id"], row["brand"]) == keep:
                    self._table.setCurrentCell(r, BRAND_COL)
                    break
        self._show_history()

    def set_query(self, text: str) -> None:
        """搜索词变了：照它筛（不连库；搜类别名、品牌名、「其他」的成员名）。"""
        text = str(text or "")
        if text == self._query:
            return
        self._query = text
        self._fill()

    def _reveal_new(self, rule_id) -> None:
        """刚加的那一行（类别或品牌）被搜索词筛掉了：请外面清空搜索框（清空会重摆）。"""
        new_row = isinstance(rule_id, int) and not isinstance(rule_id, bool)
        if self._query and new_row and all(int(r["rule_id"]) != rule_id for r in self._rows):
            self.query_dropped.emit()

    def rows(self) -> list[dict]:
        """表上一行一行（给用例与报价页看）。"""
        return list(self._rows)

    def _current(self) -> dict | None:
        r = self._table.currentRow()
        return self._rows[r] if 0 <= r < len(self._rows) else None

    def _current_key(self) -> tuple | None:
        row = self._current()
        return (row["kind"], row["rule_id"], row["brand"]) if row else None

    def env_item(self) -> str:
        """环境快照要的（`bll/agent/env.Snapshot.pricing_item`，2026-12-06「价目表维护」）：选中的是哪一行。
        只给名字与编号、不给价（数要明言AI 自己调工具拿）；只读行缓存，不连库。没选中回空串。"""
        row = self._current()
        if row is None:
            return ""
        blk = self._block(row["cat"])
        cat = blk.name if blk else ""
        kind = row.get("kind")
        if kind == "cat":
            said = f"「{cat}」这一类"
        elif kind == "member":
            _blk, line = self._line(int(row["rule_id"]))
            said = f"「{cat}」里「{line.brand if line else ''}」包含的「{row.get('brand') or ''}」"
        else:
            said = f"「{cat} {row.get('brand') or ''}」（编号 {row['rule_id']}）"
        picked = len({i.row() for i in self._table.selectionModel().selectedRows()})
        return said + (f" 等 {picked} 行" if picked > 1 else "")

    def _block(self, cat: str):
        return next((b for b in self._blocks if b.cat == cat), None)

    def _line(self, rule_id: int):
        for b in self._blocks:
            for bl in b.brands:
                if bl.rule_id == rule_id:
                    return b, bl
        return None, None

    def _show_history(self) -> None:
        self._history.clear()
        row = self._current()
        if row is None or row["kind"] != "brand":
            return
        _blk, line = self._line(int(row["rule_id"]))
        for h in (line.history if line is not None else []):
            self._history.addItem(h)

    # ================================================================ 写

    def _run(self, fn, *, select: tuple | None = None) -> str:
        """连库做一件事 → 重读这张表 → 说那一句；成了发 `changed`。"""
        conn = self._connect()
        if conn is None:
            return ""
        try:
            got = fn(conn)
            ok, said = (got[0] is not None and got[0] is not False), got[1]
            if ok:
                self._reload(conn, select=select)
        finally:
            conn.close()
        if said:
            self.said.emit(said)
        if ok:
            self.changed.emit()
        return said

    def edit_price(self, rule_id: int, text: str, *, valid_from: str = "") -> str:
        _blk, line = self._line(rule_id)
        return self._run(lambda conn: bt.edit_price(conn, rule_id, text, valid_from=valid_from),
                         select=("brand", rule_id, line.brand if line is not None else ""))

    def split_out(self, rule_id: int, member: str, text: str = "") -> str:
        def fn(conn):
            rid, said = bt.split_out(conn, rule_id, member, text)
            return rid, said
        return self._run(fn)

    def _on_item_edited(self, item: QTableWidgetItem) -> None:
        """双击「价格」改完回车：品牌那一行就地改价，成员那一行单列出来带上这个价。"""
        if self._filling or item.column() != PRICE_COL:
            return
        r = item.row()
        if not (0 <= r < len(self._rows)):
            return
        row = self._rows[r]
        text = item.text().strip()
        if row["kind"] == "brand":
            self.edit_price(int(row["rule_id"]), text)
        elif row["kind"] == "member":
            if text == bt.NAMES["same_as_other"]:
                return
            self.split_out(int(row["rule_id"]), row["brand"], text)
        else:
            return
        if not self._filling:
            self._fill()                  # 没成的那一下把格子摆回原样

    def _on_double_click(self, r: int, c: int) -> None:
        """双击「其他」的品牌那一格：展开 / 收起。"""
        if c == BRAND_COL and 0 <= r < len(self._rows) and self._rows[r].get("members"):
            self.toggle(int(self._rows[r]["rule_id"]))

    def toggle(self, rule_id: int) -> None:
        if rule_id in self._expanded:
            self._expanded.discard(rule_id)
        else:
            self._expanded.add(rule_id)
        self._fill()

    # ---------------------------------------------------------------- 小窗

    def _dialog(self, title: str, fields, saver, *, ok_text: str = "确定"):
        from ui.widgets.brand_row_dialog import FieldsDialog

        dlg = FieldsDialog(title, fields, saver, ok_text=ok_text, parent=self._host.dialog_parent())
        self._last_dialog = dlg
        if getattr(self._host, "_exec_dialogs", True):
            dlg.exec()
        return dlg

    def _saver(self, fn):
        """小窗的 saver：连库做 → 成了重读并发 `changed`；回 (成没成, 一句)。"""
        def save(values):
            conn = self._connect()
            if conn is None:
                return False, "打不开数据库。"
            try:
                got = fn(conn, values)
                ok = got[0] is not None and got[0] is not False
                if ok:
                    self._reload(conn)
            finally:
                conn.close()
            self.said.emit(got[1])
            if ok:
                self._reveal_new(got[0])
                self.changed.emit()
            return ok, got[1]
        return save

    def add_category(self):
        from ui.widgets.brand_row_dialog import category_fields

        if not books.can_edit_prices():
            self.said.emit(books.NO_PRICE_EDIT)
            return None
        return self._dialog(bt.NAMES["add_category"], category_fields(), self._saver(
            lambda conn, v: bt.add_category(conn, v.get("kind") or "", v.get("name") or "", glass=v.get("glass") or "",
                                            thickness_min=v.get("thickness_min"),
                                            thickness_max=v.get("thickness_max"))))

    def edit_category(self, cat: str):
        from ui.widgets.brand_row_dialog import category_fields

        blk = self._block(cat)
        if blk is None:
            return None

        def fn(conn, v):
            kw = {"name": v.get("name")}
            if blk.kind == "raw_glass":
                kw.update(glass=v.get("glass"), thickness_min=v.get("thickness_min"),
                          thickness_max=v.get("thickness_max"))
            return bt.edit_category(conn, cat, **kw)
        return self._dialog(f"改「{blk.name}」", category_fields(blk), self._saver(fn))

    def add_brand(self, cat: str = ""):
        from ui.widgets.brand_row_dialog import brand_fields

        if not books.can_edit_prices():
            self.said.emit(books.NO_PRICE_EDIT)
            return None
        cat = cat or ((self._current() or {}).get("cat") or (self._blocks[0].cat if self._blocks else ""))
        blk = self._block(cat)
        if blk is None:
            self.said.emit("流动价格表里还没有一类，先加一类。")
            return None
        return self._dialog(f"{bt.NAMES['add_brand']}（{blk.name}）", brand_fields(), self._saver(
            lambda conn, v: bt.add_brand(conn, cat, v.get("brand") or "", v.get("amount"),
                                         members=v.get("members") or None)))

    def price_dialog(self, rule_id: int):
        from ui.widgets.brand_row_dialog import price_fields

        blk, line = self._line(rule_id)
        if line is None:
            return None
        return self._dialog(f"改价（{blk.name} {line.brand}）", price_fields(line.amount), self._saver(
            lambda conn, v: bt.edit_price(conn, rule_id, v.get("amount"), valid_from=v.get("valid_from") or "")))

    def rename_dialog(self, rule_id: int):
        from ui.widgets.brand_row_dialog import rename_fields

        _blk, line = self._line(rule_id)
        if line is None:
            return None
        return self._dialog(bt.NAMES["rename"], rename_fields(line.brand), self._saver(
            lambda conn, v: bt.rename_brand(conn, rule_id, v.get("name") or "")))

    def members_dialog(self, rule_id: int):
        from ui.widgets.brand_row_dialog import members_fields

        _blk, line = self._line(rule_id)
        if line is None:
            return None
        return self._dialog(bt.NAMES["members"], members_fields(line.members), self._saver(
            lambda conn, v: bt.set_members(conn, rule_id, v.get("members") or [])))

    def _ask_delete(self, what: str) -> bool:
        from ui.widgets.confirm_dialog import ConfirmDialog

        if not getattr(self._host, "_exec_dialogs", True):
            return True
        dlg = ConfirmDialog(self._host.dialog_parent(), "删除", f"删除「{what}」？", confirm_text="删除",
                            danger=True)
        return bool(dlg.exec())

    # ---------------------------------------------------------------- 右键

    def _row_at(self, r: int) -> dict | None:
        return self._rows[r] if 0 <= r < len(self._rows) else None

    def _ask_text(self, rows: list[dict]) -> str:
        row = rows[0] if rows else None
        if row is None:
            return ""
        blk = self._block(row["cat"])
        return f"流动价格表里「{(blk.name if blk else '')} {row.get('brand') or ''}」这一行"

    def _menu_extra(self, menu: QMenu, rows: list[dict]) -> None:
        row = getattr(menu, "anchor_row", None) or (rows[0] if len(rows) == 1 else None)
        if row is not None:
            menu.addSeparator()
            self.fill_menu(menu, row)

    def fill_menu(self, menu: QMenu, row: dict | None) -> bool:
        """右键菜单里这张表自己的那几样（只有名字；做不了的不摆）。没有「维护价格」一样都不摆，回 False。"""
        if row is None or not books.can_edit_prices():
            return False
        n = bt.NAMES
        rid, cat, kind = int(row["rule_id"]), row["cat"], row["kind"]
        blk = self._block(cat)
        if kind == "brand":
            menu.addAction("改价…", lambda: self.price_dialog(rid))
            if row.get("members"):
                menu.addAction("收起" if rid in self._expanded else "展开", lambda: self.toggle(rid))
                menu.addAction(n["members"] + "…", lambda: self.members_dialog(rid))
            elif row.get("brand") != bt.B.OTHER and blk is not None and any(b.brand == bt.B.OTHER for b in blk.brands):
                menu.addAction(n["merge"], lambda: self._run(lambda c: bt.merge_back(c, rid)))
            if row.get("brand") == bt.B.OTHER and not row.get("members"):
                menu.addAction(n["members"] + "…", lambda: self.members_dialog(rid))
            menu.addAction(n["default"], lambda: self._run(lambda c: bt.set_default(c, cat, row["brand"])))
            menu.addAction(n["rename"] + "…", lambda: self.rename_dialog(rid))
            menu.addAction(n["up"], lambda: self._run(lambda c: bt.move(c, rid, -1), select=("brand", rid, row["brand"])))
            menu.addAction(n["down"], lambda: self._run(lambda c: bt.move(c, rid, 1), select=("brand", rid, row["brand"])))
            menu.addSeparator()
            menu.addAction(n["delete"], lambda: self._ask_delete(row["brand"])
                           and self._run(lambda c: bt.delete_brand(c, rid)))
        elif kind == "member":
            menu.addAction(n["split"], lambda: self.split_out(rid, row["brand"]))
        if blk is not None:
            menu.addSeparator()
            menu.addAction(n["add_brand"] + "…", lambda: self.add_brand(cat))
            menu.addAction("改这一类…", lambda: self.edit_category(cat))
            if kind == "cat" or (kind == "brand" and row is self._first_of(cat)):
                menu.addAction("上移这一类", lambda: self._run(lambda c: bt.move(c, blk.rule_id, -1)))
                menu.addAction("下移这一类", lambda: self._run(lambda c: bt.move(c, blk.rule_id, 1)))
            menu.addAction("删除这一类", lambda: self._ask_delete(blk.name)
                           and self._run(lambda c: bt.delete_category(c, cat)))
        return True

    def _first_of(self, cat: str) -> dict | None:
        return next((r for r in self._rows if r["cat"] == cat), None)

    # ================================================================ 调价单

    def _notice_planner(self, path: str, text: str, supplier: str, valid_from: str):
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
        """「导入调价单…」：弹窗读、人勾、点「改价」才写（改的是这张表）。"""
        if not books.can_edit_prices():
            self.said.emit(books.NO_PRICE_EDIT)
            return
        from ui.widgets.price_notice_dialog import PriceNoticeDialog

        conn = self._connect()
        if conn is None:
            return
        try:
            sups = books.cost_suppliers(conn)
        finally:
            conn.close()
        dlg = PriceNoticeDialog(self._notice_planner, sups, self._host.dialog_parent())
        self._last_notice_dialog = dlg
        if not getattr(self._host, "_exec_dialogs", True):
            return
        if dlg.exec():
            self.apply_notice(dlg.picked())

    def apply_notice(self, planned) -> None:
        conn = self._connect()
        if conn is None:
            return
        try:
            n, said = books.apply_notice(conn, list(planned or []), note="调价单")
            self._reload(conn)
        finally:
            conn.close()
        self.said.emit(said)
        if n:
            self.changed.emit()


__all__ = ["BrandTablePanel"]

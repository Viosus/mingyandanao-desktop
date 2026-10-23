"""报价页「报价文件」那一段：存下来的报价文件一张表（2026-10-22 报价页收成两块）。

用户 2026-10-22：「用户用起来只有两个板块，一个是把图纸和规格放进去然后直出价格和价格明细，一个是报价文件管理界面。」
- 一张表：名称、客户、合计、第几版、已确认、状态、更新时间（`bll/quote/store.list_docs` 一条查询带全）。
- 上面一格「搜索」：按名称 / 客户在这一页里筛，不再连库。
- 双击 / 回车 / 右键「打开」：交给报价页切回「报价」那一段打开它（`open_requested`）。
- 右键还有「转成订单」（闸门在 `bll/quote/service.to_order`：没全确认、有算不出的行、低于底价都转不了）与「从列表中删除」
  （确认窗是表格右键那一套，删用 `service.delete`，更改记录记一笔）。
- 表没建（`QuoteStoreUnavailable`）时表上方只写那一句原因；读成了而没有就空着（铁律 12：不写引导）。

零算价逻辑：算、存、删、转订单全在 `bll/quote/service.py`；这里只摆、只把人点的交过去。
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QTableWidget, QTableWidgetItem, QVBoxLayout

from bll import errtext
from bll.quote import store
from bll.quote.store import QuoteStoreUnavailable
from bll.quote_core.num import text as num_text
from ui.styles.loader import mark_panel
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.details_table import DetailsTable
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import bare_placeholder

#: 表头（名字，铁律 12）
COLUMNS = ("名称", "客户", "合计", "版本", "已确认", "状态", "更新时间")


class QuoteFiles(QFrame):
    """「报价文件」那一段。`host` 是报价页（借它的 dialog_parent / 当前角色）。"""

    #: 要打开这一份（报价页切回「报价」那一段、交给工作台）
    open_requested = Signal(int)
    #: 一句结果（报价页写到页面底下那一行）
    said = Signal(str)
    #: 删过、转过订单——阶段角标要重算
    changed = Signal()
    #: 右键「问 AI」那一句
    ask_ai = Signal(str)

    def __init__(self, host) -> None:
        super().__init__()
        self._host = host
        self._rows: list[dict] = []
        self._shown: list[dict] = []
        mark_panel(self)
        self.setObjectName("quoteFiles")
        col = QVBoxLayout(self)
        col.setContentsMargins(14, 10, 14, 12)
        col.setSpacing(8)

        top = QHBoxLayout()
        self._search = QLineEdit()
        self._search.setObjectName("quoteFilesSearch")
        bare_placeholder(self._search, "搜索")
        self._search.textChanged.connect(self._fill)
        top.addWidget(self._search, 1)
        col.addLayout(top)

        self._note = QLabel("")
        self._note.setObjectName("quoteFilesNote")
        self._note.setWordWrap(True)
        self._note.hide()
        col.addWidget(self._note)

        self._table = DetailsTable(0, len(COLUMNS))
        self._table.setObjectName("quoteFilesTable")
        self._table.setHorizontalHeaderLabels(COLUMNS)
        self._table.set_key_columns(0, 1)
        self._table.set_number_columns(2)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._table.itemActivated.connect(self._on_activated)
        self._table.itemDoubleClicked.connect(self._on_activated)
        menu = install_row_menu(
            self._table, kind="quote_doc", label="报价文件", row_getter=self._row_of,
            on_open=self._open_row, on_delete=self._delete_rows, extra=self._menu_extra,
            on_result=self.said.emit)
        menu.ask_ai.connect(self.ask_ai)
        mark_anchor(self._table, "files")          # 新手引导的锚（config/prompt_tour.md `page:pricing`）
        col.addWidget(self._table, 1)

    # ================================================================ 对外

    def reload(self, conn) -> None:
        """重读（一条查询）。表没建时说那一句原因、表空着。"""
        try:
            self._rows = store.list_docs(conn)
            self._note.setText("")
        except QuoteStoreUnavailable as exc:
            self._rows = []
            self._note.setText(errtext.said(exc))
        self._note.setVisible(bool(self._note.text()))
        self._fill()

    def clear(self) -> None:
        """没看价权限：一行都不摆。"""
        self._rows = []
        self._note.setText("")
        self._note.hide()
        self._fill()

    # ================================================================ 摆

    def _fill(self) -> None:
        want = self._search.text().strip().lower()
        rows = [r for r in self._rows
                if not want or want in str(r.get("title") or "").lower() or want in str(r.get("customer") or "").lower()]
        self._shown = rows
        self._table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            amount = r.get("total_amount")
            if amount is not None:
                total = num_text(_dec(amount), 2, group=True)
            else:
                total = "算不出" if r.get("version") else ""
            cells = (
                str(r.get("title") or "报价单"),
                str(r.get("customer") or ""),
                total,
                f"第 {r['version']} 版" if r.get("version") else "",
                f"{r.get('confirmed') or 0}/{r.get('items') or 0}",
                store.STATUS_ZH.get(str(r.get("status") or ""), "草稿"),
                str(r.get("updated_at") or ""),
            )
            for c, value in enumerate(cells):
                self._table.setItem(i, c, QTableWidgetItem(value))
        self._table.fit_columns()

    def _row_of(self, row: int) -> dict | None:
        return self._shown[row] if 0 <= row < len(self._shown) else None

    # ================================================================ 人点的

    def _on_activated(self, item: QTableWidgetItem) -> None:
        r = self._row_of(item.row())
        if r is not None:
            self._open_row(r)

    def _open_row(self, r) -> str:
        try:
            doc_id = int((r or {}).get("id"))
        except (TypeError, ValueError):
            return ""
        self.open_requested.emit(doc_id)
        return ""

    def _connect(self):
        from bll.store import db

        try:
            return db.connect()
        except OSError as exc:
            self.said.emit(f"打不开数据库：{errtext.said(exc)}")
            return None

    def _delete_rows(self, rows: list[dict]) -> str:
        from bll.quote import service

        conn = self._connect()
        if conn is None:
            return ""
        said = ""
        try:
            for r in rows:
                try:
                    doc = store.get_doc(conn, int(r["id"]))
                except QuoteStoreUnavailable as exc:
                    said = errtext.said(exc)
                    break
                if doc is None:
                    said = "这份报价文件已经不在了。"
                    continue
                said = service.delete(conn, doc)
            if len(rows) > 1 and said.startswith("已删除"):
                said = f"已删除 {len(rows)} 份报价文件。"
            self.reload(conn)
        finally:
            conn.close()
        self.changed.emit()
        return said

    def _menu_extra(self, menu, rows: list[dict]) -> None:
        act = menu.addAction("转成订单", lambda: self._to_order(rows[0]))
        act.setEnabled(len(rows) == 1)

    def _to_order(self, r: dict) -> None:
        from bll.quote import service

        conn = self._connect()
        if conn is None:
            return
        try:
            try:
                doc = store.get_doc(conn, int(r["id"]))
            except QuoteStoreUnavailable as exc:
                self.said.emit(errtext.said(exc))
                return
            if doc is None:
                self.said.emit("这份报价文件已经不在了。")
                return
            role = service.current_role()
            oid, said = service.to_order(conn, doc, service.compute(conn, doc), role=role)
            if oid is not None:
                self.reload(conn)
        finally:
            conn.close()
        self.said.emit(said)
        if oid is not None:
            self.changed.emit()


def _dec(value):
    from bll.quote_core.num import D

    return D(value)

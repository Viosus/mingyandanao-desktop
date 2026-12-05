"""报价页「价目表」那一段（2026-12-04 报价改版：用户「把价目表从设置里转移到报价功能里面去维护」）。

四个页签（名字在 `bll/widgets/quote_text.PRICE_TABS`，网页版同一份；`focus=prices&tab=…`）：
- **流动价格**（`activity/brand_table_panel.py`）：材料类别 × 厂家品牌 → 价，「其他」能展开、单列出来；导入调价单；
- **加工费**（`PriceBooksPanel(part="fees")`）：成本模型那本里剩下的格子（钢化、中空、磨边、打孔……），双击金额改、加一格；
- **基价与加价规则**（`PriceBooksPanel(part="books")`）：照旧那一块，只是不在设置页了；
- **本厂参数**（`ui/widgets/cost_params_dialog.CostParamsForm`）：取材率、破损率、缺省利润系数、三道阀门、舍入口径、起算面积……

流动价格、加工费、本厂参数是内部成本价，只给有「维护价格」的人（`books.can_edit_prices`）；没有的人那三个页签不摆，
「基价与加价规则」照旧要看价权限。这一段里改了任何价或参数就发 `changed`（报价页切回「报价」时按新的重算）。
零业务逻辑；只有名字、数据、结果（铁律 12）。
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QStackedWidget, QVBoxLayout, QWidget

from bll import errtext
from bll.pricing import books
from bll.widgets import quote_text as qt
from ui.widgets.segmented_tabs import SegmentedTabs

#: 只给有「维护价格」的人的那几个页签
EDITOR_TABS = frozenset({"brands", "fees", "params"})


class PriceMaintenance(QFrame):
    said = Signal(str)
    ask_ai = Signal(str)
    #: 这一段里的价或参数变了
    changed = Signal()

    def __init__(self, host) -> None:
        super().__init__()
        self._host = host
        self.setObjectName("priceMaintenance")
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        self._tabs = SegmentedTabs(list(qt.PRICE_TABS))
        self._tabs.setObjectName("priceTabs")
        self._tabs.picked.connect(self.show_tab)
        col.addWidget(self._tabs)
        self._stack = QStackedWidget()
        self._pages: dict[str, QWidget] = {
            "brands": self._build_brands(), "fees": self._build_fees(), "books": self._build_books(),
            "params": self._build_params(),
        }
        for page in self._pages.values():
            self._stack.addWidget(page)
        col.addWidget(self._stack, 1)
        self._current = ""
        self.apply_rights()

    # ================================================================ 搭

    def _build_brands(self) -> QWidget:
        from activity.brand_table_panel import BrandTablePanel

        self.brands = BrandTablePanel(self._host)
        self.brands.said.connect(self.said)
        self.brands.ask_ai.connect(self.ask_ai)
        self.brands.changed.connect(self.changed)
        return self.brands

    def _build_fees(self) -> QWidget:
        from activity.price_books_panel import PriceBooksPanel

        self.fees = PriceBooksPanel(self._host, part="fees")
        self.fees.said.connect(self.said)
        self.fees.ask_ai.connect(self.ask_ai)
        self.fees.priced.connect(self.changed)
        return self.fees

    def _build_books(self) -> QWidget:
        from activity.price_books_panel import PriceBooksPanel

        self.books = PriceBooksPanel(self._host, part="books")
        self.books.said.connect(self.said)
        self.books.ask_ai.connect(self.ask_ai)
        self.books.priced.connect(self.changed)
        return self.books

    def _build_params(self) -> QWidget:
        from ui.widgets.cost_params_dialog import CostParamsForm

        self.params = CostParamsForm(self.save_params)
        return self.params

    # ================================================================ 对外

    def apply_rights(self) -> None:
        """有没有「维护价格」决定摆哪几个页签（建页一次、换身份再一次）。"""
        editor = books.can_edit_prices()
        for key in EDITOR_TABS:
            self._tabs.buttons[key].setVisible(editor)
        want = self._current or ("brands" if editor else "books")
        if want in EDITOR_TABS and not editor:
            want = "books"
        self._show(want, read=False)

    def current_tab(self) -> str:
        return self._current

    def show_tab(self, key: str, *, read: bool = True) -> None:
        """切到一个页签并读它（`read=False` 只切不读；老的 `items` / `rules` / `cost` 照 `PRICE_TAB_ALIASES` 认）。"""
        key = qt.PRICE_TAB_ALIASES.get(str(key or ""), str(key or ""))
        if key not in self._pages:
            key = "brands"
        if key in EDITOR_TABS and not books.can_edit_prices():
            key = "books"
        self._show(key, read=read)

    def _show(self, key: str, *, read: bool) -> None:
        self._current = key
        self._stack.setCurrentWidget(self._pages[key])
        self._tabs.set_current(key)
        if read:
            self.refresh()

    def refresh(self) -> None:
        """只读眼前这一个页签。"""
        key = self._current
        if key == "brands":
            self.brands.refresh()
        elif key == "fees":
            self.fees.refresh()
        elif key == "books":
            self.books.refresh()
        elif key == "params":
            self.read_params()

    # ================================================================ 本厂参数

    def _connect(self):
        from bll.store import db

        try:
            return db.connect()
        except OSError as exc:
            self.said.emit(f"打不开数据库：{errtext.said(exc)}")
            return None

    def read_params(self) -> None:
        from bll.pricing import company_params

        if not books.can_edit_prices():
            self.said.emit(books.NO_PRICE_EDIT)
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            self.params.set_values(company_params.form_values(conn), company_params.history_lines(conn))
        finally:
            conn.close()

    def save_params(self, values: dict) -> tuple[bool, str]:
        from bll.pricing import company_params

        conn = self._connect()
        if conn is None:
            return False, company_params.NO_DB
        try:
            ok, said = company_params.save(conn, values)
            if ok:
                self.params.set_values(company_params.form_values(conn), company_params.history_lines(conn))
        finally:
            conn.close()
        self.said.emit(said)
        if ok:
            self.changed.emit()
        return ok, said


__all__ = ["PriceMaintenance"]

"""报价页「价目表」那一段（2026-12-04 报价改版：用户「把价目表从设置里转移到报价功能里面去维护」）。

四个页签（名字在 `bll/widgets/quote_text.PRICE_TABS`，网页版同一份；`focus=prices&tab=…`）：
- **流动价格**（`activity/brand_table_panel.py`）：材料类别 × 厂家品牌 → 价，「其他」能展开、单列出来；导入调价单；
- **加工费**（`activity/price_books_panel.PriceBooksPanel`）：成本模型那本里剩下的格子（钢化、中空、磨边、打孔……），双击金额改、加一格；
- **约定价**（`activity/agreed_prices_panel.AgreedPricesPanel`，2026-12-06 起；原「基价与加价规则」，页签 key 仍是 `books`）：
  每一本价目表给谁用、现在在不在用，这一本的「单价」与「另加的费用」，试算；
- **本厂参数**（`ui/widgets/cost_params_dialog.CostParamsForm`）：取材率、破损率、缺省利润系数、三道阀门、舍入口径、起算面积……

流动价格、加工费、本厂参数是内部成本价，只给有「维护价格」的人（`books.can_edit_prices`）；没有的人那三个页签不摆，
「约定价」照旧要看价权限。这一段里改了任何价或参数就发 `changed`（报价页切回「报价」时按新的重算）。

搜索（2026-12-06 用户：「现在条目太多，需要有搜索条目的功能」）：页签条右边一个搜索框，筛**眼前这一页**（流动价格 / 加工费 /
约定价各自的 `set_query`，判据在 bll：`brand_table.flat_rows(query=)`、`books.COST_FIND_COLS`、`agreed.page`）；
换页签把框清空、离开的那一页摆回全部；「本厂参数」那一页没有条目可搜，框藏起来；某一页新加的那一行被搜索词筛掉时
（`query_dropped`）把框清空。页签条与搜索框是一排 `WrapRow`：放不下时搜索框折到下一行，不把报价页顶过工作区下限 600。

零业务逻辑；只有名字、数据、结果（铁律 12）。
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QLineEdit, QStackedWidget, QVBoxLayout, QWidget

from bll import errtext
from bll.pricing import books
from bll.widgets import quote_text as qt
from bll.widgets.theme import T
from ui.widgets.segmented_tabs import SegmentedTabs
from ui.widgets.tips import bare_placeholder
from ui.widgets.wrap_row import WrapRow

#: 只给有「维护价格」的人的那几个页签
EDITOR_TABS = frozenset({"brands", "fees", "params"})
#: 能搜条目的那几个页签（「本厂参数」是一张表单，没有条目）
SEARCH_TABS = ("brands", "fees", "books")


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
        top = WrapRow()
        top.addWidget(self._tabs)
        top.add_stretch()
        #: 一个搜索框，筛眼前这一页
        self._search = QLineEdit()
        self._search.setObjectName("priceSearch")
        bare_placeholder(self._search, qt.NAMES["search"])
        self._search.setAccessibleName(qt.NAMES["search"])
        self._search.setClearButtonEnabled(True)
        self._search.setMinimumWidth(T.px(140))
        self._search.setMaximumWidth(T.px(260))
        self._search.textChanged.connect(self._on_query)
        top.addWidget(self._search)
        col.addLayout(top)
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
        self.brands.query_dropped.connect(self._clear_search)
        return self.brands

    def _build_fees(self) -> QWidget:
        from activity.price_books_panel import PriceBooksPanel

        self.fees = PriceBooksPanel(self._host)
        self.fees.said.connect(self.said)
        self.fees.ask_ai.connect(self.ask_ai)
        self.fees.priced.connect(self.changed)
        self.fees.query_dropped.connect(self._clear_search)
        return self.fees

    def _build_books(self) -> QWidget:
        from activity.agreed_prices_panel import AgreedPricesPanel

        self.books = AgreedPricesPanel(self._host)
        self.books.said.connect(self.said)
        self.books.ask_ai.connect(self.ask_ai)
        self.books.priced.connect(self.changed)
        self.books.query_dropped.connect(self._clear_search)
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
        """切到一个页签并读它（`read=False` 只切不读；老的 `items` / `rules` / `cost` 照 `PRICE_TAB_ALIASES` 认：
        `items` / `rules` 落到「约定价」并把「单价」/「另加的费用」那张表滚到眼前）。"""
        raw = str(key or "")
        key = qt.PRICE_TAB_ALIASES.get(raw, raw)
        if key not in self._pages:
            key = "brands"
        if key in EDITOR_TABS and not books.can_edit_prices():
            key = "books"
        self._show(key, read=read)
        if key == "books" and raw in ("items", "rules"):
            self.books.show_part(raw)

    def _show(self, key: str, *, read: bool) -> None:
        if self._current and key != self._current:
            self._clear_search()           # 换页签：离开的那一页摆回全部，框清空
        self._current = key
        self._stack.setCurrentWidget(self._pages[key])
        self._tabs.set_current(key)
        self._search.setVisible(key in SEARCH_TABS)
        if read:
            self.refresh()

    # ================================================================ 搜索

    def _searched(self):
        """眼前这一页（能搜的那三页之一；「本厂参数」是 None）。"""
        return {"brands": self.brands, "fees": self.fees, "books": self.books}.get(self._current)

    def _on_query(self, text: str) -> None:
        page = self._searched()
        if page is not None:
            page.set_query(text)

    def _clear_search(self) -> None:
        """清空搜索框（换页签、新加的那一行被筛掉时），眼前那一页跟着摆回全部。"""
        if self._search.text():
            self._search.clear()

    def env_focus(self) -> dict:
        """环境快照要的（`bll/agent/env.Snapshot`，2026-12-06「价目表维护」）：人看着价目表的哪个页签、选中的是哪一行。
        只读界面上已经有的，不连库；只有名字与编号，没有价。"""
        out = {"pricing_tab": dict(qt.PRICE_TABS).get(self._current, "")}
        page = self._searched()
        item = page.env_item() if page is not None else ""
        if item:
            out["pricing_item"] = item
        return out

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

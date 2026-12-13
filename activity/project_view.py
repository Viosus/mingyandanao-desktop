"""资源页里的「项目文件夹」（2026-12-13，`bll/projects`；代码地图 docs/claude/平台/36-项目文件夹.md）。

两样控件，都由资源页（`activity/orders_activity.py`）摆：
- `ProjectStrip`：订单文件夹摆成「详细信息」（一行一条）时表格上面那一排，一个项目一颗键（项目名；悬停是需方、合同号、几批）。
  卡片视图里项目是网格里的一张卡片（蓝边、后面叠虚影，悬停横向展开成时间线：`ui/widgets/project_timeline.py`，2026-12-13），
  这一排藏着；没有项目也藏着（摆不摆由资源页 `_sync_project_strip` 定）。挂进项目的批次文件夹在检索栏空着时不在列表里列
  （资源页 `_fill_orders`），进项目看。
- `ProjectView`：进一个项目之后那一层（资源页 `_views` 的第三页），五个页签：
  批次（一批一行，选中一批下面列逐行，双击进那个批次文件夹）/ 待定（一条一行）/ 对账结算（按发货月，导出三张表）/
  价格（台账各版、台账里没有的规格）/ 合同（合同额、累计、超额与保函、各规格累计对暂估）。

口径：
- 数全由 `bll/projects` 算，这里只摆（铁律 1/2）；缺的写「未提供」（铁律 3）；
- 钱照 `bll/ai/tools.price_allowed`：看不到价的人金额、单价、版次那几列整列藏起来，对账结算与合同两页不摆钱；
- 读一个项目在后台（`upload_tasks.run_task`，只读、关窗不问）；导出三张表当场写（几毫秒），落 `exports/`、不登记进库
  （上面全是单价），写完用电脑上的程序打开；
- 界面上的字只有名字、数据、结果（铁律 12）。
"""

from __future__ import annotations

from decimal import Decimal

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QSplitter, QTableWidgetItem, QTabWidget,
                               QVBoxLayout, QWidget)

from bll import errtext
from bll.numfmt import fmt_num
from ui.widgets import tips
from ui.widgets.details_table import DetailsTable
from ui.widgets.min_rows import keep_rows
from ui.widgets.note_line import NoteLine
from ui.widgets.wrap_row import WrapRow

MISSING = "未提供"

_BATCH_COLS = ["批次", "下单日期", "计划到货", "类别", "收不收", "行数", "面积（㎡）", "版次", "金额", "待定"]
_BATCH_MONEY = (7, 8)
_LINE_COLS = ["玻璃编号", "配置", "片数", "面积（㎡）", "规格", "单价", "版次", "金额", "缺什么"]
_LINE_MONEY = (5, 6, 7)
_PENDING_COLS = ["批次", "事项"]
_MONTH_COLS = ["月份", "行数", "面积（㎡）", "金额"]
_MONTH_MONEY = (3,)
_VERSION_COLS = ["版次", "确认日期", "生效日期", "原片价（元/重箱）", "单独定价"]
_NEW_SPEC_COLS = ["规格", "原样写法", "行数", "片数", "面积（㎡）", "批次"]
_CONTRACT_COLS = ["项", "数"]
_SPEC_COLS = ["规格", "累计面积（㎡）", "片数", "暂估量", "占暂估"]
TAB_TITLES = ("批次", "待定", "对账结算", "价格", "合同")


def _n(value, dec: int = 2) -> str:
    return fmt_num(value, dec) or MISSING


def _money(value) -> str:
    from bll.projects.pricing import money

    return MISSING if value is None else fmt_num(money(value), 2)


def _see_money() -> bool:
    from bll.ai.tools import price_allowed

    try:
        return not price_allowed()
    except Exception:  # noqa: BLE001 - 判不出按看不到
        return False


def _table(cols: list[str], *, numbers=()) -> DetailsTable:
    t = DetailsTable(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(DetailsTable.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(DetailsTable.SelectionBehavior.SelectRows)
    if numbers:
        t.set_number_columns(*numbers)
    keep_rows(t)
    return t


def _row_of(table: DetailsTable, cols: list[str]):
    """右键菜单取第 n 行：{列名: 那一格的字}（藏着的列不交——看不到价的人那几格不进「问 AI」）。"""
    def get(n: int):
        if not 0 <= n < table.rowCount():
            return None
        out = {}
        for c, name in enumerate(cols):
            if table.isColumnHidden(c):
                continue
            it = table.item(n, c)
            out[name] = it.text() if it is not None else ""
        return out
    return get


def _fill(table: DetailsTable, rows: list[list], *, hidden=()) -> None:
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            text = str(value)
            item = QTableWidgetItem(text)
            if len(text) > 24:
                tips.item_data_tip(item, text)
            table.setItem(r, c, item)
    for c in range(table.columnCount()):
        table.setColumnHidden(c, c in hidden)
    table.fit_columns()


# ---------------------------------------------------------------- 列表那一层的一排


class ProjectStrip(QWidget):
    """「详细信息」里表格上面那一排：一个项目一颗键。"""

    open_requested = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("projectStrip")
        self._row = WrapRow(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._title = QLabel("项目文件夹")
        self._title.setObjectName("projectStripTitle")
        self._buttons: list[QPushButton] = []
        self.setVisible(False)

    def set_projects(self, rows: list[dict]) -> None:
        """rows：每个项目 {key, name, customer, contract_no, batches}；空 = 整排藏起来。"""
        while self._row.count():
            item = self._row.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None and w is not self._title:
                w.deleteLater()
        self._buttons = []
        self._row.addWidget(self._title)
        for r in rows:
            b = QPushButton(str(r.get("name") or r.get("key") or MISSING))
            b.setObjectName("projectChip")
            b.setProperty("btnRole", "outline")
            tips.data_tip(b, f"需方 {r.get('customer') or MISSING}；合同号 {r.get('contract_no') or MISSING}；"
                             f"{int(r.get('batches') or 0)} 批")
            b.clicked.connect(lambda _=False, k=str(r.get("key") or ""): self.open_requested.emit(k))
            self._row.addWidget(b)
            self._buttons.append(b)


# ---------------------------------------------------------------- 进项目那一层


class ProjectView(QWidget):
    """一个项目的五个页签。数据由资源页在后台读好交进来（`set_view`），这里只摆。"""

    open_batch = Signal(int)
    #: 表格右键「问 AI」（资源页转给壳层）
    ask_ai = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("projectView")
        self._view = None
        self._months: list[str] = []
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        self._name = QLabel(MISSING)
        self._name.setObjectName("projectName")
        self._info = NoteLine()
        self._said = QLabel("")
        self._said.setObjectName("projectSaid")
        self._said.setWordWrap(True)
        col.addWidget(self._name)
        col.addWidget(self._info)
        self._tabs = QTabWidget()
        self._tabs.setObjectName("projectTabs")
        col.addWidget(self._tabs, 1)
        col.addWidget(self._said)

        # 批次
        self._batches = _table(_BATCH_COLS, numbers=(5, 6, 8, 9))
        self._lines = _table(_LINE_COLS, numbers=(2, 3, 5, 7))
        self._batches.itemSelectionChanged.connect(self._on_batch_selected)
        self._batches.cellDoubleClicked.connect(self._on_batch_open)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self._batches)
        split.addWidget(self._lines)
        self._tabs.addTab(split, TAB_TITLES[0])

        # 待定
        self._pending = _table(_PENDING_COLS)
        self._pending.cellDoubleClicked.connect(self._on_pending_open)
        self._tabs.addTab(self._pending, TAB_TITLES[1])

        # 对账结算
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        self._month_table = _table(_MONTH_COLS, numbers=(1, 2, 3))
        lay.addWidget(self._month_table, 1)
        keys = WrapRow()
        self._statement_btn = QPushButton("导出对账单")
        self._supply_btn = QPushButton("导出供货明细")
        self._settle_btn = QPushButton("导出结算审定单")
        for b in (self._statement_btn, self._supply_btn, self._settle_btn):
            b.setProperty("btnRole", "outline")
            keys.addWidget(b)
        self._statement_btn.clicked.connect(self._export_statement)
        self._supply_btn.clicked.connect(self._export_supply)
        self._settle_btn.clicked.connect(self._export_settlement)
        holder = QWidget()
        holder.setLayout(keys)
        lay.addWidget(holder)
        self._tabs.addTab(page, TAB_TITLES[2])

        # 价格
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        self._versions = _table(_VERSION_COLS)
        self._new_specs = _table(_NEW_SPEC_COLS, numbers=(2, 3, 4))
        lay.addWidget(self._versions, 1)
        lay.addWidget(QLabel("台账里没有的规格"))
        lay.addWidget(self._new_specs, 1)
        self._tabs.addTab(page, TAB_TITLES[3])

        # 合同
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        self._contract = _table(_CONTRACT_COLS)
        self._specs = _table(_SPEC_COLS, numbers=(1, 2, 3, 4))
        lay.addWidget(self._contract, 1)
        lay.addWidget(self._specs, 1)
        self._tabs.addTab(page, TAB_TITLES[4])
        self._install_menus()

    def _install_menus(self) -> None:
        """每张表都有右键（复制、问 AI；批次与待定那两张多一项「打开这一批的文件夹」）。"""
        from ui.widgets.table_menu import install_row_menu

        for table, cols, label, opener in (
                (self._batches, _BATCH_COLS, "批次", self._open_batch_row),
                (self._lines, _LINE_COLS, "这一批的行", None),
                (self._pending, _PENDING_COLS, "待定事项", self._open_pending_row),
                (self._month_table, _MONTH_COLS, "按月对账", None),
                (self._versions, _VERSION_COLS, "调价版次", None),
                (self._new_specs, _NEW_SPEC_COLS, "新规格", None),
                (self._contract, _CONTRACT_COLS, "合同", None),
                (self._specs, _SPEC_COLS, "规格累计", None)):
            kw = {"on_open": opener, "open_label": "打开这一批的文件夹"} if opener else {}
            menu = install_row_menu(table, kind="project", label=label, row_getter=_row_of(table, cols),
                                    on_result=self._said.setText, **kw)
            menu.ask_ai.connect(self.ask_ai)

    # ---- 资源页交进来的

    def show_loading(self, name: str) -> None:
        self._view = None
        self._name.setText(name or MISSING)
        self._info.setText("")
        self._said.setText("正在读这个项目。")

    def show_failure(self, said: str) -> None:
        self._said.setText(said)

    def set_view(self, view) -> None:
        """摆一个算好的项目（`bll.projects.ledger.ProjectView`）。"""
        self._view = view
        money = _see_money()
        p = view.project
        self._name.setText(p.name)
        bits = [f"需方 {p.customer or MISSING}", f"合同号 {p.contract_no or MISSING}", f"{len(view.batches)} 批"]
        if view.hidden:
            bits.append(f"另有 {view.hidden} 批看不到")
        if view.ledger is None:
            bits.append(f"联动调价台账：{view.ledger_why}")
        self._info.setText("；".join(bits))
        self._said.setText("")
        self._fill_batches(money)
        self._fill_pending()
        self._fill_months(money)
        self._fill_prices(money)
        self._fill_contract(money)
        self._lines.setRowCount(0)

    # ---- 五页

    def _fill_batches(self, money: bool) -> None:
        rows = []
        for bp in self._view.batches:
            b = bp.batch
            charge = {"待定": "待定", "不收": "不收"}.get(bp.charge, "收")
            amount = (_money(bp.amount) if bp.amount is not None else
                      ("待定" if bp.charge == "待定" else f"算不全（{_money(bp.partial_amount)}）"))
            rows.append([b.label, b.order_date.isoformat() if b.order_date else MISSING,
                         b.arrival_date.isoformat() if b.arrival_date else MISSING, bp.category, charge,
                         len(bp.counted_lines()), _n(bp.area),
                         "、".join(sorted({ln.version for ln in bp.counted_lines() if ln.version})) or MISSING,
                         amount, len(bp.pending) + len(bp.problems)])
        _fill(self._batches, rows, hidden=() if money else _BATCH_MONEY)

    def _on_batch_selected(self) -> None:
        if self._view is None:
            return
        r = self._batches.currentRow()
        if not 0 <= r < len(self._view.batches):
            self._lines.setRowCount(0)
            return
        money = _see_money()
        rows = []
        for ln in self._view.batches[r].lines:
            rows.append([ln.glass_no or str(ln.seq), ln.config.replace("\n", " "),
                         MISSING if ln.pieces is None else ln.pieces, _n(ln.area),
                         ln.spec or ("可能是 " + "、".join(ln.candidates) if ln.candidates else MISSING),
                         _n(ln.unit_price), ln.version or MISSING,
                         "不算" if ln.skipped else _money(ln.total), "、".join(ln.pending)])
        _fill(self._lines, rows, hidden=() if money else _LINE_MONEY)

    def _on_batch_open(self, row: int, _col: int) -> None:
        if self._view is not None and 0 <= row < len(self._view.batches):
            self.open_batch.emit(int(self._view.batches[row].batch.order_id))

    def _open_batch_row(self, _target) -> str:
        self._on_batch_open(self._batches.currentRow(), 0)
        return ""

    def _open_pending_row(self, _target) -> str:
        self._on_pending_open(self._pending.currentRow(), 0)
        return ""

    def _fill_pending(self) -> None:
        self._pending_ids = []
        rows = []
        for oid, label, text in self._view.pending():
            rows.append([label, text])
            self._pending_ids.append(int(oid))
        _fill(self._pending, rows)

    def _on_pending_open(self, row: int, _col: int) -> None:
        ids = getattr(self, "_pending_ids", [])
        if 0 <= row < len(ids) and ids[row]:
            self.open_batch.emit(ids[row])

    def _fill_months(self, money: bool) -> None:
        from bll.projects import ledger as lg

        self._months = lg.months(self._view)
        rows = []
        for m in self._months:
            st = lg.statement(self._view, m)
            rows.append([m, len(st.rows), _n(st.area), _money(st.amount)])
        waiting = lg.undelivered(self._view)
        if waiting:
            rows.append(["没记发货", sum(n for _b, n in waiting), "", ""])
        _fill(self._month_table, rows, hidden=() if money else _MONTH_MONEY)
        for b in (self._statement_btn, self._supply_btn, self._settle_btn):
            b.setEnabled(money and bool(self._months))

    def _fill_prices(self, money: bool) -> None:
        rows = []
        led = self._view.ledger
        if led is not None and money:
            for v in led.versions:
                rows.append([f"第{v.no}版", v.confirmed.isoformat(), v.effective.isoformat(),
                             _n(v.b_per_crate), "、".join(it.spec for it in v.items) or ""])
        _fill(self._versions, rows)
        news = []
        for ns in self._view.new_specs():
            news.append([ns.said, ns.config.replace("\n", " "), ns.lines, ns.pieces, _n(ns.area), "、".join(ns.batches)])
        _fill(self._new_specs, news)

    def _fill_contract(self, money: bool) -> None:
        rows = []
        p = self._view.project
        if money:
            total, over, guarantee = self._view.over_contract()
            rows.append(["合同额", _money(p.contract_amount)])
            for name, amount in p.supplements:
                rows.append([name, _money(amount)])
            rows.append(["合同额（含补充协议）", _money(total)])
            rows.append(["算进金额的累计", _money(self._view.counted)])
            if over is not None:
                rows.append(["超出合同额", _money(over)])
                rows.append(["保函要加", _money(guarantee)])
        s = p.settings
        rows.append(["下单后几天到货", MISSING if s.lead_days is None else s.lead_days])
        rows.append(["账期几个月", MISSING if s.pay_months is None else s.pay_months])
        rows.append(["备料算不算钱", "未定" if s.bill_spare is None else ("算" if s.bill_spare else "不算")])
        _fill(self._contract, rows)
        specs = []
        for t in self._view.spec_totals():
            share = "" if not t.estimate else f"{fmt_num(t.area / t.estimate * Decimal(100), 1)}%"
            specs.append([t.spec, _n(t.area), t.pieces, MISSING if t.estimate is None else _n(t.estimate), share])
        _fill(self._specs, specs)

    # ---- 导出

    def _export(self, make) -> None:
        from bll.files_open import open_file

        if self._view is None:
            return
        try:
            path, said = make()
        except OSError as exc:
            self._said.setText(f"没存下：{errtext.said(exc)}")
            return
        ok, why = open_file(path)
        self._said.setText(said + ("" if ok else f"（{why}）"))

    def _selected_month(self) -> str:
        r = self._month_table.currentRow()
        if 0 <= r < len(self._months):
            return self._months[r]
        return self._months[-1] if self._months else ""

    def _export_statement(self) -> None:
        from bll.projects import exports as px

        month = self._selected_month()
        if not month:
            self._said.setText("没有记过发货的月份。")
            return

        def make():
            path, st = px.statement_xlsx(self._view, month)
            return path, f"{month} 对账单：{len(st.rows)} 行，合计 {_money(st.amount)}。"

        self._export(make)

    def _export_supply(self) -> None:
        from bll.projects import exports as px

        def make():
            path, n = px.supply_detail_xlsx(self._view)
            return path, f"供货明细表 {n} 行。"

        self._export(make)

    def _export_settlement(self) -> None:
        from bll.projects import exports as px

        def make():
            path, rows, _notes = px.settlement_xlsx(self._view)
            amounts = [r.amount for r in rows]
            total = None if any(a is None for a in amounts) else sum(amounts, Decimal(0))
            return path, f"结算审定单草稿 {len(rows)} 行，合计 {_money(total)}。"

        self._export(make)


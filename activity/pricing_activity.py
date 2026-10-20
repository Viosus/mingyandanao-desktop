"""报价页：价目表维护 + 加价规则 + 报价单（用户反馈第 12 条）。

「需要专门有一个界面可以记录定价细节」——细节在两处：
- **怎么定的价**：价目表（配置×厚度×尺寸档的基价）与加价规则（异形、打孔、
  磨边、粘副框、加急）；
- **这一单为什么是这个价**：报价单每一行点开能看到逐步计算链，每步指回价目表
  某一行或料单某个字段。

三条口径：
- **算不出的行标红说清缺什么，金额留空**——绝不用 0 或「参考价」顶替（铁律 3）。
  只要有一行算不出，合计也不给：半截合计会被当成真数拿去签合同。
- **整页受看价权限门控**（`can_see_price`）。没权限时不藏入口，而是进来告诉他
  没权限（公司文案惯例：权限不足不隐藏入口，标注说明）。
- 不用 QTabWidget：词典页那个 1.03:1 的对比度坑就在 QTabWidget 上，这里用
  现成的 `btnRole="settingsNav"` 做左侧二级导航。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from bll import errtext
from bll.numfmt import fmt_num
from bll.pricing.engine import RULE_KINDS, rule_kind_zh
from bll.widgets.theme import T
from ui.widgets.table_menu import install_row_menu
from ui.styles.loader import (
    mark_panel,
    mark_table,
    set_btn_role,
    wire_button_cursors,
)
from ui.widgets.flow_label import FlowLabel
from ui.widgets.hint_bar import HintBar
from ui.widgets.tips import bare_placeholder, name_tip

_SECTIONS = (
    ("quote", "报价单"),
    ("items", "价目表"),
    ("rules", "加价规则"),
)

#: 库里一单都没有时页面底下那一行写的事实（空着只说事实，2026-09-28 铁律 12）
_NO_ORDERS = "库里没有订单。"


class PricingActivity(PageActivity):
    page_key = "pricing"
    page_title = "报价"

    def _build(self) -> None:
        self._book_id: int | None = None
        self._order_id: int | None = None
        self._quote = None
        #: 当前显示的报价是不是已存的版本（「回去出订单」前没存就先存一版，导出读的是存的）
        self._quote_saved = False
        #: 从哪里转过来的（接单页「导出订单」/「导出合同」发现没价时带 return_to="orders_export"）
        self._return_to = ""
        #: 当初点的是哪一个键（"order" / "contract"）——报完价要回到**同一个**，
        #: 2026-09-14 起这是两种不同的单据，回错一个等于白跑一趟
        self._return_doc = "order"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        self._book_box = QComboBox()
        self._book_box.setMinimumWidth(T.px(220))
        self._book_box.currentIndexChanged.connect(self._on_book_changed)
        head.addWidget(QLabel("价目表"))
        head.addWidget(self._book_box)
        # 四颗键只写名字，悬停说明 2026-09-28 铁律 12 删了
        from_contract = QPushButton("从合同建表")
        set_btn_role(from_contract, "primary")
        from_contract.clicked.connect(self._seed_from_contract)
        head.addWidget(from_contract)
        from_material = QPushButton("从料单建表")
        set_btn_role(from_material, "ghost")
        from_material.clicked.connect(self._seed_from_material_list)
        head.addWidget(from_material)
        cost_model = QPushButton("导入成本模型价表")
        set_btn_role(cost_model, "ghost")
        cost_model.clicked.connect(self._seed_cost_model)
        head.addWidget(cost_model)
        new_book = QPushButton("新建空表")
        set_btn_role(new_book, "ghost")
        new_book.clicked.connect(self._new_book)
        head.addWidget(new_book)
        layout.addLayout(head)

        self._bar = HintBar()
        self._bar.navigate.connect(self.navigate)
        self._bar.triggered.connect(self._on_bar_action)
        layout.addWidget(self._bar)

        body = QHBoxLayout()
        body.setSpacing(16)
        # 与设置页同一个控件（自己的底色，见 ui/widgets/nav_rail.py；
        # 收起键 2026-09-25 随设置页一起删了——共用一个控件，两页一起没）
        from ui.widgets.nav_rail import NavRail

        self._nav = NavRail(list(_SECTIONS), min_width=110)
        self._nav.selected.connect(self.show_section)
        self._nav_buttons = self._nav.buttons
        body.addWidget(self._nav)

        self._stack = QStackedWidget()
        self._sections: dict[str, QWidget] = {}
        for key, _label in _SECTIONS:
            page = getattr(self, f"_build_{key}")()
            self._sections[key] = page
            self._stack.addWidget(page)
        body.addWidget(self._stack, stretch=1)
        layout.addLayout(body, stretch=1)

        # 页面底下这一行只写结果与「库里没有订单」这类事实（开页空着）；objectName 给护栏认（铁律 12）
        self._hint = QLabel("")
        self._hint.setObjectName("pricingHint")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)

        wire_button_cursors(self)
        self.show_section("quote")

    def _on_bar_action(self, action: str) -> None:
        if action == "finish_return":
            self.finish_and_return()

    def show_section(self, key: str) -> None:
        page = self._sections.get(key)
        if page is None:
            return
        self._stack.setCurrentWidget(page)
        for k, btn in self._nav_buttons.items():
            btn.setChecked(k == key)

    def on_enter(self, params: dict | None = None) -> str:
        """进页。带参数时只刷新一次（2026-10-04 W10）。

        原先基类先刷一次、`apply_params` 见到 order_id 再刷一次、没有 focus 时末尾还刷第三次——
        带着订单进来是 3 次连库、同一组语句跑三遍。现在由 `apply_params` 先把 order_id / return_to /
        doc 记下、再刷新**一次**、然后才定位页签；回程那颗键（`_show_return_hint`）挂在刷新画报价那一步上，
        所以照旧在刷新之后出现。返回值仍是 `apply_params` 那一句（壳层只认这一份）。"""
        if not params:
            self.refresh()
            return ""
        return self.apply_params(params)

    def apply_params(self, params: dict) -> str:
        focus = str(params.get("focus") or "").strip()
        order_id = params.get("order_id")
        if order_id:
            try:
                self._order_id = int(order_id)
            except (TypeError, ValueError):
                pass
        self._return_to = str(params.get("return_to") or "").strip()
        doc = str(params.get("doc") or "").strip()
        if doc:
            self._return_doc = "contract" if doc == "contract" else "order"
        # 状态先记全，再刷新一次（这一页的进门由 on_enter 交到这里，不再另刷）
        self.refresh()
        if focus and focus in self._sections:
            self.show_section(focus)
            said = f"已打开报价页的「{dict(_SECTIONS)[focus]}」。"
            if self._return_to == "orders_export":
                what = self._return_what()
                said += (f"这一单是从「导出{what}」转过来的："
                         f"报完价点提示条上的「报价完成，回去出{what}」。")
            return said
        return self._hint.text() or "已打开报价页。"

    # ------------------------------------------------------------ 从导出订单转来（2026-09-05 第 2 条）

    def _return_what(self) -> str:
        """回去要出的是「订单」还是「合同」（2026-09-14 起是两种单据，说法不能含糊）。"""
        return "合同" if self._return_doc == "contract" else "订单"

    def _show_return_hint(self, extra: str = "") -> None:
        """从资源页出单转过来时，提示条上摆那颗「报价完成，回去出X」（动作键，回程全靠它起头）。

        2026-09-28 铁律 12：键留着、它旁边那句「这一单是从资源页出X时转过来的，报完价点右边…」删了——
        键上的字本身就是说明。`extra` 是这一刻的结果（「有 N 行算不出价…」），有就照写。"""
        if self._return_to != "orders_export":
            return
        what = self._return_what()
        self._bar.show_hint(extra, alt_action=f"报价完成，回去出{what}", alt_signal="finish_return",
                            kind="warn" if extra else "info")

    def finish_and_return(self) -> str:
        """报价齐了就（没存的先存一版）跳回接单页接着出单；没齐如实说。返回中文结果。"""
        what = self._return_what()
        if self._order_id is None or self._quote is None:
            said = f"还没有可用的报价，回不去出{what}。"
            self._hint.setText(said)
            return said
        bad = len(self._quote.needs_input_lines)
        if bad:
            said = f"还有 {bad} 行算不出价，回不去出{what}。"
            self._hint.setText(said)
            return said
        if not self._quote_saved:
            self._save_quote()
            if not self._quote_saved:
                return self._hint.text()
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{errtext.said(exc)}"
            self._hint.setText(said)
            return said
        try:
            row = conn.execute("SELECT contract_no FROM orders WHERE id = ?", (self._order_id,)).fetchone()
        finally:
            conn.close()
        no = str(row["contract_no"] if row else "")
        doc = self._return_doc
        self._return_to = ""
        self._return_doc = "order"
        self._bar.clear()
        said = f"报价已就绪，回资源页出合同号「{no}」的{what}。"
        self._hint.setText(said)
        self.go("orders", {"order_no": no, "focus": "export", "doc": doc})
        return said

    # ------------------------------------------------------------ 权限门控

    def _can_see_price(self) -> bool:
        """**导不进账号模块 = 状态不明 = 不放行**（2026-09-13 erpf-49 审出，原先是 fail-open）。

        原先 `except ImportError: return True`，注释说「账号模块未就绪 = 单机模式」——前提是错的：
        单机模式的信号是 `auth.yaml` 的 `enabled: false`，而 `bll/auth/service.py` 在这个仓库里
        一直存在，`can_see_price()` 自己就处理了单机（`via == "standalone"` 直接 True）。
        这条分支只会在**导入链真的坏掉**时触发（打包少了依赖、Win7 那份环境缺模块），
        而它一触发就是静默把价格全放出去。财务上给错数比不给数严重得多——拒绝并说人话。
        """
        try:
            from bll.auth.service import can_see_price

            return can_see_price()
        except ImportError as exc:
            import sys

            print(f"[pricing] 账号模块导入失败，按无权限处理: {exc!r}", file=sys.stderr, flush=True)
            return False

    def _can_admin(self) -> bool:
        """改价盘要管理员。判据只在 `bll.auth.service.can_admin`（单机模式恒为真）；导入链坏了不放行。"""
        try:
            from bll.auth.service import can_admin

            return can_admin()
        except ImportError as exc:
            import sys

            print(f"[pricing] 账号模块导入失败，按无权限处理: {exc!r}", file=sys.stderr, flush=True)
            return False

    # ------------------------------------------------------------ 刷新

    def _price_denied_text(self) -> str:
        """看不到价的原因要分「没登录」和「等级不够」——两句说的是不同的原因。

        2026-09-28 铁律 12：只说原因，不接「到设置页登录」「请联系管理员」这类下一步。
        `why_not` 是账号模块给的原因原文，照写（它里面若还带下一步，归 bll/auth 那边收）。"""
        try:
            from bll.auth.service import current_identity

            who = current_identity()
            if not who.authenticated:
                return ("未登录：单价与金额不可见，报价内容不予显示。"
                        + (f"{who.why_not}" if who.why_not else ""))
        except Exception:  # noqa: BLE001 - 判不出来就按等级不够说
            pass
        return "当前账号没有查看价格的权限，报价内容不予显示。"

    def refresh(self) -> None:
        admin = self._can_admin()
        for btn in (getattr(self, "_remove_item_btn", None), getattr(self, "_remove_rule_btn", None)):
            if btn is not None:
                btn.setEnabled(admin)
        if not self._can_see_price():
            # 不藏入口，进来如实说没权限（公司文案惯例）
            self._hint.setText(self._price_denied_text())
            self._quote_table.setRowCount(0)
            self._items_table.setRowCount(0)
            self._rules_table.setRowCount(0)
            self._bar.clear()
            return

        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            self._reload_books(conn)
            self._reload_items(conn)
            self._reload_rules(conn)
            self._reload_quote(conn)
        finally:
            conn.close()

    def _reload_books(self, conn) -> None:
        rows = [dict(r) for r in conn.execute(
            "SELECT b.id, b.name, COALESCE(c.name,'') AS customer FROM price_books b"
            " LEFT JOIN customers c ON c.id = b.customer_id"
            " WHERE b.enabled = 1 ORDER BY b.id")]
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
        if getattr(self, "_loading_books", False):
            return
        self._book_id = self._book_box.currentData()
        self.refresh()

    # ------------------------------------------------------------ 报价单

    def _build_quote(self) -> QWidget:
        page = QFrame()
        mark_panel(page)
        col = QVBoxLayout(page)
        col.setContentsMargins(14, 10, 14, 12)
        col.setSpacing(8)

        row = QHBoxLayout()
        cap = QLabel("报价单")
        cap.setProperty("class", "formSectionTitle")
        row.addWidget(cap)
        row.addStretch()
        calc = QPushButton("重新试算")
        set_btn_role(calc, "primary")
        calc.clicked.connect(self._recalc)
        row.addWidget(calc)
        save = QPushButton("存为新版")
        set_btn_role(save, "ghost")
        save.clicked.connect(self._save_quote)
        row.addWidget(save)
        col.addLayout(row)

        split = QSplitter(Qt.Orientation.Vertical)

        self._quote_table = QTableWidget(0, 8)
        self._quote_table.setHorizontalHeaderLabels(
            ("玻璃编号", "配置", "宽", "高", "数量", "计费面积㎡", "单价", "金额"))
        self._quote_table.verticalHeader().setVisible(False)
        self._quote_table.setAlternatingRowColors(True)
        self._quote_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._quote_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._quote_table.horizontalHeader().setStretchLastSection(True)
        self._quote_table.itemSelectionChanged.connect(self._show_explain)
        mark_table(self._quote_table)
        # 右键菜单（用户反馈第 7 条）
        self._quote_rows: list[dict] = []
        _menu = install_row_menu(
            self._quote_table, kind="quote_line", label="报价行",
            row_getter=lambda i: (self._quote_rows[i]
                                  if 0 <= i < len(self._quote_rows) else None))
        _menu.ask_ai.connect(self.ask_ai)
        split.addWidget(self._quote_table)

        explain_host = QFrame()
        eh = QVBoxLayout(explain_host)
        eh.setContentsMargins(0, 6, 0, 0)
        eh.setSpacing(4)
        eh.addWidget(QLabel("计算过程"))
        # 开页空着；选中一行后 `_show_explain` 写那一行的计算过程（2026-09-25 备注全砍）
        self._explain = FlowLabel("")
        self._explain.setObjectName("quoteExplain")
        eh.addWidget(self._explain)
        eh.addStretch()
        split.addWidget(explain_host)
        split.setSizes([T.px(360), T.px(160)])
        col.addWidget(split, stretch=1)

        self._quote_summary = FlowLabel("")
        self._quote_summary.setObjectName("quoteSummary")
        col.addWidget(self._quote_summary)
        return page

    def _reload_quote(self, conn) -> None:
        from bll.pricing.engine import latest_quote_id, load_quote, quote_for_order

        if self._order_id is None:
            from bll.auth import limits   # 只看已确认文件夹的账号（2026-10-20）：只从他看得见的单里挑

            row = conn.execute("SELECT id FROM orders WHERE 1 = 1" + limits.order_clause()
                               + " ORDER BY id DESC LIMIT 1").fetchone()
            self._order_id = int(row["id"]) if row else None
        if self._order_id is None:
            self._quote = None
            self._quote_table.setRowCount(0)
            self._quote_summary.setText("")
            # 空着只说事实（2026-09-28 铁律 12）：原先提示条上是「…先到资源页用「导入资料」把单据导进来」
            # 外加一颗只为指路的「去资源页导入」——两样都删了，提示条收起来
            self._bar.clear()
            self._hint.setText(_NO_ORDERS)
            return
        if self._hint.text() == _NO_ORDERS:
            self._hint.setText("")        # 那句事实已经不成立了，别挂着

        qid = latest_quote_id(conn, self._order_id)
        self._quote = (load_quote(conn, qid) if qid
                       else quote_for_order(conn, self._order_id,
                                            price_book_id=self._book_id))
        self._quote_saved = bool(qid)
        self._paint_quote()

    def _recalc(self) -> None:
        from bll.pricing.engine import quote_for_order
        from bll.store import db

        if self._order_id is None:
            self._hint.setText("还没有订单可以报价。")
            return
        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            self._quote = quote_for_order(conn, self._order_id,
                                          price_book_id=self._book_id)
        finally:
            conn.close()
        self._quote_saved = False
        self._paint_quote()
        self._hint.setText("已按当前价目表重算（还没有存版本）。")

    def _paint_quote(self) -> None:
        quote = self._quote
        if quote is None:
            self._quote_table.setRowCount(0)
            self._quote_summary.setText("")
            return

        # 行缓存：报价行的右键要能回查这一片玻璃来自哪份料单文件
        self._quote_rows = [
            {"id": getattr(ln, "id", None), "glass_no": ln.glass_no,
             "product_config": ln.product_config} for ln in quote.lines]
        self._quote_table.setRowCount(len(quote.lines))
        for r, ln in enumerate(quote.lines):
            values = (
                ln.glass_no, ln.product_config,
                _fmt(ln.width_mm), _fmt(ln.height_mm), _fmt(ln.qty),
                _fmt(ln.charge_area_m2), _fmt(ln.base_unit_price),
                # 算不出的行金额留空并写原因——不用 0 顶替
                ln.reason if ln.needs_input else _fmt(ln.amount),
            )
            for c, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if ln.needs_input:
                    item.setData(Qt.ItemDataRole.UserRole + 1, "needs_input")
                self._quote_table.setItem(r, c, item)
        self._quote_table.resizeColumnsToContents()

        bad = len(quote.needs_input_lines)
        self._quote_summary.setText(quote.summary_text())
        self._quote_summary.setProperty("tone", "warn" if bad else "ok")
        from ui.styles.loader import refresh_style

        refresh_style(self._quote_summary)

        # 提示条上只写这一刻的结果，不接「先建一张 / 选中那几行看」这类下一步（2026-09-28 铁律 12）；
        # 原先没价目表时那颗「新建价目表」也删了——页头本来就有「新建空表」
        if not bad:
            self._bar.clear()
            self._show_return_hint()
        elif self._book_id is None:
            self._bar.show_hint("还没有价目表，一行都算不出价。", kind="warn")
        else:
            said = f"有 {bad} 行算不出价，合计暂不给出。"
            self._bar.show_hint(said, kind="warn")
            self._show_return_hint(said)

    def _show_explain(self) -> None:
        row = self._quote_table.currentRow()
        if self._quote is None or row < 0 or row >= len(self._quote.lines):
            return
        self._explain.setText(self._quote.lines[row].explain())

    def _save_quote(self) -> None:
        from bll.pricing.engine import save_quote_versioned
        from bll.store import db

        if self._quote is None:
            self._hint.setText("还没有可保存的报价。")
            return
        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            # 版本号由存的那一步交回来，不再回查一次（2026-10-04 W10）
            _qid, version = save_quote_versioned(conn, self._quote)
        finally:
            conn.close()
        bad = len(self._quote.needs_input_lines)
        tail = f"（其中 {bad} 行仍算不出价，合计未给出）" if bad else ""
        self._quote_saved = True
        self._hint.setText(f"已存为第 {version} 版报价{tail}。")
        self.notify_stage_changed()

    # ------------------------------------------------------------ 价目表

    def _build_items(self) -> QWidget:
        page = QFrame()
        mark_panel(page)
        col = QVBoxLayout(page)
        col.setContentsMargins(14, 10, 14, 12)
        col.setSpacing(8)

        # 标题只留名字（2026-09-25 用户拍板：常驻的备注全砍）；说明原先挪进这一组的 tooltip，
        # 2026-09-28 铁律 12 连 tooltip 也删了
        cap = QLabel("基价")
        cap.setProperty("class", "formSectionTitle")
        col.addWidget(cap)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self._i_config = QLineEdit()
        bare_placeholder(self._i_config, "玻璃配置")
        self._i_pattern = QLineEdit()
        bare_placeholder(self._i_pattern, "配置正则")
        self._i_thickness = _spin("厚度mm", 0, 100, 1)
        self._i_area_min = _spin("面积下限", 0, 999, 2)
        self._i_area_max = _spin("面积上限", 0, 999, 2)
        self._i_price = _spin("单价", 0, 99999, 2)
        self._i_min_charge = _spin("最小计费面积", 0, 999, 2)
        for w in (self._i_config, self._i_pattern, self._i_thickness,
                  self._i_area_min, self._i_area_max, self._i_price,
                  self._i_min_charge):
            bar.addWidget(w)
        add = QPushButton("添加")
        set_btn_role(add, "primary")
        add.clicked.connect(self._add_item)
        bar.addWidget(add)
        remove = QPushButton("删除选中")
        set_btn_role(remove, "fail")
        remove.clicked.connect(lambda: self._delete_row("price_items", self._items_table))
        bar.addWidget(remove)
        #: 删价目行只给管理员（2026-10-14 用户「只给管理员删」）：没有权限就灰着（铁律 12：灰着不说为什么）
        self._remove_item_btn = remove
        col.addLayout(bar)

        self._items_table = QTableWidget(0, 8)
        self._items_table.setHorizontalHeaderLabels(
            ("编号", "配置", "配置正则", "厚度", "面积下限", "面积上限", "单价", "最小计费"))
        self._items_table.verticalHeader().setVisible(False)
        self._items_table.setAlternatingRowColors(True)
        self._items_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._items_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._items_table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._items_table)
        # 右键菜单（用户反馈第 7 条）
        self._item_rows: list[dict] = []
        _menu = install_row_menu(
            self._items_table, kind="price_item", label="价目行",
            row_getter=lambda i: (self._item_rows[i]
                                  if 0 <= i < len(self._item_rows) else None))
        _menu.ask_ai.connect(self.ask_ai)
        col.addWidget(self._items_table, stretch=1)
        # 表下原先有一段「配置与配置正则填一个就行…」的说明——2026-09-28 铁律 12 删了
        return page

    def _reload_items(self, conn) -> None:
        if self._book_id is None:
            self._items_table.setRowCount(0)
            return
        rows = [dict(r) for r in conn.execute(
            "SELECT id, product_config, config_pattern, thickness_mm, area_min_m2,"
            " area_max_m2, unit_price, min_charge_m2 FROM price_items"
            " WHERE price_book_id = ? ORDER BY id", (self._book_id,))]
        self._item_rows = rows
        self._items_table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, key in enumerate(("id", "product_config", "config_pattern",
                                     "thickness_mm", "area_min_m2", "area_max_m2",
                                     "unit_price", "min_charge_m2")):
                self._items_table.setItem(r, c, QTableWidgetItem(_fmt(row[key])))
        self._items_table.resizeColumnsToContents()

    def _add_item(self) -> None:
        if self._book_id is None:
            self._hint.setText("还没有价目表。")
            return
        config = self._i_config.text().strip()
        pattern = self._i_pattern.text().strip()
        if not config and not pattern:
            self._hint.setText("配置与配置正则至少填一个。")
            return
        price = self._i_price.value()
        if price <= 0:
            self._hint.setText("单价要大于 0。")
            return

        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            conn.execute(
                "INSERT INTO price_items(price_book_id, product_config, config_pattern,"
                " thickness_mm, area_min_m2, area_max_m2, unit_price, min_charge_m2)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (self._book_id, config, pattern,
                 _none_if_zero(self._i_thickness.value()),
                 _none_if_zero(self._i_area_min.value()),
                 _none_if_zero(self._i_area_max.value()),
                 price, _none_if_zero(self._i_min_charge.value())))
            conn.commit()
            self._reload_items(conn)
        finally:
            conn.close()
        self._i_config.clear()
        self._i_pattern.clear()
        self._hint.setText("已添加一条基价。")

    # ------------------------------------------------------------ 加价规则

    def _build_rules(self) -> QWidget:
        page = QFrame()
        mark_panel(page)
        col = QVBoxLayout(page)
        col.setContentsMargins(14, 10, 14, 12)
        col.setSpacing(8)

        # 标题只留名字（2026-09-25）；原先那条 tooltip 说明 2026-09-28 铁律 12 删了
        cap = QLabel("加价")
        cap.setProperty("class", "formSectionTitle")
        col.addWidget(cap)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self._r_name = QLineEdit()
        bare_placeholder(self._r_name, "规则名")
        self._r_kind = QComboBox()
        for kind in RULE_KINDS:
            self._r_kind.addItem(rule_kind_zh(kind), kind)
        self._r_amount = _spin("金额", 0, 99999, 2)
        self._r_trigger = QLineEdit()
        bare_placeholder(self._r_trigger, "触发词")
        for w in (self._r_name, self._r_kind, self._r_amount, self._r_trigger):
            bar.addWidget(w)
        add = QPushButton("添加")
        set_btn_role(add, "primary")
        add.clicked.connect(self._add_rule)
        bar.addWidget(add)
        remove = QPushButton("删除选中")
        set_btn_role(remove, "fail")
        remove.clicked.connect(lambda: self._delete_row("price_rules", self._rules_table))
        bar.addWidget(remove)
        self._remove_rule_btn = remove
        col.addLayout(bar)

        self._rules_table = QTableWidget(0, 5)
        self._rules_table.setHorizontalHeaderLabels(
            ("编号", "规则名", "计价方式", "金额", "触发条件"))
        self._rules_table.verticalHeader().setVisible(False)
        self._rules_table.setAlternatingRowColors(True)
        self._rules_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._rules_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._rules_table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._rules_table)
        # 右键菜单（用户反馈第 7 条）
        self._rule_rows: list[dict] = []
        _menu = install_row_menu(
            self._rules_table, kind="price_rule", label="加价规则",
            row_getter=lambda i: (self._rule_rows[i]
                                  if 0 <= i < len(self._rule_rows) else None))
        _menu.ask_ai.connect(self.ask_ai)
        col.addWidget(self._rules_table, stretch=1)
        # 表下原先有一段「触发词留空表示每一行都加…」的说明——2026-09-28 铁律 12 删了
        return page

    def _reload_rules(self, conn) -> None:
        import json

        if self._book_id is None:
            self._rules_table.setRowCount(0)
            return
        rows = [dict(r) for r in conn.execute(
            "SELECT id, name, kind, amount, condition_json FROM price_rules"
            " WHERE price_book_id = ? ORDER BY seq, id", (self._book_id,))]
        self._rule_rows = rows
        self._rules_table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            try:
                cond = json.loads(row["condition_json"] or "{}")
            except ValueError:
                cond = {}
            words = "、".join(cond.get("remark_contains", []) or []) or "每一行都加"
            for c, value in enumerate((
                    str(row["id"]), row["name"], rule_kind_zh(row["kind"]),
                    _fmt(row["amount"]), words)):
                self._rules_table.setItem(r, c, QTableWidgetItem(value))
        self._rules_table.resizeColumnsToContents()

    def _add_rule(self) -> None:
        import json

        if self._book_id is None:
            self._hint.setText("还没有价目表。")
            return
        name = self._r_name.text().strip()
        if not name:
            self._hint.setText("规则名没填。")
            return
        amount = self._r_amount.value()
        if amount <= 0:
            self._hint.setText("金额要大于 0。")
            return
        trigger = self._r_trigger.text().strip()
        cond = {"remark_contains": [trigger]} if trigger else {}

        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            conn.execute(
                "INSERT INTO price_rules(price_book_id, name, kind, amount,"
                " condition_json, enabled, seq) VALUES(?,?,?,?,?,1,0)",
                (self._book_id, name, self._r_kind.currentData(), amount,
                 json.dumps(cond, ensure_ascii=False)))
            conn.commit()
            self._reload_rules(conn)
        finally:
            conn.close()
        self._r_name.clear()
        self._r_trigger.clear()
        self._hint.setText(f"已添加规则「{name}」。")

    # ------------------------------------------------------------ 共用

    def _seed_from_contract(self) -> None:
        """从已签合同的价档建价目表。合同里本来就写着谈定的单价，不用手敲。"""
        from bll.pricing.engine import seed_book_from_contract
        from bll.store import db

        if self._order_id is None:
            self._hint.setText("还没有订单，也就没有合同可搬。")
            return
        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            book_id, said = seed_book_from_contract(conn, self._order_id)
            if book_id is not None:
                self._book_id = book_id
            self._reload_books(conn)
        finally:
            conn.close()
        self._hint.setText(said)
        if book_id is not None:
            self.refresh()

    def _seed_from_material_list(self) -> None:
        """从这个订单带单价的料单建价目表（很多单只有带价料单、没有合同价档）。"""
        from bll.pricing.engine import seed_book_from_material_list
        from bll.store import db

        if self._order_id is None:
            self._hint.setText("还没有锁定订单，也就没有料单可搬。")
            return
        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            book_id, said = seed_book_from_material_list(conn, self._order_id)
            if book_id is not None:
                self._book_id = book_id
            self._reload_books(conn)
        finally:
            conn.close()
        self._hint.setText(said)
        if book_id is not None:
            self.refresh()

    def _seed_cost_model(self) -> None:
        """把 config/cost_model.yaml 的价表导入云库「成本模型」价目表（全自动算价的数字来源）。

        **这颗按钮要管理员**（2026-09-12 启用账号系统时加的唯一一道 admin 门）：那份价表里
        是**内部成本价**（原片元/吨、取材率、利润系数），不是对外报价；而它一导就是整表刷新，
        全厂之后所有「价目表对不上时自动算出来的价」都从这里来。看价（pro）与改价盘（admin）
        不是一回事。单机模式仍然放行——那种形态下本来就只有运营自己在用。
        """
        from bll.pricing.engine import seed_cost_model_book
        from bll.store import db

        if not self._can_admin():
            self._hint.setText("导入成本模型价表需要管理员权限。")
            return
        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            book_id, said = seed_cost_model_book(conn)
            if book_id is not None:
                self._book_id = book_id
            self._reload_books(conn)
        finally:
            conn.close()
        self._hint.setText(said)
        if book_id is not None:
            self.refresh()

    def _new_book(self) -> None:
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            n = conn.execute("SELECT COUNT(*) FROM price_books").fetchone()[0]
            cur = conn.execute(
                "INSERT INTO price_books(name, enabled) VALUES(?, 1)",
                (f"价目表 {n + 1}",))
            self._book_id = int(cur.lastrowid)
            conn.commit()
            self._reload_books(conn)
        finally:
            conn.close()
        self.show_section("items")
        self._hint.setText("已新建一张通用价目表。")

    def _delete_row(self, table_name: str, table: QTableWidget) -> None:
        row = table.currentRow()
        if row < 0:
            self._hint.setText("没有选中要删的行。")
            return
        item = table.item(row, 0)
        if item is None:
            return
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            # 删的那一句收进 bll（2026-10-14：明言AI 也走它，`bll/pricing/engine.delete_price_rows`；
            # 只给管理员删、每条记一笔更改记录，都在那一处）
            from bll.pricing.engine import delete_price_rows

            said = delete_price_rows(conn, table_name, [int(item.text())])
            if table_name == "price_items":
                self._reload_items(conn)
            else:
                self._reload_rules(conn)
        finally:
            conn.close()
        self._hint.setText(said)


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
    """表格里的数字：空值显示「未提供」，整数不带尾零（铁律 3：缺值如实说）。

    不用 %g：它只保留 6 位有效数字，会把 622384.45 显示成 622384。数的写法 2026-10-04 起是
    `bll/numfmt.fmt_num` 那一份（4 位小数，同报价 engine）；**文字格子原样摆**——这张表里还有配置名、
    编号这些字，读成数会把「001」摆成「1」，所以这里只把真正的数交给它。"""
    if value is None or value == "":
        return "未提供"
    if isinstance(value, (int, float)):
        return fmt_num(value, 4) or "未提供"
    return str(value)

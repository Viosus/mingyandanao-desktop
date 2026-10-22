"""报价页：报价（独立的报价单，计算明细每一块钱点开到底）+ 价目表 + 加价规则。

2026-10-21 起报价是侧栏上的一个独立功能（用户：「每一块钱是怎么来的都说清楚，并且可调。报价应该是一个单独的功能，
需要能出手机版」，界面照 `docs/明言大脑电脑版ui设计/报价界面.png`）：
- 顶上一排胶囊页签：报价 / 价目表 / 加价规则（替掉原先左边那条二级导航；`focus=quote/items/rules` 照认）；
- 「报价」那一段是三栏工作台 `activity/quote_workbench.py`：左边报价单与批次详情（N/M 已确认）、中间原件、
  右边合计与「计算明细」树（`ui/widgets/formula_tree.py`）。算、改、存、转订单全在 `bll/quote/`，
  一套算法 `bll/quote_core/`（电脑与手机共用）。
- 报价单不必挂在订单上（粘贴规格、图纸、选一单都能开一份）；带着 order_id 进门时开这一单的报价单
  （没有就照它的料单建一份，先不存）。

三条口径（照旧）：
- **算不出的行写缺什么，金额留空**——绝不用 0 或「参考价」顶替（铁律 3）。只要有一行算不出，合计也不给。
- **整页受看价权限门控**（`can_see_price`）。没权限时不藏入口，进来如实说没权限，一个数都不摆。
- 成本模型那本（元/吨、取材率、利润系数）只给管理员：价目表下拉、规则页签、计算明细的看法三处一起管。

回程照留：资源页出单发现没价转过来时（`return_to="orders_export"`），提示条上那颗「报价完成，回去出X」
起头整条回程；没存的先存一版（`bll/quote/service.save` 同时写老的 `quotes` 表，出单读的是它）。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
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
from ui.styles.loader import (
    mark_panel,
    mark_table,
    set_btn_role,
    wire_button_cursors,
)
from ui.widgets.hint_bar import HintBar
from ui.widgets.table_menu import install_row_menu
from ui.widgets.segmented_tabs import SegmentedTabs
from ui.widgets.tips import bare_placeholder, name_tip

_SECTIONS = (
    ("quote", "报价"),
    ("items", "价目表"),
    ("rules", "加价规则"),
)


class PricingActivity(PageActivity):
    page_key = "pricing"
    page_title = "报价"

    def _build(self) -> None:
        self._book_id: int | None = None
        self._order_id: int | None = None
        #: 从哪里转过来的（资源页出单发现没价时带 return_to="orders_export"）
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
        self._tabs = SegmentedTabs(list(_SECTIONS))
        self._tabs.setObjectName("pricingTabs")
        self._tabs.picked.connect(self.show_section)
        self._nav_buttons = self._tabs.buttons
        head.addWidget(self._tabs)
        head.addStretch()
        self._book_box = QComboBox()
        self._book_box.setMinimumWidth(T.px(200))
        name_tip(self._book_box, "价目表")
        self._book_box.currentIndexChanged.connect(self._on_book_changed)
        head.addWidget(self._book_box)
        layout.addLayout(head)

        # 建价目表那四颗只在「价目表」「加价规则」两段露出来（报价那一段用不着）；只写名字（铁律 12）
        seed = QHBoxLayout()
        seed.setSpacing(6)
        self._seed_row = QWidget()
        self._seed_row.setLayout(seed)
        seed.setContentsMargins(0, 0, 0, 0)
        seed.addStretch()
        from_contract = QPushButton("从合同建表")
        set_btn_role(from_contract, "primary")
        from_contract.clicked.connect(self._seed_from_contract)
        seed.addWidget(from_contract)
        from_material = QPushButton("从料单建表")
        set_btn_role(from_material, "ghost")
        from_material.clicked.connect(self._seed_from_material_list)
        seed.addWidget(from_material)
        cost_model = QPushButton("导入成本模型价表")
        set_btn_role(cost_model, "ghost")
        cost_model.clicked.connect(self._seed_cost_model)
        seed.addWidget(cost_model)
        new_book = QPushButton("新建空表")
        set_btn_role(new_book, "ghost")
        new_book.clicked.connect(self._new_book)
        seed.addWidget(new_book)
        layout.addWidget(self._seed_row)

        self._bar = HintBar()
        self._bar.navigate.connect(self.navigate)
        self._bar.triggered.connect(self._on_bar_action)
        layout.addWidget(self._bar)

        self._stack = QStackedWidget()
        self._sections: dict[str, QWidget] = {}
        for key, _label in _SECTIONS:
            page = getattr(self, f"_build_{key}")()
            self._sections[key] = page
            self._stack.addWidget(page)
        layout.addWidget(self._stack, stretch=1)

        # 页面底下这一行只写结果（开页空着）；objectName 给护栏认（铁律 12）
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
        self._tabs.set_current(key)
        self._seed_row.setVisible(key != "quote")

    def current_section(self) -> str:
        return self._tabs.current()

    def on_enter(self, params: dict | None = None) -> str:
        """进页。带参数时只刷新一次（2026-10-04 W10）：`apply_params` 先把 order_id / return_to / doc 记下、
        再刷新**一次**、然后才定位页签；返回值是 `apply_params` 那一句（壳层只认这一份）。"""
        if not params:
            self.refresh()
            return ""
        return self.apply_params(params)

    def apply_params(self, params: dict) -> str:
        focus = str(params.get("focus") or "").strip()
        order_id = params.get("order_id")
        open_order = False
        if order_id:
            try:
                self._order_id = int(order_id)
                open_order = True
            except (TypeError, ValueError):
                pass
        self._return_to = str(params.get("return_to") or "").strip()
        doc = str(params.get("doc") or "").strip()
        if doc:
            self._return_doc = "contract" if doc == "contract" else "order"
        self.refresh(open_order=open_order)
        if focus and focus in self._sections:
            self.show_section(focus)
            said = f"已打开报价页的「{dict(_SECTIONS)[focus]}」。"
            if self._return_to == "orders_export":
                what = self._return_what()
                said += (f"这一单是从「导出{what}」转过来的："
                         f"报完价点提示条上的「报价完成，回去出{what}」。")
            return said
        if open_order:
            self.show_section("quote")
        return self._hint.text() or "已打开报价页。"

    # ------------------------------------------------------------ 从导出订单转来（2026-09-05 第 2 条）

    def _return_what(self) -> str:
        """回去要出的是「订单」还是「合同」（2026-09-14 起是两种单据，说法不能含糊）。"""
        return "合同" if self._return_doc == "contract" else "订单"

    def _show_return_hint(self) -> None:
        """从资源页出单转过来时，提示条上摆那颗「报价完成，回去出X」（动作键，回程全靠它起头）。

        2026-09-28 铁律 12：键上的字本身就是说明，旁边只写这一刻的结果（「有 N 行算不出价…」），没有就空着。"""
        if self._return_to != "orders_export":
            self._bar.clear()
            return
        what = self._return_what()
        bad = self._workbench.missing_count() if self._quote_is_this_order() else 0
        extra = f"有 {bad} 行算不出价，合计暂不给出。" if bad else ""
        self._bar.show_hint(extra, alt_action=f"报价完成，回去出{what}", alt_signal="finish_return",
                            kind="warn" if extra else "info")

    def _quote_is_this_order(self) -> bool:
        wb = self._workbench
        return (self._order_id is not None and wb.has_quote()
                and wb.doc.order_id is not None and int(wb.doc.order_id) == int(self._order_id))

    def finish_and_return(self) -> str:
        """报价齐了就（没存的先存一版）跳回资源页接着出单；没齐如实说。返回中文结果。"""
        what = self._return_what()
        if not self._quote_is_this_order():
            said = f"还没有可用的报价，回不去出{what}。"
            self._hint.setText(said)
            return said
        bad = self._workbench.missing_count()
        if bad:
            said = f"还有 {bad} 行算不出价，回不去出{what}。"
            self._hint.setText(said)
            return said
        if not self._workbench.is_saved():
            said = self._workbench.save()
            if not self._workbench.is_saved():
                self._hint.setText(said)
                return said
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

        单机模式的信号是 `auth.yaml` 的 `enabled: false`，`can_see_price()` 自己就处理了单机。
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

        2026-09-28 铁律 12：只说原因，不接「到设置页登录」「请联系管理员」这类下一步。"""
        try:
            from bll.auth.service import current_identity

            who = current_identity()
            if not who.authenticated:
                return ("未登录：单价与金额不可见，报价内容不予显示。"
                        + (f"{who.why_not}" if who.why_not else ""))
        except Exception:  # noqa: BLE001 - 判不出来就按等级不够说
            pass
        return "当前账号没有查看价格的权限，报价内容不予显示。"

    def refresh(self, *, open_order: bool = False) -> None:
        """重读一遍（一条库连接）。`open_order`：带着 order_id 进门，开这一单的报价单。"""
        admin = self._can_admin()
        for btn in (getattr(self, "_remove_item_btn", None), getattr(self, "_remove_rule_btn", None)):
            if btn is not None:
                btn.setEnabled(admin)
        if not self._can_see_price():
            # 不藏入口，进来如实说没权限（公司文案惯例）
            self._hint.setText(self._price_denied_text())
            self._workbench.clear()
            self._items_table.setRowCount(0)
            self._rules_table.setRowCount(0)
            self._bar.clear()
            return

        from bll.quote import service
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            self._workbench.set_role(service.current_role())
            self._reload_books(conn)
            self._reload_items(conn)
            self._reload_rules(conn)
            if open_order and self._order_id is not None:
                self._workbench.open_order(conn, self._order_id)
            else:
                self._workbench.reload_list(conn)
        finally:
            conn.close()
        self._show_return_hint()

    def _reload_books(self, conn) -> None:
        from bll.pricing.cost_model import COST_BOOK_NAME

        rows = [dict(r) for r in conn.execute(
            "SELECT b.id, b.name, COALESCE(c.name,'') AS customer FROM price_books b"
            " LEFT JOIN customers c ON c.id = b.customer_id"
            " WHERE b.enabled = 1 ORDER BY b.id")]
        if not self._can_admin():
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
        if getattr(self, "_loading_books", False):
            return
        self._book_id = self._book_box.currentData()
        if self.current_section() == "quote":
            # 报价那一段：眼前这份报价单换成按这一本算（人点的，不在进页时替人定）
            self._workbench.set_book(self._book_id)
            return
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            self._reload_items(conn)
            self._reload_rules(conn)
        finally:
            conn.close()

    # ------------------------------------------------------------ 报价

    def _build_quote(self) -> QWidget:
        from activity.quote_workbench import QuoteWorkbench

        self._workbench = QuoteWorkbench(self)
        self._workbench.said.connect(self._say)
        self._workbench.changed.connect(self._on_quote_changed)
        self._workbench.ask_ai.connect(self.ask_ai)
        return self._workbench

    def _say(self, text: str) -> None:
        if hasattr(self, "_hint"):
            self._hint.setText(text)

    def _on_quote_changed(self) -> None:
        self.notify_stage_changed()
        self._show_return_hint()

    def stop_workers(self) -> None:
        """关窗前停预览的渲染线程（壳层在退出时调）。"""
        self._workbench.shutdown()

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
        if not self._can_admin():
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

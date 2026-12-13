"""报价页：三段——**报价**（放图纸和规格进去，直接出价格和价格明细）、**报价文件**（存下来的那些）、
**价目表**（2026-12-04 从设置页挪回来：流动价格 / 加工费 / 基价与加价规则 / 本厂参数，`activity/price_maintenance.py`）。

2026-12-04 报价改版（用户一次给的八条）：「把价目表从设置里转移到报价功能里面去维护」——第三段「价目表」，岗位键
`pricing.prices`（老键 `settings.prices` 照认）；设置页 `focus=prices`、报价页老的 `focus=items|rules` 都转到这一段。
这一段里改了价或参数，切回「报价」时眼前那一份按新的重算。下面是 2026-10-22 起的留档（「搬进设置页」那一条已被取代）。

2026-10-22 用户：「现在的报价界面太复杂，用户用起来只有两个板块，一个是把图纸和规格放进去然后直出价格和价格明细，
一个是报价文件管理界面」「报价界面的设计参考整理界面」。所以：
- 顶上两段胶囊页签：报价 / 报价文件（`focus=quote|files` 照认）；
- 「报价」那一段是 `activity/quote_workbench.py`：三个框并排，照整理页；
- 「报价文件」那一段是 `activity/quote_files.py`：一张表，双击回「报价」打开它，右键转成订单、删除；
- **价目表与加价规则搬进了设置页「价目表」那一组**（`activity/price_books_panel.py`，用户「挪到知识库或设置里」）。
  老的 `focus=items|rules`（老调用）转到那一组。

2026-10-21 那一版（顶上三段：报价 / 价目表 / 加价规则；页头一个价目表下拉）收掉了：算钱照旧按客户 / 订单自动挑价目表，
用的是哪一本写在计算明细的单价来源上。

三条口径（照旧）：
- **算不出的行写缺什么，金额留空**——绝不用 0 或「参考价」顶替（铁律 3）。只要有一行算不出，合计也不给。
- **整页受看价权限门控**（`can_see_price`）。没权限时不藏入口，进来如实说没权限，一个数都不摆。
- 成本模型那本（元/吨、取材率、利润系数）只给管理员：计算明细的看法封顶、设置页价目表下拉与规则表一起管。

回程照留：资源页出单发现没价转过来时（`return_to="orders_export"`），提示条上那颗「报价完成，回去出X」
起头整条回程；没存的先存一版（`bll/quote/service.save` 同时写老的 `quotes` 表，出单读的是它）。
"""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from activity._base import PageActivity
from activity.nav_map import AI_MAINTAIN_NAME
from activity.price_books_panel import can_see_price, price_denied_text
from bll import errtext
from bll.widgets import quote_text as qt
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.busy_spinner import BusyHintRow
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.hint_bar import HintBar
from ui.widgets.segmented_tabs import SegmentedTabs

#: 三段：名字在 `bll/widgets/quote_text.py`（网页版报价页同一份）
_SECTIONS = qt.SECTIONS
#: 老调用里点名价目表那几段的 focus（2026-10-22 那一版的两段；设置页转过来的 `prices`）→ 落到「价目表」的哪个页签
_PRICE_FOCUS = frozenset({"items", "rules", "prices"})


class PricingActivity(PageActivity):
    page_key = "pricing"
    page_title = "报价"
    #: 壳层注入（`MainWindow.start_price_maintain`，2026-12-06）：点了「AI 维护」请它在右半边明言AI 里开一个
    #: 「价目表维护」对话。**不叫 `maintain_starter`**——壳层按那个名字给知识库页接「知识库维护」
    price_maintain_starter = None

    def _build(self) -> None:
        self._order_id: int | None = None
        #: 从哪里转过来的（资源页出单发现没价时带 return_to="orders_export"）
        self._return_to = ""
        #: 当初点的是哪一个键（"order" / "contract"）——报完价要回到**同一个**，
        #: 2026-09-14 起这是两种不同的单据，回错一个等于白跑一趟
        self._return_doc = "order"
        #: 「价目表」那一段里改过价或参数（切回「报价」时重算一次）
        self._prices_dirty = False

        layout = QVBoxLayout(self)
        # 左右留白 12（同整理页）：三个框并排，留 24 会把这一页撑过工作区下限 600
        layout.setContentsMargins(12, 20, 12, 20)
        layout.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        self._tabs = SegmentedTabs(list(_SECTIONS))
        self._tabs.setObjectName("pricingTabs")
        self._tabs.picked.connect(self.show_section)
        # 新手引导「存下来的在报价文件里」那一步指着这颗页签（config/prompt_tour.md `page:pricing`）
        mark_anchor(self._tabs.buttons["files"], "files")
        head.addWidget(self._tabs)
        head.addStretch()
        # 「AI 维护」（2026-12-06 用户：价目表「更好的是配ai助手专门帮忙维护」）：只在「价目表」那一段、而且这个人用得了
        # 「价目表维护」模式与明言AI 时露着（`_sync_maintain_btn`）；键上只有名字。藏着也占着位，切段时页头不跳
        self._maintain_btn = QPushButton(AI_MAINTAIN_NAME)
        self._maintain_btn.setObjectName("pricingMaintain")
        self._maintain_btn.setAccessibleName(AI_MAINTAIN_NAME)
        set_btn_role(self._maintain_btn, "outline")
        policy = self._maintain_btn.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self._maintain_btn.setSizePolicy(policy)
        self._maintain_btn.clicked.connect(lambda _=False: self.start_maintain())
        self._maintain_btn.hide()
        head.addWidget(self._maintain_btn)
        layout.addLayout(head)

        self._bar = HintBar()
        self._bar.navigate.connect(self.navigate)
        self._bar.triggered.connect(self._on_bar_action)
        layout.addWidget(self._bar)

        self._stack = QStackedWidget()
        self._sections: dict[str, QWidget] = {"quote": self._build_quote(), "files": self._build_files(),
                                              "prices": self._build_prices()}
        for page in self._sections.values():
            self._stack.addWidget(page)
        layout.addWidget(self._stack, stretch=1)

        # 页面底下这一行只写结果（开页空着）；objectName 给护栏认（铁律 12）。左边一个圈：读文件时转
        self._hint = QLabel("")
        self._hint.setObjectName("pricingHint")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        self._busy = BusyHintRow(self._hint)
        layout.addWidget(self._busy)
        self._workbench.busy.connect(self._busy.set_busy)

        wire_button_cursors(self)
        self._apply_price_feature()
        self.show_section("quote")

    def _build_quote(self) -> QWidget:
        from activity.quote_workbench import QuoteWorkbench

        self._workbench = QuoteWorkbench(self)
        self._workbench.said.connect(self._say)
        self._workbench.changed.connect(self._on_quote_changed)
        # 带着一单进门、读文件夹在后台（2026-12-07）：读完才有这一单的报价，回程那颗键跟着重摆
        self._workbench.opened.connect(self._show_return_hint)
        return self._workbench

    def _build_files(self) -> QWidget:
        from activity.quote_files import QuoteFiles

        self._files = QuoteFiles(self)
        self._files.said.connect(self._say)
        self._files.changed.connect(self._on_files_changed)
        self._files.open_requested.connect(self._open_file)
        self._files.ask_ai.connect(self.ask_ai)
        return self._files

    def _build_prices(self) -> QWidget:
        from activity.price_maintenance import PriceMaintenance

        self._prices = PriceMaintenance(self)
        self._prices.said.connect(self._say)
        self._prices.ask_ai.connect(self.ask_ai)
        self._prices.changed.connect(self._on_prices_changed)
        return self._prices

    def _on_prices_changed(self) -> None:
        self._prices_dirty = True

    def on_prices_changed_outside(self) -> None:
        """明言AI 那边改了价目表（壳层接 `ChatActivity.prices_changed`，2026-12-06）：左边跟着换。
        眼前是「价目表」就重读那一页；是「报价」就把眼前这一份按新价重算；别的段记着，切回「报价」时再算。"""
        self._prices_dirty = True
        section = self.current_section()
        if section == "prices":
            self._prices.refresh()
        elif section == "quote":
            self._prices_dirty = False
            self._recompute_after_prices()

    def _apply_price_feature(self) -> None:
        """「价目表」那一段按岗位摆（`pricing.prices`）：用不了就根本不摆那颗页签（铁律 12，同别的子功能）。"""
        from bll.auth import features

        self._tabs.buttons["prices"].setVisible(features.allowed("pricing.prices"))
        self._sync_maintain_btn()

    # ---- 「AI 维护」（2026-12-06）：右半边明言AI 的价目表维护模式 ----

    @staticmethod
    def _maintain_allowed() -> bool:
        """「AI 维护」摆不摆：用得了「价目表维护」模式（`work_modes.price_maintain_allowed`：岗位用得了价目表、
        而且有「维护价格」），岗位也用得了明言AI。**判不出来按没有**（价钱那一边一律 fail closed）。"""
        try:
            from bll.ai import work_modes
            from bll.auth import features

            return bool(work_modes.price_maintain_allowed() and features.allowed("chat"))
        except Exception:  # noqa: BLE001
            return False

    def _sync_maintain_btn(self) -> None:
        """那颗键只在「价目表」那一段露着（在「报价」「报价文件」两段看到它不知道维护什么）。"""
        btn = getattr(self, "_maintain_btn", None)
        if btn is not None:
            btn.setVisible(self.current_section() == "prices" and self._maintain_allowed())

    def start_maintain(self) -> str:
        """点了「AI 维护」：请壳层在右半边明言AI 里开一个「价目表维护」对话（不替人发话，光标放进对话框）。
        返回空串 = 开始了；否则是为什么没开始（这一页自己拒的写在页底那一行，壳层拒的它同时写在底栏上）。"""
        from bll.ai import work_modes

        why = work_modes.price_maintain_refusal()
        if not why:
            starter = self.price_maintain_starter
            if callable(starter):
                return str(starter() or "")
            why = "这里打不开明言AI，没开始价目表维护。"
        self._hint.setText(why)
        return why

    def env_focus(self) -> dict:
        """环境快照要的（`bll/agent/env.Snapshot`，2026-12-06）：人正看着「价目表」的哪个页签、选中的是哪一行。
        不在「价目表」那一段回空；只读界面上已经有的，不连库。"""
        if self.current_section() != "prices":
            return {}
        return self._prices.env_focus()

    def _on_bar_action(self, action: str) -> None:
        if action == "finish_return":
            self.finish_and_return()

    def on_identity_changed(self) -> None:
        """登录 / 登出 / 刷新配置之后壳层逐页调：岗位可能换了，「存成报价文件」那颗键与「价目表」那一段重摆一遍
        （`bll/auth/features.py` 的 `pricing.save` / `pricing.prices`；报价文件右键的「转成订单」「从列表中删除」建菜单时现问）。"""
        self._workbench.apply_features()
        self._apply_price_feature()
        self._prices.apply_rights()
        if self.current_section() == "prices" and self._tabs.buttons["prices"].isHidden():
            self.show_section("quote")

    def show_section(self, key: str) -> None:
        page = self._sections.get(key)
        if page is None:
            return
        if key == "prices":
            from bll.auth import features

            if not features.allowed("pricing.prices"):
                self._hint.setText(features.hidden_said("pricing.prices") + "。")
                return
        self._stack.setCurrentWidget(page)
        self._tabs.set_current(key)
        self._sync_maintain_btn()
        if key == "prices":
            self._prices.refresh()
        elif key == "quote" and self._prices_dirty:
            self._prices_dirty = False
            self._recompute_after_prices()

    def _recompute_after_prices(self) -> None:
        """「价目表」里改过价或参数：眼前这一份按新的重算（不重读框里的文件）。"""
        if not self._workbench.has_quote() or not self._can_see_price():
            return
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            self._workbench.recompute_with(conn)
        finally:
            conn.close()

    def current_section(self) -> str:
        return self._tabs.current()

    def env_screen(self) -> dict:
        """明言AI 看这一页（2026-12-12 用户第 8 条，`activity/env_screen.py`）：眼前是哪一段、那一段上看得见的字
        （客户、条目、计算明细、合计…）。**没有看价权限只交段名**——那一段上的数一个不交；有权限时交的也只是屏幕上
        已经摆着的。不连库。"""
        from activity import env_screen as es

        section = es.checked_text(self._tabs.buttons)
        if not can_see_price():
            return es.names_only(section, "段")
        cur = self._stack.currentWidget()
        body = es.walk(cur) if cur is not None else []
        lines = [es.labelled("眼前是这一段", section)] + body[:8] + [es.labelled("提示条", es.text_of(self._hint))]
        return es.pack(lines, [es.labelled("眼前是这一段", section)] + body)

    def on_enter(self, params: dict | None = None) -> str:
        """进页。带参数时只刷新一次（2026-10-04 W10）：`apply_params` 先把 order_id / return_to / doc 记下、
        再刷新**一次**、然后才定位页签；返回值是 `apply_params` 那一句（壳层只认这一份）。"""
        if not params:
            self.refresh()
            return ""
        return self.apply_params(params)

    def apply_params(self, params: dict) -> str:
        focus = str(params.get("focus") or "").strip()
        if focus in _PRICE_FOCUS:
            # 价目表那一段（2026-12-04 从设置页挪回来）；老的 items / rules 落到「基价与加价规则」
            from bll.auth import features

            if not features.allowed("pricing.prices"):
                return features.hidden_said("pricing.prices") + "。"
            tab = str(params.get("tab") or "").strip() or (focus if focus != "prices" else "")
            self._prices.show_tab(tab or self._prices.current_tab() or "brands", read=False)
            self.show_section("prices")
            return qt.MOVED_SAID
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
            said = qt.section_said(focus)
            if self._return_to == "orders_export":
                said += qt.return_model_said(self._return_doc)
            return said
        if open_order:
            self.show_section("quote")
        return self._hint.text() or "已打开报价页。"

    # ------------------------------------------------------------ 从导出订单转来（2026-09-05 第 2 条）

    def _show_return_hint(self) -> None:
        """从资源页出单转过来时，提示条上摆那颗「报价完成，回去出X」（动作键，回程全靠它起头）。

        2026-09-28 铁律 12：键上的字本身就是说明，旁边只写这一刻的结果（「有 N 行算不出价…」），没有就空着。"""
        if self._return_to != "orders_export":
            self._bar.clear()
            return
        bad = self._workbench.missing_count() if self._quote_is_this_order() else 0
        extra = qt.return_extra(bad)
        self._bar.show_hint(extra, alt_action=qt.return_action(self._return_doc), alt_signal="finish_return",
                            kind="warn" if extra else "info")

    def _quote_is_this_order(self) -> bool:
        wb = self._workbench
        return (self._order_id is not None and wb.has_quote()
                and wb.doc.order_id is not None and int(wb.doc.order_id) == int(self._order_id))

    def finish_and_return(self) -> str:
        """报价齐了就（没存的先存一版）跳回资源页接着出单；没齐如实说。返回中文结果。"""
        if not self._quote_is_this_order():
            said = qt.no_quote_to_return(self._return_doc)
            self._hint.setText(said)
            return said
        bad = self._workbench.missing_count()
        if bad:
            said = qt.missing_to_return(bad, self._return_doc)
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
            row = conn.execute("SELECT order_no, customer, project_name FROM orders WHERE id = ?",
                               (self._order_id,)).fetchone()
        finally:
            conn.close()
        from bll.store.order_ops import order_said

        doc = self._return_doc
        self._return_to = ""
        self._return_doc = "order"
        self._bar.clear()
        # 2026-10-23：回资源页按这一单的 id 交接（订单号可能是空的，按号交接找不到它）
        said = qt.returning_said(order_said(dict(row) if row else None), doc)
        self._hint.setText(said)
        self.go("orders", {"order_id": self._order_id, "focus": "export", "doc": doc})
        return said

    # ------------------------------------------------------------ 权限门控与刷新

    def _can_see_price(self) -> bool:
        """**导不进账号模块 = 状态不明 = 不放行**（判据在 `price_books_panel.can_see_price`）。"""
        return can_see_price()

    def refresh(self, *, open_order: bool = False) -> None:
        """重读一遍（一条库连接）。`open_order`：带着 order_id 进门，开这一单的报价。"""
        if not self._can_see_price():
            # 不藏入口，进来如实说没权限（公司文案惯例）
            self._hint.setText(price_denied_text())
            self._workbench.clear()
            self._files.clear()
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
            if open_order and self._order_id is not None:
                self._workbench.open_order(conn, self._order_id)
            elif self._workbench.has_quote():
                # 从设置页改完价目表回来：眼前这一份按现在的价目表重算（原先那颗「重新算」收掉了）
                self._workbench.recompute_with(conn)
            self._files.reload(conn)
        finally:
            conn.close()
        self._show_return_hint()
        if self.current_section() == "prices":
            self._prices.refresh()

    # ------------------------------------------------------------ 两段之间

    def _say(self, text: str) -> None:
        if hasattr(self, "_hint"):
            self._hint.setText(text)

    def _on_quote_changed(self) -> None:
        """存过一版：报价文件那张表重读，阶段角标重算。"""
        self._reload_files()
        self.notify_stage_changed()
        self._show_return_hint()

    def _on_files_changed(self) -> None:
        self.notify_stage_changed()

    def _reload_files(self) -> None:
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            self._files.reload(conn)
        finally:
            conn.close()

    def _open_file(self, doc_id: int) -> None:
        """「报价文件」里双击 / 右键「打开」：切回「报价」打开它。"""
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            self._workbench.open_doc(conn, int(doc_id))
        finally:
            conn.close()
        self.show_section("quote")

    # ------------------------------------------------------------ Ctrl+V 收文件

    def paste_files(self, rows: list[dict], paths: list[str]) -> str:
        """Ctrl+V 收文件（口径在 `ui/widgets/paste_files`）：同放进「要报价的文件」框。返回中文一句话。"""
        self.show_section("quote")
        return self._workbench.paste_into_box(rows, paths)

    def paste_image(self, image) -> str:
        """Ctrl+V 时剪贴板上只有一张截图（2026-11-24 所有文件框都能粘贴）：存成一份 PNG 放进「要报价的文件」框。"""
        self.show_section("quote")
        return self._workbench.paste_into_box([], [], image)

    def stop_workers(self) -> None:
        """关窗前把读文件那一趟作废（壳层在退出时调）。"""
        self._workbench.shutdown()

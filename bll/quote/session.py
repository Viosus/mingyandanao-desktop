"""报价页「报价」那一段的状态与判据（2026-10-27 网页版第 6 期从 `activity/quote_workbench.py` 挪来，零 Qt）。

一份「眼前的报价」：报价单（`QuoteDoc`）、它这一次的计算明细（`service.Computed`）、价目表快照、账号等级、改过没存、
框里的东西是不是它的来源、「上次报价」与「相关知识」。电脑版报价页（`QuoteWorkbench` 拿一个）与网页版报价页
（服务端每人一个，`web/server/routers/quote.py`）走同一份——**哪一步新起一份、哪一步只换条目、改一格之后重不重读价目表、
什么时候把草稿写回去**都在这里，界面只把人点的交过来、把交回的那一句摆出来。

口径照 `quote_workbench.py` 文件头（2026-10-22 用户「报价界面的设计参考整理界面」）：
- 框里的东西一变就读、读完算（读在调用方的后台线程里，`items_from_sources`）；读出来是空的而眼前这一份没存过 → 收起（`take_items` 回 False）；
- 眼前没有、或眼前这一份不是框里来的（订单料单开的）→ 另起一份（`service.new_from_items`）；是框里来的 → 只换条目（`service.replace_items`）；
- 改名称、客户、一格数、确认、整单项、让价 → 记「改过」；存过的那一份顺手把草稿写回（`persist_draft`），下次一开照样在；
- 改客户要重读价目表（按客户挑）；改一格数不重读（价目表快照留着，`tables`）；
- 存：没全部确认存不下（`service.save` 一处拦）；存过的再改，存下来是新的一版。

连接由调用方给（电脑版每件事开一条；网页版在请求里开），这里不自己连库。
"""

from __future__ import annotations

import sys
from pathlib import Path

from bll.quote import service, store
from bll.quote.store import QuoteDoc, QuoteStoreUnavailable
from bll.widgets import quote_text as qt

#: 看法固定销售版：公式 + 来源（客户版 / 内部核算的判据照留在 `quote_core.views`，界面上不摆切换）
VIEW = "sales"


def _log(msg: str) -> None:
    print(f"[quote.session] {msg}", file=sys.stderr, flush=True)


class QuoteSession:
    def __init__(self) -> None:
        self.doc: QuoteDoc | None = None
        self.computed = None
        self.tables = None
        self.role = "basic"
        #: 这一份自上次存版以来改过
        self.dirty = False
        #: 框里的东西是不是这一份报价单的来源（订单料单开的那份不是：再往框里放东西就另起一份）
        self.from_box = False
        #: 配置 → 这家客户上一次报这种玻璃的那一行（`bll/quote/history.py`；只摆、不套用）
        self.last: dict = {}
        self.kb_pages: list = []
        self.kb_why = ""

    # ================================================================ 看

    def has_quote(self) -> bool:
        return self.doc is not None and self.computed is not None

    def missing_count(self) -> int:
        return len(self.computed.ledger.missing_items()) if self.computed is not None else 0

    def is_saved(self) -> bool:
        """眼前这一份自上次存之后没改过（表没建时只存进了订单的报价记录也算存过）。"""
        return self.doc is not None and not self.dirty

    def view(self) -> dict:
        """计算明细（按账号等级裁过的销售版）；没有报价时是空的。"""
        if not self.has_quote():
            return {}
        from bll.quote_core import view_of

        return view_of(self.computed.ledger, VIEW, role=self.role)

    def items(self) -> list[dict]:
        """条目那几行（`quote_text.item_row`）。"""
        if not self.has_quote():
            return []
        doc, ledger = self.doc, self.computed.ledger
        confirmed = set(doc.confirmed)
        return [qt.item_row(i, item, ledger.nodes.get(key), confirmed=item.key in confirmed,
                            needs_look=service.needs_look(item))
                for i, (item, key) in enumerate(zip(doc.items, ledger.items), 1)]

    def count_text(self) -> str:
        if self.doc is None or self.computed is None:
            return ""
        return qt.confirm_count_text(*service.confirmed_count(self.doc))

    def total_text(self) -> str:
        return qt.total_text(self.computed.ledger.total) if self.has_quote() else ""

    def warnings_line(self) -> str:
        return qt.warnings_line(self.view(), self.missing_count()) if self.has_quote() else ""

    def last_line(self, config: str) -> str:
        lp = self.last.get(config) if config else None
        return lp.line() if lp is not None else ""

    def config_of(self, key: str) -> str:
        """计算明细里一行（或它下面的格子，`item:<键>:…`）是哪一种玻璃。"""
        if self.doc is None:
            return ""
        k = key.split(":")[1] if key.startswith("item:") and ":" in key else key
        for it in self.doc.items:
            if it.key == k:
                return it.config
        return ""

    # ================================================================ 算

    def set_role(self, role: str) -> None:
        self.role = role or "basic"

    def needs_new_ask(self) -> bool:
        """「新报价」之前要不要先问一句：眼前有一份、改过没存（2026-12-03）。"""
        return self.doc is not None and self.dirty and bool(self.doc.items)

    def clear(self) -> None:
        """没看价权限 / 收起 / 「新报价」：一份都不摆、一个数都不留。之后再往框里放东西就另起一份（`take_items`）。"""
        self.doc = None
        self.computed = None
        self.tables = None
        self.from_box = False
        self.dirty = False
        self.last = {}
        self.kb_pages, self.kb_why = [], ""

    def compute(self, conn, *, reload_tables: bool) -> None:
        if self.doc is None:
            return
        if reload_tables or self.tables is None:
            self.computed = service.compute(conn, self.doc)
            self.tables = self.computed.meta.get("tables")
        else:
            self.computed = service.compute(conn, self.doc, tables=self.tables)

    def load_side(self, conn) -> None:
        """读一次「上次报价」与「相关知识」（同一条连接）；读不出就当没有、记下原因，不拦算价。"""
        from bll.quote import history, knowledge

        self.last = {}
        doc = self.doc
        if doc is not None and doc.customer:
            try:
                self.last = history.last_prices(conn, doc.customer, [i.config for i in doc.items],
                                                exclude_doc_id=doc.id, exclude_order_id=doc.order_id)
            except Exception as exc:  # noqa: BLE001 - 只是参考，读不出不拦
                _log(f"读上次报价失败：{type(exc).__name__}: {exc}")
                self.last = {}
        if doc is None:
            self.kb_pages, self.kb_why = [], ""
            return
        probe = " ".join([doc.title] + [i.config for i in doc.items])
        got = knowledge.load(conn, customer=doc.customer, probe=probe)
        self.kb_pages, self.kb_why = list(got.pages), str(got.why or "")

    def persist_draft(self, conn) -> str:
        """存过的这一份顺手把草稿写回去（下次一开照样在）；没存过的等「存成报价文件」。回空串或原因。"""
        if self.doc is None or self.doc.id is None:
            return ""
        try:
            store.update_doc(conn, self.doc)
        except QuoteStoreUnavailable as exc:
            from bll import errtext

            return errtext.said(exc)
        return ""

    # ================================================================ 开一份

    def set_doc(self, conn, doc: QuoteDoc, *, from_box: bool) -> None:
        self.doc = doc
        self.dirty = doc.id is None
        self.from_box = from_box
        self.tables = None
        self.compute(conn, reload_tables=True)
        self.load_side(conn)

    def open_order(self, conn, order_id: int) -> str:
        """带着一单进门：这一单有报价文件就开最近那一份，没有就照它的料单建一份（先不存）。回空串或原因。"""
        doc_id = store.find_doc_for_order(conn, int(order_id))
        if doc_id is not None:
            ok, said, _files = self.open_doc(conn, doc_id)
            return "" if ok else said
        try:
            doc = service.new_from_order(conn, int(order_id))
        except ValueError as exc:
            from bll import errtext

            return errtext.said(exc)
        self.set_doc(conn, doc, from_box=False)
        return ""

    def open_doc(self, conn, doc_id: int, *, exists=None, where: str = "这台电脑上") -> tuple[bool, str, list[dict]]:
        """打开一份存过的报价文件。回 (开了没有, 一句话, 放得回框里的那几份 [{path, name}])。

        `exists(path)` 判一份原件还在不在（电脑版看这台电脑上的文件，网页版看服务器上的来源）；
        不在的那几份说「原件不在 X：…」。条目照存下来的摆，不重读。"""
        try:
            doc = store.get_doc(conn, int(doc_id))
        except QuoteStoreUnavailable as exc:
            from bll import errtext

            return False, errtext.said(exc), []
        if doc is None:
            return False, qt.DOC_GONE, []
        here = exists or (lambda p: Path(str(p or "")).is_file())
        from_box = doc.order_id is None or bool(doc.source_files or doc.source_text)
        files = [f for f in doc.source_files if here(str(f.get("path") or ""))] if from_box else []
        gone = [str(f.get("name") or Path(str(f.get("path"))).name) for f in doc.source_files
                if not here(str(f.get("path") or ""))]
        self.set_doc(conn, doc, from_box=from_box)
        return True, qt.files_gone_said(gone, where), [{"path": str(f["path"]), "name": str(f.get("name") or "")}
                                                       for f in files]

    # ================================================================ 框里的东西读出来了

    def take_items(self, items, *, paths, names: dict, text: str, title: str, customer: str) -> bool:
        """框里的文件 + 规格读出来的条目交进来。回 False = 收起了（读出来是空的、眼前这一份又没存过）。

        之后调用方开一条连接调 `after_change`（算、读上次报价与相关知识、存过的写回草稿）。"""
        if not items and (self.doc is None or self.doc.id is None):
            self.clear()
            return False
        if self.doc is None or not self.from_box:
            self.doc = service.new_from_items(items, source=qt.source_kind(items), owner="",
                                              title=(title or "").strip() or qt.default_title(paths, names),
                                              customer=(customer or "").strip())
        else:
            service.replace_items(self.doc, items)
        self.dirty = True
        self.from_box = True
        self.doc.source_text = text
        self.doc.source_files = [{"path": p, "name": str(names.get(p) or Path(str(p)).name)} for p in paths]
        self.doc.source_path = paths[0] if paths else ""
        return True

    def after_change(self, conn, *, reload_tables: bool = True) -> str:
        """换了条目 / 客户之后：重算（价目表重读）、读上次报价与相关知识、存过的写回草稿。回空串或写回的原因。"""
        self.compute(conn, reload_tables=reload_tables)
        self.load_side(conn)
        return self.persist_draft(conn)

    # ================================================================ 人点的

    def set_title(self, title: str) -> bool:
        """改名称；没变回 False。"""
        title = (title or "").strip()
        if self.doc is None or not title or title == self.doc.title:
            return False
        self.doc.title = title
        self.dirty = True
        return True

    def set_customer(self, conn, customer: str) -> bool:
        """改客户（价目表按客户挑：重读、重算、上次报价与相关知识重读）；没变回 False。"""
        customer = (customer or "").strip()
        if self.doc is None or customer == self.doc.customer:
            return False
        self.doc.customer = customer
        self.dirty = True
        self.after_change(conn, reload_tables=True)
        return True

    def suppliers(self) -> list[str]:
        """价表里原片价分了哪几家（选用哪家的下拉；没有就不摆那个下拉，2026-12-02）。这一份选着、价表里已经没有的那家也摆着。"""
        from bll.quote_core.prices import suppliers

        got = suppliers(getattr(self.tables, "cost_cells", None))
        chosen = self.doc.raw_supplier if self.doc is not None else ""
        if chosen and chosen not in got:
            got.append(chosen)
        return got

    def set_supplier(self, conn, supplier: str) -> bool:
        """改选用哪家的原片价（重算，不重读价目表）；没变回 False。"""
        supplier = (supplier or "").strip()
        if self.doc is None or supplier == self.doc.raw_supplier:
            return False
        self.doc.raw_supplier = supplier
        self.dirty = True
        self.after_change(conn, reload_tables=False)
        return True

    def take_fields(self, title: str, customer: str) -> None:
        """名称、客户两格写回报价单（存之前）。"""
        if self.doc is None:
            return
        self.doc.title = (title or "").strip() or self.doc.title
        self.doc.customer = (customer or "").strip()

    def set_value(self, conn, key: str, text: str) -> tuple[bool, str]:
        """本单改一格。回 (成没成, 一句话)。成了重算（不重读价目表）、写回草稿。"""
        if self.doc is None or self.computed is None:
            return False, qt.NO_QUOTE
        why = service.set_value(self.doc, self.computed.ledger, key, text, role=self.role)
        if why:
            return False, why
        self.dirty = True
        self.compute(conn, reload_tables=False)
        self.persist_draft(conn)
        node = self.computed.ledger.nodes.get(key)
        return True, qt.value_said(node.name, node.value, node.places) if node is not None else ""

    def reset_value(self, conn, key: str) -> str:
        if self.doc is None or not service.reset_value(self.doc, key):
            return ""
        self.dirty = True
        self.compute(conn, reload_tables=False)
        self.persist_draft(conn)
        return qt.RESET_SAID

    def confirm(self, key: str, yes: bool) -> None:
        if self.doc is not None:
            service.confirm_item(self.doc, key, yes)

    def confirm_all(self) -> None:
        if self.doc is not None:
            for it in self.doc.items:
                service.confirm_item(self.doc, it.key, True)

    def set_whole_item(self, conn, name: str, amount: str) -> str:
        if self.doc is None:
            return qt.NO_QUOTE
        why = service.set_whole_item(self.doc, name, amount)
        if why:
            return why
        self.dirty = True
        self.compute(conn, reload_tables=False)
        self.persist_draft(conn)
        return qt.whole_said(name, amount)

    def ensure_discount(self, conn) -> str:
        """「让价」：还没有这一格就加一格 0（之后界面在计算明细里打开它来改）。回空串或原因。"""
        if self.doc is None:
            return qt.NO_QUOTE
        if self.doc.discount is None and "discount" not in self.doc.overrides:
            why = service.set_discount(self.doc, "0")
            if why:
                return why
            self.dirty = True
            self.compute(conn, reload_tables=False)
        return ""

    def save(self, conn) -> tuple[int | None, str]:
        """存成报价文件（存过的就是新的一版）。回 (版本号, 一句结果)。"""
        if self.doc is None or self.computed is None:
            return None, qt.NO_QUOTE
        version, said = service.save(conn, self.doc, self.computed, role=self.role)
        if version is not None:
            self.dirty = False
        return version, said

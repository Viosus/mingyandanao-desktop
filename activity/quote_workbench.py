"""报价页「报价」那一段：三栏工作台（2026-10-21 独立报价功能 P1）。

样子照用户画的 `docs/明言大脑电脑版ui设计/报价界面.png`：
- **左**：报价单一览；点进一份是它的「批次详情」——每一条（一片 / 一种玻璃）前面一个勾，勾上就是人看过、确认了，
  头上写「M/N 已确认」。图纸、扫描件读出来的数恒要人看（铁律 1），没全确认之前转不了订单。
- **中**：原件——图纸 / PDF / 图片用 `DocViewer` 摆（DWG / DXF 先在后台转成 PDF），粘贴的规格摆原文；
  另一页是「明细」：每一条读成了什么（编号、配置、宽高、数量、孔、缺口、门夹、哪一格是从哪来的）。
- **右**：报价单名字与总报价，下面是「计算明细」树（`ui/widgets/formula_tree.FormulaTree`）：每一个金额点开到底，
  能改的格子直接改，改过的标原值。看法（客户版 / 销售版 / 内部核算）按账号等级给（`quote_core.views`）。

零算价逻辑：算、改、存、转订单全在 `bll/quote/service.py`；这里只摆、只把人点的交过去。
界面上只有名字、数据、结果（铁律 12）：按钮不灰着解释为什么，点了做不成就在提示行说原因。

库连在界面线程上（与报价页其余几段一样，一次几条语句）；改一格只重算、不重读价目表（`_tables` 留着），
换价目表 / 重新算 / 开另一份报价单才重读。读图纸在后台（`upload_tasks.run_task`），DWG 转 PDF 也在后台。
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll import errtext
from bll.quote import service, store
from bll.quote.store import QuoteDoc, QuoteStoreUnavailable
from bll.quote_core import VIEW_ZH, VIEWS, max_view, view_of
from bll.quote_core.num import text as num_text
from bll.widgets.theme import T
from ui.styles.loader import mark_panel, refresh_style, set_btn_role
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.details_table import DetailsTable
from ui.widgets.formula_tree import FormulaTree
from ui.widgets.segmented_tabs import SegmentedTabs
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import name_tip

_ROLE_DOC = Qt.ItemDataRole.UserRole + 1
_ROLE_ITEM = Qt.ItemDataRole.UserRole + 2
_DRAWING_SUFFIXES = (".dwg", ".dxf")
_PREVIEW_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff")


def _log(msg: str) -> None:
    print(f"[quote_workbench] {msg}", file=sys.stderr, flush=True)


class QuoteWorkbench(QFrame):
    """报价那一段。`host` 是报价页（借它的 dialog_parent / go / 提示行 / 当前订单）。"""

    #: 一句结果（报价页写到页面底下那一行）
    said = Signal(str)
    #: 存过一版、转过订单——阶段角标要重算
    changed = Signal()
    #: 明细表右键「问 AI」那一句（报价页转给对话输入框）
    ask_ai = Signal(str)

    def __init__(self, host) -> None:
        super().__init__()
        self._host = host
        self.doc: QuoteDoc | None = None
        self.computed = None
        self._tables = None
        self._role = "basic"
        self._view = "sales"
        self._dirty = False                 # 这一份自上次存版以来改过
        self._showing_version = None        # 看的是存过的哪一版（只读）；None = 当前
        self._preview_task = None
        self._preview_for = ""
        #: 配置 → 这家客户上一次报这种玻璃的那一行（`bll/quote/history.py`；只摆、不套用）
        self._last: dict = {}
        #: 挂着订单的报价单：料单登记的那份能预览的文件 {"id", "name"}（`service.order_source_file`）
        self._order_file: dict | None = None

        mark_panel(self)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.addWidget(self._build_left())
        split.addWidget(self._build_center())
        split.addWidget(self._build_right())
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 1)
        split.setSizes([T.px(240), T.px(420), T.px(460)])
        outer.addWidget(split)
        self._split = split

    # ================================================================ 搭

    def _build_left(self) -> QWidget:
        box = QFrame()
        box.setObjectName("quoteLeft")
        box.setMinimumWidth(T.px(200))
        v = QVBoxLayout(box)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(6)
        self._left = QStackedWidget()

        # --- 一览 ---
        listing = QWidget()
        lv = QVBoxLayout(listing)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(6)
        head = QHBoxLayout()
        cap = QLabel("报价单")
        cap.setProperty("class", "formSectionTitle")
        head.addWidget(cap)
        head.addStretch()
        self._new_btn = QPushButton("新建")
        set_btn_role(self._new_btn, "primary")
        self._new_menu = QMenu(self._new_btn)
        self._act_this_order = self._new_menu.addAction("这一单的料单")
        self._act_this_order.triggered.connect(self._new_from_current_order)
        self._new_menu.addAction("选一单…").triggered.connect(self._new_from_picked_order)
        self._new_menu.addAction("粘贴规格…").triggered.connect(self._new_from_paste)
        self._new_menu.addAction("从图纸…").triggered.connect(self._new_from_drawing_dialog)
        self._new_btn.clicked.connect(self._show_new_menu)
        mark_anchor(self._new_btn, "new")          # 新手引导的锚（config/prompt_tour.md `page:pricing`）
        head.addWidget(self._new_btn)
        lv.addLayout(head)
        self._doc_list = QListWidget()
        self._doc_list.setObjectName("quoteDocList")
        _wrap_list(self._doc_list)
        self._doc_list.itemActivated.connect(self._on_doc_activated)
        self._doc_list.itemClicked.connect(self._on_doc_activated)
        lv.addWidget(self._doc_list, 1)
        self._left.addWidget(listing)

        # --- 批次详情 ---
        detail = QWidget()
        dv = QVBoxLayout(detail)
        dv.setContentsMargins(0, 0, 0, 0)
        dv.setSpacing(6)
        dh = QHBoxLayout()
        from ui.widgets.arrow_marks import arrow_icon
        back = QPushButton()
        back.setObjectName("quoteBack")
        back.setIcon(arrow_icon("left"))
        set_btn_role(back, "ghost")
        name_tip(back, "返回")
        back.clicked.connect(self.show_listing)
        dh.addWidget(back)
        cap2 = QLabel("批次详情")
        cap2.setProperty("class", "formSectionTitle")
        dh.addWidget(cap2)
        dh.addStretch()
        self._confirm_count = QLabel("")
        self._confirm_count.setObjectName("quoteConfirmCount")
        dh.addWidget(self._confirm_count)
        dv.addLayout(dh)
        self._item_list = QListWidget()
        self._item_list.setObjectName("quoteItemList")
        _wrap_list(self._item_list)
        self._item_list.itemChanged.connect(self._on_item_checked)
        self._item_list.currentRowChanged.connect(self._on_item_row)
        dv.addWidget(self._item_list, 1)
        all_ok = QPushButton("全部确认")
        set_btn_role(all_ok, "ghost")
        all_ok.clicked.connect(self._confirm_all)
        dv.addWidget(all_ok)
        self._left.addWidget(detail)
        v.addWidget(self._left, 1)
        mark_anchor(self._left, "items")
        return box

    def _build_center(self) -> QWidget:
        box = QFrame()
        box.setObjectName("quoteCenter")
        v = QVBoxLayout(box)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(6)
        self._center_tabs = SegmentedTabs([("source", "原件"), ("rows", "明细"), ("knowledge", "相关知识")])
        self._center_tabs.picked.connect(self._show_center)
        v.addWidget(self._center_tabs, 0, Qt.AlignmentFlag.AlignLeft)
        self._center = QStackedWidget()

        self._rows = DetailsTable(0, 9)
        self._rows.setObjectName("quoteRows")
        self._rows.setHorizontalHeaderLabels(("编号", "配置", "宽", "高", "数量", "孔", "缺口", "门夹", "来源"))
        self._rows.set_key_columns(0, 1)
        self._rows.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._rows.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._rows.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        # 每张表都有右键菜单（复制、全选、问 AI）；这几行的来历在「原件」里看，所以不摆「打开所属文件」
        _menu = install_row_menu(self._rows, kind="quote_row", label="报价明细", row_getter=self._row_of)
        _menu.ask_ai.connect(self.ask_ai)
        self._center.addWidget(self._rows)

        from ui.widgets.doc_viewer import DocViewer
        self._viewer = DocViewer(tools=("pages", "zoom"))
        self._viewer.setObjectName("quoteSourceViewer")
        self._center.addWidget(self._viewer)

        self._source_text = QPlainTextEdit()
        self._source_text.setObjectName("quoteSourceText")
        self._source_text.setReadOnly(True)
        self._center.addWidget(self._source_text)

        self._source_note = QLabel("")
        self._source_note.setObjectName("quoteSourceNote")
        self._source_note.setWordWrap(True)
        self._center.addWidget(self._source_note)

        self._knowledge = self._build_knowledge()
        self._center.addWidget(self._knowledge)
        v.addWidget(self._center, 1)
        return box

    def _build_knowledge(self) -> QWidget:
        """「相关知识」（2026-10-22）：公司知识里标了用在报价上的页（`bll/quote/knowledge.py`）。
        上面列标题，下面摆选中那一页的正文；只读，不动任何一块钱。"""
        box = QWidget()
        box.setObjectName("quoteKnowledge")
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        self._kb_pages: list = []
        self._kb_empty = QLabel("")
        self._kb_empty.setObjectName("quoteKnowledgeEmpty")
        self._kb_empty.setWordWrap(True)
        v.addWidget(self._kb_empty)
        self._kb_split = QSplitter(Qt.Orientation.Vertical)
        self._kb_list = QListWidget()
        self._kb_list.setObjectName("quoteKnowledgeList")
        _wrap_list(self._kb_list)
        self._kb_list.currentRowChanged.connect(self._show_kb_page)
        self._kb_body = QPlainTextEdit()
        self._kb_body.setObjectName("quoteKnowledgeBody")
        self._kb_body.setReadOnly(True)
        self._kb_split.addWidget(self._kb_list)
        self._kb_split.addWidget(self._kb_body)
        self._kb_split.setStretchFactor(0, 1)
        self._kb_split.setStretchFactor(1, 3)
        v.addWidget(self._kb_split, 1)
        self._fill_knowledge("")
        return box

    def _build_right(self) -> QWidget:
        box = QFrame()
        box.setObjectName("quoteRight")
        box.setMinimumWidth(T.px(340))
        v = QVBoxLayout(box)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(6)
        head = QHBoxLayout()
        self._title = QLabel("")
        self._title.setObjectName("quoteTitle")
        self._title.setProperty("class", "formSectionTitle")
        self._title.setWordWrap(True)
        head.addWidget(self._title, 1)
        self._total = QLabel("")
        self._total.setObjectName("quoteTotal")
        head.addWidget(self._total, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        v.addLayout(head)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self._views = SegmentedTabs([(k, VIEW_ZH[k]) for k in VIEWS])
        self._views.picked.connect(self._on_view_picked)
        bar.addWidget(self._views)
        bar.addStretch()
        self._version_box = QComboBox()
        self._version_box.setObjectName("quoteVersions")
        name_tip(self._version_box, "版本")
        self._version_box.currentIndexChanged.connect(self._on_version_picked)
        bar.addWidget(self._version_box)
        v.addLayout(bar)

        acts = QHBoxLayout()
        acts.setSpacing(6)
        self._whole_btn = QPushButton("整单项")
        set_btn_role(self._whole_btn, "ghost")
        self._whole_btn.clicked.connect(self._add_whole_item)
        acts.addWidget(self._whole_btn)
        self._discount_btn = QPushButton("让价")
        set_btn_role(self._discount_btn, "ghost")
        self._discount_btn.clicked.connect(self._set_discount)
        acts.addWidget(self._discount_btn)
        self._recalc_btn = QPushButton("重新算")
        set_btn_role(self._recalc_btn, "ghost")
        self._recalc_btn.clicked.connect(lambda: self.recompute(reload_tables=True, said="已重新算。"))
        acts.addWidget(self._recalc_btn)
        acts.addStretch()
        self._to_order_btn = QPushButton("转成订单")
        set_btn_role(self._to_order_btn, "outline")
        self._to_order_btn.clicked.connect(self._to_order)
        acts.addWidget(self._to_order_btn)
        self._save_btn = QPushButton("存一版")
        set_btn_role(self._save_btn, "primary")
        self._save_btn.clicked.connect(self.save)
        acts.addWidget(self._save_btn)
        v.addLayout(acts)

        self._tree = FormulaTree()
        self._tree.setObjectName("quoteTree")
        self._tree.value_edited.connect(self._on_value_edited)
        self._tree.value_reset.connect(self._on_value_reset)
        self._tree.node_selected.connect(self._on_node_selected)
        mark_anchor(self._tree, "tree")
        v.addWidget(self._tree, 1)

        # 选中一行时，这家客户上一次报这种玻璃的原值（只摆出来，不套用；没有就藏着）
        self._last_label = QLabel("")
        self._last_label.setObjectName("quoteLastPrice")
        self._last_label.setWordWrap(True)
        self._last_label.hide()
        v.addWidget(self._last_label)

        self._warnings = QLabel("")
        self._warnings.setObjectName("quoteWarnings")
        self._warnings.setProperty("tone", "warn")
        self._warnings.setWordWrap(True)
        v.addWidget(self._warnings)
        return box

    # ================================================================ 对外

    def set_role(self, role: str) -> None:
        """账号等级变了（或进页）：看法只给到这个等级能看的那一种。"""
        self._role = role or "basic"
        top = max_view(self._role)
        allowed = VIEWS[: VIEWS.index(top) + 1]
        for k, btn in self._views.buttons.items():
            btn.setVisible(k in allowed)
        if self._view not in allowed:
            self._view = top
        self._views.set_current(self._view)

    def has_quote(self) -> bool:
        return self.doc is not None and self.computed is not None

    def missing_count(self) -> int:
        return len(self.computed.ledger.missing_items()) if self.computed is not None else 0

    def is_saved(self) -> bool:
        """眼前这一份自上次「存一版」之后没改过（表没建时只存进了订单的报价记录也算存过）。"""
        return self.doc is not None and not self._dirty

    def clear(self) -> None:
        """没看价权限：一份都不摆、一个数都不留。"""
        self.doc = None
        self.computed = None
        self._tables = None
        self._preview_for = ""
        self._doc_list.clear()
        self._item_list.clear()
        self._rows.setRowCount(0)
        self._confirm_count.setText("")
        self._source_text.clear()
        self._viewer.clear()
        self._last = {}
        self._last_label.hide()
        self._kb_pages = []
        self._fill_knowledge("")
        self._left.setCurrentIndex(0)
        self._render()

    def reload_list(self, conn) -> None:
        """左边一览重读（表没建时只摆当前这一份）。"""
        self._doc_list.blockSignals(True)
        self._doc_list.clear()
        rows: list[dict] = []
        try:
            rows = store.list_docs(conn)
        except QuoteStoreUnavailable as exc:
            self.said.emit(errtext.said(exc))
        current = self.doc
        if current is not None and current.id is None:
            self._add_doc_row({"id": None, "title": current.title, "customer": current.customer}, unsaved=True)
        for r in rows:
            self._add_doc_row(r)
        self._doc_list.blockSignals(False)

    def _add_doc_row(self, r: dict, *, unsaved: bool = False) -> None:
        bits = [str(r.get("customer") or "")]
        if unsaved:
            bits.append("没存")
        else:
            if r.get("version"):
                bits.append(f"第 {r['version']} 版")
            if r.get("total_amount") is not None:
                bits.append(num_text(_dec(r["total_amount"]), 2, group=True))
            elif r.get("version"):
                bits.append("算不出")
            if r.get("items"):
                bits.append(f"{r.get('confirmed') or 0}/{r['items']} 已确认")
        item = QListWidgetItem(f"{r.get('title') or '报价单'}\n" + "  ".join(b for b in bits if b))
        item.setData(_ROLE_DOC, r.get("id"))
        self._doc_list.addItem(item)
        _fit_rows(self._doc_list)

    def open_order(self, conn, order_id: int) -> None:
        """进页时带着一单：这一单有报价单就开最近那一份，没有就照它的料单建一份（先不存）。"""
        doc_id = store.find_doc_for_order(conn, int(order_id))
        if doc_id is not None:
            self.open_doc(conn, doc_id)
            return
        try:
            doc = service.new_from_order(conn, int(order_id))
        except ValueError as exc:
            self.said.emit(errtext.said(exc))
            return
        self._set_doc(conn, doc)

    def open_doc(self, conn, doc_id: int) -> None:
        try:
            doc = store.get_doc(conn, int(doc_id))
        except QuoteStoreUnavailable as exc:
            self.said.emit(errtext.said(exc))
            return
        if doc is None:
            self.said.emit("这份报价单已经不在了。")
            return
        self._set_doc(conn, doc)

    def _set_doc(self, conn, doc: QuoteDoc) -> None:
        self.doc = doc
        self._dirty = doc.id is None
        self._showing_version = None
        self._tables = None
        self._compute(conn, reload_tables=True)
        self._load_last(conn)
        self._load_knowledge(conn)
        self._order_file = None
        if doc.order_id is not None and not doc.source_path and not doc.source_text.strip():
            try:
                self._order_file = service.order_source_file(conn, int(doc.order_id))
            except Exception as exc:  # noqa: BLE001 - 摆不出原件不拦开单，「明细」照摆
                _log(f"找这一单的原件失败：{type(exc).__name__}: {exc}")
        self._fill_versions(conn)
        self._left.setCurrentIndex(1)
        self._show_source()
        self.reload_list(conn)
        self._render()

    def show_listing(self) -> None:
        self._left.setCurrentIndex(0)

    def set_book(self, book_id) -> None:
        """报价页头上换了价目表：这一份按它算（None = 按客户 / 订单自己挑）。"""
        if self.doc is None:
            return
        self.doc.price_book_id = book_id
        self._dirty = True
        self.recompute(reload_tables=True)

    def recompute(self, *, reload_tables: bool = False, said: str = "") -> None:
        if self.doc is None:
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            self._compute(conn, reload_tables=reload_tables)
        finally:
            conn.close()
        self._render()
        if said:
            self.said.emit(said)

    def save(self) -> str:
        """存一版。返回一句结果（也写到提示行）。"""
        if self.doc is None or self.computed is None:
            said = "还没有报价单。"
            self.said.emit(said)
            return said
        conn = self._connect()
        if conn is None:
            return "打不开数据库。"
        try:
            version, said = service.save(conn, self.doc, self.computed, role=self._role)
            if version is not None:
                self._dirty = False
                self._fill_versions(conn)
                self.reload_list(conn)
        finally:
            conn.close()
        self.said.emit(said)
        if version is not None:
            self.changed.emit()
        return said

    # ================================================================ 算与摆

    def _connect(self):
        from bll.store import db
        try:
            return db.connect()
        except OSError as exc:
            self.said.emit(f"打不开数据库：{errtext.said(exc)}")
            return None

    def _compute(self, conn, *, reload_tables: bool) -> None:
        if reload_tables or self._tables is None:
            self.computed = service.compute(conn, self.doc)
            self._tables = self.computed.meta.get("tables")
        else:
            self.computed = service.compute(conn, self.doc, tables=self._tables)

    def _render(self) -> None:
        doc, c = self.doc, self.computed
        if doc is None or c is None:
            self._title.setText("")
            self._total.setText("")
            self._tree.set_view({})
            self._warnings.setText("")
            return
        ledger = c.ledger
        role = self._role
        if self._showing_version is not None:
            ledger = self._showing_version
            role = ""                        # 存过的版本只看不改
        view = view_of(ledger, self._view, role=role)
        self._tree.set_view(view)
        self._title.setText(doc.title or "报价单")
        total = ledger.total
        self._total.setText(f"{num_text(total, 2, group=True)} 元" if total is not None else "算不出")
        self._total.setProperty("tone", "" if total is not None else "warn")
        refresh_style(self._total)
        warn = list(view.get("warnings") or [])
        n_missing = len(ledger.missing_items())
        if n_missing:
            warn.insert(0, f"{n_missing} 行算不出价")
        self._warnings.setText("；".join(warn))
        self._fill_items()
        self._fill_rows()
        editable = self._showing_version is None
        for btn in (self._whole_btn, self._discount_btn, self._recalc_btn, self._save_btn, self._to_order_btn):
            btn.setEnabled(editable)

    def _fill_items(self) -> None:
        doc = self.doc
        self._item_list.blockSignals(True)
        current = self._item_list.currentRow()
        self._item_list.clear()
        ledger = self.computed.ledger
        confirmed = set(doc.confirmed)
        for i, (item, key) in enumerate(zip(doc.items, ledger.items), 1):
            node = ledger.nodes.get(key)
            size = ""
            if item.width_mm is not None and item.height_mm is not None:
                size = f"{num_text(item.width_mm)}×{num_text(item.height_mm)}"
            qty = f"×{item.qty}" if item.qty else ""
            amount = (num_text(node.display(), 2, group=True) if node is not None and node.value is not None
                      else "算不出")
            label = f"{item.label(i)}  {item.config}\n{size}{qty}  {amount}"
            row = QListWidgetItem(label)
            row.setData(_ROLE_ITEM, item.key)
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            row.setCheckState(Qt.CheckState.Checked if item.key in confirmed else Qt.CheckState.Unchecked)
            self._item_list.addItem(row)
        if 0 <= current < self._item_list.count():
            self._item_list.setCurrentRow(current)
        self._item_list.blockSignals(False)
        _fit_rows(self._item_list)
        # 选中的那一行是静默放回去的（信号屏蔽着），「上次报价」那一行照它重摆一次
        row = self._item_list.currentRow()
        self._show_last(doc.items[row].config if 0 <= row < len(doc.items) else "")
        done, total = service.confirmed_count(doc)
        self._confirm_count.setText(f"{done}/{total} 已确认")

    def _fill_rows(self) -> None:
        items = self.doc.items
        self._rows.setRowCount(len(items))
        for r, it in enumerate(items):
            src = it.source.label if it.source else ""
            cells = (it.glass_no, it.config, _n(it.width_mm), _n(it.height_mm), _n(it.qty), _n(it.holes),
                     _n(it.notches), _n(it.clamps), src)
            for c, value in enumerate(cells):
                self._rows.setItem(r, c, QTableWidgetItem(str(value)))
        self._rows.fit_columns()

    def _row_of(self, row: int) -> dict | None:
        """明细表第 `row` 行给右键菜单的那份行缓存（复制、问 AI 用；没有这一行回 None）。"""
        doc = getattr(self, "doc", None)
        items = doc.items if doc is not None else []
        if not 0 <= row < len(items):
            return None
        it = items[row]
        return {"glass_no": it.glass_no, "product_config": it.config}

    def _fill_versions(self, conn) -> None:
        self._version_box.blockSignals(True)
        self._version_box.clear()
        self._version_box.addItem("当前", None)
        if self.doc is not None and self.doc.id is not None:
            try:
                for v in store.list_versions(conn, int(self.doc.id)):
                    amount = "算不出" if v.get("total_amount") is None else num_text(_dec(v["total_amount"]), 2, group=True)
                    self._version_box.addItem(f"第 {v['version']} 版  {amount}", int(v["id"]))
            except QuoteStoreUnavailable:
                pass
        self._version_box.setCurrentIndex(0)
        self._version_box.blockSignals(False)
        self._showing_version = None

    # ================================================================ 原件

    def _show_source(self) -> None:
        doc = self.doc
        path = Path(doc.source_path) if doc is not None and doc.source_path else None
        has_text = doc is not None and bool(doc.source_text.strip())
        has_file = path is not None and path.is_file()
        stored = self._order_file if path is None and not has_text else None
        self._center_tabs.buttons["source"].setVisible(has_text or path is not None or stored is not None)
        if stored is not None:
            self._center_tabs.set_current("source")
            self._fetch_order_file(stored)
            return
        if has_text:
            self._source_text.setPlainText(doc.source_text)
            self._center.setCurrentWidget(self._source_text)
            self._center_tabs.set_current("source")
            return
        if path is None:
            self._center.setCurrentWidget(self._rows)
            self._center_tabs.set_current("rows")
            return
        self._center_tabs.set_current("source")
        if not has_file:
            self._source_note.setText(f"原件不在这台电脑上：{path.name}")
            self._center.setCurrentWidget(self._source_note)
            return
        suffix = path.suffix.lower()
        if suffix in _DRAWING_SUFFIXES:
            self._preview_drawing(path)
            return
        self._load_preview(path)

    def _fetch_order_file(self, stored: dict) -> None:
        """料单那份文件按库里的编号取回来（后台，云端为真；同资源页预览那一条 `file_fetch.fetch_then`）。"""
        from activity.file_fetch import fetch_then

        want = f"file:{stored['id']}"
        self._preview_for = want

        def show(text: str) -> None:
            if self._preview_for == want:
                self._source_note.setText(text)
                self._center.setCurrentWidget(self._source_note)

        def ready(path, _note, _extra):
            if self._preview_for != want:
                return ""                  # 已经换了一份报价单
            p = Path(path)
            if p.suffix.lower() in _DRAWING_SUFFIXES:
                self._preview_drawing(p)       # 它自己把 _preview_for 换成本机这份的路径，转完按它认
            else:
                self._load_preview(p)
            return ""

        fetch_then(self._host, int(stored["id"]), ready, say=show, name=str(stored.get("name") or ""))

    def _load_preview(self, path: Path) -> None:
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            ok, why = self._viewer.set_pdf(str(path))
        else:
            ok, why = self._viewer.set_image_path(str(path))
        if ok:
            self._center.setCurrentWidget(self._viewer)
        else:
            self._source_note.setText(why or f"预览不了：{path.name}")
            self._center.setCurrentWidget(self._source_note)

    def _preview_drawing(self, path: Path) -> None:
        """DWG / DXF 先在后台转成 PDF 再摆（转一份大图要几秒到几十秒）。"""
        from activity import upload_tasks
        from bll.config import data_path

        self._preview_for = str(path)
        self._source_note.setText(f"正在转换：{path.name}")
        self._center.setCurrentWidget(self._source_note)
        stat = path.stat()
        out = Path(data_path("cache", "quote_preview")) / f"{path.stem}_{int(stat.st_mtime)}_{stat.st_size}.pdf"

        def job(_conn, _report):
            if out.is_file():
                return str(out), "", True
            from bll.dwg.to_pdf import render_pdf
            out.parent.mkdir(parents=True, exist_ok=True)
            res = render_pdf(path, out)
            return (res.path if res.ok else ""), (res.note or ""), bool(res.ok)

        def done(result, why, ok):
            if self._preview_for != str(path):
                return                      # 已经换了一份报价单
            if ok and result:
                self._load_preview(Path(result))
            else:
                self._source_note.setText(why or f"图纸转不成 PDF：{path.name}")
                self._center.setCurrentWidget(self._source_note)

        self._preview_task = upload_tasks.run_task(self._host, job, label="正在转换图纸", on_done=done,
                                                   transfer=False, ask_on_quit=False)

    def _show_center(self, key: str) -> None:
        if key == "rows":
            self._center.setCurrentWidget(self._rows)
        elif key == "knowledge":
            self._center.setCurrentWidget(self._knowledge)
        else:
            self._show_source()

    # ================================================================ 人点的

    def _show_new_menu(self) -> None:
        self._act_this_order.setEnabled(getattr(self._host, "_order_id", None) is not None)
        self._new_menu.exec(self._new_btn.mapToGlobal(self._new_btn.rect().bottomLeft()))

    def _new_from_current_order(self) -> None:
        oid = getattr(self._host, "_order_id", None)
        if oid is None:
            self.said.emit("没有当前订单。")
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            try:
                doc = service.new_from_order(conn, int(oid))
            except ValueError as exc:
                self.said.emit(errtext.said(exc))
                return
            self._set_doc(conn, doc)
        finally:
            conn.close()
        self.said.emit(f"已照这一单的料单建了报价单，{len(self.doc.items)} 行。")

    def _new_from_picked_order(self) -> None:
        if not getattr(self._host, "_exec_dialogs", True):
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            from bll.store import order_ops
            from ui.widgets.order_picker_dialog import OrderPickerDialog

            orders = order_ops.orders_for_selector(conn, [])
            dlg = OrderPickerDialog(orders, self._host.dialog_parent(), title="报价 · 选一单", confirm_text="照这一单报价")
            if not dlg.exec():
                return
            chosen = dlg.chosen() or {}
            try:
                oid = int(chosen["id"])
            except (KeyError, TypeError, ValueError):
                self.said.emit("挑中的这一单没有带出编号。")
                return
            try:
                doc = service.new_from_order(conn, oid)
            except ValueError as exc:
                self.said.emit(errtext.said(exc))
                return
            self._set_doc(conn, doc)
        finally:
            conn.close()
        self.said.emit(f"已照这一单的料单建了报价单，{len(self.doc.items)} 行。")

    def _new_from_paste(self) -> None:
        if not getattr(self._host, "_exec_dialogs", True):
            return
        from ui.widgets.quote_dialogs import PasteSpecDialog

        dlg = PasteSpecDialog(self._host.dialog_parent())
        if not dlg.exec():
            return
        customer, title, text = dlg.values()
        self.new_from_text(text, customer=customer, title=title)

    def new_from_text(self, text: str, *, customer: str = "", title: str = "") -> str:
        """粘贴的规格建一份报价单（先不存）。返回一句结果。"""
        from bll.quote.inputs import parse_pasted

        items, problems = parse_pasted(text)
        if not items:
            said = "没读出一行规格。" + ("；".join(problems[:3]) if problems else "")
            self.said.emit(said)
            return said
        doc = service.new_from_items(items, source="paste", title=title or "粘贴的规格", customer=customer)
        doc.source_text = text
        conn = self._connect()
        if conn is None:
            return "打不开数据库。"
        try:
            self._set_doc(conn, doc)
        finally:
            conn.close()
        said = f"读出 {len(items)} 行。" + (("；".join(problems[:3]) + ("……" if len(problems) > 3 else "")) if problems else "")
        self.said.emit(said)
        return said

    def _new_from_drawing_dialog(self) -> None:
        if not getattr(self._host, "_exec_dialogs", True):
            return
        path, _ = QFileDialog.getOpenFileName(self._host.dialog_parent(), "从图纸", "", "图纸 (*.dwg *.dxf)")
        if path:
            self.new_from_drawing(path)

    def new_from_drawing(self, path: str) -> None:
        """读一份图纸建报价单（后台读，读完开出来）。"""
        from activity import upload_tasks

        p = Path(path)

        def job(_conn, _report):
            from bll.quote.inputs import items_from_drawing
            items, problems = items_from_drawing(str(p))
            return (items, problems), "", bool(items)

        def done(result, why, ok):
            if not ok:
                items, problems = (result if isinstance(result, tuple) else ([], [why]))
                self.said.emit("；".join(problems[:3]) or why or f"图纸「{p.name}」上没读出玻璃。")
                return
            items, problems = result
            doc = service.new_from_items(items, source="drawing", title=p.stem)
            doc.source_path = str(p)
            conn = self._connect()
            if conn is None:
                return
            try:
                self._set_doc(conn, doc)
            finally:
                conn.close()
            tail = ("；" + "；".join(problems[:3]) + ("……" if len(problems) > 3 else "")) if problems else ""
            self.said.emit(f"图纸上读出 {len(items)} 行{tail}")

        self.said.emit(f"正在读图纸：{p.name}")
        upload_tasks.run_task(self._host, job, label="正在读图纸", on_done=done, transfer=False, ask_on_quit=False)

    def _on_doc_activated(self, item: QListWidgetItem) -> None:
        doc_id = item.data(_ROLE_DOC)
        if doc_id is None:
            if self.doc is not None:
                self._left.setCurrentIndex(1)
            return
        if self.doc is not None and self.doc.id == doc_id:
            self._left.setCurrentIndex(1)
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            self.open_doc(conn, int(doc_id))
        finally:
            conn.close()

    def _on_view_picked(self, key: str) -> None:
        self._view = key
        self._render()

    def _on_version_picked(self, index: int) -> None:
        vid = self._version_box.itemData(index)
        if vid is None:
            self._showing_version = None
            self._render()
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            got = store.load_version(conn, int(vid))
        except QuoteStoreUnavailable as exc:
            self.said.emit(errtext.said(exc))
            return
        finally:
            conn.close()
        if got is None:
            self.said.emit("这一版已经不在了。")
            return
        self._showing_version = got[0]
        self._render()

    def _persist_draft(self) -> None:
        """改了本单改动 / 确认：这份报价单存过就顺手把草稿写回去（下次一开照样在）；没存过的等「存一版」。"""
        if self.doc is None or self.doc.id is None:
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            store.update_doc(conn, self.doc)
        except QuoteStoreUnavailable as exc:
            self.said.emit(errtext.said(exc))
        finally:
            conn.close()

    def _on_value_edited(self, key: str, text: str) -> None:
        if self.doc is None or self.computed is None:
            return
        why = service.set_value(self.doc, self.computed.ledger, key, text, role=self._role)
        if why:
            self.said.emit(why)
            self._render()
            return
        self._dirty = True
        self.recompute()
        self._persist_draft()
        node = self.computed.ledger.nodes.get(key)
        if node is not None:
            self.said.emit(f"「{node.name}」改成 {num_text(node.value, node.places)}。")

    def _on_value_reset(self, key: str) -> None:
        if self.doc is None:
            return
        if service.reset_value(self.doc, key):
            self._dirty = True
            self.recompute()
            self._persist_draft()
            self.said.emit("已恢复原值。")

    def _on_item_checked(self, row: QListWidgetItem) -> None:
        if self.doc is None:
            return
        key = row.data(_ROLE_ITEM)
        service.confirm_item(self.doc, str(key), row.checkState() == Qt.CheckState.Checked)
        done, total = service.confirmed_count(self.doc)
        self._confirm_count.setText(f"{done}/{total} 已确认")
        self._persist_draft()

    def _confirm_all(self) -> None:
        if self.doc is None:
            return
        for it in self.doc.items:
            service.confirm_item(self.doc, it.key, True)
        self._fill_items()
        self._persist_draft()

    def _on_item_row(self, row: int) -> None:
        if 0 <= row < self._rows.rowCount():
            self._rows.selectRow(row)
        items = self.doc.items if self.doc is not None else []
        self._show_last(items[row].config if 0 <= row < len(items) else "")

    def _on_node_selected(self, key: str) -> None:
        """树上选中的是某一行（或它下面的格子）：摆那一行的「上次」。"""
        if self.doc is None or not key.startswith("item:"):
            return
        k = key.split(":")[1]
        for it in self.doc.items:
            if it.key == k:
                self._show_last(it.config)
                return

    def _load_last(self, conn) -> None:
        """开一份报价单时读一次「上次报价」（一两条查询）；读不出就当没有，不拦开单。"""
        from bll.quote import history

        self._last = {}
        self._last_label.hide()
        doc = self.doc
        if doc is None or not doc.customer:
            return
        try:
            self._last = history.last_prices(conn, doc.customer, [i.config for i in doc.items],
                                             exclude_doc_id=doc.id, exclude_order_id=doc.order_id)
        except Exception as exc:  # noqa: BLE001 - 只是参考，读不出不拦
            _log(f"读上次报价失败：{type(exc).__name__}: {exc}")
            self._last = {}

    def _show_last(self, config: str) -> None:
        lp = self._last.get(config) if config else None
        self._last_label.setText(lp.line() if lp is not None else "")
        self._last_label.setVisible(lp is not None)

    def _load_knowledge(self, conn) -> None:
        """开一份报价单时读一次「相关知识」（与「上次报价」同一条连接）；读不出就说为什么，不拦开单。"""
        from bll.quote import knowledge

        doc = self.doc
        if doc is None:
            self._kb_pages = []
            self._fill_knowledge("")
            return
        probe = " ".join([doc.title] + [i.config for i in doc.items])
        got = knowledge.load(conn, customer=doc.customer, probe=probe)
        self._kb_pages = got.pages
        self._fill_knowledge(got.why)

    def _fill_knowledge(self, why: str) -> None:
        from bll.knowledge.model import KIND_ZH
        from bll.quote.knowledge import is_customer_page

        pages = self._kb_pages
        n = len(pages)
        self._center_tabs.buttons["knowledge"].setText(f"相关知识（{n}）" if n else "相关知识")
        self._kb_list.blockSignals(True)
        self._kb_list.clear()
        for page in pages:
            bits = [page.title]
            if is_customer_page(page):
                bits.append("（这家客户）")
            if page.kind == "reference":
                bits.append(f"（{KIND_ZH['reference']}）")
            self._kb_list.addItem(QListWidgetItem("".join(bits)))
        self._kb_list.blockSignals(False)
        _fit_rows(self._kb_list)
        # 空 ≠ 没读成：读不出来时说原因，读成了而没有才说「没有」
        self._kb_empty.setText("" if n else (why or "没有用在报价上的公司知识。"))
        self._kb_empty.setVisible(not n)
        self._kb_split.setVisible(bool(n))
        if n:
            self._kb_list.setCurrentRow(0)
            self._show_kb_page(0)
        else:
            self._kb_body.clear()

    def _show_kb_page(self, row: int) -> None:
        pages = self._kb_pages
        self._kb_body.setPlainText(pages[row].body if 0 <= row < len(pages) else "")

    def _add_whole_item(self) -> None:
        if self.doc is None or not getattr(self._host, "_exec_dialogs", True):
            return
        from ui.widgets.quote_dialogs import WholeItemDialog

        dlg = WholeItemDialog(self._host.dialog_parent())
        if not dlg.exec():
            return
        name, amount = dlg.values()
        self.set_whole_item(name, amount)

    def set_whole_item(self, name: str, amount: str) -> str:
        why = service.set_whole_item(self.doc, name, amount)
        if why:
            self.said.emit(why)
            return why
        self._dirty = True
        self.recompute()
        self._persist_draft()
        said = f"整单项「{name}」{'删了' if not amount else '已记上'}。"
        self.said.emit(said)
        return said

    def _set_discount(self) -> None:
        """「让价」：还没有这一格就加一格 0，然后在计算明细里直接打开它来改。"""
        if self.doc is None:
            return
        if self.doc.discount is None and "discount" not in self.doc.overrides:
            if self.set_discount("0"):
                return
        self._tree.edit_key("discount")

    def set_discount(self, amount) -> str:
        """让价：本单的一格，加进计算明细之后直接在树上改。"""
        why = service.set_discount(self.doc, amount)
        if why:
            self.said.emit(why)
            return why
        self._dirty = True
        self.recompute()
        self._persist_draft()
        return ""

    def _to_order(self) -> None:
        if self.doc is None or self.computed is None:
            return
        conn = self._connect()
        if conn is None:
            return
        try:
            oid, said = service.to_order(conn, self.doc, self.computed, role=self._role)
            if oid is not None:
                self.reload_list(conn)
        finally:
            conn.close()
        self.said.emit(said)
        if oid is not None:
            self.changed.emit()

    def shutdown(self) -> None:
        """关窗前把预览的渲染线程停下（`DocViewer.shutdown`，同核对页那几处）。"""
        try:
            self._viewer.shutdown()
        except Exception as exc:  # noqa: BLE001 - 收尾绝不抛
            _log(f"停预览失败：{exc!r}")


class _RowFitter(QObject):
    """清单宽度一变就按新宽度重算每一行的高（QListWidget 在列表模式下折行时不自己重算行高，
    长配置第二行会被截成「化…」；离屏截图实见）。"""

    def __init__(self, lst: QListWidget) -> None:
        super().__init__(lst)
        self._lst = lst

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Resize:
            _fit_rows(self._lst)
        return False


def _wrap_list(lst: QListWidget) -> None:
    """左边两张清单：长配置折行，不横着滚（一行一种玻璃，横着滚就看不见小计）。"""
    lst.setWordWrap(True)
    lst.setTextElideMode(Qt.TextElideMode.ElideNone)
    lst.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    lst.viewport().installEventFilter(_RowFitter(lst))


def _fit_rows(lst: QListWidget) -> None:
    """按清单现在的宽度给每一行定高（字折几行就多高，外加上下各 6 像素，同 QSS 里那一格的 padding）。"""
    width = max(40, lst.viewport().width() - 2 * 4 - 28)     # 左右 padding 与勾选框那一截
    fm = QFontMetrics(lst.font())
    for i in range(lst.count()):
        item = lst.item(i)
        rect = fm.boundingRect(QRect(0, 0, width, 100000), int(Qt.TextFlag.TextWordWrap), item.text())
        item.setSizeHint(QSize(width, rect.height() + 2 * 6 + 2))


def _dec(value):
    from bll.quote_core.num import D
    return D(value)


def _n(value) -> str:
    if value is None:
        return ""
    if isinstance(value, int):
        return str(value)
    return num_text(_dec(value))

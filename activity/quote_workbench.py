"""报价页「报价」那一段：放图纸和规格进去，直接出价格和价格明细（2026-10-22 报价页收成两块，照整理页的样子）。

用户 2026-10-22：「现在的报价界面太复杂，用户用起来只有两个板块，一个是把图纸和规格放进去然后直出价格和价格明细，
一个是报价文件管理界面」「报价界面的设计参考整理界面」；要留的：在明细上直接改数、存成报价文件、逐条「已确认」才能存。

三个框并排（4:3:4，同整理页 `format_activity._build_convert_tab`）：
- **要报价的文件**：`CheckDropBox`（与整理页同一个控件）收图纸（DWG / DXF）、Excel 料单、文本文件，也收资源页拖来的
  库里的文件（按编号在后台取回）；框底下「规格」小框写几行规格。**没有「确认」键**：框里的东西一变就读一遍、算一遍
  （文件当场，规格停笔 0.8 秒）。读法只在 `bll/quote/inputs.items_from_sources`（零模型，铁律 1）。
- **条目**：客户一格（改了重算：价目表按客户挑），每一条一个勾、头上「N/M 已确认」、底下「全部确认」。
  每一格都写在原件上的条目一建就勾上（`service.auto_confirm`），要人勾的只剩图纸上程序数出来的。
- **价格**：名称一格 + 总报价；计算明细树（`FormulaTree`，双击改数、改过标原值、右键恢复）；选中一条时那一行「上次报价」
  （只摆不套用）；「让价」「整单项」「相关知识（N）」「存成报价文件」。看法固定销售版（公式 + 来源）。

存：没全部确认存不下（`service.save` 一处拦）。存过的再改，存下来是新的一版（版本只增不改）。

零算价逻辑：算、改、存全在 `bll/quote/service.py`；这里只摆、只把人点的交过去。
界面上只有名字、数据、结果（铁律 12）：按钮不灰着解释为什么，点了做不成在页面底下那一行说原因。

2026-10-21 那一版（左边报价单一览 / 批次详情、中间原件 / 明细 / 相关知识三个页签、右边看法切换与版本下拉）收掉了：
原件预览、明细表、版本下拉、看法切换都不摆；代码层的版本与三种看法（`quote_core.views`）照留，等导出时用。
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll import errtext
from bll.quote import service, store
from bll.quote.store import QuoteDoc, QuoteStoreUnavailable
from bll.quote_core import view_of
from bll.quote_core.num import text as num_text
from bll.widgets.theme import T
from ui.styles.loader import refresh_style, set_btn_role
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.formula_tree import FormulaTree
from ui.widgets.tips import bare_placeholder

_ROLE_ITEM = Qt.ItemDataRole.UserRole + 2
#: 规格停笔多久才读（毫秒）；文件变了当场读
NOTES_DEBOUNCE_MS = 800
#: 看法固定销售版：公式 + 来源（客户版 / 内部核算的判据照留在 `quote_core.views`，界面上不摆切换）
VIEW = "sales"


def _log(msg: str) -> None:
    print(f"[quote_workbench] {msg}", file=sys.stderr, flush=True)


class QuoteWorkbench(QFrame):
    """「报价」那一段。`host` 是报价页（借它的 dialog_parent / `_exec_dialogs` / 当前订单）。"""

    #: 一句结果（报价页写到页面底下那一行）
    said = Signal(str)
    #: 存过一版——报价文件那张表重读、阶段角标重算
    changed = Signal()
    #: 读文件时转圈（报价页那一行的圈）
    busy = Signal(bool)

    def __init__(self, host) -> None:
        super().__init__()
        self._host = host
        self.doc: QuoteDoc | None = None
        self.computed = None
        self._tables = None
        self._role = "basic"
        self._dirty = False                 # 这一份自上次存版以来改过
        #: 框里的东西是不是这一份报价单的来源（订单料单开的那份不是：再往框里放东西就另起一份）
        self._from_box = False
        #: 程序自己往框里放东西 / 清空框（开一份存过的、开一单）时不当成「人放了文件」
        self._restoring = False
        self._read_gen = 0
        #: 配置 → 这家客户上一次报这种玻璃的那一行（`bll/quote/history.py`；只摆、不套用）
        self._last: dict = {}
        self._kb_pages: list = []
        self._kb_why = ""
        self._read_timer = QTimer(self)
        self._read_timer.setSingleShot(True)
        self._read_timer.timeout.connect(self._start_read)

        self.setObjectName("quoteWorkbench")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        row.addWidget(self._build_source_box(), 4)
        row.addWidget(self._build_items_box(), 3)
        row.addWidget(self._build_price_box(), 4)

    # ================================================================ 搭

    def _build_source_box(self) -> QWidget:
        from ui.widgets.check_drop_box import CheckDropBox

        self._box = CheckDropBox("要报价的文件", notes="规格")
        self._box.setMinimumWidth(T.px(210))
        mark_anchor(self._box, "source")            # 新手引导的锚（config/prompt_tour.md `page:pricing`）
        self._box.changed.connect(lambda: self._schedule_read(0))
        self._box.notes_changed.connect(lambda: self._schedule_read(NOTES_DEBOUNCE_MS))
        self._box.library_handler = self.take_library_files
        self._box.clicked.connect(self._show_box_menu)
        self._box.paste_failed.connect(self.said.emit)
        self._box.notice.connect(self.said.emit)    # 右键一份文件「另存为…」的结果（2026-10-26）
        return self._box

    def _build_items_box(self) -> QWidget:
        box = QWidget()
        box.setObjectName("quoteItemsBox")
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        cap = QLabel("客户")
        cap.setProperty("class", "infoText")
        v.addWidget(cap)
        self._customer = QLineEdit()
        self._customer.setObjectName("quoteCustomer")
        bare_placeholder(self._customer, "客户")
        self._customer.editingFinished.connect(self._on_customer_edited)
        v.addWidget(self._customer)
        head = QHBoxLayout()
        cap2 = QLabel("条目")
        cap2.setProperty("class", "infoText")
        head.addWidget(cap2)
        head.addStretch()
        self._confirm_count = QLabel("")
        self._confirm_count.setObjectName("quoteConfirmCount")
        head.addWidget(self._confirm_count)
        v.addLayout(head)
        self._item_list = QListWidget()
        self._item_list.setObjectName("quoteItemList")
        _wrap_list(self._item_list)
        self._item_list.itemChanged.connect(self._on_item_checked)
        self._item_list.currentRowChanged.connect(self._on_item_row)
        mark_anchor(self._item_list, "items")
        v.addWidget(self._item_list, 1)
        self._all_ok = QPushButton("全部确认")
        set_btn_role(self._all_ok, "ghost")
        self._all_ok.clicked.connect(self._confirm_all)
        v.addWidget(self._all_ok)
        # 有公司知识（或读不出要说原因）时才露出来；名字带页数（数据）
        self._kb_btn = QPushButton("相关知识")
        self._kb_btn.setObjectName("quoteKnowledgeButton")
        set_btn_role(self._kb_btn, "ghost")
        self._kb_btn.clicked.connect(self._show_knowledge)
        self._kb_btn.hide()
        v.addWidget(self._kb_btn)
        return box

    def _build_price_box(self) -> QWidget:
        box = QWidget()
        box.setObjectName("quotePriceBox")
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        head = QHBoxLayout()
        self._title = QLineEdit()
        self._title.setObjectName("quoteTitle")
        bare_placeholder(self._title, "名称")
        self._title.editingFinished.connect(self._on_title_edited)
        head.addWidget(self._title, 1)
        self._total = QLabel("")
        self._total.setObjectName("quoteTotal")
        head.addWidget(self._total, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        v.addLayout(head)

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

        acts = QHBoxLayout()
        acts.setSpacing(6)
        self._discount_btn = QPushButton("让价")
        set_btn_role(self._discount_btn, "ghost")
        self._discount_btn.clicked.connect(self._set_discount)
        acts.addWidget(self._discount_btn)
        self._whole_btn = QPushButton("整单项")
        set_btn_role(self._whole_btn, "ghost")
        self._whole_btn.clicked.connect(self._add_whole_item)
        acts.addWidget(self._whole_btn)
        acts.addStretch()
        v.addLayout(acts)
        # 整行一颗，同整理页「存进本单（云文件夹）」那一颗的摆法
        self._save_btn = QPushButton("存成报价文件")
        set_btn_role(self._save_btn, "primary")
        self._save_btn.clicked.connect(self.save)
        v.addWidget(self._save_btn)
        return box

    # ================================================================ 对外

    def set_role(self, role: str) -> None:
        """账号等级变了（或进页）：树上哪几格能改跟着它（底价、管理员才能改的那几格）。"""
        self._role = role or "basic"
        self._render()

    def has_quote(self) -> bool:
        return self.doc is not None and self.computed is not None

    def missing_count(self) -> int:
        return len(self.computed.ledger.missing_items()) if self.computed is not None else 0

    def is_saved(self) -> bool:
        """眼前这一份自上次存之后没改过（表没建时只存进了订单的报价记录也算存过）。"""
        return self.doc is not None and not self._dirty

    def clear(self) -> None:
        """没看价权限：一份都不摆、一个数都不留，框也清空。"""
        self._read_gen += 1
        self._read_timer.stop()
        self.doc = None
        self.computed = None
        self._tables = None
        self._from_box = False
        self._last = {}
        self._kb_pages, self._kb_why = [], ""
        self._restoring = True
        try:
            self._box.clear_files()
            self._box.set_notes_text("")
        finally:
            self._restoring = False
        self._customer.clear()
        self._title.clear()
        self._render()

    def open_order(self, conn, order_id: int) -> None:
        """带着一单进门：这一单有报价文件就开最近那一份，没有就照它的料单建一份（先不存）。"""
        doc_id = store.find_doc_for_order(conn, int(order_id))
        if doc_id is not None:
            self.open_doc(conn, doc_id)
            return
        try:
            doc = service.new_from_order(conn, int(order_id))
        except ValueError as exc:
            self.said.emit(errtext.said(exc))
            return
        self._set_doc(conn, doc, from_box=False)

    def open_doc(self, conn, doc_id: int) -> None:
        """打开一份存过的报价文件。规格放回「规格」小框，文件在这台电脑上的放回框里（不重读，条目照存下来的摆）。"""
        try:
            doc = store.get_doc(conn, int(doc_id))
        except QuoteStoreUnavailable as exc:
            self.said.emit(errtext.said(exc))
            return
        if doc is None:
            self.said.emit("这份报价文件已经不在了。")
            return
        self._set_doc(conn, doc, from_box=doc.order_id is None or bool(doc.source_files or doc.source_text))
        gone = [str(f.get("name") or Path(str(f.get("path"))).name) for f in doc.source_files
                if not Path(str(f.get("path") or "")).is_file()]
        if gone:
            self.said.emit("原件不在这台电脑上：" + "、".join(gone[:5]) + ("……" if len(gone) > 5 else "") + "。")

    def new_from_paths(self, paths, *, names: dict | None = None) -> str:
        """往框里放这几份文件（拖进来、从电脑上选、资源页交过来、AI 点名都走它）。返回一句结果。"""
        _added, said = self._box.add_paths(list(paths), names=names)
        return said

    def take_library_files(self, rows) -> str:
        """资源页拖来 / 复制来的库里的文件：逐份按编号在后台取回（云端为真）再放进框里。返回一句话。"""
        from activity.file_fetch import fetch_then

        picked = []
        for r in rows or ():
            try:
                picked.append({"id": int(r["id"]), "name": str(r.get("name") or "")})
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
        if not picked:
            said = "交过来的文件没有库里的编号，没有放进框里。"
            self.said.emit(said)
            return said

        def ready_for(name: str):
            def ready(path, _note, _extra):
                self._box.add_paths([str(path)], names={str(path): name} if name else None)
                return ""
            return ready

        for row in picked:
            fetch_then(self._host, row["id"], ready_for(row["name"]), say=self.said.emit, name=row["name"])
        return f"正在取回 {len(picked)} 份文件。" if len(picked) > 1 else ""

    def save(self) -> str:
        """存成报价文件（存过的就是新的一版）。返回一句结果（也写到提示行）。"""
        if self.doc is None or self.computed is None:
            said = "还没有报价。"
            self.said.emit(said)
            return said
        self._take_fields()
        conn = self._connect()
        if conn is None:
            return "打不开数据库。"
        try:
            version, said = service.save(conn, self.doc, self.computed, role=self._role)
        finally:
            conn.close()
        if version is not None:
            self._dirty = False
        self.said.emit(said)
        if version is not None:
            self.changed.emit()
        return said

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

    def recompute_with(self, conn) -> None:
        """用调用方手上那一条连接按现在的价目表重算一遍（进页时：价目表可能刚在设置页改过）。"""
        if self.doc is None:
            return
        self._compute(conn, reload_tables=True)
        self._render()

    def shutdown(self) -> None:
        """关窗前：停读文件那一趟（它的结果回来也不用了）。"""
        self._read_gen += 1
        self._read_timer.stop()

    # ================================================================ 读框里的东西

    def _schedule_read(self, delay_ms: int) -> None:
        if self._restoring:
            return
        self._read_timer.start(max(0, int(delay_ms)))

    def _start_read(self) -> None:
        """框里的文件 + 规格读成条目（后台，读图纸要几秒），读完算价。"""
        from activity import upload_tasks

        box = self._box
        paths = box.paths()
        text = box.notes_text()
        names = {p: box.display_name(p) for p in paths}
        picks = box.sheet_picks()
        self._read_gen += 1
        gen = self._read_gen
        if not paths and not text.strip():
            self._apply_read([], [], paths, names, text, {})
            return
        if paths:
            box.show_reading()
        self.busy.emit(True)

        def job(_conn, _report):
            from bll.formats import sheet_pick
            from bll.pricing import engine
            from bll.quote.inputs import items_from_sources

            prefer = engine.load_quote_params().rounding == "area_first"
            counts: dict = {}
            with sheet_pick.only(picks):
                items, problems = items_from_sources(paths, text, names=names, prefer_given_area=prefer,
                                                     counts=counts)
            return (items, problems, counts), "", True

        def done(result, why, ok):
            if gen != self._read_gen:
                return                          # 框里又变了 / 换了一份：这一趟作废
            self.busy.emit(False)
            items, problems, counts = result if ok and isinstance(result, tuple) else ([], [why or "读不出来。"], {})
            self._apply_read(items, problems, paths, names, text, counts)

        upload_tasks.run_task(self._host, job, label="正在读文件", on_done=done, transfer=False, ask_on_quit=False)

    def _apply_read(self, items, problems, paths, names, text, counts) -> None:
        from bll.quote.inputs import UNSUPPORTED

        # 框里每一份旁边写读出了几行（数据；并进料单的图纸条目也算），读不了的写原因
        entries = []
        for p in paths:
            shown = str(names.get(p) or Path(p).name)
            n = int(counts.get(p) or 0)
            bad = next((s for s in problems if s.startswith(f"「{shown}」{UNSUPPORTED}")), "")
            entries.append((p, "报不了价" if bad else (f"{n} 行" if n else "没读出")))
        if paths:
            self._box.set_result(f"{len(paths)} 份文件", entries)

        if not items and (self.doc is None or self.doc.id is None):
            self.doc = None
            self.computed = None
            self._tables = None
            self._from_box = False
            self._render()
            self.said.emit("；".join(problems[:3]) if problems else "")
            return
        if self.doc is None or not self._from_box:
            self.doc = service.new_from_items(items, source=self._source_kind(items), owner="",
                                              title=self._title.text().strip() or self._default_title(paths, names),
                                              customer=self._customer.text().strip())
            self._dirty = True
        else:
            service.replace_items(self.doc, items)
            self._dirty = True
        self._from_box = True
        self.doc.source_text = text
        self.doc.source_files = [{"path": p, "name": str(names.get(p) or Path(p).name)} for p in paths]
        self.doc.source_path = paths[0] if paths else ""
        if not self._title.text().strip():
            self._title.setText(self.doc.title)
        conn = self._connect()
        if conn is None:
            return
        try:
            self._compute(conn, reload_tables=True)
            self._load_last(conn)
            self._load_knowledge(conn)
        finally:
            conn.close()
        self._persist_draft()
        self._render()
        tail = ("；".join(problems[:3]) + ("……" if len(problems) > 3 else "")) if problems else ""
        self.said.emit(f"读出 {len(items)} 行。" + tail)

    @staticmethod
    def _source_kind(items) -> str:
        kinds = {getattr(i.source, "kind", "") for i in items}
        if "drawing" in kinds:
            return "drawing"
        return "paste" if kinds <= {"paste"} else "file"

    @staticmethod
    def _default_title(paths, names) -> str:
        if paths:
            return Path(str(names.get(paths[0]) or Path(paths[0]).name)).stem
        return "报价单"

    def _show_box_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("从电脑上选…", self._pick_files)
        act = menu.addAction("清空", self._clear_box)
        act.setEnabled(bool(self._box.paths() or self._box.notes_text().strip()))
        if getattr(self._host, "_exec_dialogs", True):
            menu.exec(self._box.mapToGlobal(self._box.rect().center()))

    def _pick_files(self) -> None:
        if not getattr(self._host, "_exec_dialogs", True):
            return
        paths, _ = QFileDialog.getOpenFileNames(self._host.dialog_parent(), "从电脑上选", "",
                                                "图纸与料单 (*.dwg *.dxf *.xls *.xlsx *.txt);;所有文件 (*)")
        if paths:
            self.said.emit(self.new_from_paths(paths))

    def _clear_box(self) -> None:
        self._box.clear_files()
        self._box.set_notes_text("")

    # ================================================================ 算与摆

    def _set_doc(self, conn, doc: QuoteDoc, *, from_box: bool) -> None:
        self._read_gen += 1                     # 在读的那一趟作废
        self._read_timer.stop()
        self.busy.emit(False)
        self.doc = doc
        self._dirty = doc.id is None
        self._from_box = from_box
        self._tables = None
        self._restoring = True
        try:
            self._box.clear_files()
            files = [f for f in doc.source_files if Path(str(f.get("path") or "")).is_file()]
            if files:
                self._box.add_paths([str(f["path"]) for f in files],
                                    names={str(f["path"]): str(f.get("name") or "") for f in files})
                self._box.set_result(f"{len(files)} 份文件", [(str(f["path"]), "") for f in files])
            self._box.set_notes_text(doc.source_text if from_box else "")
        finally:
            self._restoring = False
        self._customer.setText(doc.customer)
        self._title.setText(doc.title)
        self._compute(conn, reload_tables=True)
        self._load_last(conn)
        self._load_knowledge(conn)
        self._render()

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
            self._total.setText("")
            self._tree.set_view({})
            self._warnings.setText("")
            self._item_list.clear()
            self._confirm_count.setText("")
            self._last_label.hide()
            self._fill_knowledge()
            return
        ledger = c.ledger
        view = view_of(ledger, VIEW, role=self._role)
        self._tree.set_view(view)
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
        self._fill_knowledge()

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
            where = "  图纸" if service.needs_look(item) else ""
            row = QListWidgetItem(f"{item.label(i)}  {item.config}\n{size}{qty}  {amount}{where}")
            row.setData(_ROLE_ITEM, item.key)
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            row.setCheckState(Qt.CheckState.Checked if item.key in confirmed else Qt.CheckState.Unchecked)
            self._item_list.addItem(row)
        if 0 <= current < self._item_list.count():
            self._item_list.setCurrentRow(current)
        self._item_list.blockSignals(False)
        _fit_rows(self._item_list)
        row = self._item_list.currentRow()
        self._show_last(doc.items[row].config if 0 <= row < len(doc.items) else "")
        done, total = service.confirmed_count(doc)
        self._confirm_count.setText(f"{done}/{total} 已确认")

    # ================================================================ 人点的

    def _take_fields(self) -> None:
        """名称、客户两格写回报价单（存之前、改完一格时）。"""
        if self.doc is None:
            return
        self.doc.title = self._title.text().strip() or self.doc.title
        self.doc.customer = self._customer.text().strip()

    def _on_title_edited(self) -> None:
        if self.doc is None or self._title.text().strip() == self.doc.title:
            return
        self._take_fields()
        self._dirty = True
        self._persist_draft()

    def _on_customer_edited(self) -> None:
        if self.doc is None or self._customer.text().strip() == self.doc.customer:
            return
        self._take_fields()
        self._dirty = True
        conn = self._connect()
        if conn is None:
            return
        try:
            self._compute(conn, reload_tables=True)     # 价目表按客户挑
            self._load_last(conn)
            self._load_knowledge(conn)
        finally:
            conn.close()
        self._persist_draft()
        self._render()

    def _persist_draft(self) -> None:
        """改了本单改动 / 确认 / 条目：这份报价文件存过就顺手把草稿写回去（下次一开照样在）；没存过的等「存成报价文件」。"""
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
        service.confirm_item(self.doc, str(row.data(_ROLE_ITEM)), row.checkState() == Qt.CheckState.Checked)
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
        """读一次「上次报价」（一两条查询）；读不出就当没有，不拦算价。"""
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
        """读一次「相关知识」（与「上次报价」同一条连接）；读不出记下原因，不拦算价。"""
        from bll.quote import knowledge

        doc = self.doc
        if doc is None:
            self._kb_pages, self._kb_why = [], ""
            return
        probe = " ".join([doc.title] + [i.config for i in doc.items])
        got = knowledge.load(conn, customer=doc.customer, probe=probe)
        self._kb_pages, self._kb_why = list(got.pages), str(got.why or "")

    def _fill_knowledge(self) -> None:
        """有页（或读不出要说原因）时才摆那颗键；名字带页数（数据）。"""
        n = len(self._kb_pages) if self.doc is not None else 0
        self._kb_btn.setText(f"相关知识（{n}）" if n else "相关知识")
        self._kb_btn.setVisible(self.doc is not None and bool(n or self._kb_why))

    def _knowledge_rows(self) -> list[tuple[str, str]]:
        from bll.knowledge.model import KIND_ZH
        from bll.quote.knowledge import is_customer_page

        out = []
        for page in self._kb_pages:
            title = page.title + ("（这家客户）" if is_customer_page(page) else "")
            if page.kind == "reference":
                title += f"（{KIND_ZH['reference']}）"
            out.append((title, page.body))
        return out

    def _show_knowledge(self) -> None:
        if not getattr(self._host, "_exec_dialogs", True):
            return
        from ui.widgets.quote_dialogs import QuoteKnowledgeDialog

        QuoteKnowledgeDialog(self._knowledge_rows(), self._kb_why, self._host.dialog_parent()).exec()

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
        if self.doc is None:
            return "还没有报价。"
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
            why = service.set_discount(self.doc, "0")
            if why:
                self.said.emit(why)
                return
            self._dirty = True
            self.recompute()
        self._tree.edit_key("discount")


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
    """条目清单：长配置折行，不横着滚（一行一种玻璃，横着滚就看不见小计）。"""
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

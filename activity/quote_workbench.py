"""报价页「报价」那一段：放图纸和规格进去，直接出价格和价格明细（2026-10-22 报价页收成两块，照整理页的样子）。

用户 2026-10-22：「现在的报价界面太复杂，用户用起来只有两个板块，一个是把图纸和规格放进去然后直出价格和价格明细，
一个是报价文件管理界面」「报价界面的设计参考整理界面」；要留的：在明细上直接改数、存成报价文件、逐条「已确认」才能存。

三个框并排（4:3:4，同整理页 `format_activity._build_convert_tab`）：
- **要报价的文件**：`CheckDropBox`（与整理页同一个控件）收图纸（DWG / DXF）、Excel 料单、文本文件，也收资源页拖来的
  库里的文件（按编号在后台取回）；框底下「规格」小框写几行规格。**没有「确认」键**：框里的东西一变就读一遍、算一遍
  （文件当场，规格停笔 0.8 秒）。读法只在 `bll/quote/inputs.items_from_sources`（2026-12-07 起 PDF、图片、扫描件、
  CSV 也读，扫描件与图片先拿审单读过的、没有才抄字，抄出来的那几条要人勾；读到一半框里又变了就停）。
  框下面一颗「从订单文件夹报价」（2026-12-07，`bll/quote/from_folder.py`）：挑一单、后台读它文件夹里审单与整理功能读出来的、
  库里的料单、文件与图纸，读完开一份（这一单存过报价文件就是它的新一版）；这样开的那一份在框下面写一行「订单文件夹：…（取自…）」。
  带着一单进门而这一单没存过报价文件时也走这一条。
- **条目**：客户一格（改了重算：价目表按客户挑）、利润系数一格（2026-12-04：本厂缺省先填着，改了重算）、「品牌」一行
  （这一单用到的流动价格表那几类现在用哪家，「品牌…」开 `ui/widgets/quote_brand_dialog.py` 一类一个下拉；条目右键
  「这一条的品牌与系数…」单换某一条），每一条一个勾、头上「N/M 已确认」、底下「全部确认」。
  每一格都写在原件上的条目一建就勾上（`service.auto_confirm`），要人勾的只剩图纸上程序数出来的。
- **价格**：名称一格 + 总报价；计算明细树（`FormulaTree`，双击改数、改过标原值、右键恢复）；选中一条时那一行「上次报价」
  （只摆不套用）；「让价」「整单项」「相关知识（N）」「存成报价文件」。看法固定销售版（公式 + 来源）。

存：没全部确认存不下（`service.save` 一处拦）。存过的再改，存下来是新的一版（版本只增不改）。

零算价逻辑：算、改、存全在 `bll/quote/service.py`；眼前这一份的状态与判据（新起一份还是只换条目、改过没存、什么时候写回草稿）
在 `bll/quote/session.py`（2026-10-27 网页版第 6 期挪过去，网页版报价页同一份）；条目那一行、总报价、警示、框里每份读出了几行
这些字在 `bll/widgets/quote_text.py`。这里只摆、只把人点的交过去。
界面上只有名字、数据、结果（铁律 12）：按钮不灰着解释为什么，点了做不成在页面底下那一行说原因。

2026-10-21 那一版（左边报价单一览 / 批次详情、中间原件 / 明细 / 相关知识三个页签、右边看法切换与版本下拉）收掉了：
原件预览、明细表、版本下拉、看法切换都不摆；代码层的版本与三种看法（`quote_core.views`）照留，等导出时用。
"""

from __future__ import annotations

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
from bll.auth import features
from bll.quote.session import VIEW, QuoteSession
from bll.quote.store import QuoteDoc
from bll.widgets import quote_text as qt
from bll.widgets.theme import T
from ui.styles.loader import refresh_style, set_btn_role
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.formula_tree import FormulaTree
from ui.widgets.note_line import NoteLine
from ui.widgets.tips import bare_placeholder, name_tip

_ROLE_ITEM = Qt.ItemDataRole.UserRole + 2
#: 规格停笔多久才读（毫秒）；文件变了当场读
NOTES_DEBOUNCE_MS = 800
__all__ = ["NOTES_DEBOUNCE_MS", "VIEW", "QuoteWorkbench"]



class QuoteWorkbench(QFrame):
    """「报价」那一段。`host` 是报价页（借它的 dialog_parent / `_exec_dialogs` / 当前订单）。"""

    #: 一句结果（报价页写到页面底下那一行）
    said = Signal(str)
    #: 存过一版——报价文件那张表重读、阶段角标重算
    changed = Signal()
    #: 读文件时转圈（报价页那一行的圈）
    busy = Signal(bool)
    #: 按订单文件夹读完、开好了一份（报价页重摆回程那颗键：带着一单进门时读文件夹在后台，读完才有这一单的报价）
    opened = Signal()

    def __init__(self, host) -> None:
        super().__init__()
        self._host = host
        #: 眼前这一份的状态与判据（`bll/quote/session.py`，网页版同一份）
        self._s = QuoteSession()
        #: 程序自己往框里放东西 / 清空框（开一份存过的、开一单）时不当成「人放了文件」
        self._restoring = False
        self._read_gen = 0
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
        """「要报价的文件」框 + 下面一行（按订单文件夹报价时：哪一单、条目取自哪儿）+「从订单文件夹报价」（2026-12-07）。"""
        from ui.widgets.check_drop_box import CheckDropBox

        col = QWidget()
        col.setObjectName("quoteSourceColumn")
        v = QVBoxLayout(col)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        self._box = CheckDropBox("要报价的文件", notes="规格")
        self._box.setMinimumWidth(T.px(210))
        mark_anchor(self._box, "source")            # 新手引导的锚（config/prompt_tour.md `page:pricing`）
        self._box.changed.connect(lambda: self._schedule_read(0))
        self._box.notes_changed.connect(lambda: self._schedule_read(NOTES_DEBOUNCE_MS))
        self._box.library_handler = self.take_library_files
        self._box.paste_handler = self.paste_into_box     # 右键「粘贴」（2026-11-24 所有文件框都能粘贴）
        # 双击一行 / 右键「预览」进右半屏那扇预览窗（2026-12-16 用户「双击任何文件以后默认半屏预览」）
        from activity.file_preview import box_handler

        self._box.preview_handler = box_handler(self._host)
        self._box.clicked.connect(self._show_box_menu)
        self._box.paste_failed.connect(self.said.emit)
        self._box.notice.connect(self.said.emit)    # 右键一份文件「另存为…」的结果（2026-10-26）
        v.addWidget(self._box, 1)
        # 按订单文件夹报价时这一行写哪一单、条目取自哪儿（数据，一行、放不下省略，全文在悬停）；别的时候藏着
        self._folder_line = NoteLine("")
        self._folder_line.setObjectName("quoteFolderLine")
        self._folder_line.hide()
        v.addWidget(self._folder_line)
        self._folder_btn = QPushButton(qt.FROM_FOLDER)
        self._folder_btn.setObjectName("quoteFromFolderBtn")
        set_btn_role(self._folder_btn, "outline")
        self._folder_btn.clicked.connect(lambda _=False: self.quote_folder())
        v.addWidget(self._folder_btn)
        return col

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
        # 利润系数（2026-12-04 用户：「只需要给用户在计算价格的时候留一个框填系数就行了，这样方便用户根据系数带来的价格变动
        # 调整系数」）：本厂缺省先填着；改了重算
        cap_p = QLabel("利润系数")                 # 名字（同 `qt.NAMES["profit"]`）
        cap_p.setProperty("class", "infoText")
        v.addWidget(cap_p)
        self._profit = QLineEdit()
        self._profit.setObjectName("quoteProfit")
        name_tip(self._profit, qt.NAMES["profit"])
        self._profit.editingFinished.connect(self._on_profit_edited)
        v.addWidget(self._profit)
        # 「品牌」一行：这一单用到的流动价格表那几类现在用哪家（数据）+「品牌…」；表还没建 / 用不到时整行藏着
        brow = QHBoxLayout()
        self._brands_line = NoteLine("")
        self._brands_line.setObjectName("quoteBrands")
        brow.addWidget(self._brands_line, 1)
        self._brands_btn = QPushButton(qt.NAMES["brand_pick"])
        self._brands_btn.setObjectName("quoteBrandsBtn")
        set_btn_role(self._brands_btn, "ghost")
        self._brands_btn.clicked.connect(self.open_brands)
        brow.addWidget(self._brands_btn)
        v.addLayout(brow)
        self._brands_line.hide()
        self._brands_btn.hide()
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
        self._item_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._item_list.customContextMenuRequested.connect(self._show_item_menu)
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
        # 2026-12-03：存过一份之后要另起一份新报价（原先清空框再放文件，成了老那份的新一版）
        self._new_btn = QPushButton(qt.NEW_QUOTE)
        self._new_btn.setObjectName("quoteNewBtn")
        set_btn_role(self._new_btn, "ghost")
        self._new_btn.clicked.connect(lambda: self.new_quote())
        acts.addWidget(self._new_btn)
        v.addLayout(acts)
        # 整行一颗，同整理页「存进本单（云文件夹）」那一颗的摆法
        self._save_btn = QPushButton("存成报价文件")
        set_btn_role(self._save_btn, "primary")
        self._save_btn.clicked.connect(self.save)
        v.addWidget(self._save_btn)
        self.apply_features()
        return box

    def apply_features(self) -> None:
        """按岗位摆 / 藏「存成报价文件」（`bll/auth/features.py` 的 `pricing.save`，2026-11-02）：用不了就根本不摆，
        硬调到 `save` 只回那一句。建页一次、换身份（页面 `on_identity_changed`）再一次。"""
        self._save_btn.setVisible(features.allowed("pricing.save"))

    # ================================================================ 状态（都在 session 里）

    @property
    def doc(self) -> QuoteDoc | None:
        return self._s.doc

    @doc.setter
    def doc(self, value) -> None:
        self._s.doc = value

    @property
    def computed(self):
        return self._s.computed

    @computed.setter
    def computed(self, value) -> None:
        self._s.computed = value

    @property
    def _dirty(self) -> bool:
        return self._s.dirty

    @_dirty.setter
    def _dirty(self, value: bool) -> None:
        self._s.dirty = bool(value)

    @property
    def _kb_why(self) -> str:
        return self._s.kb_why

    # ================================================================ 对外

    def set_role(self, role: str) -> None:
        """账号等级变了（或进页）：树上哪几格能改跟着它（底价、管理员才能改的那几格）。"""
        self._s.set_role(role)
        self._render()

    def has_quote(self) -> bool:
        return self._s.has_quote()

    def missing_count(self) -> int:
        return self._s.missing_count()

    def is_saved(self) -> bool:
        """眼前这一份自上次存之后没改过（表没建时只存进了订单的报价记录也算存过）。"""
        return self._s.is_saved()

    def clear(self) -> None:
        """没看价权限：一份都不摆、一个数都不留，框也清空。"""
        self._read_gen += 1
        self._read_timer.stop()
        self._s.clear()
        self._restoring = True
        try:
            self._box.clear_files()
            self._box.set_notes_text("")
        finally:
            self._restoring = False
        self._customer.clear()
        self._title.clear()
        self._render()

    def _new_confirm(self):
        """「新报价」之前那一问（Win7 弹窗关也调它）：问题 + 对象名（铁律 12）。"""
        from ui.widgets.confirm_dialog import ConfirmDialog

        title = (self.doc.title if self.doc is not None else "") or qt.NO_QUOTE
        return ConfirmDialog(self._host.dialog_parent(), qt.NEW_QUOTE, qt.NEW_ASK.format(title=title),
                             confirm_text=qt.NEW_QUOTE, danger=True)

    def new_quote(self, *, force: bool = False) -> str:
        """「新报价」：清掉框、名称、客户与眼前这一份，之后放进来的另起一份。眼前这一份改过没存就先问一句
        （测试里不弹窗：`force=True` 才清）。返回一句结果。"""
        if self._s.needs_new_ask() and not force:
            if not getattr(self._host, "_exec_dialogs", True):
                return qt.NEW_ASK.format(title=self.doc.title if self.doc is not None else "")
            if int(self._new_confirm().exec()) != 1:
                return ""
        self.clear()
        self.said.emit(qt.NEW_SAID)
        return qt.NEW_SAID

    def open_order(self, conn, order_id: int) -> None:
        """带着一单进门：这一单有报价文件就开最近那一份；没有就读这一单的文件夹建一份（先不存，后台读，
        2026-12-07 起：库里的料单之外，审单读到的尺寸、整理功能填的合同、文件夹里的文件都用上，`bll/quote/from_folder.py`）。"""
        from bll.quote import store

        try:
            has_doc = store.find_doc_for_order(conn, int(order_id)) is not None
        except Exception:  # noqa: BLE001 - 判不出就当没有，照文件夹读
            has_doc = False
        if not has_doc:
            # 先用手上这条连接快读一次（整理功能填过的、库里的料单、合同价档；不取件、不算审单）：有就当场开，
            # 进门照旧一条连接、不等；没有才在后台读审单记录与文件夹里的文件（2026-10-04「进门只开一条库连接」那条照守）
            from bll.quote.from_folder import read_order_folder

            quick = read_order_folder(conn, int(order_id), fetch=False, audit=False)
            if quick.items:
                self._before_set_doc()
                why = self._s.open_folder(conn, quick)
                self._after_set_doc()
                if why or quick.problems:
                    self.said.emit(why or qt.problems_said(quick.problems))
                return
            self.quote_folder(int(order_id))
            return
        self._before_set_doc()
        why = self._s.open_order(conn, int(order_id))
        self._after_set_doc()
        if why:
            self.said.emit(why)

    # ================================================================ 从订单文件夹报价（2026-12-07）

    def pick_order_folder(self) -> int | None:
        """挑一个订单文件夹（资源页开着的那一单先高亮）。回那一单的编号；取消 / 列不出回 None（原因已经说过）。
        离屏 / 测试不弹窗：有当前单就当挑了它。"""
        from bll.store import db, order_ops

        ctx = {}
        try:
            ctx = self._host.order_context() or {}
        except Exception:  # noqa: BLE001
            ctx = {}
        try:
            current = int(ctx["order_id"]) if ctx.get("order_id") is not None else None
        except (TypeError, ValueError):
            current = None
        if not getattr(self._host, "_exec_dialogs", True):
            return current
        try:
            conn = db.connect()
            try:
                orders = order_ops.orders_for_selector(conn, [])
            finally:
                conn.close()
        except OSError as exc:
            self.said.emit(qt.FOLDER_LIST_FAILED.format(why=errtext.said(exc)))
            return None
        from ui.widgets.order_picker_dialog import OrderPickerDialog

        dlg = OrderPickerDialog(orders, self._host.dialog_parent(), title=qt.FOLDER_PICK_TITLE,
                                confirm_text=qt.FOLDER_PICK_CONFIRM, current_id=current)
        if not dlg.exec():
            return None
        chosen = dlg.chosen() or {}
        try:
            return int(chosen["id"])
        except (KeyError, TypeError, ValueError):
            return None

    def quote_folder(self, order_id: int | None = None) -> str:
        """「从订单文件夹报价」：挑一单（不给就弹挑单窗），后台读它的文件夹（审单、整理功能读出来的，库里的料单，
        文件夹里的文件与图纸，`from_folder.read_order_folder`），读完开一份：这一单存过报价文件就是它的新一版，没有就另起一份。
        返回一句话（开跑了说「正在读」，挑单取消回空串）。"""
        from activity import upload_tasks

        oid = order_id if order_id is not None else self.pick_order_folder()
        if oid is None:
            return ""
        same_order = self.doc is not None and self.doc.order_id is not None and int(self.doc.order_id) == int(oid)
        if (order_id is None and self._s.needs_new_ask() and not same_order
                and getattr(self._host, "_exec_dialogs", True)):
            # 眼前这一份改过没存、换的又不是同一单：同「新报价」先问一句（同一单是它的新一版，内容没变的条目改过的数照留）
            if int(self._new_confirm().exec()) != 1:
                return ""
        self._read_gen += 1                     # 框里在读的那一趟作废
        self._read_timer.stop()
        gen = self._read_gen
        self.busy.emit(True)

        def job(conn, _report):
            from bll.quote.from_folder import read_order_folder

            return read_order_folder(conn, int(oid), should_stop=lambda: gen != self._read_gen), "", True

        def done(result, why, ok):
            if gen != self._read_gen:
                return                          # 又换了一单 / 框里放了东西：这一趟作废
            self.busy.emit(False)
            if not ok or result is None:
                self.said.emit(why or qt.NOT_READ)
                return
            self._open_folder_read(result)

        upload_tasks.run_task(self._host, job, label=qt.FOLDER_READING, on_done=done, transfer=False,
                              ask_on_quit=False)
        return qt.FOLDER_READING + "……"

    def _open_folder_read(self, read) -> None:
        conn = self._connect()
        if conn is None:
            return
        try:
            self._before_set_doc()
            why = self._s.open_folder(conn, read)
        finally:
            conn.close()
        if why:
            self.said.emit(why)
            return
        self._after_set_doc()
        self.opened.emit()
        self.said.emit(qt.read_said(len(read.items), read.problems))

    def open_doc(self, conn, doc_id: int) -> None:
        """打开一份存过的报价文件。规格放回「规格」小框，文件在这台电脑上的放回框里（不重读，条目照存下来的摆）。"""
        self._before_set_doc()
        ok, said, _files = self._s.open_doc(conn, int(doc_id))
        if ok:
            self._after_set_doc()
        if said:
            self.said.emit(said)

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
            said = qt.LIB_NO_ID
            self.said.emit(said)
            return said

        def ready_for(name: str):
            def ready(path, _note, _extra):
                self._box.add_paths([str(path)], names={str(path): name} if name else None)
                return ""
            return ready

        for row in picked:
            fetch_then(self._host, row["id"], ready_for(row["name"]), say=self.said.emit, name=row["name"])
        return qt.fetching_said(len(picked))

    def save(self) -> str:
        """存成报价文件（存过的就是新的一版）。返回一句结果（也写到提示行）。"""
        if not features.allowed("pricing.save"):
            said = features.hidden_said("pricing.save")       # 硬走到：只说这一句（铁律 12）
            self.said.emit(said)
            return said
        if self.doc is None or self.computed is None:
            said = qt.NO_QUOTE
            self.said.emit(said)
            return said
        self._take_fields()
        conn = self._connect()
        if conn is None:
            return "打不开数据库。"
        try:
            version, said = self._s.save(conn)
        finally:
            conn.close()
        self.said.emit(said)
        if version is not None:
            self.changed.emit()
        return said

    def recompute_with(self, conn) -> None:
        """用调用方手上那一条连接按现在的价目表重算一遍（进页时：价目表可能刚在设置页改过）。"""
        if self.doc is None:
            return
        self._s.compute(conn, reload_tables=True)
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

        def job(conn, _report):
            from bll.formats import sheet_pick
            from bll.pricing import engine
            from bll.quote.inputs import items_from_sources

            prefer = engine.load_quote_params().rounding == "area_first"
            counts: dict = {}
            # conn：扫描件、图片先查审单读过没有（不花模型）；框里又变了就停（扫描件抄字一份几十秒）
            with sheet_pick.only(picks):
                items, problems = items_from_sources(paths, text, names=names, prefer_given_area=prefer,
                                                     counts=counts, conn=conn,
                                                     should_stop=lambda: gen != self._read_gen)
            return (items, problems, counts), "", True

        def done(result, why, ok):
            if gen != self._read_gen:
                return                          # 框里又变了 / 换了一份：这一趟作废
            self.busy.emit(False)
            items, problems, counts = result if ok and isinstance(result, tuple) else ([], [why or qt.NOT_READ], {})
            self._apply_read(items, problems, paths, names, text, counts)

        upload_tasks.run_task(self._host, job, label="正在读文件", on_done=done, transfer=False, ask_on_quit=False)

    def _apply_read(self, items, problems, paths, names, text, counts) -> None:
        # 框里每一份旁边写读出了几行（数据；并进料单的图纸条目也算），读不了的写原因
        if paths:
            self._box.set_result(qt.box_head(len(paths)), qt.read_entries(paths, names, counts, problems))
        kept = self._s.take_items(items, paths=paths, names=names, text=text,
                                  title=self._title.text(), customer=self._customer.text())
        if not kept:
            self._render()
            self.said.emit("；".join(problems[:3]) if problems else "")
            return
        if not self._title.text().strip():
            self._title.setText(self.doc.title)
        conn = self._connect()
        if conn is None:
            return
        try:
            why = self._s.after_change(conn, reload_tables=True)
        finally:
            conn.close()
        if why:
            self.said.emit(why)
        self._render()
        self.said.emit(qt.read_said(len(items), problems))

    def paste_into_box(self, rows: list[dict], paths: list[str], image=None) -> str:
        """剪贴板上的东西放进「要报价的文件」（Ctrl+V 与框菜单里的「粘贴」同一条，2026-11-24）：库里的文件按编号取回，
        本机文件直接放，只有一张截图时存成一份 PNG 再放（口径在 `ui/widgets/paste_files`）。返回中文一句话。"""
        if rows:
            return self.take_library_files(rows)
        if not paths and image is not None:
            from ui.widgets.paste_files import save_image

            path, why = save_image(image)
            if not path:
                self.said.emit(why)
                return why
            paths = [path]
        return self.new_from_paths(paths) if paths else ""

    def _show_box_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("从电脑上选…", self._pick_files)
        paste = menu.addAction("粘贴", self._box.paste_clipboard)
        paste.setEnabled(self._box.can_paste())
        act = menu.addAction("清空", self._clear_box)
        act.setEnabled(bool(self._box.paths() or self._box.notes_text().strip()))
        if getattr(self._host, "_exec_dialogs", True):
            menu.exec(self._box.mapToGlobal(self._box.rect().center()))

    def _pick_files(self) -> None:
        if not getattr(self._host, "_exec_dialogs", True):
            return
        from bll.widgets.folder_text import pick_filter

        # 压缩包也列着（2026-11-24，后缀名单只在 `bll/archive.SUFFIXES`）
        paths, _ = QFileDialog.getOpenFileNames(self._host.dialog_parent(), "从电脑上选", "",
                                                pick_filter("图纸与料单", ("dwg", "dxf", "xls", "xlsx", "csv", "doc", "docx",
                                                                       "pdf", "png", "jpg", "jpeg", "txt")))
        if paths:
            self.said.emit(self.new_from_paths(paths))

    def _clear_box(self) -> None:
        self._box.clear_files()
        self._box.set_notes_text("")

    # ================================================================ 算与摆

    def _before_set_doc(self) -> None:
        self._read_gen += 1                     # 在读的那一趟作废
        self._read_timer.stop()
        self.busy.emit(False)

    def _after_set_doc(self) -> None:
        """session 开好了一份：框里放回这台电脑上还在的原件与规格（不当成「人放了文件」），两格与树照它摆。"""
        doc = self.doc
        if doc is None:
            self._render()
            return
        self._restoring = True
        try:
            self._box.clear_files()
            files = [f for f in doc.source_files if Path(str(f.get("path") or "")).is_file()]
            if files:
                self._box.add_paths([str(f["path"]) for f in files],
                                    names={str(f["path"]): str(f.get("name") or "") for f in files})
                self._box.set_result(qt.box_head(len(files)), [(str(f["path"]), "") for f in files])
            self._box.set_notes_text(doc.source_text if self._s.from_box else "")
        finally:
            self._restoring = False
        self._customer.setText(doc.customer)
        self._title.setText(doc.title)
        self._render()

    def _sync_folder_line(self) -> None:
        used = self._s.folder_used
        doc = self.doc
        if doc is None or not used:
            self._folder_line.setText("")
            self._folder_line.hide()
            return
        self._folder_line.setText(qt.folder_line(doc.title, used))
        self._folder_line.show()

    def _connect(self):
        from bll.store import db

        try:
            return db.connect()
        except OSError as exc:
            self.said.emit(f"打不开数据库：{errtext.said(exc)}")
            return None

    def _render(self) -> None:
        doc, c = self.doc, self.computed
        self._sync_folder_line()
        if doc is None or c is None:
            self._total.setText("")
            self._tree.set_view({})
            self._warnings.setText("")
            self._item_list.clear()
            self._confirm_count.setText("")
            self._last_label.hide()
            self._fill_knowledge()
            return
        self._fill_brands()
        self._tree.set_view(self._s.view())
        self._total.setText(self._s.total_text())
        self._total.setProperty("tone", "" if c.ledger.total is not None else "warn")
        refresh_style(self._total)
        self._warnings.setText(self._s.warnings_line())
        self._fill_items()
        self._fill_knowledge()

    def _fill_brands(self) -> None:
        """利润系数那一格与「品牌」那一行照这一份报价摆（品牌行只有名字，没有价）。"""
        if not self._profit.hasFocus():
            self._profit.setText(self._s.profit_text() if self.doc is not None else "")
        rows = self._s.brand_rows() if self.doc is not None else []
        self._brands_line.setText(qt.brands_line(rows))
        self._brands_line.setVisible(bool(rows))
        self._brands_btn.setVisible(bool(rows))

    def _on_profit_edited(self) -> None:
        if self.doc is None:
            return
        got = self._with_conn(lambda conn: self._s.set_profit(conn, self._profit.text()))
        if got is None:
            return
        changed, why = got
        if why:
            self.said.emit(why)
            self._profit.setText(self._s.profit_text())
        if changed:
            self._render()

    def open_brands(self):
        """「品牌…」：这一单每一类用哪家。点「确定」才改、只重算一遍。回那扇窗（用例与 Win7 弹窗关用）。"""
        from ui.widgets.quote_brand_dialog import QuoteBrandDialog

        rows = self._s.brand_rows() if self.doc is not None else []
        if not rows:
            return None
        dlg = QuoteBrandDialog(rows, parent=self._host.dialog_parent())
        self._last_brand_dialog = dlg
        if getattr(self._host, "_exec_dialogs", True) and dlg.exec():
            self.apply_brands(dlg.picks())
        return dlg

    def apply_brands(self, picks: dict, *, item_key: str = "", profit: str | None = None) -> None:
        """品牌窗交回的几类（`item_key` 给了是那一条单换；`profit` 不是 None 时一并改那一条的利润系数）。"""
        def run(conn):
            changed, why = self._s.set_brands(conn, picks, item_key=item_key)
            if profit is not None and item_key and not why:
                more, why = self._s.set_item_profit(conn, item_key, profit)
                changed = changed or more
            return changed, why
        got = self._with_conn(run)
        if got is None:
            return
        changed, why = got
        if why:
            self.said.emit(why)
        if changed:
            self._render()

    def _show_item_menu(self, pos) -> None:
        row = self._item_list.itemAt(pos)
        if row is None:
            return
        key = str(row.data(_ROLE_ITEM) or "")
        menu = QMenu(self)
        menu.addAction(qt.NAMES["item_brands"], lambda: self.open_item_brands(key))
        menu.exec(self._item_list.viewport().mapToGlobal(pos))

    def open_item_brands(self, key: str):
        """条目右键「这一条的品牌与系数…」：这一条每一类单换哪家、这一条的利润系数（空 = 跟这一单）。"""
        from ui.widgets.quote_brand_dialog import QuoteBrandDialog

        if self.doc is None:
            return None
        rows = self._s.item_brand_rows(key)
        dlg = QuoteBrandDialog(rows, item=True, profit=self._s.item_profit_text(key),
                               parent=self._host.dialog_parent())
        self._last_brand_dialog = dlg
        if getattr(self._host, "_exec_dialogs", True) and dlg.exec():
            self.apply_brands(dlg.picks(), item_key=key, profit=dlg.profit_text())
        return dlg

    def _fill_items(self) -> None:
        doc = self.doc
        self._item_list.blockSignals(True)
        current = self._item_list.currentRow()
        self._item_list.clear()
        for r in self._s.items():
            row = QListWidgetItem(r["text"])
            row.setData(_ROLE_ITEM, r["key"])
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            row.setCheckState(Qt.CheckState.Checked if r["checked"] else Qt.CheckState.Unchecked)
            self._item_list.addItem(row)
        if 0 <= current < self._item_list.count():
            self._item_list.setCurrentRow(current)
        self._item_list.blockSignals(False)
        _fit_rows(self._item_list)
        row = self._item_list.currentRow()
        self._show_last(doc.items[row].config if 0 <= row < len(doc.items) else "")
        self._confirm_count.setText(self._s.count_text())

    # ================================================================ 人点的

    def _take_fields(self) -> None:
        """名称、客户两格写回报价单（存之前、改完一格时）。"""
        self._s.take_fields(self._title.text(), self._customer.text())

    def _with_conn(self, fn):
        """开一条连接做一件事（打不开在页面底下说原因，回 None）。"""
        conn = self._connect()
        if conn is None:
            return None
        try:
            return fn(conn)
        finally:
            conn.close()

    def _persist_draft(self) -> None:
        """改了本单改动 / 确认 / 条目：这份报价文件存过就顺手把草稿写回去（下次一开照样在）；没存过的等「存成报价文件」。"""
        if self.doc is None or self.doc.id is None:
            return
        why = self._with_conn(self._s.persist_draft)
        if why:
            self.said.emit(why)

    def _on_title_edited(self) -> None:
        if self._s.set_title(self._title.text()):
            self._persist_draft()

    def _on_customer_edited(self) -> None:
        if self.doc is None or self._customer.text().strip() == self.doc.customer:
            return
        self._s.set_title(self._title.text())
        changed = self._with_conn(lambda conn: self._s.set_customer(conn, self._customer.text()))
        if changed:
            self._render()

    def _on_value_edited(self, key: str, text: str) -> None:
        if self.doc is None or self.computed is None:
            return
        got = self._with_conn(lambda conn: self._s.set_value(conn, key, text))
        if got is None:
            return
        ok, said = got
        self._render()
        if said:
            self.said.emit(said)

    def _on_value_reset(self, key: str) -> None:
        if self.doc is None:
            return
        said = self._with_conn(lambda conn: self._s.reset_value(conn, key))
        if said:
            self._render()
            self.said.emit(said)

    def _on_item_checked(self, row: QListWidgetItem) -> None:
        if self.doc is None:
            return
        self._s.confirm(str(row.data(_ROLE_ITEM)), row.checkState() == Qt.CheckState.Checked)
        self._confirm_count.setText(self._s.count_text())
        self._persist_draft()

    def _confirm_all(self) -> None:
        if self.doc is None:
            # 同一排的「存成报价文件」说「还没有报价。」（2026-11-26 查「点了没反应」的键：这三颗原先一个字都不说）
            self.said.emit(qt.NO_QUOTE)
            return
        self._s.confirm_all()
        self._fill_items()
        self._persist_draft()

    def _on_item_row(self, row: int) -> None:
        items = self.doc.items if self.doc is not None else []
        self._show_last(items[row].config if 0 <= row < len(items) else "")

    def _on_node_selected(self, key: str) -> None:
        """树上选中的是某一行（或它下面的格子）：摆那一行的「上次」。"""
        if self.doc is None or not key.startswith("item:"):
            return
        config = self._s.config_of(key)
        if config:
            self._show_last(config)

    def _show_last(self, config: str) -> None:
        line = self._s.last_line(config)
        self._last_label.setText(line)
        self._last_label.setVisible(bool(line))

    def _fill_knowledge(self) -> None:
        """有页（或读不出要说原因）时才摆那颗键；名字带页数（数据）。"""
        n = len(self._s.kb_pages) if self.doc is not None else 0
        self._kb_btn.setText(qt.knowledge_button(n))
        self._kb_btn.setVisible(self.doc is not None and bool(n or self._s.kb_why))

    def _knowledge_rows(self) -> list[tuple[str, str]]:
        return qt.knowledge_rows(self._s.kb_pages)

    def _show_knowledge(self) -> None:
        if not getattr(self._host, "_exec_dialogs", True):
            return
        from ui.widgets.quote_dialogs import QuoteKnowledgeDialog

        QuoteKnowledgeDialog(self._knowledge_rows(), self._kb_why, self._host.dialog_parent()).exec()

    def _add_whole_item(self) -> None:
        if self.doc is None:
            self.said.emit(qt.NO_QUOTE)
            return
        if not getattr(self._host, "_exec_dialogs", True):
            return
        from ui.widgets.quote_dialogs import WholeItemDialog

        dlg = WholeItemDialog(self._host.dialog_parent())
        if not dlg.exec():
            return
        name, amount = dlg.values()
        self.set_whole_item(name, amount)

    def set_whole_item(self, name: str, amount: str) -> str:
        if self.doc is None:
            return qt.NO_QUOTE
        said = self._with_conn(lambda conn: self._s.set_whole_item(conn, name, amount))
        if said is None:
            return ""
        self._render()
        self.said.emit(said)
        return said

    def _set_discount(self) -> None:
        """「让价」：还没有这一格就加一格 0，然后在计算明细里直接打开它来改。"""
        if self.doc is None:
            self.said.emit(qt.NO_QUOTE)
            return
        why = self._with_conn(self._s.ensure_discount)
        if why is None:
            return
        if why:
            self.said.emit(why)
            return
        self._render()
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

"""「录进 ERP」那一窗（2026-11-18，`bll/erp_api`）：把合同对上 ERP 的客户、项目、产品、销售合同摆给人看，
对不上的就地挑，点「录进 ERP」才录（铁律 2：参数原值回显、点了才执行）。

零业务逻辑：对法、问题、怎么录都在 `bll/erp_api/order_push.py`；这扇窗只摆 `Plan`、把人挑的交回 `order_push.choose_*`。
人挑过的客户 / 产品 / 项目由 `choose_*` 记进公司库（下次同名直接对上），所以要一个 `conn_factory`（开一次库、用完关）；
换了客户要按新客户重取项目与销售合同，所以要 `session`（ERP 会话，调用方开好、用完关）。

铁律 12：窗上只有名字、数据（ERP 那边的东西、合同上的值、「未对上」这种状态）与点完之后的一句结果
（`erpPushStatus`，没录成的原因）；不写怎么用、不在灰着的东西旁边说为什么。字在 `bll/widgets/erp_text.py`。
`QDialog` 不是 `QMessageBox`（后者在 PySide2 + offscreen 上必段错误，这扇窗要进 Win7 弹窗关）。

「加工要求」那一格能改（2026-11-23 用户：营运平时在 ERP 的「编辑加工要求」里把合同上没写全的补上，
「可以给营运人员在明言大脑上直接给出这个选项，填写完之后连着编辑的加工要求一起录入」）：窗右上一个多行框，一行一条
（就是 ERP 那一格里 `&` 隔开的一条），开窗时摆合同上读出来的那几行。人停手 `_REQ_DEBOUNCE_MS` 之后交给
`order_push.set_requirements`（包装方式、运输方式、工序、胶深对的产品跟着重推），再重摆别的格——**框里的字不重摆**
（重摆就把光标甩回开头）。点「录进 ERP」与取 `plan()` 之前先把还没交的那一下交掉。「还原」放回合同上原来那几行，
和原来一样时灰着。界面线程上等 ERP 的那几下（换客户、新建客户、胶深换了重拼新建产品）最多等 `UI_WAIT_S` 秒。

能新建、能搜（2026-11-24 用户：「需要能在erp里新建客户而不是只能对应已有客户，产品也要能新建」；拍板「能搜全部客户」）：
- 包装方式、运输方式两格下拉最后一项「新建包装方式 / 新建运输方式」，附加计费那一列多一项「新建「合同上的名字」」，
  新建产品那一窗里合同胶深 ERP 没有时一格「新建胶深「18mm」」（2026-12-04 用户「所有在erp里可以新建的都需要能新建」）：
  只记下来（`order_push.choose_new_entry` / `choose_fee`），录的时候先在 ERP 数据字典里备好（`bll/erp_api/datadict`）。
  包装、运输方式问名字用 `ask_name`（`QInputDialog` 的薄包装，用例打桩），缺省填合同上那一截；新加的那一个在下拉里写「名字（新建）」。
- 客户那一格能打字搜 ERP 全部客户（`plan.all_customers`，按包含、不分大小写），选中一家同下拉里挑；「新建客户」**永远是最后一项**
  （需方空着、或 ERP 里已有同名的写「新建客户」，名称在那一块里填）。没对上时那一格空着、占位「搜索」。
- 明细每一行的「ERP 产品」都是下拉（原先对上了的是死字、换不了）：对上的那一个、候选、「新建产品」（ERP 里没有启用着的同名产品才有，
  `order_push.may_create_product`），也能打字搜 ERP 全部产品。点「新建产品」那一刻才拼草稿（`order_push.plan_new_product`，对上了的行
  开窗时不算）；拼不成在窗底下说是哪一层、下拉退回原来那一个。

照 ERP 手工录单的样子摆（2026-12-02 用户：「在录入erp的界面里，需要直接跳出erp手动录入时用的模板，这样符合用户习惯」）：
- 表头几格的名字与先后照 ERP「新建加工销售订单」窗口（`/app/view/sellorder/Edit.js`，三对一行）：订单单号、订单日期、订单类型、
  客户、所属项目、业务员、联系人、联系电话、包装方式、运输方式、交货日期、送货地址、是否开票、统计分类，再接销售合同、审核到；
  加工要求在下面整宽一格。**业务员、联系人、联系电话、包装方式、运输方式、订单日期、交货日期、送货地址都能改**
  （业务员的下拉 = ERP 业务员名单，包装 / 运输方式的下拉 = ERP 数据字典那两份，同 ERP 窗口），改了交给 `order_push.set_header`，
  之后不再被合同 / 审单详情推出来的盖掉。订单单号、订单类型、是否开票、统计分类只摆（ERP 给、本厂资料给、随客户档案）。
- 明细几列照 ERP 订单明细表：订序、合同上的产品、产品名称（ERP 产品下拉）、单价、楼层编号、宽(弧长)、高、数量、销售合同行。
- 「新建产品」点了先开「新建产品」那一窗（`erp_new_product_dialog`，2026-12-02 拍板「逐层从 ERP 半成品里挑」）：一层一行，找得到的预选、
  找不到的人挑，点「新建这个产品」才算；取消、拼不成下拉退回原来那一个。
- 「工艺流程」那张表（2026-12-07 第 7 条，照 ERP「工艺流程」窗那一排勾选框）：每种产品一行、ERP 工序字典全部工序一列，勾着 = 要做；
  勾 / 不勾交给 `order_push.set_step`，加工要求那一格跟着重摆；不能新勾上的（中空、夹层，字典里没有先后的）那一格灰着，
  点它不响、原因不写（铁律 12）。审核时照勾的在 ERP 里加上、去掉（`approve.edit_processes`）。
- 旗滨这种大厂自己的产品结构代号（2026-12-08）：「合同上的产品」照单子摆代号，悬停是照它的写法规则写成的 ERP 产品名
  （`order_push.make_plan` 里 `terms.erp_name` 写的，对 ERP 产品、新建产品都用那个名字）。
- 一份合同分几单录（2026-12-07 第 2 条）：明细与附加计费各多一列「第几单」（能填，缺省 1），明细上面几颗一键分的键
  （`order_push.split_lines`）；明细加工费跟着各行走，那一格摆它数到的几单、不能改。录的时候一单一单录（`order_push.execute_split`），
  第一单的 JX 号当订单号，其余挂在这个文件夹上。2026-12-12 第 6 条：原「按加工单分」认的其实是工作表名，改叫「按工作表分」
  （工作表分不出两组不摆）；多「按楼层编号分」（`order_push.floor_prefix`，分不出两组不摆）；每一行「订序」那一格多一个勾，
  「勾选的分成一单」（`order_push.pick_into_part`，一行都没勾时灰着）把勾着的几行合成新的一单；「按产品分」、只有一单时不摆的
  「合成一单」照旧。分了几单时明细上面一行写「第 1 单 12 行、第 2 单 8 行」（数据）。勾着哪几行不存。
"""

from __future__ import annotations

from contextlib import contextmanager

from PySide6.QtCore import QStringListModel, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll.widgets import erp_text as _et
from ui.styles.loader import set_btn_role
from ui.widgets.cell_widgets import fit_rows, put_cell_widget
from ui.widgets.min_rows import keep_lines, keep_rows
from ui.widgets.date_field import DateField
from ui.widgets.note_line import NoteLine
from ui.widgets.tips import bare_placeholder, data_tip, item_data_tip
from ui.widgets.wrap_row import WrapRow

#: 人在「加工要求」框里停手多久才照新的几行重推（毫秒）
_REQ_DEBOUNCE_MS = 350


def ask_name(parent, title: str, label: str, text: str = "") -> str | None:
    """问一个名字（`QInputDialog` 的薄包装：包装方式、运输方式点了「新建」用；用例打桩，不弹真窗）。取消回 None。"""
    from PySide6.QtWidgets import QInputDialog

    got, ok = QInputDialog.getText(parent, title, label, text=text)
    return str(got) if ok else None


def _entries(rows, label) -> dict[str, dict]:
    """能搜的那几样：{摆在搜索里的字: 那一条}。同名的几条接上编号分开（铁律 3：不替人挑同名里的哪一家）。"""
    out: dict[str, dict] = {}
    counts: dict[str, int] = {}
    for row in rows or ():
        if not isinstance(row, dict) or str(row.get("Placed") or "T") == "F":
            continue
        text = label(row)
        if text:
            counts[text] = counts.get(text, 0) + 1
    for row in rows or ():
        if not isinstance(row, dict) or str(row.get("Placed") or "T") == "F":
            continue
        text = label(row)
        if not text:
            continue
        if counts.get(text, 0) > 1:
            text = f"{text}（{row.get('CTNo') or row.get('ItemNo') or row.get('ItemID') or ''}）"
        out.setdefault(text, row)
    return out


def _customer_label(c: dict) -> str:
    name = str(c.get("CTName") or "").strip()
    short = str(c.get("CTFName") or "").strip()
    return f"{name}（{short}）" if short and short != name else name


def _product_label(p: dict) -> str:
    return str(p.get("ItemName") or "").strip()


def _searchable(box: QComboBox, model: QStringListModel, on_pick) -> None:
    """下拉能打字搜：补全按包含、不分大小写，选中一条交给 `on_pick(字)`；打的字对不上就当没挑（不往下拉里加）。"""
    box.setEditable(True)
    box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    completer = QCompleter(model, box)
    completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    completer.setFilterMode(Qt.MatchFlag.MatchContains)
    completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
    completer.activated[str].connect(on_pick)
    box.setCompleter(completer)


def _item(text: str, *, editable: bool = False) -> QTableWidgetItem:
    it = QTableWidgetItem(str(text))
    flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
    if editable:
        flags |= Qt.ItemFlag.ItemIsEditable
    it.setFlags(flags)
    return it


class ErpPushDialog(QDialog):
    """`plan()` 交回人挑过的那一份；`exec()` 回 1 = 点了「录进 ERP」、而且 `plan.problems()` 是空的。"""

    def __init__(self, plan, *, session=None, conn_factory=None, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("erpPushDialog")
        self.setWindowTitle(_et.PUSH_TITLE)
        self.setModal(True)
        self.resize(1000, self._opening_height(parent))
        self._plan = plan
        self._session = session
        self._conn_factory = conn_factory
        self._filling = False
        #: 明细里勾着的几行（下标；「勾选的分成一单」用，不存，一键分 / 分完就清）
        self._picked: set = set()
        self._options: dict | None = None        # 新建客户那几格能挑的（第一次点「新建客户」时从 ERP 取）
        #: 能搜的 ERP 客户 / 产品（`_entries`）与补全用的字（几行产品下拉共用一份）
        self._customer_index = _entries(plan.all_customers, _customer_label)
        self._product_index = _entries(plan.catalog, _product_label)
        self._product_words = QStringListModel(list(self._product_index), self)
        self._req_timer = QTimer(self)
        self._req_timer.setSingleShot(True)
        self._req_timer.setInterval(_REQ_DEBOUNCE_MS)
        self._req_timer.timeout.connect(self._apply_requirements)
        self._build()
        self._put_requirements(plan.draft.get("requirements"))
        self._fill()

    @staticmethod
    def _opening_height(parent) -> int:
        """打开时多高：屏幕放得下就开到 860（明细、工序多露几行，2026-12-04「两栏实在太窄」），放不下按屏幕可用的高度，不矮于 560。"""
        from PySide6.QtGui import QGuiApplication

        screen = None
        try:
            screen = parent.screen() if parent is not None else None
        except (AttributeError, RuntimeError):
            screen = None
        screen = screen or QGuiApplication.primaryScreen()
        if screen is None:
            return 660
        return max(560, min(860, screen.availableGeometry().height() - 60))

    # ---- 摆 ----
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)
        # 上面那几块放进一个能滚的区里，窗底下那一句结果与「录进 ERP」「取消」钉在外面（2026-11-26：新建客户那一块、
        # 新建销售合同、附加计费、工序几张表一起露出来时窗的最小高度到 950 像素上下，1366×768 的屏幕上那一句与两颗键
        # 落在屏幕外面——点了「录进 ERP」不录的原因写在看不见的地方，就是「点了没反应」）
        self._body = QWidget()
        self._body.setObjectName("erpPushBody")
        v = QVBoxLayout(self._body)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        scroll = QScrollArea()
        scroll.setObjectName("erpPushScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self._body)
        outer.addWidget(scroll, 1)
        # 表头：名字与先后照 ERP「新建加工销售订单」窗口，三对一行（见文件头）
        plan = self._plan
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        self._djno = QLabel()
        self._djno.setObjectName("erpPushDjno")
        self._order_date = DateField(_et.FIELD_ORDER_DATE)
        self._order_date.setObjectName("erpPushOrderDate")
        self._order_date.date_chosen.connect(lambda text: self._on_header("order_date", text))
        self._so_type = QLabel()
        self._so_type.setObjectName("erpPushSoType")
        self._customer = QComboBox()
        self._customer.setObjectName("erpPushCustomer")
        self._customer.setAccessibleName(_et.FIELD_CUSTOMER)
        self._customer.activated.connect(self._on_customer)
        _searchable(self._customer, QStringListModel(list(self._customer_index), self), self._on_customer_search)
        bare_placeholder(self._customer.lineEdit(), "搜索")
        self._customer.lineEdit().editingFinished.connect(self._sync_customer_text)
        self._project = QComboBox()
        self._project.setObjectName("erpPushProject")
        self._project.setAccessibleName(_et.FIELD_PROJECT)
        self._project.activated.connect(self._on_project)
        # 新项目的名字（2026-12-13 用户「在录入erp界面的项目里面无法新建项目」）：挑了「新建项目」、或新客户的第一个项目才露出来
        self._new_project_name = QLineEdit()
        self._new_project_name.setObjectName("erpPushNewProjectName")
        self._new_project_name.setAccessibleName(_et.FIELD_NEW_PROJECT_NAME)
        bare_placeholder(self._new_project_name, _et.FIELD_NEW_PROJECT_NAME)
        self._new_project_name.editingFinished.connect(self._on_new_project_name)
        self._new_project_name.hide()
        project_cell = QWidget()
        project_row = QHBoxLayout(project_cell)
        project_row.setContentsMargins(0, 0, 0, 0)
        project_row.setSpacing(6)
        project_row.addWidget(self._project, 1)
        project_row.addWidget(self._new_project_name, 1)
        self._salesman = self._header_combo("erpPushSalesman", _et.FIELD_SALESMAN, "salesman",
                                            [n for n, _i in plan.salesmen])
        # 联系人：能写，也能从这一家在 ERP 里的联系人里挑（项目的、客户档案的；2026-12-07 第 1 条），挑了电话跟着换
        self._link_man = QComboBox()
        self._link_man.setObjectName("erpPushLinkMan")
        self._link_man.setAccessibleName(_et.FIELD_LINK_MAN)
        self._link_man.setEditable(True)
        self._link_man.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        bare_placeholder(self._link_man.lineEdit(), _et.FIELD_LINK_MAN)
        self._link_man.activated.connect(self._on_contact)
        self._link_man.lineEdit().editingFinished.connect(
            lambda: self._on_header("link_man", self._link_man.lineEdit().text()))
        self._link_tel = self._header_edit("erpPushLinkTel", _et.FIELD_LINK_TEL, "link_tel")
        # 项目地区（照 ERP 的地区表挑，`erp_region_dialog`）、编号（客户合同号 / 订单号，能改；2026-12-07 第 3、4 条）
        self._area = QPushButton()
        self._area.setObjectName("erpPushProjectArea")
        self._area.setAccessibleName(_et.FIELD_PROJECT_AREA)
        set_btn_role(self._area, "outline")
        self._area.clicked.connect(self.pick_area)
        self._cno = self._header_edit("erpPushCno", _et.FIELD_CNO, "cno")
        self._pack = self._header_combo("erpPushPack", _et.FIELD_PACK, "pack_type", plan.pack_options or list(
            dict.fromkeys(str(v) for v in (plan.settings.get("pack_types") or {}).values() if str(v).strip())),
            new_key="pack")
        self._fh = self._header_combo("erpPushFh", _et.FIELD_FH, "fh_type", plan.fh_options or list(
            dict.fromkeys(str(v) for v in (plan.settings.get("delivery_fh") or {}).values() if str(v).strip())),
            new_key="tran")
        self._delivery = DateField(_et.FIELD_DELIVERY)
        self._delivery.setObjectName("erpPushDelivery")
        self._delivery.date_chosen.connect(lambda text: self._on_header("delivery_date", text))
        self._dly_addr = self._header_edit("erpPushDlyAddr", _et.FIELD_DLY_ADDR, "dly_addr")
        self._needinv = QLabel()
        self._needinv.setObjectName("erpPushNeedinv")
        self._category = QLabel()
        self._category.setObjectName("erpPushCategory")
        self._contract = QComboBox()
        self._contract.setObjectName("erpPushContract")
        self._contract.setAccessibleName(_et.FIELD_CONTRACT)
        self._contract.activated.connect(self._on_contract)
        self._contract_label = QLabel(_et.FIELD_CONTRACT)
        self._approve = QComboBox()
        self._approve.setObjectName("erpPushApprove")
        self._approve.setAccessibleName(_et.FIELD_APPROVE)
        for value, name in _et.APPROVE_LEVELS:
            self._approve.addItem(name, value)
        self._approve.activated.connect(self._on_approve)
        pairs = [(_et.FIELD_DJNO, self._djno), (_et.FIELD_ORDER_DATE, self._order_date),
                 (_et.FIELD_SO_TYPE, self._so_type), (_et.FIELD_CNO, self._cno), (_et.FIELD_CUSTOMER, self._customer),
                 (_et.FIELD_PROJECT, project_cell), (_et.FIELD_PROJECT_AREA, self._area), (_et.FIELD_SALESMAN, self._salesman),
                 (_et.FIELD_LINK_MAN, self._link_man), (_et.FIELD_LINK_TEL, self._link_tel),
                 (_et.FIELD_PACK, self._pack), (_et.FIELD_FH, self._fh),
                 (_et.FIELD_DELIVERY, self._delivery), (_et.FIELD_DLY_ADDR, self._dly_addr),
                 (_et.FIELD_NEEDINV, self._needinv), (_et.FIELD_CATEGORY, self._category),
                 (self._contract_label, self._contract), (_et.FIELD_APPROVE, self._approve)]
        for n, (label, widget) in enumerate(pairs):
            row, col = divmod(n, 3)
            grid.addWidget(label if isinstance(label, QLabel) else QLabel(label), row, col * 2)
            grid.addWidget(widget, row, col * 2 + 1)
        for col in (1, 3, 5):
            grid.setColumnStretch(col, 1)
        v.addLayout(grid)
        self._build_new_customer()
        v.addWidget(self._new_cust)
        v.addLayout(self._build_requirements())

        self._new_title = QLabel(_et.FIELD_NEW_CONTRACT)
        self._new_title.setObjectName("erpPushNewTitle")
        v.addWidget(self._new_title)
        self._new = QTableWidget(0, len(_et.NEW_CONTRACT_COLUMNS))
        self._new.setObjectName("erpPushNewContract")
        self._new.setHorizontalHeaderLabels(list(_et.NEW_CONTRACT_COLUMNS))
        self._new.verticalHeader().setVisible(False)
        self._new.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        self._new.itemChanged.connect(self._on_new_cell)
        keep_rows(self._new)                            # 起码看得见三行（铁律 13）
        v.addWidget(self._new, 1)

        # 明细那一行：名字，靠右几颗一键分的键（放不下就折行，`WrapRow`）；「勾选的分成一单」摆在「按楼层编号分」后面。
        # 分了几单时下面另起一行「第 1 单 12 行、第 2 单 8 行」（数据，一行、放不下省略、全文在悬停；挤在键旁边几单就看不全）
        lines_head = WrapRow(spacing=6)
        lines_head.addWidget(QLabel(_et.FIELD_LINES))
        lines_head.add_stretch()
        from bll.erp_api import order_push as _op

        self._split_btns: dict = {}
        for mode, name in zip(_op.SPLIT_MODES, _et.SPLIT_BUTTONS):
            btn = QPushButton(name)
            btn.setObjectName(f"erpPushSplit_{mode}")
            set_btn_role(btn, "ghost")
            btn.clicked.connect(lambda _c=False, m=mode: self.split(m))
            lines_head.addWidget(btn)
            self._split_btns[mode] = btn
            if mode == "floor":
                picked = QPushButton(_et.SPLIT_PICKED)
                picked.setObjectName("erpPushSplit_picked")
                set_btn_role(picked, "ghost")
                picked.setEnabled(False)
                picked.clicked.connect(lambda _c=False: self.pick_into_part())
                lines_head.addWidget(picked)
                self._split_btns["picked"] = picked
        v.addLayout(lines_head)
        self._parts_line = NoteLine()
        self._parts_line.setObjectName("erpPushPartsLine")
        self._parts_line.setVisible(False)
        v.addWidget(self._parts_line)
        self._lines = QTableWidget(0, len(_et.LINE_COLUMNS))
        self._lines.setObjectName("erpPushLines")
        self._lines.setHorizontalHeaderLabels(list(_et.LINE_COLUMNS))
        self._lines.verticalHeader().setVisible(False)
        # 单价那一格在单子上没写、和合同对不上、照约定价补的几行里能填（2026-12-07 第 5 条）；别的格子不给改（`_item` 的旗）
        self._lines.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        self._lines.itemChanged.connect(self._on_line_cell)
        keep_rows(self._lines)
        v.addWidget(self._lines, 2)

        self._fees_title = QLabel(_et.FIELD_FEES)
        self._fees_title.setObjectName("erpPushFeesTitle")
        v.addWidget(self._fees_title)
        self._fees = QTableWidget(0, len(_et.FEE_COLUMNS))
        self._fees.setObjectName("erpPushFees")
        self._fees.setHorizontalHeaderLabels(list(_et.FEE_COLUMNS))
        self._fees.verticalHeader().setVisible(False)
        # 合同上写了单价没写几个的那几行（「调弧费 200元/个」）数量那一格能填（2026-12-07 第 5 条）
        self._fees.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        self._fees.itemChanged.connect(self._on_fee_cell)
        keep_rows(self._fees)
        v.addWidget(self._fees, 1)

        self._procs_title = QLabel(_et.FIELD_PROCESSES)
        self._procs_title.setObjectName("erpPushProcessesTitle")
        v.addWidget(self._procs_title)
        self._procs = QTableWidget(0, len(_et.PROCESS_COLUMNS))
        self._procs.setObjectName("erpPushProcesses")
        self._procs.setHorizontalHeaderLabels(list(_et.PROCESS_COLUMNS))
        self._procs.verticalHeader().setVisible(False)
        self._procs.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        keep_rows(self._procs)
        v.addWidget(self._procs, 1)

        # 工艺流程（2026-12-07 第 7 条）：照 ERP「工艺流程」窗那一排勾选框，每种产品一行、ERP 工序字典全部工序一列
        self._flow_title = QLabel(_et.FIELD_FLOW)
        self._flow_title.setObjectName("erpPushFlowTitle")
        v.addWidget(self._flow_title)
        self._flow = QTableWidget(0, 1)
        self._flow.setObjectName("erpPushFlow")
        self._flow.verticalHeader().setVisible(False)
        self._flow.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._flow.itemChanged.connect(self._on_flow_cell)
        keep_rows(self._flow)
        v.addWidget(self._flow, 1)
        self._flow_keys: list = []
        self._flow_names: list = []

        self._status = QLabel("")
        self._status.setObjectName("erpPushStatus")
        self._status.setWordWrap(True)
        outer.addWidget(self._status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self._ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._ok.setText(_et.PUSH_OK)
        self._ok.setObjectName("erpPushOk")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_et.PUSH_CANCEL)
        buttons.accepted.connect(self.try_accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

    def _build_requirements(self) -> QVBoxLayout:
        """右上那一块：「加工要求」名字 + 「还原」+ 多行框（一行一条；没有占位字，铁律 12）。"""
        box = QVBoxLayout()
        box.setSpacing(6)
        head = QHBoxLayout()
        title = QLabel(_et.FIELD_REQUIREMENTS)
        title.setObjectName("erpPushRequirementsTitle")
        head.addWidget(title)
        head.addStretch(1)
        self._req_reset = QPushButton(_et.REQ_RESET)
        self._req_reset.setObjectName("erpPushRequirementsReset")
        self._req_reset.setAutoDefault(False)          # 不然在别的格里按回车就按下了它
        set_btn_role(self._req_reset, "ghost")
        self._req_reset.clicked.connect(self._reset_requirements)
        head.addWidget(self._req_reset)
        box.addLayout(head)
        self._req = QPlainTextEdit()
        self._req.setObjectName("erpPushRequirements")
        self._req.setAccessibleName(_et.FIELD_REQUIREMENTS)
        self._req.setTabChangesFocus(True)
        # 原先 setMinimumHeight(150)，被 base.qss 的 min-height 盖成一行高（`min_rows` 文件头）；六行是原来那 150 像素的意思
        keep_lines(self._req, 6)
        self._req.textChanged.connect(self._on_requirements_text)
        box.addWidget(self._req, 1)
        return box

    def _header_combo(self, name: str, title: str, key: str, options: list, *, new_key: str = "") -> QComboBox:
        """表头能挑的一格（业务员 / 包装方式 / 运输方式）：下拉 = ERP 那一份，能打字搜；挑了交给 `order_push.set_header`。
        `new_key`（pack / tran）：下拉最后一项「新建…」，挑了问名字、交给 `order_push.choose_new_entry`。"""
        box = QComboBox()
        box.setObjectName(name)
        box.setAccessibleName(title)
        words = [str(x) for x in options if str(x).strip()]
        box.setProperty("erpOptions", words)
        box.setProperty("erpNewKey", new_key)
        for word in words:
            box.addItem(word, word)
        if new_key:
            box.addItem(_et.NEW_DICT_ITEMS[new_key], {_et.NEW_DICT_KEY: new_key})
        box.activated.connect(lambda i, k=key, b=box: self._on_header(k, b.itemData(i) or b.itemText(i)))
        _searchable(box, QStringListModel(words, self), lambda text, k=key: self._on_header(k, text))
        box.lineEdit().editingFinished.connect(lambda b=box: self._sync_combo_text(b))
        return box

    def _header_edit(self, name: str, title: str, key: str) -> QLineEdit:
        """表头能写的一格（联系人 / 联系电话 / 送货地址）：写完（回车、离开这一格）交给 `order_push.set_header`。"""
        edit = QLineEdit()
        edit.setObjectName(name)
        edit.setAccessibleName(title)
        bare_placeholder(edit, title)
        edit.editingFinished.connect(lambda k=key, e=edit: self._on_header(k, e.text()))
        return edit

    @staticmethod
    def _put_combo(box: QComboBox, value: str, *, new: bool = False) -> None:
        """把现在的值摆进下拉（ERP 那一份里没有的也摆上，人一眼看得到填的是什么）；空着就空着。
        `new`：这个值是人点「新建」记下的（写「名字（新建）」）；能新建的那两格最后一项是「新建…」。"""
        value = str(value or "").strip()
        new_key = str(box.property("erpNewKey") or "")
        box.blockSignals(True)
        try:
            words = list(box.property("erpOptions") or [])
            box.clear()
            for word in words:
                box.addItem(word, word)
            if value and box.findData(value) < 0:
                box.addItem(value + (_et.LAYER_NEW_MARK if new else ""), value)
            if new_key:
                box.addItem(_et.NEW_DICT_ITEMS[new_key], {_et.NEW_DICT_KEY: new_key})
            index = box.findData(value) if value else -1
            box.setCurrentIndex(index)
            box.lineEdit().setText(box.itemText(index) if index >= 0 else "")
        finally:
            box.blockSignals(False)

    def _sync_combo_text(self, box: QComboBox) -> None:
        """打了几个字没挑就走开：那一格摆回现在的值。"""
        if self._filling:
            return
        shown = box.itemText(box.currentIndex()) if box.currentIndex() >= 0 else ""
        if box.lineEdit().text() != shown:
            box.lineEdit().setText(shown)

    def _fill_header(self) -> None:
        """表头那几格摆 `Plan` 现在的值（ERP 给的、本厂资料给的、随客户档案的只摆）。"""
        plan = self._plan
        settings = plan.settings or {}
        defaults = settings.get("order_defaults") or {}
        self._djno.setText(str(getattr(plan, "resume_djno", "") or ""))
        self._order_date.setText(plan.order_date or "")
        self._so_type.setText(str(defaults.get("SoTypeName") or "") or _et.NOT_GIVEN)
        self._put_combo(self._salesman, plan.salesman)
        self._put_contacts()
        self._link_tel.setText(plan.link_tel or "")
        self._area.setText(plan.project_area or _et.NOT_GIVEN)
        self._cno.setText(plan.cno or "")
        entries = getattr(plan, "new_entries", None) or {}
        self._put_combo(self._pack, plan.pack_type, new=bool(plan.pack_type) and entries.get("pack") == plan.pack_type)
        self._put_combo(self._fh, plan.fh_type, new=bool(plan.fh_type) and entries.get("tran") == plan.fh_type)
        self._delivery.setText(plan.delivery_date or "")
        self._dly_addr.setText(plan.dly_addr or "")
        category = str((plan.customer or {}).get("FCat") or "")
        needinv = ((settings.get("by_category") or {}).get(category) or {}).get("Needinv", defaults.get("Needinv"))
        self._needinv.setText({"1": "是", "0": "否"}.get(str(needinv).strip(), _et.NOT_GIVEN) if needinv is not None
                              else _et.NOT_GIVEN)
        self._category.setText(category or _et.NOT_GIVEN)

    def _build_new_customer(self) -> None:
        """新建客户那一块：人点了客户下拉里的「新建客户」才露出来；几格的值改了就交回 `order_push.choose_new_customer`。"""
        names = _et.NEW_CUSTOMER_FIELDS
        self._new_cust = QGroupBox(_et.FIELD_NEW_CUSTOMER)
        self._new_cust.setObjectName("erpPushNewCustomer")
        grid = QFormLayout(self._new_cust)
        grid.setSpacing(6)
        self._nc: dict = {}
        for key in ("name", "fcat", "province", "city", "district", "region", "salesman", "contract", "linkman", "tel"):
            if key == "contract":
                w = QCheckBox(names[key])
                w.toggled.connect(self._on_new_customer_field)
            elif key in ("fcat", "province", "city", "district", "region", "salesman"):
                w = QComboBox()
                w.activated.connect(self._on_new_customer_field)
            else:
                w = QLineEdit()
                w.editingFinished.connect(self._on_new_customer_field)
            w.setObjectName(f"erpPushNewCustomer_{key}")
            w.setAccessibleName(names[key])
            self._nc[key] = w
            if key == "contract":
                grid.addRow(w)
            else:
                grid.addRow(names[key], w)
        self._new_cust.hide()

    def _fill(self) -> None:
        plan = self._plan
        self._filling = True
        try:
            self._customer.clear()
            options = ([plan.customer] if plan.customer is not None else []) + [
                c for c in plan.customer_candidates if plan.customer is None or c.get("CTNo") != plan.customer.get("CTNo")]
            for c in options:
                self._customer.addItem(str(c.get("CTName") or c.get("CTNo")), c)
            wanted = str(plan.draft.get("customer") or "").strip()
            from bll.erp_api import match

            same = bool(wanted) and any(match.norm(c.get("CTName")) == match.norm(wanted)
                                        or match.norm(c.get("CTFName")) == match.norm(wanted)
                                        for c in [*options, *plan.all_customers])
            name = "" if same else wanted
            if plan.customer is None and plan.new_customer is not None:
                name = str(plan.new_customer.name or "").strip()
            # 「新建客户」永远是最后一项（2026-11-24）：需方空着、ERP 里已有同名的也有，名称在那一块里填
            self._customer.addItem(_et.new_customer(name), {_et.NEW_CUSTOMER_KEY: "" if same else wanted})
            if plan.customer is not None:
                self._customer.setCurrentIndex(0)
            elif plan.new_customer is not None:
                self._customer.setCurrentIndex(self._customer.count() - 1)
            else:
                self._customer.setCurrentIndex(-1)
            self._new_cust.setVisible(plan.customer is None and plan.new_customer is not None)
            self._project.clear()
            # 对上的那一个、候选，再接这个客户名下别的项目（2026-11-26：对上了 / 记住过一个时候选是空的，原先下拉里只有它和
            # 「不挂项目」——对错了换不了）；按项目编号去重
            projects: list = []
            seen: set = set()
            for p in ([plan.project] if plan.project else []) + list(plan.project_candidates) + list(plan.all_projects):
                code = str((p or {}).get("ProjectCode") or "")
                if not p or code in seen:
                    continue
                seen.add(code)
                projects.append(p)
            for p in projects:
                self._project.addItem(str(p.get("ProjectName") or p.get("ProjectCode")), p)
            # 「新建项目」：挑了客户就永远在（2026-12-13 用户「在录入erp界面的项目里面无法新建项目」——原先只在合同上写了项目名、
            # 客户名下又没有这个名字时才摆，名字也改不了）。合同上写的名字客户名下没有就预填它；名字在旁边那一格里写、能改
            wanted = str(plan.draft.get("project_name") or "").strip()
            if any(str(p.get("ProjectName") or "").strip() == wanted for p in projects):
                wanted = ""
            new_at = -1
            if plan.customer is not None:
                new_at = self._project.count()
                self._project.addItem(_et.new_project(plan.new_project or wanted), {_et.NEW_PROJECT_KEY: wanted})
            self._project.addItem(_et.NO_PROJECT, None)
            new_chosen = plan.project is None and (bool(plan.new_project) or plan.new_project_wanted)
            if plan.project:
                self._project.setCurrentIndex(0)
            elif new_chosen and new_at >= 0:
                self._project.setCurrentIndex(new_at)
            else:
                self._project.setCurrentIndex(self._project.count() - 1)
            fresh = plan.customer is None and plan.new_customer is not None
            if fresh:                               # 新客户：第一个项目跟客户一起建，这一单挂它（名字照样能改）
                self._project.clear()
                self._project.addItem(_et.new_project(plan.new_customer.first_project()), None)
            self._project.setEnabled(not fresh)
            self._new_project_name.setVisible(fresh or (new_chosen and new_at >= 0))
            self._new_project_name.setText(plan.new_customer.first_project() if fresh else plan.new_project)
            self._fill_header()
            self._fill_contract()
            self._approve.setCurrentIndex(max(0, self._approve.findData(plan.approve_until)))
            self._fill_new()
            self._fill_lines()
            self._fill_fees()
            self._fill_processes()
            self._fill_flow()
        finally:
            self._filling = False

    def _fill_flow(self) -> None:
        """「工艺流程」那张勾选表照 `order_push.flow_table` 摆：勾着 = 这一种产品要做；不能改的那一格灰着（原因只在点它时说）。"""
        from bll.erp_api import order_push

        names, rows = order_push.flow_table(self._plan)
        self._flow_title.setVisible(bool(rows))
        self._flow.setVisible(bool(rows))
        was = self._flow.blockSignals(True)
        try:
            self._flow.clear()
            self._flow.setColumnCount(1 + len(names))
            self._flow.setHorizontalHeaderLabels([_et.FLOW_PRODUCT, *names])
            self._flow.setRowCount(len(rows))
            self._flow_keys = [r.key for r in rows]
            self._flow_names = list(names)
            for r, row in enumerate(rows):
                head = _item(row.product)
                item_data_tip(head, row.product)
                self._flow.setItem(r, 0, head)
                for c, wip in enumerate(names, 1):
                    checked, why = order_push.step_cell(self._plan, row, wip)
                    cell = QTableWidgetItem("")
                    flags = Qt.ItemFlag.ItemIsSelectable
                    if not why:
                        flags |= Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
                    cell.setFlags(flags)
                    cell.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                    self._flow.setItem(r, c, cell)
        finally:
            self._flow.blockSignals(was)
        self._flow.resizeColumnsToContents()
        fit_rows(self._flow)

    def _on_flow_cell(self, cell: QTableWidgetItem) -> None:
        """勾 / 不勾一道工序：交给 `order_push.set_step`，加工要求那一格跟着重摆；排到下一轮重摆这张表（在这一格自己的
        信号里重摆整张表会把正在点的那一下弄丢）。"""
        from bll.erp_api import order_push

        if self._filling or cell.column() == 0:
            return
        r, c = cell.row(), cell.column()
        if r >= len(self._flow_keys) or c - 1 >= len(self._flow_names):
            return
        self._flush_requirements()
        why = order_push.set_step(self._plan, self._flow_keys[r], self._flow_names[c - 1],
                                  cell.checkState() == Qt.CheckState.Checked)
        self._status.setText(why)
        self._put_requirements(self._plan.draft.get("requirements"))
        QTimer.singleShot(0, self._fill_flow)

    def _fill_processes(self) -> None:
        needs = self._plan.processes
        self._procs_title.setVisible(bool(needs))
        self._procs.setVisible(bool(needs))
        self._procs.setRowCount(len(needs))
        for r, need in enumerate(needs):
            quote = _item(need.quote)
            item_data_tip(quote, need.quote)
            for c, cell in enumerate((_item(need.wip), _item(need.product), quote)):
                self._procs.setItem(r, c, cell)
            box = QComboBox()
            box.setObjectName("erpPushProcessPick")
            box.setAccessibleName(_et.PROCESS_COLUMNS[3])
            for target, label in need.options:
                box.addItem(label, target)
            box.setCurrentIndex(box.findData(need.target) if need.target else -1)
            box.activated.connect(lambda i, row=r, b=box: self._on_process(row, b.itemData(i)))
            put_cell_widget(self._procs, r, 3, box)
        self._procs.resizeColumnsToContents()
        fit_rows(self._procs)

    def _fill_fees(self) -> None:
        fees = self._plan.fees
        self._fees_title.setVisible(bool(fees))
        self._fees.setVisible(bool(fees))
        self._fees.setRowCount(len(fees))
        from bll.erp_api import order_push

        for r, fee in enumerate(fees):
            fill_qty = order_push.fee_qty_editable(fee)
            qty_text = (_et.num(fee.qty) if fill_qty
                        else _et.num(fee.qty) + (fee.unit if fee.qty is not None else ""))
            for c, text in enumerate((fee.name, qty_text, _et.num(fee.price), _et.num(fee.amount))):
                cell = _item(text, editable=fill_qty and c == _et.FEE_QTY_COL)
                if fill_qty and c == _et.FEE_QTY_COL:
                    item_data_tip(cell, fee.unit)
                self._fees.setItem(r, c, cell)
            box = QComboBox()
            box.setObjectName("erpPushFeePick")
            box.setAccessibleName(_et.FEE_COLUMNS[_et.FEE_PICK_COL])
            for target, label in fee.options:
                box.addItem(label, target)
            box.setCurrentIndex(box.findData(fee.pick()) if fee.target else -1)
            box.activated.connect(lambda i, row=r, b=box: self._on_fee(row, b.itemData(i)))
            put_cell_widget(self._fees, r, _et.FEE_PICK_COL, box)
            # 录进第几单：手填附加费能填；明细加工费跟着各行走，摆它数到的那几单（数据），不能改
            line_fee = fee.target.startswith("line:")
            part_text = ("、".join(str(n) for n in order_push.fee_parts(self._plan, fee)) if line_fee
                         else str(order_push.part_of(fee.part)))
            self._fees.setItem(r, _et.FEE_PART_COL, _item(part_text, editable=not line_fee))
        self._fees.resizeColumnsToContents()
        fit_rows(self._fees)

    def _fill_contract(self) -> None:
        from bll.erp_api import sales_contract

        plan = self._plan
        shown = bool(plan.contract_required)
        self._contract.setVisible(shown)
        self._contract_label.setVisible(shown)
        self._contract.clear()
        if not shown:
            return
        for choice in plan.contract_candidates:
            self._contract.addItem(sales_contract.describe(choice), choice)
        self._contract.addItem(_et.NEW_CONTRACT, None)
        if plan.contract_mode == "existing" and plan.contract is not None:
            idx = next((i for i, c in enumerate(plan.contract_candidates) if c.djno == plan.contract.djno), -1)
            if idx < 0:
                self._contract.insertItem(0, sales_contract.describe(plan.contract), plan.contract)
                idx = 0
            self._contract.setCurrentIndex(idx)
        elif plan.contract_mode == "new":
            self._contract.setCurrentIndex(self._contract.count() - 1)
        else:
            self._contract.setCurrentIndex(-1)

    def _fill_new(self) -> None:
        plan = self._plan
        shown = plan.contract_required and plan.contract_mode == "new"
        self._new_title.setVisible(shown)
        self._new.setVisible(shown)
        self._new.setRowCount(len(plan.new_contract) if shown else 0)
        if not shown:
            return
        for r, row in enumerate(plan.new_contract):
            cells = (row.item.get("ItemName") or row.product, _et.num(row.area), _et.num(row.price),
                     _et.num(row.amount), row.commission, row.rebate)
            for c, text in enumerate(cells):
                self._new.setItem(r, c, _item(text, editable=c in _et.NEW_CONTRACT_EDITABLE))
        self._new.resizeColumnsToContents()

    def _fill_lines(self) -> None:
        from bll.erp_api import sales_contract

        plan = self._plan
        self._lines.setRowCount(len(plan.lines))
        by_lid = {c["LID"]: c for c in (plan.contract.lines if plan.contract is not None else [])}
        cline = _et.LINE_CONTRACT_COL
        from bll.erp_api import order_push

        # 勾选（2026-12-12 第 6 条）：勾在「订序」那一格上；只有一行时不给勾（没得分）
        checkable = len(plan.lines) > 1
        self._picked = {i for i in self._picked if 0 <= i < len(plan.lines)} if checkable else set()
        for r, line in enumerate(plan.lines):
            # 合同上的产品：单子上写的（旗滨那种产品结构代号、员工照客户写法开的名字照原样摆，写成的 ERP 产品名与按本厂缺省补了
            # 什么在悬停里，`terms.erp_name` / `product_name.spelled`，2026-12-13）
            cells = (str(r + 1), line.get("code") or line["product"], "", _et.num(line["price"]), line["glass_no"],
                     _et.num(line["width"]),
                     _et.num(line["height"]), _et.num(line["qty"]), "", order_push.line_drawing(line),
                     str(order_push.part_of(line.get("part"))))
            for c, text in enumerate(cells):
                cell = _item(text, editable=(c == _et.LINE_PRICE_COL and order_push.price_editable(line))
                             or c == _et.LINE_PART_COL)
                if c == _et.LINE_PICK_COL and checkable:
                    cell.setFlags(cell.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    cell.setCheckState(Qt.CheckState.Checked if r in self._picked else Qt.CheckState.Unchecked)
                if c == _et.LINE_PRICE_COL:
                    item_data_tip(cell, _et.price_tip(line))
                elif c == 1 and line.get("code"):
                    item_data_tip(cell, "\n".join([line["product"], *(line.get("spelled") or [])]))
                elif c == _et.LINE_DRAWING_COL:
                    item_data_tip(cell, text)                   # 图号常很长、列窄时截短，悬停是全文
                self._lines.setItem(r, c, cell)
            put_cell_widget(self._lines, r, _et.LINE_PRODUCT_COL, self._product_box(r, line))
            self._lines.removeCellWidget(r, cline)      # 上一次摆的挑合同行的下拉（挑过之后这一格换成字）
            if plan.contract_mode == "existing" and plan.contract is not None:
                if r in plan.contract.links and plan.contract.links[r] in by_lid:
                    self._lines.setItem(r, cline, _item(sales_contract.line_text(by_lid[plan.contract.links[r]])))
                elif r in plan.contract.ambiguous or r in plan.contract.missing or line["item"] is None:
                    # 同一种产品合同里有几行：挑一行；这一行的产品不在合同里（2026-12-04）：合同里每一行都摆出来，挑了就用那一行的产品
                    lids = plan.contract.ambiguous.get(r) or [c["LID"] for c in plan.contract.lines]
                    box = QComboBox()
                    box.setObjectName("erpPushContractLinePick")
                    box.setAccessibleName(_et.LINE_COLUMNS[cline])
                    if r not in plan.contract.ambiguous:
                        box.addItem(_et.UNMATCHED, None)    # 摆着「未对上」：挑一行合同才换
                    for lid in lids:
                        box.addItem(sales_contract.line_text(by_lid.get(lid) or {}), lid)
                    box.setCurrentIndex(0 if r not in plan.contract.ambiguous else -1)
                    box.activated.connect(lambda i, row=r, b=box: self._on_contract_line(row, b.itemData(i)))
                    put_cell_widget(self._lines, r, cline, box)
                else:
                    self._lines.setItem(r, cline, _item(_et.UNMATCHED))
        self._lines.resizeColumnsToContents()
        fit_rows(self._lines)
        # 一键分的键：工作表名（照单据格式读出来的才有）分不出两组不摆「按工作表分」，楼层编号分不出两组不摆「按楼层编号分」，
        # 只有一行不摆「勾选的分成一单」（一行都没勾时灰着）与「按产品分」，只有一单不摆「合成一单」
        self._split_btns["sheet"].setVisible(len({ln.get("group") or "" for ln in plan.lines} - {""}) > 1)
        self._split_btns["floor"].setVisible(order_push.split_groups(plan, "floor") > 1)
        self._split_btns["picked"].setVisible(checkable)
        self._split_btns["picked"].setEnabled(bool(self._picked))
        self._split_btns["product"].setVisible(len(plan.lines) > 1)
        self._split_btns["one"].setVisible(len(order_push.parts(plan)) > 1)
        counts = order_push.parts_count(plan)
        self._parts_line.setText(_et.parts_line(counts) if len(counts) > 1 else "")
        self._parts_line.setVisible(len(counts) > 1)

    def _product_box(self, row: int, line: dict) -> QComboBox:
        """第 row 行的「ERP 产品」下拉（2026-11-24 每一行都是下拉）：对上的那一个、候选、「新建产品」；能打字搜 ERP 全部产品。"""
        from bll.erp_api import match, order_push

        plan = self._plan
        box = QComboBox()
        box.setObjectName("erpPushProductPick")
        box.setAccessibleName(_et.LINE_COLUMNS[_et.LINE_PRODUCT_COL])
        current = line["item"]
        if order_push.is_new_item(current):
            box.addItem(_et.new_product(current.get("ItemName", ""), current.get("ItemNo", "")), current)
            draft = plan.product_drafts.get(match.norm(line["product"]))
            data_tip(box, draft.summary() if draft is not None else "")
        elif current is not None:
            box.addItem(_et.product_text(current), current)
        for cand in line["candidates"]:
            if current is not None and cand.get("ItemID") == current.get("ItemID"):
                continue
            box.addItem(_et.product_text(cand), cand)
        if order_push.may_create_product(plan, row):
            draft = plan.product_drafts.get(match.norm(line["product"]))
            form = draft.form if draft is not None and draft.form else {}
            label = form.get("itemname") or line["product"]
            box.addItem(_et.new_product(label, form.get("itemno", "")), {_et.NEW_PRODUCT_KEY: row})
        box.setCurrentIndex(0 if current is not None else -1)
        box.activated.connect(lambda i, r=row, b=box: self._on_product(r, b.itemData(i), b))
        _searchable(box, self._product_words, lambda text, r=row, b=box: self._on_product_search(r, text, b))
        if current is None:
            bare_placeholder(box.lineEdit(), "搜索")
        return box

    # ---- 加工要求 ----
    def _put_requirements(self, lines) -> None:
        """把几行摆进框里（不算人改的：不起计时、不重推）。"""
        from bll.erp_api import order_push

        self._req.blockSignals(True)
        try:
            self._req.setPlainText("\n".join(order_push.requirement_lines(lines)))
        finally:
            self._req.blockSignals(False)
        self._sync_requirements_reset()

    def _sync_requirements_reset(self) -> None:
        from bll.erp_api import order_push

        now = order_push.requirement_lines(self._req.toPlainText(),
                                           str(self._plan.settings.get("requirements_join") or ""))
        self._req_reset.setEnabled(now != order_push.requirements_default(self._plan))

    def _on_requirements_text(self) -> None:
        self._req_timer.start()
        self._sync_requirements_reset()

    def _apply_requirements(self) -> None:
        """框里现在的几行交给 `order_push.set_requirements`；变了就重摆别的格（框里的字不动）。"""
        from bll.erp_api import order_push
        from bll.erp_api.session import ErpError

        self._req_timer.stop()
        try:
            with self._waiting():
                changed = order_push.set_requirements(self._plan, self._req.toPlainText(), session=self._session)
        except ErpError as exc:
            self._status.setText(exc.said)
            changed = True
        if changed:
            self._fill()
        self._sync_requirements_reset()

    def _reset_requirements(self) -> None:
        """「还原」：放回程序排好的那一份（合同上那几行按 ERP 工序一道一行、没写的工序补上工序名）。"""
        from bll.erp_api import order_push

        self._put_requirements(order_push.requirements_default(self._plan))
        self._apply_requirements()

    def _refresh_steps(self) -> None:
        """产品、工序、附加计费换了：重算每一行的工序，加工要求那一格照新的工序摆（人没改过就整份重排，改过只插新冒出来的工序名）。"""
        from bll.erp_api import order_push
        from bll.erp_api.session import ErpError

        self._flush_requirements()
        try:
            with self._waiting():
                order_push.refresh_steps(self._session, self._plan)
        except ErpError as exc:
            self._status.setText(exc.said)
        self._put_requirements(self._plan.draft.get("requirements"))
        self._fill_flow()

    def _on_header(self, key: str, value) -> None:
        """表头一格改了（业务员、联系人、联系电话、包装方式、运输方式、订单日期、交货日期、送货地址）。"""
        from bll.erp_api import order_push

        if self._filling:
            return
        if isinstance(value, dict) and value.get(_et.NEW_DICT_KEY):
            self.new_dict_entry(str(value[_et.NEW_DICT_KEY]))
            return
        order_push.set_header(self._plan, key, value)

    def new_dict_entry(self, kind: str) -> bool:
        """包装方式 / 运输方式挑了「新建…」：问名字（缺省是合同上那一截），记下来，录的时候先在 ERP 字典里加。
        取消、记不下回 False（那一格摆回原来的值，记不下的原因写在窗底下）。"""
        from bll.erp_api import order_push

        plan = self._plan
        if kind == "pack":
            default = plan.pack_text or plan.pack_type
        else:
            default = str(plan.draft.get("transport") or plan.draft.get("delivery_mode") or plan.fh_type or "")
        title = _et.NEW_DICT_ITEMS.get(kind, "")
        name = ask_name(self, title, _et.NEW_DICT_NAME, default)
        if name is None:
            self._fill_header()
            return False
        why = order_push.choose_new_entry(plan, kind, name)
        self._fill_header()
        self._status.setText(_et.dict_not_made(why) if why else "")
        return not why

    # ---- 人挑 ----
    @contextmanager
    def _waiting(self):
        """界面线程上等 ERP 的那几下少等一些（`ErpSession.waiting`；没有会话、假会话照常走）。"""
        from bll.erp_api.session import UI_WAIT_S

        waiting = getattr(self._session, "waiting", None)
        if callable(waiting):
            with waiting(UI_WAIT_S):
                yield
        else:
            yield

    def _with_conn(self, fn) -> None:
        conn = self._conn_factory() if self._conn_factory is not None else None
        try:
            with self._waiting():
                fn(conn)
        finally:
            if conn is not None:
                conn.close()

    def _on_customer(self, index: int) -> None:
        from bll.erp_api import order_push
        from bll.erp_api.session import ErpError

        customer = self._customer.itemData(index)
        if isinstance(customer, dict) and _et.NEW_CUSTOMER_KEY in customer:
            self._start_new_customer(customer[_et.NEW_CUSTOMER_KEY])
            return
        if not customer or (self._plan.customer and customer.get("CTNo") == self._plan.customer.get("CTNo")):
            return
        try:
            self._with_conn(lambda conn: order_push.choose_customer(self._session, self._plan, customer, conn=conn))
        except ErpError as exc:
            self._status.setText(exc.said)
            return
        self._fill()

    def _on_customer_search(self, text: str) -> None:
        """在客户那一格打字搜到一家、选中了：同在下拉里挑（`choose_customer`）。"""
        from bll.erp_api import order_push
        from bll.erp_api.session import ErpError

        customer = self._customer_index.get(str(text or ""))
        if not customer:
            return
        if not (self._plan.customer and customer.get("CTNo") == self._plan.customer.get("CTNo")):
            try:
                self._with_conn(lambda conn: order_push.choose_customer(self._session, self._plan, customer, conn=conn))
            except ErpError as exc:
                self._status.setText(exc.said)
        self._fill()

    def _sync_customer_text(self) -> None:
        """打了几个字没挑就走开：那一格摆回现在挑着的那一项（没挑着就空着）。"""
        if self._filling:
            return
        box = self._customer
        shown = box.itemText(box.currentIndex()) if box.currentIndex() >= 0 else ""
        if box.lineEdit().text() != shown:
            box.lineEdit().setText(shown)

    def _start_new_customer(self, name: str) -> None:
        """点了「新建客户」：取 ERP 里能挑的那几样（第一次）、照 ERP 已有客户档案预填省市与地区，摆出那一块。"""
        from bll.erp_api import order_push
        from bll.erp_api.session import ErpError

        plan = self._plan
        if plan.new_customer is None or plan.customer is not None:
            if plan.customer_options is None and self._options is not None:
                plan.customer_options = self._options
            try:
                with self._waiting():
                    new = order_push.begin_new_customer(self._session, plan, name)    # 订单助手同一份（2026-12-13）
            except ErpError as exc:
                self._status.setText(exc.said)
                return
            self._options = plan.customer_options
            self._put_new_customer(new)
        self._fill()

    def _put_new_customer(self, new) -> None:
        """把 `NewCustomer` 摆进那一块（下拉里没有的值也摆上，人一眼看得到填的是什么）。"""
        opts = self._options or {"fcats": [], "regions": [], "provinces": [], "salesmen": []}
        lists = {"fcat": opts["fcats"], "province": opts["provinces"], "region": opts["regions"],
                 "salesman": [n for n, _i in opts["salesmen"]],
                 "city": self._region_kids(new.province), "district": self._region_kids(new.city)}
        self._filling = True
        try:
            for key, values in lists.items():
                box = self._nc[key]
                box.clear()
                current = str(getattr(new, key) or "")
                for v in values:
                    box.addItem(v, v)
                if current and box.findData(current) < 0:
                    box.addItem(current, current)
                box.setCurrentIndex(box.findData(current) if current else -1)
            for key in ("name", "linkman", "tel"):
                self._nc[key].setText(str(getattr(new, key) or ""))
            self._nc["contract"].setChecked(bool(new.contract))
        finally:
            self._filling = False

    def _on_new_customer_field(self, *_args) -> None:
        """那一块里改了一格：照窗里现在的值重交一份（省份换了、地区没动过就照同省客户重填地区）。"""
        from bll.erp_api import catalog, masterdata, order_push

        plan = self._plan
        if self._filling or plan.new_customer is None or plan.customer is not None:
            return
        old = plan.new_customer
        pick = {k: (self._nc[k].currentData() or "") for k in ("fcat", "province", "city", "district", "region", "salesman")}
        if pick["province"] != old.province:            # 省换了：市、区县照新省重挑
            pick["city"] = pick["district"] = ""
        elif pick["city"] != old.city:
            pick["district"] = ""
        new = masterdata.NewCustomer(
            name=self._nc["name"].text().strip(), fcat=pick["fcat"], province=pick["province"],
            city=pick["city"], district=pick["district"], region=pick["region"], salesman=pick["salesman"],
            salesman_id=dict((self._options or {}).get("salesmen") or []).get(pick["salesman"], ""),
            contract=self._nc["contract"].isChecked(), linkman=self._nc["linkman"].text().strip(),
            tel=self._nc["tel"].text().strip(), project=old.project)
        if new.province != old.province and new.region == old.region:
            try:
                with self._waiting():
                    known = catalog.customers(self._session, max_hours=plan.settings.get("catalog_hours") or 24)
            except Exception:                                      # noqa: BLE001 - 取不到就不替人改地区
                known = []
            new.region = masterdata.region_of(new.province, known) or new.region
        if (new.province, new.city, new.district) != (old.province, old.city, old.district) \
                or new.region != old.region:
            self._put_new_customer(new)
        order_push.choose_new_customer(plan, new)
        self._fill()

    def _region_kids(self, parent: str) -> list:
        """地区表里上一级下面的那几个（新客户那一块的市、区县）；读不出回 []、原因写在窗底下。"""
        from bll.erp_api import regions
        from bll.erp_api.session import ErpError

        if not str(parent or "").strip() or self._session is None:
            return []
        try:
            with self._waiting():
                return regions.children(self._session, parent)
        except ErpError as exc:
            self._status.setText(exc.said)
            return []

    def _put_contacts(self) -> None:
        """联系人下拉：这一家在 ERP 里的联系人（`order_push.contact_options`），框里写着现在的联系人。"""
        from bll.erp_api import order_push

        box = self._link_man
        box.blockSignals(True)
        try:
            box.clear()
            for name, tel in order_push.contact_options(self._plan):
                box.addItem("　".join(x for x in (name, tel) if x), (name, tel))
            box.setCurrentIndex(-1)
            box.lineEdit().setText(self._plan.link_man or "")
        finally:
            box.blockSignals(False)

    def _on_contact(self, index: int) -> None:
        """联系人下拉里挑了一个：联系人、电话一起换上（`order_push.choose_contact`）。"""
        from bll.erp_api import order_push

        data = self._link_man.itemData(index)
        if self._filling or not isinstance(data, tuple):
            return
        order_push.choose_contact(self._plan, data[0], data[1])
        self._fill_header()

    def pick_area(self) -> bool:
        """「项目地区」那一格点了：开挑地区的小窗（照 ERP 的地区表），确定了交给 `order_push.set_header`。取消回 False。"""
        from bll.erp_api import order_push, regions
        from bll.erp_api.session import ErpError

        if self._session is None:
            return False
        try:
            with self._waiting():
                start = regions.split(self._plan.project_area, self._session)
        except ErpError as exc:
            self._status.setText(exc.said)
            start = ("", "", "")
        from ui.widgets.erp_region_dialog import ErpRegionDialog

        dlg = ErpRegionDialog(lambda name: regions.children(self._session, name), start, parent=self)
        try:
            if not self.exec_region(dlg) or not dlg.value():
                return False
            order_push.set_header(self._plan, "project_area", dlg.value())
        finally:
            dlg.deleteLater()
        self._fill_header()
        return True

    def exec_region(self, dlg) -> bool:
        """开挑地区的小窗（测试打桩换掉这一个）。"""
        return dlg.exec() == QDialog.DialogCode.Accepted

    def _on_project(self, index: int) -> None:
        from bll.erp_api import order_push

        project = self._project.itemData(index)
        if isinstance(project, dict) and _et.NEW_PROJECT_KEY in project:
            order_push.choose_new_project(self._plan, self._plan.new_project or project[_et.NEW_PROJECT_KEY])
            self._new_project_name.setText(self._plan.new_project)
            self._new_project_name.show()
            self._new_project_name.setFocus()
            return
        self._new_project_name.hide()
        self._with_conn(lambda conn: order_push.choose_project(self._plan, project, conn=conn))

    def _on_new_project_name(self) -> None:
        """新项目的名字改了：挑了「新建项目」的照它建；新客户的第一个项目也照它（2026-12-13）。下拉那一项的字跟着换。"""
        from bll.erp_api import order_push

        plan = self._plan
        if self._filling or self._new_project_name.isHidden():
            return
        name = self._new_project_name.text().strip()
        if plan.customer is None and plan.new_customer is not None:
            if name == plan.new_customer.first_project():
                return
            plan.new_customer.project = name
            order_push.choose_new_customer(plan, plan.new_customer)
            self._fill()
            return
        if plan.project is not None or name == plan.new_project:
            return
        order_push.choose_new_project(plan, name)
        at = self._project.currentIndex()
        if at >= 0:
            self._project.setItemText(at, _et.new_project(name))

    def _on_contract(self, index: int) -> None:
        from bll.erp_api import order_push

        from bll.erp_api.session import ErpError

        choice = self._contract.itemData(index)
        if choice is not None and not choice.loaded:     # 更早的那几张：挑了才读明细
            try:
                with self._waiting():
                    choice = order_push.load_contract(self._session, self._plan, choice)
            except ErpError as exc:
                self._status.setText(exc.said)
                self._fill()
                return
        if order_push.choose_contract(self._plan, choice):
            self._refresh_steps()                       # 明细跟着合同换了产品：工序、加工要求跟着重算
        self._fill()

    def _on_approve(self, index: int) -> None:
        self._plan.approve_until = str(self._approve.itemData(index) or "T")

    def _on_product(self, row: int, item, box: QComboBox | None = None) -> None:
        from bll.erp_api import match, order_push
        from bll.erp_api.session import ErpError

        if not item:
            return
        line = self._plan.lines[row]
        if isinstance(item, dict) and _et.NEW_PRODUCT_KEY in item:
            made = self._new_product(row)
            if not made:
                if box is not None:                     # 下拉退回原来那一个
                    box.setCurrentIndex(0 if line["item"] is not None else -1)
                return
        else:
            if line["item"] is not None and item.get("ItemID") == line["item"].get("ItemID"):
                return
            self._with_conn(lambda conn: order_push.choose_product(self._plan, row, item, conn=conn))
        self._refresh_steps()
        self._fill()

    #: 「新建产品」那一窗 exec 不 exec（None = 看平台：离屏不 exec，窗建好留在 `last_layer_dialog` 给用例自己点；
    #: `ErpPushFlow` 照发起那一页的 `_exec_dialogs` 设）
    _exec_layer_dialog = None
    last_layer_dialog = None

    def _new_product(self, row: int) -> bool:
        """第 row 行点了「新建产品」：先照 ERP 现成的层拼一份（`order_push.plan_new_product`）。每一层都找到了、拼出来的名字就是合同上
        那一个：直接用（没什么要人定的）；否则开「新建产品」那一窗逐层挑，点「新建这个产品」才交给 `order_push.choose_new_product`。
        拼不成、取消回 False（理由写在窗底下）。"""
        from bll.erp_api import match, order_push
        from bll.erp_api.session import ErpError
        from ui.widgets.erp_new_product_dialog import ErpNewProductDialog

        line = self._plan.lines[row]
        try:
            with self._waiting():
                draft = order_push.plan_new_product(self._session, self._plan, row)
        except ErpError as exc:
            self._status.setText(exc.said)
            return False
        ready = order_push.can_create_product(self._plan, row)
        # 有一层是照合同上的写法新拼的（ERP 里原先没有，2026-12-04 第二回）也开窗：新的半成品要人看过「（新建）」才建
        if ready is not None and not ready.created \
                and match.product_key(ready.form.get("itemname")) == match.product_key(line["product"]):
            return self.apply_new_product(row, dict(draft.picks))
        dlg = ErpNewProductDialog(self._plan, row, session=self._session, parent=self)
        dlg._exec_new_layer = self._exec_layer_dialog       # 窗里再开「新建这一层」那一窗，exec 不 exec 照这一窗
        self.last_layer_dialog = dlg
        run = self._exec_layer_dialog
        if run is None:
            from PySide6.QtGui import QGuiApplication

            run = QGuiApplication.platformName() != "offscreen"
        if not run:
            return False
        try:
            if int(dlg.exec()) != 1:
                return False
            picks = dlg.picks()
        finally:
            dlg.deleteLater()
        return self.apply_new_product(row, picks)

    def apply_new_product(self, row: int, picks: dict) -> bool:
        """「新建产品」那一窗点了「新建这个产品」：照挑的各层交给 `order_push.choose_new_product`（拼出来的名字 ERP 里已经有了就用那一个）。"""
        from bll.erp_api import match, order_push
        from bll.erp_api.session import ErpError

        line = self._plan.lines[row]
        try:
            conn = self._conn_factory() if self._conn_factory is not None else None
            try:
                with self._waiting():
                    made = order_push.choose_new_product(self._plan, row, session=self._session, picks=picks, conn=conn)
            finally:
                if conn is not None:
                    conn.close()
        except ErpError as exc:
            self._status.setText(exc.said)
            return False
        if not made:
            draft = self._plan.product_drafts.get(match.norm(line["product"]))
            why = draft.problems[0] if draft is not None and draft.problems else ""
            self._status.setText(_et.product_not_made(line["product"], why))
        return made

    def _on_product_search(self, row: int, text: str, box: QComboBox) -> None:
        """在产品那一格打字搜到一个、选中了：同在下拉里挑。"""
        item = self._product_index.get(str(text or ""))
        if item:
            self._on_product(row, item, box)

    def _on_process(self, row: int, target) -> None:
        if self._filling or target is None:
            return
        from bll.erp_api import order_push

        order_push.choose_process(self._plan, row, str(target))
        self._refresh_steps()                           # 做在哪几片换了：ERP 产品、要逐片加的工序跟着换
        self._fill()

    def _on_fee(self, row: int, target) -> None:
        from bll.erp_api import order_push

        if target:
            order_push.choose_fee(self._plan, row, str(target))
            self._refresh_steps()                       # 录不录成明细加工费（打孔）换了：工序跟着换

    def _on_contract_line(self, row: int, lid) -> None:
        from bll.erp_api import order_push

        if lid is not None and order_push.choose_contract_line(self._plan, row, lid):
            self._refresh_steps()                       # 这一行换成了合同那一行的产品
            self._fill()

    def _on_new_cell(self, cell: QTableWidgetItem) -> None:
        from bll.erp_api import order_push

        if self._filling or cell.column() not in _et.NEW_CONTRACT_EDITABLE:
            return
        key = "commission" if cell.column() == _et.NEW_CONTRACT_EDITABLE[0] else "rebate"
        order_push.set_new_contract_line(self._plan, cell.row(), **{key: cell.text()})

    def _on_line_cell(self, cell: QTableWidgetItem) -> None:
        """明细单价那一格人填了（2026-12-07 第 5 条）：交给 `order_push.set_price`（同一张加工单同一种玻璃一起换），
        没填上的原因写在窗底下；排到下一轮重摆（在这一格自己的信号里重摆整张表会把正在提交的编辑弄丢）。
        「第几单」那一格交给 `order_push.set_part`（第 2 条）。「订序」那一格的勾（2026-12-12 第 6 条）只记下勾着哪几行、
        「勾选的分成一单」跟着亮 / 灰，不重摆。"""
        from bll.erp_api import order_push

        if self._filling:
            return
        if cell.column() == _et.LINE_PICK_COL:
            if cell.checkState() == Qt.CheckState.Checked:
                self._picked.add(cell.row())
            else:
                self._picked.discard(cell.row())
            self._split_btns["picked"].setEnabled(bool(self._picked))
            return
        if cell.column() not in (_et.LINE_PRICE_COL, _et.LINE_PART_COL):
            return
        if cell.column() == _et.LINE_PART_COL:
            why = order_push.set_part(self._plan, cell.row(), cell.text())
        else:
            why = order_push.set_price(self._plan, cell.row(), cell.text())
        self._status.setText(why)
        QTimer.singleShot(0, self._fill)

    def _on_fee_cell(self, cell: QTableWidgetItem) -> None:
        """附加计费数量那一格人填了（2026-12-07 第 5 条：合同上「调弧费 200元/个」没写几个）。"""
        from bll.erp_api import order_push

        if self._filling or cell.column() not in (_et.FEE_QTY_COL, _et.FEE_PART_COL):
            return
        if cell.column() == _et.FEE_PART_COL:
            why = order_push.set_fee_part(self._plan, cell.row(), cell.text())
        else:
            why = order_push.set_fee_qty(self._plan, cell.row(), cell.text())
        self._status.setText(why)
        QTimer.singleShot(0, self._fill)

    def split(self, mode: str) -> str:
        """点「按工作表分 / 按楼层编号分 / 按产品分 / 合成一单」（`order_push.split_lines`）：勾清掉，结果写在窗底下、重摆。"""
        from bll.erp_api import order_push

        said = order_push.split_lines(self._plan, mode)
        self._picked = set()
        self._fill()
        self._status.setText(said)
        return said

    def pick_into_part(self) -> str:
        """点「勾选的分成一单」（`order_push.pick_into_part`）：勾着的那几行合成新的一单，勾清掉，结果写在窗底下、重摆。"""
        from bll.erp_api import order_push

        said = order_push.pick_into_part(self._plan, sorted(self._picked))
        self._picked = set()
        self._fill()
        self._status.setText(said)
        return said

    # ---- 点 ----
    def try_accept(self) -> bool:
        """点「录进 ERP」：还有不录的理由就把它说在窗底下（这一下的结果），不关窗。"""
        self._flush_requirements()
        problems = self._plan.problems()
        if problems:
            self._status.setText(_et.not_pushed(problems))
            return False
        self.accept()
        return True

    def _flush_requirements(self) -> None:
        """人刚改完加工要求、还没到停手那一下就点了键：先把这一下交掉（不然录进去的是改之前的）。
        新项目的名字同理（敲完没离开那一格就点了键，2026-12-13）。"""
        if self._req_timer.isActive():
            self._apply_requirements()
        self._on_new_project_name()

    def plan(self):
        self._flush_requirements()
        return self._plan

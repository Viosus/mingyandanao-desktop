"""接单页 = 客户工作台：一条全局检索栏，三个页签（订单 / 文件 / 沟通记录）同筛。

历史
----
- M1：任务单总览表；导入走 CLI 或对话。
- 2026-08-31：筛选栏（bll/store/order_filter.py，AI 的 query_task_sheets 共用）。
- v0.4 第 5 条：接单与交付分家——交付物的导出搬去交付页。
- 2026-09-04：用户要求「ERPF 里必须有导入资料和导出订单的功能，都在最开始的接单页」，
  且客户的聊天记录、图纸、料单要在**同一个页面**里看和管。接单页扩成三个页签，
  当时做了客户 / 单号两级选择器 + 概览卡片。
- 2026-09-04 晚（用户 8 条反馈）：单号绑定三页签、删除入口、AI 不能删、Excel 可编辑、
  导出订单 = 订单文书（2026-09-05 起按客户大合同版式出：取数 bll/exports_order.py，
  渲染 bll/exports_contract.py，中间经报价页与合同表单）。
- 2026-09-14（用户「导出订单和导出合同是两回事，应该有两个键」）：顶栏拆成**两个按钮**。
  「导出订单」出《锦绣前程玻璃有限责任公司订单》（bll/exports_order_xls.py）；
  「导出合同」出加工承揽合同（bll/exports_contract_xls.py）与 / 或大合同（bll/exports_contract.py），
  在合同表单的「合同版式」里选，缺省两份都出。两条路前置完全一样，公共件是 `_export_doc`。
- 2026-09-20（用户「两个按键并成『导出订单/合同』，点击就会跳转到格式页并且自动打开
  『从这一单的文件里选』功能」）：顶栏那两个键**并回一个**，点它走
  `export_doc_via_format` → 格式页 `focus="pick_order_file"`；出哪一种单据在格式页的
  「导出 Excel 的格式」里选（那里比这儿分得细：订单 / 合同附明细 / 合同不附 / 明细 / 对账单两种）。
  **`_export_doc` 那条（按库里这一单的明细与报价出单据，零模型）没删**，挪到订单表右键
  「按库里这一单出订单 / 合同」——它是报价页「报价完成，回去出单」整条回程的起头。
- 2026-09-05（用户 4 条）：**去掉客户 / 单号选择器，概览卡片整个砍掉，筛选栏升级成全局检索**
  （三页签共用，bll/store/order_filter.LedgerFilter）；「导入资料」与「从客户文件夹导入」
  合成一个按钮两个选项。

口径
----
- **当前单 / 当前客户**不再靠选择器，从检索栏推：单号框文本**精确**等于某个 contract_no
  → 当前单；客户框文本精确命中标准名 / 简称 / 别名 / 单据里出现过的名字 → 当前客户，
  否则若有当前单 → 那一单的客户。半截文字只做包含匹配，不算选中（铁律 3：不猜）。
  没有当前单又需要一单（归属）时弹单号清单让人挑；「新建单号」建完把号填进单号框。
- 「导出订单」/「导出合同」出的都是当前单的**正式单据**（含单价、未盖章，doc_kind='export'）；
  没有当前单时退回导整张台账（doc_kind='ledger'）。交付页的四条出口不动。
- 导入走 bll/sources/importer.import_file 同一条路：当前客户 / 当前单号随文件带过去
  （files.customer / order_id），图纸这类只登记档案的文件才能在该客户、该单号下找到。
- 「导入资料」按钮点开是手工 QMenu（不用 setMenu：Qt 会画三角箭头，违反铁律 5；
  写法照 ui/widgets/sidebar.py 的右键菜单；原先照的阶段条「更多」2026-09-24 随改版退休）。
- 价格字段本页不显示；订单文书含价，导出前查看价权限（口径同带价料单）。
- 阶段条 / AI 带的 {"focus": "import"} 落到本页：**不弹文件框**，只把焦点放到按钮并说清。
- 三个页签的数据出自 bll/store/customer_overview.build_overview 一次取齐。
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from bll import clock
from activity._base import PageActivity
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.drag_feedback import PageDragFeedback
from ui.widgets.hint_bar import HintBar
from ui.widgets.table_menu import install_row_menu

_COLUMNS = ("任务单号", "质量等级", "客户名称", "项目名称", "业务员", "制单日期", "交货日期", "数量", "面积㎡")
#: 订单主表（2026-09-07 用户：「订单界面没有罗列出所有的订单」——此前这页只画任务单，
#: 共库后 340 个从 ERP 镜像来的订单没有任务单，整页看着是空的；改成订单为主、任务单为详情）
#: A 列单号、B 列单据号（2026-09-07 用户第 8 条）；单据号 = ERP 给的 S 打头号
_ORDER_COLUMNS = ("合同号", "单据号", "客户名称", "项目名称", "状态", "来源", "下单日期", "交货日期", "任务单数")
_LOG_COLUMNS = ("时间", "谁", "动作", "对象", "内容")
#: 「改单据类型」可选的类型码（导出产物 / 台账导出是系统自己写的，不给人改）
_EDITABLE_DOC_KINDS = ("contract", "material_list", "task_sheet", "base_sheet",
                       "drawing", "quote", "unknown")
_STATUS_ZH = {"draft": "草稿", "confirmed": "已确认", "quoted": "已报价",
              "delivered": "已交付", "closed": "已关闭"}
_SOURCE_ZH = {"erpf": "本系统", "lkd": "ERP 补片表", "pdteam": "班组订单"}
_FILE_COLUMNS = ("文件名", "单据类型", "查看方式", "大小", "所属合同号", "登记时间")
_CHAT_COLUMNS = ("时间", "发送人", "类型", "内容", "附件", "合同号")

_IMPORT_FILTER = ("单据与图纸 (*.xls *.xlsx *.pdf *.docx *.dwg *.dxf *.png *.jpg *.jpeg *.bmp)"
                  ";;所有文件 (*.*)")
_CHAT_FILTER = "聊天记录 (*.txt *.csv);;所有文件 (*.*)"


class OrdersActivity(PageDragFeedback, PageActivity):
    page_key = "orders"
    theme_key = "order"
    page_title = "资源"          # 2026-09-24 改版：侧栏上叫「资源」（原「接单」），key 不变

    #: 测试时置 False：预览弹窗只建不 exec，「导入资料」的菜单只建不弹（模态会把离屏测试卡死）
    _exec_dialogs = True
    #: 测试时置 False：删除不弹确认框
    _confirm_dialogs = True

    # ================================================================ 搭界面

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        # ---- 顶栏：标题 / 统计 / 导入资料 / 导出订单 / 刷新 ----
        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        self._stats = QLabel("")
        self._stats.setProperty("class", "infoText")
        # 页眉上的单号 / 单据号 / 客户名要能划选复制（2026-09-08 用户）
        self._stats.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        head.addWidget(self._stats)
        self._import_btn = QPushButton("导入资料")
        set_btn_role(self._import_btn, "primary")
        self._import_btn.setToolTip("从电脑上选文件，或从已链接的客户文件夹里挑；"
                                    "检索栏里填着客户 / 合同号时，导进来的资料归到它们名下")
        self._import_btn.clicked.connect(self._show_import_menu)
        head.addWidget(self._import_btn)
        # 2026-09-20 用户：「两个按键并成『导出订单/合同』，点击就会跳转到格式页并且
        # 自动打开『从这一单的文件里选』功能」。09-14 拆出来的那两个键在这里并回一个
        # ——**出哪一种单据的选择挪到格式页**，那里的「导出 Excel 的格式」现在摆着
        # 订单 / 加工承揽合同（附明细 / 不附）/ 订货明细 / 对账单（两种列位），
        # 比接单页两个按钮分得细，再在这儿分一次就是两处各写一份。
        self._export_btn = QPushButton("导出订单/合同")
        set_btn_role(self._export_btn, "ghost")
        self._export_btn.setToolTip("跳到格式页，并把这一单名下的文件（含只在云端的）端出来挑一份；"
                                    "选好之后在那里的「导出 Excel 的格式」里选订单 / 合同 / 明细 / 对账单。"
                                    "要按库里这一单的明细与报价直接出单据（不读文件、不过模型），"
                                    "在订单那张表上右键")
        self._export_btn.clicked.connect(self.export_doc_via_format)
        head.addWidget(self._export_btn)
        refresh = QPushButton("刷新")
        set_btn_role(refresh, "ghost")
        refresh.clicked.connect(self.refresh)
        head.addWidget(refresh)
        layout.addLayout(head)

        # ---- 全局检索栏：两行网格，字段可伸缩，各页签同筛；可折叠（2026-09-08 用户第 2 条）----
        self._filter_box = QWidget()
        bar = QGridLayout(self._filter_box)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setHorizontalSpacing(6)
        bar.setVerticalSpacing(6)

        def field(placeholder: str, tip: str = "") -> QLineEdit:
            w = QLineEdit()
            w.setPlaceholderText(placeholder)
            if tip:
                w.setToolTip(tip)
            w.setMinimumWidth(70)
            w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            w.returnPressed.connect(self.refresh)
            return w

        self._f_customer = field("客户", "填全名（或简称、别名）即锁定这个客户；填半截按包含匹配")
        self._f_order_no = field("合同号", "填完整合同号即为当前单：导入归属、导出订单文书、归到合同号都用它；填半截按包含匹配")
        self._f_task_no = field("任务单号")
        self._f_project = field("项目名称")
        self._f_salesman = field("业务员")
        self._f_grade = QComboBox()
        self._f_grade.addItem("全部等级", "*")
        self._f_grade.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._f_grade.currentIndexChanged.connect(self.refresh)
        self._f_date_from = field("日期从 2026-01-01",
                                  "订单按下单日期（ERP 镜像来的没填下单日期，按进入本系统的时间）；"
                                  "任务单按制单日期；「文件」按登记时间")
        self._f_date_to = field("到 2026-12-31")
        search = QPushButton("检索")
        set_btn_role(search, "ghost")
        search.clicked.connect(self.refresh)
        clear = QPushButton("清除")
        set_btn_role(clear, "ghost")
        clear.clicked.connect(self._clear_filters)
        self._new_order_btn = QPushButton("新建合同号")
        set_btn_role(self._new_order_btn, "ghost")
        self._new_order_btn.setToolTip("按厂里的规则出一个临时合同号并填进合同号框；ERP 的 JX 号只能采用，不能在这里编")
        self._new_order_btn.clicked.connect(self._new_order_dialog)
        # 换单号（2026-09-06）：临时号 LS → 客户确认后 ERP 出的 JX 号，名下资料不动
        self._rename_order_btn = QPushButton("换合同号")
        set_btn_role(self._rename_order_btn, "ghost")
        self._rename_order_btn.setToolTip("把当前单的临时号换成 ERP 出的 JX 号（客户确认、ERP 录入之后）；"
                                          "只改合同号本身，名下的文件、料单、任务单、沟通记录一条都不动")
        self._rename_order_btn.clicked.connect(self.rename_current_order)
        # 单据号（2026-09-07 用户第 2、8 条）：ERP 给的 S 打头号，与单号并存、不覆盖
        self._doc_no_btn = QPushButton("填单据号")
        set_btn_role(self._doc_no_btn, "ghost")
        self._doc_no_btn.setToolTip("给当前单填 ERP 给的单据号（S 打头）；合同号本身不动，"
                                      "两个号并排显示在订单表的 A、B 两列；改动会进「更改记录」")
        self._doc_no_btn.clicked.connect(self.doc_no_dialog)
        self._del_order_btn = QPushButton("删除合同号")
        set_btn_role(self._del_order_btn, "ghost")
        self._del_order_btn.setToolTip("只删当前合同号本身；名下的文件、任务单、沟通记录都保留，只是解绑")
        self._del_order_btn.clicked.connect(self.delete_current_order)
        # 客户资料（2026-09-05 用户第 4 条「录入客户信息」）：看 / 录 / 改联系人、电话、地址、开户行…
        self._customer_btn = QPushButton("客户资料")
        set_btn_role(self._customer_btn, "ghost")
        self._customer_btn.setToolTip("查看或录入当前客户的联系人、电话、地址、税号、开户行等；"
                                      "客户框填的是新名字就新建档案。合同表单的甲方信息从这里带")
        self._customer_btn.clicked.connect(self.customer_profile_dialog)

        for col, w in enumerate((self._f_customer, self._f_order_no, self._f_task_no,
                                 self._f_project, self._f_salesman, self._f_grade)):
            bar.addWidget(w, 0, col)
        bar.addWidget(self._f_date_from, 1, 0)
        bar.addWidget(self._f_date_to, 1, 1)
        # 折叠开关（2026-09-08 用户：「检索栏做成可折叠，折叠到只剩已填写的筛选项」）。
        # 折叠时空着的字段整个藏起来，填了字的留在原位、照样能改；缺省折叠——多数时候
        # 这一栏是空的，八个空输入框只是噪音。
        self._collapse_btn = QPushButton("")
        set_btn_role(self._collapse_btn, "ghost")
        self._collapse_btn.setToolTip("折叠后只显示填了字的筛选项；要按别的条件检索就展开")
        self._collapse_btn.clicked.connect(self._toggle_filters)
        #: 折叠时空着就藏起来的筛选控件
        self._filter_widgets: list[QWidget] = [
            self._f_customer, self._f_order_no, self._f_task_no, self._f_project,
            self._f_salesman, self._f_grade, self._f_date_from, self._f_date_to,
        ]
        self._filters_collapsed = True

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        row2.addWidget(self._collapse_btn)
        row2.addWidget(search)
        row2.addWidget(clear)
        row2.addStretch()
        # 动作按钮独占一行、横跨全部六列：原先塞在日期字段右侧四列里，半屏（与会话五五分）时
        # 七颗按钮挤不下、文字被裁（2026-09-07 用户反馈）。2026-09-15 再拆一次：检索三颗一排、
        # 动作五颗另起一排——八颗挤一排在 670px 宽时又被裁成「客户资」「合同号」了；
        # 每颗按自己的 sizeHint 定最小宽，布局再挤也不许裁字。
        bar.addLayout(row2, 2, 0, 1, 6)
        row3 = QHBoxLayout()
        row3.setSpacing(6)
        for b in (self._customer_btn, self._new_order_btn, self._rename_order_btn,
                  self._doc_no_btn, self._del_order_btn):
            b.setMinimumWidth(b.sizeHint().width())
            row3.addWidget(b)
        row3.addStretch()
        bar.addLayout(row3, 3, 0, 1, 6)
        for c in range(6):
            bar.setColumnStretch(c, 1)
        layout.addWidget(self._filter_box)
        self._apply_filter_collapse()

        # 补全器：客户名册 / 单号名册（refresh 时更新）
        self._customer_completer = QCompleter([])
        self._customer_completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._customer_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self._customer_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._f_customer.setCompleter(self._customer_completer)
        self._order_completer = QCompleter([])
        self._order_completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._order_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self._f_order_no.setCompleter(self._order_completer)

        self._customer_index: dict[str, str] = {}      # 每种写法 → 标准名
        self._customer_choices: list[str] = []
        self._order_index: dict[str, int] = {}         # contract_no → id（全库）
        self._order_customer: dict[int, str] = {}      # id → 客户名
        self._order_contract: dict[int, str] = {}      # id → 单号（单号框填单据号时靠它回到单号）
        self._order_labels: list[str] = []
        #: 订单表里点中的那一单（id）。单号框认不出时由它当当前单——没有单号的单只能这么锁
        self._picked_order_id: int | None = None
        self._filters = None
        self._last_import_dir = ""
        self._last_export: Path | None = None
        self._overview: dict = {}

        # ---- 四个页签（2026-09-07 用户第 6 条：沟通记录下线，换成 订单概况 + 更改记录） ----
        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_ledger_tab(), "订单")
        self._tabs.addTab(self._build_files_tab(), "文件")
        self._tabs.addTab(self._build_summary_tab(), "订单概况")
        self._tabs.addTab(self._build_log_tab(), "更改记录")
        # 沟通记录页签只从界面上摘掉：数据、导入（import_chat_path）、若依跟进镜像、AI 查询都保留，
        # 日后要回来不用重建。控件建着不挂进页签（无父级，靠这个引用活着）。
        self._chat_page = self._build_chat_tab()
        layout.addWidget(self._tabs, stretch=1)

        self._bar = HintBar()
        self._bar.navigate.connect(self.navigate)      # 转给壳层去跳转
        self._bar.triggered.connect(self._on_bar_triggered)
        layout.addWidget(self._bar)

        self._hint = QLabel("尚未加载数据。点「刷新」读取数据库。")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)
        wire_button_cursors(self)
        # 拖入上传（2026-09-07 用户第 4 条）：把文件拖到接单页任何位置 = 导入资料，归到当前客户 / 单号。
        # 2026-09-08 用户「拖入上传功能没找到」：此前只有页面本体接拖放，拖到表格上没反应、拖到输入框里
        # 变成贴文字——现在全部子控件的文件拖放都交给本页处理。
        # 当天晚些时候用户又说那行常显提示（「拖入上传：…」）要删，于是提示没了、这条通路留着。
        self.setAcceptDrops(True)
        for w in self.findChildren(QWidget):
            w.setAcceptDrops(True)
            w.installEventFilter(self)
        #: 本会话里用外部程序打开过的文件 id：下次刷新时检查有没有改过、改了就回传云端（第 3 条）
        # 打开过的文件：id → **当时打开的那条路径**。记路径而不只是 id，是因为取件改成
        # 云端为真之后，人改的那份多半在 `cache/blobs/<键>` 里，而 `archive_path` 指的是
        # 导入时留的备份——两份不是同一个文件，只按 id 回查会去比错的那一份（2026-09-12）。
        self._opened_file_ids: dict[int, str] = {}
        #: refresh() 连不上库时的原因（没登录最常见）。空串 = 上次刷新连上了。
        #: 「列不出」与「没有」必须分开说（2026-09-15，同 deliver / dict / format 三页）
        self._db_why = ""

    # ------------------------------------------------------------ 检索栏折叠

    def _filter_is_filled(self, w) -> bool:
        """这个筛选控件填了东西没有。"""
        if w is self._f_grade:
            return str(w.currentData() or "*") != "*"
        return bool(w.text().strip())

    def _apply_filter_collapse(self) -> None:
        """折叠时只留填了字的筛选项，其余整个藏起来（2026-09-08 用户第 2 条）。"""
        for w in self._filter_widgets:
            w.setVisible(not self._filters_collapsed or self._filter_is_filled(w))
        n_filled = sum(1 for w in self._filter_widgets if self._filter_is_filled(w))
        if not self._filters_collapsed:
            self._collapse_btn.setText("收起筛选")
        else:
            self._collapse_btn.setText(f"展开筛选（{n_filled}）" if n_filled else "展开筛选")

    def _toggle_filters(self) -> None:
        self._filters_collapsed = not self._filters_collapsed
        self._apply_filter_collapse()

    # ------------------------------------------------------------ 拖放

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        from PySide6.QtCore import QEvent

        et = event.type()
        if et in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            if event.mimeData().hasUrls():
                event.acceptProposedAction()
                # 子控件也要报位置：本页把**全部**子控件都设成收拖放，指针一压到
                # 表格上，页面本体就不再收到 dragMove 了，高亮会当场灭掉。
                self.page_drag_over(True)
                return True
        elif et == QEvent.Type.DragLeave:
            self.page_drag_over(False)          # 延迟关灯，移到下一个子控件会掐掉
        elif et == QEvent.Type.Drop and event.mimeData().hasUrls():
            self.dropEvent(event)
            return True
        return super().eventFilter(obj, event)

    # dragEnter / dragMove / dragLeave / drop 都在 PageDragFeedback 里，这里只说收下之后干嘛
    def on_files_dropped(self, paths: list[str]) -> None:
        self._tabs.setCurrentIndex(1)
        self.import_paths(paths)

    def _build_summary_tab(self) -> QWidget:
        """订单概况（2026-09-07）：当前单的关键事实一屏看完；没锁定单号就看当前客户 / 检索范围的汇总。"""
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 8, 0, 0)
        col.setSpacing(8)
        self._summary_title = QLabel("")
        self._summary_title.setProperty("class", "infoText")
        col.addWidget(self._summary_title)
        self._summary = QLabel("尚未加载。")
        self._summary.setProperty("class", "infoText")
        self._summary.setWordWrap(True)
        self._summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._summary.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        col.addWidget(self._summary, stretch=1)
        return page

    def _build_log_tab(self) -> QWidget:
        """更改记录（2026-09-07）：change_log 表按当前单 / 当前范围倒序列出；只看不改。"""
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 8, 0, 0)
        col.setSpacing(8)
        self._log_note = QLabel("")
        self._log_note.setProperty("class", "infoText")
        col.addWidget(self._log_note)
        self._log_table = QTableWidget(0, len(_LOG_COLUMNS))
        self._log_table.setHorizontalHeaderLabels(_LOG_COLUMNS)
        self._log_table.verticalHeader().setVisible(False)
        self._log_table.setAlternatingRowColors(True)
        self._log_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._log_table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._log_table)
        self._log_rows: list[dict] = []
        self._log_menu = install_row_menu(
            self._log_table, kind="change_log", label="变更",
            row_getter=lambda i: self._log_rows[i] if 0 <= i < len(self._log_rows) else None,
            on_result=self._hint_later)
        self._log_menu.ask_ai.connect(self.ask_ai)
        col.addWidget(self._log_table, stretch=1)
        return page

    def _build_ledger_tab(self) -> QWidget:
        """订单页签 = 上半部订单主表 + 下半部任务单明细（2026-09-07 用户拍板「订单为主、任务单为详情」）。

        点订单行即锁定当前单（把单号填进检索栏，三页签随之同筛）。任务单表保留原样：
        右键移动 / 删除、双击定位到 PDF 那一页都不变。
        """
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 8, 0, 0)
        col.setSpacing(8)

        # ---- 订单主表独占页签（2026-09-08 用户：「数据列表太小了，把下面任务单的操作键和操作栏删掉，
        # 只需要知道里面有没有任务单」）。任务单表与它的按钮不再挂进页面（控件仍建着：右键移动 / 删除、
        # 双击定位到页、AI 关键词定位这些既有能力与测试靠它）；有没有任务单看「任务单数」列，
        # 任务单 PDF 本身在「文件」页签和单号云文件夹里，与其他文件待在一起。
        orders_box = QWidget()
        ocol = QVBoxLayout(orders_box)
        ocol.setContentsMargins(0, 0, 0, 0)
        ocol.setSpacing(4)
        obar = QHBoxLayout()
        self._orders_note = QLabel("")
        self._orders_note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._orders_note.setProperty("class", "infoText")
        obar.addWidget(self._orders_note, stretch=1)
        self._ledger_note = QLabel("")
        self._ledger_note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._ledger_note.setProperty("class", "infoText")
        obar.addWidget(self._ledger_note)
        ocol.addLayout(obar)

        self._orders_table = QTableWidget(0, len(_ORDER_COLUMNS))
        self._orders_table.setHorizontalHeaderLabels(_ORDER_COLUMNS)
        self._orders_table.verticalHeader().setVisible(False)
        self._orders_table.setAlternatingRowColors(True)
        self._orders_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._orders_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._orders_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._orders_table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._orders_table)
        self._order_rows: list[dict] = []
        # 点一行 = 锁定当前单；解锁走检索栏的「清除」（再点同一行不做反向切换，免得误触）
        self._orders_table.cellClicked.connect(self._on_order_row_clicked)
        # 双击 = 锁定它并直接进「文件」（2026-09-08 用户第 1 条：双击订单没有自动跳转）
        self._orders_table.cellDoubleClicked.connect(self._on_order_row_activated)
        # 右键菜单（每张表都必须有，tests/test_table_menu 锁着）：删除只删单号本身，
        # 名下文件 / 任务单 / 料单 / 合同 / 沟通记录都保留（口径同「删除当前单」按钮）
        self._orders_menu = install_row_menu(
            self._orders_table, kind="order", label="订单",
            row_getter=lambda i: self._order_rows[i] if 0 <= i < len(self._order_rows) else None,
            on_delete=self._delete_order_rows, on_result=self._hint_later,
            # 单据号对应的是这一单**整个文件夹**（2026-09-07）：从订单行直达 客户/项目/单号 那一层；
            # 右键也能直接填单据号
            extra=self._orders_menu_extra)
        self._orders_menu.ask_ai.connect(self.ask_ai)
        ocol.addWidget(self._orders_table, stretch=1)
        # 「打开订单文件夹」那颗按钮 2026-09-15 删（用户「所有链接本地盘的接口全都弃用」）：
        # 它按 archive_dir_for 算本机归档目录再 os.startfile，而文件本体在云端、本机目录
        # 多半是空的或不存在。要看一单的文件：右键「看这一单的文件」→「文件」页签，列的是库里的。
        col.addWidget(orders_box, stretch=1)

        # ---- 任务单明细表：建而不挂（见上） ----
        sheets_box = QWidget()
        self._sheets_box = sheets_box
        scol = QVBoxLayout(sheets_box)
        scol.setContentsMargins(0, 0, 0, 0)
        scol.setSpacing(4)
        bar = QHBoxLayout()
        self._sheets_note = QLabel("任务单")
        self._sheets_note.setProperty("class", "infoText")
        bar.addWidget(self._sheets_note, stretch=1)
        self._del_sheets_btn = QPushButton("删除选中任务单")
        set_btn_role(self._del_sheets_btn, "ghost")
        self._del_sheets_btn.setToolTip("从库里删掉选中的任务单（连同明细）；磁盘上的原始文件不动")
        self._del_sheets_btn.clicked.connect(self.delete_selected_sheets)
        bar.addWidget(self._del_sheets_btn)
        scol.addLayout(bar)

        self._table = QTableWidget(0, len(_COLUMNS))
        self._table.setHorizontalHeaderLabels(_COLUMNS)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._table)
        scol.addWidget(self._table, stretch=1)

        # 右键菜单（用户反馈第 7 条）。「移动」在这一页尤其要紧：实测 380 张任务单
        # 来自 77 个不同客户，而库里只有 1 个订单，365 张需要人工归属。
        self._rows: list[dict] = []
        self._menu = install_row_menu(
            self._table, kind="task_sheet", label="任务单",
            row_getter=lambda i: self._rows[i] if 0 <= i < len(self._rows) else None,
            on_delete=self._delete_rows, on_move=self._move_rows,
            on_result=self._hint_later)
        self._menu.ask_ai.connect(self.ask_ai)
        # 双击一行 → 打开这张任务单所属的文件并**定位到它那一页**
        # （v0.4.1 用户拍板：几个任务单在同一份 PDF 里，点哪个就要精准跳到哪张）
        self._table.itemDoubleClicked.connect(self._open_row_at_page)
        return page

    def _build_files_tab(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 8, 0, 0)
        col.setSpacing(8)

        # 两行按钮（2026-09-07 用户反馈：半屏时一行八颗挤不下、文字被裁）：
        # 第一行「看与找」，第二行「改与删」；每颗按钮不许被压到比自身文字还窄
        bar = QHBoxLayout()
        preview = QPushButton("预览")
        set_btn_role(preview, "primary")
        preview.setToolTip("PDF 与图片在本窗口里看；Excel 到编辑页（可改、可让 AI 改）；"
                           "Word 看文字；图纸交给 CAD")
        preview.clicked.connect(lambda: self._preview_file(self._selected_file()))
        bar.addWidget(preview)
        open_btn = QPushButton("用电脑程序打开")
        set_btn_role(open_btn, "ghost")
        open_btn.setToolTip("用电脑上装的程序打开原件：Excel / WPS 开表格，CAD 开图纸，看图软件开图片；"
                            "改完保存后本系统会把新内容回传云端")
        open_btn.clicked.connect(lambda: self._open_file_row(self._selected_file()))
        bar.addWidget(open_btn)
        # 「打开所在订单文件夹」2026-09-15 删（所有链接本地盘的接口全都弃用）：它把人带去看
        # 本机归档目录或 cache/blobs/ 里的一份缓存；预览 / 用电脑程序打开 / 同步到云端三条正路都在
        bind = QPushButton("归到合同号")
        set_btn_role(bind, "ghost")
        bind.setToolTip("把选中的文件挂到当前合同号名下；没有当前单时弹合同号清单让你挑")
        bind.clicked.connect(self.bind_selected_files_to_order)
        bar.addWidget(bind)
        bar.addStretch()
        col.addLayout(bar)

        bar2 = QHBoxLayout()
        kind_btn = QPushButton("改单据类型")
        set_btn_role(kind_btn, "ghost")
        kind_btn.setToolTip("把选中文件的单据类型改成合同 / 料单 / 任务单 / 图纸 / 报价 / 未分类；改动进「更改记录」")
        kind_btn.clicked.connect(lambda: self._change_doc_kind(self._selected_files()))
        bar2.addWidget(kind_btn)
        sync_btn = QPushButton("同步到云端")
        set_btn_role(sync_btn, "ghost")
        sync_btn.setToolTip("用本地程序（Excel / CAD / Word）改过的文件，把新内容回传云端；没改过的不动")
        sync_btn.clicked.connect(self.sync_files_to_cloud)
        bar2.addWidget(sync_btn)
        delete = QPushButton("删除文件")
        set_btn_role(delete, "ghost")
        delete.setToolTip("删档案记录、解析出的内容和数据盘上的归档副本；客户目录里的原件不动")
        delete.clicked.connect(self.delete_selected_files)
        bar2.addWidget(delete)
        bar2.addStretch()
        self._files_note = QLabel("")
        self._files_note.setProperty("class", "infoText")
        self._files_note.setWordWrap(True)
        bar2.addWidget(self._files_note, stretch=2)
        col.addLayout(bar2)
        for b in (preview, open_btn, bind, kind_btn, sync_btn, delete):
            b.setMinimumWidth(b.sizeHint().width())
        self._files_buttons = (preview, open_btn, bind, kind_btn, sync_btn, delete)

        self._files_table = QTableWidget(0, len(_FILE_COLUMNS))
        self._files_table.setHorizontalHeaderLabels(_FILE_COLUMNS)
        self._files_table.verticalHeader().setVisible(False)
        self._files_table.setAlternatingRowColors(True)
        self._files_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._files_table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._files_table)
        self._files: list[dict] = []
        self._files_menu = install_row_menu(
            self._files_table, kind="file", label="文件",
            row_getter=lambda i: self._files[i] if 0 <= i < len(self._files) else None,
            on_delete=lambda rows: self._delete_files([r["id"] for r in rows]),
            on_result=self._hint_later,
            extra=lambda menu, rows: menu.addAction("改单据类型…", lambda: self._change_doc_kind(rows)))
        self._files_menu.ask_ai.connect(self.ask_ai)
        self._files_table.itemDoubleClicked.connect(
            lambda item: self._preview_file(self._file_at(item.row())))
        col.addWidget(self._files_table, stretch=1)
        return page

    def _build_chat_tab(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 8, 0, 0)
        col.setSpacing(8)

        bar = QHBoxLayout()
        self._chat_search = QLineEdit()
        self._chat_search.setPlaceholderText("关键词，在已加载的记录里找")
        self._chat_search.setMinimumWidth(160)
        self._chat_search.textChanged.connect(self._apply_chat_filter)
        bar.addWidget(self._chat_search)
        self._chat_count = QLabel("")
        self._chat_count.setProperty("class", "infoText")
        self._chat_count.setWordWrap(True)
        bar.addWidget(self._chat_count, stretch=1)
        self._chat_import_btn = QPushButton("导入聊天记录")
        set_btn_role(self._chat_import_btn, "primary")
        self._chat_import_btn.setToolTip("微信电脑版导出的 txt，或表头为「时间、发送人、内容」的 CSV；"
                                         "归到检索栏里锁定的客户（和合同号）名下")
        self._chat_import_btn.clicked.connect(self._import_chat)
        bar.addWidget(self._chat_import_btn)
        bind = QPushButton("归到合同号")
        set_btn_role(bind, "ghost")
        bind.clicked.connect(self.bind_selected_chat_to_order)
        bar.addWidget(bind)
        delete = QPushButton("删除选中")
        set_btn_role(delete, "ghost")
        delete.clicked.connect(self.delete_selected_chat)
        bar.addWidget(delete)
        col.addLayout(bar)

        self._chat_table = QTableWidget(0, len(_CHAT_COLUMNS))
        self._chat_table.setHorizontalHeaderLabels(_CHAT_COLUMNS)
        self._chat_table.verticalHeader().setVisible(False)
        self._chat_table.setAlternatingRowColors(True)
        self._chat_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._chat_table.setWordWrap(True)
        self._chat_table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._chat_table)
        self._chat_rows: list[dict] = []
        self._chat_menu = install_row_menu(
            self._chat_table, kind="chat_message", label="沟通记录",
            row_getter=lambda i: self._chat_rows[i] if 0 <= i < len(self._chat_rows) else None,
            on_delete=lambda rows: self._delete_chat([r["id"] for r in rows]),
            on_result=self._hint_later, extra=self._chat_menu_extra)
        self._chat_menu.ask_ai.connect(self.ask_ai)
        self._chat_table.itemDoubleClicked.connect(
            lambda item: self._open_chat_attachment(item.row()))
        col.addWidget(self._chat_table, stretch=1)
        return page

    # ================================================================ 刷新

    def on_enter(self, params: dict | None = None) -> str:
        """无参数也返回一句摘要（AI 跳过来要知道看到了什么）。"""
        self.refresh()
        return self.apply_params(params or {})

    def refresh(self) -> None:
        try:
            from bll.store import customer_overview, db, order_filter, order_ops, stores

            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            self._db_why = str(exc)
            return
        self._db_why = ""
        overview: dict = {}
        order_rows: list[dict] = []
        sheet_counts: dict[int, int] = {}
        summary_counts: dict = {}
        log_rows: list[dict] = []
        synced: list[str] = []
        numbered: list[tuple[int, str]] = []
        try:
            self._fill_grade_choices(conn)
            # 没有合同号的单当场补上临时号（2026-09-11 用户第 1 条）。插件（erp-assistant）
            # 与老数据是直接写库的，走不到 stores.upsert_order 那个钩子，只能在这里兜。
            # 补完这条查询就再也捞不到行；补了几单要如实说，别让号自己冒出来。
            numbered = order_ops.assign_missing_order_nos(conn)
            self._fill_indexes(conn)
            filters = order_filter.resolve_filters(conn, **self._current_filters())
            self._filters = filters
            # id 必须带出来（2026-08-29）：右键菜单要靠主键回查所属文件、
            # 批量移动也要靠它。筛选是 SQL 侧参数化（order_filter），行和
            # 库里的记录始终连着。
            rows = order_filter.filter_task_sheets(conn, **filters.sheet_kwargs())
            total = order_filter.task_sheet_total(conn)
            self._stats_base = stores.order_stats_text(conn)
            overview = customer_overview.build_overview(conn, filters=filters)
            # 订单主表（2026-09-07）：单号框**精确**锁定了当前单时，列表不按单号缩成一行
            # （否则一点某行就只剩它自己，看不到全部订单），只按客户等其他条件筛；
            # 半截单号则照常按包含匹配筛。
            if filters.order_ids is not None and self.current_order_id() is not None:
                order_rows = customer_overview.list_orders(conn, replace(filters, order_ids=None))
            else:
                order_rows = list(overview.get("orders") or [])
            sheet_counts = order_filter.task_sheet_counts(conn)
            # 本会话打开过的文件：本地改过就回传云端（用户第 3 条）；失败只提示不拦
            synced = self._resync_opened(conn)
            # 订单概况与更改记录（用户第 6 条）跟着**当前单**走——点一行就看那一单的概况，
            # 这是 0.5.9 的手感，不能因为「点行不再筛选」把它一起丢掉。
            # 与 `_where_text()` 的分工：那句「XX 名下还没有文件」说的是**列出来的东西**，
            # 照检索栏说；概况与更改记录讲的是**某一单**，照当前单说。
            current = self.current_order_id()
            summary_counts = customer_overview.order_summary(conn, current) if current is not None else {}
            from bll.store import changelog

            if current is not None:
                log_rows = changelog.list_changes(conn, order_id=current)
            else:
                ids = [int(o["id"]) for o in order_rows if o.get("id") is not None]
                log_rows = changelog.list_changes(conn, order_ids=ids) if filters.is_empty() is False else \
                    changelog.list_changes(conn)
        except ValueError as exc:
            # 日期格式不对等人为错误：说人话，不动表格（铁律 6）
            self._hint.setText(str(exc))
            self._bar.clear()
            return
        finally:
            conn.close()

        self._overview = overview
        self._fill_orders(order_rows, sheet_counts, filters)
        self._fill_ledger(rows, total, filters)
        self._fill_summary(overview, order_rows, sheet_counts, summary_counts)
        self._fill_log(log_rows)
        said = list(synced)
        if numbered:
            nos = "、".join(no for _oid, no in numbered[:5])
            more = "等" if len(numbered) > 5 else ""
            said.append(f"有 {len(numbered)} 单原先没有合同号，已自动补上临时号（{nos}{more}）；"
                        f"客户确认、ERP 出了 JX 号之后用「换合同号」改过来")
        if said:
            self._hint.setText("；".join(said))
        self._fill_files(overview)
        self._fill_chat(overview)
        self._update_stats_text()
        self._del_order_btn.setEnabled(self.current_order_id() is not None)
        # 折叠栏跟着筛选项走：AI 跳转、点订单行、select_order() 都会**程序性**地填字段，
        # 不同步的话那些字填了却仍藏着，人看不见自己正被什么条件筛（2026-09-08）
        self._apply_filter_collapse()

    def _update_stats_text(self) -> None:
        """页眉那行：库里统计 + **当前单是谁**。

        当前单常显是第 5 条（点行只选中、不筛选）的配套：不这么做，「当前单」就成了
        只有订单表高亮一处能看出来的隐藏状态——人一切到「文件」页签，
        「归到合同号 / 导入资料 / 导出订单」到底打在哪一单上就完全看不出来了（2026-09-11 审出）。
        """
        base = getattr(self, "_stats_base", "")
        oid = self.current_order_id()
        if oid is None:
            self._stats.setText(base)
            return
        no = self._order_contract.get(oid, "") or "未提供合同号"
        tail = "" if self.scoped_order_id() == oid else "，未按它筛选"
        self._stats.setText(f"{base}　｜　当前单：{no}{tail}")

    def _fill_indexes(self, conn) -> None:
        """客户 / 单号名册与补全器（选项没变就不重建，免得打断正在输入的补全）。"""
        from bll.store import customer_overview
        from bll.store.order_ops import order_label, orders_for_selector

        self._customer_index = customer_overview.customer_name_index(conn)
        choices = customer_overview.customer_choices(conn)
        if choices != self._customer_choices:
            self._customer_choices = choices
            self._customer_completer.model().setStringList(choices)
        orders = orders_for_selector(conn, [])
        self._order_index = {str(o.get("contract_no") or ""): int(o["id"]) for o in orders
                             if str(o.get("contract_no") or "").strip()}
        # 单据号也进名册（2026-09-07：单据号与单号一一对应，单号框输入 S 打头的单据号即锁定那一单）
        self._order_contract = {int(o["id"]): str(o.get("contract_no") or "") for o in orders}
        doc_labels = []
        for o in orders:
            dn = str(o.get("doc_no") or "").strip()
            if dn:
                self._order_index.setdefault(dn, int(o["id"]))
                doc_labels.append(dn)
        self._order_customer = {int(o["id"]): str(o.get("customer") or "") for o in orders}
        labels = [str(o.get("contract_no") or "") for o in orders
                  if str(o.get("contract_no") or "").strip()] + doc_labels
        if labels != self._order_labels:
            self._order_labels = labels
            self._order_completer.model().setStringList(labels)
        self._order_picker_labels = [(int(o["id"]), order_label(o)) for o in orders]

    def _fill_orders(self, orders: list[dict], sheet_counts: dict[int, int], filters) -> None:
        """订单主表（2026-09-07）。行缓存在 _order_rows：点击锁定当前单要靠 id / 单号。
        当前单那一行高亮并滚到可见；缺值写「未提供」（铁律 3）。"""
        self._order_rows = [dict(o) for o in orders]
        table = self._orders_table
        table.blockSignals(True)
        try:
            table.setRowCount(len(self._order_rows))
            current = self.current_order_id()
            select_row = None
            for r, o in enumerate(self._order_rows):
                oid = o.get("id")
                n_sheets = sheet_counts.get(int(oid), 0) if oid is not None else 0
                status = str(o.get("status") or "")
                source = str(o.get("source") or "")
                values = (
                    o.get("contract_no") or "未提供",
                    o.get("doc_no") or "",
                    o.get("customer") or "未提供",
                    o.get("project_name") or "",
                    _STATUS_ZH.get(status, status),
                    _SOURCE_ZH.get(source, source),
                    o.get("order_date") or "未提供",
                    o.get("delivery_date") or "",
                    str(n_sheets),
                )
                for c, value in enumerate(values):
                    table.setItem(r, c, QTableWidgetItem(str(value)))
                if current is not None and oid is not None and int(oid) == current:
                    select_row = r
            table.resizeColumnsToContents()
            table.clearSelection()
            if select_row is not None:
                table.selectRow(select_row)
                item = table.item(select_row, 0)
                if item is not None:
                    table.scrollToItem(item)
        finally:
            table.blockSignals(False)
        # 2026-09-08 用户第 2 条：不再每次刷新念「共 N 个订单」。**但筛选状态必须留**——
        # 筛过的表看着和「订单丢了」一模一样，不说一声是要出事的；没筛就一个字不说。
        active = filters.describe() if filters is not None else ""
        self._orders_note.setText(f"按 {active} 筛选" if active else "")

    def _fill_summary(self, overview: dict, order_rows: list[dict], sheet_counts: dict[int, int],
                      counts: dict) -> None:
        """订单概况：锁定了单号看这一单；否则看当前客户 / 检索范围的汇总。缺值写「未提供」（铁律 3）。"""
        order = overview.get("order") if isinstance(overview, dict) else None
        if order is None:
            # `overview["order"]` 是按**检索栏**算的；点中的那一行不写进检索栏（2026-09-11
            # 第 5 条），这里补上——否则「点订单表里的一行即可看那一单的概况」那句指引是空的
            oid = self.current_order_id()
            if oid is not None:
                order = next((o for o in order_rows
                              if o.get("id") is not None and int(o["id"]) == oid), None)
        if order:
            status = str(order.get("status") or "")
            source = str(order.get("source") or "")
            lines = [
                f"合同号：{order.get('contract_no') or '未提供'}",
                f"单据号：{order.get('doc_no') or '未提供'}",
                f"客户：{order.get('customer') or '未提供'}",
                f"项目：{order.get('project_name') or '未提供'}",
                f"状态：{_STATUS_ZH.get(status, status) or '未提供'}",
                f"来源：{_SOURCE_ZH.get(source, source) or '未提供'}",
                f"下单日期：{order.get('order_date') or '未提供'}",
                f"交货日期：{order.get('delivery_date') or '未提供'}",
                f"进入本系统：{order.get('created_at') or '未提供'}",
                f"最近改动：{order.get('updated_at') or '未提供'}",
                "",
                f"任务单：{counts.get('task_sheets', 0)} 张　料单：{counts.get('material_lists', 0)} 份　"
                f"合同：{counts.get('contracts', 0)} 份　报价：{counts.get('quotes', 0)} 份",
                f"客户资料文件：{counts.get('files', 0)} 份　导出的订单文书：{counts.get('exports', 0)} 份",
            ]
            self._summary_title.setText(f"当前单「{order.get('contract_no') or '未提供'}」的概况")
        else:
            customer = overview.get("customer") if isinstance(overview, dict) else None
            n = len(order_rows)
            with_sheets = sum(1 for o in order_rows
                              if o.get("id") is not None and sheet_counts.get(int(o["id"]), 0))
            stats = overview.get("stats") if isinstance(overview, dict) else {}
            name = (customer or {}).get("name") if customer else ""
            lines = [
                f"范围：{self._where_text()}",
                f"订单：{n} 个（其中 {with_sheets} 个已有任务单）",
                f"任务单：{(stats or {}).get('sheet_count', 0)} 张　文件：{(stats or {}).get('file_count', 0)} 份",
                f"最近制单日期：{(stats or {}).get('last_order_date') or '未提供'}",
                "",
                "在检索栏填完整合同号（或点订单表里的一行）即可看那一单的概况。",
            ]
            self._summary_title.setText(f"「{name}」的概况" if name and name != "全部客户" else "当前范围的概况")
        self._summary.setText("\n".join(lines))

    def _fill_log(self, rows: list[dict]) -> None:
        self._log_rows = [dict(r) for r in rows]
        self._log_table.setRowCount(len(self._log_rows))
        for r, row in enumerate(self._log_rows):
            target = row.get("entity_zh") or ""
            if row.get("entity_id") is not None:
                target = f"{target} #{row.get('entity_id')}"
            values = (row.get("at") or "", row.get("actor") or "", row.get("action_zh") or "",
                      target, row.get("text") or "")
            for c, value in enumerate(values):
                self._log_table.setItem(r, c, QTableWidgetItem(str(value)))
        self._log_table.resizeColumnsToContents()
        n = len(self._log_rows)
        scope = self._where_text()
        self._log_note.setText(f"{scope}最近 {n} 条变动" if n else f"{scope}还没有变动记录。")

    def _resync_opened(self, conn) -> list[str]:
        """本会话用外部程序打开过的文件：本地改了就回传云端。返回中文说明列表（只列真回传了的）。"""
        if not self._opened_file_ids:
            return []
        from bll.store import blobs

        said: list[str] = []
        for fid, opened_at in list(self._opened_file_ids.items()):
            try:
                changed, note = blobs.resync_if_changed(conn, fid, local_path=opened_at)
            except Exception as exc:  # noqa: BLE001 - 回传是旁路，任何异常都不拦刷新
                import sys

                print(f"[orders] 回传检查失败 {fid}: {exc!r}", file=sys.stderr, flush=True)
                continue
            if changed:
                said.append(note)
        return said

    def sync_files_to_cloud(self) -> str:
        """「同步到云端」按钮：把文件页签当前列出的文件里本地改过的都回传。返回中文小结。"""
        from bll.store import blobs, db

        rows = self._selected_files() or list(self._files)
        if not rows:
            # 列文件那步连不上库时 self._files 就是空的，「没有文件」是假话（2026-09-15）
            said = (f"列不出文件：打不开数据库——{self._db_why}" if self._db_why
                    else "文件页签里没有文件。")
            self._hint.setText(said)
            return said
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，没法补传：{exc}"
            self._hint.setText(said)
            return said
        changed: list[str] = []
        failed: list[str] = []
        try:
            for r in rows:
                ok, note = blobs.resync_if_changed(conn, int(r["id"]))
                if ok:
                    changed.append(str(r.get("file_name") or r["id"]))
                elif "没能回传" in note or "读不了" in note:
                    failed.append(f"{r.get('file_name') or r['id']}：{note}")
        finally:
            conn.close()
        if changed:
            said = f"已回传 {len(changed)} 份改过的文件：" + "、".join(changed)
        else:
            said = f"检查了 {len(rows)} 份文件，本地都没有改动，云端已是最新。"
        if failed:
            said += "；" + "；".join(failed)
        self.refresh()
        self._hint.setText(said)
        return said

    def _change_doc_kind(self, rows: list[dict], kind: str = "") -> str:
        """改选中文件的单据类型（用户第 1 条）。`kind` 空则弹选择框（离屏测试直接传码）。"""
        if not rows:
            said = "先在「文件」里选中要改类型的文件。"
            self._hint.setText(said)
            return said
        from bll.store.customer_overview import DOC_KIND_ZH

        if not kind:
            if not self._exec_dialogs:
                return "没有指定单据类型。"
            from PySide6.QtWidgets import QInputDialog

            labels = [DOC_KIND_ZH[k] for k in _EDITABLE_DOC_KINDS]
            current_zh = str(rows[0].get("doc_kind_zh") or "")
            start = labels.index(current_zh) if current_zh in labels else 0
            choice, ok = QInputDialog.getItem(self, "改单据类型",
                                              f"把选中的 {len(rows)} 份文件改成：", labels, start, False)
            if not ok or not choice:
                return ""
            kind = _EDITABLE_DOC_KINDS[labels.index(choice)]
        from bll.store import db, stores

        try:
            conn = db.connect()
        except OSError as exc:
            # AI 直传 kind 也走这里：原因要进返回值，模型才拿得到（2026-09-15）
            said = f"打不开数据库，单据类型没改成：{exc}"
            self._hint.setText(said)
            return said
        saids: list[str] = []
        try:
            for r in rows:
                saids.append(stores.set_doc_kind(conn, int(r["id"]), kind))
        finally:
            conn.close()
        self.refresh()
        said = saids[0] if len(saids) == 1 else f"已把 {len(rows)} 份文件的单据类型改成「{DOC_KIND_ZH.get(kind, kind)}」。"
        self._hint.setText(said)
        return said

    def doc_no_dialog(self) -> str:
        """「填单据号」按钮：给当前单填 S 打头的单据号。返回中文结果。"""
        oid = self.current_order_id()
        if oid is None:
            said = "在检索栏「合同号」里填完整合同号（或点订单表里的一行）锁定当前单，再填单据号。"
            self._hint.setText(said)
            return said
        if not self._exec_dialogs:
            return "没有指定单据号。"
        from PySide6.QtWidgets import QInputDialog

        # 预填值回查库，不用表格行缓存：当前单可能被客户 / 日期条件筛出列表，缓存里没有它，
        # 预填成空串再点确定就把已有单据号清掉了（2026-09-07 审计）
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，查不到现在的单据号，先不弹填写框：{exc}"
            self._hint.setText(said)
            return said
        try:
            r = conn.execute("SELECT doc_no FROM orders WHERE id = ?", (oid,)).fetchone()
        finally:
            conn.close()
        current = str(r["doc_no"] or "") if r is not None else ""
        text, ok = QInputDialog.getText(self, "填单据号",
                                        f"合同号「{self.current_order_no()}」的单据号（S 打头；清空即删除）：",
                                        text=current)
        if not ok:
            return ""
        return self.set_doc_no(text)

    def set_doc_no(self, doc_no: str) -> str:
        """给当前单填 / 改 / 清单据号（AI 与测试也走这里）。返回中文结果（也写进底栏）。"""
        from bll.store import db
        from bll.store.order_ops import set_doc_no

        oid = self.current_order_id()
        if oid is None:
            said = "没有锁定当前单，单据号没处填。"
            self._hint.setText(said)
            return said
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，单据号没填成：{exc}"
            self._hint.setText(said)
            return said
        try:
            said = set_doc_no(conn, oid, doc_no)
        except ValueError as exc:
            said = str(exc)
        finally:
            conn.close()
        self.refresh()
        self._hint.setText(said)
        return said

    def _order_row_index(self, row: dict) -> int:
        """一条订单行在表里的行号（按 id 找；找不到返回 -1）。右键菜单只拿得到行内容。"""
        oid = (row or {}).get("id")
        if oid is None:
            return -1
        for i, o in enumerate(self._order_rows):
            if o.get("id") is not None and int(o["id"]) == int(oid):
                return i
        return -1

    def _orders_menu_extra(self, menu, rows: list[dict]) -> None:
        # 「按这一单收窄」从单击挪到这里（2026-09-11 用户第 5 条）：单击只选中，
        # 要改变看到的范围得明确点一下——筛选会让别的订单从眼前消失，不该是误触的结果。
        i = self._order_row_index(rows[0]) if rows else -1
        act = menu.addAction("只看这一单", lambda: self._filter_by_order_row(i))
        act.setEnabled(i >= 0)
        act.setToolTip("把这一单的合同号填进检索栏，三个页签都只看它；要看全部点「清除」")
        customer = str((rows[0] if rows else {}).get("customer") or "").strip()
        act = menu.addAction(f"只看客户「{customer}」" if customer else "只看这个客户",
                             lambda: self._filter_by_order_row(i, by_customer=True))
        act.setEnabled(i >= 0 and bool(customer))
        if not customer:
            act.setToolTip("这一单没有客户名")
        # 原「打开订单文件夹」（本机归档目录）2026-09-15 删：改成跳到「文件」页签看库里这一单的文件
        act = menu.addAction("看这一单的文件", lambda: self._filter_by_order_row(i))
        act.setEnabled(i >= 0)
        act.setToolTip("跳到「文件」页签，列的是库里这一单名下的文件（含只在云端的）")
        menu.addAction("填单据号…", lambda: self._doc_no_for_rows(rows))
        # 2026-09-20：顶栏那两个键并成「导出订单/合同」跳格式页之后，**按库里这一单直接出单据**
        # 那条路（建号 → 没价转报价页 → 表单 → 确定性渲染，零模型）在界面上就没有入口了。
        # 它不是旧功能的残余：它读的是人核过的库内明细与报价，比「让模型再读一遍原件」确定
        # （铁律 1），而且报价页的「报价完成，回去出单」整条回程全靠它起头——没有起头的人，
        # 那条回程就是本仓反复记的「写好了没人调用 = 这个功能不存在」。所以挪到这儿，没有删。
        menu.addSeparator()
        for key, what in (("order", "订单"), ("contract", "合同")):
            act = menu.addAction(f"按库里这一单出{what}…",
                                 lambda _=False, k=key, r=rows: self._export_row_doc(r, k))
            act.setEnabled(bool(rows))
            act.setToolTip(f"不读文件、不过模型：直接拿库里这一单的逐片明细与报价出{what}。"
                           "没有合同号会先建号，明细没有价会先转报价页")

    def _export_row_doc(self, rows: list[dict], form_key: str) -> str:
        """订单行右键「按库里这一单出订单 / 合同」：先把这一行锁成当前单，再走 `_export_doc`。

        锁定只记 id、**不往检索栏里写字**（同 `_doc_no_for_rows`，2026-09-11 第 5 条：
        右键出一份单据不该顺手把视野筛掉）。
        """
        if not rows:
            return "先选中一单。"
        oid = rows[0].get("id")
        if oid is not None:
            self._picked_order_id = int(oid)
            self._update_stats_text()   # 页眉立刻跟上：让人看清这一份出给哪一单
        return self._export_doc(form_key)

    def _doc_no_for_rows(self, rows: list[dict]) -> str:
        """订单行右键「填单据号」：先把这一单锁定为当前单，再走填单据号对话框。

        锁定只记 id，**不往检索栏里写字**（2026-09-11 用户第 5 条：右键填个单据号不该
        顺手把视野筛掉）。要收窄另有「只看这一单」。
        """
        if not rows:
            return "先选中一单。"
        oid = rows[0].get("id")
        if oid is not None:
            self._picked_order_id = int(oid)
            self._update_stats_text()   # 页眉立刻跟上：对话框上要让人看清填给哪一单
        return self.doc_no_dialog()

    def _selected_order_rows(self) -> list[dict]:
        """订单主表选中的行；没选中但锁定了当前单，就用当前单。"""
        rows = [self._order_rows[i.row()] for i in self._orders_table.selectionModel().selectedRows()
                if 0 <= i.row() < len(self._order_rows)]
        if rows:
            return rows
        oid = self.current_order_id()
        if oid is not None:
            return [o for o in self._order_rows if o.get("id") is not None and int(o["id"]) == oid]
        return []

    def _on_order_row_clicked(self, row: int, _col: int = 0) -> None:
        """点订单行 = **只选中它**，不动检索栏、不重新筛选（2026-09-11 用户第 5 条）。

        用户原话：「在点击任意订单文件夹的任意位置的时候，只是单纯选中它而不是选中客户名称
        进入筛选，把这个功能放进右键里」。原先点一下就往检索栏里写字（有号写合同号、
        没号写客户名），整页三个页签跟着缩——想看一眼某一单的行，代价是把视野丢掉，
        还得再去「清除」才能回来。现在点击只做两件事：这一行被选中、它成为**当前单**
        （换号 / 填单据号 / 删除 / 导出订单 / 别的页面问「当前单是谁」都认它）。
        要按它收窄视野，右键里有「只看这一单」「只看这个客户」（`_filter_by_order_row`）。

        当前单记的是 id 不是文本（2026-09-08 用户第 3 条留下的口径）：没有合同号的单
        填不进检索栏，只能靠点中的这一行认出来。2026-09-11 起新单一律自动补 LS 号，
        但老单在补上号之前仍走这条路。
        """
        if not (0 <= row < len(self._order_rows)):
            return
        oid = self._order_rows[row].get("id")
        self._picked_order_id = int(oid) if oid is not None else None
        # 仍然要刷新：订单概况 / 更改记录 跟着当前单走。筛选条件一个字都没动，
        # 所以三个页签列出来的东西不变（列表不会在脚下缩掉）。
        self.refresh()

    def _filter_by_order_row(self, row: int, *, by_customer: bool = False) -> str:
        """右键「只看这一单 / 只看这个客户」：把条件填进检索栏并刷新（即从前点击的行为）。

        返回中文结果（也写进底栏）——筛选会让别的行消失，不说一声和「订单丢了」长得一样。
        """
        if not (0 <= row < len(self._order_rows)):
            said = "先在订单表里选中一单。"
            self._hint.setText(said)
            return said
        picked = self._order_rows[row]
        oid = picked.get("id")
        self._picked_order_id = int(oid) if oid is not None else None
        customer = str(picked.get("customer") or "").strip()
        no = str(picked.get("contract_no") or "").strip()
        if by_customer:
            if not customer:
                said = "这一单没有客户名，没法按客户筛选。"
                self._hint.setText(said)
                return said
            self._f_order_no.clear()      # 说了只按客户看，就不能还叠着上一个合同号的筛选
            self._f_customer.setText(customer)
            self.refresh()
            said = f"已只看客户「{customer}」的内容；要看全部点检索栏的「清除」。"
        else:
            if no:
                self._f_order_no.setText(no)
            else:
                # 没有合同号的老单填不进合同号框：退而求其次按客户收窄，并如实说
                self._f_order_no.clear()
                if customer:
                    self._f_customer.setText(customer)
            self.refresh()
            if no:
                said = f"已只看合同号「{no}」的内容；要看全部点检索栏的「清除」。"
            elif customer:
                said = (f"这一单还没有合同号，填不进合同号框，已改为只看客户「{customer}」的内容；"
                        f"要看全部点检索栏的「清除」。")
            else:
                said = "这一单既没有合同号也没有客户名，没法收窄视野。"
        self._hint.setText(said)
        return said

    def _on_order_row_activated(self, row: int, col: int = 0) -> None:
        """双击订单行 = 按这一单收窄并跳到「文件」页签（2026-09-08 用户第 1 条）。

        单击只选中（第 5 条），双击才钻进去——「双击订单要看到对应的图纸与合同」那条需求
        靠的就是收窄这一步，不筛的话跳过去看到的是全库的文件。
        """
        if not (0 <= row < len(self._order_rows)):
            return
        self._filter_by_order_row(row)
        self._tabs.setCurrentIndex(1)

    def _fill_ledger(self, rows, total: int, filters) -> None:
        #: 行缓存：表格里第 r 行对应的库记录（右键菜单要用）
        self._rows = [dict(r) for r in rows]
        self._sheets_note.setText(
            f"任务单 {len(rows)} 张" + (f"（库里共 {total} 张）" if total != len(rows) else ""))
        self._table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            values = (
                row["task_no"], row["quality_grade"], row["customer"],
                row["project_name"], row["salesman"], row["order_date"],
                row["delivery_date"],
                "" if row["total_qty"] is None else str(row["total_qty"]),
                "" if row["total_area_m2"] is None else f"{row['total_area_m2']:.2f}",
            )
            for c, value in enumerate(values):
                self._table.setItem(r, c, QTableWidgetItem(str(value)))
        self._table.resizeColumnsToContents()
        self._ledger_note.setText(self._selection_text())
        # 2026-09-08 用户第 2 条：「共 N 个订单，但…」「库里还没有单据…」这类每次刷新都要
        # 念一遍的提示全部删掉。数目自己看表就是了；底栏只留**操作结果**（导入了几份、
        # 换号成功没有），刷新本身不再往那儿写字。
        self._hint.clear()
        self._bar.clear()

    def _selection_text(self) -> str:
        """检索栏锁定了谁、订单表里又选中了哪一单：给页签内的小字用。
        两样都没有就**什么都不说**（2026-09-08）。

        选中与筛选 2026-09-11 起是两件事（用户第 5 条），所以要分开说——不然
        「当前单号「X」」会被当成「现在列的就是 X 名下的东西」，而表里其实是全部。
        """
        bits = []
        text = self._f_customer.text().strip()
        customer = self._customer_index.get(text, "") if text else ""
        if customer:
            bits.append(f"当前客户「{customer}」")
        scoped = self.scoped_order_id()
        if scoped is not None:
            bits.append(f"当前合同号「{self._order_contract.get(scoped, '') or '未提供'}」")
        picked = self.current_order_id()
        if picked is not None and picked != scoped:
            no = self._order_contract.get(picked, "")
            bits.append(f"订单表里选中了「{no or '还没有合同号的那一单'}」"
                        f"（只是选中，没有按它筛选；要收窄请右键「只看这一单」）")
        return "，".join(bits)

    def _where_text(self) -> str:
        """**列出来的这些东西**是谁名下的：检索栏锁了单号 / 客户就点名，否则说筛选条件，
        再否则说「库里」。

        照的是 `scoped_order_id()`（检索条件），不是 `current_order_id()`（含点中的行）
        ——2026-09-11 起单击只选中不筛选，拿当前单说事就会出现「合同号 X 名下还没有文件」
        配着一张列着全库文件的表，是在报假位置。
        """
        oid = self.scoped_order_id()
        no = self._order_contract.get(oid, "") if oid is not None else ""
        if no:
            return f"合同号「{no}」名下"
        text = self._f_customer.text().strip()
        customer = self._customer_index.get(text, "") if text else ""
        if not customer and oid is not None:
            customer = self._order_customer.get(oid, "")
        if customer:
            return f"「{customer}」名下"
        active = self._filters.describe() if self._filters is not None else ""
        return f"按 {active}检索的范围里" if active else "库里"

    def _fill_files(self, overview: dict) -> None:
        files = list(overview.get("files") or [])
        self._files = files
        self._files_table.setRowCount(len(files))
        for r, f in enumerate(files):
            values = (f.get("file_name") or "未提供", f.get("doc_kind_zh") or "未分类",
                      f.get("preview_zh") or "", f.get("size_text") or "未提供",
                      f.get("order_label") or "未归属", f.get("created_at") or "")
            for c, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if c == 0:
                    # 悬停不再显示本机路径（多数是别台机器上的 D:\ 路径或一条若依 URL），
                    # 说的是这份文件在云端的状态（2026-09-15）
                    key = str(f.get("oss_key") or "").strip()
                    item.setToolTip(f"云端：{key}" if key else "还没上云（等补传）")
                self._files_table.setItem(r, c, item)
        self._files_table.resizeColumnsToContents()
        if not files:
            self._files_note.setText(f"{self._where_text()}还没有文件。点「导入资料」导进来。")
        else:
            self._files_note.setText(f"共 {len(files)} 份，双击预览")

    def _fill_chat(self, overview: dict) -> None:
        from bll.store.chat_records import MESSAGE_TYPE_ZH

        chat = overview.get("chat") or {}
        msgs = list(reversed(chat.get("messages") or []))     # 最新在底部
        self._chat_rows = msgs
        order_nos = {oid: no for no, oid in self._order_index.items()}
        self._chat_table.setRowCount(len(msgs))
        for r, m in enumerate(msgs):
            attach = str(m.get("attachment_path") or "")
            oid = m.get("order_id")
            values = (m.get("sent_at") or "未提供", m.get("sender") or "未提供",
                      MESSAGE_TYPE_ZH.get(str(m.get("message_type") or "text"),
                                          str(m.get("message_type") or "")),
                      m.get("content") or "未提供",
                      Path(attach).name if attach else "未提供",
                      (order_nos.get(int(oid)) or str(oid)) if oid is not None else "未归属")
            for c, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if c == 4 and attach:
                    item.setToolTip(attach)
                self._chat_table.setItem(r, c, item)
        self._chat_table.resizeColumnsToContents()
        self._chat_table.resizeRowsToContents()
        self._apply_chat_filter()
        self._chat_table.scrollToBottom()

    def _apply_chat_filter(self) -> None:
        keyword = self._chat_search.text().strip().lower()
        shown = 0
        for i, m in enumerate(self._chat_rows):
            hay = f"{m.get('content', '')} {m.get('sender', '')}".lower()
            hit = (not keyword) or (keyword in hay)
            self._chat_table.setRowHidden(i, not hit)
            shown += 1 if hit else 0
        total = int(((self._overview.get("chat") or {}).get("total")) or 0)
        loaded = len(self._chat_rows)
        if not loaded:
            self._chat_count.setText(
                f"{self._where_text()}还没有沟通记录。点「导入聊天记录」把微信导出的 txt 或 CSV 归进来。")
        elif keyword:
            self._chat_count.setText(f"含「{keyword}」的有 {shown} 条（已加载 {loaded} 条）")
        else:
            self._chat_count.setText(f"最近 {loaded} 条（共 {total} 条）")

    # ================================================================ 当前客户 / 当前单（从检索栏推）

    def scoped_order_id(self) -> int | None:
        """**检索栏**锁定的那一单（只认合同号框里的文本）。没锁定返回 None。

        与 `current_order_id()` 的分工（2026-09-11 用户第 5 条之后必须分开）：
        - 本函数回答「现在列出来的是哪一单的东西」——三个页签的内容由检索条件决定，
          页签上那几句「XX 名下还没有文件」也必须照它说，否则就是报假位置；
        - `current_order_id()` 回答「操作打在哪一单上」——点中的那一行也算数。
        单击只选中、不筛选之后，这两者会不一样（选中了 A 单，列表仍是全部）。
        """
        no = self._f_order_no.text().strip()
        if not no:
            return None
        hit = self._order_index.get(no)
        if hit is None:
            from bll.store.order_ops import normalize_doc_no

            hit = self._order_index.get(normalize_doc_no(no))
        return hit

    def current_order_id(self) -> int | None:
        """当前单：单号框文本**精确**等于某单的单号或单据号（单据号小写 s 也认）；
        单号框认不出时，退回**订单表里点中的那一行**。

        2026-09-08 加后半条。只认文本的话，`contract_no` 为空的单（A 列显示「未提供」）
        永远成不了当前单——填不进去那个框——于是给它换号 / 填单据号 / 删除 / 导出全都做不了。
        点中的行是用户明确指出来的一单，比文本框更硬的凭据。
        """
        picked = getattr(self, "_picked_order_id", None)
        if picked is not None:
            # 点中的那一单被筛掉了就不再算数（免得看不见的单被误改）
            for row in self._order_rows:
                if row.get("id") is not None and int(row["id"]) == int(picked):
                    return int(picked)
        no = self._f_order_no.text().strip()
        if no:
            hit = self._order_index.get(no)
            if hit is None:
                from bll.store.order_ops import normalize_doc_no

                hit = self._order_index.get(normalize_doc_no(no))
            if hit is not None:
                return hit
        return None

    def current_order_no(self) -> str:
        """当前单的**单号**（就算单号框里填的是单据号，返回的也是单号——归属、导出都按单号说）。

        没有单号的单如实返回空串（调用方显示「未提供」）——**不拿单据号或别的号顶替**（铁律 3）。
        """
        oid = self.current_order_id()
        if oid is None:
            return ""
        mapped = getattr(self, "_order_contract", {}).get(oid)
        if mapped is not None:
            return mapped
        return self._f_order_no.text().strip()

    def current_order_context(self) -> dict:
        """给其他页用的「当前单」（经壳层 MainWindow.order_context 转交，页面之间不互相引用）。"""
        oid = self.current_order_id()
        row = next((o for o in self._order_rows if o.get("id") is not None and int(o["id"]) == oid), {}) \
            if oid is not None else {}
        return {
            "order_id": oid,
            "order_no": self.current_order_no(),
            "doc_no": str(row.get("doc_no") or ""),
            "customer": self.current_customer(),
            "project": str(row.get("project_name") or ""),
        }

    def current_customer(self) -> str:
        """客户框精确命中 → 标准名；否则有当前单 → 那一单的客户；否则空（半截文字不算）。"""
        text = self._f_customer.text().strip()
        if text and text in self._customer_index:
            return self._customer_index[text]
        oid = self.current_order_id()
        if oid is not None:
            return self._order_customer.get(oid, "")
        return ""

    def select_customer(self, name: str) -> bool:
        """把客户填进检索栏并刷新（AI 跳转与测试用）。返回是否精确命中。"""
        self._f_customer.setText((name or "").strip())
        self.refresh()
        return (not name.strip()) or (self.current_customer() != "")

    def select_order(self, contract_no: str) -> bool:
        """把单号填进检索栏并刷新。返回是否精确命中（空串 = 清掉，返回 True）。

        空串要**连点选的那一行一起解掉**（2026-09-08）：当前单现在有两个来源——单号框文本
        和订单表里点中的行——只清文本的话，AI 说「取消当前单」之后它其实还锁着。
        """
        no = (contract_no or "").strip()
        if not no:
            self._picked_order_id = None
        self._f_order_no.setText(no)
        self.refresh()
        return (not no) or (self.current_order_id() is not None)

    def _pick_target_order(self) -> tuple[int | None, bool]:
        """归属目标：有当前单就是它；否则弹单号清单让人挑（含取消归属）。返回 (order_id, 用户没取消)。"""
        oid = self.current_order_id()
        if oid is not None:
            return oid, True
        candidates = list(getattr(self, "_order_picker_labels", []))
        if not candidates:
            # 列不出 ≠ 没有：连不上库时候选表是空的，不能让人去「新建合同号」（2026-09-15）
            self._hint.setText(f"列不出合同号：打不开数据库——{self._db_why}" if self._db_why
                               else "库里还没有合同号，先点「新建合同号」。")
            return None, False
        if self._filters is not None and self._filters.order_ids:
            wanted = set(self._filters.order_ids)
            narrowed = [(i, label) for i, label in candidates if i in wanted]
            candidates = narrowed or candidates
        from PySide6.QtWidgets import QInputDialog

        labels = ["（取消归属）"] + [label for _i, label in candidates]
        choice, ok = QInputDialog.getItem(self, "归到哪个合同号", "把选中的记录归到：",
                                          labels, 0, False)
        if not ok:
            return None, False
        i = labels.index(choice)
        return (None if i == 0 else candidates[i - 1][0]), True

    def _new_order_dialog(self, *, reason: str = "") -> bool:
        """新建单号：客户在对话框里填（预填当前客户）；单号预填默认规则出的号，可改。

        返回**是否真的建成了号**——「导出订单」发现还没有单号时会先叫它（2026-09-06 用户拍板
        「可以强制出一个单号」），建完接着往下出单。`reason` 是对话框顶上那句「为什么要建号」。
        """
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout

        from bll.store import db
        from bll.store.order_ops import generate_order_no

        if not self._exec_dialogs:
            # 离屏 / 测试：模态框 exec 会卡住事件循环，如实说该怎么做（口径同 _show_import_menu）
            self._hint.setText("离屏模式不弹对话框；请调 create_order_no() 直接建号。")
            return False
        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return False
        try:
            suggested = generate_order_no(conn)
        except ValueError as exc:
            self._hint.setText(str(exc))
            return False
        finally:
            conn.close()

        dlg = QDialog(self)
        dlg.setWindowTitle("新建合同号")
        form = QFormLayout(dlg)
        if reason:
            why = QLabel(reason)
            why.setWordWrap(True)
            why.setProperty("class", "infoText")
            why.setMinimumWidth(380)
            form.addRow(why)
        cust_edit = QLineEdit(self.current_customer() or self._f_customer.text().strip())
        cust_edit.setPlaceholderText("客户全名；新客户直接填")
        completer = QCompleter(self._customer_choices)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        cust_edit.setCompleter(completer)
        form.addRow("客户", cust_edit)
        no_edit = QLineEdit(suggested)
        no_edit.setToolTip("按 config/app.yaml 的 order_no 规则出的临时号；ERP 的 JX 号只能采用，"
                           "库里查得到才允许填")
        form.addRow("合同号", no_edit)
        project_edit = QLineEdit()
        project_edit.setPlaceholderText("项目名称，可空")
        form.addRow("项目", project_edit)
        od_edit = QLineEdit(clock.today_str())
        form.addRow("下单日期", od_edit)
        dd_edit = QLineEdit()
        dd_edit.setPlaceholderText("YYYY-MM-DD，可空")
        form.addRow("交货日期", dd_edit)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("新建")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        wire_button_cursors(dlg)
        if not dlg.exec():
            self._hint.setText("没有新建合同号。")
            return False
        self.create_order_no(customer=cust_edit.text(), contract_no=no_edit.text(),
                             project_name=project_edit.text(), order_date=od_edit.text(),
                             delivery_date=dd_edit.text())
        return self.current_order_id() is not None

    def create_order_no(self, *, customer: str = "", contract_no: str = "",
                        project_name: str = "", order_date: str = "",
                        delivery_date: str = "") -> str:
        """新建单号并把它填进单号框。返回中文结果（也写进底栏）。customer 空 = 当前客户。"""
        from bll.store import db
        from bll.store.order_ops import create_order

        customer = (customer or "").strip() or self.current_customer()
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{exc}"
            self._hint.setText(said)
            return said
        try:
            _oid, no = create_order(conn, customer=customer, project_name=project_name,
                                    order_date=order_date, delivery_date=delivery_date,
                                    contract_no=contract_no)
        except ValueError as exc:
            said = str(exc)
            self._hint.setText(said)
            return said
        finally:
            conn.close()
        self._f_order_no.setText(no)
        self.refresh()
        self.notify_stage_changed()
        said = f"已新建合同号「{no}」并填进检索栏。现在导入的资料、聊天记录都会归到它名下。"
        self._hint.setText(said)
        return said

    def rename_current_order(self, new_no: str = "") -> str:
        """把当前单的号换掉（临时号 → ERP 的 JX 号）。`new_no` 为空则弹框问。返回中文结果。"""
        oid = self.current_order_id()
        if oid is None:
            said = ("先选一单再点「换合同号」：在订单表里点中那一行，或在检索栏「合同号」里填完整合同号。"
                    "（没有合同号的单只能靠点行选中——它填不进合同号框。）")
            self._hint.setText(said)
            return said
        old = self.current_order_no()
        new_no = (new_no or "").strip()
        if not new_no:
            if not self._exec_dialogs:
                said = "离屏模式不弹对话框；请把新合同号传给 rename_current_order()。"
                self._hint.setText(said)
                return said
            from PySide6.QtWidgets import QInputDialog

            # 没有单号的单走的是「补一个号」，别把对话框写成「把单号「」换成」（铁律 3）
            prompt = (f"把合同号「{old}」换成（填 ERP 录入后拿到的 JX 号）：" if old
                      else "这一单还没有合同号，给它填一个（ERP 录入后拿到的 JX 号，或厂里的临时号）：")
            new_no, ok = QInputDialog.getText(self, "换合同号" if old else "填合同号", prompt)
            if not ok or not str(new_no).strip():
                said = "没有换合同号。"
                self._hint.setText(said)
                return said
            new_no = str(new_no).strip()

        from bll.store import db
        from bll.store.order_ops import rename_order_no

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{exc}"
            self._hint.setText(said)
            return said
        try:
            said = rename_order_no(conn, oid, new_no)
        except ValueError as exc:
            said = str(exc)
            self._hint.setText(said)
            return said
        finally:
            conn.close()
        self._f_order_no.setText(new_no)
        self.refresh()
        self.notify_stage_changed()
        self._hint.setText(said)
        return said

    def delete_current_order(self) -> str:
        oid = self.current_order_id()
        if oid is None:
            said = "先选一单再点删除：在订单表里点中那一行，或在检索栏「合同号」里填完整合同号。"
            self._hint.setText(said)
            return said
        no = self.current_order_no()
        if not self._confirm("删除合同号",
                             f"要删除合同号「{no}」吗？只删合同号本身，名下的文件、任务单、"
                             "料单、合同、沟通记录都保留，只是不再挂在这个合同号下。",
                             "删除合同号"):
            return ""
        from bll.store import db
        from bll.store.deletes import delete_order

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，合同号「{no}」没删成：{exc}"
            self._hint.setText(said)
            return said
        try:
            said = delete_order(conn, oid)
        finally:
            conn.close()
        self._f_order_no.clear()
        self.refresh()
        self.notify_stage_changed()
        self._hint.setText(said)
        return said

    def _delete_order_rows(self, rows: list[dict]) -> str:
        """订单主表右键「删除」：只删单号本身，名下单据全保留（同「删除当前单」）。
        右键菜单自带确认，这里不再弹。删掉的若是当前单，顺手清掉单号框。"""
        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        if not ids:
            return "没有选中订单。"
        from bll.store import db
        from bll.store.deletes import delete_order

        current = self.current_order_id()
        saids: list[str] = []
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，{len(ids)} 个合同号都没删成：{exc}"
            self._hint.setText(said)
            return said
        try:
            for oid in ids:
                saids.append(delete_order(conn, oid))
        finally:
            conn.close()
        if current in ids:
            self._f_order_no.clear()
        self.refresh()
        self.notify_stage_changed()
        return "；".join(s for s in saids if s) or f"已删除 {len(ids)} 个合同号。"

    # ================================================================ 检索栏

    def _current_filters(self) -> dict:
        """检索栏的原始文本（解析在 bll/store/order_filter.resolve_filters）。"""
        grade = self._f_grade.currentData()
        return {
            "customer": self._f_customer.text(),
            "order_no": self._f_order_no.text(),
            "task_no": self._f_task_no.text(),
            "project_name": self._f_project.text(),
            "salesman": self._f_salesman.text(),
            "quality_grade": "" if grade in (None, "*") else str(grade),
            "date_from": self._f_date_from.text(),
            "date_to": self._f_date_to.text(),
        }

    def _fill_grade_choices(self, conn) -> None:
        """等级下拉的选项 = 库里 DISTINCT quality_grade（现场会扩，不写死）。
        选项没变就不动下拉，避免打断用户正在看的选择。"""
        grades = [r[0] for r in conn.execute(
            "SELECT DISTINCT quality_grade FROM task_sheets"
            " WHERE TRIM(quality_grade) <> '' ORDER BY quality_grade")]
        current = {self._f_grade.itemData(i) for i in range(1, self._f_grade.count())}
        if set(grades) == current:
            return
        keep = self._f_grade.currentData()
        self._f_grade.blockSignals(True)
        self._f_grade.clear()
        self._f_grade.addItem("全部等级", "*")
        for g in grades:
            self._f_grade.addItem(g, g)
        index = self._f_grade.findData(keep)
        self._f_grade.setCurrentIndex(index if index >= 0 else 0)
        self._f_grade.blockSignals(False)

    def _clear_filters(self) -> None:
        for w in (self._f_customer, self._f_order_no, self._f_task_no, self._f_project,
                  self._f_salesman, self._f_date_from, self._f_date_to):
            w.clear()
        self._f_grade.blockSignals(True)
        self._f_grade.setCurrentIndex(0)
        self._f_grade.blockSignals(False)
        self._picked_order_id = None      # 「清除」也解掉点中的那一单，否则清不干净
        self.refresh()

    # ================================================================ 确认框

    def _confirm(self, title: str, text: str, ok_label: str) -> bool:
        """删除前的确认。测试把 _confirm_dialogs 置 False 直接放行。"""
        if not self._confirm_dialogs:
            return True
        # QDialog 不是 QMessageBox（2026-09-24）：后者在 PySide2 + offscreen 上必段错误，
        # 「删除合同号」这扇确认框在 Win7 弹窗关里一直是空跑（doc 21 §4.2）
        from ui.widgets.confirm_dialog import ask

        return ask(self, title, text, confirm_text=ok_label, cancel_text="再想想", danger=True)

    # ================================================================ 导入资料

    def _import_menu_actions(self) -> list[tuple[str, object]]:
        """「导入资料」的选项（一个功能两条来路，用户 2026-09-05 第 2 条；第 4 条加客户资料表）。"""
        # 「从已链接的客户文件夹里选」2026-09-15 删（用户「所有链接本地盘的接口全都弃用」）：
        # 那是系统去翻本机 / 共享盘目录树，链条的头就是本地盘。当场选文件那条留着，尾巴一样
        # （登记 + 上云 + 归单）。
        return [
            ("从电脑上选文件", self._import_from_disk),
            ("导入客户资料表（ERP 导出的客户清单）", self._import_customer_list),
        ]

    def _show_import_menu(self) -> QMenu:
        # 手工 QMenu，不用 setMenu（Qt 会画三角箭头，违反铁律 5）
        menu = QMenu(self)
        for text, handler in self._import_menu_actions():
            act = menu.addAction(text)
            act.triggered.connect(lambda _=False, h=handler: h())
        if self._exec_dialogs:
            menu.exec(self._import_btn.mapToGlobal(self._import_btn.rect().bottomLeft()))
        return menu

    def _on_bar_triggered(self, signal: str) -> None:
        if signal == "import":
            self._import_from_disk()
        elif signal == "export_ledger":
            self.export_ledger()

    def _import_from_disk(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        paths, _flt = QFileDialog.getOpenFileNames(
            self, "选择要导入的资料", self._last_import_dir, _IMPORT_FILTER)
        if not paths:
            self._hint.setText("没有选择文件。")
            return
        self._last_import_dir = str(Path(paths[0]).parent)
        self.import_paths(paths)

    def _import_customer_list(self) -> None:
        """ERP 导出的客户资料表（xlsx）：内容按表头认，走同一条 import_file 路。"""
        from PySide6.QtWidgets import QFileDialog

        path, _flt = QFileDialog.getOpenFileName(
            self, "选择 ERP 导出的客户资料表", self._last_import_dir, "客户资料表 (*.xlsx);;所有文件 (*.*)")
        if not path:
            self._hint.setText("没有选择文件。")
            return
        self._last_import_dir = str(Path(path).parent)
        self.import_paths([path])

    # ================================================================ 客户资料（用户第 4 条）

    def customer_profile_dialog(self) -> str:
        """看 / 录 / 改当前客户的资料。客户框填的是库里没有的名字 → 新建档案。返回中文结果。"""
        from bll.store import db
        from bll.store.customers import get_customer

        name = self.current_customer() or self._f_customer.text().strip()
        if not name:
            said = "在检索栏「客户」里填客户名（已有的会补全，新客户直接填全名）再点「客户资料」。"
            self._hint.setText(said)
            return said
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{exc}"
            self._hint.setText(said)
            return said
        try:
            row = get_customer(conn, name)
        finally:
            conn.close()
        if not self._exec_dialogs:
            said = (f"客户「{row['name']}」的资料已打开。" if row else f"「{name}」还没有档案，可以新建。")
            self._hint.setText(said)
            return said
        from ui.widgets.customer_dialog import CustomerDialog

        dlg = CustomerDialog(row, name=name, parent=self)
        if not dlg.exec():
            self._hint.setText("没有改动客户资料。")
            return "没有改动客户资料。"
        return self.save_customer_profile(dlg.name(), dlg.changed_values() if row else dlg.values(),
                                          customer_id=int(row["id"]) if row else None)

    def save_customer_profile(self, name: str, fields: dict, *, customer_id: int | None = None) -> str:
        """写客户资料（新建或修改）。返回中文结果（也写进底栏）。"""
        from bll.store import db
        from bll.store.customers import create_customer, update_customer

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{exc}"
            self._hint.setText(said)
            return said
        try:
            if customer_id is None:
                _cid, said = create_customer(conn, name, fields)
            else:
                said = update_customer(conn, customer_id, fields)
        except ValueError as exc:
            said = str(exc)
        finally:
            conn.close()
        self.refresh()
        self._hint.setText(said)
        return said

    def import_paths(self, paths: list[str]) -> str:
        """导入若干文件，归到当前客户（和当前单号）名下。返回中文汇总（也写进底栏）。

        真正的导入循环在 `bll.sources.importer.import_paths`——核对页的「订单云文件夹」
        走的是同一份（2026-09-08），别在这里再写一遍。
        """
        from bll.sources.importer import import_paths as do_import
        from bll.store import db

        customer = self.current_customer()
        order_id = self.current_order_id()
        order_no = self.current_order_no()
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{exc}"
            self._hint.setText(said)
            return said
        try:
            _res, said, parsed_any = do_import(
                conn, paths, customer=customer, order_id=order_id, order_no=order_no)
        finally:
            conn.close()
        self.refresh()
        self._hint.setText(said)
        # 入库可能改变阶段完成度（接单那步就是看有没有单据）
        self.notify_stage_changed()
        if parsed_any:
            self._bar.show_hint("单据已入库。下一步到核对页跑一遍核对。",
                                action="去核对页", page="check")
        return said

    # ================================================================ 导出订单

    def export_doc_via_format(self) -> str:
        """顶栏「导出订单/合同」：跳到格式页，并把这一单名下的文件端出来挑。

        2026-09-20 用户拍板：「两个按键并成『导出订单/合同』，点击就会跳转到格式页
        并且自动打开『从这一单的文件里选』功能」。

        **和下面 `_export_doc` 那条路是两回事，别混**：
        · 这条读的是**这一单名下的某一份原件**（合同扫描件、料单、下单资料…），
          由 qwen 抄成表单再套真模板——原件上写了什么就出什么；
        · `_export_doc` 那条读的是**库里这一单的明细与报价**，零模型、确定性，
          没明细 / 没价会先转报价页。它现在挂在订单表的右键上（`_orders_menu_extra`）。
        两条出的都是厂里那几种版式，用的还是同一份渲染代码，差别只在数从哪儿来。

        **这里不建号**（与 `_export_doc` 不同）：那边建号是因为单号是出单据的连接键，
        而这边要的是「这一单名下已经有的文件」——给一张刚建号的空单列文件，
        列出来必然是空的，等于白弹一个对话框。没锁定就说清楚怎么锁定。
        """
        oid = self.current_order_id()
        if oid is None:
            said = ("还没有锁定是哪一单：在上面检索栏的「合同号」里填上，"
                    "或者在订单表里点中那一行，再点「导出订单/合同」。")
            self._hint.setText(said)
            return said
        no = self.current_order_no()
        said = (f"已跳到格式页，正在列合同号「{no}」名下的文件（含只在云端的）："
                "选一份要转的原件，再在那里的「导出 Excel 的格式」里选出哪一种单据。")
        self._hint.setText(said)
        # **不带 order_id**：格式页认的是壳层 `order_context()`，而它正是照
        # `current_order_id()` 算的（含这里点中的那一行）——同一件事已经说过一遍了。
        # 多传一个没人读的参数，就是本仓记的那种「旋钮转了没反应」。
        self.go("format", {"focus": "pick_order_file"})
        return said

    def export_order(self) -> str:
        """「导出订单」：出厂里那张《锦绣前程玻璃有限责任公司订单》（Excel，逐片明细）。"""
        return self._export_doc("order")

    def export_contract(self) -> str:
        """「导出合同」：出加工承揽合同（Excel）与 / 或大合同（Word），在合同表单里选。

        2026-09-14 用户拍板「导出订单和导出合同是两回事，应该有两个键」——在这之前
        「导出订单」出的其实是合同，名字和产物对不上。两条路前面几步完全一样
        （建号 → 有没有明细 / 价格 → 报价页），只是最后开哪张表单不同。
        """
        return self._export_doc("contract")

    def _export_doc(self, form_key: str) -> str:
        """「导出订单」/「导出合同」共用的前置（2026-09-05 第 2、3 条 + 2026-09-06 两条）。
        按下面的顺序自己往下走：

        1. 还没有单号 → **弹建号对话框**（客户与临时号已预填），建完接着往下；取消才退出，
           提示条上留「导出台账」的退路。单号不是导出的前提——它是导出过程里顺手办掉的一步。
        2. 既没有料单明细、也没有合同价档 → 如实说，指去「导入资料」。
        3. 没有料单但有合同价档 → 表体取合同价档，直接开表单（明细在合同模板里本来就有）。
        4. 有明细但没有价、报价也补不上 → 带着单号转报价页，那边有「报价完成，回去出单」。
        5. 价格齐了 → 打开对应的表单（工作区）。
        返回中文结果。
        """
        what = "订单" if form_key == "order" else "合同"
        oid = self.current_order_id()
        if oid is None:
            # 2026-09-06 用户拍板：**单号在 ERP 录入前本来就是空的**（JX 号要等客户确认、
            # ERP 录一遍才有），拿它当导出的前提是把因果搞反了——订单文书正是用来换那个号的。
            # 所以这里不再拦人，直接把建号对话框端出来：客户与临时号都预填好，点一下就建，
            # 建完接着往下出单。临时号（LS）只是占位，客户确认拿到 JX 号后在这里改过来即可。
            reason = ("这一单还没有合同号。合同号是这一单所有资料的连接键，"
                      f"先出一个临时号占位，出完的{what}发给客户确认；"
                      "客户确认、ERP 录入拿到 JX 号之后，回来把合同号改成那个号就行。")
            if not self._exec_dialogs:
                said = ("这一单还没有合同号。点「新建合同号」出一个临时号（或在合同号框里填完整合同号），"
                        f"再点「导出{what}」。要导整张台账清单的话，点提示条上的「导出台账」。")
                self._hint.setText(said)
                self._bar.show_hint("还没有合同号。", alt_action="导出台账", alt_signal="export_ledger")
                return said
            if not self._new_order_dialog(reason=reason):
                said = (self._hint.text()
                        or f"没有建合同号，{what}没有导出。要导整张台账清单的话，点提示条上的「导出台账」。")
                self._bar.show_hint("还没有合同号。", alt_action="导出台账", alt_signal="export_ledger")
                return said
            oid = self.current_order_id()
            if oid is None:
                return self._hint.text() or f"合同号没有建成，{what}没有导出。"
        from bll.exports_order import price_status
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{exc}"
            self._hint.setText(said)
            return said
        try:
            status = price_status(conn, oid)
        finally:
            conn.close()
        no = self.current_order_no()
        if status["lines"] == 0 and not status["contract_rows"]:
            said = f"合同号「{no}」名下既没有料单明细，也没有合同价档，先把料单或合同导进来再出{what}。"
            self._hint.setText(said)
            self._bar.show_hint(said, alt_action="导入资料", alt_signal="import", kind="warn")
            return said
        if status["lines"] == 0:
            # 2026-09-06 用户点出：明细在合同模板与大合同模板里本来就有——有合同就能出，
            # 不必非等料单。产品表取合同价档，逐片尺寸仍以料单为准（合同上写的就是「见料单」）。
            said = (f"合同号「{no}」名下还没有料单，表体将取自合同里的价档"
                    f"（{status['contract_rows']} 行），逐片尺寸以料单为准；已打开{what}表单。")
            if status["contract_unpriced"]:
                said += f" 其中 {status['contract_unpriced']} 行没有金额，单据里会空着并如实列为缺项。"
            self._hint.setText(said)
            self.go("form", {"form": form_key, "order_id": oid})
            return said
        if status["missing"]:
            said = (f"合同号「{no}」有 {status['missing']} 片玻璃还没有价格（料单不带价，报价也没算出来），"
                    f"已转到报价页；报完价点那里的「报价完成，回去出{what}」。")
            self._hint.setText(said)
            self.go("pricing", {"order_id": oid, "focus": "quote",
                                "return_to": "orders_export", "doc": form_key})
            return said
        said = (f"合同号「{no}」的价格齐了，已打开{what}表单：填好要填的项（下单信息选填），"
                "点「生成」出单据。")
        if status["quote_covers"]:
            said += f" 其中 {status['quote_covers']} 片的价格取自最新一版报价。"
        self._hint.setText(said)
        self.go("form", {"form": form_key, "order_id": oid})
        return said

    def export_ledger(self) -> str:
        """把当前台账导出为 Excel（订单头 + 筛出的任务单及明细，不含价格）。返回中文结果。"""
        from bll.exports import export_ledger
        from bll.store import db

        ids = [int(r["id"]) for r in self._rows if r.get("id") is not None]
        customer = self.current_customer()
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{exc}"
            self._hint.setText(said)
            return said
        try:
            path = export_ledger(conn, task_sheet_ids=ids, customer=customer)
        except ValueError as exc:
            said = str(exc)
            self._hint.setText(said)
            return said
        except OSError as exc:
            said = f"导出文件写不出去：{exc}"
            self._hint.setText(said)
            return said
        finally:
            conn.close()
        self._last_export = Path(path)
        who = f"「{customer}」的" if customer else "全部客户的"
        said = f"已导出{who}订单台账：{path}"
        self._hint.setText(said)
        # 原先这里给「打开所在文件夹」（explorer /select 定位本机导出目录）——2026-09-15 删，
        # 导出产物已登记进 files 并上云，到交付页 / 文件页签打开即可
        self._bar.show_hint(f"台账已导出为 {Path(path).name}，已登记并上云。")
        return said

    # ================================================================ 文件

    def _file_at(self, index: int) -> dict | None:
        return self._files[index] if 0 <= index < len(self._files) else None

    def _selected_file(self) -> dict | None:
        row = self._files_table.currentRow()
        f = self._file_at(row)
        if f is None:
            self._hint.setText("先在「文件」里选中一份文件。")
        return f

    def _selected_files(self) -> list[dict]:
        rows = sorted({i.row() for i in self._files_table.selectedIndexes()})
        return [f for f in (self._file_at(r) for r in rows) if f is not None]

    def _preview_file(self, row: dict | None) -> str:
        """PDF / 图片在本窗口预览；Excel 去编辑页；Word 看文字；CAD 交给 CAD 通道；
        其余用系统程序开。返回中文结果。

        取件一律交给 `best_path`（→ `blobs.materialize`），本页不再自己判「本机有没有、
        该走哪条云端」。2026-09-12 去掉的那三段分支有个一直没人发现的顺序错误：
        URL 行只要本机没实体就去若依那个公共读桶重拉一遍，**哪怕它早就补传进了
        ERPF 私有桶**（`oss_key` 那一支写在 `elif` 里，永远轮不到 URL 行）。
        """
        if row is None:
            return ""
        from bll.files_open import best_path, open_file, open_in_cad

        path, note = best_path(row)
        if not path:
            self._hint.setText(note or "文件已经不在了。")
            return note
        kind = str(row.get("preview_kind") or "other")
        name = Path(path).name
        if kind == "pdf":
            from ui.widgets.pdf_viewer import PdfPreviewDialog, available

            ok, why = available()
            if ok:
                dlg = PdfPreviewDialog(path, self)
                said = f"已预览 {name}" if dlg.ok else dlg.why_not
                if self._exec_dialogs:
                    dlg.exec()
            else:
                _ok, said = open_file(path)
                said = f"{why} {said}"
        elif kind == "image":
            from ui.widgets.image_viewer import show_image_dialog

            _ok, said = show_image_dialog(self, path, exec_=self._exec_dialogs)
        elif kind == "excel":
            # 用户第 7 条：Excel 要能编辑 + AI 辅助——编辑页已有这两样
            self.go("excel", {"path": path, "file_id": row.get("id")})
            said = (f"已在 Excel 编辑页打开 {name}，可以直接改格子，或点「问 AI 改这份表」；"
                    "要用电脑上的 Excel / WPS 开，点那一页的「用电脑程序打开」。")
        elif kind == "docx":
            said = self._preview_docx(path)
        elif kind == "cad":
            _ok, said = open_in_cad(path)
        else:
            _ok, said = open_file(path)
        said = f"{note} {said}".strip() if note else said
        self._hint.setText(said)
        return said

    def _preview_docx(self, path: str) -> str:
        from bll.parsers.docx_io import docx_full_text

        try:
            text = docx_full_text(path)
        except Exception:  # noqa: BLE001 - 读不了如实说
            text = ""
        name = Path(path).name
        if not text.strip():
            from bll.files_open import open_file

            _ok, said = open_file(path)
            return f"{name} 里没读出文字（可能整页是图片），已改用系统程序打开。{said}"
        self._show_text_dialog(f"预览：{name}", text, path)
        return f"已预览 {name} 的文字内容（表格与排版请用「打开文件」看原件）。"

    def _show_text_dialog(self, title: str, text: str, path: str = "") -> None:
        from PySide6.QtWidgets import QDialog, QPlainTextEdit

        dlg = QDialog(self)
        dlg.setWindowTitle(title)
        dlg.resize(820, 640)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(8, 8, 8, 8)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(text)
        lay.addWidget(view, stretch=1)
        row = QHBoxLayout()
        row.addStretch()
        if path:
            external = QPushButton("用系统程序打开")
            set_btn_role(external, "ghost")

            def _open() -> None:
                from bll.files_open import open_file

                open_file(path)

            external.clicked.connect(_open)
            row.addWidget(external)
        close = QPushButton("关闭")
        set_btn_role(close, "ghost")
        close.clicked.connect(dlg.accept)
        row.addWidget(close)
        lay.addLayout(row)
        wire_button_cursors(dlg)
        if self._exec_dialogs:
            dlg.exec()

    def _open_file_row(self, row: dict | None) -> None:
        if row is None:
            return
        from bll.files_open import best_path, open_file

        path, note = best_path(row)
        if not path:
            self._hint.setText(note or "文件已经不在了。")
            return
        _ok, said = open_file(path)
        # 记下来：下次刷新 / 点「同步到云端」时检查本地有没有改过，改了就回传（用户第 3 条）
        if row.get("id") is not None:
            self._opened_file_ids[int(row["id"])] = path
        self._hint.setText(f"{note} {said}".strip() if note else said)

    def bind_selected_files_to_order(self) -> str:
        rows = self._selected_files()
        if not rows:
            said = "先在「文件」里选中要归属的文件。"
            self._hint.setText(said)
            return said
        target, ok = self._pick_target_order()
        if not ok:
            return ""
        return self.bind_files_to(target, [int(r["id"]) for r in rows])

    def bind_files_to(self, order_id: int | None, file_ids: list[int]) -> str:
        """把若干文件归到某单号（None = 取消归属）。返回中文结果。"""
        from bll.store import db
        from bll.store.order_ops import bind_files

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，文件没归到单上：{exc}"
            self._hint.setText(said)
            return said
        try:
            said = bind_files(conn, order_id, file_ids)
        except ValueError as exc:
            said = str(exc)
        finally:
            conn.close()
        self.refresh()
        self._hint.setText(said)
        return said

    def delete_selected_files(self) -> str:
        rows = self._selected_files()
        if not rows:
            said = "先在「文件」里选中要删除的文件。"
            self._hint.setText(said)
            return said
        return self._delete_files([int(r["id"]) for r in rows])

    def _delete_files(self, ids: list[int]) -> str:
        if not ids:
            return "没有选中要删除的文件。"
        names = [f["file_name"] for f in self._files if f.get("id") in ids][:5]
        more = f" 等 {len(ids)} 份" if len(ids) > 5 else ""
        if not self._confirm("删除文件",
                             f"要删除 {'、'.join(names)}{more} 吗？会删掉档案记录、由它们解析出的"
                             "任务单 / 料单 / 合同，以及数据盘上的归档副本；客户目录里的原件不动。",
                             "删除"):
            return ""
        from bll.store import db
        from bll.store.deletes import delete_files

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，文件没删成：{exc}"
            self._hint.setText(said)
            return said
        try:
            said = delete_files(conn, ids)
        finally:
            conn.close()
        self.refresh()
        self.notify_stage_changed()
        self._hint.setText(said)
        return said

    # ================================================================ 沟通记录

    def _import_chat(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        if not self.current_customer():
            self._hint.setText("在检索栏「客户」里填客户全名（或填一个完整合同号）锁定客户后，再导聊天记录。")
            return
        path, _flt = QFileDialog.getOpenFileName(
            self, "选择聊天记录文件", self._last_import_dir, _CHAT_FILTER)
        if not path:
            self._hint.setText("没有选择文件。")
            return
        self._last_import_dir = str(Path(path).parent)
        self.import_chat_path(path)

    def import_chat_path(self, path: str) -> str:
        """把一份聊天导出文件归到当前客户（和当前单号）名下。返回中文结果（也写进底栏）。"""
        from bll.store import db
        from bll.store.chat_records import import_chat_file

        customer = self.current_customer()
        if not customer:
            said = "在检索栏「客户」里填客户全名（或填一个完整合同号）锁定客户后，再导聊天记录。"
            self._hint.setText(said)
            return said
        cust = self._overview.get("customer") or {}
        customer_id = cust.get("id") if cust.get("found") else None
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{exc}"
            self._hint.setText(said)
            return said
        try:
            res = import_chat_file(conn, path, customer=customer, customer_id=customer_id,
                                   order_id=self.current_order_id())
        finally:
            conn.close()
        self.refresh()
        # （沟通记录页签已下线，导入后不再切页签；记录仍入库、仍可由 AI 查询）
        self._hint.setText(res.message)
        return res.message

    def _selected_chat_ids(self) -> list[int]:
        rows = sorted({i.row() for i in self._chat_table.selectedIndexes()})
        return [int(self._chat_rows[r]["id"]) for r in rows
                if 0 <= r < len(self._chat_rows) and self._chat_rows[r].get("id") is not None]

    def bind_selected_chat_to_order(self) -> str:
        ids = self._selected_chat_ids()
        if not ids:
            said = "先在「沟通记录」里选中要归属的记录。"
            self._hint.setText(said)
            return said
        target, ok = self._pick_target_order()
        if not ok:
            return ""
        return self.bind_chat_to(target, ids)

    def bind_chat_to(self, order_id: int | None, ids: list[int]) -> str:
        """把若干沟通记录归到某单号（None = 取消归属）。返回中文结果。"""
        from bll.store import db
        from bll.store.order_ops import bind_chat_messages

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，沟通记录没归到单上：{exc}"
            self._hint.setText(said)
            return said
        try:
            said = bind_chat_messages(conn, order_id, ids)
        except ValueError as exc:
            said = str(exc)
        finally:
            conn.close()
        self.refresh()
        self._hint.setText(said)
        return said

    def delete_selected_chat(self) -> str:
        ids = self._selected_chat_ids()
        if not ids:
            said = "先在「沟通记录」里选中要删除的记录。"
            self._hint.setText(said)
            return said
        return self._delete_chat(ids)

    def _delete_chat(self, ids: list[int]) -> str:
        if not ids:
            return "没有选中要删除的沟通记录。"
        if not self._confirm("删除沟通记录", f"要删除选中的 {len(ids)} 条沟通记录吗？附件文件不动。", "删除"):
            return ""
        from bll.store import db
        from bll.store.deletes import delete_chat_messages

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，沟通记录没删成：{exc}"
            self._hint.setText(said)
            return said
        try:
            said = delete_chat_messages(conn, ids)
        finally:
            conn.close()
        self.refresh()
        self._hint.setText(said)
        return said

    def _open_chat_attachment(self, index: int) -> None:
        if not (0 <= index < len(self._chat_rows)):
            return
        attach = str(self._chat_rows[index].get("attachment_path") or "")
        if not attach:
            self._hint.setText("这条记录没有附件。")
            return
        # attachment_path 有两种形态，都不是 files 表里的一行（加列做不到：erpf_app 没有 ALTER）：
        # ① CRM 跟进镜像来的若依公共桶 URL——原先拿它当本机路径 Path.exists()，必然报
        #   「文件已经不在了：https:\…」；现在交给浏览器打开。
        # ② 手工 / 导入记录留下的一条本机路径——只在当初那台机器上有。2026-09-15 起本系统
        #   不再从本机盘读文件，如实说并指去正路（作为文件导入这一单，任何机器都打得开）。
        if attach.lower().startswith(("http://", "https://")):
            import os

            try:
                os.startfile(attach)        # noqa: S606 - 交给默认浏览器
                said = "这条附件在云端，已交给浏览器打开。"
            except OSError as exc:
                said = f"打不开这个网址：{exc}"
        else:
            said = ("这条附件记的是一条本机路径，只在当初导入它的那台机器上有；本系统不再从本机盘"
                    "读文件。把它作为文件导入这一单（「导入资料」），就能在任何机器上打开。")
        self._hint.setText(said)

    def _chat_menu_extra(self, menu, rows: list[dict]) -> None:
        """右键：有附件的那条给「打开附件」。"""
        if len(rows) != 1:
            return
        attach = str(rows[0].get("attachment_path") or "")
        if not attach:
            return
        menu.addSeparator()
        index = self._chat_rows.index(rows[0]) if rows[0] in self._chat_rows else -1
        menu.addAction("打开附件", lambda: self._open_chat_attachment(index))

    # ================================================================ 任务单（双击 / 右键 / 删除）

    def _open_row_at_page(self, item) -> None:
        """双击 → 打开所属文件并定位到这张任务单（page_no 就是为这个存的）。"""
        i = item.row()
        if not (0 <= i < len(self._rows)):
            return
        row = self._rows[i]
        from bll.files_open import local_path_for, open_at_page
        from bll.store import db, links

        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            ref = links.resolve_file(conn, "task_sheet", row)
        finally:
            conn.close()
        if not ref.ok:
            self._hint.setText(ref.why_not or "这张任务单没有关联到文件。")
            return
        # 按 file_id 取件，**别拿 src/archive 两列自己拼一个裸 dict**：
        # 那样的行没有 id，`best_path` 回不了库，云端那份就永远看不见（2026-09-12）。
        path, note = local_path_for(ref.file_id)
        if not path:
            self._hint.setText(note or "文件已经不在了。")
            return
        page_no = row.get("page_no")
        _ok, said = open_at_page(path, int(page_no) if page_no else None)
        self._hint.setText((note + said) if note else said)

    def _hint_later(self, said: str) -> None:
        self._hint.setText(said)

    def delete_selected_sheets(self) -> str:
        rows = sorted({i.row() for i in self._table.selectedIndexes()})
        picked = [self._rows[r] for r in rows if 0 <= r < len(self._rows)]
        if not picked:
            said = "先在台账里选中要删除的任务单。"
            self._hint.setText(said)
            return said
        return self._delete_rows(picked, confirm=True)

    def _delete_rows(self, rows: list[dict], *, confirm: bool = False) -> str:
        """从库里删任务单（连同明细）。**不动磁盘上的原始文件**。右键菜单自带确认，
        按钮入口 confirm=True 才弹。"""
        from bll.store import db
        from bll.store.deletes import delete_task_sheets

        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        if not ids:
            return "选中的行没有带出主键，删不了。"
        if confirm and not self._confirm(
                "删除任务单", f"要从库里删除选中的 {len(ids)} 张任务单（连同明细）吗？磁盘上的原始文件不动。",
                "删除"):
            return ""
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，任务单没删成：{exc}"
            self._hint.setText(said)
            return said
        try:
            said = delete_task_sheets(conn, ids)
        finally:
            conn.close()
        self.refresh()
        self.notify_stage_changed()
        self._hint.setText(said)
        return said

    def _move_rows(self, rows: list[dict]) -> str:
        """把选中的任务单归到某个订单。"""
        from PySide6.QtWidgets import QInputDialog

        from bll.store import db, links

        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        if not ids:
            return "选中的行没有带出主键，移不了。"
        try:
            conn = db.connect()
        except OSError as exc:
            # 先接再弹框：原先在「移动到哪个订单」弹出来之前就抛，右键「移动」没反应（2026-09-15）
            said = f"打不开数据库，没法移动：{exc}"
            self._hint.setText(said)
            return said
        try:
            orders = links.orders_for_picker(conn)
            if not orders:
                return ("库里还没有订单，没法归属。先点「新建合同号」建一个，"
                        "再回来移动。")
            labels = ["（取消归属）"] + [
                f"{o['customer'] or '未提供客户'} · {o['contract_no'] or '无合同号'}"
                f" · {o['project_name'] or '未提供项目'}" for o in orders]
            choice, ok = QInputDialog.getItem(
                self, "移动到哪个订单", f"把选中的 {len(ids)} 张任务单归到：",
                labels, 0, False)
            if not ok:
                return ""
            i = labels.index(choice)
            order_id = None if i == 0 else int(orders[i - 1]["id"])
            said = links.move_task_sheets(conn, ids, order_id)
        finally:
            conn.close()
        self.refresh()
        self.notify_stage_changed()
        return said

    # ================================================================ 定位（AI 跳转与阶段条都走这里）

    def apply_params(self, params: dict) -> str:
        """按参数定位：锁定某一单（`order_id`）、填客户 / 单号进检索栏、切页签、按关键词定位到某一行。
        返回中文人话。"""
        params = params or {}
        said: list[str] = []

        def _clear_locating_filters(keep_customer: str = "", keep_order_no: str = "") -> None:
            """检索栏只留这一趟点名的那一格，其余的定位条件清掉（2026-09-24 对抗式复核 #21）。

            原先只写给到的那一格、别的格原样留着：先从 Ctrl+K 点了客户「米兰之窗」，再点合同号
            「JX-B-002」（另一家的单），客户框里的米兰之窗还在，订单表只剩米兰之窗那一单、
            要找的那一单被筛没了——而这边回的话是「已锁定合同号 JX-B-002」。
            点名了合同号就不再按客户筛，点名了客户就不再按合同号筛；任务单号、项目名、业务员、
            日期、等级这些是上一回留下的，一样会把要看的那一行筛掉。
            """
            self._f_customer.setText(keep_customer)
            self._f_order_no.setText(keep_order_no)
            for w in (self._f_task_no, self._f_project, self._f_salesman,
                      self._f_date_from, self._f_date_to):
                w.clear()
            self._f_grade.blockSignals(True)
            self._f_grade.setCurrentIndex(0)
            self._f_grade.blockSignals(False)

        # ---- 按主键锁定一单（首页「导出合同」按 id 交接，2026-09-24 对抗式复核 #2 / #7）----
        # 合同号会重（老库没有唯一索引）、会带空白、会在别的机器上刚换过号，也可能压根是空的；
        # 按号反查就会认错单或查不到、当场弹建号框。id 就是这一单本身。
        # 锁定只记 id、**不往合同号框里写字**（同 `_export_row_doc`）；这一单被检索栏筛掉了
        # 才清掉定位条件再列一遍（`current_order_id` 只认列出来的行），清了要说。
        order_missing = False
        raw_id = params.get("order_id")
        order_id: int | None = None
        if raw_id is not None and not isinstance(raw_id, bool):
            try:
                order_id = int(raw_id)
            except (TypeError, ValueError):
                order_id = None
        if raw_id is not None and order_id is None:
            order_missing = True
            said.append(f"没认出要锁定的是哪一单（编号「{raw_id}」不是一个订单编号）")
        elif order_id is not None:
            self._picked_order_id = order_id
            self.refresh()
            if not self._db_why and self.current_order_id() != order_id:
                boxes = (self._f_customer, self._f_order_no, self._f_task_no, self._f_project,
                         self._f_salesman, self._f_date_from, self._f_date_to)
                before = ([w.text() for w in boxes], self._f_grade.currentIndex())
                _clear_locating_filters()
                self._picked_order_id = order_id
                self.refresh()
                if not self._db_why and self.current_order_id() == order_id:
                    said.append("检索栏里原先的条件把这一单筛掉了，已清掉")
                elif not self._db_why:
                    # 清了也找不到 = 库里本来就没有这一单：人原先的检索条件原样放回去，
                    # 不为一个不存在的单把他的视野换掉
                    for w, text in zip(boxes, before[0]):
                        w.setText(text)
                    self._f_grade.blockSignals(True)
                    self._f_grade.setCurrentIndex(before[1])
                    self._f_grade.blockSignals(False)
                    self._picked_order_id = None
                    self.refresh()
            if self._db_why:
                order_missing = True
                said.append(f"没能定位这一单：打不开数据库——{self._db_why}")
            elif self.current_order_id() != order_id:
                # 删掉了（或别的机器上刚删）：别让一个不存在的 id 挂着，更别让导出落到别的单上
                self._picked_order_id = None
                order_missing = True
                said.append(f"库里已经找不到这一单了（订单编号 {order_id}），可能刚被删掉")
            else:
                no = self.current_order_no()
                said.append(f"已锁定合同号「{no}」" if no
                            else f"已锁定这一单（订单编号 {order_id}，还没有合同号）")

        customer = str(params.get("customer") or "").strip()
        order_no = str(params.get("order_no") or "").strip()
        if order_id is None and not order_missing and (customer or order_no):
            _clear_locating_filters(customer, order_no)
            if order_no:
                # 明说了哪一单就是哪一单：之前人手点中的那一行不许再压过它（2026-09-24 查出：
                # `current_order_id` 优先认点中的行，于是「先点了 B、再从首页 / 报价页回程点名 A
                # 出合同」出的是 B）
                self._picked_order_id = None
            self.refresh()
            if self._db_why:
                # 这句回给 AI 转述：库没打开就不能说「库里没有叫 X 的客户」（2026-09-15）
                said.append(f"没能检索：打不开数据库——{self._db_why}")
            if customer and not self._db_why:
                hit = self.current_customer()
                said.append(f"已锁定客户「{hit}」" if hit
                            else f"库里没有叫「{customer}」的客户，按包含匹配检索")
            if order_no and not self._db_why:
                said.append(f"已锁定合同号「{order_no}」" if self.current_order_id() is not None
                            else f"库里没有合同号「{order_no}」，按包含匹配检索")

        focus = str(params.get("focus") or "").strip()
        tab_index = {"orders": 0, "files": 1, "drawings": 1,
                     "overview": 2, "summary": 2, "log": 3, "changes": 3}.get(focus)
        if tab_index is not None:
            self._tabs.setCurrentIndex(tab_index)
            said.append(f"已切到「{self._tabs.tabText(tab_index)}」页签")
        elif focus in ("chat", "messages"):
            # 2026-09-07 用户第 6 条：沟通记录页签已下线（数据与查询都在，只是不在接单页显示）
            said.append("沟通记录页签已下线；沟通记录仍可通过 AI 查询")
        elif focus == "import":
            self._tabs.setCurrentIndex(0)
            self._import_btn.setFocus()
            said.append("点「导入资料」选择要导入的文件")
        elif focus == "export":
            # 报价页「报价完成，回去出单」跳回来：接着出**当初点的那一种**（2026-09-05 第 2 条；
            # 2026-09-14 起订单与合同是两个按钮，`doc` 带着当初点的是哪一个）
            what = "合同" if str(params.get("doc") or "") == "contract" else "订单"
            if order_missing:
                # 点名的那一单锁不上：此刻的「当前单」是别的（或没有），照出就出错单、或弹一个
                # 不相干的建号框（2026-09-24 对抗式复核 #2）
                said.append(f"{what}没有导出")
            else:
                said.append(self._export_doc("contract" if what == "合同" else "order"))
        elif focus == "customer":
            said.append(self.customer_profile_dialog())

        keyword = str(params.get("keyword") or "").strip()
        n = self._table.rowCount()
        n_orders = self._orders_table.rowCount()
        if keyword:
            self._tabs.setCurrentIndex(0)
            hits = []
            for r in range(n):
                row_text = " ".join(
                    (self._table.item(r, c).text() if self._table.item(r, c) else "")
                    for c in range(self._table.columnCount()))
                if keyword in row_text:
                    hits.append(r)
            # 订单主表也找（2026-09-07 订单为主）：任务单没命中而订单命中，就定位到订单
            order_hits = []
            for r in range(n_orders):
                row_text = " ".join(
                    (self._orders_table.item(r, c).text() if self._orders_table.item(r, c) else "")
                    for c in range(self._orders_table.columnCount()))
                if keyword in row_text:
                    order_hits.append(r)
            if not hits and order_hits:
                first = self._orders_table.item(order_hits[0], 0)
                no = first.text() if first else "未提供"
                # 命中即锁定为当前单（概况 / 更改记录 / 文件三页签随之跟随），不只是高亮（2026-09-07 审计）
                # 这里要**真收窄**（不是只选中）：话术说的是「已锁定订单 X」，
                # 模型会照着说「这一单的图纸和合同在文件页签里」——页签不跟着走就是假话。
                # 人手点一行只选中（2026-09-11 用户第 5 条），AI 定位是另一回事。
                self._filter_by_order_row(order_hits[0])
                if len(order_hits) == 1:
                    said.append(f"已锁定订单「{no}」")
                else:
                    said.append(f"含「{keyword}」的订单有 {len(order_hits)} 个，已锁定第一个「{no}」")
            elif not hits:
                said.append(f"订单台账里没找到含「{keyword}」的单据")
            else:
                self._table.selectRow(hits[0])
                self._table.scrollToItem(self._table.item(hits[0], 0))
                first = self._table.item(hits[0], 0)
                task_no = first.text() if first else "未提供"
                if len(hits) == 1:
                    said.append(f"已定位到「{task_no}」")
                else:
                    said.append(f"含「{keyword}」的有 {len(hits)} 张，已定位到第一张「{task_no}」")
        elif not said:
            if self._db_why:
                # 回给 AI 的话：表是空的只因为列不出来，不是「库里没有单据」（2026-09-15）
                said.append(f"列不出台账：打不开数据库——{self._db_why}")
            elif n or n_orders:
                said.append(f"订单台账共 {n} 张任务单、{n_orders} 个订单")
            else:
                said.append("订单台账还是空的，库里没有单据")

        return "已打开接单页，" + "，".join(said) + "。"

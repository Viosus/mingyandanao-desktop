"""资源页（原「接单页」）= 客户工作台：订单文件夹摆成卡片（或一行一条），双击进文件夹看这一单的文件。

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
  **`_export_doc` 那条（按库里这一单的明细与报价出单据，零模型）没删**，挪到订单右键
  「按库里这一单出订单 / 合同」——它是报价页「报价完成，回去出单」整条回程的起头。
- 2026-09-05（用户 4 条）：**去掉客户 / 单号选择器，概览卡片整个砍掉，筛选栏升级成全局检索**
  （三页签共用，bll/store/order_filter.LedgerFilter）；「导入资料」与「从客户文件夹导入」
  合成一个按钮两个选项。
- 2026-09-24（明言大脑电脑版改版，用户原话：文件夹要摆成「大的圆角卡片，一行最多五六个（右半边
  开着明言AI 时两三个）」，每张卡片上最要紧的是项目名称（最大、加粗）、客户、合同号；像 Windows
  资源管理器那样能在「大图标」与「详细信息」之间切换；点进文件夹，文件也是卡片——加粗的文件名、
  文件类型、最后修改日期）：四个页签退休，换成**列表 / 文件夹两层**。
  列表层 = 订单文件夹（卡片网格 `ui/widgets/card_grid.py`，或原来那张订单表）；
  文件夹层 = 面包屑「资源 > 项目名」+ 三个页签（文件 / 订单概况 / 更改记录）。
  没锁定哪一单时原来那三个页签看的「当前范围」收进「更多」菜单（`enter_scope_view`）；
  2026-09-25 起「订单文件夹」标题旁也摆了一枚「所有文件」图标键（`_scope_btn`），点一下直达同一个视图。
  「未归属的文件」伪文件夹**不做**（计划「不做」清单：当前范围的全部文件已经覆盖它）。

口径
----
- **一单只有一个号：订单号**（2026-10-23 用户「把现有结构里的合同号和任务单号都弃用，只用订单号，也就是 JX 开头的
  erp系统里的唯一号」）。检索栏只有「订单号」一格（「任务单号」那一格删了）、订单表与卡片只摆订单号（合同号、
  单据号两列没了）；没有号的单写「未提供」，**不再补 LS 临时号**（列文件夹时那一条写库连同「补了几单」那句话删了）。
  号到了在「订单概况」页签或订单右键里「填订单号 / 改订单号」（`order_ops.set_order_no`，空着 = 清掉）；
  「填单据号」那一套删了。新建订单文件夹时订单号可以空着。
- **当前单 / 当前客户**不再靠选择器，从检索栏推：订单号框文本（折过）**精确**等于某一单的 order_no
  → 当前单；客户框文本精确命中标准名 / 简称 / 别名 / 单据里出现过的名字 → 当前客户，
  否则若有当前单 → 那一单的客户。半截文字只做包含匹配，不算选中（铁律 3：不猜）。
  没有当前单又需要一单（归属）时弹订单清单让人挑；新建一单建完就进它的文件夹（没有号的单填不进订单号框）。
- **单击只改选中的样子，双击才进**（2026-09-28 用户：「在资源里面单击选中任意一个文件夹以后都会
  卡顿……只要不双击点进去，单击一个文件夹后台不应该有任何的计算和操作……正如你单击 windows 资源
  管理器里的任意一个文件夹一样」）。原先单击 = 这一单成为当前单（连一次库、查七条，开着别的
  文件夹时还整页重列、回传打开过的文件），键盘停下 120ms 也要挑一次单。现在单击、Ctrl / Shift+点、
  方向键、「···」、右键都**只动选中**：不连库、不写字、不改当前单、不写检索栏、不起计时器、
  不发 `FolderFeed.changed`（`tests/test_single_click_is_inert_offscreen.py` 钉着）；点空白处清掉选中。
  双击 / 回车 / 菜单「打开」「看这一单的文件」/ 拖文件到卡片上 = 进它的文件夹（`enter_folder`）。
  **进文件夹不往检索栏里写字**：文件夹就是这一单，不靠筛选。
- **当前单 = 你点进去的那个文件夹**；在列表层时，只有检索栏「订单号」里填了完整订单号的
  那一单算（`current_order_id`）。退回列表就不再有「点进去的那一单」，只把刚出来的那张卡片画成选中
  （同资源管理器「向上」）。别的页（整理 / 核对 / 交付）要的「这一单」都经壳层 `order_context()` 问它。
  程序点名一单（`apply_params` 的 `order_id`、AI 按关键词命中一单）= 进那个文件夹——看得见的跳转，
  不再悄悄「锁定」一单。
- **右键菜单作用在鼠标下那一张上**（`menu.anchor_row`），不进文件夹、不改当前单：填 / 改订单号、
  按库里这一单出订单 / 合同、客户资料都按那一行的 id 做（`rename_order` / `_export_doc(form_key, oid)`）。
- **文件夹列的是这一单的全部文件**（五路并集，`customer_overview._FILE_REFS`），不叠检索栏里的
  日期 / 业务员这些条件：检索栏决定列表里摆哪几个文件夹，进了文件夹就该看全——按下单日期
  筛出这一单、点进去却少了登记日期不在范围里的图纸，看着就是「文件丢了」。
- **当前单只有这一页一个主人**：首页那一网格用的是这里的模型（`activity/orders_feed.py`），
  两边列的是同一份；选中各管各的（2026-09-28 起选中只是样子）。
- 卡片与表格**同一份数、同一个顺序**：格子取 `bll/widgets/card_text` 的 `order_values` /
  `file_values`，顺序取 `sort_orders`，两边不会各写一份判据；文件两种视图的选中互相跟着走。
- 「大图标 / 详细信息」两个开关（2026-09-28）：列表头那一对管订单文件夹（`cards.folder_view`），
  文件夹那一行那一对管文件夹里的文件（`cards.file_view`）；老的 `cards.view` 不再读，首页也不再跟着变。
- 退出文件夹三条路：点面包屑上的「资源」、在不是输入框的地方按退格、Alt+上。
- 「导出订单/合同」出的都是当前单的**正式单据**（含单价、未盖章，doc_kind='export'）；
  没有当前单时退回导整张台账（doc_kind='ledger'）。交付页的四条出口不动。
- 导入走 bll/sources/importer.import_file 同一条路：当前客户 / 当前单号随文件带过去
  （files.customer / order_id），图纸这类只登记档案的文件才能在该客户、该单号下找到。
  文件拖到某张卡片上 = 进那个文件夹并导进那一单。
- 「导入资料」「更多」「排序」都是手工 QMenu（不用 setMenu：Qt 会画三角箭头，违反铁律 5；
  写法照 ui/widgets/sidebar.py 的右键菜单）。
- 价格字段本页不显示；订单文书含价，导出前查看价权限（口径同带价料单）。
- AI 带的 {"focus": "import"} 落到本页：**不弹文件框**，只把焦点放到按钮并说清。
- 文件夹 / 范围视图的数据出自 bll/store/customer_overview.build_overview 一次取齐；
  首页那一网格只要文件夹那一层（`refresh_folders`），不取文件与沟通记录。
- **建着不挂的两张表（任务单明细、沟通记录）删了**（2026-10-04 卡顿与瘦身 D2，用户「全部按建议删」）：
  它们从 2026-09-08 / 09-07 起就不在任何布局里，连同右键移动 / 删除、双击定位到 PDF 那一页、
  「导入聊天记录」都没有人够得着；任务单与沟通记录的归属今天走 AI 的「归到哪一单」（assign_to_order）。
  按关键词定位（`apply_params`）原先把全部任务单整行取回、摆进那张看不见的表再找字，现在是
  `order_filter.locate_task_sheet` 一条 COUNT + 一条 LIMIT 1（`_locate_task_sheet`）。回的那句 2026-10-23 起是
  「含「X」的生产任务单有 N 张（，按第一张定位）」，再接进了哪一单的文件夹（那一句点名订单号）——任务单号不再当名字摆出来。台账那句「共 N 张任务单」按筛选条件 COUNT 出来
  （`_sheets_listed`）。
- **首页回来不重列，除非过期或库里的东西变了**（同一轮）：`refresh_folders_if_stale` 只在
  从没列过、`_folders_dirty`（连不上库、某页报「阶段变了」——导入、删单、换号都走它）、
  或上一次列出来已经超过 `ui.yaml` 的 `home.stale_after_s` 秒时才重列；首页那颗「刷新」键仍是强制的。
- **进文件夹只列文件夹那一层**（2026-10-04 卡顿与瘦身，用户报「双击以后卡」）：共库一次往返
  40～60 毫秒，而首页双击一张卡片原先整页列两遍再算收件箱（三次连库、七十来条往返）。现在：
  `on_enter` 只在 `apply_params` 一定自己重列时不先刷（点名订单编号 / 客户 / 订单号 / 范围视图；
  **按关键词定位照旧先刷**，「列不出不等于没有」）；`_ensure_visible` 只问那一单列不列得出，
  不再整页重列三遍；列表那一层刚列好、检索栏没改过时，`enter_folder` 只取这一单那一行 + 文件 +
  概况 + 更改记录，订单列表留着上一回的，回列表时照旧整页重列。
  整页刷新里重复的几条也收掉了（客户名册 UNION 跑两遍、同一份条件把 orders 表查两三遍、
  看不见的沟通记录两条、同一个 WHERE 数两遍任务单）。
- **进文件夹与首页列文件夹挪到后台**（2026-10-04 卡顿与瘦身 W13）：列表那一层是新的时，双击只换层、清页签、
  转圈、灰掉文件那一排键，这一单的行 / 文件 / 概况 / 更改记录与收件箱当场零模型核对在**一趟**
  `upload_tasks.run_task(transfer=False)` 里读（自己一条连接，`_open_folder_async`）；读回来只摆还算数的
  （后来又进了别的文件夹、已经出来了、整页刷新摆过了都不摆，代号 `_folder_open_gen` / `_folder_data_gen`）。
  「已打开…，N 份文件」只在文件摆上之后才说（写进提示条），读着的时候 `enter_folder` 回「正在打开…」。
  首页进门列文件夹（`refresh_folders`）同一个做法：窗口先画出来，`feed_state()["listing"]` 期间首页转圈，
  晚到的一份不摆（`_list_gen`）。列表那一层不是新的时照旧整页刷新（D9 没拍板，回列表、重进本页都不动）。
  用例（`upload_tasks.SYNC`）与自检 / 截图当场跑完，回的话与原来一字不差。
- **AI收件箱「不算缺」**（2026-10-04 用户「是否无关紧要用户也需要判断」，实现计划第 8 步，判法在
  `bll/inbox/policy.py`）：页签右键「不算缺…」弹小窗（`ui/widgets/inbox_excuse_dialog.py`），这一页备数据
  （`_inbox_excuse_context`：开关、客户、能摆的条件、没读到的文件、试跑、规则全文）、把人的选择写下去：
  只这一单 → `answers.waive`（写之前先过 `policy.waivable`，过不了只说原因、不写库）；以后都不算缺 →
  `_inbox_propose` 交一条待确认的收件规则（同一项同范围同处理的不再交；2026-10-15 起不再点名范围不同的待确认提议、
  不再写「老版机器上照旧算缺」——界面上不留提醒），勾了「这一单也先不算缺」的再标这一单；「这一单还是要问」/ 撤回两种格；「收件规则」键与
  「看规则」跳到知识库「AI 规矩」（`_inbox_open_rules`，同格式页「转换规则」那颗键 2026-10-04 之前的路；
  2026-10-05 起那颗键改开小窗、只列那一条转换的规则，这边照旧跳页）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QModelIndex, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QCompleter,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from bll import clock, errtext
from bll.widgets import card_text
from bll.widgets.card_text import CardItem
from bll.widgets.theme import T
from activity._base import PageActivity
from activity.contract_drafts import DraftBoard
from activity.feature_gates import PageFeatures
from activity.inbox_board import InboxBoard
from activity.orders_feed import FolderFeed
from activity.project_view import ProjectStrip, ProjectView
from activity.redraw_folder import RedrawFolder
from ui.styles.loader import refresh_style, set_btn_role, wire_button_cursors
from ui.widgets.note_line import NoteLine
from ui.widgets.arrow_marks import paint_chevron
from ui.widgets.date_field import DateField
from ui.widgets.busy_spinner import BusySpinner
from ui.widgets.card_grid import ROLE_ITEM, CardGridView, CardListModel, grid_config
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.details_table import DetailsTable
from ui.widgets.drag_feedback import PageDragFeedback
from ui.widgets.fold_bar import remember as _fold_remember
from ui.widgets.fold_bar import remembered as _fold_remembered
from ui.widgets.hint_bar import HintBar
from ui.widgets.inbox_panel import InboxPanel
from ui.widgets.line_icons import IconButton, token_color
from ui.widgets.min_rows import keep_rows
from ui.widgets.pill_button import PillButton
from ui.widgets.project_timeline import ProjectTimeline
from ui.widgets.table_menu import install_card_menu, install_row_menu
from ui.widgets.tips import bare_placeholder, data_tip, item_data_tip
from ui.widgets.wrap_row import WrapRow

_log = logging.getLogger(__name__)

#: 指针在项目卡片上停多久才展开时间线（毫秒，2026-12-13）——划过去的不展开
TIMELINE_HOVER_MS = 350

#: 订单主表（2026-09-07 用户：「订单界面没有罗列出所有的订单」——此前这页只画任务单，
#: 共库后 340 个从 ERP 镜像来的订单没有任务单，整页看着是空的；改成订单为主、任务单为详情）
#: 2026-09-25 去掉「任务单数」那一列（改版）：有没有任务单看「订单概况」页签
#: （范围那一句「其中 N 个已有任务单」、当前单那一行「任务单：N 张」），表格与卡片不再各带一个数。
#: 2026-10-23 只用订单号：原先 A 列合同号、B 列单据号两格换成「订单号」一格（= `card_text.order_values` 的七格）
#: 列名、排序与看法的说法、页签与区块的名字 2026-10-26 挪进 `bll/widgets/folder_text.py`（网页版资源页同一份），这里转引
from bll.widgets import folder_text  # noqa: E402
#: 文件那一格的悬停（云端：对象键 / 还没上云）只此一份在 bll（交付页导出历史与网页版资源页同一句，2026-11-05）
from bll.exports_flow import history_cloud  # noqa: E402
_ORDER_COLUMNS = folder_text.ORDER_COLUMNS
_LOG_COLUMNS = folder_text.LOG_COLUMNS
#: 「改单据类型」可选的类型码：只此一份在 bll（AI 的 file_set_kind 也用它，2026-10-14）
from bll.store import folder_actions  # noqa: E402
from bll.store.customer_overview import EDITABLE_DOC_KINDS as _EDITABLE_DOC_KINDS  # noqa: E402
#: 状态 / 来源的中文：2026-09-24 起只有 `bll/widgets/card_text` 一份，这里转引（卡片与表格说同一句话）
_STATUS_ZH = card_text.STATUS_ZH
_SOURCE_ZH = card_text.SOURCE_ZH
#: 文件表的列：改版加了最后一列「最后修改」（文件卡片页脚写的就是它）
_FILE_COLUMNS = folder_text.FILE_COLUMNS

#: 选文件窗的过滤只此一份（`folder_text.IMPORT_FILTER`，压缩包也列着，2026-11-24）
_IMPORT_FILTER = folder_text.IMPORT_FILTER

#: 「当前范围的全部文件、概况与更改记录」那个视图的 `_folder_key`（不属于哪一单）
_SCOPE = "scope"
#: 文件夹里五个页签的 key，顺序 = 页签顺序（inbox = AI 收件箱，2026-09-28；final = 已制合同，2026-10-19；
#: 这两个按一单看，「当前范围」视图里藏着）
_FOLDER_TABS = folder_text.FOLDER_TABS
#: 「文件」页签下面那张合同预览收没收，记在 ui.yaml `folds` 的这一格（2026-11-17）
_PREVIEW_FOLD_KEY = "orders.preview"
#: 文件那一块（卡片 / 详细信息）至少多高：预览再高也压不到它下面去（逻辑像素，随字号缩放；手感参数）
_FILES_MIN_PX = 88
#: 六个区块的名字（AI 与测试问「现在在哪」用；列表层叫「订单文件夹」，同列表头那行字）
_SECTION_TITLES = folder_text.SECTION_TITLES
#: 只按一单看的那几个页签（范围视图里藏起来、进文件夹时亮出来；外协、返利明细 2026-12-07 加）
_ORDER_ONLY_TABS = ("inbox", "final", "outsource", "rebate")
#: AI / 别的页带来的 focus 词 → 区块。旧的几个词（drawings / overview / changes）一个都不许丢（AI 契约）
_SECTION_ALIASES = {"orders": "orders", "files": "files", "drawings": "files", "folder": "files",
                    "overview": "summary", "summary": "summary", "log": "log", "changes": "log",
                    "inbox": "inbox", "审单详情": "inbox", "AI收件箱": "inbox", "收件箱": "inbox",
                    "final": "final", "已制合同": "final", "完单": "final",
                    "outsource": "outsource", "外协": "outsource",
                    "rebate": "rebate", "返利明细": "rebate", "返利": "rebate"}
#: 「已制合同」页签那张表的列（文件名 / 大小 / 登记时间 / 最后修改 = `card_text.file_values` 的第 0 / 3 / 5 / 6 格）
_FINAL_COLUMNS = folder_text.FINAL_COLUMNS
_FINAL_VALUE_INDEXES = folder_text.FINAL_VALUE_INDEXES
_FINAL_IMPORT_LABEL = folder_actions.FINAL_IMPORT_LABEL
#: 订单号那颗键（订单概况页签、订单右键）：这一单还没有号写「填订单号」，有号写「改订单号」（2026-10-23）
_FILL_NO_LABEL = folder_actions.FILL_NO_LABEL
_CHANGE_NO_LABEL = folder_actions.CHANGE_NO_LABEL
_FINAL_FILTER = "合同 (*.xls *.xlsx *.pdf *.docx *.png *.jpg *.jpeg);;所有文件 (*.*)"
#: 排序方式与说法（缺省按下单日期，同 card_text.DEFAULT_SORT）
_SORT_CHOICES = folder_text.SORT_CHOICES
#: 这一页按岗位开门关门的那几把钥匙（`bll/auth/features.py` 的目录，2026-11-02；判据在那里，这里只摆 / 藏）：
#: 资源页自己的十个子功能，外加「更多」菜单与几条右键项去的别页（报价 / 报价页「价目表」/ 整理 / 核对）
_FEATURE_KEYS = ("orders.new", "orders.import", "orders.export", "orders.edit", "orders.delete",
                 "orders.excel", "orders.deliver", "orders.inbox", "orders.preview", "orders.final", "orders.cloud",
                 "orders.outsource", "orders.rebate", "orders.redraw",
                 "pricing", "pricing.prices", "format", "check")
_VIEW_LABELS = folder_text.VIEW_LABELS
#: 读库读到一半出错（连上了、查询时断了）时给人看的原因；驱动的英文原文只进日志（铁律 6）。
#: 只说原因、不接下一步（铁律 12，2026-09-28）
_READ_FAILED = "读库时出了错"
#: 当前单那张卡片还没排好版（批量排版的后几批）时，隔多久再试着把它滚到眼前、最多试几次
_SCROLL_RETRY_MS = 25
_SCROLL_RETRIES = 40

#: 概况与更改记录还一回都没填过（与任何 `_panels_key` 都不相等）
_UNFILLED = object()

#: 进文件夹、首页列文件夹那两趟后台读的名字（`upload_tasks.run_task` 的 label：退出确认那句话用它，
#: 底栏不写——这两趟不报进度）
_FOLDER_LOAD_LABEL = "打开文件夹"
_LISTING_LABEL = "列订单文件夹"
#: `UploadTask` 开库失败而异常不是 `DbUnavailable`（SQLite 的 `OperationalError`……）时报的那半句原因
_NO_DB_PLAIN = "打不开数据库"
#: 开库时抛的不是 `DbUnavailable`（没有中文原因）时给人看的那半句（英文原文只进日志）
_OPEN_FAILED = "开库时出了错"
#: 单机 SQLite 上撞上别的线程正在建表（「database is locked」）时等多久再来一次（毫秒，见 `_start_listing`）
_LOCKED_RETRY_MS = 500
#: 本公司外协人员名单取过多久之内挑人时不再问账号服务（秒；手感参数——管理员刚建的外协账号一分钟内就挑得到）
_OUTSOURCERS_FRESH_S = 60.0


def _db_locked(exc: BaseException) -> bool:
    """SQLite 的「库被别的连接锁着」（一阵子的事，不是库打不开）。"""
    return "database is locked" in str(exc).lower()


@dataclass
class _FolderLayer:
    """文件夹那一层（订单列表）从库里读回来的东西，**纯数据、不含控件**（2026-10-04 W13）。

    首页列文件夹那一趟在后台线程上读出它、回到界面线程再摆（`_apply_layer_meta` + `_apply_listing`）；
    整页刷新在界面线程上读、当场摆（`_load_folder_layer`）。两条路读的是同一个函数（`_folder_layer_data`）。
    `bad_filter`：检索栏写错（日期格式……）时的人话，此时 `filters` 以下几格没读。"""

    src: dict
    grades: list
    #: 业务员下拉的选项（库里任务单上出现过的业务员，2026-10-12）
    salesmen: list = field(default_factory=list)
    index: Optional[dict] = None
    filters: Any = None
    bad_filter: str = ""
    stats_base: str = ""
    order_rows: list = field(default_factory=list)
    sheet_counts: dict = field(default_factory=dict)
    #: 项目那一排（2026-12-13，`bll/projects/store.strip_rows`）与挂进项目的批次文件夹编号
    projects: list = field(default_factory=list)
    project_members: frozenset = frozenset()


@dataclass
class _FolderLoad:
    """进一单的文件夹那一趟后台读回来的东西（2026-10-04 W13）：这一单那一行、文件、概况、更改记录、
    本会话打开过的文件回传了几份，外加收件箱当场零模型核对的结论。纯数据。

    `gone`：按现在的条件列不出这一单（别处删了、改了客户）；`failed`：读到一半出错时给人看的原因
    （原文进日志）。两样都不是时其余几格才算数。"""

    row: Optional[dict] = None
    overview: dict = field(default_factory=dict)
    synced: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    logs: list = field(default_factory=list)
    inbox: Any = None
    #: 收件箱当场核对之后订单状态改了（`status_sync.StatusChange`，2026-10-24）：`row["status"]` 已经换成新码，这一格给卡片重画用
    status_change: Any = None
    #: 「已制合同」页签里的那几份（`customer_overview.final_contract_rows`，2026-10-19）
    final: list = field(default_factory=list)
    #: 「外协」页签里的那几份与这一单上次给过的那几位（`outsource_tab.rows` / `last_people`，2026-12-07）
    outsource: list = field(default_factory=list)
    outsource_last: list = field(default_factory=list)
    gone: bool = False
    failed: str = ""


def _as_id(value):
    """订单 / 文件的 id：认得成整数就给整数，认不出（None、布尔、乱写的）给 None。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _docx_text_or_empty(path) -> str:
    """Word 预览要的全文；读不了给空串（预览那一步如实说、改用系统程序打开）。
    `fetch_then` 在工作线程上调它（2026-10-04 W05），所以只碰文件、不碰任何控件。
    2026-11-05 挪进 `bll/widgets/viewer_text.docx_text_or_empty`（网页版预览窗同一份），这里转调。"""
    from bll.widgets.viewer_text import docx_text_or_empty

    return docx_text_or_empty(path)


def _selector_key(order: dict) -> tuple:
    """`order_ops.orders_for_selector` 的 `ORDER BY order_date DESC, id DESC` 在 Python 里的写法
    （倒序用）：SQL 里 NULL 最小、空串次之，倒序时都排在有日期的后面。"""
    date = order.get("order_date")
    return (date is not None, str(date or ""), _as_id(order.get("id")) or 0)


class _CrumbSep(QWidget):
    """面包屑里「资源」与项目名之间那枚向右的折线。画出来的界面元素，不是文字（铁律 5）；
    颜色画的那一刻现取主题，换主题不用重建（同 arrow_marks）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(T.px(16), T.px(24))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            h = min(self.width(), self.height()) * 0.5
            w = h * 0.55
            box = QRectF((self.width() - w) / 2.0, (self.height() - h) / 2.0, w, h)
            paint_chevron(painter, box, "right", token_color("text.faint"), max(1.2, h * 0.14))
        finally:
            painter.end()


class _ElidedLabel(QLabel):
    """放不下就从右边收成省略号的标签，全文在悬停里。

    面包屑上的项目名可能很长；半屏（右边开着明言AI）时它不能把「导入资料」那几颗按钮
    挤窄（2026-09-07 半屏裁字那条）：想要的宽 = 全文的宽（放得下就紧跟着「···」），
    最少只要几个字宽——挤的时候先收它、不收按钮。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

    def sizeHint(self):  # noqa: N802
        base = super().sizeHint()
        base.setWidth(self.fontMetrics().horizontalAdvance(self._full) + T.px(4))
        return base

    def minimumSizeHint(self):  # noqa: N802
        base = super().minimumSizeHint()
        base.setWidth(min(T.px(40), self.sizeHint().width()))
        return base

    def set_full_text(self, text: str) -> None:
        self._full = str(text or "")
        data_tip(self, self._full)          # 截短那一格的全文：数据，不是说明
        self.updateGeometry()
        self._elide()

    def full_text(self) -> str:
        return self._full

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight,
                                              max(1, self.width()))
        if shown != self.text():
            super().setText(shown)


class _EnterTable(DetailsTable):
    """「详细信息」的订单表与文件表：回车 = 打开当前那一行（进文件夹 / 预览），同双击、同卡片上回车。

    文件头写着「双击 / 回车」，两张表原先只接了双击（P6 复核）。接的是按键本身而不是 `activated`：
    后者在双击时也会发（看平台的风格设定），接了它再加上双击那条就会一次打开两遍。
    写法同首页那张表（`home_activity._RowsTable`）。
    2026-10-12 起是 `DetailsTable`（列按内容量、关键列给得更宽、照资源管理器的样子）：填完表调 `fit_columns()`，
    切视图 / 换字号时它自己再量。
    """

    open_row = Signal(int)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentRow() >= 0:
            self.open_row.emit(self.currentRow())
            event.accept()
            return
        super().keyPressEvent(event)

    def set_drag_source(self, provider) -> None:
        """开往外拖（文件表，2026-10-07）：`provider(选中的行号列表) -> QMimeData | None`，同卡片网格那一份。"""
        self._drag_provider = provider
        # 只开拖、不设 DragOnly：那会顺手关掉 acceptDrops，拖文件到这张表上导入就落空了
        self.setDragEnabled(provider is not None)

    def startDrag(self, actions) -> None:  # noqa: N802 - Qt 命名
        provider = getattr(self, "_drag_provider", None)
        rows = sorted({i.row() for i in self.selectedIndexes()}) if provider is not None else []
        mime = provider(rows) if rows else None
        if mime is None:
            return
        from PySide6.QtGui import QDrag

        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction, Qt.DropAction.CopyAction)


class OrdersActivity(PageDragFeedback, PageActivity):
    page_key = "orders"
    page_title = "资源"          # 2026-09-24 改版：侧栏上叫「资源」（原「接单」），key 不变

    #: 测试时置 False：预览弹窗只建不 exec，「导入资料」「更多」「排序」的菜单只建不弹（模态会把离屏测试卡死）
    _exec_dialogs = True
    #: 测试时置 False：删除不弹确认框
    _confirm_dialogs = True
    #: 导入资料之后收件箱对那一单核出缺重要项 / 有冲突，程序拼成的待办提议（`bll/agent/proposals`，2026-11-08）：
    #: 壳层接去记成待办。只对这一页刚导过的那几单提（`_agent_watch`），后台扫全库的那一轮不提
    proposals_ready = Signal(list)
    #: 订单助手（2026-12-09，`bll/order_assist`）：打开着的那个文件夹此刻的样子变了（进了文件夹、审单详情重算了、
    #: 合同预览拼好了 / 在填、放进了已制合同）；出了文件夹发 -1。壳层的控制器照它重拼卡片
    folder_state_changed = Signal(int)
    #: 文件右键「发送到 ▸ 明言AI」交给谁（2026-12-07 第 9 条）：壳层注入 `MainWindow.give_files_to_ai`；
    #: 单独建页面的用例里没有壳层，那一项照样摆、点了说一句「这里打不开明言AI」
    ai_files_handler = None

    # ================================================================ 搭界面

    def _build(self) -> None:
        # 状态先立起来：下面建控件时接的信号可能立刻就要读它们
        cfg = grid_config()
        #: 卡片还是一行一条（人在切换键上点过的）：订单文件夹列表记在 ui.yaml 的 cards.folder_view，
        #: 文件夹里的文件记在 cards.file_view（2026-09-28 分成两格，老的 cards.view 不再读）
        self._folder_view = cfg["folder_view"]
        self._file_view = cfg["file_view"]
        #: 订单文件夹怎么排（cards.sort）
        self._sort_key = cfg["sort"]
        #: 在哪一层：None = 列表；int = 那一单的文件夹；"scope" = 当前范围的全部文件
        self._folder_key = None
        #: 文件列表上一次是按哪一层列的（连不上库时判断屏幕上那几份还算不算数）
        self._files_scope = None
        #: 文件的卡片与表格互相同步选中时置真（别让两边来回同步）
        self._syncing_files = False
        #: 攒着的一句话（筛选日期写错、开着的文件夹被筛掉了……），首页列文件夹时取走说出来
        self._pending_notice = ""
        #: 「新建订单」那一扇最近一次建成的那一单（`_new_order_dialog` 据此回「建成了没有」）
        self._created_oid = None
        self._sheet_counts: dict[int, int] = {}
        #: 订单文件夹真列出来过没有（2026-09-24 P6 复核）：没列过时换排序不许摆一个「0」的数目角标
        self._orders_listed = False
        #: 屏幕上的文件为什么不算数（列不出时清掉了、写了原因）；空串 = 是真列出来的
        self._files_why = ""
        #: 概况与更改记录上一回讲的是谁（`_panels_key` 的值）；换了对象又取不到时清掉、说列不出
        self._panels_subject = _UNFILLED
        #: 检索栏这一回写错了什么（日期格式……）；空串 = 没写错。进文件夹时一并说，别让人以为列表是新的
        self._filter_error = ""
        self._drop_target = None
        self._scroll_key = None
        self._scroll_tries = 0
        #: 进文件夹那一趟后台读（2026-10-04 W13，见 `_open_folder_async`）：每进一次 / 出来一次文件夹 +1，
        #: 读回来时不是这一次的不摆
        self._folder_open_gen = 0
        #: 文件夹的数据被别的路（整页刷新）摆过一次就 +1：后台那份晚到了、比屏幕上的旧，不摆
        self._folder_data_gen = 0
        #: 正在后台读的那一单（None = 没在读）；读着的时候文件那一排键灰着、转圈
        self._folder_loading = None
        #: 首页列文件夹那一趟（`refresh_folders`）：代号与「正在列」
        self._list_gen = 0
        self._list_loading = False
        #: 后台那一趟已经做成了的事（回传了文件），读回来的东西却作废了、而另一单的文件夹还在读：
        #: 那句话等它摆上时一起说（2026-10-04 W13 复核，见 `_say_late`）
        self._carried_said: list = []
        #: 订单文件夹的模型：资源页的网格与首页的网格**共用这一份**（当前单只有一个主人）；
        #: 选中是资源页自己的（2026-09-28 起选中只是样子，首页的网格另有一份）
        self._folder_model = CardListModel(self)
        self._folder_selection = QItemSelectionModel(self._folder_model, self)
        #: 首页那一网格的模型（2026-12-13）：就是上面那一份少了项目卡片（`card_text.without_projects`）——首页双击只认文件夹，
        #: 项目卡片与它悬停展开的时间线只在资源页。两份同时换（`_set_folder_cards` / `_replace_folder_card`）
        self._home_folder_model = CardListModel(self)
        #: 岗位能用这一页的哪几样（`activity/feature_gates.py`，2026-11-02）：建页算一次，换身份 `on_identity_changed`
        #: 再算；键、菜单项、页签照它摆 / 藏，硬调到只回那一句（`_apply_features`）
        self._feat = PageFeatures(*_FEATURE_KEYS)
        #: AI 收件箱（2026-09-28）：卡片状态片与「AI收件箱」页签的数据。**建窗口时不跑、不碰库**——
        #: 第一次 `scan` 在第一次列订单之后（`refresh` / `refresh_folders_if_stale`）
        self._inbox = InboxBoard(self)
        self._inbox.set_enabled(self._feat.ok("orders.inbox"))      # 这个岗位用不了收件箱：不起线程、不摆状态片
        #: 刚在这一页导过资料的那几单（2026-11-08 agent 层）：收件箱对它们核出结论那一下拼提议，拼过就拿掉
        self._agent_watch: set[int] = set()
        #: 整理功能在后台填单据（2026-10-21 合同草稿；2026-11-21 起就是合同预览的底子，`activity/contract_drafts`）：
        #: 打开文件夹 / 换预览版式 / 收件齐了 / 人点「填写」时排。建窗口时不跑、不碰库
        self._drafts = DraftBoard(self)
        self._drafts.changed.connect(self._on_draft_changed)
        #: 「自动制图」（2026-12-09，`activity/redraw_folder`）：文件夹里认出的手画图，卡片右上角冒键，点了画成 DXF 存进这个文件夹。
        #: 这家公司没配绘图标准、岗位用不了时什么都不做；建窗口时不跑、不碰库
        self._redraw = RedrawFolder(self, say=self._hint_later)
        self._redraw.changed.connect(self._on_redraw_changed)
        #: 订单 id → 上一次看到的这一单原件编号（变了 = 加了新文件 / 拿掉了一份：停下在填的那一件、照新的重填）
        self._fill_seen: dict = {}
        #: 已经替哪几件 (订单, 版式, 原件) 自动排过（没填成也不再自己排，免得一拼一排来回打转；人点「填写」不受限）
        self._fill_tried: set = set()
        #: 人点了「填写 / 重新填写」的那一件 (订单, 版式)：它没填成时预览上照实说原因（自动那一路没成不说，同 2026-10-15）
        self._fill_asked = None
        self._fill_checking = False           # 正在排那一件（`_fill_check`）：那一下来的 `changed` 不当场再拼
        #: 合同预览（2026-11-04，`bll/inbox/doc_preview` + `ui/widgets/doc_preview_view`）：「文件」页签文件下面那一张。
        #: 进文件夹、收件结论变了、换版式、人填了一格都在后台重拼（`_preview_build`）；建窗口时不拼、不碰库
        from bll.inbox import doc_preview as _dp

        self._preview_layout = _dp.DEFAULT_LAYOUT
        self._preview_gen = 0                 # 又进了别的文件夹 / 出了文件夹：晚到的那一份不摆
        self._preview_for = None              # 上一次拼的是 (哪一单, 哪种版式, 收件结论指纹, 文件)：一样就不重拼
        self._preview_running = False
        self._preview_again = False
        self._preview_edits: list = []        # 人填了、还没存进库的那几格（一趟一趟按先后存，不让两趟并着写）
        #: 外协单（2026-11-23，`bll/inbox/outsource_doc`）：人在确认窗里定了、还没存进库的那几份；最后拼回来的那一张
        #: （没拼成的那一张视图不留，「调整外协单」要它带着的那份能挑的行）；拼的是哪一单（换了文件夹外协单退回合同）；
        #: 换到外协单之前是哪一种版式（确认窗点了取消就回去）；这一张拼回来之后要不要弹确认窗、弹完要不要接着存
        #: （"" / "switch" 人刚换到外协单 / "adjust" 人点了「调整外协单」 / "save" 人点了「存进本单」 / "save_now" 确认完接着存）
        self._preview_answers: list = []
        self._preview_last = None
        self._preview_oid = None
        self._preview_back = _dp.DEFAULT_LAYOUT
        self._outsource_ask = ""
        #: 人在这一单里还没自己挑过版式（2026-11-23，`_preview_settle_layout`）：文件夹里有已存的单据就先摆最新存的那一份；
        #: 人挑过、或刚在预览上点过「存进本单」之后不再替他换。换了文件夹重新算
        self._preview_auto = True
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(250)  # 进文件夹那一下文件与收件结论前后脚到：攒一下只拼一次
        self._preview_timer.timeout.connect(self._preview_build)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        # ---- 顶栏：面包屑「资源 > 项目名」/ 导入资料 / 新建订单 / 更多 ----
        head = QHBoxLayout()
        head.setSpacing(6)
        self._crumb_root = QPushButton(self.page_title)
        self._crumb_root.setObjectName("crumbRoot")
        self._crumb_root.setFlat(True)
        self._crumb_root.clicked.connect(self._on_crumb_root)
        head.addWidget(self._crumb_root)
        self._crumb_sep = _CrumbSep()
        head.addWidget(self._crumb_sep)
        self._crumb_title = _ElidedLabel()
        self._crumb_title.setObjectName("crumbTitle")
        head.addWidget(self._crumb_title)
        # 只有图标的键：悬停与读屏名就是名字本身（铁律 12，2026-09-28）
        self._crumb_more = IconButton("more", "这一单的操作")
        self._crumb_more.clicked.connect(self._show_crumb_menu)
        head.addWidget(self._crumb_more)
        head.addStretch(0)
        # 顶栏三颗 2026-09-26 起是图标键（用户「系统性的查找可以替换成图标的按键」）：
        # 2026-09-28 起悬停只写名字（铁律 12），不再接「：一句说明」
        self._import_btn = IconButton("upload", "导入资料")
        mark_anchor(self._import_btn, "import")     # 新手引导的锚（config/prompt_tour.md `page:orders`）
        self._import_btn.clicked.connect(self._show_import_menu)
        self._new_order_btn = IconButton("plus", "新建订单")
        self._new_order_btn.clicked.connect(self._new_order_dialog)
        self._more_btn = IconButton("more", "更多")
        self._more_btn.clicked.connect(self._show_more_menu)
        for b in (self._import_btn, self._new_order_btn, self._more_btn):
            head.addWidget(b)
        layout.addLayout(head)

        # 统计与「当前单是谁」独占一行（页眉上的订单号 / 客户名要能划选复制，2026-09-08 用户）
        self._stats = NoteLine("")
        # 这一页写数据 / 结果的几行字都有 objectName（ordersStats、ordersHint、folderMeta……）：
        # 铁律 12 的护栏按名字认「这一行放的是数据或结果，不是说明」
        self._stats.setObjectName("ordersStats")
        self._stats.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._stats)

        # ---- 全局检索栏：两行网格，字段可伸缩；可折叠（2026-09-08 用户第 2 条）----
        self._filter_box = QWidget()
        mark_anchor(self._filter_box, "search")     # 新手引导指的是整条检索栏（几个字段一起）
        bar = QGridLayout(self._filter_box)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setHorizontalSpacing(6)
        bar.setVerticalSpacing(6)

        def field(name: str) -> QLineEdit:
            # 占位只写字段名本身（铁律 12）：不举例、不说怎么填
            w = QLineEdit()
            bare_placeholder(w, name)
            w.setMinimumWidth(70)
            w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            w.returnPressed.connect(self.refresh)
            return w

        self._f_customer = field("客户")
        # 2026-10-23 只用订单号：原先「合同号」「任务单号」两格并成这一格（任务单号那一格删了）
        self._f_order_no = field("订单号")
        self._f_project = field("项目名称")
        # 业务员（2026-10-12 用户「筛选里面的业务员一栏做成下拉选中式」）：选项 = 库里任务单上出现过的业务员，
        # 照等级那样每次列文件夹时现取（不写死）；选了就重列
        self._f_salesman = QComboBox()
        self._f_salesman.setObjectName("filterSalesman")
        self._f_salesman.setAccessibleName("业务员")
        self._f_salesman.addItem("全部业务员", "")
        self._f_salesman.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._f_salesman.currentIndexChanged.connect(self.refresh)
        self._f_grade = QComboBox()
        self._f_grade.addItem("全部等级", "*")
        self._f_grade.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._f_grade.currentIndexChanged.connect(self.refresh)
        # 收件状态（2026-10-21，借鉴黑湖科技调研那一批）：AI 收件箱状态片按「谁来补」归的那几组
        # （`card_text.INBOX_GROUPS`）。只在页面上筛已经列出来的单，不重查库（见 `_order_rows_all`）
        self._f_inbox = QComboBox()
        self._f_inbox.setObjectName("filterInbox")
        self._f_inbox.setAccessibleName("收件状态")
        for key, name in folder_text.inbox_group_choices():      # 「全部收件状态」+ 那几组（网页版同一份）
            self._f_inbox.addItem(name, key)
        self._f_inbox.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._f_inbox.currentIndexChanged.connect(self._on_inbox_filter_changed)

        def date_field(name: str) -> DateField:
            # 日期点选（2026-10-12 用户「日期都变成日历选择格式」）：只读、点开月历，选了一天就重列
            w = DateField(name)
            w.setMinimumWidth(70)
            w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            w.date_chosen.connect(lambda _text: self.refresh())
            return w

        self._f_date_from = date_field("起始日期")
        self._f_date_to = date_field("截止日期")
        # 检索 / 清除两颗 2026-09-26 起是图标键（放大镜 / 叉）；悬停与读屏名就是「检索」「清除」
        search = IconButton("search", "检索")
        search.clicked.connect(self.refresh)
        clear = IconButton("close", "清除")
        clear.clicked.connect(self._clear_filters)
        for col, w in enumerate((self._f_customer, self._f_order_no,
                                 self._f_project, self._f_salesman, self._f_grade)):
            bar.addWidget(w, 0, col)
        bar.addWidget(self._f_date_from, 1, 0)
        bar.addWidget(self._f_date_to, 1, 1)
        bar.addWidget(self._f_inbox, 1, 2)
        # 折叠开关（2026-09-08 用户：「检索栏做成可折叠，折叠到只剩已填写的筛选项」）。
        # 折叠时空着的字段整个藏起来，填了字的留在原位、照样能改；缺省折叠——多数时候
        # 这一栏是空的，八个空输入框只是噪音。
        self._collapse_btn = QPushButton("")
        set_btn_role(self._collapse_btn, "ghost")
        self._collapse_btn.clicked.connect(self._toggle_filters)
        #: 折叠时空着就藏起来的筛选控件
        self._filter_widgets: list[QWidget] = [
            self._f_customer, self._f_order_no, self._f_project,
            self._f_salesman, self._f_grade, self._f_date_from, self._f_date_to, self._f_inbox,
        ]
        self._filters_collapsed = True

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        row2.addWidget(self._collapse_btn)
        row2.addWidget(search)
        row2.addWidget(clear)
        row2.addStretch()
        # 原来这一栏的第四行（客户资料 / 新建 / 换号 / 填单据号 / 删除）2026-09-24 搬走：
        # 新建上了顶栏，其余几颗是「对这一单做的事」，进了文件夹的「订单概况」页签
        bar.addLayout(row2, 2, 0, 1, 5)
        for c in range(5):
            bar.setColumnStretch(c, 1)
        layout.addWidget(self._filter_box)
        self._apply_filter_collapse()

        # 补全器：客户名册 / 订单号名册（refresh 时更新）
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
        self._order_index: dict[str, int] = {}         # 订单号 → id（全库；没有号的单不在里面）
        self._order_customer: dict[int, str] = {}      # id → 客户名
        self._order_contract: dict[int, str] = {}      # id → 订单号（没有号是空串；名字是老的，2026-10-23 起存的是订单号）
        self._order_labels: list[str] = []
        # 原先这里有 `_picked_order_id`（列表里点中的那一单，单号框认不出时由它当当前单）。
        # 2026-09-28 起单击不再定当前单，它就没了：当前单 = 点进去的文件夹，或检索栏里的完整订单号
        # （`current_order_id`）。没有订单号的单靠「点进它的文件夹」成为当前单（2026-10-23 起不再补 LS 号）
        self._filters = None
        #: 上一回列表那一层是照检索栏哪些原文列的（进文件夹能不能只列文件夹，看它变没变）
        self._filters_src: dict | None = None
        self._last_import_dir = ""
        self._last_export: Path | None = None
        self._overview: dict = {}
        self._order_rows: list[dict] = []
        #: 收件状态那一格筛之前的整份（2026-10-21）：收件状态不进 SQL（是后台一单一单算的、缓存在本机），
        #: 筛它只在页面上从这一份里挑；换排序、换收件状态、状态变了都从这一份重摆，不重查库
        self._order_rows_all: list[dict] = []
        #: 挂进项目的批次文件夹编号（2026-12-13）：检索栏空着时不在订单卡片那一格里列，收进项目那一排
        self._project_members: frozenset = frozenset()
        #: 开着的项目（项目那一层）与从它双击进去的那个批次文件夹——返回时回到项目
        self._project_key = ""
        self._project_return = ""
        self._project_gen = 0
        #: 收件状态变了要不要重摆（按收件状态排 / 筛着的时候）：攒一攒再摆，别一单一跳
        self._inbox_refill_timer = QTimer(self)
        self._inbox_refill_timer.setSingleShot(True)
        self._inbox_refill_timer.setInterval(800)
        self._inbox_refill_timer.timeout.connect(self._refill_for_inbox)

        # ---- 两层：订单文件夹列表 / 某一单的文件夹 ----
        #: 「大图标 / 详细信息」切换键：列表头那一对管订单文件夹（`_view_btn_pairs`），
        #: 文件夹那一行那一对管文件（`_file_view_btn_pairs`）——2026-09-28 起是两个开关
        self._view_btn_pairs: list[tuple] = []
        self._file_view_btn_pairs: list[tuple] = []
        self._views = QStackedWidget()
        self._views.addWidget(self._build_list_page())
        self._views.addWidget(self._build_folder_page())
        # 第三层：进一个项目（2026-12-13，`activity/project_view.py`）
        self._project_view = ProjectView()
        self._project_view.open_batch.connect(self._open_project_batch)
        self._project_view.ask_ai.connect(self.ask_ai)
        self._views.addWidget(self._project_view)
        layout.addWidget(self._views, stretch=1)
        #: 按筛选条件数出来的任务单张数（台账那句「共 N 张任务单」靠它）
        self._sheets_listed = 0
        #: 首页回来要不要重列文件夹（见文件头 / `refresh_folders_if_stale`）：
        #: 从没列过 → None；列过就是那一刻的 `time.monotonic()`；`_folders_dirty` 是「库里的东西变了」
        self._folders_listed_at: float | None = None
        self._folders_dirty = True
        self.stage_changed.connect(self.mark_folders_dirty)

        # 提示条只剩「台账已导出为…」这一句结果（2026-09-28 铁律 12：上面那几颗「去核对页」
        # 「导入资料」「导出台账」的指路 / 退路键都删了，所以不再接它的 navigate / triggered）
        self._bar = HintBar()
        layout.addWidget(self._bar)

        # 开页空着，只写动作的结果（2026-09-25 用户拍板：常驻的备注全砍）
        self._hint = QLabel("")
        self._hint.setObjectName("ordersHint")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)
        wire_button_cursors(self)
        # 拖入上传（2026-09-07 用户第 4 条）：把文件拖到本页任何位置 = 导入资料，归到当前客户 / 单号。
        # 2026-09-08 用户「拖入上传功能没找到」：此前只有页面本体接拖放，拖到表格上没反应、拖到输入框里
        # 变成贴文字——现在全部子控件的文件拖放都交给本页处理。2026-09-24 起拖到某张卡片上 = 进那一单。
        self.setAcceptDrops(True)
        for w in self.findChildren(QWidget):
            w.setAcceptDrops(True)
            w.installEventFilter(self)
        #: 本会话里用外部程序打开过的文件：id → **当时打开的那条路径**。记路径而不只是 id，是因为
        #: 取件改成云端为真之后，人改的那份多半在 `cache/blobs/<键>` 里，而 `archive_path` 指的是
        #: 导入时留的备份——两份不是同一个文件，只按 id 回查会去比错的那一份（2026-09-12）。
        self._opened_file_ids: dict[int, str] = {}
        #: refresh() 连不上库时的原因（没登录最常见）。空串 = 上次刷新连上了。
        #: 「列不出」与「没有」必须分开说（2026-09-15，同 deliver / dict / format 三页）
        self._db_why = ""

        # 退出文件夹：退格（不在输入框里时）与 Alt+上，同资源管理器（面包屑上的「资源」也能点）
        self._back_shortcut = QShortcut(QKeySequence("Backspace"), self)
        self._back_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._back_shortcut.activated.connect(self._on_backspace)
        self._up_shortcut = QShortcut(QKeySequence("Alt+Up"), self)
        self._up_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._up_shortcut.activated.connect(self._on_alt_up)

        # 键盘在卡片间走、单击、Ctrl+点：什么都不接（2026-09-28，见文件头）。原先这里有一个 120ms 的
        # 计时器，停下就换当前单、连一次库；现在选中只是样子
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.setInterval(_SCROLL_RETRY_MS)
        self._scroll_timer.timeout.connect(self._try_scroll)

        #: 交给首页的那一窄条（只此一份：首页与资源页同一个模型）
        self._feed = FolderFeed(self)
        self.set_folder_view(self._folder_view, remember=False)
        self.set_file_view(self._file_view, remember=False)
        self._sync_crumbs()
        self._sync_order_buttons()
        self._apply_features()

    # ------------------------------------------------------------ 岗位：这一页摆哪几样（2026-11-02）

    def _apply_features(self) -> None:
        """按岗位把用不了的子功能从这一页上拿掉（根本不摆，不是灰着；判据只在 `bll/auth/features.py`）。
        键 / 页签在这里摆 / 藏；右键与「更多」是现建的，各自建菜单时问 `self._feat`；硬调到的入口各自回那一句。
        单机 / 没登录 / admin / 没岗位一样都不藏（`features.allowed` 自己判）。"""
        feat = self._feat
        feat.reload()
        self._inbox.set_enabled(feat.ok("orders.inbox"))
        feat.place(self._new_order_btn, "orders.new")
        feat.place(self._import_btn, "orders.import")
        feat.place(self._export_btn, "orders.export")
        self._erp_btn.setVisible(self._erp_push_usable())     # 本厂资料有 ERP 地址、岗位用得了「录入 ERP」才摆（2026-11-19）
        feat.place(self._quote_btn, "pricing")
        for w in (self._complete_btn, self._customer_btn, self._rename_order_btn, self._bind_btn, self._kind_btn):
            feat.place(w, "orders.edit")
        for w in (self._del_order_btn, self._files_delete_btn, self._final_delete_btn):
            feat.place(w, "orders.delete")
        feat.place(self._sync_btn, "orders.cloud")
        for w in (self._final_put_btn, self._final_unmark_btn):
            feat.place(w, "orders.final")
        # 外协那三颗：岗位用得了「外协」页签、还要有「外发给外协」那项能力（闸门在 bll，这里只摆 / 藏）
        share_out = self._can_share_out()
        for w in (self._outsource_put_btn, self._outsource_share_btn, self._outsource_unmark_btn):
            w.setVisible(feat.ok("orders.outsource") and share_out)
        self._preview_schedule()                    # 合同预览跟着 `orders.preview` 那一把（2026-11-04）
        # 页签：在文件夹里时照钥匙亮 / 藏（范围视图里本来就藏着）；检索栏「收件状态」那一格跟着收件箱
        self._set_order_only_tabs(isinstance(self._folder_key, int))
        self._apply_filter_collapse()
        section = self.current_section()
        if section in _ORDER_ONLY_TABS and not self._folder_tabs.isTabVisible(_FOLDER_TABS.index(section)):
            self._folder_tabs.setCurrentIndex(_FOLDER_TABS.index("files"))

    def on_identity_changed(self) -> None:
        """登录 / 登出 / 刷新配置之后壳层逐页调：岗位可能换了，门重新开关一遍。"""
        self._apply_features()

    def _view_buttons(self, which: str) -> tuple:
        """一对「大图标 / 详细信息」切换键。`which="folder"`：列表头那一对（订单文件夹）；
        `which="file"`：文件夹那一行那一对（文件）。两对是两个开关（2026-09-28）。"""
        cards = IconButton("grid", "大图标")
        rows = IconButton("list", "详细信息")
        pairs = self._file_view_btn_pairs if which == "file" else self._view_btn_pairs
        for mode, btn in (("cards", cards), ("rows", rows)):
            btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, m=mode, w=which: self._on_view_clicked(m, w))
            pairs.append((mode, btn))
        return cards, rows

    def _build_list_page(self) -> QWidget:
        """列表层：表头一行（订单文件夹 · 数目 · 刷新 · 所有文件 · 筛选说明 · 排序 · 视图切换）+ 卡片或表格。"""
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        title = QLabel(_SECTION_TITLES["orders"])
        title.setObjectName("listTitle")
        bar.addWidget(title)
        #: 数目角标：只在真列过的时候写数（列不出时写 0 就是在说「没有」）
        self._count_badge = QLabel("")
        self._count_badge.setObjectName("countBadge")
        self._count_badge.setVisible(False)
        bar.addWidget(self._count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self._refresh_btn = IconButton("refresh", "刷新")
        self._refresh_btn.clicked.connect(self.refresh)
        bar.addWidget(self._refresh_btn)
        #: 「所有文件」（2026-09-25）：标题旁一枚图标键直达「当前范围的全部文件」——不进某一单，
        #: 与「更多」菜单里那一条是同一个入口（`enter_scope_view`），只是不用再翻菜单。常亮：
        #: 范围视图照检索栏列，没锁定单、没选中行都进得去；进去之后列不列得出由那边如实说。
        self._scope_btn = IconButton("files", "所有文件")
        self._scope_btn.clicked.connect(self.enter_scope_view)
        bar.addWidget(self._scope_btn)
        bar.addStretch()
        self._sort_btn = IconButton("sort", "排序")
        self._sort_btn.clicked.connect(self._show_sort_menu)
        bar.addWidget(self._sort_btn)
        for btn in self._view_buttons("folder"):
            bar.addWidget(btn)
        col.addLayout(bar)
        # 两句小字另起一行（半屏时挤在表头里会折成五六行、把表头撑得老高）：
        # 筛过没有（2026-09-08：筛过的表和「订单丢了」长得一样，必须说）、选中的是哪一单
        notes = QHBoxLayout()
        notes.setSpacing(12)
        self._orders_note = NoteLine("")
        self._orders_note.setObjectName("ordersFilterNote")
        self._orders_note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        notes.addWidget(self._orders_note, stretch=1)
        self._ledger_note = NoteLine("")
        self._ledger_note.setObjectName("ordersSelectionNote")
        self._ledger_note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        notes.addWidget(self._ledger_note, stretch=1)
        col.addLayout(notes)
        # 项目那一排（2026-12-13）：一个项目一颗键，点了进项目；没有项目整排藏着
        self._project_strip = ProjectStrip()
        self._project_strip.open_requested.connect(self.enter_project)
        col.addWidget(self._project_strip)

        self._list_stack = QStackedWidget()
        # 卡片（大图标）：得到那样的圆角文件夹；单击只改选中的样子（什么都不接），双击 / 回车 = 进文件夹
        self._order_grid = CardGridView(kind="folder")
        self._order_grid.setObjectName("orderGrid")
        mark_anchor(self._order_grid, "grid")       # 新手引导的锚
        self._order_grid.setModel(self._folder_model)
        self._order_grid.setSelectionModel(self._folder_selection)
        self._order_grid.open_requested.connect(self._on_order_card_open)
        self._order_menu = self.install_folder_menu(self._order_grid, on_result=self._hint_later)
        # 项目卡片悬停展开的时间线（2026-12-13，`ui/widgets/project_timeline.py`）：贴在网格视区上，停一小会儿才展开
        self._projects: list[dict] = []
        self._project_steps: dict = {}
        self._timeline = ProjectTimeline(self._order_grid.viewport())
        self._timeline.open_step.connect(self._open_timeline_step)
        self._timeline.open_project.connect(self._open_timeline_project)
        self._timeline.add_requested.connect(self._add_batch_from_timeline)
        self._timeline.menu_requested.connect(self._timeline_menu)
        self._timeline.closed.connect(self._order_grid.forget_hover)
        self._timeline_row = -1
        self._timeline_timer = QTimer(self)
        self._timeline_timer.setSingleShot(True)
        self._timeline_timer.setInterval(TIMELINE_HOVER_MS)
        self._timeline_timer.timeout.connect(self._open_timeline)
        self._order_grid.hovered.connect(self._on_grid_hover)
        self._order_grid.verticalScrollBar().valueChanged.connect(lambda _v: self._close_timeline())
        self._folder_model.modelReset.connect(self._close_timeline)
        self._list_stack.addWidget(self._order_grid)

        # 行（详细信息）：原来那张订单表，一格不改
        self._orders_table = _EnterTable(0, len(_ORDER_COLUMNS))
        self._orders_table.setHorizontalHeaderLabels(_ORDER_COLUMNS)
        self._orders_table.verticalHeader().setVisible(False)
        self._orders_table.setAlternatingRowColors(True)
        self._orders_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._orders_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._orders_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._orders_table.horizontalHeader().setStretchLastSection(True)
        # 关键列 = 订单号 / 客户名称：封顶 480 而不是 320（DetailsTable；mark_table 它自己做了）
        self._orders_table.set_key_columns(0, 1)
        # 点一行只改选中的样子（2026-09-28，什么都不接）；双击 / 回车 = 进它的文件夹
        self._orders_table.cellDoubleClicked.connect(self._on_order_row_activated)
        self._orders_table.open_row.connect(self._on_order_row_activated)     # 回车同双击
        # 右键菜单（每张表都必须有，tests/test_table_menu 锁着）：与卡片右键**同一份**
        # （第一项「打开」= 进文件夹；删除只删这一单本身，名下文件 / 任务单 / 料单 / 合同 / 沟通记录都保留）
        self._orders_menu = install_row_menu(
            self._orders_table, kind="order", label="订单",
            row_getter=lambda i: self._order_rows[i] if 0 <= i < len(self._order_rows) else None,
            on_delete=self._delete_order_rows, on_result=self._hint_later,
            extra=self._orders_menu_extra, on_open=self._open_order_target,
            delete_feature="orders.delete")
        self._orders_menu.ask_ai.connect(self.ask_ai)
        self._list_stack.addWidget(self._orders_table)
        col.addWidget(self._list_stack, stretch=1)
        return page

    def _build_folder_page(self) -> QWidget:
        """文件夹层：概要一行（客户 · 订单号 · 状态）+ 导出 / 报价 + 五个页签。"""
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        # 这一行放不下就折行（2026-12-02：套上真样式表、开着「录进 ERP」时一行要 657，超过工作区下限 600）：
        # 左边那格灰字先缩、缩到底再折，右边那几颗键是靠右的一组（`wrap_row.WrapRow`）
        row = WrapRow(spacing=6)
        self._folder_meta = NoteLine("")
        self._folder_meta.setObjectName("folderMeta")
        self._folder_meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(self._folder_meta, stretch=1)
        # 进文件夹时这一单的文件、概况、更改记录在后台读，读着的时候转圈（2026-10-04 W13；不配字，铁律 12）
        self._folder_spinner = BusySpinner(page, size=T.icon_px(16))
        row.addWidget(self._folder_spinner, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch()
        # 「信息收集完全」（2026-10-24 用户：订单详情界面要一颗更醒目的键改状态）：摆在写着状态的这一行上、五个页签都看得见。
        # 收集中 / 补充中 / N 次补充完成时能按；已是收集完全灰着、不说为什么（铁律 12）。
        # 另两种状态由收件箱自动标（`bll/inbox/status_sync`），人能手改的只有这一颗与右键「改状态」里的「信息收集中」。
        # 2026-10-26 用户：「做成圆形按键，蓝框白底蓝字，可以大一点」——两头半圆的描边键（`ui/widgets/pill_button.py`，
        # 画出来的：圆角随字号缩放一直等于高的一半），原先那身主色大键的样子给了旁边的「导出订单/合同」
        self._complete_btn = PillButton("信息收集完全")
        self._complete_btn.setObjectName("orderCompleteBtn")
        self._complete_btn.clicked.connect(self._mark_complete)
        self._complete_btn.setEnabled(False)
        row.addWidget(self._complete_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        # 「改成不公开 / 改成公开」（2026-12-08 用户：「订单文件夹创建以后可以选择不公开，只有自己可见，可以随时调整成公开」，
        # `bll/store/order_private.py`）：只给能改的人摆——公开的单只有建的人、不公开的单只有主人；别人根本看不到这一颗
        self._private_btn = QPushButton(folder_text.SET_PRIVATE)
        self._private_btn.setObjectName("orderPrivateBtn")
        set_btn_role(self._private_btn, "ghost")
        self._private_btn.clicked.connect(lambda _=False: self.toggle_private())
        self._private_btn.hide()
        row.addWidget(self._private_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        # 2026-09-20 用户：「两个按键并成『导出订单/合同』，点击就会跳转到格式页并且
        # 自动打开『从这一单的文件里选』功能」。出哪一种单据的选择在格式页
        # （订单 / 加工承揽合同（附明细 / 不附）/ 订货明细 / 对账单两种列位），这里不再分一次。
        # 2026-10-26 用户：「导出订单/合同」变成原先「信息收集完全」那身——主色、比旁边的键高一档、字大一号（`orders.qss`）
        self._export_btn = QPushButton("导出订单/合同")
        self._export_btn.setObjectName("orderExportBtn")
        set_btn_role(self._export_btn, "primary")
        self._export_btn.clicked.connect(self.export_doc_via_format)
        # 「录进 ERP」（2026-11-19 用户：「依然没有一个显目的按钮让使用者把合同录入erp」——原先只在「已制合同」右键、
        # 审单详情草稿那一行里）：同「导出订单/合同」那身主色大键，紧挨着它。录哪一份见 `push_folder_to_erp`；
        # 本厂资料没有 ERP 地址、岗位用不了「录入 ERP」时不摆（`_apply_features`）
        from bll.widgets import erp_text as _erp_text

        self._erp_btn = QPushButton(_erp_text.PUSH_TITLE)
        self._erp_btn.setObjectName("orderErpBtn")
        set_btn_role(self._erp_btn, "primary")
        self._erp_btn.clicked.connect(lambda _=False: self.push_folder_to_erp())
        self._quote_btn = QPushButton("报价")
        set_btn_role(self._quote_btn, "ghost")
        self._quote_btn.clicked.connect(self.quote_current_order)
        # 不在这里按 sizeHint 钉最窄宽度：建键时样式表还没套上（orders.qss 给这两颗大一号的字与 22px 内边距），那时量的数偏小，
        # 窄的时候键被挤到那个数、字被裁掉（2026-12-02 截图实见「导出订单/合」）；QPushButton 自己的最窄宽度就是套了样式的 sizeHint
        for b in (self._export_btn, self._erp_btn, self._quote_btn):
            row.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
        self._refresh_btn2 = IconButton("refresh", "刷新")
        self._refresh_btn2.clicked.connect(self.refresh)
        row.addWidget(self._refresh_btn2)
        for btn in self._view_buttons("file"):
            row.addWidget(btn)
        col.addLayout(row)

        self._folder_tabs = QTabWidget()
        self._folder_tabs.addTab(self._build_files_tab(), _SECTION_TITLES["files"])
        self._folder_tabs.addTab(self._build_summary_tab(), _SECTION_TITLES["summary"])
        self._folder_tabs.addTab(self._build_log_tab(), _SECTION_TITLES["log"])
        self._folder_tabs.addTab(self._build_inbox_tab(), _SECTION_TITLES["inbox"])
        self._folder_tabs.addTab(self._build_final_tab(), _SECTION_TITLES["final"])
        self._folder_tabs.addTab(self._build_outsource_tab(), _SECTION_TITLES["outsource"])
        self._folder_tabs.addTab(self._build_rebate_tab(), _SECTION_TITLES["rebate"])
        self._folder_tabs.currentChanged.connect(self._on_folder_tab_changed)
        col.addWidget(self._folder_tabs, stretch=1)
        return page

    def _build_rebate_tab(self) -> QWidget:
        """「返利明细」页签（2026-12-07 用户第 6 条）：整块在 `activity/rebate_tab.py`，这里只建它。"""
        from activity.rebate_tab import RebateTab

        self._rebate_tab = RebateTab(self)
        return self._rebate_tab

    def _on_folder_tab_changed(self, index: int) -> None:
        """换到「返利明细」才读那张表（带出要读已制合同，进文件夹那一趟不为它多等）；换到「外协」先把外协人员名单
        在后台取一份（「给谁看」那一列按姓名摆；只有能外发的人取得到、也用得着）。"""
        key = _FOLDER_TABS[index] if 0 <= index < len(_FOLDER_TABS) else ""
        if key == "rebate":
            self._rebate_tab.ensure_loaded()
        elif key == "outsource" and self._outsourcers is None and self._can_share_out() \
                and not getattr(self, "_outsource_people_task", None):
            self._with_outsourcers(lambda _people: "", quiet=True)

    def _set_order_only_tabs(self, on: bool) -> None:
        """审单详情、已制合同、外协、返利明细几个页签按一单看：进文件夹亮出来、范围视图里藏起来（不摆一张空页）。
        这个岗位用不了的那一个（`orders.inbox` / `orders.final` / `orders.outsource` / `orders.rebate`）哪儿都不摆（2026-11-02）。"""
        from bll import rebate_form

        for key in _ORDER_ONLY_TABS:
            shown = on and self._feat.ok(f"orders.{key}")
            if key == "rebate":
                shown = shown and rebate_form.price_ok()      # 带价单据：没有看价权限根本不摆（判不出按没有）
            self._folder_tabs.setTabVisible(_FOLDER_TABS.index(key), shown)

    # ------------------------------------------------------------ 检索栏折叠

    def _filter_is_filled(self, w) -> bool:
        """这个筛选控件填了东西没有。"""
        if w is self._f_grade:
            return str(w.currentData() or "*") != "*"
        if w is self._f_salesman or w is self._f_inbox:
            return bool(w.currentData())
        return bool(w.text().strip())

    def _apply_filter_collapse(self) -> None:
        """折叠时只留填了字的筛选项，其余整个藏起来（2026-09-08 用户第 2 条）。
        「收件状态」那一格跟着收件箱那把钥匙：这个岗位用不了收件箱就哪儿都不摆（2026-11-02）。"""
        no_inbox = self._feat.off("orders.inbox")
        for w in self._filter_widgets:
            if w is self._f_inbox and no_inbox:
                w.setVisible(False)
                continue
            w.setVisible(not self._filters_collapsed or self._filter_is_filled(w))
        n_filled = sum(1 for w in self._filter_widgets if self._filter_is_filled(w)
                       and not (w is self._f_inbox and no_inbox))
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
        if et in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop) and self._feat.off("orders.import"):
            # 这个岗位用不了「导入资料」：拖进来的文件一律不收、不亮（2026-11-02）
            return super().eventFilter(obj, event)
        if et in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            if event.mimeData().hasUrls():
                event.acceptProposedAction()
                # 子控件也要报位置：本页把**全部**子控件都设成收拖放，指针一压到
                # 表格上，页面本体就不再收到 dragMove 了，高亮会当场灭掉。
                self.page_drag_over(True)
                self._track_drop_target(obj)
                return True
        elif et == QEvent.Type.DragLeave:
            self.page_drag_over(False)          # 延迟关灯，移到下一个子控件会掐掉
            self._set_drop_target(None)
        elif et == QEvent.Type.Drop and event.mimeData().hasUrls():
            self._track_drop_target(obj)        # 放下那一刻再认一次：拖着停在哪张卡片上就导进哪一单
            self.dropEvent(event)
            return True
        elif et == QEvent.Type.Show and obj is self._order_grid and self._scroll_key is not None:
            self._scroll_tries = 0
            self._scroll_timer.start()
        return super().eventFilter(obj, event)

    def _track_drop_target(self, obj) -> None:
        """拖着的文件现在停在哪一单上（卡片或订单表的那一行），圈出来；不在任何一单上就是 None。

        位置取 `QCursor.pos()`：Qt6 的 `QDropEvent.position()` 在 Win7 那套 PySide2 上没有
        （垫片接不上），拖放事件本身的坐标也就不碰。
        """
        target = None
        grid = self._order_grid
        if obj is grid.viewport() and self._folder_key is None:
            index = grid.indexAt(grid.viewport().mapFromGlobal(QCursor.pos()))
            item = index.data(ROLE_ITEM) if index.isValid() else None
            if isinstance(item, CardItem) and item.kind == "folder" and item.key is not None:
                target = int(item.key)
                grid.set_drop_row(index.row())
            else:
                grid.clear_drop()
        elif obj is self._orders_table.viewport() and self._folder_key is None:
            vp = self._orders_table.viewport()
            row = self._orders_table.rowAt(vp.mapFromGlobal(QCursor.pos()).y())
            if 0 <= row < len(self._order_rows):
                target = _as_id(self._order_rows[row].get("id"))
            grid.clear_drop()
        else:
            grid.clear_drop()
        self._drop_target = target

    def _set_drop_target(self, target) -> None:
        self._drop_target = target
        if target is None:
            self._order_grid.clear_drop()

    # dragEnter / dragMove / dragLeave / drop 都在 PageDragFeedback 里，这里只说收下之后干嘛
    def on_files_dropped(self, paths: list[str]) -> None:
        """拖进来的文件导进哪一单（2026-09-24）：

        - 列表层：放在某张卡片（或订单表那一行）上 = 进那个文件夹、导进那一单；
          放在空白处 = 当前单的文件夹，没有当前单就是「当前范围」视图（原来切到「文件」页签那样）；
        - 已经在某个文件夹 / 范围视图里：就在这儿导。
        导完一律停在「文件」页签上，刚导进来的东西就在眼前。
        """
        target = self._drop_target
        self._set_drop_target(None)
        if self._feat.off("orders.import"):
            self._hint.setText(self._feat.said("orders.import"))      # 硬走到：只说这一句（铁律 12）
            return
        if isinstance(self._folder_key, int) and target is None and self.current_section() == "final":
            # 停在「已制合同」页签上拖进来的（2026-10-19）：放进专门那一格，不当客户资料导
            self.import_final_contracts(paths)
            return
        if isinstance(self._folder_key, int) and target is None and self.current_section() == "outsource":
            # 停在「外协」页签上拖进来的（2026-12-07）：放进外协、挑给哪几位看，不当客户资料导
            self.import_outsource_files(paths)
            return
        if self._folder_key is None:
            if target is not None:
                self.enter_folder(target)
            elif self.current_order_id() is not None:
                self.enter_folder()
            if self._folder_key is None:
                self.enter_scope_view()
        self._folder_tabs.setCurrentIndex(_FOLDER_TABS.index("files"))
        self.import_paths(paths)

    def paste_files(self, rows: list[dict], paths: list[str]) -> str:
        """Ctrl+V 收文件（2026-11-24 用户「在所有可以放文件的框里加上黏贴功能」，口径在 `ui/widgets/paste_files`）：
        从资源管理器复制的本机文件同拖放（`on_files_dropped`：导进当前文件夹，停在「已制合同」页签上就放进已制合同）。
        资源页复制的库里的文件不收（这一页就是它们的来处），截图不收（同网页版 `OrdersPage.vue onPaste`）。返回中文一句话。"""
        del rows
        if not paths:
            return ""
        self._set_drop_target(None)
        self.on_files_dropped(list(paths))
        return self._hint.text()

    # ================================================================ 已制合同（2026-10-19）
    #
    # 用户：「专门设计一个放已经制好的合同的地方……当制好的合同放进去以后，ai收件箱的提示自动显示完单（蓝字）」。
    # 文件夹里第五个页签：员工开好的成品合同放这儿（拖进来 / 「放入已制合同」从电脑上选 / 「文件」页签右键「放进已制合同」）。
    # 放进去 = 登记档案（不解析：成品合同不是客户资料，不进任何解析表）+ 上云 + 单据类型记成 `contract_final`。
    # 它不是客户资料（`customer_overview._NOT_CUSTOMER_DOC_KINDS`）：「文件」页签、收件箱取证与 AI 读文件都不碰它；
    # 收件箱按 `evidence.OrderData.final_files` 判「完单」。每天后台拿它总结规则的在 `bll/rules/contract_learn.py`。

    def _build_final_tab(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 8, 0, 0)
        col.setSpacing(8)
        bar = QHBoxLayout()
        put = QPushButton(_FINAL_IMPORT_LABEL)
        set_btn_role(put, "primary")
        put.clicked.connect(self._pick_final_contracts)
        bar.addWidget(put)
        preview = IconButton("eye", "预览")
        preview.clicked.connect(lambda: self._preview_file(self._selected_final_file()))
        bar.addWidget(preview)
        unmark = IconButton("close", "移出已制合同")
        unmark.clicked.connect(lambda: self.unmark_final_contracts(self._selected_final_files()))
        bar.addWidget(unmark)
        delete = IconButton("trash", "删除文件")
        delete.clicked.connect(lambda: self._delete_files(self._selected_final_ids()))
        bar.addWidget(delete)
        bar.addStretch()
        self._final_note = NoteLine("")
        self._final_note.setObjectName("finalNote")
        bar.addWidget(self._final_note, stretch=2)
        col.addLayout(bar)
        for b in (put, preview, unmark, delete):
            b.setMinimumWidth(b.sizeHint().width())
        self._final_buttons = (put, preview, unmark, delete)
        # 按岗位摆 / 藏的那几颗（`_apply_features`）：放入 / 移出归「已制合同」，删除归「删除」
        self._final_put_btn, self._final_unmark_btn, self._final_delete_btn = put, unmark, delete

        self._final_files: list[dict] = []
        self._final_table = _EnterTable(0, len(_FINAL_COLUMNS))
        self._final_table.setHorizontalHeaderLabels(_FINAL_COLUMNS)
        self._final_table.verticalHeader().setVisible(False)
        self._final_table.setAlternatingRowColors(True)
        self._final_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._final_table.horizontalHeader().setStretchLastSection(True)
        self._final_table.set_key_columns(0)
        self._final_table.set_number_columns("大小")      # 同资源管理器：大小那一列右对齐（2026-10-21）
        self._final_menu = install_row_menu(
            self._final_table, kind="file", label="已制合同",
            row_getter=lambda i: self._final_files[i] if 0 <= i < len(self._final_files) else None,
            on_delete=lambda rows: self._delete_files([r["id"] for r in rows]),
            on_result=self._hint_later,
            extra=self._final_menu_extra, copy_mime=self._library_mime_of,
            delete_feature="orders.delete", copy_items=False)
        self._final_menu.ask_ai.connect(self.ask_ai)
        self._final_table.set_drag_source(
            lambda rows: self._library_mime_of([f for f in (self._final_at(r) for r in rows) if f]))
        self._final_table.itemDoubleClicked.connect(lambda item: self._preview_file(self._final_at(item.row())))
        self._final_table.open_row.connect(lambda r: self._preview_file(self._final_at(r)))
        col.addWidget(self._final_table, stretch=1)
        return page

    def _final_at(self, index: int) -> dict | None:
        return self._final_files[index] if 0 <= index < len(self._final_files) else None

    def _selected_final_files(self) -> list[dict]:
        rows = sorted({i.row() for i in self._final_table.selectedIndexes()})
        return [f for f in (self._final_at(r) for r in rows) if f is not None]

    def _selected_final_file(self) -> dict | None:
        picked = self._selected_final_files()
        f = picked[0] if picked else self._final_at(self._final_table.currentRow())
        if f is None:
            self._hint.setText("没有选中文件。")
        return f

    def _selected_final_ids(self) -> list[int]:
        return [int(f["id"]) for f in self._selected_final_files() if f.get("id") is not None]

    # ------------------------------------------------------------ 「外协」页签（2026-12-07 用户第 8 条）
    #
    # 列这一单发给外协的文件，与直接放进来的「外协资料」（判据、放进 / 移出、缺省给哪几位都在 `bll/store/outsource_tab.py`，
    # 网页版同一份）。放进来、给哪几位看、移出、「移到 ▸ 外协」都要「外发给外协」那项能力（`caps.SHARE_OUT`，闸门在 bll）；
    # 外协人员的名单是账号服务给的（`outsource_admin.list_outsourcers`），第一次要用时在后台取一次（`_with_outsourcers`）。

    def _build_outsource_tab(self) -> QWidget:
        from bll.store import outsource_tab

        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 8, 0, 0)
        col.setSpacing(8)
        bar = QHBoxLayout()
        put = QPushButton(outsource_tab.PUT_LABEL)
        set_btn_role(put, "primary")
        put.clicked.connect(self._pick_outsource_files)
        bar.addWidget(put)
        share = QPushButton(outsource_tab.SHARE_LABEL)
        set_btn_role(share, "outline")
        share.clicked.connect(lambda: self.share_outsource(self._selected_outsource_files()))
        bar.addWidget(share)
        preview = IconButton("eye", "预览")
        preview.clicked.connect(lambda: self._preview_file(self._selected_outsource_file()))
        bar.addWidget(preview)
        unmark = IconButton("close", outsource_tab.REMOVE_LABEL)
        unmark.clicked.connect(lambda: self.move_out_of_outsource(self._selected_outsource_files()))
        bar.addWidget(unmark)
        bar.addStretch()
        self._outsource_note = NoteLine("")
        self._outsource_note.setObjectName("outsourceNote")
        bar.addWidget(self._outsource_note, stretch=2)
        col.addLayout(bar)
        for b in (put, share, preview, unmark):
            b.setMinimumWidth(b.sizeHint().width())
        # 按能力摆 / 藏的那三颗（`_apply_features`）：放进、给哪几位看、移出都要「外发给外协」
        self._outsource_put_btn, self._outsource_share_btn, self._outsource_unmark_btn = put, share, unmark

        self._outsource_files: list[dict] = []
        #: 这一单上一次发给外协的那几位（缺省勾他们，`outsource_tab.last_people`）
        self._outsource_last: list[str] = []
        #: 账号服务给的本公司外协人员（`outsource_admin.Outsourcer`）；None = 还没取过。取到的时刻（`time.monotonic`）：
        #: 挑人之前名单旧过 `_OUTSOURCERS_FRESH_S` 就再取一次（管理员刚建的外协账号要挑得到）
        self._outsourcers = None
        self._outsourcers_at = 0.0
        self._outsource_table = _EnterTable(0, len(outsource_tab.COLUMNS))
        self._outsource_table.setHorizontalHeaderLabels(outsource_tab.COLUMNS)
        self._outsource_table.verticalHeader().setVisible(False)
        self._outsource_table.setAlternatingRowColors(True)
        self._outsource_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._outsource_table.horizontalHeader().setStretchLastSection(True)
        self._outsource_table.set_key_columns(0)
        self._outsource_table.set_number_columns("大小")
        keep_rows(self._outsource_table)                 # 铁律 13：起码看得见三行
        self._outsource_menu = install_row_menu(
            self._outsource_table, kind="file", label=outsource_tab.TAB_NAME,
            row_getter=lambda i: self._outsource_files[i] if 0 <= i < len(self._outsource_files) else None,
            on_delete=lambda rows: self._delete_files([r["id"] for r in rows]),
            on_result=self._hint_later, extra=self._outsource_menu_extra, copy_mime=self._library_mime_of,
            delete_feature="orders.delete", copy_items=False)
        self._outsource_menu.ask_ai.connect(self.ask_ai)
        self._outsource_table.set_drag_source(
            lambda rows: self._library_mime_of([f for f in (self._outsource_at(r) for r in rows) if f]))
        self._outsource_table.itemDoubleClicked.connect(
            lambda item: self._preview_file(self._outsource_at(item.row())))
        self._outsource_table.open_row.connect(lambda r: self._preview_file(self._outsource_at(r)))
        col.addWidget(self._outsource_table, stretch=1)
        return page

    def _outsource_at(self, index: int) -> dict | None:
        return self._outsource_files[index] if 0 <= index < len(self._outsource_files) else None

    def _selected_outsource_files(self) -> list[dict]:
        rows = sorted({i.row() for i in self._outsource_table.selectedIndexes()})
        return [f for f in (self._outsource_at(r) for r in rows) if f is not None]

    def _selected_outsource_file(self) -> dict | None:
        picked = self._selected_outsource_files()
        f = picked[0] if picked else self._outsource_at(self._outsource_table.currentRow())
        if f is None:
            self._hint.setText("没有选中文件。")
        return f

    def _outsource_menu_extra(self, menu, rows: list[dict]) -> None:
        """「外协」页签那张表的右键：给哪几位看…、「发送到」、「移到」（另一个文件夹… / 文件 = 移出外协）。"""
        from bll.store import outsource_tab

        if self._can_share_out():
            act = menu.addAction(outsource_tab.SHARE_LABEL + "…", lambda: self.share_outsource(rows))
            act.setEnabled(bool(self._library_rows(rows)))
        self._add_send_actions(menu, rows)
        self._add_move_actions(menu, rows, here="outsource")

    @staticmethod
    def _can_share_out() -> bool:
        from bll.auth import caps

        return caps.has(caps.SHARE_OUT)

    def _outsource_rows(self, conn, oid) -> tuple[list, list]:
        """这一单「外协」页签那几份与缺省给哪几位（后台线程上调）。岗位用不了这一页签就不读。"""
        from bll.store import outsource_tab

        if not isinstance(oid, int) or self._feat.off("orders.outsource"):
            return [], []
        return (outsource_tab.rows(conn, oid, people=self._outsourcers or []),
                outsource_tab.last_people(conn, oid))

    def _fill_outsource(self, rows: list[dict], last: list | None = None) -> None:
        """「外协」页签那张表（文件名 / 大小 / 登记时间 / 给谁看）与旁边那句数。"""
        from bll.auth.outsource_admin import labels_of
        from bll.store import outsource_tab

        files = [self._shown_file(f) for f in (rows or [])]
        self._outsource_files = files
        if last is not None:
            self._outsource_last = list(last)
        table = self._outsource_table
        table.setRowCount(len(files))
        for r, f in enumerate(files):
            users = list(f.get("shared_to") or ())
            names = "、".join(labels_of(users, self._outsourcers or [])) if users else outsource_tab.NOBODY_SAID
            values = card_text.file_values(f)
            for c, text in enumerate((values[0], values[3], values[5], names)):
                item = QTableWidgetItem(str(text))
                if c == 0:
                    item_data_tip(item, history_cloud(f))
                table.setItem(r, c, item)
        table.fit_columns()
        self._outsource_note.setText(outsource_tab.note(len(files)))

    def _clear_outsource(self) -> None:
        self._outsource_files = []
        self._outsource_last = []
        self._outsource_table.setRowCount(0)
        self._outsource_note.setText("")

    def _with_outsourcers(self, then, *, quiet: bool = False) -> str:
        """要挑人时先有本公司外协人员的名单：取过了、还不旧当场 `then(名单)`；不然在后台问账号服务一次（BrainTask），
        回来再调。取不到说原因、不调（一个外协人员都没有不算取不到：交一张空名单）。返回此刻那一句（后台跑着时是空串）。
        `quiet`：换到「外协」页签时顺手取的那一趟——取不到不往提示条上写（人还什么都没做；单机模式本来就没有账号服务），
        等他真点了要挑人的那几样再说原因。"""
        import time

        if self._outsourcers is not None and time.monotonic() - self._outsourcers_at < _OUTSOURCERS_FRESH_S:
            return then(list(self._outsourcers))
        from activity import brain_tasks, upload_tasks
        from bll.auth import outsource_admin

        outcome: list[str] = []

        def finish(result, failed: bool) -> None:
            self._outsource_people_task = None
            people, why = (result if isinstance(result, tuple) and len(result) == 2 else (None, ""))
            if failed or people is None:
                said = str(why or outsource_admin.READ_ERROR_SAID)
                if not quiet:
                    self._hint.setText(said)
                outcome.append(said)
                return
            self._outsourcers = list(people)
            self._outsourcers_at = time.monotonic()
            self._fill_outsource(self._outsource_files)         # 「给谁看」那一列按姓名重写
            outcome.append(then(list(people)))

        if upload_tasks.SYNC:
            try:
                got = outsource_admin.list_outsourcers()
            except Exception:  # noqa: BLE001 - 堆栈只进日志，界面给人话
                _log.exception("资源页取外协名单出错")
                finish(None, True)
            else:
                finish(got, False)
            return outcome[0] if outcome else ""
        if brain_tasks.quitting():
            return ""
        task = brain_tasks.BrainTask(lambda _c, _cancel, _p: outsource_admin.list_outsourcers(),
                                     client_factory=lambda: None, label=outsource_admin.LIST_PEOPLE_LABEL, writes=False)
        task.done.connect(lambda result, err: finish(result, err is not None))
        self._outsource_people_task = task
        task.start()
        return ""

    def _ask_outsourcers(self, people: list, picked: list[str]) -> list[str] | None:
        """挑哪几位外协看（`PeoplePickerDialog`，同「外协管理」那一扇）。取消 / 离屏用例回 None。"""
        from collections import namedtuple

        from bll.store import outsource_tab
        from ui.widgets.people_picker_dialog import PeoplePickerDialog

        if not self._exec_dialogs:
            return None
        pick = namedtuple("_Pick", "key label")
        dlg = PeoplePickerDialog([pick(p.username, p.label) for p in people], set(picked or ()),
                                 title=outsource_tab.PICK_TITLE, scope_mode=False, parent=self.dialog_parent())
        try:
            if dlg.exec() != dlg.DialogCode.Accepted:
                return None
            _all, keys = dlg.values()
            return list(keys)
        finally:
            dlg.deleteLater()

    def _outsource_job(self, oid: int, job, label: str, *, busy: str = "", tail: str = "") -> str:
        """外协那几样写库都在后台跑（同放入已制合同）；回来重列这一单、停在「外协」页签上。返回此刻那一句：
        跑完了（用例里当场跑）是结果，还在跑是 `busy`。`tail` 接在结果后面（「这家公司还没有外协人员。」）。"""
        from activity import upload_tasks

        outcome: list[str] = []

        def run(conn, report):
            ok, said = job(conn, report)
            return ok, said, bool(ok)

        def on_done(_payload, said, _ok):
            text = " ".join(t for t in (str(said or ""), tail) if t)
            outcome.append(text)
            self.refresh()
            self._hint.setText(text)
            if isinstance(self._folder_key, int) and self._folder_key == oid:
                self._folder_tabs.setCurrentIndex(_FOLDER_TABS.index("outsource"))

        upload_tasks.run_task(self, run, label=label, on_done=on_done)
        if outcome:
            return outcome[0]
        if busy:
            self._hint.setText(busy)
        return busy

    def _outsource_gate(self) -> str:
        """外协那几样能不能做：岗位用得了「外协」页签、有「外发给外协」、开着某一单的文件夹。能做回空串。"""
        from bll.store import outsource_tab

        if self._feat.off("orders.outsource"):
            return self._feat.said("orders.outsource")
        if not self._can_share_out():
            return outsource_tab.NOT_ALLOWED_SAID
        if self._final_order_id() is None:
            return self._no_current("没有放进外协")
        return ""

    def _pick_outsource_files(self) -> None:
        """「放入外协」：从电脑上选几份，挑给哪几位看，放进这一单「外协」那一格。"""
        why = self._outsource_gate()
        if why:
            self._hint.setText(why)
            return
        if not self._exec_dialogs:
            return
        from PySide6.QtWidgets import QFileDialog

        paths, _flt = QFileDialog.getOpenFileNames(self, "选择外协资料", self._last_import_dir, "所有文件 (*.*)")
        if not paths:
            self._hint.setText("没有选择文件。")
            return
        self._last_import_dir = str(Path(paths[0]).parent)
        self.import_outsource_files(paths)

    def import_outsource_files(self, paths: list[str], users: list[str] | None = None) -> str:
        """把几份本机文件放进这一单的「外协」：先挑给哪几位看（缺省这一单上一次给过的那几位），再在后台登记（不解析）+ 上云 +
        单据类型记成外协资料 + 发给他们。`users` 给了就不问（用例与网页版那条路）。返回此刻那一句。"""
        from bll.store import outsource_tab

        why = self._outsource_gate()
        if why:
            self._hint.setText(why)
            return why
        paths = [str(p) for p in (paths or []) if str(p).strip()]
        if not paths:
            said = "没有要放进去的文件。"
            self._hint.setText(said)
            return said
        oid = int(self._final_order_id())
        customer = self._order_customer.get(oid, "") or self.current_customer()

        def go(people: list) -> str:
            # 本公司一个外协人员都没有：照样放进来（谁都看不见），结果后面说一句
            chosen = users if users is not None else (self._ask_outsourcers(people, self._outsource_last) if people else [])
            if chosen is None:
                self._hint.setText(outsource_tab.NOT_PUT_SAID)
                return outsource_tab.NOT_PUT_SAID
            names = "、".join(self._outsource_names(chosen, people))
            return self._outsource_job(
                oid, lambda conn, report: outsource_tab.put_files(conn, paths, oid, customer, chosen, report,
                                                                  said_people=names),
                outsource_tab.PUT_LABEL, busy=outsource_tab.putting_said(len(paths)),
                tail="" if (people or users is not None) else outsource_tab.NO_OUTSOURCERS)

        if users is not None:
            return go(list(self._outsourcers or []))
        return self._with_outsourcers(go)

    @staticmethod
    def _outsource_names(users, people) -> list[str]:
        from bll.auth.outsource_admin import labels_of

        return labels_of(list(users or ()), list(people or ()))

    def share_outsource(self, rows: list[dict], users: list[str] | None = None) -> str:
        """「给哪几位看」：选中的这几份整份换成挑的那几位（先勾着的是它们都发给了的人；一个都不勾 = 收回）。"""
        from bll.store import outsource_tab

        why = self._outsource_gate()
        if why:
            self._hint.setText(why)
            return why
        ids = [int(r["id"]) for r in rows or () if isinstance(r, dict) and r.get("id") is not None]
        if not ids:
            self._hint.setText(outsource_tab.NO_FILES_PICKED)
            return outsource_tab.NO_FILES_PICKED
        oid = int(self._final_order_id())
        common = None
        for r in rows or ():
            got = set(r.get("shared_to") or ())
            common = got if common is None else (common & got)

        def go(people: list) -> str:
            if users is None and not people:            # 没人可挑：什么都不改（挑了一张空名单就是把发出去的都收回）
                self._hint.setText(outsource_tab.NO_OUTSOURCERS)
                return outsource_tab.NO_OUTSOURCERS
            chosen = users if users is not None else self._ask_outsourcers(people, sorted(common or ()))
            if chosen is None:
                return ""
            names = "、".join(self._outsource_names(chosen, people))
            return self._outsource_job(oid, lambda conn, _report: outsource_tab.share(
                conn, oid, ids, chosen, said_people=names), outsource_tab.SHARE_LABEL,
                busy=outsource_tab.SHARING_SAID)

        if users is not None:
            return go(list(self._outsourcers or []))
        return self._with_outsourcers(go)

    def move_into_outsource(self, rows: list[dict], users: list[str] | None = None) -> str:
        """「移到 ▸ 外协」：「文件」页签里的几份挪进「外协」（已制合同不挪），挑给哪几位看（缺省上一次给过的那几位）。"""
        from bll.store import outsource_tab

        why = self._outsource_gate()
        if why:
            self._hint.setText(why)
            return why
        ids = [int(r["id"]) for r in rows or () if isinstance(r, dict) and r.get("id") is not None]
        if not ids:
            self._hint.setText(outsource_tab.NO_FILES_PICKED)
            return outsource_tab.NO_FILES_PICKED
        oid = int(self._final_order_id())

        def go(people: list) -> str:
            chosen = users if users is not None else (self._ask_outsourcers(people, self._outsource_last) if people else [])
            if chosen is None:
                return ""
            names = "、".join(self._outsource_names(chosen, people))
            return self._outsource_job(oid, lambda conn, _report: outsource_tab.move_in(
                conn, oid, ids, chosen, said_people=names), outsource_tab.TAB_NAME,
                busy=outsource_tab.MOVING_SAID,
                tail="" if (people or users is not None) else outsource_tab.NO_OUTSOURCERS)

        if users is not None:
            return go(list(self._outsourcers or []))
        return self._with_outsourcers(go)

    def move_out_of_outsource(self, rows: list[dict]) -> str:
        """「移出外协」：收回外协可见；外协资料改回未分类（回到「文件」页签）。"""
        from bll.store import outsource_tab

        why = self._outsource_gate()
        if why:
            self._hint.setText(why)
            return why
        ids = [int(r["id"]) for r in rows or () if isinstance(r, dict) and r.get("id") is not None]
        if not ids:
            self._hint.setText(outsource_tab.NO_FILES_PICKED)
            return outsource_tab.NO_FILES_PICKED
        oid = int(self._final_order_id())
        return self._outsource_job(oid, lambda conn, _report: outsource_tab.move_out(conn, oid, ids),
                                   outsource_tab.REMOVE_LABEL, busy=outsource_tab.MOVING_SAID)

    def _final_menu_extra(self, menu, rows: list[dict]) -> None:
        """「已制合同」页签那张表的右键：「发送到」（整理 / 两个核对框 / 明言AI）、「移到」（另一个文件夹 / 文件 = 改回未分类）、
        「录进 ERP」。这个岗位用不了的那几项根本不摆（2026-11-02）。"""
        # 录进 ERP（2026-11-18，`bll/erp_api`）：本厂资料有 ERP 地址、岗位用得了「录入 ERP」才摆；
        # 选中几份时先问合成一张录还是各录一张（2026-12-14，`push_finals_to_erp`）
        if self._erp_push_usable():
            from bll.widgets import erp_text

            act = menu.addAction(erp_text.PUSH_MENU, lambda: self.push_finals_to_erp(rows))
            act.setEnabled(bool(self._library_rows(rows)))
        self._add_send_actions(menu, rows)
        self._add_move_actions(menu, rows, here="final")

    @staticmethod
    def _erp_push_usable() -> bool:
        """「录进 ERP」摆不摆：本厂资料有 ERP 地址、岗位用得了「录入 ERP」。"""
        from bll.auth import features
        from bll.erp_web import configured_url

        return bool(configured_url()) and features.allowed("format.erp_entry")

    def erp_flow(self):
        """「录进 ERP」那一串（`activity/erp_push_flow.py`，整理页同一份）：一页一个，结果写提示条。"""
        flow = getattr(self, "_erp_flow", None)
        if flow is None:
            from activity.erp_push_flow import ErpPushFlow

            flow = self._erp_flow = ErpPushFlow(self, self._hint.setText)
        return flow

    def after_erp_push(self) -> None:
        """「录进 ERP」那一串录过一回（成了、或录到一半记下了号）：重列——文件夹上的几个订单号、「已制合同」那几行录到哪儿
        都换成库里现在的（2026-12-12 一个文件夹几份已制合同各录一次：再点「录进 ERP」列的是还没录的那几份）。
        ERP 里删掉的单刚清掉（2026-12-13 `erp_gone_check`）也走这一下；重列时不马上又去 ERP 核一遍（`mark`）。"""
        from activity import erp_gone_check

        erp_gone_check.mark(self._final_order_id())
        self.refresh()

    @staticmethod
    def _erp_open(row: dict) -> bool:
        """「已制合同」里这一份还要不要录（2026-12-12 一份一次）：还没录完、或录完了审核没走完（点了问「接着审核」）。
        行上没记录到哪儿（`erp_status`，`erp_entry.attach_states`）的当还要录——录不录那一串自己再核一遍。"""
        return str(row.get("erp_status") or "") != "done" or bool(row.get("erp_waiting"))

    def erp_push_order(self, oid: int, file_id=None, file_ids=None, merge=None) -> str:
        """明言AI「录进 ERP」（2026-11-18）：只录这一单「已制合同」里的合同（2026-11-20）——点名了一份就录它（不是已制合同里的
        不录），没点名用唯一一份还没录进 ERP 的（2026-12-12 一个文件夹几份已制合同各录一次），几份分不开、一份都没有照实说。
        `file_ids` 点名几份（2026-12-14）：`merge` 为真合成一张录、为假各录一张，没说不录、回一句让模型问用户。
        读 ERP、弹窗都交给 `erp_flow()`（人点了才录）。返回一句回给模型的话。
        几份都记着录过了：先到 ERP 里核那几张单还在不在（2026-12-13 `erp_gone_check`），ERP 里删了的清掉之后接着照文件夹那一行
        「录进 ERP」走（`push_folder_to_erp`）。"""
        from bll.widgets import erp_text

        if not self._erp_push_usable():
            return "没有录进 ERP：本厂资料里没有 ERP 地址，或这个岗位用不了录入 ERP"
        finals = [r for r in self._final_files if _as_id(r.get("id")) is not None]
        self.erp_flow().queue(None, [])
        many = [x for x in (file_ids if isinstance(file_ids, (list, tuple)) else ()) if x not in (None, "")]
        if file_id not in (None, "") and not isinstance(file_id, bool) and file_id not in many:
            many = [file_id, *many] if many else []
        if len(many) > 1:
            return self._erp_push_named(finals, many, merge)
        if many:
            file_id = many[0]
        if file_id not in (None, "") and not isinstance(file_id, bool):
            try:
                fid = int(file_id)
            except (TypeError, ValueError):
                return f"没有录进 ERP：文件编号「{file_id}」不是一个数"
            row = next((r for r in finals if _as_id(r.get("id")) == fid), None)
            if row is None:
                return (erp_text.NOT_FINAL if finals else erp_text.NO_FINAL).rstrip("。")
            said = self._erp_push_final([row])
            return said or "正在读 ERP，读完在订单助手卡上把对不上的一项一项问用户，最后一题用户点了「录进 ERP」才录"
        todo = [r for r in finals if self._erp_open(r)]
        if len(todo) == 1:
            said = self._erp_push_final(todo)
            which = "这一单的已制合同" if len(finals) == 1 else "这一单还没录进 ERP 的那一份已制合同"
            return said or f"正在读 ERP，读完在订单助手卡上把对不上的一项一项问用户，最后一题用户点了「录进 ERP」才录（用的是{which}）"
        if todo:
            ids = "、".join(f"#{r.get('id')}" for r in todo)
            return (f"没有录进 ERP：这一单有 {len(todo)} 份已制合同还没录进 ERP（{ids}），没点名录哪一份"
                    "（几份一起录要给 file_ids，并说合成一张录还是各录一张）")
        if finals:
            nos = list(dict.fromkeys(str(n) for r in finals for n in r.get("erp_nos") or [] if str(n or "").strip()))
            from activity import erp_gone_check

            if nos and erp_gone_check.usable():
                # 清掉了就照文件夹那一行的「录进 ERP」接着走（它从库里现读录到哪儿；页面重列可能还在后台）
                erp_gone_check.run(self, oid, then=lambda cleared, _ok: cleared and self.push_folder_to_erp(
                    erp_checked=True))
                return (f"这一单的已制合同都记着已经录进 ERP（{'、'.join(nos)}），正在到 ERP 里核这几张单还在不在："
                        "还在就不再录；ERP 里删掉了的，清掉订单号与录入状态之后接着读 ERP、在订单助手卡上问用户")
            return erp_text.already_pushed("、".join(nos)).rstrip("。")
        return erp_text.NO_FINAL.rstrip("。")

    def push_folder_to_erp(self, *, erp_checked: bool = False) -> str:
        """文件夹那一行的「录进 ERP」（2026-11-19）：只录这一单「已制合同」里的合同（2026-11-20 用户：「改成已制合同里面
        放了最终合同以后才能录入erp就行了」；存着的待录入单、审单详情里的合同草稿不再算）——只有一份就录它，几份就先问
        录哪一份，一份都没有说一句。读 ERP、弹「录进 ERP」那一窗都交给 `erp_flow()`（人点了才录）。返回中文一句话（也写进提示条）。

        2026-12-12 起一个文件夹几份已制合同各录一次（用户第 1 条：「一个订单文件夹可以对应几个 ERP 的订单号」）：列的只是
        还没录进 ERP 的那几份（录完了审核没走完的也列，点了问「接着审核」，`erp_entry.file_states`）；都录过了说一句（那几个号）。
        原先「这一单已经有订单号就不录」那一道换成「录成新单？」那一问（文件夹上有认不出是哪一份录出来的号时问），
        挑好那一份之后、取件读文件之前就问（`_erp_push_gate`）。
        一份都不用录了（都记着录过）：先到 ERP 里核那几张单还在不在（2026-12-13 `erp_gone_check`；`erp_checked` = 这一下已经核过），
        ERP 里删了的清掉之后再走一遍这一下。"""
        from bll.widgets import erp_text

        if not self._erp_push_usable():
            from bll.auth import features

            said = (features.hidden_said("format.erp_entry") + "。" if not features.allowed("format.erp_entry")
                    else erp_text.NO_ERP_URL)
            self._hint.setText(said)
            return said
        oid = self._final_order_id()
        if oid is None:
            return self._no_current("没有录进 ERP")
        if self._files_scope != oid or self._files_why:
            said = erp_text.FILES_NOT_READ
            self._hint.setText(said)
            return said
        finals = [r for r in self._final_files if _as_id(r.get("id")) is not None]
        if not finals:
            said = erp_text.NO_FINAL
            self._hint.setText(said)
            return said
        from bll import erp_entry
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"没有录进 ERP：{errtext.said(exc)}"
            self._hint.setText(said)
            return said
        try:
            # 现读一遍录到哪儿（「已制合同」那几行上记着的是进文件夹那一刻的，别的电脑可能刚录过）
            states = erp_entry.file_states(conn, oid, finals)
        finally:
            conn.close()

        def state(row) -> dict:
            return states.get(int(row["id"])) or {}

        todo = [r for r in finals if state(r).get("status") != "done" or state(r).get("approval")]
        if not todo:
            nos = list(dict.fromkeys(n for r in finals for n in state(r).get("numbers") or []))
            from activity import erp_gone_check

            if not erp_checked and nos and erp_gone_check.usable():
                said = erp_text.CHECKING_GONE
                self._hint.setText(said)
                # 核完再走一遍这一下：清掉了的接着录，还在的照旧说「已经录进 ERP 了」
                erp_gone_check.run(self, oid, then=lambda _cleared, _ok: self.push_folder_to_erp(erp_checked=True))
                return said
            said = erp_text.already_pushed("、".join(nos))
            self._hint.setText(said)
            return said
        # 能录的几份：这一单「已制合同」里还没录进 ERP 的每一份 (给人看的名字, 那几行)；合成一张录过、ERP 里有单的那几份
        # 只摆一项（2026-12-14：它们只许一起接着录 / 接着审）
        known = {int(r["id"]): r for r in self._library_rows(finals)}
        sources: list = []
        seen: set = set()
        for lib in self._library_rows(todo):
            fid = int(lib["id"])
            if fid in seen:
                continue
            rows = [lib] + [known[i] for i in state(lib).get("with") or [] if i in known and i != fid]
            seen |= {int(r["id"]) for r in rows}
            sources.append((erp_text.final_label("、".join(str(r.get("name") or "") for r in rows)), rows))
        if not sources:
            said = erp_text.NO_FINAL
            self._hint.setText(said)
            return said
        if len(sources) == 1:
            self.erp_flow().queue(None, [])
            said = self._erp_push_rows(sources[0][1])
        else:
            said = self._erp_push_pick(sources)
        return said if isinstance(said, str) and said else self._hint.text()

    def push_finals_to_erp(self, rows) -> str:
        """「已制合同」右键「录进 ERP…」：选中一份录它；选中几份先问合成一张录还是各录一张（2026-12-14），选中的那几份先勾上
        （人自己选的）。返回中文一句。"""
        from bll.widgets import erp_text

        lib = self._library_rows(rows)
        self.erp_flow().queue(None, [])
        if len(lib) <= 1:
            return self._erp_push_final(rows)
        sources = [(erp_text.final_label(str(r.get("name") or "")), [r]) for r in lib]
        return self._erp_push_pick(sources, checked=range(len(sources)))

    def _erp_push_named(self, finals: list, ids, merge) -> str:
        """明言AI 点名了几份（2026-12-14）：都得是这一单已制合同里的；`merge` 为真合成一张、为假各录一张、没说不录。"""
        from bll.widgets import erp_text

        by_id = {_as_id(r.get("id")): r for r in finals}
        rows: list = []
        for raw in ids:
            try:
                fid = int(raw)
            except (TypeError, ValueError):
                return f"没有录进 ERP：文件编号「{raw}」不是一个数"
            if fid not in by_id:
                return (erp_text.NOT_FINAL if finals else erp_text.NO_FINAL).rstrip("。") + f"（#{fid}）"
            if by_id[fid] not in rows:
                rows.append(by_id[fid])
        if merge is None or (isinstance(merge, str) and not merge.strip()):
            return "没有录进 ERP：点名了几份，没说合成一张录还是各录一张"
        merge = merge if isinstance(merge, bool) else str(merge).strip().lower() in ("1", "true", "yes", "是")
        lib = self._library_rows(rows)
        if merge:
            said = self._erp_push_rows(lib)
        else:
            said = self._erp_push_each([[r] for r in lib])
        return said or "正在读 ERP，读完在订单助手卡上把对不上的一项一项问用户，最后一题用户点了「录进 ERP」才录"

    def _erp_push_pick(self, sources: list, *, checked=()) -> str:
        """几份能录：问录哪几份、怎么录（`ErpFinalsDialog`）。合成一张：勾的几项的那几份一起录；各录一张：一项录完接着下一项
        （`ErpPushFlow.queue`，录成了才接着录）。取消说一句。"""
        from bll.widgets import erp_text
        from ui.widgets.erp_finals_dialog import MERGE

        got = self._ask_erp_sources([label for label, _rows in sources], checked)
        if got is None:
            return self._say_now(erp_text.NOT_PICKED)
        picks, mode = got
        chosen = [sources[i][1] for i in picks if 0 <= i < len(sources)]
        if not chosen:
            return self._say_now(erp_text.NOT_PICKED)
        if mode == MERGE and len(chosen) > 1:
            rows = list({int(r["id"]): r for group in chosen for r in group}.values())
            self.erp_flow().queue(None, [])
            return self._erp_push_rows(rows)
        return self._erp_push_each(chosen)

    def _erp_push_each(self, groups: list) -> str:
        """各录一张：第一项现在录，后几项排进 `ErpPushFlow.queue`（这一项录成了接着下一项）。"""
        runs = [([int(r["id"]) for r in rows], (lambda rows=rows: self._erp_push_rows(rows))) for rows in groups if rows]
        if not runs:
            return ""
        self.erp_flow().queue(runs[0][0], runs[1:])
        return runs[0][1]()

    def _erp_push_rows(self, rows: list) -> str:
        """一项：一份照原来那条路录，几份合成一张录（`_erp_push_merged`）。"""
        return self._erp_push_final(rows) if len(self._library_rows(rows)) <= 1 else self._erp_push_merged(rows)

    def _ask_erp_sources(self, labels: list[str], checked=()) -> tuple[list[int], str] | None:
        """几项都能录：问录哪几项、合成一张还是各录一张。返回 (勾了第几项, 怎么录)；取消 / 离屏（`_exec_dialogs=False`）回 None。"""
        if not self._exec_dialogs:
            return None
        from ui.widgets.erp_finals_dialog import ErpFinalsDialog

        dlg = ErpFinalsDialog(labels, checked=checked, parent=self.dialog_parent())
        try:
            if int(dlg.exec()) != 1 or not dlg.mode():
                return None
            return dlg.picked(), dlg.mode()
        finally:
            dlg.deleteLater()

    def _ask_erp_source(self, labels: list[str]) -> int | None:
        """几份都能录：问录哪一份。返回第几份；取消 / 离屏（`_exec_dialogs=False`）回 None。"""
        if not self._exec_dialogs:
            return None
        from bll.widgets import erp_text
        from ui.widgets.brain.choice_dialog import ChoiceDialog

        got = ChoiceDialog.choose(self, erp_text.PICK_TITLE, list(enumerate(labels)))
        if got is None or got is ChoiceDialog.CLEAR:
            return None
        return int(got)

    def _erp_push_gate(self, oid: int, fid, name: str, numbered_ok: bool, again, *, erp_checked: bool = False,
                       recheck=None) -> str | None:
        """取回、读那份已制合同之前（扫描件要问视觉模型、还要逐行核对明细）就能定的几样（2026-12-12 复核）：这一份录完了审核
        没走完 → 直接问「接着审核？」（接着审用不上那份合同）；录完了 → 说一句、不录；文件夹上有认不出是哪一份录出来的号、
        又没问过 → 先问「录成新单？」（点了 `again()` 接着取件读、不再问）。交回 None = 接着取件读；交回一个字串 = 这一下就到这儿
        （空串是正在问人）。打不开库的不拦（取件那一步自己会说），`ErpPushFlow._read_erp` 照旧兜底再核一遍。
        录完了 / 审核没走完的：先到 ERP 里核那几张单还在不在（2026-12-13 `erp_gone_check`；`erp_checked` 为假才核），核完叫
        `recheck()` 再过一遍这道门——ERP 里删掉了的已经清掉、接着照新单录，还在的照原来说。"""
        from bll import erp_entry
        from bll.store import db

        try:
            conn = db.connect()
        except OSError:
            return None
        try:
            saved = erp_entry.load(conn, oid, file_id=fid) or {}
            pending = erp_entry.approval_pending(saved)
            done_nos = erp_entry.entry_numbers(saved) if saved.get("status") == "done" else None
            left = [] if numbered_ok or pending or done_nos is not None else erp_entry.unaccounted_numbers(conn, oid)
        finally:
            conn.close()
        if (pending or done_nos is not None) and not erp_checked and callable(recheck):
            from activity import erp_gone_check
            from bll.widgets import erp_text

            if erp_gone_check.usable():
                self._hint.setText(erp_text.CHECKING_GONE)
                erp_gone_check.run(self, oid, file_id=fid, then=lambda _cleared, _ok: recheck())
                return ""
        if pending:
            self.erp_flow().resume_approval(oid, fid, pending)
            return ""
        if done_nos is not None:
            said = erp_entry.pushed_said(name or str(saved.get("source_file") or ""), done_nos)
            self._hint.setText(said)
            return said
        if left:
            self.erp_flow().ask_new_order(oid, left, name, again)
            return ""
        return None

    def _erp_push_final(self, rows: list[dict], *, numbered_ok: bool = False, erp_checked: bool = False) -> str:
        """「已制合同」右键「录进 ERP…」：员工开好的那份合同取回本机、在后台读成待录入单（`bll/erp_api/from_contract`），
        交给 `ErpPushFlow`。录进的是这个文件夹那一单（不在文件夹里就没有当前单、不起）。
        取件之前先过 `_erp_push_gate`（接着审核、录过了、「录成新单？」那一问都在取件读文件之前，2026-12-12 复核）；
        `numbered_ok`：那一问人已经点了「录成新单」；`erp_checked`：这一份记着录过的那几张单刚到 ERP 里核过（2026-12-13）。"""
        from activity.file_fetch import fetch_then

        lib = self._library_rows(rows)
        if len(lib) != 1:
            self._hint.setText("一次录一份已制合同。")
            return self._hint.text()
        oid = self.current_order_id()
        if oid is None:
            self._hint.setText("没有当前单，没有录进 ERP。")
            return self._hint.text()
        name = str(lib[0].get("name") or "")
        fid = lib[0]["id"]
        gated = self._erp_push_gate(oid, fid, name, numbered_ok,
                                    lambda: self._erp_push_final(rows, numbered_ok=True, erp_checked=erp_checked),
                                    erp_checked=erp_checked,
                                    recheck=lambda: self._erp_push_final(rows, numbered_ok=numbered_ok, erp_checked=True))
        if gated is not None:
            return gated

        def prepare(path: str):
            from bll.erp_api.from_contract import read_final

            return read_final(path, name)

        def ready(_path: str, _note: str, extra) -> str:
            draft, why = getattr(extra, "draft", None), getattr(extra, "why", "") or "这份合同读不出来。"
            choices = getattr(extra, "choices", None) or []
            if choices:
                # 压缩包里不止一份读得出的合同（2026-12-12）：录哪一份由人挑，同几份已制合同时那一问
                from bll.widgets import erp_text

                pick = self._ask_erp_source([label for label, _draft in choices])
                if pick is None:
                    return erp_text.NOT_PICKED
                draft = choices[pick][1]
            if draft is None:
                return why
            # 不是这一单已制合同里的一份，那一串照实说、不录
            self.erp_flow().start(oid, draft, final_id=fid, numbered_ok=numbered_ok)
            return ""

        return fetch_then(self, {"id": lib[0]["id"]}, ready, say=self._hint.setText, name=name, prepare=prepare)

    def _erp_push_merged(self, rows: list[dict], *, numbered_ok: bool = False, erp_checked: bool = False) -> str:
        """几份已制合同合成一张录进 ERP（2026-12-14 用户：「已制合同里面只读取一份文件用于录入erp是不合理的，有时需要录入多份」，
        拍板挑几份时人定合成一张还是各录一张）。
        先核这几份能不能合（`erp_entry.plan_group`：都在已制合同里、没有一份另录出过单；单独录到一半的那一份排第一、接着录那一张），
        再过 `_erp_push_gate`（录过了、接着审核、录成新单？都在取件之前问，同一份时那一道）；然后在后台一份一份取回、宽松地读
        （`read_final(partial=True)`：合同那一份可以只有抬头、明细那一份可以只有逐片），合成一张（`merge_parts`）。
        回到界面线程：表头几份写得不一样的一格一格问人（两边都摆、一个都不预选，取消就不录）；合起来内容不全照实说、不录；
        齐了交给 `ErpPushFlow.start`（待录入单带 `final_ids`，存、录、审都记在第一份那一行）。返回中文一句。"""
        from activity import file_fetch, upload_tasks
        from bll import erp_entry
        from bll.store import db

        lib = self._library_rows(rows)
        oid = self.current_order_id()
        if oid is None:
            return self._say_now("没有当前单，没有录进 ERP。")
        try:
            conn = db.connect()
        except OSError as exc:
            return self._say_now(f"没有录进 ERP：{errtext.said(exc)}")
        try:
            order, problem = erp_entry.plan_group(conn, oid, [r["id"] for r in lib])
        finally:
            conn.close()
        if problem:
            return self._say_now(problem)
        by_id = {int(r["id"]): r for r in lib}
        lib = [by_id[i] for i in order if i in by_id]
        names = [str(r.get("name") or "") for r in lib]
        joined = "、".join(n for n in names if n)
        gated = self._erp_push_gate(oid, order[0], joined, numbered_ok,
                                    lambda: self._erp_push_merged(rows, numbered_ok=True, erp_checked=erp_checked),
                                    erp_checked=erp_checked,
                                    recheck=lambda: self._erp_push_merged(rows, numbered_ok=numbered_ok, erp_checked=True))
        if gated is not None:
            return gated

        def job(conn, report):
            from bll.erp_api import from_contract
            from bll.store import blobs

            parts: list = []
            for row, name in zip(lib, names):
                fn = blobs.materialize                 # 调用那一刻才取，用例 monkeypatch 得进来
                path, note = fn(conn, {"id": int(row["id"])}, **upload_tasks.progress_kwargs(fn, report, name))
                if not path:
                    return None, str(note or "") or f"「{name}」已经不在了，没有录进 ERP。", False
                got = from_contract.read_final(str(path), name, partial=True)
                if got.choices:
                    parts.extend(got.choices)          # 压缩包里几份读得出的合同：合成一张时都算进来
                elif got.draft is None:
                    return None, got.why or f"「{name}」读不出来，没有录进 ERP。", False
                else:
                    parts.append((name, got.draft))
            return from_contract.merge_parts(parts), "", True

        outcome: list[str] = []

        def on_done(merged, said, ok):
            outcome.append(self._merged_ready(oid, order, joined, merged, said, ok, numbered_ok))

        upload_tasks.run_task(self, job, label=file_fetch.LABEL, on_done=on_done)
        if outcome:                                    # 当场跑完了（SYNC）
            return outcome[0]
        return self._say_now(f"正在取回「{joined}」……")

    def _merged_ready(self, oid: int, order: list, joined: str, merged, said: str, ok, numbered_ok: bool) -> str:
        """几份读完、合成一张之后（界面线程）：表头对不上的问人、内容不全照实说，齐了起录。返回中文一句（起录了是空串）。"""
        from activity import file_fetch
        from bll.erp_api import from_contract
        from bll.widgets import erp_text

        if file_fetch.quitting():
            return ""
        draft = getattr(merged, "draft", None) if ok is True else None
        if not isinstance(draft, dict):
            text = file_fetch.plain_failure(said, file_fetch.LABEL, "取文件") if isinstance(merged, list) else str(said or "")
            return self._say_now(text or f"「{joined}」没读出东西，没有录进 ERP。")
        draft = dict(draft)
        for key, label, options in getattr(merged, "conflicts", None) or []:
            value = self._ask_head_pick(label, options)
            if value is None:
                return self._say_now(erp_text.NOT_PICKED)
            draft[key] = value
        missing = from_contract.merged_problems(draft)
        if missing:
            return self._say_now(from_contract.content_said(joined, missing))
        draft["final_ids"] = [int(i) for i in order]
        self.erp_flow().start(oid, draft, final_id=int(order[0]), numbered_ok=numbered_ok)
        return ""

    def _ask_head_pick(self, label: str, options) -> str | None:
        """几份合成一张时表头那一格几份写得不一样：问用哪一个（一个都不预选）。取消 / 离屏回 None。"""
        if not self._exec_dialogs:
            return None
        from bll.widgets import erp_text
        from ui.widgets.brain.choice_dialog import ChoiceDialog

        opts = [(value, erp_text.head_pick_option(value, names)) for value, names in options or ()]
        got = ChoiceDialog.choose(self, erp_text.PUSH_TITLE, opts, prompt=erp_text.head_pick_question(label))
        if got is None or got is ChoiceDialog.CLEAR:
            return None
        return str(got)

    def _add_send_actions(self, menu, rows: list[dict]) -> None:
        """文件右键「发送到」子菜单（2026-12-07 用户第 9 条：「重要的是能在应用里来回转」）：整理 / 核对框 1 / 核对框 2 /
        明言AI（名字在 `folder_text.SEND_TARGETS`，网页版同一份）。整理要用得了整理页、核对要用得了核对页、明言AI 要用得了
        明言AI，用不了的那一项根本不摆；一份都没有库里编号的灰着（铁律 12 不说为什么）。"""
        from bll.auth import features

        usable_page = {"format": self._feat.ok("format"), "check1": self._feat.ok("check"),
                       "check2": self._feat.ok("check"), "chat": features.allowed("chat")}
        targets = [(key, name) for key, name in folder_text.SEND_TARGETS if usable_page.get(key)]
        if not targets:
            return
        menu.addSeparator()
        sub = menu.addMenu(folder_text.SEND_TO)
        usable = bool(self._library_rows(rows))

        def sender(key: str):
            if key == "chat":
                return lambda: self.send_files_to_ai(rows)
            if key == "format":
                return lambda: self.send_files_to("format", rows)
            return lambda: self.send_files_to("check", rows, box=int(key[-1]))

        for key, name in targets:
            act = sub.addAction(name, sender(key))
            act.setEnabled(usable)

    def _add_move_actions(self, menu, rows: list[dict], *, here: str) -> None:
        """文件右键「移到」子菜单（2026-12-07 第 9 条）：另一个文件夹（挑一单）、「文件」页签里的挪进已制合同、「已制合同」页签里的
        挪回文件（改回未分类）。`here` = 这张表在哪个页签（files / final）。用不了的那一项根本不摆。"""
        items = []
        if self._feat.ok("orders.edit"):
            items.append((folder_text.MOVE_OTHER_FOLDER, lambda: self.move_files_to_folder(rows)))
        if self._feat.ok("orders.final"):
            if here == "files" and self._folder_key is not None:
                items.append((folder_text.MOVE_FINAL, lambda: self.mark_final_contracts(rows)))
            elif here == "final":
                items.append((folder_text.MOVE_FILES, lambda: self.unmark_final_contracts(rows)))
        # 外协（2026-12-07 第 8 条）：「文件」页签里的挪进「外协」、「外协」页签里的移出（回到「文件」）；要「外发给外协」
        if self._feat.ok("orders.outsource") and self._can_share_out():
            if here == "files" and self._folder_key is not None:
                items.append((folder_text.MOVE_OUTSOURCE, lambda: self.move_into_outsource(rows)))
            elif here == "outsource":
                items.append((folder_text.MOVE_FILES, lambda: self.move_out_of_outsource(rows)))
        if not items:
            return
        sub = menu.addMenu(folder_text.MOVE_TO)
        picked = [r for r in rows or () if isinstance(r, dict) and r.get("id") is not None]
        for name, fn in items:
            act = sub.addAction(name, fn)
            act.setEnabled(bool(picked))

    def move_files_to_folder(self, rows) -> str:
        """「移到 ▸ 另一个文件夹…」：挑一单（带搜索的那扇窗，当前这一单先高亮），把这几份连同它们解析出来的东西挂过去
        （`order_ops.bind_files`，记更改记录）。返回中文一句话。"""
        ids = [int(r["id"]) for r in rows or () if isinstance(r, dict) and r.get("id") is not None]
        if not ids:
            said = "没有选中文件。"
            self._hint.setText(said)
            return said
        if self._feat.off("orders.edit"):
            said = self._feat.said("orders.edit")
            self._hint.setText(said)
            return said
        from activity import upload_tasks

        def job(conn, _report):
            from bll.store import order_ops

            # 全部看得见的单（不照检索栏筛过的那一层列表：人可能是搜着进来的，列表里只剩几单）
            return order_ops.orders_for_selector(conn, []), "", True

        outcome: list[str] = []

        def on_done(orders, said, ok):
            if not ok:
                outcome.append(self._say_now(folder_text.orders_unavailable(str(said or "").strip())))
                return
            target = self._ask_move_target(list(orders or ()))
            if target is None:
                return
            if target == self._folder_key:
                outcome.append(self._say_now(folder_text.MOVED_NOWHERE))
                return
            outcome.append(self.bind_files_to(target, ids))

        upload_tasks.run_task(self, job, label="正在列订单文件夹", on_done=on_done, transfer=False, ask_on_quit=False)
        return outcome[0] if outcome else ""

    def _say_now(self, said: str) -> str:
        self._hint.setText(said)
        return said

    def _ask_move_target(self, orders: list) -> int | None:
        """「移到另一个文件夹」挑哪一单（当前这一单先高亮）。取消 / 离屏用例回 None。"""
        orders = [o for o in orders or () if isinstance(o, dict) and _as_id(o.get("id")) is not None]
        if not orders:
            self._hint.setText("库里没有订单。")
            return None
        if not self._exec_dialogs:
            return None
        from ui.widgets.order_picker_dialog import OrderPickerDialog

        dlg = OrderPickerDialog(orders, self.dialog_parent(), title=folder_text.MOVE_TITLE,
                                confirm_text=folder_text.MOVE_CONFIRM, current_id=self._folder_key)
        try:
            if not dlg.exec():
                return None
            return _as_id((dlg.chosen() or {}).get("id"))
        finally:
            dlg.deleteLater()

    def send_files_to_ai(self, rows) -> str:
        """「发送到 ▸ 明言AI」：这几份交给右半边的明言AI（库里有编号，不再登记一遍），记成这一回放进来的文件。
        开 AI 栏那一步归壳层（`ai_files_handler`，主窗口注入）。返回中文一句话。"""
        picked = self._library_rows(rows)
        if not picked:
            said = "选中的文件没有库里的编号，没有交给明言AI。"
            self._hint.setText(said)
            return said
        handler = getattr(self, "ai_files_handler", None)
        if not callable(handler):
            said = "这里打不开明言AI，没有交过去。"
            self._hint.setText(said)
            return said
        said = str(handler(picked, []) or "")
        if said:
            self._hint.setText(said)
        return said

    def _fill_final(self, rows: list[dict]) -> None:
        """「已制合同」页签那张表（四列）与它旁边那句数（「共 N 份」/「没有已制合同」）。"""
        files = [self._shown_file(f) for f in (rows or [])]
        self._final_files = files
        table = self._final_table
        table.setRowCount(len(files))
        for r, f in enumerate(files):
            values = card_text.file_values(f)
            for c, k in enumerate(_FINAL_VALUE_INDEXES):
                item = QTableWidgetItem(str(values[k]))
                if c == 0:
                    item_data_tip(item, history_cloud(f))
                table.setItem(r, c, item)
        table.fit_columns()
        self._final_note.setText(folder_text.final_note(len(files)))
        # 有一份记着 ERP 单号：后台核它们在 ERP 里还在不在（ERP 里删了的，号与录入状态清掉，2026-12-13 `erp_gone_check`）
        from activity import erp_gone_check

        erp_gone_check.schedule(self, self._final_order_id(), rows)

    def _clear_final(self) -> None:
        self._final_files = []
        self._final_table.setRowCount(0)
        self._final_note.setText("")

    def _final_order_id(self):
        """放进哪一单：开着的那一单的文件夹，否则当前单。"""
        return self._folder_key if isinstance(self._folder_key, int) else self.current_order_id()

    def _pick_final_contracts(self) -> None:
        """「放入已制合同」：从电脑上选几份，放进这一单专门那一格。"""
        if self._feat.off("orders.final"):
            self._hint.setText(self._feat.said("orders.final"))
            return
        if self._final_order_id() is None:
            self._no_current("已制合同没放进去")
            return
        if not self._exec_dialogs:
            return
        from PySide6.QtWidgets import QFileDialog

        paths, _flt = QFileDialog.getOpenFileNames(self, "选择已制合同", self._last_import_dir, _FINAL_FILTER)
        if not paths:
            self._hint.setText("没有选择文件。")
            return
        self._last_import_dir = str(Path(paths[0]).parent)
        self.import_final_contracts(paths)

    def import_final_contracts(self, paths: list[str]) -> str:
        """把几份本机文件放进这一单的「已制合同」：登记档案（不解析）+ 上云 + 单据类型记成 `contract_final`。
        跑在后台（同导入）；回来刷新、叫收件箱重算这一单（卡片换成「完单」）。返回中文一句。

        **不走 `import_paths`**：那条路会把 .xls 合同解析进合同表、当成客户资料来核——成品合同是厂里自己开的，
        不该进任何解析表（那是客户资料的事）。（2026-10-23 之前那条路还会按合同上的合同号另立一单。）"""
        from activity import upload_tasks

        if self._feat.off("orders.final"):
            said = self._feat.said("orders.final")
            self._hint.setText(said)
            return said
        oid = self._final_order_id()
        if oid is None:
            return self._no_current("已制合同没放进去")
        paths = [str(p) for p in (paths or []) if str(p).strip()]
        if not paths:
            said = "没有要放进去的文件。"
            self._hint.setText(said)
            return said
        customer = self._order_customer.get(oid, "") or self.current_customer()
        outcome: list = []

        def job(conn, report):
            return folder_actions.put_final_contracts(conn, paths, oid, customer, report)

        def on_done(_payload, said, _ok):
            outcome.append(said)
            self._after_final_import(oid, said)

        upload_tasks.run_task(self, job, label=_FINAL_IMPORT_LABEL, on_done=on_done)
        if outcome:
            return outcome[0]
        said = f"正在放入已制合同 {len(paths)} 份。"
        self._hint.setText(said)
        return said

    def _after_final_import(self, oid: int, said: str) -> None:
        """放进去之后（界面线程）：重列这一单、卡片与页签按「完单」重算、通知阶段。没成也走这里（原因在 `said` 里）。"""
        self.refresh()
        self._hint.setText(said)
        if isinstance(self._folder_key, int) and self._folder_key == oid:
            self._folder_tabs.setCurrentIndex(_FOLDER_TABS.index("final"))
        self._inbox.recheck(oid)
        self.notify_stage_changed()
        self.folder_state_changed.emit(int(oid))     # 订单助手：已制合同里多了一份（2026-12-09）

    def mark_final_contracts(self, rows: list[dict]) -> str:
        """「文件」页签里选中的几份改成已制合同（右键「放进已制合同」）：只改单据类型，文件本身不动。"""
        from bll.store.customer_overview import FINAL_CONTRACT_KIND

        if self._feat.off("orders.final"):
            said = self._feat.said("orders.final")
            self._hint.setText(said)
            return said
        said = self._change_doc_kind(rows, kind=FINAL_CONTRACT_KIND)
        oid = self._final_order_id()
        if oid is not None and rows:
            self._inbox.recheck(oid)
            self.notify_stage_changed()
        return said

    def unmark_final_contracts(self, rows: list[dict]) -> str:
        """从「已制合同」里移出（改回未分类）：文件留在这一单的文件夹里，由人再定它是什么。"""
        if self._feat.off("orders.final"):
            said = self._feat.said("orders.final")
            self._hint.setText(said)
            return said
        said = self._change_doc_kind(rows, kind="unknown")
        oid = self._final_order_id()
        if oid is not None and rows:
            self._inbox.recheck(oid)
            self.notify_stage_changed()
        return said

    def _build_summary_tab(self) -> QWidget:
        """订单概况（2026-09-07）：这一单的关键事实一屏看完；范围视图里看当前客户 / 检索范围的汇总。

        2026-09-24 起「对这一单做的事」几颗按钮挂在这里（原先在检索栏第四行）：客户资料 / 填（改）订单号 /
        删除订单——人在看这一单的概况时，最可能想做的就是这几件。2026-10-23「填单据号」那颗删了（单据号弃用）。
        """
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 8, 0, 0)
        col.setSpacing(8)
        self._summary_title = NoteLine("")
        self._summary_title.setObjectName("summaryTitle")
        col.addWidget(self._summary_title)
        self._summary = QLabel("")
        self._summary.setObjectName("summaryText")
        self._summary.setProperty("class", "infoText")
        self._summary.setWordWrap(True)
        self._summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._summary.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        # 概况那一大段套一层滚动区（2026-11-17）：折行的长标签自己要 260 多高，原先它的下限一路加到主窗口上——
        # 进一个文件夹主窗口就不许矮过 763，屏幕放不下，各页底下那截落到屏幕外面。窗口够高时照旧整段摆开
        from PySide6.QtWidgets import QFrame, QScrollArea

        scroll = QScrollArea()
        scroll.setObjectName("summaryScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self._summary)
        col.addWidget(scroll, stretch=1)

        # 客户资料（2026-09-05 用户第 4 条「录入客户信息」）：看 / 录 / 改联系人、电话、地址、开户行…
        # 2026-09-26 起是图标键（人像）；悬停与读屏名就是「客户资料」
        self._customer_btn = IconButton("user", "客户资料")
        self._customer_btn.clicked.connect(self.customer_profile_dialog)
        # 订单号（2026-10-23 只用订单号）：ERP 里开了单、拿到 JX 号就在这里填上，填错了照样能改、能清掉；
        # 名下资料不动（`order_ops.set_order_no`）。这一单有号时键上写「改订单号」，没有写「填订单号」（`_sync_order_buttons`）
        self._rename_order_btn = QPushButton(_FILL_NO_LABEL)
        set_btn_role(self._rename_order_btn, "ghost")
        self._rename_order_btn.clicked.connect(lambda: self.rename_current_order())
        self._del_order_btn = QPushButton("删除订单")
        set_btn_role(self._del_order_btn, "ghost")
        self._del_order_btn.clicked.connect(self.delete_current_order)
        # 状态那一格 2026-10-12 加的「状态」下拉 2026-10-24 拿掉了：状态按阶段重做之后人能手改的只有「信息收集完全」
        # （文件夹那一行的大键）与右键「改状态」里的「信息收集中」，其余由收件箱自动标；概况里只剩「状态：」那一行数据
        actions = QHBoxLayout()
        actions.setSpacing(6)
        # 每颗按自己的 sizeHint 定最小宽，布局再挤也不许裁字（2026-09-15 八颗挤一排被裁成「客户资」那回）
        for b in (self._customer_btn, self._rename_order_btn, self._del_order_btn):
            b.setMinimumWidth(b.sizeHint().width())
            actions.addWidget(b)
        actions.addStretch()
        col.addLayout(actions)
        return page

    def _sync_status_widgets(self, order: dict | None) -> None:
        """文件夹那一行的「信息收集完全」键跟着这一单的状态亮 / 灰：有当前单且还没标成「信息收集完全」才能按
        （信息收集中 / 信息补充中 / 信息N次补充完成都能按——后两种正是要人再标一次的）。没有当前单灰着。"""
        btn = getattr(self, "_complete_btn", None)
        if btn is None:
            return
        code = str((order or {}).get("status") or "")
        #: 这颗键改的是哪一单（就是概况摆的这一单，不另猜）
        self._status_subject = _as_id((order or {}).get("id")) if order else None
        btn.setEnabled(self._status_subject is not None and card_text.canonical_status(code) != "complete")

    def _sync_private_btn(self, order: dict | None, counts) -> None:
        """「改成不公开 / 改成公开」那一颗（2026-12-08）：在一单的文件夹里、这个人能改的时候才摆，字照这一单现在公开不公开写。"""
        btn = getattr(self, "_private_btn", None)
        if btn is None:
            return
        privacy = (counts or {}).get("privacy") if isinstance(counts, dict) else None
        oid = _as_id((order or {}).get("id")) if order else None
        #: 这颗键改的是哪一单、改成什么（不另猜：就是概况摆的这一单）
        self._private_subject = (oid, not bool(privacy.get("private"))) if oid is not None and privacy else None
        show = bool(self._private_subject) and bool(privacy.get("can_toggle"))
        if show:
            btn.setText(folder_text.SET_PUBLIC if privacy.get("private") else folder_text.SET_PRIVATE)
        btn.setVisible(show)

    def toggle_private(self) -> str:
        """文件夹那一行「改成不公开 / 改成公开」：改眼前这一单（判据在 `order_private.set_private`）。返回中文结果（也写进提示条）。"""
        from bll.auth import limits
        from bll.store import db, order_private

        subject = getattr(self, "_private_subject", None)
        if not subject:
            said = "没有打开哪一单的文件夹。"
            self._hint.setText(said)
            return said
        oid, to_private = subject
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，没有改成：{errtext.said(exc)}"
            self._hint.setText(said)
            return said
        try:
            said = order_private.set_private(conn, oid, to_private, limits.username_of())
        except ValueError as exc:
            said = errtext.said(exc)
        finally:
            conn.close()
        self.refresh()
        self._hint.setText(said)
        self.notify_stage_changed()          # 首页那份文件夹列表跟着重列（卡片上的「不公开」）
        return said

    def _mark_complete(self) -> None:
        """人按了「信息收集完全」：改当前单（判据在 `order_ops.set_status`，顺手记基线）。"""
        oid = getattr(self, "_status_subject", None)
        if oid is None:
            return
        self.set_order_status([oid], "complete")

    def _build_log_tab(self) -> QWidget:
        """更改记录（2026-09-07）：change_log 表按这一单 / 当前范围倒序列出；只看不改。"""
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 8, 0, 0)
        col.setSpacing(8)
        self._log_note = NoteLine("")
        self._log_note.setObjectName("logNote")
        col.addWidget(self._log_note)
        # 更改记录也照「详细信息」那一套摆（DetailsTable 自己 mark_table；没有关键列，各列封 320、最后一列拉伸）
        self._log_table = DetailsTable(0, len(_LOG_COLUMNS))
        self._log_table.setHorizontalHeaderLabels(_LOG_COLUMNS)
        self._log_table.verticalHeader().setVisible(False)
        self._log_table.setAlternatingRowColors(True)
        self._log_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._log_table.horizontalHeader().setStretchLastSection(True)
        self._log_rows: list[dict] = []
        self._log_menu = install_row_menu(
            self._log_table, kind="change_log", label="变更",
            row_getter=lambda i: self._log_rows[i] if 0 <= i < len(self._log_rows) else None,
            on_result=self._hint_later)
        self._log_menu.ask_ai.connect(self.ask_ai)
        col.addWidget(self._log_table, stretch=1)
        return page

    def _build_inbox_tab(self) -> QWidget:
        """AI 收件箱（2026-09-28）：这一单的资料齐不齐、哪些能推断、工厂能不能做。控件只摆，事在下面
        「AI 收件箱」那一段办（补答写 `bll/inbox/answers`、重算交 `InboxBoard`）。"""
        panel = InboxPanel()
        panel.fill_requested.connect(self._inbox_fill)
        panel.confirm_requested.connect(self._inbox_confirm)
        panel.clear_requested.connect(self._inbox_clear)
        panel.open_file_requested.connect(self._inbox_open_file)
        panel.read_requested.connect(lambda: self._inbox_recheck(include_old=True))
        panel.recheck_requested.connect(self._inbox_recheck)
        panel.stop_requested.connect(self._inbox.stop)
        panel.said.connect(self._on_inbox_said)        # 提示条建在页签之后，调用时再找它
        # 「不算缺」与收件规则（2026-10-04）：小窗要的数据由这一页备（`_inbox_excuse_context`），选完交回来写
        panel.excuse_context = self._inbox_excuse_context
        panel.excuse_requested.connect(self._inbox_excuse)
        panel.unexcuse_requested.connect(self._inbox_unwaive)
        panel.ask_requested.connect(self._inbox_ask)
        panel.unask_requested.connect(self._inbox_unask)
        panel.rules_requested.connect(self._inbox_open_rules)
        panel.items_requested.connect(self._inbox_open_items)
        # 一句话写规则（2026-10-18，`bll/inbox/plain`）：翻译在后台，人点「存」才写
        panel.say_requested.connect(self._inbox_say)
        panel.say_confirmed.connect(self._inbox_say_commit)
        # 直接勾（2026-10-21）：「是」那扇小窗里填的几项一次记下
        panel.answers_requested.connect(self._inbox_fill_many)
        # 逐片、逐层选钢化（2026-12-07 用户第 12 条）：「逐片…」那扇窗保存的一次记下（`actions.save_temper`）
        panel.temper_requested.connect(self._inbox_save_temper)
        # 合同草稿那一行 2026-11-21 并进了「文件」页签下面的合同预览（用户：「并进预览、删掉那一行」）
        self._inbox_panel = panel
        self._inbox.changed.connect(self._on_inbox_changed)
        self._inbox.status_changed.connect(self._on_order_status_changed)
        self._inbox.all_changed.connect(self._on_inbox_all_changed)
        self._inbox.busy_changed.connect(panel.set_busy)
        self._inbox.failed.connect(self._on_inbox_failed)
        return panel

    def _build_files_tab(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 8, 0, 0)
        col.setSpacing(8)

        # 按钮一行（2026-09-07 曾因「半屏时一行八颗挤不下、文字被裁」拆成两行；2026-09-26 起除「预览」都是图标键，
        # 2026-11-17 并回一行）：先「看与找」、后「改与删」；每颗按钮不许被压到比自身文字还窄
        bar = QHBoxLayout()
        preview = QPushButton("预览")
        set_btn_role(preview, "primary")
        preview.clicked.connect(lambda: self._preview_file(self._selected_file()))
        bar.addWidget(preview)
        # 「预览」留着字（它是这一排的主键），其余五颗 2026-09-26 起是图标键；
        # 2026-09-28 起悬停与读屏名就是原来那几个字（铁律 12），不接说明
        open_btn = IconButton("open-external", "用电脑程序打开")
        open_btn.clicked.connect(lambda: self._open_file_row(self._selected_file()))
        bar.addWidget(open_btn)
        # 「打开所在订单文件夹」2026-09-15 删（所有链接本地盘的接口全都弃用）：它把人带去看
        # 本机归档目录或 cache/blobs/ 里的一份缓存；预览 / 用电脑程序打开 / 同步到云端三条正路都在
        bind = IconButton("link", "归到订单")
        bind.clicked.connect(self.bind_selected_files_to_order)
        bar.addWidget(bind)
        # 2026-11-17 起六颗并回一行（五颗早就是图标键，一行 300 来像素，半屏也放得下）：原先两行多占的那一截
        # 加到页面下限上，进一个文件夹主窗口就高过 1366×768 的屏幕（用户报「列表被遮挡、只露出一两行」）
        kind_btn = IconButton("edit", "改单据类型")
        kind_btn.clicked.connect(lambda: self._change_doc_kind(self._selected_files()))
        bar.addWidget(kind_btn)
        sync_btn = IconButton("upload", "同步到云端")
        sync_btn.clicked.connect(self.sync_files_to_cloud)
        bar.addWidget(sync_btn)
        self._sync_btn = sync_btn               # 后台同步那一趟跑着时灰着（2026-10-04 W05）
        delete = IconButton("trash", "删除文件")
        delete.clicked.connect(self.delete_selected_files)
        bar.addWidget(delete)
        bar.addStretch()
        self._files_note = NoteLine("")
        self._files_note.setObjectName("filesNote")
        bar.addWidget(self._files_note, stretch=2)
        col.addLayout(bar)
        for b in (preview, open_btn, bind, kind_btn, sync_btn, delete):
            b.setMinimumWidth(b.sizeHint().width())
        self._files_buttons = (preview, open_btn, bind, kind_btn, sync_btn, delete)
        # 按岗位摆 / 藏的那几颗（`_apply_features`）：归到订单 / 改单据类型归「改订单信息」，删除文件归「删除」
        self._bind_btn, self._kind_btn, self._files_delete_btn = bind, kind_btn, delete

        self._files_stack = QStackedWidget()
        # 文件卡片（大图标）：加粗的文件名、类型角标、「9月23日 10:36 修改」；双击 / 回车 = 预览
        self._file_grid = CardGridView(kind="file")
        self._file_grid.setObjectName("fileGrid")
        self._file_grid.open_requested.connect(self._preview_target)
        self._file_grid.action_requested.connect(self._on_file_action)     # 卡片右上角「自动制图」（2026-12-09）
        self._file_grid_menu = install_card_menu(
            self._file_grid, kind="file", label="文件",
            on_delete=lambda rows: self._delete_files([r["id"] for r in rows]),
            on_result=self._hint_later,
            extra=self._files_menu_extra, copy_mime=self._library_mime_of,
            delete_feature="orders.delete", copy_items=False)
        self._file_grid_menu.ask_ai.connect(self.ask_ai)
        # 按住选中的文件卡片拖出去 = 把库里这几份交给整理 / 核对 / 明言AI（2026-10-07，见 `_library_mime_of`）
        self._file_grid.set_drag_source(
            lambda items: self._library_mime_of([it.row for it in items if isinstance(it.row, dict)]))
        self._files_stack.addWidget(self._file_grid)

        self._files_table = _EnterTable(0, len(_FILE_COLUMNS))
        self._files_table.setHorizontalHeaderLabels(_FILE_COLUMNS)
        self._files_table.verticalHeader().setVisible(False)
        self._files_table.setAlternatingRowColors(True)
        self._files_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._files_table.horizontalHeader().setStretchLastSection(True)
        # 关键列 = 文件名 / 所属订单（DetailsTable；mark_table 它自己做了）
        self._files_table.set_key_columns(0, 4)
        self._files_table.set_number_columns("大小")      # 同资源管理器：大小那一列右对齐（2026-10-21）
        self._files: list[dict] = []
        self._files_menu = install_row_menu(
            self._files_table, kind="file", label="文件",
            row_getter=lambda i: self._files[i] if 0 <= i < len(self._files) else None,
            on_delete=lambda rows: self._delete_files([r["id"] for r in rows]),
            on_result=self._hint_later,
            extra=self._files_menu_extra, copy_mime=self._library_mime_of,
            delete_feature="orders.delete", copy_items=False)
        self._files_menu.ask_ai.connect(self.ask_ai)
        self._files_table.set_drag_source(
            lambda rows: self._library_mime_of([f for f in (self._file_at(r) for r in rows) if f]))
        self._files_table.itemDoubleClicked.connect(
            lambda item: self._preview_file(self._file_at(item.row())))
        self._files_table.open_row.connect(lambda r: self._preview_file(self._file_at(r)))  # 回车同双击
        self._files_stack.addWidget(self._files_table)
        # 两种视图的选中互相跟着走：在表里选了三份、切成卡片，还是那三份（同资源管理器）
        self._files_table.selectionModel().selectionChanged.connect(self._on_files_table_selection)
        self._file_grid.selectionModel().selectionChanged.connect(self._on_file_grid_selection)
        # 合同预览（2026-11-04 用户：「点进云文件夹的时候第一时间会看到所有的文件，在所有文件的下面会出现一张根据
        # 已有信息做的合同」）：文件在上、预览在下，中间能拖。只在某一单的文件夹里摆（范围视图里没有「这一单」）
        from bll.inbox import doc_preview as _dp
        from ui.widgets.doc_preview_view import DocPreviewView

        self._preview_view = DocPreviewView()
        self._preview_view.set_layouts(_dp.order_layout_titles(), self._preview_layout)
        self._preview_view.layout_changed.connect(self._on_preview_layout)
        self._preview_view.edited.connect(self._on_preview_edited)
        self._preview_view.save_requested.connect(self._preview_save)
        self._preview_view.fill_requested.connect(self._preview_fill)
        self._preview_view.adjust_requested.connect(self._preview_adjust)
        self._preview_view.auto_quote_toggled.connect(self._on_preview_auto_quote)
        # 右键：复制这一格 / 整行、全选、问 AI（同全仓每一张表；预览上的格子不属于哪一份文件，没有「打开所属文件」）
        self._preview_menu = install_row_menu(
            self._preview_view.table(), kind="doc_preview", label="合同预览",
            row_getter=lambda i: {"index": i} if self._preview_view.preview() is not None else None,
            on_result=self._hint_later)
        self._preview_menu.ask_ai.connect(self.ask_ai)
        self._preview_view.hide()
        split = QSplitter(Qt.Orientation.Vertical)
        split.setObjectName("filesPreviewSplit")
        split.setChildrenCollapsible(False)
        split.addWidget(self._files_stack)
        split.addWidget(self._preview_view)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        col.addWidget(split, stretch=1)
        # 文件那一块至少留两排（2026-11-17 用户：「列表被遮挡、只露出一两行」）：预览再高也压不到它下面去
        self._files_stack.setMinimumHeight(T.px(_FILES_MIN_PX))
        # 预览能收起来（2026-11-17 用户：「预览功能不能折叠，导致页面拥挤」）：收着只剩「合同预览」那一行标题，
        # 文件那一块拿到全部高度；收没收记在 ui.yaml（每个人自己的界面习惯），下次进文件夹照上一次
        self._files_split = split
        self._preview_open_sizes: list | None = None
        self._preview_view.set_folded(_fold_remembered(_PREVIEW_FOLD_KEY))
        self._preview_view.fold_toggled.connect(self._on_preview_fold)
        return page

    def _on_preview_fold(self, folded: bool) -> None:
        """人点了「合同预览」那一行标题：记下来；展开时把分栏摆回收起之前那样（没有就照缺省 2 : 3）。"""
        _fold_remember(_PREVIEW_FOLD_KEY, folded)
        split = getattr(self, "_files_split", None)
        if split is None:
            return
        if folded:
            sizes = split.sizes()
            if len(sizes) == 2 and min(sizes) > 0:
                self._preview_open_sizes = list(sizes)
            return
        total = sum(split.sizes()) or split.height()
        sizes = self._preview_open_sizes
        if not sizes or sum(sizes) <= 0:
            sizes = [total * 2 // 5, total - total * 2 // 5]
        split.setSizes([int(total * sizes[0] / max(1, sum(sizes))), int(total * sizes[1] / max(1, sum(sizes)))])

    # ================================================================ 刷新

    def on_enter(self, params: dict | None = None) -> str:
        """无参数也返回一句摘要（AI 跳过来要知道看到了什么）。

        进页先整页刷新一遍；只有 `apply_params` **一定会自己再列一遍**的那几种参数才不先刷
        （2026-10-04 卡顿与瘦身：首页双击一张卡片原先整页列两遍，界面线程上多一次连库、二十来条查询）：
        点名了一个认得出的订单编号（`enter_folder` 自己列这一单）、点名客户 / 订单号（清定位条件后重列）、
        `focus=scope`（范围视图自己列）。**按关键词定位一律先刷**——它翻的就是这一遍列出来的表，
        不刷就会把「列不出」说成「没找到」（2026-09-15「列不出不等于没有」）。重进本页照旧整页刷新。
        """
        params = params or {}
        self._sync_new_order_btn()
        if not self._apply_params_relists(params):
            self.refresh()
        return self.apply_params(params)

    def _sync_new_order_btn(self) -> None:
        """「新建订单」那颗键：只看标过「信息收集完全」的文件夹的账号灰掉（2026-10-20，`bll/auth/limits.py`；
        建出来是草稿、他自己看不见）。灰着不说为什么（铁律 12）。闸门本身在 `order_ops.create_order`。"""
        from bll.auth import limits

        self._new_order_btn.setEnabled(not limits.confirmed_only())

    def on_leave(self) -> None:
        """离开本页：还在后台取的文件取回来不再打开（`file_fetch.supersede`，2026-10-04 复核）——
        人已经切去别的页了，几秒后取回的 Excel 不该把他拽去编辑页、PDF 不该弹在别的页上。缓存照样落盘。"""
        from activity.file_fetch import supersede

        supersede(self)
        self._close_timeline()

    @staticmethod
    def _apply_params_relists(params: dict) -> bool:
        """`apply_params(params)` 会不会自己从库里重列（见 `on_enter`）。判据与 `apply_params` 里的
        分支一一对应，改那边的分支要回来看这里。"""
        if str(params.get("keyword") or "").strip():
            return False
        raw_id = params.get("order_id")
        if raw_id is not None:
            if isinstance(raw_id, bool):
                return False
            try:
                int(raw_id)
            except (TypeError, ValueError):
                return False             # 认不出的编号：apply_params 只说一句，不列
            return True
        if any(str(params.get(k) or "").strip() for k in ("customer", "order_no")):
            return True
        return str(params.get("focus") or "").strip() == "scope"

    def _load_folder_layer(self, conn) -> tuple:
        """文件夹那一层：名册、解析检索栏、列订单、数任务单。首页与整页刷新共用这一份。
        2026-10-23 起**不写库**：原先第一步给没有合同号的单补 LS 临时号，只用订单号之后删了。

        返回 `(filters, order_rows, sheet_counts)`；日期写错这类人为错误抛 ValueError。
        `sheet_counts` 只喂「订单概况」范围视图那一句「其中 N 个已有任务单」（`_fill_summary`），
        不进表格的格子与卡片（2026-09-25 去掉了「任务单数」那一列）。

        读与摆分开（2026-10-04 W13）：读在 `_folder_layer_data`（不碰控件，首页那一趟在后台线程上调同一个），
        摆在 `_apply_layer_meta`。写错的检索栏照旧在摆完等级与名册之后才抛（同原先的顺序）。
        """
        layer = self._folder_layer_data(conn, self._current_filters(), self._folder_key)
        self._apply_layer_meta(layer)
        if layer.bad_filter:
            raise ValueError(layer.bad_filter)
        return layer.filters, layer.order_rows, layer.sheet_counts

    def _folder_layer_data(self, conn, src: dict, folder_key) -> _FolderLayer:
        """文件夹那一层要的数据：等级选项、名册、解析检索栏、列订单、数任务单（只读）。

        **不碰控件、不读页面上会变的东西**——`src`（检索栏原文）与 `folder_key`（在哪一层）由调用方在界面线程上
        取好交进来，首页那一趟在后台线程上调它（2026-10-04 W13）。检索栏写错不抛，写进 `bad_filter`。
        """
        from bll.store import customer_overview, order_filter, stores

        grades = self._grade_choices(conn)
        salesmen = self._salesman_choices(conn)
        # 原先这里给没有合同号的单补 LS 临时号（2026-09-11），是这一页唯一的写库；2026-10-23 只用订单号之后删了：
        # 没有 JX 号的单就空着、写「未提供」
        src = dict(src)
        layer = _FolderLayer(src=src, grades=grades, salesmen=salesmen)
        blank = not any(str(v or "").strip() for v in src.values())
        if not blank:
            # 名册要先于「订单号框锁没锁定一单」那一判（`_list_filter_for` 认的就是它）
            layer.index = self._index_data(conn)
        try:
            filters = order_filter.resolve_filters(conn, **src)
        except ValueError as exc:
            layer.bad_filter = errtext.said(exc)
            return layer
        layer.filters = filters
        layer.stats_base = stores.order_stats_text(conn)
        if isinstance(folder_key, int):
            current = folder_key
        else:
            current = self._lookup_order_no(
                (layer.index or {}).get("order_index") or {}, src.get("order_no") or "")
        layer.order_rows = customer_overview.list_orders(conn, self._list_filter_for(filters, current))
        if blank:
            # 检索栏全空：列出来的就是全部订单，名册直接从这一份里取，不再查一遍 orders 表
            # （2026-10-04 卡顿与瘦身）；有条件时列表是筛过的，名册仍要全部订单，照原样另查
            layer.index = self._index_data(conn, layer.order_rows)
        layer.sheet_counts = dict(order_filter.task_sheet_counts(conn) or {})
        try:
            from bll.projects import store as project_store

            layer.projects, layer.project_members = project_store.strip_rows(conn)
        except Exception:  # noqa: BLE001 - 项目那一排读不出不拦订单列表，原文进日志
            _log.exception("资源页读项目文件夹出错")
        return layer

    def _apply_layer_meta(self, layer: _FolderLayer) -> None:
        """把读回来的等级选项、名册摆上；检索栏没写错时再记下这一回的条件与页眉统计。界面线程上调。"""
        self._apply_grade_choices(layer.grades)
        self._apply_salesman_choices(layer.salesmen)
        if layer.index is not None:
            self._apply_indexes(layer.index)
        if layer.bad_filter:
            return
        self._filters = layer.filters
        self._filters_src = layer.src
        self._stats_base = layer.stats_base
        self._project_members = layer.project_members
        self._projects = [dict(r) for r in layer.projects or ()]
        self._project_strip.set_projects(self._projects)
        self._sync_project_strip()

    def _list_filter(self, filters):
        """订单列表用的条件（2026-09-07）：单号框**精确**锁定了当前单时，列表不按单号缩成一行
        （否则一点某行就只剩它自己，看不到全部订单），只按客户等其他条件筛；半截单号则照常按包含匹配筛。
        整页刷新与 `_ensure_visible` 的单条查询共用这一份判据（`_list_filter_for`，后台那一趟也用它）。"""
        return self._list_filter_for(filters, self.current_order_id())

    @staticmethod
    def _list_filter_for(filters, current):
        if filters.order_ids is not None and current is not None:
            return replace(filters, order_ids=None)
        return filters

    def _db_down(self, why: str) -> None:
        """连不上库：说原因、记下来，**不动已列出来的东西**（列不出不等于没有，2026-09-15）。

        唯一例外是文件：上一次列的若不是现在这一层（刚进了另一单的文件夹），留着就是把别处的文件
        摆在这一单名下——那几份清掉，只说列不出。
        """
        self._hint.setText(f"打不开数据库：{why}")
        self._db_why = why
        self._folders_dirty = True       # 这一回没列成，下次进首页要再试一次
        self._order_grid.set_empty_text(self._grid_empty_text())
        self._files_unavailable(f"列不出文件：打不开数据库——{why}")
        self._panels_unavailable(f"列不出：打不开数据库——{why}")
        self._emit_changed()

    def _files_unavailable(self, said: str) -> None:
        """这一回列不出文件：屏幕上那几份若不是现在这一层的（刚进了另一单的文件夹 / 范围视图），清掉并
        写 `said`——留着就是把别处的文件摆在这一单名下，「删除文件」「归到订单」会打在别的单的文件上；
        还是这一层的就原样留着（列不出不等于没有）。"""
        if self._files_scope == self._folder_key:
            return
        self._files = []
        self._files_table.setRowCount(0)
        self._file_grid.set_items([])
        self._files_note.setText(said)
        self._file_grid.set_empty_text(said)
        self._files_scope = self._folder_key
        self._files_why = said

    def _panels_key(self):
        """订单概况与更改记录此刻该讲谁：范围视图是 "scope"；否则同 `_panel_order_id()`（某一单，
        或列表层没有当前单时的检索范围 None）。"""
        if self._folder_key == _SCOPE:
            return _SCOPE
        return self._panel_order_id()

    def _panels_unavailable(self, said: str) -> None:
        """这一回取不到概况与更改记录（2026-09-24 P6 复核）。讲的还是上一回那一单（或范围）就原样留着
        ——列不出不等于没有；换了讲的对象（进了另一单的文件夹、进了范围视图、列表里换了当前单）就清掉、
        写 `said`：留着就是把 A 的概况和更改记录摆在 B 的文件夹里。也**不写**「还没有变动记录」——
        没取到的东西不能说成没有。"""
        key = self._panels_key()
        if key == self._panels_subject:
            return
        self._panels_subject = key
        if isinstance(key, int):
            no = self._order_contract.get(key, "")
            self._summary_title.setText(f"当前单「{no or '未提供'}」的概况")
        else:
            self._summary_title.setText("当前范围的概况")
        self._summary.setText(said)
        self._log_rows = []
        self._log_table.setRowCount(0)
        self._log_note.setText(said)

    def refresh(self) -> None:
        # 整页刷新摆的比还在后台读的那两趟新（2026-10-04 W13）：首页那一趟列的文件夹、进文件夹那一趟读的
        # 文件与概况，晚到了一律不摆（收件箱那半照摆，见 `_on_folder_loaded`）；文件那一排键这一遍摆完就算数
        self._supersede_background_loads()
        self._sync_new_order_btn()
        try:
            from bll.store import customer_overview, db, order_filter

            conn = db.connect()
        except OSError as exc:
            self._db_down(errtext.said(exc))
            return
        except Exception:  # noqa: BLE001 - 开库时 SQLite 抛的不是 OSError（别的线程正建表时的「database is locked」，
            # W13 后台读多了之后撞得上）：原文进日志、说列不出，别让它从槽里冒出去（点了没反应）
            _log.exception("资源页开库出错")
            self._db_down(_OPEN_FAILED)
            return
        self._db_why = ""
        overview: dict = {}
        left_folder = ""
        bad_filter = ""
        folder_data = None
        final_rows: list = []
        outsource_rows: list = []
        outsource_last: list = []
        try:
            filters, order_rows, sheet_counts = self._load_folder_layer(conn)
            # 文件夹那一单被筛掉了（或别处删了）：退回列表，并说一声——停在一个列表里已经
            # 看不见的单的文件夹里，操作会打在一单「不存在」的单上
            if isinstance(self._folder_key, int) and not self._row_listed(order_rows, self._folder_key):
                self._set_list_view()
                left_folder = "这一单已不在当前范围里（被筛掉或删了），回到了资源列表"
            file_filter = self._file_filter(filters, order_rows)
            # 列文件用的条件与列订单的是同一份（列表层、范围视图，单号框没精确锁定）：订单行直接交过去，
            # 不再按同一份条件把 orders 表查第二遍（2026-10-04 卡顿与瘦身）
            same_rows = file_filter is filters and self._list_filter(filters) is filters
            # 开着某一单的文件夹：本系统出的产物照列（2026-11-23 用户：「转好的文件存进云文件夹之后只在预览能看到，
            # 我需要能在文件界面也能看到」——11-21 只给进文件夹那一趟 `_load_folder` 传了 `FOLDER_SKIP_KINDS`，
            # 整页刷新这一条没传：预览「存进本单」之后、从整理页回来之后都走这里，刚存的那一份就从列表里没了）
            overview = customer_overview.build_overview(
                conn, filters=file_filter, orders=order_rows if same_rows else None,
                skip_kinds=self._folder_skip_kinds())
            # 台账那句「共 N 张任务单」的数（见文件头）。列文件的条件就是检索栏那一份时，
            # 总览里那个数就是按同一个 WHERE 数出来的，不再数第二遍
            if file_filter is filters:
                self._sheets_listed = int(overview["stats"]["sheet_count"])
            else:
                self._sheets_listed = order_filter.task_sheet_count(conn, **filters.sheet_kwargs())
            # 本会话打开过的文件：本地改过就回传云端（用户第 3 条）；失败只提示不拦
            synced = self._resync_opened(conn)
            summary_counts, log_rows = self._panel_data(conn, order_rows, filters)
            # 「已制合同」页签（2026-10-19）：只在某一单的文件夹里才有东西列
            final_rows = (customer_overview.final_contract_rows(conn, self._folder_key)
                          if isinstance(self._folder_key, int) else [])
            # 「外协」页签（2026-12-07）：同上，只在某一单的文件夹里
            outsource_rows, outsource_last = self._outsource_rows(conn, self._folder_key)
        except ValueError as exc:
            # 日期格式不对等人为错误：说人话，不动列表（铁律 6）。某一单的文件夹不叠检索栏的条件
            # （见文件头），开着它就照样把这一单列出来——原先整个 return，进 B 的文件夹时屏幕上还是
            # 上一回列表层的那一堆文件（A 的合同……），还说「已打开 B 的文件夹，4 份文件」（P6 复核）
            bad_filter = errtext.said(exc)
            folder_data = self._folder_only_data(conn)
        except Exception:  # noqa: BLE001 - 读到一半断了（驱动的英文报错）：原文进日志，界面说人话
            _log.exception("资源页列订单时读库出错")
            self._db_down(_READ_FAILED)
            return
        finally:
            conn.close()
        if bad_filter:
            self._on_bad_filter(bad_filter, folder_data)
            return
        self._filter_error = ""

        self._overview = overview
        self._sheet_counts = dict(sheet_counts or {})
        self._fill_orders(order_rows, filters)
        self._folders_listed()
        self._inbox_scan(self._order_rows)    # 卡片的顺序（`_fill_orders` 刚排好）：屏幕上靠前的先核对
        self._after_ledger()
        self._fill_summary(overview, order_rows, sheet_counts, summary_counts)
        self._fill_log(log_rows)
        said = list(synced)
        if left_folder:
            said.append(left_folder)
            self._pending_notice = left_folder
        if said:
            self._hint.setText("；".join(said))
        self._fill_files(overview)
        self._fill_final(final_rows)
        self._fill_outsource(outsource_rows, outsource_last)
        self._update_stats_text()
        self._sync_order_buttons()
        self._sync_crumbs()
        # 折叠栏跟着筛选项走：AI 跳转、点订单行都会**程序性**地填字段，
        # 不同步的话那些字填了却仍藏着，人看不见自己正被什么条件筛（2026-09-08）。
        # 原先这里还点名了 `select_order()`——那是只给用例用的锁单入口，2026-10-06 测试专用的界面方法
        # 从程序里删掉，挪去 `tests/probes_pages.py`（用例照旧走这一段 refresh）
        self._apply_filter_collapse()

    # ---- 进文件夹只列文件夹那一层（2026-10-04 卡顿与瘦身） ----
    #
    # 双击一张卡片原先整页重列：订单列表、客户名册、补全器、页眉统计全查一遍，而文件夹里一样都看不见、
    # 回列表时又全查一遍——界面线程上每进一次就多一次连库、十几条往返共库。列表那一层**是新的**时
    # （刚列过、检索栏没改过、上一回没出错），进文件夹只取这一单那一行 + 文件 + 概况 + 更改记录；
    # 订单列表留着上一回列的，回列表（`leave_folder`）照旧整页重列。不是新的就照旧整页刷新。

    def _list_layer_current(self, oid: int) -> bool:
        """列表那一层此刻是不是刚列好的、能不能只列文件夹（见上）。别的页报过「库里变了」
        （`_folders_dirty`：导入、删单、换号）也不算新的——照旧整页刷新，顺带清掉那个记号。"""
        return (self._filters is not None and self._orders_listed
                and not self._folders_dirty
                and getattr(self, "_filters_src", None) == self._current_filters()
                and not self._db_why and not self._filter_error
                and self._listed_here(oid))

    def _listed_here(self, oid) -> bool:
        """这一单此刻在列表里：摆着的那几张，外加挂进项目、收进项目那一排的（2026-12-13，只是不摆在订单那一格里）。"""
        return self._row_listed(self._order_rows, oid) or (
            _as_id(oid) in self._project_members and self._row_listed(self._order_rows_all, oid))

    # ---- 进文件夹那一趟挪到后台（2026-10-04 卡顿与瘦身 W13） ----
    #
    # 只列文件夹那一层之后，双击一张卡片在界面线程上还剩两次连库、十几条往返（这一单那一行、文件、概况、
    # 更改记录一次，收件箱当场核对一次）：40～60 毫秒一个来回的共库上照样僵一秒多。现在双击那一下只换层、
    # 清页签、转圈、把文件那一排键灰掉，读库挪进**一趟** `upload_tasks.run_task`（自己一条连接，收件箱
    # 当场零模型核对也在这一趟里：结论随文件一起回来，不排进 InboxWorker 的队）。读回来在界面线程上摆，
    # **只摆还算数的**：后来又进了别的文件夹 / 已经出来了（`_folder_open_gen`、`_folder_key`）就什么都不做；
    # 整页刷新在这期间已经摆过这一单（`_folder_data_gen`）就只摆收件箱那一半。
    # 「已打开订单号「X」的文件夹，N 份文件」**只在这一单的文件摆上之后才说**（写进提示条）；后台读着的时候
    # `enter_folder` 回的是「正在打开…」。用例（`upload_tasks.SYNC`）与自检 / 截图当场跑完，回的仍是原来那句。

    def _open_folder_async(self, oid: int, note: str) -> str:
        """列表那一层是新的时进 `oid` 的文件夹：当场换层、清页签、转圈，读库交给后台（见上）。
        返回给调用方的那句话：当场读完了（用例 / 自检）就是「已打开…，N 份文件」，否则是「正在打开…」。"""
        no = self._order_contract.get(oid, "")
        # 没号的单说客户与项目（2026-10-23 放行审：同一家客户名下几张没号的单，原先只说「这一单」，认不出是哪张）
        opening = f"正在打开订单号「{no}」的文件夹" if no else f"正在打开{self._order_said(oid)}的文件夹"
        if self._folder_loading == oid:
            # 同一个文件夹正在读（连着双击了两下）：不另起一趟，等那一趟回来
            return f"{note}；{opening}" if note else opening
        self._folder_open_gen += 1
        self._folder_data_gen += 1
        open_gen, data_gen = self._folder_open_gen, self._folder_data_gen
        filters = self._filters
        opened = dict(self._opened_file_ids)
        # 屏幕上已经是这一单的文件（同一个文件夹再进一次）就原样留着、键也不灰（列不出不等于没有）；
        # 不是这一单的一律先清掉——别处的文件不许摆在这一单名下
        fresh = not (self._files_scope == oid and not self._files_why)
        if fresh:
            self._clear_folder_panels()
        self._begin_folder_loading(oid, disable=fresh)
        self._hint.setText(note)
        self._sync_crumbs()
        self.back_state_changed.emit()
        self._set_order_only_tabs(True)
        if self._inbox.result(oid) is not None:
            self._show_inbox()
        else:
            self._inbox_panel.show_empty("")      # 上一单的结论不许留在这一单的页签上

        def job(conn, _report):
            return self._folder_load_data(conn, oid, filters, opened), "", True

        box: list = []

        def on_done(payload, said, _ok):
            box.append(self._on_folder_loaded(oid, open_gen, data_gen, note, payload, said))

        self._run_page_task(job, label=_FOLDER_LOAD_LABEL, on_done=on_done)
        if box:
            return box[0]
        return f"{note}；{opening}" if note else opening

    def _run_page_task(self, job, *, label: str, on_done) -> None:
        """跑一趟后台读（`upload_tasks.run_task`，不搬字节）。关窗时壳层 `closeEvent` 等它停（`_LIVE`）。

        自检 / 截图当场跑完（判据同阶段角标 `stage_refresh.run_inline`：自检逐页切完就退出，不许留一条还在跑的
        线程被析构）；用例的 `upload_tasks.SYNC` 本来就当场跑。起不了线程也照样交代一次（`on_done` 收原因）。"""
        from activity import stage_refresh, upload_tasks

        inline = stage_refresh.run_inline() and not upload_tasks.SYNC
        if inline:
            upload_tasks.SYNC = True
        try:
            # 只读、一两秒：关窗时不为它先问一句（照样等它停）——2026-10-04 第四波复核
            upload_tasks.run_task(self, job, label=label, on_done=on_done, transfer=False, ask_on_quit=False)
        except Exception:  # noqa: BLE001 - 起不了线程：原文进日志，交代一次（同 sync_files_to_cloud）
            _log.exception("资源页起不了后台读：%s", label)
            on_done([], f"{label}时出错了。", False)
        finally:
            if inline:
                upload_tasks.SYNC = False

    @staticmethod
    def _task_failure(said: str, label: str) -> str:
        """`UploadTask.failed` 那句换成给人看的原因：连不上库是 `DbUnavailable` 的中文原因（原样，诚实闸门），
        读到一半出错（原文已进日志）是 `_READ_FAILED`。"""
        head = f"{label}没做成："
        said = str(said or "")
        if said.startswith(head):
            why = said[len(head):]
            # 没有中文原因的那种（SQLite 的 OperationalError……）：「打不开数据库：打不开数据库」读不通
            return _OPEN_FAILED if why in ("", _NO_DB_PLAIN) else why
        return _READ_FAILED

    def _folder_load_data(self, conn, oid: int, filters, opened: dict) -> _FolderLoad:
        """进一单的文件夹那一趟要读的：这一单那一行（按检索栏的条件，顺带看它还在不在）、文件、概况、更改记录、
        本会话打开过的文件回传，最后收件箱当场零模型核对一遍。**不碰控件**（后台线程上调），
        条件与打开过的文件都是调用方在界面线程上取好的拷贝。读到一半出错写进 `failed`（原文进日志）。"""
        from bll.store import customer_overview
        from bll.store.order_filter import LedgerFilter

        load = _FolderLoad()
        try:
            base = filters if filters is not None else LedgerFilter()
            rows = customer_overview.list_orders(conn, replace(base, order_ids=(oid,)))
            if not rows:
                load.gone = True
                return load
            row = dict(rows[0])
            load.row = row
            load.overview = customer_overview.build_overview(
                conn, filters=self._folder_files_filter(oid, row), orders=[row],
                skip_kinds=customer_overview.FOLDER_SKIP_KINDS)
            load.synced = self._resync_files(conn, opened)
            load.counts, load.logs = self._order_panel_data(conn, oid)
            load.final = customer_overview.final_contract_rows(conn, oid)
            load.outsource, load.outsource_last = self._outsource_rows(conn, oid)
        except Exception:  # noqa: BLE001 - 读到一半断了（驱动的英文报错）：原文进日志，界面说人话
            _log.exception("资源页列文件夹那一单时读库出错")
            load.failed = _READ_FAILED
            return load
        if self._inbox.enabled:          # 这个岗位用不了收件箱：不核对、不标状态（2026-11-02）
            load.inbox, load.status_change = self._inbox_evaluate_in(conn, oid)
        if load.status_change is not None and load.row is not None:
            # 这一行是核对之前读的：状态刚被改写，摆上去的得是新码（不然 `_order_rows` 里又是旧的）
            load.row["status"] = str(load.status_change.new)
        return load

    def _on_folder_loaded(self, oid: int, open_gen: int, data_gen: int, note: str,
                          payload, said: str) -> str:
        """后台读回来了（界面线程）：还算数才摆（见上）。返回「已打开…」那句话（不算数时是空串）。"""
        from activity.file_fetch import quitting

        if quitting():
            return ""                         # 程序正在退出：不摆、不连库、不起收件箱那一轮
        load = payload if isinstance(payload, _FolderLoad) else None
        synced = list(load.synced) if load is not None else []
        if open_gen != self._folder_open_gen or self._folder_key != oid:
            # 后来又进了别的文件夹 / 已经出来了：这一趟的东西作废——但回传是真传了，那句话照说
            self._say_late(synced)
            return ""
        sentence = ""
        if data_gen != self._folder_data_gen:
            self._say_late(synced)            # 整页刷新摆过了：数据作废，回传那句照说
        else:
            self._end_folder_loading()
            if load is None:
                self._db_down(self._task_failure(said, _FOLDER_LOAD_LABEL))
            elif load.failed:
                self._db_down(load.failed)
            elif load.gone:
                # 按现在的条件列不出这一单了（别处删了、改了客户）：交给整页刷新——退回列表并说一声的那一套只写在一处
                self.refresh()
                if self._folder_key != oid:
                    return self._hint.text() or "没能打开这一单的文件夹。"
            else:
                self._apply_folder_load(oid, load)
                if load.status_change is not None:
                    # 当场核对把状态改写了：卡片、表格那一行跟着换（行里的码 `_apply_folder_load` 已经是新的）
                    self._on_order_status_changed(oid, str(load.status_change.new))
            sentence = self._folder_opened_sentence(oid, note)
            # 回传了几份（这一趟的，加上前一趟作废了还没说的）接在后面——原先 `_apply_folder_load` 写上去
            # 紧跟着就被这一句盖掉，传了却一个字不说（2026-10-04 W13 复核）
            carried, self._carried_said = self._carried_said, []
            self._hint.setText("；".join([sentence] + carried + synced) + "。")
        # 收件箱：当场零模型核对的那一份摆上，再交给调度补读文件（同 `_inbox_enter`）。整页刷新已经摆过文件
        # 的那种（数据那一半作废）也照摆这一半——那一遍刷新不算收件箱
        self._inbox_enter_with(oid, load.inbox if load is not None else None)
        return sentence

    def _apply_folder_load(self, oid: int, load: _FolderLoad) -> None:
        """把读回来的这一单摆上（界面线程）。"""
        self._db_why = ""
        row = load.row or {}
        # 这一行换成刚取的（别处改了号 / 项目名，页眉、面包屑、「已打开订单号 X」要说新的）
        self._order_rows = [dict(row) if _as_id(o.get("id")) == oid else o for o in self._order_rows]
        self._order_rows_all = [dict(row) if _as_id(o.get("id")) == oid else o for o in self._order_rows_all]
        self._order_contract[oid] = str(row.get("order_no") or "")
        self._order_customer[oid] = str(row.get("customer") or "")
        self._overview = load.overview
        self._after_ledger()
        self._fill_summary(load.overview, self._order_rows, self._sheet_counts, load.counts)
        self._fill_log(load.logs)
        if load.synced:
            self._hint.setText("；".join(load.synced))
        self._fill_files(load.overview)
        self._fill_final(load.final)
        self._fill_outsource(load.outsource, load.outsource_last)
        self._update_stats_text()
        self._sync_order_buttons()
        self._sync_crumbs()
        self._apply_filter_collapse()
        self._emit_changed()

    def _folder_opened_sentence(self, oid: int, note: str) -> str:
        """「已打开订单号「X」的文件夹，N 份文件」——只在这一单的文件真摆上了才这么说；列不出就说列不出。"""
        no = self._order_contract.get(oid, "")
        if self._db_why:
            said = f"打开了这一单的文件夹，但列不出文件：打不开数据库——{self._db_why}"
        elif self._files_why or self._files_scope != self._folder_key:
            # 屏幕上的文件不是这一单的（这一回没列成）：不许报「N 份文件」（P6 复核）
            said = f"打开了这一单的文件夹，但{self._files_why or '列不出文件'}"
        else:
            said = folder_text.folder_opened(no, "" if no else self._order_said(oid), len(self._files))
        if note:
            said = f"{note}；{said}"
        if self._filter_error and not self._db_why:
            # 文件夹照样列出来了，资源列表却还是上一回的：说一声，别让人以为列表也是新的
            said = f"{said}（资源列表没重列：检索栏里{self._filter_error.rstrip('。')}）"
        return said

    def _say_late(self, notes) -> None:
        """后台那一趟已经做成了的事（回传了文件），读回来的数据却不摆了：那句话照样说，别做了不吱声。
        另一单的文件夹还在读时先攒着（马上会被「已打开…」那句盖掉），等它摆上时一起说；否则接在提示条后面。"""
        notes = [s for s in notes if s]
        if self._folder_loading is not None:
            self._carried_said.extend(notes)
            return
        notes = self._carried_said + notes
        self._carried_said = []
        if notes:
            self._append_hint("；".join(notes))

    def _append_hint(self, text: str) -> None:
        """往提示条现有那句话后面接一句（不盖掉前面说过的）。"""
        cur = self._hint.text().rstrip("。")
        self._hint.setText("；".join(s for s in (cur, text) if s) + "。")

    def _clear_folder_panels(self) -> None:
        """进另一单的文件夹、读回来之前：文件、概况、更改记录三个页签先清空（不写字，转圈在那一行上）。"""
        self._files = []
        self._files_table.setRowCount(0)
        self._file_grid.set_items([])
        self._file_grid.set_empty_text("")
        self._files_note.setText("")
        self._files_scope = _UNFILLED       # 屏幕上的文件不属于任何一层（`_files_unavailable` 据此写原因）
        self._files_why = ""
        self._panels_subject = _UNFILLED
        self._summary_title.setText("")
        self._summary.setText("")
        self._log_rows = []
        self._log_table.setRowCount(0)
        self._log_note.setText("")
        self._clear_final()
        self._clear_outsource()

    def _begin_folder_loading(self, oid: int, *, disable: bool) -> None:
        self._folder_loading = oid
        self._folder_spinner.start()
        if disable:
            for b in self._files_buttons:
                b.setEnabled(False)

    def _end_folder_loading(self) -> None:
        self._folder_loading = None
        self._folder_spinner.stop()
        syncing = bool(getattr(self, "_sync_running", False))
        for b in self._files_buttons:
            # 「同步到云端」那一趟还在传时那颗照旧灰着（它自己传完才放开）
            b.setEnabled(not (syncing and b is getattr(self, "_sync_btn", None)))

    def _supersede_background_loads(self) -> None:
        """整页刷新要摆的比后台那两趟新：首页列文件夹那一趟、进文件夹那一趟读回来的数据都不再摆。"""
        self._list_gen += 1
        self._list_loading = False
        self._folder_data_gen += 1
        if self._folder_loading is not None:
            self._end_folder_loading()

    def _folder_only_data(self, conn):
        """检索栏写错时只列开着的那一单的文件夹：`(overview, 概况计数, 更改记录)`。不在某一单的文件夹里
        返回 None（列表层与范围视图都要照检索栏列，列不了）；读库出错返回 `_READ_FAILED`（原文进日志）。

        用的是文件夹自己那份条件（`_file_filter`：只认这一单，不叠检索栏的日期 / 业务员），
        所以检索栏写错了也列得出来。"""
        if not isinstance(self._folder_key, int):
            return None
        from bll.store import customer_overview

        try:
            overview = customer_overview.build_overview(
                conn, filters=self._file_filter(None, self._order_rows),
                skip_kinds=self._folder_skip_kinds())
            counts, logs = self._panel_data(conn, self._order_rows, None)
            final = customer_overview.final_contract_rows(conn, self._folder_key)
            outsource = self._outsource_rows(conn, self._folder_key)
        except Exception:  # noqa: BLE001 - 读到一半断了：原文进日志，界面说人话
            _log.exception("资源页（检索栏写错时）列文件夹那一单读库出错")
            return _READ_FAILED
        return overview, counts, logs, final, outsource

    def _on_bad_filter(self, bad: str, folder_data) -> None:
        """检索栏写错（日期格式……）之后：说人话；列表不动；文件与概况只摆**现在这一层**的——
        开着某一单的文件夹就摆刚单独列出来的那一单，否则屏幕上不是这一层的清掉并说为什么
        （`_files_unavailable` / `_panels_unavailable`，同连不上库那条）。"""
        self._filter_error = bad
        self._hint.setText(bad)
        self._pending_notice = bad
        self._bar.clear()
        if isinstance(folder_data, tuple):
            overview, counts, logs, final, (outsource, outsource_last) = folder_data
            self._overview = overview
            self._fill_summary(overview, self._order_rows, self._sheet_counts, counts)
            self._fill_log(logs)
            self._fill_files(overview)
            self._fill_final(final)
            self._fill_outsource(outsource, outsource_last)
        elif folder_data == _READ_FAILED:
            self._db_down(_READ_FAILED)
        else:
            self._files_unavailable(f"列不出文件：检索栏里的条件有误——{bad}")
            self._panels_unavailable(f"列不出：检索栏里的条件有误——{bad}")
        # 页眉「当前单是谁」、删除键、面包屑不查库，照现在的状态跟上（进了 B 的文件夹，页眉就得说 B）
        self._update_stats_text()
        self._sync_order_buttons()
        self._sync_crumbs()
        # 通知首页（2026-10-04 W13 复核）：这一遍刷新顶掉了首页那一趟列（`_list_loading` 已清），
        # 不通知的话首页那个圈一直转、那句话也一直没人取
        self._emit_changed()

    def refresh_folders(self) -> None:
        """只列文件夹那一层（首页用）：名册 → 解析检索栏 → 列订单 → 数任务单 → 摆卡片（2026-10-23 起不再补号）。

        不取文件、沟通记录、任务单明细，不做回传——首页只要卡片。连不上库、日期写错，
        处理同整页刷新：说原因，不动已列出来的东西。攒着的那句话只留**这一次**列出来的
        （首页列完就取走说出来，上一回资源页自己说过的不再说一遍）。

        2026-10-04 W13（开机那一下窗口先画出来）：读库在后台（`_run_page_task`，自己一条连接），读回来在界面线程上
        摆（`_apply_listing`）。列着的时候 `feed_state()["listing"]` 为真（首页据此转圈、不下「没有」的结论）；
        后来又列了一遍、或整页刷新摆过了，这一份晚到的不摆（`_list_gen`）。用例与自检当场列完。
        """
        self._pending_notice = ""
        self._start_listing(retried=False)

    def _start_listing(self, *, retried: bool) -> None:
        """`refresh_folders` 的本体。`retried`：这已经是「库被别的线程锁着」之后再来的那一次（只再来一次）。

        为什么要再来一次（2026-10-04 W13 实测）：单机 SQLite 上换了新版本头一回开库，库还没盖这一版的章，
        几条线程同时开库会一起去建表，撞上的那条报「database is locked」（4 条线程同时开 30 轮里 18 轮有人撞上）。
        开机那一下首页这一趟与阶段角标那一趟正是同时开库的两条线程——原先首页这一趟在界面线程上、先跑完，
        撞不上。撞上的是一阵子的事，不是库打不开：读的时候撞上就在线程里等半秒再读一次，开库就撞上
        （`UploadTask` 报的是没有原因的「打不开数据库」）就过一会儿再列一次；再撞上才照实说列不出。"""
        self._list_gen += 1
        gen = self._list_gen
        src = self._current_filters()
        folder_key = self._folder_key
        self._list_loading = True

        def job(conn, _report):
            import time

            for attempt in (0, 1):
                try:
                    return self._folder_layer_data(conn, src, folder_key), "", True
                except Exception as exc:  # noqa: BLE001 - 同 refresh：读到一半断了，原文进日志（首页据此不写数）
                    if attempt == 0 and _db_locked(exc):
                        try:
                            conn.rollback()
                        except Exception:  # noqa: BLE001
                            pass
                        time.sleep(_LOCKED_RETRY_MS / 1000.0)
                        continue
                    _log.exception("首页列订单文件夹时读库出错")
                    return None, _READ_FAILED, False
            return None, _READ_FAILED, False

        def on_done(payload, said, _ok):
            from activity.file_fetch import quitting

            if quitting():
                if gen == self._list_gen:
                    self._list_loading = False
                return                    # 程序正在退出：不摆、不起收件箱那一轮
            if gen != self._list_gen:
                # 后来又列了一遍 / 整页刷新摆过了：这一份旧了，不摆（这一趟只读，没有什么已经做成了的事要说）
                return
            if (not retried and not isinstance(payload, _FolderLayer)
                    and self._task_failure(said, _LISTING_LABEL) == _OPEN_FAILED):
                # 开库就撞上了（见上）：过一会儿再列一次，这期间照旧算「正在列」
                QTimer.singleShot(_LOCKED_RETRY_MS, lambda: self._retry_listing(gen))
                return
            self._list_loading = False
            self._apply_listing(payload, said)

        self._run_page_task(job, label=_LISTING_LABEL, on_done=on_done)

    def _retry_listing(self, gen: int) -> None:
        from activity.file_fetch import quitting

        if gen != self._list_gen:
            return                        # 这期间又列了一遍 / 整页刷新摆过了
        if quitting():
            self._list_loading = False
            return
        self._start_listing(retried=True)

    def _apply_listing(self, payload, said: str) -> None:
        """首页列文件夹那一趟读回来了（界面线程）。连不上库、日期写错：说原因，不动已列出来的东西。"""
        if not isinstance(payload, _FolderLayer):
            # 连不上库是 `DbUnavailable` 的中文原因（原样）；读到一半断了是 `_READ_FAILED`
            self._db_down(self._task_failure(said, _LISTING_LABEL))
            return
        layer = payload
        self._db_why = ""
        self._apply_layer_meta(layer)
        if layer.bad_filter:
            bad = layer.bad_filter
            self._hint.setText(bad)
            self._pending_notice = bad
            self._filter_error = layer.bad_filter
            self._folders_dirty = True   # 没列成；人改好检索栏之前每次进首页都该再说一遍
            self._emit_changed()
            return
        self._filter_error = ""
        filters, order_rows = layer.filters, layer.order_rows
        if isinstance(self._folder_key, int) and not self._row_listed(order_rows, self._folder_key):
            # 本页正开着的那一单被筛掉了：走整页刷新，退出文件夹那一套（连同那句话）只写一处
            self.refresh()
            return
        self._sheet_counts = dict(layer.sheet_counts or {})
        self._fill_orders(order_rows, filters)
        self._folders_listed()
        self._inbox_scan(self._order_rows)    # 卡片的顺序（同 refresh）
        self._set_note(self._ledger_note, self._selection_text())
        self._update_stats_text()
        self._sync_order_buttons()
        self._sync_crumbs()             # 首页那边换了号 / 改了项目名，开着的文件夹抬头跟着变
        self._apply_filter_collapse()

    # ---- 首页回来要不要重列（2026-09-25，见文件头） ----

    def _folders_listed(self) -> None:
        """文件夹那一层刚从库里列成了：记下这一刻，清掉「变了」的记号。"""
        import time

        self._folders_listed_at = time.monotonic()
        self._folders_dirty = False

    def mark_folders_dirty(self) -> None:
        """库里的东西变了（导入、删单、换号、别的页报「阶段变了」）：下次进首页要重列。"""
        self._folders_dirty = True

    def folders_stale(self) -> bool:
        """现在摆着的文件夹是不是该重列：从没列过、标了「变了」、或者列出来已经**满**
        `home.stale_after_s` 秒（`config/ui.yaml`，代码缺省同 `home_actions.HOME_DEFAULT`）。

        比的是 `>=` 不是 `>`：写成「超过」的话 `stale_after_s: 0`（= 每次进首页都重列，
        YAML 注释里就是这么写的）在 Python 3.8 / Win7 上不成立——那里 `time.monotonic()` 是
        `GetTickCount64`，15.6 毫秒一跳，列完立刻回来两次读到同一个数，`0 > 0` 为假，
        于是「0 = 每次都重列」只在字面上成立。
        """
        if self._folders_listed_at is None or self._folders_dirty:
            return True
        import time

        from activity.home_actions import home_int

        return (time.monotonic() - self._folders_listed_at) >= home_int("stale_after_s")

    def refresh_folders_if_stale(self) -> bool:
        """首页进门那一下用：该重列才重列（`refresh_folders`）。返回这一次列没列。
        上一趟还在后台列着就不另起一趟（等它回来）。"""
        if self._list_loading or not self.folders_stale():
            return False
        self.refresh_folders()
        return True

    def _file_filter(self, filters, order_rows: list[dict]):
        """列文件用的条件：文件夹里只认这一单（五路并集，不叠检索栏的日期 / 业务员），
        列表层与范围视图照检索栏（与改版前三个页签同筛一致）。"""
        if isinstance(self._folder_key, int):
            return self._folder_files_filter(self._folder_key,
                                             self._row_of(order_rows, self._folder_key))
        return filters

    def _folder_skip_kinds(self):
        """列文件时明说不列哪几种单据类型：开着某一单的文件夹 = 只把已制合同留给专门那一页签
        （`customer_overview.FOLDER_SKIP_KINDS`，本系统出的产物照列）；列表层与范围视图 = None（照老口径不列产物）。
        **列这一单文件的每一条路都问它**（进文件夹、整页刷新、检索栏写错时单列）：漏一条，存进来的产物就时有时无。"""
        if isinstance(self._folder_key, int):
            from bll.store.customer_overview import FOLDER_SKIP_KINDS

            return FOLDER_SKIP_KINDS
        return None

    @staticmethod
    def _folder_files_filter(oid: int, row: dict | None):
        """某一单的文件夹列文件用的条件（只认这一单，见 `_file_filter`）。后台那一趟用同一份。"""
        from bll.store.order_filter import LedgerFilter

        return LedgerFilter(order_ids=(oid,), order_no=str((row or {}).get("order_no") or ""))

    def _panel_order_id(self, rows: list[dict] | None = None):  # noqa: ARG002 - 老签名，调用方照传
        """概况与更改记录讲的是哪一单：文件夹里是那一单；范围视图里不讲某一单（None）；
        列表层只认检索栏锁着的那一单（`current_order_id`）。2026-09-28 起单击不再换当前单，
        列表层也就不再「点一行就刷那一单的概况」（那两个页签在列表层本来就看不见，白查七条）。"""
        if self._folder_key == _SCOPE:
            return None
        if isinstance(self._folder_key, int):
            return self._folder_key
        return self.current_order_id()

    def _panel_data(self, conn, order_rows: list[dict], filters) -> tuple:
        """订单概况的计数与更改记录的行。与 `_where_text()` 的分工：那句「XX 名下还没有文件」说的是
        **列出来的东西**，照检索栏说；概况与更改记录讲的是**某一单**（或范围），照 `_panel_order_id` 说。"""
        from bll.store import changelog

        oid = self._panel_order_id(order_rows)
        if oid is not None:
            return self._order_panel_data(conn, oid)
        counts: dict = {}
        from bll.auth import limits

        # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：没有检索条件时也只列他看得见的那几单的更改记录
        if (filters is not None and filters.is_empty() is False) or limits.restricted():
            ids = [int(o["id"]) for o in order_rows if o.get("id") is not None]
            logs = changelog.list_changes(conn, order_ids=ids)
        else:
            # 别人不公开的文件夹（2026-12-08）那几单的记录不列，别的照列全库
            logs = changelog.list_changes(conn, hidden_orders=limits.private_hidden_sub())
        return counts, logs

    @staticmethod
    def _order_panel_data(conn, oid: int) -> tuple:
        """某一单的 `(概况计数, 更改记录)`。不碰控件：进文件夹那一趟在后台线程上调同一个。
        计数里多一格 `privacy`（2026-12-08，`order_private.state`）：文件夹那一行「改成不公开 / 改成公开」摆不摆、写哪个。"""
        from bll.auth import limits
        from bll.store import changelog, customer_overview, order_private

        counts = dict(customer_overview.order_summary(conn, oid))
        counts["privacy"] = order_private.state(conn, oid, limits.username_of())
        return counts, changelog.list_changes(conn, order_id=oid)

    def _update_stats_text(self) -> None:
        """页眉那行：库里统计 + **当前单是谁**（点进去的文件夹，或检索栏锁着的那一单）。

        当前单常显（2026-09-11 审出）：不这么做，「归到订单 / 导入资料 / 导出订单」到底打在哪一单上
        就只能靠猜。2026-09-28 起当前单只来自「点进去」和「检索栏填完整订单号」，两样都是列表按它
        说的，原先那半句「未按它筛选」（单击选中而列表没缩）就不再有。
        """
        base = getattr(self, "_stats_base", "")
        oid = self.current_order_id()
        self._stats.setText(folder_text.stats_line(base, self._current_name(oid) if oid is not None else ""))

    @staticmethod
    def _index_data(conn, all_orders: list[dict] | None = None) -> dict:
        """客户 / 订单号名册要的数据（不碰控件，后台线程上也能调；摆在 `_apply_indexes`）。
        订单号名册只收有号的单（2026-10-23 起一单只有订单号；没有号的单不在里面，单据号也不再进来）。

        `all_orders`：调用方这一趟已经列出来的**全部**订单（检索栏全空时的订单列表），给了就不再
        查一遍 orders 表，按选择器的顺序（下单日期新的在前，同日 id 大的在前，空日期排后）重排
        （2026-10-04 卡顿与瘦身）。客户名册那条五表 UNION 也只跑一遍（原先跑两遍）。"""
        from bll.store import customer_overview
        from bll.store.order_ops import order_label, orders_for_selector

        choices = customer_overview.customer_choices(conn)
        name_index = customer_overview.customer_name_index(conn, choices)
        extras: dict = {}
        if all_orders is None:
            orders = orders_for_selector(conn, [])
            # 这个文件夹另记的号（2026-12-12 一个文件夹几个订单号）：名册也收，检索栏填它一样锁得住那一单（一条查询）
            from bll.store.order_ops import extra_nos_by_order

            extras = extra_nos_by_order(conn, [int(o["id"]) for o in orders]) if orders else {}
        else:
            orders = sorted(all_orders, key=_selector_key, reverse=True)
        order_index: dict = {}
        for o in orders:
            for raw in [o.get("order_no"), *(o.get("order_nos_extra") or extras.get(int(o["id"])) or [])]:
                no = str(raw or "").strip()
                if no:
                    order_index.setdefault(no, int(o["id"]))
        labels = list(order_index)
        return {
            "choices": choices,
            "name_index": name_index,
            "order_index": order_index,
            "order_contract": {int(o["id"]): str(o.get("order_no") or "").strip() for o in orders},
            "order_customer": {int(o["id"]): str(o.get("customer") or "") for o in orders},
            "labels": labels,
            "picker_labels": [(int(o["id"]), order_label(o)) for o in orders],
        }

    def _apply_indexes(self, data: dict) -> None:
        """名册与补全器摆上（选项没变就不重建，免得打断正在输入的补全）。界面线程上调。"""
        choices = data["choices"]
        self._customer_index = data["name_index"]
        if choices != self._customer_choices:
            self._customer_choices = choices
            self._customer_completer.model().setStringList(choices)
        self._order_index = data["order_index"]
        self._order_contract = data["order_contract"]
        self._order_customer = data["order_customer"]
        labels = data["labels"]
        if labels != self._order_labels:
            self._order_labels = labels
            self._order_completer.model().setStringList(labels)
        self._order_picker_labels = data["picker_labels"]

    def _fill_orders(self, orders: list[dict], filters) -> None:
        """订单文件夹：表格（详细信息）与卡片（大图标）**同一份行、同一个顺序**。

        行缓存在 `_order_rows`，已按 `_sort_key` 排好（`card_text.sort_orders`，表格与卡片
        共用这一个判据）；格子取 `card_text.order_values`（卡片「复制全部信息」复制的也是它）。
        当前单那一张 / 那一行选中并滚到眼前；缺值写「未提供」（铁律 3）。
        任务单张数不进这里（2026-09-25 去掉「任务单数」列）：`_sheet_counts` 由调用方在列订单时
        记下，只给「订单概况」那一句「其中 N 个已有任务单」用。
        """
        # 选中按「哪几单」记，不按「第几行」记（2026-09-24 P6 复核）：换了排序或刷新后行挪了位，
        # 表格的选中还留在原来那几个行号上，多选就落到了人从没点过的单上（选了 C、A，按订单号一排
        # 成了 A、B——右键「从列表中删除（2 条）」删的是 B）。重摆之前记下选中的单，摆完按 id 找回来，
        # 同文件表的 `keep`。卡片那边模型一重置选中就清空（不会错位，只会丢），一并按 key 找回来
        kept_rows = [_as_id(self._order_rows[i.row()].get("id"))
                     for i in self._orders_table.selectionModel().selectedRows()
                     if 0 <= i.row() < len(self._order_rows)]
        kept_cards = [_as_id(it.key) for it in self._order_grid.selected_items()]
        # 键盘停着的那一张 / 那一行也按「哪一单」记（2026-09-28 起它不再跟着当前单走，重摆后要找回来）
        cur_item = self._order_grid.current_item()
        cur_card = _as_id(cur_item.key) if cur_item is not None else None
        cur_r = self._orders_table.currentRow()
        cur_row = _as_id(self._order_rows[cur_r].get("id")) if 0 <= cur_r < len(self._order_rows) else None
        self._order_rows_all = [dict(o) for o in orders]
        group = self._inbox_filter()
        # 挂进项目的批次文件夹收进项目那一排（2026-12-13）：检索栏空着、没挑收件状态时不在这一格里列，有条件时照常列
        tucked = self._project_members if (not group and getattr(filters, "is_empty", lambda: False)()) else ()
        shown = [o for o in self._order_rows_all
                 if _as_id(o.get("id")) not in tucked
                 and (not group or card_text.inbox_group(self._inbox_level(_as_id(o.get("id")))) == group)]
        self._order_rows = [dict(o) for o in card_text.sort_orders(shown, self._sort_key,
                                                                   level_of=self._inbox_level)]
        table = self._orders_table
        table.blockSignals(True)
        try:
            table.setRowCount(len(self._order_rows))
            for r, o in enumerate(self._order_rows):
                for c, value in enumerate(card_text.order_values(o)):
                    table.setItem(r, c, QTableWidgetItem(str(value)))
                self._inbox_row_tip(r, o)
            table.fit_columns()
            self._select_order_rows(kept_rows, cur_row)
        finally:
            table.blockSignals(False)
        cards = card_text.folder_cards(self._order_rows, sort_key=self._sort_key, inbox=self._inbox.chip)
        if tucked or (not group and getattr(filters, "is_empty", lambda: False)()):
            # 项目卡片（2026-12-13）：检索栏空着、没挑收件状态时摆在最前（同挂进项目的批次收起来的那个条件）
            cards = card_text.with_projects(cards, self._project_cards())
        if self._set_folder_cards(cards):
            self._select_order_cards(kept_cards, cur_card)
        self._orders_listed = True
        # 人选着的几张（只是样子）原样找回来；什么都没选着时才把当前单（检索栏锁着的那一单）画成选中
        # ——不然每刷新一次就把人刚点的高亮拽回当前单上（2026-09-28 起选中与当前单是两回事）
        if not kept_cards and not kept_rows:
            self._sync_order_selection()
        # 2026-09-08 用户第 2 条：不再每次刷新念「共 N 个订单」。**但筛选状态必须留**——
        # 筛过的表看着和「订单丢了」一模一样，不说一声是要出事的；没筛就一个字不说。
        # 收件状态那一格也是筛选，照样说出来（那一句在 `folder_text.filter_note`，网页版同一份）
        self._set_note(self._orders_note, folder_text.filter_note(filters.describe() if filters is not None else "",
                                                                  self._inbox_filter()))
        self._count_badge.setText(str(len(self._order_rows)))
        self._count_badge.setVisible(True)
        self._order_grid.set_empty_text(self._grid_empty_text())
        self._emit_changed()

    @staticmethod
    def _set_note(label: QLabel, text: str) -> None:
        """列表头下面那两句小字：有话才露出来，没话就整行收起（不留一道空白）。"""
        label.setText(text)
        label.setVisible(bool(text))

    def _grid_empty_text(self) -> str:
        """一张卡片都没有时网格正中那句话：列不出要说原因；筛空了要说是筛的；
        库本来就空着就**一个字不说**（2026-09-08：「导入资料」是常驻按钮，不必每次再劝一遍）。"""
        # 那几句在 `folder_text.grid_empty_text`（2026-11-05 网页版对齐挪过去，网页版资源页同一份）
        return folder_text.grid_empty_text(self._orders_note.text(), self._db_why)

    def _fill_summary(self, overview: dict, order_rows: list[dict], sheet_counts: dict[int, int],
                      counts: dict) -> None:
        """订单概况：文件夹里看这一单；范围视图看当前客户 / 检索范围的汇总；列表层跟着当前单。
        缺值写「未提供」（铁律 3）。"""
        oid = self._panel_order_id(order_rows)
        self._panels_subject = _SCOPE if self._folder_key == _SCOPE else oid
        order = self._row_of(order_rows, oid) if oid is not None else None
        if order is None and self._folder_key is None:
            # 订单号框锁着一单、它却被别的条件筛出了列表：`overview["order"]` 是按检索栏算的，还认得它
            order = overview.get("order") if isinstance(overview, dict) else None
        # 那几行字只在 `bll/widgets/folder_text.py` 拼（2026-10-26，网页版资源页同一份）
        if order:
            lines = folder_text.order_summary_lines(order, counts)
            self._summary_title.setText(folder_text.order_summary_title(order))
        else:
            customer = overview.get("customer") if isinstance(overview, dict) else None
            stats = overview.get("stats") if isinstance(overview, dict) else {}
            name = (customer or {}).get("name") if customer else ""
            lines = folder_text.scope_summary_lines(self._where_text(), order_rows, sheet_counts, stats or {})
            self._summary_title.setText(folder_text.scope_summary_title(name))
        self._summary.setText("\n".join(lines))
        self._sync_status_widgets(order or None)
        self._sync_private_btn(order if isinstance(self._folder_key, int) else None, counts)

    def _fill_log(self, rows: list[dict]) -> None:
        self._log_rows = [dict(r) for r in rows]
        self._log_table.setRowCount(len(self._log_rows))
        for r, row in enumerate(self._log_rows):
            for c, value in enumerate(folder_text.log_values(row)):
                self._log_table.setItem(r, c, QTableWidgetItem(str(value)))
        self._log_table.fit_columns()
        self._log_note.setText(folder_text.log_note(self._where_text(), len(self._log_rows)))

    def _resync_opened(self, conn) -> list[str]:
        """本会话用外部程序打开过的文件：本地改了就回传云端。返回中文说明列表（只列真回传了的）。"""
        return self._resync_files(conn, dict(self._opened_file_ids))

    @staticmethod
    def _resync_files(conn, opened: dict) -> list[str]:
        """`_resync_opened` 的本体：`opened` 是 id → 打开时那条路径的一份**拷贝**（后台那一趟在线程上调它，
        不读页面上的字典）。"""
        if not opened:
            return []
        from bll.store import blobs

        said: list[str] = []
        for fid, opened_at in list(opened.items()):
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
        """「同步到云端」按钮：把文件页签当前列出的文件里本地改过的都回传。返回中文小结。

        2026-10-04 卡顿与瘦身 W05：整趟挪进 `upload_tasks.run_task`（后台线程，进度圈与上传共用）。
        原先在界面线程上逐份 `resync_if_changed`——每份一次主键查询，范围视图列着 500 份时
        40 ms 的线路上僵 22 秒；现在一条 `WHERE id IN (…)`（每 500 个一批）取回新鲜的行，
        **本机根本没有实体的那几份不往下走**（0 个来回），本会话「用电脑程序打开」过的那几份按
        **打开的那一份**（缓存里的副本）查——原先只看归档 / 原件，人改的那份它从来不看，
        还接着说「本地都没有改动」。没有候选也照样开库（连不上库的原因要说出来）。
        `upload_tasks.SYNC` 时当场跑完、返回结果那句话；真在线程上跑时返回「正在同步…」。
        """
        from activity import upload_tasks
        from activity.file_fetch import plain_failure, quitting

        if self._feat.off("orders.cloud"):
            said = self._feat.said("orders.cloud")
            self._hint.setText(said)
            return said
        rows = self._selected_files() or list(self._files)
        if not rows:
            # 列文件那步连不上库时 self._files 就是空的，「没有文件」是假话（2026-09-15）；
            # 文件夹还在后台读时也是空的（W13），同样不许说「没有」
            if self._db_why:
                said = f"列不出文件：打不开数据库——{self._db_why}"
            elif self._folder_loading is not None:
                said = "这一单的文件还没列出来，没有同步。"
            else:
                said = "文件页签里没有文件。"
            self._hint.setText(said)
            return said
        if getattr(self, "_sync_running", False):
            return ""                               # 上一趟还在传：这一下不算
        listed = [(int(r["id"]), str(r.get("file_name") or r["id"])) for r in rows
                  if _as_id(r.get("id")) is not None]
        opened = dict(self._opened_file_ids)
        label = "正在同步到云端"

        def job(conn, _report):
            from bll.store import blobs

            fresh = blobs.rows_for_resync(conn, [fid for fid, _n in listed])
            changed: list[str] = []
            failed: list[str] = []
            for fid, shown in listed:
                db_row = fresh.get(fid)
                if db_row is None:
                    continue                        # 库里已经没有这一行（别处删了）
                tries: list[tuple[str, dict | None]] = []
                if opened.get(fid):
                    tries.append((str(opened[fid]), db_row))
                local = blobs._local_path_of(db_row)          # noqa: SLF001 - 只看本机有没有实体，零个来回
                if local and local != (tries[0][0] if tries else ""):
                    # 打开过的那份先查过（可能刚回传、改了库里那一行），这一份就重新查一次行
                    tries.append(("", None if tries else db_row))
                for local_path, row in tries:
                    ok, note = blobs.resync_if_changed(conn, fid, local_path=local_path, row=row)
                    if ok:
                        changed.append(shown)
                        break
                    if "没能回传" in note or "读不了" in note:
                        failed.append(f"{shown}：{note}")
                        break
            return (changed, failed), "", True

        outcome: list = []

        def on_done(payload, note, _ok):
            self._sync_running = False
            btn = getattr(self, "_sync_btn", None)
            if btn is not None:
                btn.setEnabled(True)
            if not isinstance(payload, tuple):
                # 没跑成（连不上库 / 出错）：原因原样交出去（DbUnavailable 的中文原因，铁律 6）
                said = plain_failure(note, label, "同步到云端") or "同步到云端没做成。"
                self._hint.setText(said)
                outcome.append(said)
                return
            changed, failed = payload
            if changed:
                said = f"已回传 {len(changed)} 份改过的文件：" + "、".join(changed)
            else:
                said = f"检查了 {len(rows)} 份文件，本地都没有改动，云端已是最新。"
            if failed:
                said += "；" + "；".join(failed)
            outcome.append(said)
            if quitting():
                return                              # 程序正在退出：不再连库刷新（2026-10-04 复核）
            self.refresh()
            self._hint.setText(said)

        self._sync_running = True
        btn = getattr(self, "_sync_btn", None)
        if btn is not None:
            btn.setEnabled(False)
        try:
            upload_tasks.run_task(self, job, label=label, on_done=on_done)
        except Exception:  # noqa: BLE001 - 起不了任务也不能让按钮永远灰着
            _log.exception("同步到云端起不了后台任务")
            on_done([], f"{label}时出错了。", False)
        if outcome:                                 # 当场跑完了（SYNC）
            return outcome[0]
        said = "正在同步到云端……"
        self._hint.setText(said)
        return said

    def _change_doc_kind(self, rows: list[dict], kind: str = "") -> str:
        """改选中文件的单据类型（用户第 1 条）。`kind` 空则弹选择框（离屏测试直接传码）。
        弹框问的那条路归「改订单信息」那把岗位钥匙（已制合同的放进 / 移出各自过 `orders.final`）。"""
        if not rows:
            said = folder_actions.NO_FILES_PICKED
            self._hint.setText(said)
            return said
        from bll.store.customer_overview import DOC_KIND_ZH, FINAL_CONTRACT_KIND

        if kind not in (FINAL_CONTRACT_KIND, "unknown") and self._feat.off("orders.edit"):
            said = self._feat.said("orders.edit")
            self._hint.setText(said)
            return said
        if not kind:
            if not self._exec_dialogs:
                return "没有指定单据类型。"
            from PySide6.QtWidgets import QInputDialog

            labels = [DOC_KIND_ZH[k] for k in _EDITABLE_DOC_KINDS]
            current_zh = str(rows[0].get("doc_kind_zh") or "")
            start = labels.index(current_zh) if current_zh in labels else 0
            choice, ok = QInputDialog.getItem(self, folder_actions.DOC_KIND_TITLE,
                                              folder_actions.doc_kind_prompt(len(rows)), labels, start, False)
            if not ok or not choice:
                return ""
            kind = _EDITABLE_DOC_KINDS[labels.index(choice)]
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            # AI 直传 kind 也走这里：原因要进返回值，模型才拿得到（2026-09-15）
            said = f"打不开数据库，单据类型没改成：{errtext.said(exc)}"
            self._hint.setText(said)
            return said
        try:
            said = folder_actions.set_doc_kinds(conn, [int(r["id"]) for r in rows], kind)
        finally:
            conn.close()
        self.refresh()
        self._hint.setText(said)
        return said

    # 「填单据号」（`doc_no_dialog` / `set_doc_no`）2026-10-23 删了：单据号随「只用订单号」一起弃用

    def _order_row_index(self, row: dict) -> int:
        """一条订单行在表里的行号（按 id 找；找不到返回 -1）。右键菜单只拿得到行内容。"""
        oid = _as_id((row or {}).get("id"))
        if oid is None:
            return -1
        for i, o in enumerate(self._order_rows):
            if _as_id(o.get("id")) == oid:
                return i
        return -1

    def _orders_menu_extra(self, menu, rows: list[dict], *, navigate: bool = False,
                           say=None) -> None:
        """订单菜单（卡片右键 / 「···」/ 表格右键 / 面包屑上的「···」/ 首页卡片右键，同一份）的后半截。

        `navigate=True` 是首页那一网格装的：首页上没有文件夹可进，「看这一单的文件」要跳到资源页再进。
        `say`：菜单装在别的页上（首页）时那一页说话的口子。这几项的结果句原先只写进资源页自己的
        提示条——人在首页上点了，什么都看不见（P6 复核）；给了 `say` 就同一句也交给它。
        """
        def run(fn):
            def go(*_args):
                try:
                    said = fn()
                except OSError as exc:             # 库连不上这类：原因本来就是中文人话
                    said = f"没做成：{errtext.said(exc)}"
                    if say is None:                # 资源页自己的菜单：照样写进本页提示条，别吞掉
                        self._hint.setText(said)
                if say is not None and isinstance(said, str) and said:
                    say(said)
            return go

        # 「这一单」是哪一单（2026-09-24 P6 复核）：菜单交来的 `anchor_row`——右键 / 「···」点在
        # 哪一张就是哪一张，菜单键弹出时是键盘停着的那一张（`table_menu.RowMenu._anchor_number`）。
        # 原先一律拿选中的第一行：多选了 C、B，在 B 上右键，「打开」「复制」打在 B 上，这几项却打在
        # C 上。没有 `anchor_row`（直接拿一个空菜单来调的）就只认正好一行；选了好几单又说不清是
        # 哪一张时，这几项灰着——不替人挑一单（2026-09-28 铁律 12：灰着不说为什么）。
        if hasattr(menu, "anchor_row"):
            anchor = menu.anchor_row if isinstance(menu.anchor_row, dict) else None
        else:
            anchor = rows[0] if len(rows) == 1 else None
        one = [anchor] if anchor is not None else []

        def only_one(act, extra_ok: bool = True) -> None:
            act.setEnabled(bool(one) and extra_ok)

        # 「按这一单收窄」从单击挪到这里（2026-09-11 用户第 5 条）：单击只选中，
        # 要改变看到的范围得明确点一下——筛选会让别的订单从眼前消失，不该是误触的结果。
        i = self._order_row_index(anchor) if anchor is not None else -1
        act = menu.addAction("只看这一单", run(lambda: self._filter_by_order_row(i)))
        only_one(act, i >= 0)
        customer = str((anchor or {}).get("customer") or "").strip()
        act = menu.addAction(f"只看客户「{customer}」" if customer else "只看这个客户",
                             run(lambda: self._filter_by_order_row(i, by_customer=True)))
        only_one(act, i >= 0 and bool(customer))
        # 原「打开订单文件夹」（本机归档目录）2026-09-15 删；2026-09-24 起这一项**真的进这一单的文件夹**
        # （此前它只是按号筛了一下，悬停说的和做的不是一回事）
        act = menu.addAction("看这一单的文件",
                             run(lambda: self._enter_folder_of_row(anchor or {}, navigate)))
        only_one(act)
        # 车间任务单（2026-12-02 车间草稿本）：去「车间」页选中这一单排在最前的那张生产任务单。没有订单号的单
        # 不摆（任务单挂在订单号上）；岗位用不了车间、外协人员也不摆（同侧栏那一项，`shop_activity.shop_visible`）
        shop_no = str((anchor or {}).get("order_no") or "").strip()
        if shop_no:
            from activity.shop_activity import shop_visible

            if shop_visible():
                menu.addAction("车间任务单", run(lambda: self._open_shop(shop_no)))
        # 改订单信息那几项（填 / 改订单号、客户资料、改状态）按岗位摆（`orders.edit`，2026-11-02）
        if self._feat.ok("orders.edit"):
            # 订单号（2026-10-23）：这一单有号写「改订单号…」，没有写「填订单号…」（同订单概况那颗键）
            has_no = bool(str((anchor or {}).get("order_no") or "").strip())
            only_one(menu.addAction(f"{_CHANGE_NO_LABEL if has_no else _FILL_NO_LABEL}…",
                                    run(lambda: self._rename_for_rows(one))))
            only_one(menu.addAction("客户资料…", run(lambda: self._customer_for_rows(one))))
            # 改状态（2026-10-12 用户「订单文件夹中的状态一栏现在没法调」）：作用在选中的那几单（右键点在没选中的
            # 那一张上会先选中它，`RowMenu.build_menu`），当前那个状态打勾；几单状态不一样时一个都不勾。
            # 2026-10-24 起只摆能手改的两种（`card_text.MANUAL_STATUSES`）：信息补充中 / 信息N次补充完成由收件箱自动标
            targets = [r for r in rows if _as_id(r.get("id")) is not None]
            status_menu = menu.addMenu(f"改状态（{len(targets)} 单）" if len(targets) > 1 else "改状态")
            current = {card_text.canonical_status(r.get("status")) for r in targets}
            for code in card_text.MANUAL_STATUSES:
                act = status_menu.addAction(_STATUS_ZH[code],
                                            run(lambda c=code: self._set_status_for_rows(targets, c)))
                act.setCheckable(True)
                act.setChecked(current == {code})
            status_menu.setEnabled(bool(targets))
        self._project_menu(menu, rows, run)
        # 2026-09-20：顶栏那两个键并成「导出订单/合同」跳格式页之后，**按库里这一单直接出单据**
        # 那条路（建号 → 没价转报价页 → 表单 → 确定性渲染，零模型）在界面上就没有入口了。
        # 它不是旧功能的残余：它读的是人核过的库内明细与报价，比「让模型再读一遍原件」确定
        # （铁律 1），而且报价页的「报价完成，回去出单」整条回程全靠它起头——没有起头的人，
        # 那条回程就是本仓反复记的「写好了没人调用 = 这个功能不存在」。所以挪到这儿，没有删。
        # 这个岗位用不了「导出订单 / 合同」就根本不摆这两项（2026-11-02）
        if self._feat.ok("orders.export"):
            menu.addSeparator()
            for key, what in (("order", "订单"), ("contract", "合同")):
                act = menu.addAction(f"按库里这一单出{what}…",
                                     run(lambda k=key: self._export_row_doc(one, k)))
                only_one(act)

    def _project_menu(self, menu, rows: list[dict], run) -> None:
        """订单菜单里的「项目文件夹」（2026-12-13）：挂进 / 挪到哪个项目、移出项目，作用在选中的那几单。
        没有项目、岗位用不了项目文件夹、外协人员都不摆。判据与写都在 `bll/projects/link`。"""
        from bll.auth import limits

        projects = [dict(r) for r in self._projects]
        targets = [_as_id(r.get("id")) for r in rows if _as_id(r.get("id")) is not None]
        if not projects or not targets or not self._feat.ok("orders.projects") or limits.read_only():
            return
        sub = menu.addMenu(f"项目文件夹（{len(targets)} 单）" if len(targets) > 1 else "项目文件夹")
        for r in projects:
            sub.addAction(f"挂进「{r['name']}」", run(lambda k=r["key"]: self._link_rows_to_project(targets, k)))
        sub.addSeparator()
        act = sub.addAction("移出项目", run(lambda: self._link_rows_to_project(targets, "")))
        act.setEnabled(any(t in self._project_members for t in targets))

    def _link_rows_to_project(self, order_ids: list[int], key: str) -> str:
        """把这几单挂进 `key`（已在别的项目里的挪过来）；`key` 空 = 移出项目。回中文结果，写进提示条。"""
        from bll.projects import link
        from bll.store import db

        said: list[str] = []
        conn = db.connect()
        try:
            for oid in order_ids:
                said.append(link.move(conn, key, oid) if key else link.unlink(conn, oid))
        finally:
            conn.close()
        self.mark_folders_dirty()
        self.refresh()
        text = "；".join(s.rstrip("。") for s in said if s) + "。"
        self._hint.setText(text)
        return text

    def install_folder_menu(self, view, *, on_result=None, from_elsewhere: bool = False):
        """给一张订单卡片网格装上**同一份**订单菜单（资源页自己那张、首页那张都走这里）。

        `from_elsewhere=True`（首页）：「打开」「看这一单的文件」跳到资源页再进那个文件夹；
        「问 AI」由调用方自己接（首页有首页的接法）。
        """
        menu = install_card_menu(
            view, kind="order", label="订单",
            on_delete=self._delete_order_rows, on_result=on_result or self._hint_later,
            extra=lambda m, rows: self._orders_menu_extra(
                m, rows, navigate=from_elsewhere, say=on_result if from_elsewhere else None),
            on_open=self._open_order_elsewhere if from_elsewhere else self._open_order_target,
            delete_feature="orders.delete")
        if not from_elsewhere:
            menu.ask_ai.connect(self.ask_ai)
        return menu

    @staticmethod
    def _target_id(target):
        """菜单第一项「打开」交来的东西：卡片上是整张卡片（`CardItem`），表格上是那一行。"""
        if isinstance(target, CardItem):
            return _as_id(target.key) if target.kind == "folder" else None
        if isinstance(target, dict):
            return _as_id(target.get("id"))
        return None

    def _open_order_target(self, target) -> str:
        if isinstance(target, CardItem) and target.kind == "project":
            return self.enter_project(card_text.project_key_of(target.key))      # 项目卡片右键「打开」（2026-12-13）
        oid = self._target_id(target)
        if oid is None:
            return "没有选中订单。"
        return self.enter_folder(oid)

    def _open_order_elsewhere(self, target) -> str:
        """首页上点「打开」：跳到资源页并进那个文件夹（壳层接 navigate，结果那句由它说）。"""
        oid = self._target_id(target)
        if oid is None:
            return "没有选中订单。"
        self.go("orders", {"order_id": oid, "focus": "folder"})
        return ""

    def _enter_folder_of_row(self, row: dict, navigate: bool = False) -> str:
        if navigate:
            return self._open_order_elsewhere(row)
        return self._open_order_target(row)

    def _open_shop(self, order_no: str) -> str:
        """订单右键「车间任务单」：跳到车间页、选中这一单排在最前的那张（结果那句由车间页说）。"""
        self.go("shop", {"order_no": order_no})
        return ""

    # 下面四个是订单右键里「只对一单做」的几项。2026-09-28 起它们**按那一行的 id 做**：不进文件夹、
    # 不改当前单、不往检索栏里写字（同资源管理器：右键菜单作用在鼠标下那一张上）。原先先 `pick_order`
    # 把它锁成当前单再做，菜单还开着的时候就连一次库、查七条，而且把当前单悄悄换了

    def _export_row_doc(self, rows: list[dict], form_key: str) -> str:
        """订单右键「按库里这一单出订单 / 合同」：按这一行的 id 走 `_export_doc`。"""
        oid = _as_id(rows[0].get("id")) if rows else None
        if oid is None:
            return "没有选中订单。"
        return self._export_doc(form_key, oid)

    def _rename_for_rows(self, rows: list[dict]) -> str:
        """订单右键「填订单号 / 改订单号」：填 / 改这一行那一单的号。"""
        oid = _as_id(rows[0].get("id")) if rows else None
        if oid is None:
            return "没有选中订单。"
        return self.rename_order(oid)

    def _set_status_for_rows(self, rows: list[dict], status: str) -> str:
        """订单右键「改状态」：改这几行那几单。"""
        ids = [oid for oid in (_as_id(r.get("id")) for r in rows) if oid is not None]
        if not ids:
            return "没有选中订单。"
        return self.set_order_status(ids, status)

    def set_order_status(self, order_ids, status: str) -> str:
        """改一单或几单的状态（右键「改状态」、订单概况那一格、测试都走这里；判据在 `order_ops.set_status`）。
        返回中文结果（也写进提示条）。"""
        from bll.store import db
        from bll.store.order_ops import set_status

        if self._feat.off("orders.edit"):
            said = self._feat.said("orders.edit")
            self._hint.setText(said)
            return said
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，状态没改成：{errtext.said(exc)}"
            self._hint.setText(said)
            return said
        try:
            said = set_status(conn, order_ids, status)
        except ValueError as exc:
            said = errtext.said(exc)
        finally:
            conn.close()
        self.refresh()
        self._hint.setText(said)
        self.notify_stage_changed()          # 首页那份文件夹列表跟着重列（库里的东西变了）
        return said

    def _customer_for_rows(self, rows: list[dict]) -> str:
        """订单右键「客户资料」：看**这一单的**客户（不是检索栏里填着的那一个，也不是当前单的）。"""
        if not rows:
            return "没有选中订单。"
        name = str(rows[0].get("customer") or "").strip()
        if not name:
            # 不退回「当前客户」：那是别的单的客户，打开它就是打错了人
            from bll.widgets.customer_profile_text import ROW_NO_CUSTOMER

            said = ROW_NO_CUSTOMER
            self._hint.setText(said)
            return said
        return self.customer_profile_dialog(name)

    def _on_order_card_open(self, item) -> None:
        if isinstance(item, CardItem) and item.kind == "project":
            self.enter_project(card_text.project_key_of(item.key))
        elif isinstance(item, CardItem) and item.kind == "folder" and item.key is not None:
            self.enter_folder(item.key)

    def _filter_by_order_row(self, row: int, *, by_customer: bool = False) -> str:
        """右键「只看这一单 / 只看这个客户」：把条件填进检索栏并刷新（即从前点击的行为）。

        返回中文结果（也写进底栏）——筛选会让别的行消失，不说一声和「订单丢了」长得一样。
        """
        if not (0 <= row < len(self._order_rows)):
            said = "没有选中订单。"
            self._hint.setText(said)
            return said
        picked = self._order_rows[row]
        # 不另记「点中的那一单」（2026-09-28 起没有这回事）：填进订单号框的完整订单号本来就是锁定。
        # 填哪一格、说哪一句只在 `folder_text.narrow_plan`（网页版同一份）：只按客户看就清掉订单号框
        # （不能还叠着上一个订单号的筛选）；没有订单号的单填不进订单号框，退而求其次按客户收窄并如实说
        customer, no, said = folder_text.narrow_plan(picked, by_customer=by_customer)
        if customer is None and no is None:
            self._hint.setText(said)
            return said
        if no is not None:
            if no:
                self._f_order_no.setText(no)
            else:
                self._f_order_no.clear()
        if customer is not None:
            self._f_customer.setText(customer)
        self.refresh()
        self._hint.setText(said)
        return said

    def _on_order_row_activated(self, row: int, col: int = 0) -> None:  # noqa: ARG002
        """双击订单行 = 进这一单的文件夹（2026-09-08 用户第 1 条：双击订单要看到对应的图纸与合同）。

        2026-09-24 起不再往检索栏里写号：文件夹本身就只列这一单的文件，不必靠筛选。
        """
        if not (0 <= row < len(self._order_rows)):
            return
        self.enter_folder(self._order_rows[row].get("id"))

    def _after_ledger(self) -> None:
        self._set_note(self._ledger_note, self._selection_text())
        # 2026-09-08 用户第 2 条：「共 N 个订单，但…」「库里还没有单据…」这类每次刷新都要
        # 念一遍的提示全部删掉。数目自己看就是了；底栏只留**操作结果**（导入了几份、
        # 换号成功没有），刷新本身不再往那儿写字。
        self._hint.clear()
        self._bar.clear()

    def _selection_text(self) -> str:
        """检索栏锁定了谁：给列表头的小字用。没有就**什么都不说**（2026-09-08）。

        2026-09-28 起单击只改选中的样子，原先那半句「资源列表里选中了 X（只是选中，没有按它筛选…）」
        跟着没了——选中了哪一张，高亮本身就说了，不另写一句。
        """
        text = self._f_customer.text().strip()
        customer = self._customer_index.get(text, "") if text else ""
        scoped = self.scoped_order_id()
        return folder_text.selection_text(
            customer, self._order_contract.get(scoped, "") if scoped is not None else None)

    def _where_text(self) -> str:
        """**列出来的这些东西**是谁名下的：文件夹里是那一单；检索栏锁了单号 / 客户就点名，
        否则说筛选条件，再否则说「库里」。

        照的是 `scoped_order_id()`（文件夹 / 检索条件），不是 `current_order_id()`（2026-09-11 到 09-28 之间它含点中的行）
        ——2026-09-11 起单击只选中不筛选，拿当前单说事就会出现「X 名下还没有文件」
        配着一张列着全库文件的表，是在报假位置。
        """
        oid = self.scoped_order_id()
        no = self._order_contract.get(oid, "") if oid is not None else ""
        text = self._f_customer.text().strip()
        customer = self._customer_index.get(text, "") if text else ""
        if not customer and oid is not None:
            customer = self._order_customer.get(oid, "")
        active = self._filters.describe() if self._filters is not None else ""
        return folder_text.where_text(order_no=no, in_folder=isinstance(self._folder_key, int),
                                      customer=customer, describe=active)

    def _fill_files(self, overview: dict) -> None:
        """文件：表格（详细信息，七列）与卡片（大图标）同一批、选中互相跟着走。"""
        keep = set(self._selected_file_ids())
        files = [self._shown_file(f) for f in (overview.get("files") or [])]
        self._files = files
        self._files_scope = self._folder_key
        self._files_why = ""
        table = self._files_table
        self._syncing_files = True
        try:
            table.setRowCount(len(files))
            for r, f in enumerate(files):
                for c, value in enumerate(card_text.file_values(f)):
                    item = QTableWidgetItem(str(value))
                    if c == 0:
                        # 悬停不再显示本机路径（多数是别台机器上的 D:\ 路径或一条若依 URL），
                        # 说的是这份文件在云端的状态（2026-09-15）
                        item_data_tip(item, history_cloud(f))     # 数据，不是说明（网页版同一份）
                    table.setItem(r, c, item)
            table.fit_columns()
            self._file_grid.set_items(card_text.file_cards(files, actions=self._redraw.actions(self._folder_key)))
            self._select_files(keep)
        finally:
            self._syncing_files = False
        note = folder_text.files_note(self._where_text(), len(files))
        self._files_note.setText(note)
        self._file_grid.set_empty_text("" if files else note)
        self._preview_schedule()
        # 「自动制图」：这一单的文件里认过的读回来、没认过的排进后台（不在某一单的文件夹里 = 停下）
        self._redraw.on_files(self._folder_key if isinstance(self._folder_key, int) else None, files)
        if isinstance(self._folder_key, int):
            # 订单助手（2026-12-14 项目里的一批）：文件读出来了 / 变了——有哪几份加工图、画过没有、存没存过本厂订单
            self.folder_state_changed.emit(int(self._folder_key))

    def _on_redraw_changed(self, oid) -> None:
        """这一单卡片上的「自动制图」变了（认出了一份 / 画完了一份）：只换文件卡片那几张，选中照留。"""
        if not isinstance(self._folder_key, int) or _as_id(oid) != self._folder_key:
            return
        keep = set(self._selected_file_ids())
        self._syncing_files = True
        try:
            if self._file_grid.set_items(card_text.file_cards(self._files,
                                                              actions=self._redraw.actions(self._folder_key))):
                self._select_files(keep)
        finally:
            self._syncing_files = False

    def _on_file_action(self, item) -> None:
        if isinstance(getattr(item, "row", None), dict) and getattr(item, "action", ""):
            self.auto_draw(item.row)

    def auto_draw(self, row) -> str:
        """「自动制图」：照这家公司的绘图标准把这份手画图画成 DXF，人在确认窗里核过才画，画好了存进这个文件夹。
        返回中文一句话（这个岗位用不了：只说那一句）。"""
        if self._feat.off("orders.redraw"):
            said = self._feat.said("orders.redraw")
            self._hint.setText(said)
            return said
        return self._redraw.start(row)

    @property
    def redraw_folder(self) -> RedrawFolder:
        """「自动制图」的调度（主窗口关窗时请它停、等它停）。"""
        return self._redraw

    def _shown_file(self, f: dict) -> dict:
        """摆出来之前的两处口径（只改显示用的那一份，不动库）：

        - 在某一单的文件夹里，文件是经五路并集之一挂到这一单的：有的只是「由它解析出的任务单 /
          料单 / 合同」挂在这一单，`files.order_id` 自己是空的——「所属订单」那格写「未归属」
          就是当着这一单的面说它不属于这一单。写这一单的名字；
        - 单据类型码翻不出中文（插件直写进共库的码）：数据层（`customer_overview.doc_kind_zh`）
          已写成「未知类型」；这里只兜一道底——万一交来的还是英文码，照同一个说法写，
          **不把英文码摆给人看**（铁律 6），表格、卡片、复制出来的是同一句话。
        """
        folder = ((self._row_of(self._order_rows, self._folder_key) or {})
                  if isinstance(self._folder_key, int) else None)
        return folder_text.shown_file(f, folder)

    # ================================================================ 当前客户 / 当前单（从检索栏推）

    @staticmethod
    def _row_of(rows: list[dict], oid):
        if oid is None:
            return None
        for row in rows or ():
            if _as_id(row.get("id")) == oid:
                return row
        return None

    def _row_listed(self, rows: list[dict], oid) -> bool:
        return self._row_of(rows, oid) is not None

    def folder_key(self):
        """现在在哪一层：None = 订单文件夹列表；订单 id = 那一单的文件夹；"scope" = 当前范围的全部文件。"""
        return self._folder_key

    def scoped_order_id(self) -> int | None:
        """**列出来的东西**是哪一单的：文件夹里是那一单；列表层只认检索栏订单号框里的文本。
        没锁定返回 None。

        与 `current_order_id()` 的分工：本函数回答「现在列出来的是哪一单的东西」（那几句「XX 名下
        还没有文件」必须照它说），那边回答「操作打在哪一单上」。2026-09-11 到 2026-09-28 之间两者在
        列表层会不一样（单击选中了 A，列表仍是全部）；2026-09-28 起单击不再定当前单，两者又是同一个，
        两个名字都留着，调用方问的是哪件事照旧看得出来。
        """
        if isinstance(self._folder_key, int):
            return self._folder_key
        return self._search_box_order()

    def _search_box_order(self) -> int | None:
        """检索栏「订单号」框里的文本（折过）**精确**等于某一单的订单号时那一单（2026-10-23 起不再认单据号）。"""
        return self._lookup_order_no(self._order_index, self._f_order_no.text())

    @staticmethod
    def _lookup_order_no(index: dict, text: str) -> int | None:
        """订单号**精确**认出是哪一单；认不出 None。首页那一趟在后台线程上用同一份判据。
        先按折过的比（`order_ops.normalize_order_no`：去空白、大写、`JX….1` 只留订单号），再按原样比。"""
        raw = str(text or "").strip()
        if not raw:
            return None
        from bll.store.order_ops import normalize_order_no

        hit = index.get(normalize_order_no(raw))
        return hit if hit is not None else index.get(raw)

    def current_order_id(self) -> int | None:
        """当前单（2026-09-28 用户：单击不许有任何后台动作，同资源管理器）：
        - 在某一单的文件夹里：就是那一单（点进去的那个文件夹）；
        - 在列表层 / 范围视图里：检索栏「订单号」框里填了完整订单号的那一单；
        - 都没有：None。

        原先还认「列表里点中的那一行 / 那张卡片」（2026-09-08 为没有号的单加的）：单击一下就换了
        当前单，连一次库、查七条。现在没有订单号的单靠「点进它的文件夹」成为当前单（2026-10-23 起不再补
        LS 临时号）。**退回列表就不再有当前单**（除非检索栏锁着），不留一个看不见的「上回点进去过的」。
        """
        if isinstance(self._folder_key, int):
            return self._folder_key
        return self._search_box_order()

    def _order_no_of(self, oid) -> str:
        """这一单的订单号（没号如实给空串，铁律 3）。是当前单时同 `current_order_no`。"""
        if oid is None:
            return ""
        if oid == self.current_order_id():
            return self.current_order_no()
        return self._order_contract.get(oid, "")

    def _order_said(self, oid) -> str:
        """说到这一单时的叫法（`order_ops.order_said`：有号「订单号「JX…」」，没号用客户与项目认），
        照名册与列着的那一行说，不查库。"""
        from bll.store.order_ops import order_said

        row = dict(self._row_of(self._order_rows_all, oid) or self._row_of(self._order_rows, oid) or {})
        row.setdefault("customer", self._order_customer.get(oid, ""))
        row["order_no"] = self._order_no_of(oid)
        return order_said(row)

    def current_order_no(self) -> str:
        """当前单的订单号。没有订单号的单如实返回空串（调用方显示「未提供」，铁律 3）。"""
        oid = self.current_order_id()
        if oid is None:
            return ""
        mapped = getattr(self, "_order_contract", {}).get(oid)
        if mapped is not None:
            return mapped
        from bll.store.order_ops import normalize_order_no

        return normalize_order_no(self._f_order_no.text())

    def current_order_context(self) -> dict:
        """给其他页用的「当前单」（经壳层 MainWindow.order_context 转交，页面之间不互相引用）。
        `order_no` 是订单号（没有就是空串）；2026-10-23 起不再带 `doc_no`（单据号弃用）。"""
        oid = self.current_order_id()
        row = next((o for o in self._order_rows if o.get("id") is not None and int(o["id"]) == oid), {}) \
            if oid is not None else {}
        return {
            "order_id": oid,
            "order_no": self.current_order_no(),
            "customer": self.current_customer(),
            "project": str(row.get("project_name") or ""),
            # 当前单从哪来（2026-12-12，明言AI 的环境快照照它说）：folder 点进去的文件夹 / search 检索栏里填着的订单号；
            # 判据同 `current_order_id`，不连库
            "source": ("folder" if isinstance(self._folder_key, int) else ("search" if oid is not None else "")),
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

    def _how_to_pick(self) -> str:
        """「为什么没有当前单」只有这一句（填订单号 / 删除 / 导出订单合同 / 进文件夹 / 报价共用，
        句式在 `_no_current`），措辞不同、说法必须一致（2026-09-15 那条）。

        2026-09-28 起单击不再定当前单，原先那句「在资源页点中那一行或那张卡片…」成了假话；按界面文字
        新规矩只说原因（事实），不说「去哪儿点哪儿」。"""
        return "没有打开哪一单的文件夹，检索栏「订单号」里也没有完整订单号"

    def _no_current(self, undone: str) -> str:
        """没有当前单时那几条拒绝的句式只此一处：「没有当前单，<哪件事没做>：<为什么>。」
        只说结果与原因，不接「再点「X」」「先选一单再…」这类下一步（2026-09-28 界面文字新规矩；
        而且单击不再定当前单之后，「选中一单」也帮不上忙了）。说完顺手写上提示条。"""
        said = f"没有当前单，{undone}：{self._how_to_pick()}。"
        self._hint.setText(said)
        return said

    def _pick_target_order(self, *, always_ask: bool = False) -> tuple[int | None, bool]:
        """归属目标：有当前单就是它；否则弹订单清单让人挑（含取消归属）。返回 (order_id, 用户没取消)。

        `always_ask=True`（在文件夹 / 范围视图里「归到订单」）：**总是问**——在某一单的文件夹里
        归到当前单等于归回它自己，点了什么都没发生；清单里先指着这一单，挑别的才算挪走。
        """
        oid = self.current_order_id()
        if oid is not None and not always_ask:
            return oid, True
        candidates = list(getattr(self, "_order_picker_labels", []))
        if not candidates:
            # 列不出 ≠ 没有：连不上库时候选表是空的，不能让人去「新建订单」（2026-09-15）
            self._hint.setText(folder_text.orders_unavailable(self._db_why) if self._db_why
                               else "库里没有订单。")
            return None, False
        if not self._exec_dialogs:
            # 离屏 / 测试：模态框 exec 会卡住事件循环（口径同 _new_order_dialog）；直接归属走 bind_files_to()
            self._hint.setText("离屏模式不弹对话框。")
            return None, False
        if self._filters is not None and self._filters.order_ids and not always_ask:
            wanted = set(self._filters.order_ids)
            narrowed = [(i, label) for i, label in candidates if i in wanted]
            candidates = narrowed or candidates
        from PySide6.QtWidgets import QInputDialog

        labels = [folder_actions.UNBIND_LABEL] + [label for _i, label in candidates]
        start = 0
        if always_ask and oid is not None:
            start = next((n + 1 for n, (i, _l) in enumerate(candidates) if i == oid), 0)
        choice, ok = QInputDialog.getItem(self, folder_actions.BIND_TITLE, folder_actions.BIND_PROMPT,
                                          labels, start, False)
        if not ok:
            return None, False
        i = labels.index(choice)
        return (None if i == 0 else candidates[i - 1][0]), True

    def _new_order_dialog(self) -> bool:
        """新建一单：客户在对话框里填（预填当前客户）；订单号可以空着（ERP 里还没开单，2026-10-23 用户
        「只用订单号」：没有 JX 号就空着、写「未提供」，不再预填 LS 临时号）。

        返回**是否真的建成了**——「按库里这一单出订单 / 合同」发现没有当前单时会先叫它，建完接着往下出单。
        2026-09-28 起对话框顶上不写「为什么要建」那一段（铁律 12：对话框里问题之外的解释删掉），
        字段也不带占位说明——标签就是名字。
        """
        if self._feat.off("orders.new"):
            self._hint.setText(self._feat.said("orders.new"))        # 硬走到：只说这一句（铁律 12）
            return False
        if not self._exec_dialogs:
            # 离屏 / 测试：模态框 exec 会卡住事件循环（口径同 _show_import_menu）；直接建走 create_order_no()
            self._hint.setText("离屏模式不弹对话框。")
            return False

        # 那一扇 2026-11-02 抽成 `ui/widgets/new_order_dialog.NewOrderDialog`（整理页「放进云文件夹」也用它），几格不变
        from ui.widgets.new_order_dialog import NewOrderDialog

        dlg = NewOrderDialog(self, customers=self._customer_choices,
                             customer=self.current_customer() or self._f_customer.text().strip())
        if not dlg.exec():
            self._hint.setText("没有新建订单。")
            return False
        self._created_oid = None
        self.create_order_no(**dlg.values())
        return getattr(self, "_created_oid", None) is not None

    def new_folder_dialog(self) -> str:
        """新建订单文件夹：弹「新建订单」那一扇，建成了就进这个新文件夹（首页「新建订单文件夹」，2026-10-08）。
        取消、没建成照那一扇写在提示条上的那句说（建成了 `create_order_no` 自己进那个文件夹）。"""
        if self._feat.off("orders.new"):
            said = self._feat.said("orders.new")
            self._hint.setText(said)
            return said
        self._new_order_dialog()
        return self._hint.text()

    def create_order_no(self, *, customer: str = "", order_no: str = "",
                        project_name: str = "", order_date: str = "",
                        delivery_date: str = "", private: bool = False) -> str:
        """新建一单（订单号可以空着），建成了就进它的文件夹。返回中文结果（也写进提示条）。customer 空 = 当前客户。

        2026-10-23 之前建完把号填进检索栏（填进去的完整号 = 锁定成当前单）；只用订单号之后号可以是空的、填不进去，
        改成进这个新文件夹（同「程序点名一单 = 进那个文件夹」，2026-09-28）。"""
        from bll.store import db
        from bll.store.order_ops import create_order

        self._created_oid = None
        customer = (customer or "").strip() or self.current_customer()
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{errtext.said(exc)}"
            self._hint.setText(said)
            return said
        try:
            oid, _no = create_order(conn, customer=customer, project_name=project_name,
                                    order_date=order_date, delivery_date=delivery_date,
                                    order_no=order_no, private=bool(private))
        except ValueError as exc:
            said = errtext.said(exc)
            self._hint.setText(said)
            return said
        finally:
            conn.close()
        self._created_oid = oid
        # 开着别的文件夹时先退回列表；先报「库里变了」（列表那一层就不算新的了），进新文件夹那一下整页列一遍、
        # 当场摆好——走后台读那条路的话，读回来那句「已打开…」会把「已新建一单」盖掉
        if self._folder_key is not None:
            self._set_list_view()
        self.notify_stage_changed()
        opened = self.enter_folder(oid).rstrip("。")
        said = f"已新建一单，{opened}。"
        self._hint.setText(said)
        return said

    def _numbers_of_order(self, oid, primary: str = "") -> list[str]:
        """这一单记着的全部订单号（第一个是订单号，2026-12-12）：库里现读（别的电脑、ERP 录入刚记上的也在）；连不上库照列着的
        那一行（`order_nos_extra`）摆。"""
        from bll.store import db
        from bll.store.order_ops import numbers_of, order_numbers

        try:
            conn = db.connect()
        except OSError:
            row = self._row_of(self._order_rows_all, oid) or self._row_of(self._order_rows, oid) or {}
            return numbers_of(row) or ([primary] if primary else [])
        try:
            return order_numbers(conn, oid)
        finally:
            conn.close()

    def rename_current_order(self, new_no: str | None = None) -> str:
        """填 / 改 / 清当前单的订单号。`new_no` 不给则弹框问；给空串 = 清掉。返回中文结果。"""
        oid = self.current_order_id()
        if oid is None:
            return self._no_current("订单号没填")
        return self.rename_order(oid, new_no)

    def rename_order(self, oid, new_no=None) -> str:
        """填 / 改 / 清这一单的订单号（订单右键「填订单号 / 改订单号」按那一行的 id 走这里，2026-09-28：
        不进文件夹、不改当前单；判据在 `order_ops.set_order_no`）。`new_no` 不给（None）则弹框问，
        框里清空再确定 = 清掉；给空串 = 清掉。返回中文结果。

        检索栏跟不跟着换：检索栏正锁着这一单时跟着写新号（旧号已经不在了，不跟着写这把锁就断了；
        号清掉了就清掉那一格）；别的时候不碰检索栏——写进去就等于把它锁成了当前单、还按它筛了列表。

        2026-12-12 起一个文件夹能记几个订单号（用户第 1 条：「『订单号』那一格能写几个号，哪一个都能删，哪一个当订单号由人挑
        （第一个）」）：不给 `new_no` 弹「订单号」那一窗（`ui/widgets/order_numbers_dialog.py`，几个号、第一个当订单号），
        确定了整组换（`order_ops.set_order_numbers`）；`new_no` 给一串（list / tuple）同样整组换；给一个字串照旧只填 / 改 / 清
        订单号（`set_order_no`）。检索栏锁着的那个号整组换完还在这一单上就照留，不在了写新的订单号。
        """
        oid = _as_id(oid)
        if oid is None:
            said = "没有选中订单。"
            self._hint.setText(said)
            return said
        if self._feat.off("orders.edit"):
            said = self._feat.said("orders.edit")
            self._hint.setText(said)
            return said
        locked = oid == self._search_box_order()
        old = self._order_no_of(oid)
        expected = None              # 弹窗那一路：窗打开时这一单记着的号（窗开着时被别处改过就不改，`set_order_numbers(expected=)`）
        if new_no is None or isinstance(new_no, bool):
            if not self._exec_dialogs:
                # 离屏 / 测试不弹框；新订单号直接传给 rename_current_order()
                said = "离屏模式不弹对话框。"
                self._hint.setText(said)
                return said
            old_nos = self._numbers_of_order(oid, old)
            from ui.widgets.order_numbers_dialog import OrderNumbersDialog

            dlg = OrderNumbersDialog(old_nos, title=_CHANGE_NO_LABEL if old_nos else _FILL_NO_LABEL,
                                     parent=self.dialog_parent())
            try:
                if int(dlg.exec()) != 1:
                    said = "订单号没有改动。"
                    self._hint.setText(said)
                    return said
                new_no = dlg.numbers()
                expected = list(old_nos)
            finally:
                dlg.deleteLater()
            if not new_no and not old_nos:
                said = "没有填订单号。"
                self._hint.setText(said)
                return said
        many = isinstance(new_no, (list, tuple))
        if not many:
            new_no = str(new_no or "").strip()

        from bll.store import db
        from bll.store.order_ops import normalize_order_no, order_numbers, set_order_no, set_order_numbers

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{errtext.said(exc)}"
            self._hint.setText(said)
            return said
        try:
            said = (set_order_numbers(conn, oid, list(new_no), expected=expected) if many
                    else set_order_no(conn, oid, new_no))
            after = order_numbers(conn, oid) if locked else []
        except ValueError as exc:
            said = errtext.said(exc)
            self._hint.setText(said)
            return said
        finally:
            conn.close()
        if locked:
            if many:
                typed = normalize_order_no(self._f_order_no.text().strip()) if self._f_order_no.text().strip() else ""
                self._f_order_no.setText(typed if typed and typed in after else (after[0] if after else ""))
            else:
                self._f_order_no.setText(normalize_order_no(new_no) if new_no else (after[0] if after else ""))
        self.refresh()
        self.notify_stage_changed()
        self._hint.setText(said)
        return said

    def delete_current_order(self) -> str:
        if self._feat.off("orders.delete"):
            said = self._feat.said("orders.delete")
            self._hint.setText(said)
            return said
        oid = self.current_order_id()
        if oid is None:
            return self._no_current("订单没删")
        who = self._order_said(oid)
        no = self._order_no_of(oid)
        # 问题 + 对象名（铁律 12）：有号说「订单号「X」这一单」（光说「删除订单号「X」」像是只删那个号）
        if not self._confirm("删除订单", folder_actions.delete_order_question(no, who), "删除订单"):
            return ""
        from bll.store import db
        from bll.store.deletes import delete_order

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，{who}没删成：{errtext.said(exc)}"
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
        """订单右键「删除」：只删这一单本身，名下单据全保留（同「删除当前单」）。
        右键菜单自带确认，这里不再弹。删掉的若是当前单，顺手清掉订单号框。"""
        ids = [int(r["id"]) for r in rows if r.get("id") is not None]
        if not ids:
            return folder_actions.NO_ORDER_PICKED
        if self._feat.off("orders.delete"):
            said = self._feat.said("orders.delete")
            self._hint.setText(said)
            return said
        from bll.store import db

        current = self.current_order_id()
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，{len(ids)} 单都没删成：{errtext.said(exc)}"
            self._hint.setText(said)
            return said
        try:
            said = folder_actions.delete_orders(conn, ids)
        finally:
            conn.close()
        if current in ids:
            self._f_order_no.clear()
        self.refresh()
        self.notify_stage_changed()
        return said

    def _sync_order_buttons(self) -> None:
        """「删除订单」跟着有没有当前单亮 / 灰；订单号那颗键这一单有号写「改订单号」、没有写「填订单号」。

        灰着时不说为什么、亮着时也不挂说明（2026-09-28 铁律 12）；原先那句
        「还没选中哪一单，删不了：在资源页点中那一行…」在单击不再定当前单之后也成了假话。"""
        oid = self.current_order_id()
        self._del_order_btn.setEnabled(oid is not None)
        has_no = oid is not None and bool(self._order_no_of(oid))
        self._rename_order_btn.setText(_CHANGE_NO_LABEL if has_no else _FILL_NO_LABEL)

    # ================================================================ 当前单：换、进、出

    # 原先这里有 `_set_picked` 与 `pick_order`（单击 / 键盘停下 / 首页单击 = 这一单成为当前单，
    # 连一次库重算概况与更改记录，开着别的文件夹时还整页重列）。2026-09-28 起单击只改选中的样子，
    # 这两个连同它们的轻刷新 `_refresh_panels` 一起删了（见文件头）

    def _set_list_view(self) -> None:
        """回到列表层（只换层，不查库；调用方负责刷新）。还在后台读的那个文件夹，读回来也不再摆（W13）。"""
        self._close_timeline()
        self._folder_open_gen += 1
        self._folder_data_gen += 1
        if self._folder_loading is not None:
            self._end_folder_loading()
        self._folder_key = None
        self._views.setCurrentIndex(0)
        self._preview_schedule()                   # 出了文件夹：还在拼的那一份回来也不摆
        self._sync_crumbs()
        self.back_state_changed.emit()
        self.folder_state_changed.emit(-1)         # 订单助手卡收起（2026-12-09）

    def _sync_order_selection(self) -> None:
        """把当前单（检索栏锁着的那一单 / 开着的那个文件夹）画成选中。没有当前单就**不动**选中：
        人点着的那几张只是样子，不替他清掉（2026-09-28）。"""
        oid = self.current_order_id()
        if oid is not None:
            self._show_selected(oid)

    def _show_selected(self, oid) -> None:
        """这一单的卡片与那一行画成选中并滚到眼前（程序做的，只动样子：不连库、不改当前单）。

        它已经在选中的那几张里（人按着 Ctrl / Shift 多选）：只挪「当前」，别把另外几张取消掉——
        菜单上「复制全部信息（N 张）」「删除选中的 N 单」要点得到（P6 复核；卡片与表格都要能多选）。
        """
        row = self._folder_model.row_of_key(oid) if oid is not None else -1
        index = self._folder_model.index(row, 0) if row >= 0 else None
        if index is not None and self._folder_selection.isSelected(index):
            self._folder_selection.setCurrentIndex(
                index, QItemSelectionModel.SelectionFlag.NoUpdate)
        elif index is not None:
            self._order_grid.select_key(oid, scroll=False)
        table = self._orders_table
        table.blockSignals(True)
        try:
            r = self._order_row_index({"id": oid}) if oid is not None else -1
            keep = r >= 0 and table.selectionModel().isRowSelected(r, QModelIndex())
            if r >= 0 and not keep:
                table.clearSelection()
                table.selectRow(r)
                item = table.item(r, 0)
                if item is not None:
                    table.scrollToItem(item)
        finally:
            table.blockSignals(False)
        self._scroll_card_into_view(oid)

    def _select_order_rows(self, ids, current=None) -> None:
        """订单表按 id 选中这几单（其余取消）。当前行（键盘停着的那一格）放在 `current` 上——重摆之前
        它停在哪一单就还停在哪一单；不在选中里就放在当前单上，再不在就放第一张。重摆之后用。"""
        table = self._orders_table
        sm = table.selectionModel()
        model = table.model()
        wanted = {i for i in ids if i is not None}
        selection = QItemSelection()
        rows = [r for r, o in enumerate(self._order_rows) if _as_id(o.get("id")) in wanted]
        last_col = max(0, table.columnCount() - 1)
        for r in rows:
            selection.select(model.index(r, 0), model.index(r, last_col))
        sm.select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        if rows:
            cur = self._order_row_index({"id": current}) if current is not None else -1
            if cur not in rows:
                cur = self._order_row_index({"id": self.current_order_id()})
            sm.setCurrentIndex(model.index(cur if cur in rows else rows[0], 0),
                               QItemSelectionModel.SelectionFlag.NoUpdate)

    def _select_order_cards(self, keys, current=None) -> None:
        """卡片按 key 选中这几张（模型重置把选中清空之后找回来）；当前那张同 `_select_order_rows`。"""
        model = self._folder_model
        rows = [r for r in (model.row_of_key(k) for k in keys if k is not None) if r >= 0]
        if not rows:
            return
        selection = QItemSelection()
        for r in rows:
            index = model.index(r, 0)
            selection.select(index, index)
        self._folder_selection.select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        cur = model.row_of_key(current) if current is not None else -1
        if cur not in rows:
            oid = self.current_order_id()
            cur = model.row_of_key(oid) if oid is not None else -1
        self._folder_selection.setCurrentIndex(model.index(cur if cur in rows else rows[0], 0),
                                               QItemSelectionModel.SelectionFlag.NoUpdate)

    def _scroll_card_into_view(self, key) -> None:
        """把 key 那张卡片滚到眼前。网格是分批排版的（上千单也不卡），刚换过一批卡片时后面几批
        还没排好、位置是空的，这时滚不过去——隔一会儿再试，最多试几十次；网格露出来时也再试一次。"""
        self._scroll_key = key
        self._scroll_tries = 0
        self._scroll_timer.stop()
        self._try_scroll()

    def _try_scroll(self) -> None:
        key = self._scroll_key
        if key is None:
            return
        grid = self._order_grid
        model = grid.card_model()
        row = model.row_of_key(key) if model is not None else -1
        if row < 0:
            self._scroll_key = None
            return
        index = model.index(row, 0)
        if grid.visualRect(index).isValid():
            grid.scrollTo(index)
            self._scroll_key = None
            return
        self._scroll_tries += 1
        if self._scroll_tries <= _SCROLL_RETRIES:
            self._scroll_timer.start()

    def enter_folder(self, oid=None) -> str:
        """进这一单的文件夹（双击 / 回车 / 右键「打开」「看这一单的文件」/ 拖文件到卡片上 /
        程序点名：`apply_params` 的 `order_id`、AI 按关键词命中一单）。进去之后它就是当前单。

        `oid` 不给就用当前单（检索栏锁着的那一单）；没有就说清为什么。这一单被检索栏筛掉了就清掉
        筛选再进（`_ensure_visible`，清了要说）。返回「已打开订单号「X」的文件夹，N 份文件」。

        2026-10-04 W13：列表那一层是新的时读库在后台（`_open_folder_async`），这时返回的是「正在打开订单号「X」
        的文件夹」——文件还没到，不报份数；读回来那句「已打开…，N 份文件」写进提示条。用例（`upload_tasks.SYNC`）
        与自检当场读完，返回的仍是「已打开…」。
        """
        oid = self.current_order_id() if oid is None else _as_id(oid)
        if oid is None:
            return self._no_current("文件夹没打开")
        self._close_timeline()
        if isinstance(self._folder_key, int) and self._folder_key != oid:
            self._set_list_view()
        ok, note = self._ensure_visible(oid)
        if not ok:
            from bll.auth import limits

            if (not note or note.endswith(limits.hidden_tail() + "。")) and (
                    self._filters is None or not self._orders_listed):
                # 库里没有这一单，而本页从没列过（`on_enter` 为点名一单跳过了先刷那一遍）：整页列一遍，
                # 别留一张什么都没有的空白页——那看着像库是空的（2026-10-04 复核）。只在找不到时多这一遍
                self.refresh()
            said = note or f"库里已经找不到这一单了（订单编号 {oid}），可能刚被删掉。"
            self._hint.setText(said)
            return said
        lean = self._list_layer_current(oid)
        self._folder_key = oid
        self._views.setCurrentIndex(1)
        self._folder_tabs.setCurrentIndex(_FOLDER_TABS.index("files"))
        if lean:
            # 列表那一层是新的：读库挪到后台（2026-10-04 W13，见 `_open_folder_async`）
            return self._open_folder_async(oid, note)
        # 列表那一层不是新的（从没列过、检索栏改过、别处报过「库里变了」）：照旧整页刷新
        self.refresh()
        self._sync_crumbs()
        self.back_state_changed.emit()
        if self._folder_key != oid:
            said = self._hint.text() or "没能打开这一单的文件夹。"
            return said
        said = self._folder_opened_sentence(oid, note)
        self._hint.setText(said + "。")
        # 连没连上库都要重摆页签（2026-09-28 复核：连库失败时原先不摆，页签上还是上一单的清单，
        # 而补答写进的是这一单）
        self._inbox_enter(oid)
        return said

    # ================================================================ 项目文件夹（2026-12-13）
    #
    # 一份长期框架合同 = 一个项目，下面挂一批批订单文件夹（`bll/projects`，代码地图 36）。列表那一层订单卡片上面
    # 一排项目键（`ProjectStrip`），点了进项目那一层（`_views` 第三页 `ProjectView`）；在项目里双击一批进它的文件夹，
    # 返回回到项目（`_project_return`）。项目里的数全由 `bll/projects` 算，读在后台（只读，关窗不问）。

    def _project_name(self, key: str) -> str:
        """项目叫什么（面包屑、进项目那一句用）；没列到就照键写。"""
        for r in self._projects:
            if r.get("key") == key:
                return str(r.get("name") or key)
        return key

    def _project_cards(self) -> list:
        """项目卡片（列表那一层最前面那几张）与悬停时间线要的那几批（看得见的才算，`bll/projects/timeline`）。"""
        from bll.projects import timeline

        orders = {_as_id(o.get("id")): o for o in self._order_rows_all if _as_id(o.get("id")) is not None}
        self._project_steps = {}
        out = []
        for r in self._projects:
            steps = timeline.steps(r.get("members") or [], orders)
            self._project_steps[str(r.get("key") or "")] = steps
            out.append(card_text.project_card(r, steps))
        return out

    def _set_folder_cards(self, cards: list) -> bool:
        """换资源页那一网格的卡片，首页那一份（少了项目卡片）跟着换。返回资源页那一份重置了没有。"""
        changed = self._folder_model.set_items(cards)
        self._home_folder_model.set_items(card_text.without_projects(cards))
        return changed

    def _replace_folder_card(self, oid, item) -> None:
        """换掉一单的卡片（收件状态变了），两份模型各找各的行。"""
        for model in (self._folder_model, self._home_folder_model):
            n = model.row_of_key(oid)
            if n >= 0:
                model.replace_item(n, item)

    def _sync_project_strip(self) -> None:
        """项目那一排键只在「详细信息」里摆（2026-12-13 起卡片里项目是一张卡片），没有项目整排藏着。"""
        self._project_strip.setVisible(bool(self._projects) and self._folder_view == "rows")

    # ---- 悬停展开的时间线 ----

    def _on_grid_hover(self, row: int) -> None:
        model = self._folder_model
        item = model.item(row) if row >= 0 else None
        if isinstance(item, CardItem) and item.kind == "project":
            if self._timeline.is_open() and self._timeline.key() == card_text.project_key_of(item.key):
                return
            self._timeline_row = row
            self._timeline_timer.start()
        else:
            self._timeline_row = -1
            self._timeline_timer.stop()

    def _open_timeline(self) -> str:
        """指针在项目卡片上停了一小会儿：从那一格横向展开时间线。只在列表那一层、卡片视图里展开。"""
        grid = self._order_grid
        row = self._timeline_row
        item = self._folder_model.item(row) if row >= 0 else None
        if not isinstance(item, CardItem) or item.kind != "project":
            return ""
        if self._views.currentIndex() != 0 or self._folder_view != "cards" or not grid.isVisible():
            return ""
        key = card_text.project_key_of(item.key)
        rect = grid.visualRect(self._folder_model.index(row, 0))
        if rect.isNull() or not grid.viewport().rect().intersects(rect):
            return ""
        from bll.projects import timeline

        vp = grid.viewport().rect()
        gap = max(1, grid.spacing())
        bounds = QRect(gap, 0, max(rect.width(), min(vp.width() - 2 * gap, grid.row_width())), vp.height())
        body = grid.itemDelegate().body_rect(item, rect)
        self._timeline.show_over(rect, key=key, head={"title": item.title, "lines": item.lines, "footer": item.footer},
                                 steps=self._project_steps.get(key, []), can_add=timeline.can_add(),
                                 head_w=body.width(), bounds=bounds)
        return key

    def _close_timeline(self, *_args) -> None:
        self._timeline_timer.stop()
        self._timeline_row = -1
        timeline = getattr(self, "_timeline", None)
        if timeline is not None:
            timeline.hide_now()

    def _open_timeline_step(self, oid: int) -> None:
        self.enter_folder(oid)

    def _open_timeline_project(self) -> None:
        key = self._timeline.key()
        if key:
            self.enter_project(key)

    def _timeline_menu(self, oid: int, pos) -> None:
        """时间线上右键：子卡片「打开」「移出项目」，项目那一张「打开」。"""
        from PySide6.QtWidgets import QMenu

        key = self._timeline.key()
        menu = QMenu(self)
        if oid >= 0:
            menu.addAction("打开", lambda: (self._close_timeline(), self.enter_folder(oid)))
            if self._feat.ok("orders.projects"):
                from bll.auth import limits

                act = menu.addAction("移出项目", lambda: (self._close_timeline(),
                                                          self._link_rows_to_project([oid], "")))
                act.setEnabled(not limits.read_only())
        else:
            menu.addAction("打开", lambda: (self._close_timeline(), self.enter_project(key)))
        try:
            menu.exec(pos)
        finally:
            menu.deleteLater()

    def _add_batch_from_timeline(self) -> None:
        key = self._timeline.key()
        if key:
            self.add_project_batch(key)

    def add_project_batch(self, key: str) -> str:
        """在一个项目里新建一批（时间线最后那张「+」）：弹「新建批次」那一扇（需方、项目名称照项目预填），
        建成了挂进这个项目、进这个新文件夹。返回中文结果（也写进提示条）。"""
        from bll.projects import timeline

        if self._feat.off("orders.new"):
            said = self._feat.said("orders.new")
        elif self._feat.off("orders.projects"):
            said = self._feat.said("orders.projects")
        elif not timeline.can_add():
            said = timeline.CANNOT_ADD_SAID
        else:
            said = ""
        if said:
            self._hint.setText(said)
            return said
        row = next((r for r in self._projects if r.get("key") == key), None)
        if row is None:
            said = "这个项目已经不在了。"
            self._hint.setText(said)
            return said
        if not self._exec_dialogs:
            said = "离屏模式不弹对话框。"
            self._hint.setText(said)
            return said
        from ui.widgets.new_order_dialog import NewOrderDialog

        dlg = NewOrderDialog(self, title="新建批次", customers=self._customer_choices,
                             customer=str(row.get("customer") or ""), project_name=str(row.get("name") or ""))
        if not dlg.exec():
            said = "没有新建批次。"
            self._hint.setText(said)
            return said
        return self.create_project_batch(key, **dlg.values())

    def create_project_batch(self, key: str, *, customer: str = "", order_no: str = "", project_name: str = "",
                             order_date: str = "", delivery_date: str = "", private: bool = False) -> str:
        """新建一单并挂进项目，进这个新文件夹。建成了而没挂上照实说（文件夹留着）。"""
        from bll.projects import link, store as project_store
        from bll.store import db
        from bll.store.order_ops import create_order

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{errtext.said(exc)}"
            self._hint.setText(said)
            return said
        try:
            oid, _no = create_order(conn, customer=customer, project_name=project_name, order_date=order_date,
                                    delivery_date=delivery_date, order_no=order_no, private=bool(private))
            linked = link.link(conn, key, oid)
            ok = project_store.batch_of(conn, oid)[0] is not None
        except ValueError as exc:
            said = errtext.said(exc)
            self._hint.setText(said)
            return said
        finally:
            conn.close()
        self._created_oid = oid
        if self._folder_key is not None:
            self._set_list_view()
        self.notify_stage_changed()
        opened = self.enter_folder(oid).rstrip("。")
        head = f"已新建一批，{linked.rstrip('。')}" if ok else f"已新建一单，没挂进项目：{linked.rstrip('。')}"
        said = f"{head}；{opened}。"
        self._hint.setText(said)
        return said

    def enter_project(self, key: str) -> str:
        """进一个项目。返回中文结果；读回来摆五个页签，没读成那一句写在项目页底下。"""
        from activity import upload_tasks

        key = str(key or "").strip()
        if not key:
            return "没有点名哪个项目。"
        if self._folder_key is not None:
            self._set_list_view()
        self._close_timeline()
        name = self._project_name(key)
        self._project_key = key
        self._project_gen += 1
        gen = self._project_gen
        self._project_view.show_loading(name)
        self._sync_crumbs()
        self.back_state_changed.emit()

        def job(conn, _report):
            from bll.projects import ledger

            view, why = ledger.build(conn, key)
            return view, why, view is not None

        def done(view, why, ok) -> None:
            if gen != self._project_gen or self._project_key != key:
                return
            if not ok or view is None:
                self._project_view.show_failure(why or "没读出这个项目。")
                return
            self._project_view.set_view(view)
            self._sync_crumbs()

        upload_tasks.run_task(self, job, label="读项目", on_done=done, transfer=False, ask_on_quit=False)
        return f"已打开项目「{name}」。"

    def leave_project(self) -> str:
        """从项目那一层回资源列表。返回中文结果。"""
        if not self._project_key:
            return "已经在资源列表了。"
        self._project_key = ""
        self._project_return = ""
        self._project_gen += 1
        self._sync_crumbs()
        self.back_state_changed.emit()
        self.refresh()
        return folder_text.BACK_TO_LIST

    def _open_project_batch(self, oid: int) -> None:
        """项目里双击一批：进它的文件夹，返回时回到这个项目。"""
        key = self._project_key
        said = self.enter_folder(oid)
        if isinstance(self._folder_key, int) and self._folder_key == _as_id(oid):
            self._project_return = key
        else:
            self._project_view.show_failure(said)

    def enter_scope_view(self) -> str:
        """「当前范围的全部文件、概况与更改记录」：不进某一单，看检索栏圈出来的范围（改版前没锁定单号时
        那三个页签看的就是它）。返回中文结果。"""
        self._folder_key = _SCOPE
        self._views.setCurrentIndex(1)
        self._folder_tabs.setCurrentIndex(_FOLDER_TABS.index("files"))
        # AI 收件箱与已制合同按一单看：范围视图不是一单，这两个页签藏起来（不摆一张空页）
        self._set_order_only_tabs(False)
        self.refresh()
        self._sync_crumbs()
        self.back_state_changed.emit()
        if self._db_why:
            said = f"打开了当前范围，但列不出文件：打不开数据库——{self._db_why}"
        elif self._files_why or self._files_scope != self._folder_key:
            # 检索栏写错：范围视图照检索栏列，列不了——别报上一层剩下的那几份（P6 复核）
            said = f"打开了当前范围，但{self._files_why or '列不出文件'}"
        else:
            said = f"已打开当前范围（{self._where_text()}）的全部文件、概况与更改记录，{len(self._files)} 份文件"
        self._hint.setText(said + "。")
        return said

    # ================================================================ AI 收件箱（2026-09-28）
    #
    # 数据在 `InboxBoard`（activity/inbox_board.py），判定在 bll/inbox；这里只做三件事：
    # 列完订单交给它扫（`_inbox_scan`）、它说哪一单变了就换那一张卡片与页签（`_on_inbox_changed`）、
    # 页签上的补答写进 `bll/inbox/answers` 再叫它重算这一单。

    @property
    def inbox_board(self) -> InboxBoard:
        """主窗口关窗时要等它的线程停（`MainWindow.closeEvent`）；测试也拿它。"""
        return self._inbox

    def inbox_group_counts(self) -> list:
        """「AI审单」页那几颗组的键（2026-11-08）：列出来的**全部**订单（检索栏「收件状态」筛之前）各组几单
        （`card_text.inbox_group_counts`，状态片的级别照资源页这一份收件箱算好的）。"""
        from bll.widgets import card_text as _ct

        return _ct.inbox_group_counts([self._inbox_level(o.get("id")) for o in (self._order_rows_all or [])])

    @property
    def contract_drafts(self) -> DraftBoard:
        """合同草稿的调度（主窗口关窗时请它停、等它停）。"""
        return self._drafts

    def _inbox_scan(self, order_rows) -> None:
        ids = [_as_id(o.get("id")) for o in order_rows or []]
        # 按收件状态筛着时（2026-10-21），筛掉的那些单也要接着核对（排在屏幕上那几张后面）：
        # 不然还没算出来的单永远停在「还没核对」，换到别的组也看不见它
        seen = set(ids)
        ids += [i for i in (_as_id(o.get("id")) for o in self._order_rows_all) if i not in seen]
        self._inbox.scan([i for i in ids if i is not None])

    def _current_inbox_oid(self):
        return self._folder_key if isinstance(self._folder_key, int) else None

    def _inbox_enter(self, oid) -> None:
        """进一单的文件夹：页签亮出来、当场零模型算一遍摆上（不等后台那一轮），再交给调度补读文件。
        整页刷新那条路（列表那一层不是新的）走这里，在界面线程上算；列表那一层是新的时这一遍算在进文件夹
        那一趟后台读里（`_folder_load_data`），回来走 `_inbox_enter_with`。"""
        self._set_order_only_tabs(True)
        self._inbox_evaluate_now(oid)
        self._inbox_enter_with(oid, None)

    def _inbox_enter_with(self, oid, res) -> None:
        """`_inbox_enter` 的后半：`res`（当场零模型算好的那一份；没算成是 None）交给调度记下、页签重摆，
        再叫调度补读文件。"""
        self._set_order_only_tabs(True)
        if res is not None:
            self._inbox.put_result(oid, res)
        self._show_inbox()
        self._inbox.recheck(oid)
        # 进了这一单：收件齐了还没有草稿就排上（同一个状态只排一次；原件没变不再转）。
        # 这个岗位用不了收件箱就不排（草稿摆在那个页签上，2026-11-02）
        if self._inbox.enabled:
            self._drafts.consider(oid, self._inbox_level(oid), tag=self._inbox.chip(oid))
        self.folder_state_changed.emit(int(oid))     # 订单助手（2026-12-09）：进了文件夹、结论出来了

    @staticmethod
    def _inbox_evaluate_in(conn, oid):
        """在调用方给的连接上零模型算这一单，再按结论标订单状态。返回 (结论, 状态改动或 None)；出错 (None, None)。
        判据 2026-10-27 挪进 `bll/inbox/actions.evaluate`（网页版同一份），这里转调。"""
        from bll.inbox import actions

        return actions.evaluate(conn, oid)

    def _inbox_evaluate_now(self, oid, conn=None) -> None:
        """在界面线程上零模型算这一单（几条查询，人点了一单才算这一次），交给调度记下；算完按结论标订单状态
        （`actions.evaluate_now`）。连不上库就算了，页签那边照「还没核对」摆、`重新核对` 能点。"""
        from bll.inbox import actions

        if not self._inbox.enabled:
            return                      # 这个岗位用不了收件箱：一条查询都不跑（2026-11-02）
        self._inbox_put(oid, *actions.evaluate_now(oid, conn))

    def _inbox_put(self, oid, res, change) -> None:
        """当场算好的那一份交给调度（订单状态改了先交状态，同后台那条 `_deliver`）。没算成什么都不动。"""
        if res is None:
            return
        if change is not None:
            self._inbox.put_status(oid, str(change.new))
        self._inbox.put_result(oid, res)

    def _show_inbox(self) -> None:
        panel = self._inbox_panel
        oid = self._current_inbox_oid()
        if oid is None:
            panel.show_empty("")
            return
        res = self._inbox.result(oid)
        if res is None:
            panel.show_empty("正在核对" if self._inbox.is_busy() else "还没核对")
        else:
            panel.show_result(res, ai_said=self._inbox.ai_said(oid))
        panel.set_busy(self._inbox.is_busy())
        from bll.auth import limits

        panel.set_rules_enabled(self._inbox_rules_on(), visible=limits.can_view_rules())

    @staticmethod
    def _inbox_rules_on() -> bool:
        """按公司下发的收件规则开关（`bll/inbox/actions.rules_on`：只读本机那份本厂资料，不去服务器取）。判不出就当关着。"""
        from bll.inbox import actions

        return actions.rules_on()

    def _on_order_status_changed(self, oid: int, code: str) -> None:
        """收件箱按结论把某一单的**订单状态**改了（`status_sync`，2026-10-24；后台那一轮或界面线程那两条路）：
        行缓存里的码换成新的，那张卡片、表格那一行跟着重画；文件夹正开着这一单时概要那一行、概况里「状态：」那一行、
        「信息收集完全」那颗键也跟着换。不连库（码是写库那一方交来的）。"""
        oid = _as_id(oid)
        code = str(code or "")
        if oid is None:
            return
        for rows in (self._order_rows, self._order_rows_all):
            for o in rows:
                if _as_id(o.get("id")) == oid:
                    o["status"] = code
        zh = card_text.status_zh(code)
        for r, o in enumerate(self._order_rows):
            if _as_id(o.get("id")) == oid:
                self._replace_folder_card(
                    oid, card_text.folder_card(o, sort_key=self._sort_key, inbox=self._inbox.chip(oid)))
                cell = self._orders_table.item(r, 3) if r < self._orders_table.rowCount() else None
                if cell is not None:
                    cell.setText(zh)
                self._inbox_row_tip(r, o)
                break
        if self._folder_key == oid:
            row = self._row_of(self._order_rows, oid) or {}
            self._sync_crumbs()
            self._sync_status_widgets(row or None)
            lines = self._summary.text().split("\n")
            if any(line.startswith("状态：") for line in lines):
                self._summary.setText("\n".join(f"状态：{zh or '未提供'}" if line.startswith("状态：") else line
                                                for line in lines))

    def _on_inbox_changed(self, oid: int) -> None:
        """某一单的收件状态变了：只换那一张卡片（`replace_item`，不重置网格、选中不丢）与表格那一行的悬停。

        按收件状态排、或按收件状态筛着的时候，这一单可能要挪组、进出列表：攒 0.8 秒再整份重摆一次
        （`_refill_for_inbox`，不重查库），后台一轮核对几十单时不至于一单一跳。"""
        if self._sort_key == "inbox" or self._inbox_filter():
            self._inbox_refill_timer.start()
        # 收件齐了（齐了 / 只缺可不填的）：合同草稿排上（2026-10-21，`activity/contract_drafts`）
        self._drafts.consider(oid, self._inbox_level(oid), tag=self._inbox.chip(oid))
        res = self._inbox.result(oid) if oid in self._agent_watch else None
        if res is not None and not getattr(res, "reading", False):
            # 刚导过资料的那一单核出结论了（2026-11-08 agent 层）：缺重要项 / 有冲突就拼一条待办提议；
            # 文件还在读的那一份不算结论，等读完那一次
            self._agent_watch.discard(oid)
            self._offer_from_inbox(oid)
        for r, o in enumerate(self._order_rows):
            if _as_id(o.get("id")) == oid:
                self._replace_folder_card(
                    oid, card_text.folder_card(o, sort_key=self._sort_key, inbox=self._inbox.chip(oid)))
                self._inbox_row_tip(r, o)
                break
        if oid == self._current_inbox_oid():
            self._show_inbox()
            self._preview_schedule()               # 收件结论变了：预览照新的那一份重拼（指纹没变不重拼）
            self.folder_state_changed.emit(int(oid))     # 订单助手卡跟着换（2026-12-09）

    # ================================================================ 订单助手（2026-12-09，`bll/order_assist`）
    #
    # 卡片摆在明言AI 里（`ui/widgets/order_assist_card.py`），摆什么、什么时候自动打开由壳层的控制器管
    # （`activity/order_assist_controller.py`）；这一页只交「这个文件夹此刻的样子」（不连库，缓存里现成的），
    # 卡上点的那几下全转给这一页现成的那几条路（审单详情的补答小窗、「不算缺」小窗、预览「填写」、录进 ERP）。

    def last_said(self) -> str:
        """这一页提示条上此刻那一句（订单助手把卡上点了一下的结果也写进明言AI 底下那一行）。"""
        return self._hint.text()

    def assist_folder(self) -> int | None:
        """订单助手卡绑的那一单：此刻打开着的文件夹；没打开回 None。"""
        return self._folder_key if isinstance(self._folder_key, int) else None

    def assist_facts(self, oid):
        """(这一单审单详情的结论, `stage.FolderFacts`)；不是此刻打开着的那一单回 (None, None)。不连库。"""
        from bll.auth.service import can_see_price
        from bll.order_assist import card as assist_card
        from bll.order_assist.stage import FolderFacts

        if oid is None or oid != self.assist_folder():
            return None, None
        res = self._inbox.result(oid) if self._inbox.enabled else None
        row = self._row_of(self._order_rows, oid) or self._row_of(self._order_rows_all, oid) or {}
        try:
            priced = bool(can_see_price()) and self._feat.ok("orders.preview")
        except Exception:  # noqa: BLE001 - 判不出看价权限按没有（同看价闸门）
            priced = False
        pv = self._preview_last
        pv = pv if (pv is not None and getattr(pv, "order_id", None) == oid and getattr(pv, "ok", False)) else None
        layout = str(getattr(pv, "layout", "") or "") if pv is not None else ""
        from bll.inbox import doc_preview, stored_docs

        contract_pv = (pv is not None and not stored_docs.is_stored(layout) and layout != doc_preview.OUTSOURCE
                       and bool(getattr(pv, "filled", False)) and bool(getattr(pv, "priced", False)))
        st = self._drafts.state(oid, layout=layout or doc_preview.DEFAULT_LAYOUT) or {}
        # 文件夹上的几个订单号（2026-12-12）都摆；「已制合同」里还有几份没录进 ERP 由那几行上记着的录到哪儿数
        # （`erp_entry.finals_left`；这一单的文件还没读出来时不知道，-1 照原先那条判）
        from bll import erp_entry
        from bll.store.order_ops import numbers_of

        nos = numbers_of(row) or [str(self._order_contract.get(oid, "") or "").strip()]
        ready = self._files_scope == oid and not self._files_why and bool(self._final_files)
        left = erp_entry.finals_left(self._final_files, nos) if ready else -1
        facts = FolderFacts(order_id=int(oid), status=str(row.get("status") or ""),
                            order_no=card_text.order_no_text(row) or str(self._order_contract.get(oid, "") or "").strip(),
                            priced=priced, draft="ready" if contract_pv else str(st.get("status") or ""),
                            draft_why=str(st.get("why") or ""),
                            preview_blanks=tuple(assist_card.blank_names(pv)) if contract_pv else (),
                            preview_ready=contract_pv, erp_usable=self._erp_push_usable(), finals_left=left,
                            preview_layout=layout)
        if contract_pv:
            # 「放进已制合同」那一题上写的名字（2026-12-12 一次问一题）：同 `assist_finalize` 起的那个名字
            titles = dict(doc_preview.order_layout_titles())
            no = self._order_contract.get(oid, "") or f"单{oid}"
            facts.final_name = f"{no}_{titles.get(layout, layout)}"
        return res, facts

    # ---- 项目里的一批（2026-12-14，`bll/order_assist/project_flow.py`）：用户「按照A改，助手需要能帮助用户在项目的
    # 时间线里新加子项目并且进行文件加工」。这几条只交现成的东西、只转调本页现成的那几条路，不连库

    def assist_project(self, oid) -> str:
        """这个文件夹挂在哪个项目里（项目编号；没挂回空串）。照列表那一层读回来的项目那一排（`strip_rows`），不连库。"""
        oid = _as_id(oid)
        if oid is None:
            return ""
        for r in self._projects:
            if any(_as_id(m.get("order_id")) == oid for m in r.get("members") or () if isinstance(m, dict)):
                return str(r.get("key") or "")
        return ""

    def assist_files(self, oid):
        """这个文件夹此刻摆着的文件行；还没读出来（或读的不是这一单）回 None。"""
        if oid is None or oid != self.assist_folder() or self._files_scope != oid or self._files_why:
            return None
        return list(self._files)

    def assist_processing(self, oid, facts=None):
        """项目里的一批文件加工到了哪儿（`project_flow.processing`）：哪几份加工图、画过对内 / 对外没有，
        有没有提料单、存没存过本厂订单、合同预览此刻是不是填好的那一份本厂订单。画不了的（没配标准、岗位用不了
        自动制图）、转不了的（用不了预览、看不了价、这家停用了「订单」那一种）不摆。"""
        from bll.dwg.draw import company
        from bll.inbox import doc_preview
        from bll.order_assist import project_flow

        draw = self._feat.ok("orders.redraw")
        title = ""
        if self._preview_allowed() and getattr(facts, "priced", False):
            title = dict(doc_preview.order_layout_titles()).get(project_flow.ORDER_LAYOUT, "")
        return project_flow.processing(self.assist_files(oid), can_in=draw and company.ready("in"),
                                       can_out=draw and company.ready("out"), order_title=title, facts=facts)

    def assist_redraw(self, file_id, which: str = "in") -> str:
        """卡上「对内绘图 / 对外绘图」：这个文件夹里那一份加工图照公司的绘图标准画（同卡片右上角「自动制图」那一条，
        确认窗里核过才画，画好存进这个文件夹）。"""
        fid = _as_id(file_id)
        row = next((f for f in self.assist_files(self.assist_folder()) or () if _as_id(f.get("id")) == fid), None)
        if row is None:
            said = "这一份加工图已经不在这个文件夹里了。"
            self._hint.setText(said)
            return said
        if self._feat.off("orders.redraw"):
            said = self._feat.said("orders.redraw")
            self._hint.setText(said)
            return said
        return self._redraw.start(row, which="out" if which == "out" else "in")

    def assist_fill_order(self) -> str:
        """卡上「转本厂订单 / 重新填写」：合同预览换到「订单」那一种，再点它的「填写」（整理功能照文件夹里的提料单填）。"""
        from bll.order_assist import project_flow

        if not self._preview_allowed():
            return ""
        if self._preview_layout != project_flow.ORDER_LAYOUT:
            self._on_preview_layout(project_flow.ORDER_LAYOUT)
        return self._preview_fill()

    def assist_save_preview(self) -> str:
        """卡上「存进本单」：同合同预览那颗（眼前这一份存成这一单的一份文件）。"""
        if not self._preview_allowed():
            return ""
        return self._preview_save()

    def assist_open_project(self, key: str) -> str:
        """卡上「打开项目」：进这个项目（五个页签：批次、待定事项、对账……）。"""
        said = self.enter_project(key)
        self._hint.setText(said)
        return said

    def assist_pick(self, oid, key: str, value: str) -> str:
        """卡上点了某一项的某个值：同审单详情「值」那一格的下拉（`items.plan_choice` → 当场记下 / 弹那扇小窗）。"""
        from bll.order_assist import items as assist_items

        if oid != self._current_inbox_oid():
            return ""
        res = self._inbox_panel.result()
        plan = assist_items.plan_choice(res, key, value)
        if plan is None:
            return ""
        if plan["do"] == "dialog":
            return self._inbox_panel.choose(key, plan["choices"][0])
        if plan["do"] == "confirm":
            self._inbox_confirm(key, plan["value"])
            return "confirm"
        from bll.inbox import view

        row = next((r for r in (res.items if res is not None else []) if r.spec.key == key), None)
        head, sep, detail = str(plan["value"]).partition("：")
        option = None
        if row is not None and row.spec.kind == "choice" and sep and detail.strip():
            option = next((o for o in row.spec.options
                           if assist_items.norm(view.option_name(o)) == assist_items.norm(head)), None)
        if option is not None:
            self._inbox_fill_many({key: (option, detail.strip())})       # 「其他：倒棱」：选项 + 具体那一句
        else:
            self._inbox_fill(key, plan["value"])
        return "fill"

    def assist_excuse(self, oid, key: str) -> str:
        """卡上「不算缺…」：弹审单详情同一扇「不算缺」小窗。"""
        return self._inbox_panel.excuse(key) if oid == self._current_inbox_oid() else ""

    def assist_show_item(self, oid, key: str) -> str:
        """订单助手「这一题没过去」那一块的「看审单详情」（2026-12-13）：切到「审单详情」页签、选中这一项那一行。
        返回一句结果（切不过去的原因），切过去了回空串。"""
        if oid != self._current_inbox_oid():
            return ""
        said = self.show_section("inbox")
        if self.current_section() != "inbox":
            return said
        self._inbox_panel.reveal(str(key or ""))
        return ""

    def assist_show_preview(self, oid) -> str:
        """订单助手「这一题没过去」那一块的「看合同预览」（2026-12-13）：切到「文件」页签（合同预览在文件下面）。"""
        if oid != self._current_inbox_oid():
            return ""
        said = self.show_section("files")
        return "" if self.current_section() == "files" else said

    def assist_followup(self) -> str:
        """卡上「复制追问」：同审单详情那颗（`view.followup`）。"""
        from PySide6.QtWidgets import QApplication

        from bll.inbox import view

        oid = self._current_inbox_oid()
        text, said = view.followup(self._inbox.result(oid) if oid is not None else None)
        if text:
            QApplication.clipboard().setText(text)
        self._hint.setText(said)
        return said

    def assist_mark_complete(self) -> str:
        """卡上「信息收集完全」：同文件夹那一行那颗。"""
        oid = self.assist_folder()
        if oid is None:
            return ""
        return self.set_order_status([oid], "complete")

    def assist_fill_contract(self) -> str:
        """卡上「填写合同 / 重新填写」：合同预览换到合同那一种（摆的不是能填的那几种时），再点它的「填写」。"""
        from bll.inbox import doc_preview, stored_docs

        if not self._preview_allowed():
            return ""
        layout = self._preview_layout
        if stored_docs.is_stored(layout) or layout == doc_preview.OUTSOURCE or layout not in doc_preview.LAYOUTS:
            self._on_preview_layout(doc_preview.DEFAULT_LAYOUT)
        return self._preview_fill()

    def assist_finalize(self, *, ask: bool = True, on_said=None) -> str:
        """卡上「放进已制合同」（2026-12-09 拍板「助手填好、人点了才放」）：眼前这一份合同预览存进本单、改成已制合同
        （`bll/order_assist/finalize`），成了接着走「录进 ERP」那条路（ERP 能用、这一单还没订单号时）。
        `ask`：先问一句（卡上那颗键）；明言AI 发起的已经过了确认卡，不再问。
        `on_said(一句)`：后台放完那一句也交给它（2026-12-13 订单助手：没放成时卡上那一题下面要说为什么）。"""
        from activity import upload_tasks
        from bll.inbox import doc_preview, stored_docs
        from bll.order_assist import text as TX

        oid = self.assist_folder()
        pv = self._preview_last
        if oid is None:
            return self._no_current("没有放进已制合同")
        if (pv is None or not getattr(pv, "ok", False) or not getattr(pv, "priced", False)
                or stored_docs.is_stored(getattr(pv, "layout", "")) or getattr(pv, "layout", "") == doc_preview.OUTSOURCE):
            said = TX.NO_PREVIEW
            self._hint.setText(said)
            return said
        if getattr(pv, "order_id", None) != oid:
            said = TX.NOT_THIS_ORDER
            self._hint.setText(said)
            return said
        titles = dict(doc_preview.order_layout_titles())
        no = self._order_contract.get(oid, "") or f"单{oid}"
        name = f"{no}_{titles.get(pv.layout, pv.layout)}"
        if ask and not self._confirm(TX.TO_FINAL, TX.FINAL_ASK.format(name=name), TX.TO_FINAL):
            return ""
        path = str(pv.path)
        layout = str(pv.layout or "")
        bubbles = str(getattr(pv, "bubbles", "") or "")

        def job(conn, report):
            from bll.order_assist import finalize

            return finalize.finalize_preview(conn, oid, path, name=name, layout=layout, extra=bubbles,
                                             progress=lambda sent, total: report(sent, total, Path(path).name))

        outcome: list = []

        def on_done(ok, said, got):
            outcome.append(said)
            if callable(on_said):
                on_said(said)
            try:
                self._after_final_import(oid, said)
            except RuntimeError:
                return
            if ok is True and isinstance(got, dict) and got.get("id") is not None:
                self._preview_auto = False
                self._assist_push_after_final(oid, got)

        upload_tasks.run_task(self, job, label="正在放进已制合同", on_done=on_done)
        if outcome:
            return outcome[0]
        said = doc_preview.SAVE_STARTED
        self._hint.setText(said)
        return said

    def _assist_push_after_final(self, oid: int, got: dict) -> None:
        """放进已制合同之后接着录 ERP（拍板「确定一切完成之后直接帮助用户录入erp」）：ERP 能用、这一单还没订单号才走；
        读 ERP、弹「录进 ERP」那一窗都在 `_erp_push_final` 那条路上（人挑、点了才录）。
        2026-12-12 起一个文件夹几份已制合同各录一次：文件夹上的号都是「已制合同」里别的几份录出来的也照走；有认不出是哪一份
        录出来的号（人手填的）照旧不自己弹（同原先「有订单号就不弹」），由人点「录进 ERP」、在那一串里答「录成新单？」。"""
        if not self._erp_push_usable() or self.assist_folder() != oid:
            return
        from bll.store.order_ops import numbers_of

        row = self._row_of(self._order_rows, oid) or self._row_of(self._order_rows_all, oid) or {}
        nos = numbers_of(row) or [str(self._order_contract.get(oid, "") or "").strip()]
        known = {str(n) for r in (self._final_files if self._files_scope == oid else []) for n in r.get("erp_nos") or []}
        if any(n and n not in known for n in nos):
            return
        self._erp_push_final([{"id": int(got["id"]), "name": str(got.get("name") or "")}])

    def assist_push_erp(self) -> str:
        """卡上「录进 ERP」：同文件夹那一行那颗。"""
        return self.push_folder_to_erp()

    def on_order_changed_outside(self) -> None:
        """明言AI 补了审单详情（2026-12-09，`inbox_answer`）：打开着的那一单当场零模型重算，页签、卡片跟着换。"""
        oid = self.assist_folder()
        if oid is not None:
            self._inbox_evaluate_now(oid)

    def env_screen(self) -> dict:
        """明言AI 看这一页（2026-12-12 用户第 8 条，`activity/env_screen.py`）：在文件夹里——打开着哪一单、哪个页签、
        那个页签上的前几行；在列表层——检索栏里填了什么、列着几个文件夹。全的（看得见的卡片、文件、预览上的字）只给
        `screen_read`。审单详情那一句壳层另交（`inbox_text`），这里不再说。只读界面，不连库。"""
        from activity import env_screen as es

        if isinstance(self._folder_key, int):
            tabs = self._folder_tabs
            cur = tabs.currentWidget()
            lines = [es.labelled("打开着的文件夹", self._order_said(self._folder_key)),
                     es.labelled("页签", tabs.tabText(tabs.currentIndex()))]
            lines += (es.walk(cur) if cur is not None else [])[:5]
        elif self._folder_key == _SCOPE:
            # 「当前范围的全部文件」（复核 2026-12-12：原先落到列表层那一支，说的是检索栏与「列着 N 个订单文件夹」）
            tabs = self._folder_tabs
            cur = tabs.currentWidget()
            lines = [es.labelled("看的是", folder_text.scope_meta(self._where_text()) or folder_text.SCOPE_TITLE),
                     es.labelled("页签", tabs.tabText(tabs.currentIndex()))]
            lines += (es.walk(cur) if cur is not None else [])[:5]
        elif self._project_key:
            # 项目文件夹那一层（批次 / 待定 / 对账结算 / 价格 / 合同几个页签）：项目名、眼前那个页签与它的前几行
            view = self._project_view
            lines = [es.labelled("打开着的项目", self._project_name(self._project_key))]
            lines += es.walk(view)[:6]
        else:
            lines = [es.labelled(name, es.text_of(w)) for name, w in (
                ("客户", self._f_customer), ("订单号", self._f_order_no), ("项目名称", self._f_project))]
            lines += [es.text_of(w) for w in (self._f_salesman, self._f_grade, self._f_inbox) if w.currentIndex() > 0]
            dates = [es.text_of(w) for w in (self._f_date_from, self._f_date_to)]
            if any(dates):
                lines.append("日期：" + " 至 ".join(x or "未填" for x in dates))
            lines.append(f"列着 {len(self._order_rows)} 个订单文件夹")
        lines.append(es.labelled("提示条", es.text_of(self._hint)))
        return es.pack(lines, es.walk(self))

    def inbox_text(self, order_id) -> str:
        """这一单审单详情那一句（收件箱调度缓存里那一份 `InboxResult.summary()`，零查询）；没算过回空串。
        给壳层拼环境快照（`MainWindow.agent_env`，2026-11-08）。"""
        if order_id is None or not self._inbox.enabled:
            return ""
        res = self._inbox.result(order_id)
        if res is None:
            chip, _level, _tip = self._inbox.chip(order_id)
            return chip
        try:
            return res.summary()
        except Exception:  # noqa: BLE001
            return ""

    def _offer_from_inbox(self, oid: int) -> None:
        """收件箱对刚导过资料的那一单核出了结论：在后台过一遍账（公司库里一单一行），要提的交给壳层记成待办。
        岗位用不了待办 / 收件箱、提议关着时什么都不做。"""
        from bll.agent import proposals

        res = self._inbox.result(oid)
        if res is None or not proposals.enabled():
            return
        from activity import upload_tasks

        def job(conn, report):  # noqa: ARG001
            return [p.to_dict() for p in proposals.offer_inbox(conn, res)]

        def on_done(made, said, *_rest):
            if isinstance(made, list) and made:
                self.proposals_ready.emit(made)

        try:
            upload_tasks.run_task(self, job, label="记待办", on_done=on_done, transfer=False, ask_on_quit=False)
        except Exception as exc:  # noqa: BLE001 - 起不起来就不提
            _log.warning("提议没起来: %r", exc)

    # ================================================================ 合同预览（2026-11-04）
    #
    # 「文件」页签文件下面那一张：照这一单已有的信息拼一张单据（缺省加工承揽合同），空着、人能填的格子标红，双击就能填。
    # 拼与存都在后台（`bll/inbox/doc_preview`）：进文件夹、收件结论变了、换版式、人填了一格都重拼一次；
    # 人填的字存公司库 `form_drafts(doc-preview)`，几种版式共用。
    # 2026-11-21 直接填：底子是整理功能填出来的那一份（`contract_draft.filled_base`，同整理页那一条转法与 AI 规则）——
    # 打开文件夹就填合同，换成订单（或对账单）才填那一种；设置成「点『填写』才填」时等人点。还没填出来照库里的数拼。

    def _preview_allowed(self) -> bool:
        return isinstance(self._folder_key, int) and self._feat.ok("orders.preview")

    def _preview_schedule(self) -> None:
        """要不要摆、要不要（攒一下再）重拼。出了文件夹 / 岗位用不了：藏起来，在拼的那一份作废。"""
        view = getattr(self, "_preview_view", None)
        if view is None:
            return
        on = self._preview_allowed()
        view.setVisible(on)
        if not on:
            self._preview_gen += 1
            self._preview_for = None
            self._preview_timer.stop()
            return
        from bll.inbox import doc_preview

        if doc_preview.AUTO:
            self._preview_timer.start()

    def _preview_key(self, oid: int) -> tuple:
        from bll.inbox import stored_docs

        res = self._inbox.result(oid) if self._inbox.enabled else None
        files = tuple(sorted(_as_id(f.get("id")) or 0 for f in self._files)) if self._files_scope == oid else ()
        if stored_docs.is_stored(self._preview_layout):
            # 眼前摆的是已存的那一份：它的内容换了（人改过再存，编号不变、指纹变）要重读；整理功能填没填与它无关
            fill = stored_docs.stamp(self._files) if self._files_scope == oid else ()
        else:
            st = self._drafts.state(oid, layout=self._preview_layout) or {}
            fill = (str(st.get("status") or ""), str(st.get("made_at") or ""))
        return (oid, self._preview_layout, str(getattr(res, "fingerprint", "") or ""), files, fill)

    # ---- 已存进文件夹的单据也摆进预览（2026-11-23，`bll/inbox/stored_docs`） ----
    #
    # 用户：「在整理界面可以直接修改输出的文件……在保存的时候可以直接把修改好的文件存进云文件夹，并且在预览上也能看到」。
    # 版式下拉里多出这一单已存的 Excel 单据（「已存：文件名」，新的在前）；文件夹里有、人又没在这一单里挑过版式时先摆最新
    # 存的那一份（只读，照文件本身摆；不为它再让整理功能填一遍）。那颗「填写」键这时叫「修改」，接到应用里的 Excel 页。

    def _stored_docs(self, oid) -> list:
        """这一单文件夹里已存的 Excel 单据 `[(键, 名字)]`。页面手上那份文件列表不是这一单的、没有看价权限：空名单。不连库。"""
        if not isinstance(oid, int) or self._files_scope != oid or self._files_why:
            return []
        from bll.auth.service import can_see_price
        from bll.inbox import stored_docs

        try:
            priced = bool(can_see_price())
        except Exception:  # noqa: BLE001 - 判不出看价权限按没有（同看价闸门）
            priced = False
        return stored_docs.choices(self._files, priced=priced)

    def _preview_titles(self, res=None) -> list:
        """版式下拉里摆哪几项：这一单已存的单据（新的在前）+ 那几种版式（外协单那一项带着片数）。"""
        from bll.inbox import doc_preview as _dp

        return [*self._stored_docs(self._folder_key), *_dp.order_layout_titles(res)]

    def _preview_settle_layout(self, oid: int) -> None:
        """眼前该摆哪一项：选着的那份已存的单据不在了（删了、移走了）→ 换一项；人没在这一单里挑过版式、文件夹里有已存的
        单据 → 先摆最新存的那一份。这一单的文件还没列回来时不动。"""
        if self._files_scope != oid or self._files_why:
            return
        from bll.inbox import doc_preview as _dp, stored_docs

        stored = [k for k, _title in self._stored_docs(oid)]
        cur = self._preview_layout
        new = cur
        if stored_docs.is_stored(cur):
            if cur not in stored:
                new = stored[0] if (self._preview_auto and stored) else _dp.DEFAULT_LAYOUT
        elif self._preview_auto and stored and cur == _dp.DEFAULT_LAYOUT:
            new = stored[0]
        if new != cur:
            self._preview_layout = new
            self._preview_view.set_layouts(self._preview_titles(), new)

    def _edit_stored_doc(self, key: str) -> str:
        """预览上摆着已存的那一份时点「修改」：同在「文件」列表里打开它（Excel 进应用里的 Excel 页，保存时回传到库里那一行）。"""
        from bll.inbox import stored_docs

        fid = stored_docs.file_id_of(key)
        row = next((f for f in self._files if _as_id(f.get("id")) == fid), None) if fid is not None else None
        if row is None:
            self._hint.setText(stored_docs.NOT_HERE)
            return stored_docs.NOT_HERE
        return self._preview_file(row)

    def _originals_of(self, oid: int):
        """这一单文件夹里此刻的原件编号（整理功能拿去填的那几份：客户资料，不含本系统的产物、已制合同、客户资料表）。
        页面手上那份文件列表不是这一单的（还没读回来 / 没读成）回 None。不连库。"""
        if self._files_scope != oid or self._files_why:
            return None
        from bll.store.customer_overview import _NOT_CUSTOMER_DOC_KINDS  # noqa: PLC2701 - 判据只此一份

        skip = set(_NOT_CUSTOMER_DOC_KINDS) | {"customer_list"}
        ids = [_as_id(f.get("id")) for f in self._files if str(f.get("doc_kind") or "") not in skip]
        return tuple(sorted(i for i in ids if i is not None))

    def _fill_check(self, oid: int, layout: str, priced: bool) -> None:
        """这一单这一种版式要不要让整理功能（再）填一份：原件变了先停下在填的那一件；还没填过、或填的时候的原件和现在不一样，
        而且设置成「打开文件夹就填」，就排一件（同一批原件只自动排一次）。没有看价权限不填（填出来的单据带价钱）。"""
        ids = self._originals_of(oid)
        if ids is None:
            return
        before = self._fill_seen.get(oid)
        self._fill_seen[oid] = ids
        if before is not None and before != ids:
            self._drafts.files_changed(oid)
        if not priced or not ids or self._feat.off("orders.preview"):
            return
        st = self._drafts.state(oid, current_ids=list(ids), layout=layout) or {}
        if st.get("status") in ("queued", "running"):
            return
        if st.get("status") == "ready" and not st.get("stale"):
            return
        mark = (oid, layout, ids)
        if mark in self._fill_tried:
            return
        if self._drafts.want(oid, layout):
            self._fill_tried.add(mark)

    def _sync_fill_button(self, oid: int, layout: str, pv, priced: bool) -> None:
        """预览上那颗「填写 / 重新填写」与转圈、那一格数据（填着时「正在填……」，人点了没填成时那一句原因）。"""
        from bll.formats import contract_draft as cd
        from bll.inbox import doc_preview

        st = self._drafts.state(oid, layout=layout) or {}
        status = str(st.get("status") or "")
        filling = status in ("queued", "running")
        has = bool(getattr(pv, "filled", False))
        usable = bool(priced) and self._feat.ok("orders.preview")
        self._preview_view.set_fill(doc_preview.REFILL_LABEL if has else doc_preview.FILL_LABEL,
                                    visible=usable, enabled=not filling)
        self._preview_view.set_filling(filling)
        if filling:
            self._preview_view.set_note(doc_preview.filling_said(dict(doc_preview.order_layout_titles()).get(layout, "")))
        elif status == "failed" and self._fill_asked == (oid, cd.norm_layout(layout)):
            self._preview_view.set_note(doc_preview.FILL_FAILED.format(why=str(st.get("why") or "").rstrip("。")))

    def _preview_build(self, force: bool = False) -> None:
        """在后台拼一份（先把人填了还没存的那几格存进库）。同一单同一种版式、收件结论与文件都没变、也没有要存的：不重拼。"""
        if not self._preview_allowed():
            return
        oid = int(self._folder_key)
        from bll.inbox import doc_preview as _dp

        if self._preview_oid != oid:
            # 换了一个文件夹：外协单是那一单自己的事（勾哪几片、哪家外协），新进的这一单从合同看起；等着弹的确认窗作废
            self._outsource_ask = ""
            self._preview_last = None
            from bll.inbox import stored_docs as _sd

            # 已存的单据也是那一单自己的（2026-11-23）：新进的这一单从头挑——有已存的先摆它，没有就是合同
            self._preview_auto = True
            if self._preview_layout == _dp.OUTSOURCE or _sd.is_stored(self._preview_layout):
                self._preview_layout = _dp.DEFAULT_LAYOUT
                self._preview_view.set_layouts(self._preview_titles(), self._preview_layout)
            self._preview_oid = oid
        self._preview_settle_layout(oid)
        key = self._preview_key(oid)
        if not force and not self._preview_edits and not self._preview_answers and key == self._preview_for:
            return
        if self._preview_running:
            self._preview_again = True
            return
        from bll.auth.service import can_see_price

        try:
            priced = bool(can_see_price())
        except Exception:  # noqa: BLE001 - 判不出看价权限按没有（同看价闸门）
            priced = False
        self._preview_for = key
        self._preview_gen += 1
        gen = self._preview_gen
        layout = self._preview_layout
        from bll.inbox import stored_docs as _sd

        stored_id = _sd.file_id_of(layout)           # 眼前摆的是已存的那一份：照文件本身读，不让整理功能填
        if stored_id is None:
            self._fill_checking = True
            try:
                self._fill_check(oid, layout, priced)
            finally:
                self._fill_checking = False
        res = self._inbox.result(oid) if self._inbox.enabled else None
        edits, self._preview_edits = self._preview_edits, []
        answers, self._preview_answers = self._preview_answers, []
        self._preview_running = True
        self._preview_view.set_busy(True)

        def job(conn, _report):
            from bll.formats import contract_draft as cd
            from bll.inbox import doc_preview

            said = ""
            for answer in answers:
                # 人在外协单确认窗里定的（勾的行、外协厂家、单价…）：先存，再拼
                said = doc_preview.save_outsource_choice(conn, oid, answer, priced=priced) or said
            for target, text, lay in edits:
                said = doc_preview.save_edit(conn, oid, target, text, layout=lay) or said
            if stored_id is not None:
                from bll.inbox import stored_docs

                pv = stored_docs.build(conn, oid, stored_id, priced=priced)
                return (pv, said), (said or pv.said), True
            base = cd.filled_base(oid, layout) if priced else None
            pv = doc_preview.build(conn, oid, layout, inbox=res, priced=priced, filled=base)
            return (pv, said), (said or pv.said), True

        def on_done(payload, said, _ok):
            try:
                self._preview_running = False
                again = self._preview_again or bool(self._preview_edits) or bool(self._preview_answers)
                self._preview_again = False
                if gen == self._preview_gen:
                    self._preview_view.set_busy(False)
                    if isinstance(payload, tuple) and len(payload) == 2:
                        pv, edit_said = payload
                        # 版式下拉里「外协单」那一项带着工艺审核判外协的片数（数据），跟着这一单的结论换
                        from bll.inbox import doc_preview as _dp

                        self._preview_view.set_layouts(self._preview_titles(res), self._preview_layout)
                        self._preview_view.show_preview(pv)
                        self._preview_last = pv
                        self.folder_state_changed.emit(int(oid))     # 订单助手：合同预览拼好了（2026-12-09）
                        # 「自动报价」那一格（2026-11-24）：看得到价、岗位用得了报价、合同 / 订单 / 对账单才摆
                        self._preview_view.set_auto_quote(
                            bool(getattr(pv, "auto_quote", False)),
                            visible=stored_id is None and _dp.auto_quote_usable(priced=priced, layout=layout))
                        if stored_id is not None:
                            # 已存的那一份：它已经在文件夹里（没有「存进本单」），那颗键叫「修改」
                            self._preview_view.set_save_visible(False)
                            self._preview_view.set_filling(False)
                            self._preview_view.set_fill(_sd.EDIT_LABEL, visible=bool(getattr(pv, "ok", False)))
                        else:
                            self._preview_view.set_save_visible(bool(priced))
                            self._sync_fill_button(oid, layout, pv, priced)
                        if edit_said:
                            self._hint.setText(edit_said)
                        if not again:
                            self._after_outsource_built(oid, pv)
                    else:
                        self._preview_for = None
                        self._preview_view.show_said(self._task_failure(said, "拼合同预览"))
                if again:
                    self._preview_build(force=True)
            except RuntimeError:
                pass                                 # 页面已经没了（关主窗口时）

        self._run_page_task(job, label="正在拼合同预览", on_done=on_done)

    def _on_preview_layout(self, key: str) -> None:
        from bll.inbox import doc_preview, stored_docs

        # 已存的单据那几项的键不是版式（2026-11-23）：原样留着，别被归一成缺省版式
        new = str(key) if stored_docs.is_stored(key) else doc_preview.norm_order_layout(key)
        self._preview_auto = False               # 人自己挑过了：之后不再替他换成「最新存的那一份」
        if isinstance(self._folder_key, int):
            self._preview_oid = int(self._folder_key)
        if new == doc_preview.OUTSOURCE and self._preview_layout != doc_preview.OUTSOURCE:
            # 人换到外协单：这一张拼回来、还没确认过就弹确认窗（点了取消回到原来那一种）
            self._preview_back = self._preview_layout
            self._outsource_ask = "switch"
        elif new != doc_preview.OUTSOURCE:
            self._outsource_ask = ""
        self._preview_layout = new
        self._preview_timer.stop()
        self._preview_build(force=True)

    # ---------------------------------------------------------------- 外协单的确认窗（2026-11-23）
    #
    # 用户：「需要能手工点外协的几张，起码要有调整的办法。外协单生成的时候要自动弹出让用户进行确认和内容补写，以防工艺审查
    # 出问题。」弹窗只跟着人自己的那一下：换到「外协单」、点「调整外协单」、点「存进本单」（还没确认过时）。文件夹里来了新文件、
    # 收件结论变了这种后台重拼不弹——那一张照缺省摆着，那一格数据里写「还没确认」，存之前照样拦。

    def _after_outsource_built(self, oid: int, pv) -> None:
        """一张预览拼回来、摆好了：人刚才那一下要弹确认窗的（或确认完要接着存的）在这里办。"""
        from bll.inbox import doc_preview

        ask, self._outsource_ask = self._outsource_ask, ""
        if not ask or getattr(pv, "layout", "") != doc_preview.OUTSOURCE or oid != self._folder_key:
            return
        if ask == "save_now":
            if getattr(pv, "ok", False) and not doc_preview.outsource_unconfirmed(pv):
                self._preview_save()
            return
        choice = getattr(pv, "outsource", None)
        if choice is None or not getattr(choice, "rows", None):
            return                                   # 一行能挑的都没有：那一格已经照实说了
        if ask == "switch" and not doc_preview.outsource_unconfirmed(pv):
            return                                   # 确认过的直接摆着
        self._outsource_confirm(oid, choice, back=(ask == "switch"), then_save=(ask == "save"))

    def _ask_outsource(self, choice):
        """弹确认窗。回人定的那一份（`outsource_doc.apply_answer` 认的样子）；点了取消回 None；
        离屏（`_exec_dialogs=False`）不弹、回 False——那一张照工艺审核的缺省摆着。"""
        if not self._exec_dialogs:
            return False
        from PySide6.QtWidgets import QDialog

        from ui.widgets.outsource_confirm_dialog import OutsourceConfirmDialog

        dlg = OutsourceConfirmDialog(choice, self.dialog_parent())
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            return dlg.answer()
        finally:
            dlg.deleteLater()

    def _outsource_confirm(self, oid: int, choice, *, back: bool = False, then_save: bool = False) -> None:
        """弹确认窗并照人定的办：确认了 = 存进外协单那一行、重拼（`then_save` 再接着存进本单）；
        取消了 = 什么都不存，`back`（人刚从别的版式换过来）时回到原来那一种。"""
        from bll.inbox import doc_preview

        answer = self._ask_outsource(choice)
        if answer is False or oid != self._folder_key:
            return
        if answer is None:
            if back and self._preview_layout == doc_preview.OUTSOURCE:
                from bll.inbox import stored_docs

                # 换过来之前摆的是已存的那一份（2026-11-23）：照原样回到它，别被归一成缺省版式
                came_from = self._preview_back
                self._preview_layout = (str(came_from) if stored_docs.is_stored(came_from)
                                        else doc_preview.norm_order_layout(came_from))
                if self._preview_layout == doc_preview.OUTSOURCE:
                    self._preview_layout = doc_preview.DEFAULT_LAYOUT
                self._preview_view.set_layouts(self._preview_titles(), self._preview_layout)
                self._preview_timer.stop()
                self._preview_build(force=True)
            return
        self._preview_answers.append(dict(answer))
        if then_save:
            self._outsource_ask = "save_now"
        self._preview_timer.stop()
        self._preview_build(force=True)

    def _preview_adjust(self) -> str:
        """人点了「调整外协单」：照眼前那一张带着的那份能挑的行弹确认窗；手上没有（还在拼）就等这一张拼回来再弹。"""
        from bll.inbox import doc_preview

        if not self._preview_allowed() or self._preview_layout != doc_preview.OUTSOURCE:
            return ""
        oid = int(self._folder_key)
        pv = self._preview_last
        choice = getattr(pv, "outsource", None) if pv is not None else None
        if (self._preview_running or choice is None or getattr(pv, "order_id", None) != oid
                or getattr(pv, "layout", "") != doc_preview.OUTSOURCE):
            self._outsource_ask = "adjust"
            self._preview_timer.stop()
            self._preview_build(force=True)
            return ""
        if not getattr(choice, "rows", None):
            said = str(getattr(pv, "said", "") or "")
            self._hint.setText(said)
            return said
        self._outsource_confirm(oid, choice)
        return ""

    def _on_preview_auto_quote(self, on: bool) -> None:
        """人勾 / 不勾「自动报价」（2026-11-24）：同填一格那样记下、后台存进这一单的那一行再重拼（不重跑整理功能、不花模型的钱）。"""
        from bll.inbox import doc_preview

        self._on_preview_edited({"kind": "option", "key": doc_preview.AUTO_QUOTE_KEY}, "1" if on else "")

    def _on_preview_edited(self, target: dict, text: str) -> None:
        """人在预览上填了一格：记下，后台存进库再重拼（正在拼时排在它后面）。"""
        if not self._preview_allowed():
            return
        # 连版式一起记：外协单上填的字存进它自己那一行（`doc_preview.form_key_for`），人填完马上换版式也不串
        self._preview_edits.append((dict(target or {}), str(text if text is not None else ""), self._preview_layout))
        self._preview_timer.stop()
        self._preview_build(force=True)

    def _preview_save(self) -> str:
        """「存进本单」：把眼前这一份预览存成这一单的一份文件（`converted`、上云；同收件箱合同草稿那一颗）。"""
        from activity import upload_tasks
        from bll.inbox import doc_preview

        from bll.inbox import stored_docs

        pv = self._preview_view.preview()
        oid = self._current_inbox_oid()
        if (oid is None or pv is None or not getattr(pv, "ok", False) or not getattr(pv, "priced", False)
                or getattr(pv, "order_id", None) != oid
                or stored_docs.is_stored(getattr(pv, "layout", ""))):     # 已存的那一份本来就在文件夹里（那颗键这时不摆）
            said = doc_preview.NOTHING_TO_SAVE
            self._hint.setText(said)
            return said
        if doc_preview.outsource_unconfirmed(pv) and self._exec_dialogs:
            # 外协单还没确认过（或确认之后工艺审核判外协的那几片变了）：先弹确认窗，确认了接着存（2026-11-23）
            self._outsource_confirm(int(oid), pv.outsource, then_save=True)
            return ""
        titles = dict(doc_preview.order_layout_titles())
        no = self._order_contract.get(oid, "") or f"单{oid}"
        name = f"{no}_{titles.get(pv.layout, pv.layout)}"
        path = str(pv.path)
        bubbles = str(getattr(pv, "bubbles", "") or "")       # 整理功能填的那一份旁边的编号对照图（有就一起存）

        def job(conn, report):
            from bll.inbox import doc_preview as dp

            ok, said = dp.save_into_order(conn, oid, path, name=name, layout=str(pv.layout or ""), extra=bubbles,
                                          progress=lambda sent, total: report(sent, total, Path(path).name))
            return ok, said, ok

        outcome: list = []

        def on_done(ok, said, _flag):
            outcome.append(said)
            try:
                self._hint.setText(said)
            except RuntimeError:
                return
            if ok is True:
                # 刚存的那一份会出现在「文件」列表与版式下拉里（「已存：…」）；眼前这一张照留着，不替人换过去
                self._preview_auto = False
                self.notify_stage_changed()
                self.refresh()

        upload_tasks.run_task(self, job, label="正在存进本单", on_done=on_done)
        if outcome:
            return outcome[0]
        said = doc_preview.SAVE_STARTED
        self._hint.setText(said)
        return said

    # ================================================================ 整理功能填单据（2026-10-21 合同草稿，2026-11-21 并进预览）

    def _on_draft_changed(self, oid: int) -> None:
        """后台那一件排上 / 开始填 / 填好了 / 没填成：眼前开着的正是这一单，预览照新的那一份重拼（转圈与键跟着变）。
        正在排这一件的那一下（`_fill_check` 里、或一趟拼还没回来）不当场再拼一遍：记下来，那一趟回来接着拼。"""
        if not self._preview_allowed() or oid != self._folder_key:
            return
        self.folder_state_changed.emit(int(oid))     # 订单助手：合同在填 / 填好了 / 没填成（2026-12-09）
        if self._fill_checking or self._preview_running:
            self._preview_again = True
            return
        self._preview_timer.stop()
        self._preview_build(force=True)

    def _preview_fill(self) -> str:
        """人点了预览上的「填写 / 重新填写」：照现在的原件让整理功能填这一种版式（不看指纹、不看设置是自动还是手动）。"""
        from bll.inbox import doc_preview

        if not self._preview_allowed():
            return ""
        oid = int(self._folder_key)
        layout = self._preview_layout
        from bll.inbox import stored_docs

        if stored_docs.is_stored(layout):
            # 眼前摆的是已存的那一份（2026-11-23）：这颗键这时叫「修改」，打开那份文件去改
            return self._edit_stored_doc(layout)
        from bll.formats import contract_draft as cd

        self._fill_asked = (oid, cd.norm_layout(layout))
        self._drafts.want(oid, layout, force=True)
        said = doc_preview.filling_said(dict(doc_preview.order_layout_titles()).get(layout, ""))
        self._preview_view.set_note(said)
        self._preview_build(force=True)
        return said

    def _refill_for_inbox(self) -> None:
        if self._orders_listed and self._order_rows_all and self._folder_key is None:
            self._fill_orders(self._order_rows_all, self._filters)

    def _inbox_filter(self) -> str:
        """检索栏「收件状态」那一格选的组（`card_text.INBOX_GROUPS` 的组键）；空串 = 不筛。"""
        combo = getattr(self, "_f_inbox", None)
        return str(combo.currentData() or "") if combo is not None else ""

    def _inbox_level(self, oid) -> str:
        """这一单状态片的级别（AI 收件箱算好、缓存着的那一份；还没算出来是空串）。"""
        try:
            return str(self._inbox.chip(oid)[1] or "")
        except (TypeError, ValueError, IndexError):
            return ""

    def _on_inbox_filter_changed(self, *_args) -> None:
        """换了收件状态那一格：从筛之前那一份重摆（不重查库），折叠时这一格露不露跟着变。"""
        self._apply_filter_collapse()
        if self._orders_listed:
            self._fill_orders(self._order_rows_all, self._filters)
        else:
            self._emit_changed()

    def _on_inbox_all_changed(self) -> None:
        """换了库：已经摆好的卡片全部重摆（旧库的状态片不许挂在新库同号的单上）。"""
        if self._order_rows_all:
            self._fill_orders(self._order_rows_all, getattr(self, "_filters", None))

    def _inbox_row_tip(self, r: int, o: dict) -> None:
        """「详细信息」表格那一行的悬停放收件那一句（数据）。表格不加列：`order_values` 那 8 格测试钉着。"""
        oid = _as_id(o.get("id"))
        line = self._inbox.chip(oid)[2] if oid is not None else ""
        table = self._orders_table
        for c in range(table.columnCount()):
            cell = table.item(r, c)
            if cell is not None:
                item_data_tip(cell, line)

    def _inbox_label(self, key: str) -> str:
        return self._actions().label_of(self._inbox.result(self._current_inbox_oid()), key)

    @staticmethod
    def _actions():
        """收件箱页签上人点的那几下（写、重算、拼那一句）在 `bll/inbox/actions.py`（2026-10-27 挪过去，网页版同一份）。"""
        from bll.inbox import actions

        return actions

    @staticmethod
    def _inbox_item(res, key: str):
        """一份结论里这一项的那一行（`ItemResult`）；没有回 None。"""
        from bll.inbox import actions

        return actions.item_of(res, key)

    def _inbox_others(self) -> list:
        """这次核对过的、资源页列着的另外几单的结论（「不算缺」小窗试跑、一句话写规则要用）。"""
        return [self._inbox.result(_as_id(o.get("id"))) for o in self._order_rows]

    def _inbox_apply(self, out) -> None:
        """`actions.Outcome` 摆上：当场算好的那一份交给调度，那一句写进提示条；页签上摆的不是这一单就重摆页签。"""
        oid = self._current_inbox_oid()
        if oid is not None:
            self._inbox_put(oid, out.result, out.change)
        if out.stale_view:
            self._hint.setText(out.said)
            self._show_inbox()
            return
        self._hint.setText(out.said)

    def _inbox_write(self, key: str, action: str, value: str = "") -> None:
        """把一格补答写进 `form_drafts`，再当场零模型重算这一单（`actions.write`：fill / confirm / waive / ask /
        clear / unwaive / unask，写之前的闸门与那一句都在那边）。页签摆的不是这一单就不写。"""
        oid = self._current_inbox_oid()
        if oid is None:
            return
        self._inbox_apply(self._actions().write(oid, self._inbox_panel.result(), key, action, value,
                                                label=self._inbox_label(key)))

    def _inbox_fill(self, key: str, value: str) -> None:
        self._inbox_write(key, "fill", value)

    def _inbox_fill_many(self, picks) -> None:
        """页签上点「是」那扇小窗里保存的几项（2026-10-21）：{项的键: (值, 具体)}，一次写下（`actions.fill_many`），
        当场零模型重算这一单。页签摆的不是这一单就不写。"""
        oid = self._current_inbox_oid()
        picks = {str(k): v for k, v in dict(picks or {}).items()}
        if oid is None or not picks:
            return
        labels = {key: self._inbox_label(key) for key in picks}
        self._inbox_apply(self._actions().fill_many(oid, self._inbox_panel.result(), picks, labels=labels))

    def _inbox_save_temper(self, groups, pieces) -> None:
        """「逐片…」那扇窗保存的（2026-12-07）：{组键: [每一片]}、{行键: [每一片]} 一次写下（`actions.save_temper`），
        当场零模型重算这一单。页签摆的不是这一单就不写。"""
        oid = self._current_inbox_oid()
        if oid is None:
            return
        self._inbox_apply(self._actions().save_temper(oid, self._inbox_panel.result(), dict(groups or {}),
                                                     dict(pieces or {})))

    def _inbox_confirm(self, key: str, shown: str) -> None:
        self._inbox_write(key, "confirm", shown)

    def _inbox_clear(self, key: str) -> None:
        self._inbox_write(key, "clear")

    def _inbox_unwaive(self, key: str) -> None:
        self._inbox_write(key, "unwaive")

    def _inbox_ask(self, key: str) -> None:
        self._inbox_write(key, "ask")

    def _inbox_unask(self, key: str) -> None:
        self._inbox_write(key, "unask")

    # ---------------------------------------------------------------- 「不算缺」小窗与收件规则（2026-10-04）
    #
    # 用户拍板：「是否无关紧要用户也需要判断」——一项没收到要不要紧由人当场判。只这一单：存进这一单那一格（waive）；
    # 以后都不算缺：交一条待确认的收件规则（按公司下发的开关打开时才有这一档），这一单也先标上。
    # 判法在 bll/inbox/policy.py，备数据与写下去在 bll/inbox/actions.py，这里只转调。

    def _inbox_excuse_context(self, key: str) -> dict | None:
        """「不算缺」小窗要的数据（`actions.excuse_context`）。页签上摆的不是这一单时回 None。"""
        from bll.knowledge.sources import current_proposer_label

        return self._actions().excuse_context(self._inbox_panel.result(), self._current_inbox_oid(), key,
                                              self._inbox_others(), who=current_proposer_label(),
                                              at=clock.now_str()[:16])

    def _inbox_excuse(self, key: str, opts) -> None:
        """「不算缺」小窗点了「确定」：只这一单 → 标这一格；以后都不算缺 → 交规则（`_inbox_propose`）。"""
        opts = opts if isinstance(opts, dict) else {}
        if opts.get("mode") == "rule" and opts.get("rule") is not None:
            self._inbox_propose(key, opts)
        else:
            self._inbox_write(key, "waive", str(opts.get("why") or ""))

    def _inbox_propose(self, key: str, opts: dict) -> None:
        """「以后都不算缺」：交一条待确认的收件规则，勾了「这一单也先不算缺」的再标这一单（`actions.propose`）。"""
        oid = self._current_inbox_oid()
        if oid is None:
            return
        from bll.knowledge.sources import current_proposer_label

        self._inbox_apply(self._actions().propose(oid, self._inbox_panel.result(), key, opts,
                                                  who=current_proposer_label(), label=self._inbox_label(key)))

    # ---------------------------------------------------------------- 一句话写规则（2026-10-18，`bll/inbox/plain`）

    def _inbox_say_order(self) -> dict | None:
        """这一句是在哪一单上说的：那一单的结论（`actions.say_order`）；页签上摆的不是这一单回 None。"""
        return self._actions().say_order(self._inbox_panel.result(), self._current_inbox_oid(), self._inbox_others())

    def _inbox_say(self, text: str) -> None:
        """页签上那一句交给后台翻译（一次模型调用），回来摆成程序读到的那一句；人点「存」才走 `_inbox_say_commit`。"""
        from bll.knowledge.sources import current_proposer_label

        panel = self._inbox_panel
        order = self._inbox_say_order()
        who = current_proposer_label()

        def job(conn, _report):
            from bll.inbox import actions

            return actions.say_draft(conn, text, order=order, who=who)

        def on_done(payload, said, _ok):
            from bll.inbox.plain import Draft

            if not isinstance(payload, Draft):
                panel.set_say_busy(False)
                self._hint.setText(f"这一句没整理成：{said}" if said else "这一句没整理成")
                return
            panel.show_say_draft(payload)

        self._run_page_task(job, label="正在整理这一句", on_done=on_done)

    def _inbox_say_commit(self, draft) -> None:
        """人点了「存」：只这一单的走补答那条路（当场重算）；别的交给 `plain.commit`，存成了让收件箱按新规矩重算
        （`actions.say_commit`）。"""
        from bll.knowledge.sources import current_proposer_label

        panel = self._inbox_panel
        oid = self._current_inbox_oid()
        out = self._actions().say_commit(oid, panel.result(), draft, who=current_proposer_label())
        if out.extra.get("once"):
            panel.clear_say()
            if oid is not None:
                self._inbox_apply(out)
            return
        if oid is not None:
            self._inbox_put(oid, out.result, out.change)
        self._hint.setText(out.said)
        if not out.ok:
            return
        panel.clear_say()
        self._inbox_scan(self._order_rows)
        if oid is not None:
            self._show_inbox()
            self._inbox.recheck(oid)

    def _inbox_open_rules(self, page_id: str = "") -> None:
        """「收件规则」那颗键 /「看规则」：跳到知识库「AI 规矩」、筛好「收件核对」，给了编号就选中那一条
        （同格式页「转换规则」那颗键走的是同一条路）。"""
        params: dict = {"focus": "skills", "feature": "inbox"}
        text = str(page_id or "").strip()
        if text.isdigit():
            params["select"] = int(text)
        self.go("dict", params)

    def _inbox_open_items(self) -> None:
        """「检查项」那颗键（2026-10-14 收件检查项）：开窗（`activity/inbox_items_flow`）；存成过东西就让收件箱重算
        ——清单变了，列着的单下一轮按新清单判（指纹里带着清单），眼前这一单当场算一遍摆上。"""
        from activity import inbox_items_flow

        if not inbox_items_flow.open_window(self):
            return
        self._inbox_scan(self._order_rows)
        oid = self._current_inbox_oid()
        if oid is not None:
            self._inbox_evaluate_now(oid)
            self._show_inbox()
            self._inbox.recheck(oid)

    def _inbox_open_file(self, file_id: int, text: str = "") -> str:
        """收件箱双击一项 / 「打开出处文件」：取回出处文件，**停在那一句原文上**（2026-10-21，借鉴黑湖科技
        「图上哪一处，表里哪一项」；找字在 `bll/inbox/source_locate`，后台取件线程里找）。

        PDF 进应用内预览、停到那一页并点亮那一句；扫描件、图片进预览窗；xls / xlsx 去 Excel 编辑页停在那一行；
        别的（Word、CAD、csv）照旧交给系统程序（同 `_open_file_row`），打开过的记进 `_opened_file_ids` 好回传本机改动。
        返回中文结果（提示条由 `fetch_then` 写）。"""
        from activity.file_fetch import fetch_then
        from bll.inbox.source_locate import locate

        row = next((f for f in self._files if _as_id(f.get("id")) == int(file_id)), None)
        row = dict(row or {"id": int(file_id)})
        wanted = str(text or "")
        excel_ok = self._feat.ok("orders.excel")

        def find_and_read(path: str) -> tuple:
            """后台线程上：找位置；进不了查看器、也不去 Excel 编辑页的那几种（Word、csv、没编辑权限的表）把要摆的读好。"""
            from activity.file_preview import prepare

            spot = locate(path, wanted)
            kind = getattr(spot, "kind", "")
            if kind in ("pdf", "scan", "image") or (kind == "sheet" and excel_ok):
                return spot, None
            return spot, prepare(path)

        # 同一份文件的两项连着双击：按（文件, 那一句）认是不是同一趟，不然第二项被当成「正在取」吞掉（2026-10-21 复核）
        return fetch_then(self, row,
                          lambda path, note, got: self._show_source_spot(
                              row, path, note, *(got if isinstance(got, tuple) else (got, None))),
                          say=self._hint.setText, prepare=find_and_read,
                          key=("inbox-locate", int(file_id), wanted))

    def _show_source_spot(self, row: dict, path: str, note: str, spot, prepared=None) -> str:
        """取回来、找好位置之后（界面线程）：按 `Spot` 打开。返回中文结果。
        `prepared`：表格 / 文字那几种在后台读好的内容（`activity/file_preview.prepare`），有就进半屏预览窗看。"""
        from activity import file_preview
        from bll.files_open import open_file
        from bll.inbox.source_locate import Spot

        spot = spot if isinstance(spot, Spot) else Spot()
        name = str(row.get("file_name") or "") or Path(path).name
        said = ""
        if spot.kind in ("pdf", "scan"):
            from ui.widgets.pdf_viewer import available

            ok, why = available()
            if ok:
                # `highlight` 只是看的时候亮着（画在视图上），这份 PDF 一个字节都不动（2026-09-20 那条）。
                # 进右半屏那扇预览窗（2026-12-16）：窗不模态，点亮了几处等找字跑完再补写进提示条（`later`）
                at = f" 第 {spot.page} 页" if spot.page else ""
                head = f"{note} " if note else ""

                def later(hl: str, head=head, name=name, at=at) -> None:
                    self._hint.setText(f"{head}已预览 {name}{at}。{hl}".strip())

                ok, why_not, hl = file_preview.show_pdf(self.dialog_parent(), path, name=name, page=spot.page,
                                                        highlight=spot.needle, exec_=bool(self._exec_dialogs),
                                                        later=later)
                said = f"已预览 {name}{at}。{hl}" if ok else why_not
                return f"{note} {said}".strip() if note else said
            _ok, opened = open_file(path)
            said = f"{why} {opened}"
        elif spot.kind == "image":
            _ok, said = file_preview.show_image(self.dialog_parent(), path, name=name,
                                                exec_=bool(self._exec_dialogs))
        elif spot.kind == "sheet" and self._feat.ok("orders.excel"):
            # 这个岗位用不了「Excel 编辑」就不进编辑页，照下面那条交给电脑上的程序打开（2026-11-02）
            params = {"path": path, "file_id": row.get("id")}
            if spot.row:
                params.update(sheet=spot.sheet, row=spot.row)
            self.go("excel", params)
            said = f"已在 Excel 编辑页打开 {name}" + (f"，第 {spot.row} 行" if spot.row else "") + "。"
        elif isinstance(prepared, tuple) and len(prepared) == 2:
            # Word、csv、没编辑权限的表（2026-12-16）：进半屏预览窗看（读不出字的那一份由它交给系统程序）
            said = file_preview.show_preview(self.dialog_parent(), path, name=name,
                                             exec_=bool(self._exec_dialogs), prepared=prepared)
        else:
            _ok, said = open_file(path)
            if row.get("id") is not None:
                self._opened_file_ids[int(row["id"])] = path
        return f"{note} {said}".strip() if note else said

    def _inbox_recheck(self, include_old: bool = False) -> None:
        oid = self._current_inbox_oid()
        if oid is not None:
            self._inbox.recheck(oid, include_old=include_old)

    def _on_inbox_failed(self, why: str) -> None:
        self._hint.setText(f"审单详情没核对成：{why}")
        oid = self._current_inbox_oid()
        if oid is not None and self._inbox.result(oid) is None:
            self._inbox_panel.show_empty(f"没核对成：{why}")

    def _on_inbox_said(self, text: str) -> None:
        self._hint.setText(text)

    def leave_folder(self) -> str:
        """回到订单文件夹列表（面包屑上的「资源」、退格、Alt+上）。返回中文结果。

        同资源管理器「向上」（2026-09-28）：出来之后那一单就不再是当前单（检索栏锁着它的除外），
        只把刚出来的那张卡片 / 那一行画成选中——看得见是从哪儿出来的，但不留一个看不见的「当前单」。
        """
        if self._folder_key is None:
            return self.leave_project()
        came_from = self._folder_key if isinstance(self._folder_key, int) else None
        back_to, self._project_return = self._project_return, ""
        if back_to:
            # 从项目里双击进来的批次文件夹（2026-12-13）：回到那个项目，重读一遍（这一批里可能刚改过）
            self._set_list_view()
            return self.enter_project(back_to)
        self._project_key = ""
        self._set_list_view()
        self.refresh()
        if came_from is not None and self._folder_key is None \
                and self._row_listed(self._order_rows, came_from):
            self._show_selected(came_from)
        return folder_text.BACK_TO_LIST

    def handle_back(self) -> bool:
        """壳层的「返回」/ Alt+左（2026-09-25）：在某一单的文件夹里、或「当前范围」视图里，先回资源列表
        （与面包屑上的「资源」、退格、Alt+上同一条路）；已经在列表层就不接，壳层照常回上一页。"""
        if not self.can_handle_back():
            return False
        self.leave_folder()        # 在项目那一层时它转给 `leave_project`
        return True

    def can_handle_back(self) -> bool:
        """文件夹里或「当前范围」视图里 = 有一层可回。变了在 `_set_list_view` / `enter_folder` /
        `enter_scope_view` 里 emit `back_state_changed`。项目那一层（2026-12-13）也算一层。"""
        return self._folder_key is not None or bool(self._project_key)

    def _on_crumb_root(self) -> None:
        if self._folder_key is not None or self._project_key:
            self._project_return = ""
            self.leave_folder()

    def _on_backspace(self) -> None:
        """退格 = 回到列表，但**在输入框里时不算**（那是删字；输入框自己会先把这一键收走，
        这里再判一次是给没收走的那几种——可编辑的下拉、数字框）。"""
        fw = QApplication.focusWidget()
        if isinstance(fw, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)):
            return
        if isinstance(fw, QComboBox) and fw.isEditable():
            return
        if self._folder_key is not None:
            self.leave_folder()

    def _on_alt_up(self) -> None:
        if self._folder_key is not None:
            self.leave_folder()

    def _ensure_visible(self, oid: int) -> tuple:
        """这一单要在列表里（选得中、进得去）。返回 `(是否在, 要说的那句话)`。

        不在就先问按现在的条件列不列得出它（可能是别处刚建的）；列不出就清掉检索栏的定位条件再问——
        **清了要说**（2026-09-24 对抗式复核 #2 / #7）；清了也找不到 = 库里本来就没有这一单，
        人原先的检索条件原样放回去，不为一个不存在的单把他的视野换掉。2026-10-04 起只问这一单
        （`_order_listable`），不再整页重列；列表本身由随后进文件夹那一遍列。
        """
        if self._listed_here(oid):
            return True, ""
        if self._inbox_filter() and self._row_listed(self._order_rows_all, oid):
            # 列出来了、只是被「收件状态」那一格挡着（2026-10-21）：清掉这一格，清了要说（同下面检索栏那一句）
            self._f_inbox.blockSignals(True)
            self._f_inbox.setCurrentIndex(0)
            self._f_inbox.blockSignals(False)
            self._apply_filter_collapse()
            self._fill_orders(self._order_rows_all, self._filters)
            return True, "检索栏里「收件状态」那一格把这一单筛掉了，为了看到它，已清掉这一格"
        # 不在列表里：原先整页重列（最多三遍）再看它在不在；现在在**一条连接**上只问这一单
        # （2026-10-04 卡顿与瘦身）——按现在的条件列不列得出它、清掉定位条件后列不列得出它。
        # 判据与整页刷新同一份（`resolve_filters` + `_list_filter`），列表本身留给进文件夹 / 回列表那一遍
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            self._db_down(errtext.said(exc))
            return False, f"没能定位这一单：打不开数据库——{self._db_why}"
        except Exception:  # noqa: BLE001 - 开库时 SQLite 抛的不是 OSError（「database is locked」）：同 refresh
            _log.exception("资源页定位一单时开库出错")
            self._db_down(_OPEN_FAILED)
            return False, f"没能定位这一单：打不开数据库——{self._db_why}"
        boxes = (self._f_customer, self._f_order_no, self._f_project,
                 self._f_date_from, self._f_date_to)
        before = ([w.text() for w in boxes], self._f_grade.currentIndex(), self._f_salesman.currentIndex())
        try:
            if self._order_listable(conn, oid):
                return True, ""
            self._clear_locating_filters()
            if self._order_listable(conn, oid):
                return True, "检索栏里原先的条件把这一单筛掉了，为了看到它，已清掉检索栏里的筛选条件"
            from bll.auth import limits

            # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：库里有、只是他看不见——照实说，别说成「找不到」
            if limits.filtering() and conn.execute(
                    "SELECT 1 FROM orders WHERE id = ?", (int(oid),)).fetchone() is not None:
                self._restore_boxes(boxes, before)
                return False, limits.hidden_said_for(conn, oid) + "。"
        except Exception:  # noqa: BLE001 - 读到一半断了（驱动的英文报错）：原文进日志，界面说人话
            _log.exception("资源页定位一单时读库出错")
            self._restore_boxes(boxes, before)
            self._db_down(_READ_FAILED)
            return False, f"没能定位这一单：打不开数据库——{self._db_why}"
        finally:
            conn.close()
        # 清了也找不到 = 库里本来就没有这一单：人原先的检索条件原样放回去
        self._restore_boxes(boxes, before)
        return False, ""

    def _restore_boxes(self, boxes, before) -> None:
        for w, text in zip(boxes, before[0]):
            w.setText(text)
        for combo, index in ((self._f_grade, before[1]), (self._f_salesman, before[2])):
            combo.blockSignals(True)
            combo.setCurrentIndex(index)
            combo.blockSignals(False)

    def _order_listable(self, conn, oid: int) -> bool:
        """按检索栏**现在**的条件，整页刷新列不列得出这一单（只查这一单，一两条语句）。
        检索栏写错（日期格式）= 列不出：同整页刷新走 `_on_bad_filter`、列表不动的那一路。"""
        from bll.store import customer_overview, order_filter

        try:
            filters = order_filter.resolve_filters(conn, **self._current_filters())
        except ValueError:
            return False
        lf = self._list_filter(filters)
        if lf.order_ids is not None and oid not in lf.order_ids:
            return False
        return bool(customer_overview.list_orders(conn, replace(lf, order_ids=(oid,))))

    def _sync_crumbs(self) -> None:
        """面包屑与文件夹那一行跟着「在哪一层」走：列表层只写「资源」；文件夹里是
        「资源 > 项目名」（项目名缺了写「项目名：未提供」，**不拿订单号顶上**，铁律 3）。"""
        key = self._folder_key
        in_project = key is None and bool(self._project_key)
        inside = key is not None or in_project
        self._crumb_sep.setVisible(inside)
        self._crumb_title.setVisible(inside)
        self._crumb_more.setVisible(isinstance(key, int))
        self._crumb_root.setProperty("linkable", "true" if inside else "false")
        refresh_style(self._crumb_root)
        self._crumb_root.setCursor(Qt.CursorShape.PointingHandCursor if inside
                                   else Qt.CursorShape.ArrowCursor)
        self._views.setCurrentIndex(1 if key is not None else (2 if in_project else 0))
        # 返利明细跟着开着的那一单走（换了单扔掉眼前那一张、等进这个页签再读，`activity/rebate_tab.py`）
        self._rebate_tab.set_order(key if isinstance(key, int) else None)
        if isinstance(key, int):
            row = self._row_of(self._order_rows, key) or {}
            title, _missing = card_text.folder_title(row)
            self._crumb_title.set_full_text(title)
            self._folder_meta.setText(folder_text.folder_meta(row))
        elif key == _SCOPE:
            self._crumb_title.set_full_text(folder_text.SCOPE_TITLE)
            self._folder_meta.setText(folder_text.scope_meta(self._where_text()))
        elif in_project:
            self._crumb_title.set_full_text(self._project_name(self._project_key))
            self._folder_meta.setText("")
        else:
            self._crumb_title.set_full_text("")
            self._folder_meta.setText("")

    def _show_crumb_menu(self) -> QMenu | None:
        """面包屑上的「···」：这一单的订单菜单（与卡片右键同一份）。"""
        if not isinstance(self._folder_key, int):
            return None
        # 只讲开着的这一单（2026-09-24 P6 复核）：原先按列表里的选中来搭——多选了 C、B 再进 B 的文件夹，
        # 这里就成了「复制全部信息（2 张）」「从列表中删除（2 条）」，「看这一单的文件」进的是 C、
        # 「按库里这一单出合同」出给 C、删除连 C 一起删。面包屑上的「···」说的是「这一单」，
        # 列表里另外选着谁都不相干；也不去改列表的选中（回到列表时人选的那几张还在）
        row = self._folder_model.row_of_key(self._folder_key)
        menu = self._order_menu.build_menu(QPoint(-10, -10), only=[row] if row >= 0 else [])
        if self._exec_dialogs:
            try:
                menu.exec(self._crumb_more.mapToGlobal(self._crumb_more.rect().bottomLeft()))
            finally:
                menu.deleteLater()
        return menu

    def show_card_menu(self) -> QMenu:
        """订单卡片的右键菜单（自检与 Win7 排查从这里真 exec 一遍）。指着当前那张；没有当前那张就
        指一处空白——**别指正中**：正中若压着一张卡片，右键会先选中它，人没点过的卡片就亮了。
        （2026-09-28 前右键选中 = 换当前单；现在只是样子，但自检也不该替人点亮一张。）"""
        grid = self._order_grid
        index = grid.currentIndex()
        rect = grid.visualRect(index) if index.isValid() else None
        pos = rect.center() if rect is not None and rect.isValid() else QPoint(-10, -10)
        menu = self._order_menu.build_menu(pos)
        if self._exec_dialogs:
            try:
                menu.exec(grid.viewport().mapToGlobal(pos if pos.x() >= 0 else QPoint(0, 0)))
            finally:
                menu.deleteLater()
        return menu

    def show_inbox_row_menu(self) -> QMenu | None:
        """「AI收件箱」页签一行的右键菜单（自检与 Win7 排查从这里真 exec 一遍：页签是 QTreeWidget，
        不在「每张表的右键」那一段的射程里）。页签空着时先摆一份清单全空的结论（不连库、不写库），
        弹完照原样摆回去。"""
        panel = self._inbox_panel
        had = panel.result()
        if had is None:
            from bll.inbox import checklist, policy, service
            from bll.inbox.config import inbox_settings

            settings = inbox_settings()
            items = checklist.resolve(checklist.load_specs(settings), [], {}, settings.get("synonyms") or {})
            # 不带规则、不带人工判断套一遍（零查库）：「这一行判不判得了不算缺」那一格要有，菜单里才有「不算缺…」
            policy.apply(items, None, (), {}, settings)
            panel.show_result(service.InboxResult(order_id=0, order={}, items=items,
                                                  tally=checklist.tally(items)))
        tree = panel.tree()
        rows = [tree.topLevelItem(i).child(j) for i in range(tree.topLevelItemCount())
                for j in range(tree.topLevelItem(i).childCount())]
        # 挑第一行判得了「不算缺」的（菜单项最多的那种，2026-10-04），没有就第一行
        item = next((r for r in rows if isinstance(r.data(0, Qt.ItemDataRole.UserRole), dict)
                     and r.data(0, Qt.ItemDataRole.UserRole).get("excusable")), rows[0] if rows else None)
        menu = panel.build_menu(item)
        if menu is not None and self._exec_dialogs:
            try:
                menu.exec(tree.viewport().mapToGlobal(QPoint(0, 0)))
            finally:
                menu.deleteLater()
        if had is None:
            self._show_inbox()
        return menu

    # ================================================================ 区块（AI 与测试问「现在在哪」）

    def current_section(self) -> str:
        """`"orders"`（订单文件夹列表）/ `"files"` / `"summary"` / `"log"` / `"inbox"` / `"final"` / `"outsource"` /
        `"rebate"`（文件夹或范围视图里的页签）。"""
        if self._folder_key is None:
            return "orders"
        n = self._folder_tabs.currentIndex()
        return _FOLDER_TABS[n] if 0 <= n < len(_FOLDER_TABS) else "files"

    def section_titles(self) -> list[str]:
        return [_SECTION_TITLES[k] for k in ("orders", *_FOLDER_TABS)]

    def show_section(self, key: str) -> str:
        """切到某个区块。文件 / 概况 / 更改记录：在文件夹里就切页签；在列表层就进当前单的文件夹，
        没有当前单进「当前范围」视图。返回中文结果。"""
        section = _SECTION_ALIASES.get(str(key or "").strip())
        if section is None:
            return f"资源页没有「{key}」这一块，可选：{'、'.join(self.section_titles())}"
        if section in _ORDER_ONLY_TABS and self._feat.off(f"orders.{section}"):
            return self._feat.said(f"orders.{section}")       # 硬走到（AI 切页签）：只说这一句
        if section == "rebate":
            from bll import rebate_form

            if not rebate_form.price_ok():
                return rebate_form.NO_PRICE_SAID
        if section == "orders":
            if self._folder_key is not None:
                self.leave_folder()
            return f"已切到「{_SECTION_TITLES['orders']}」列表"
        opened = ""
        if section in _ORDER_ONLY_TABS and not isinstance(self._folder_key, int):
            # AI 收件箱与已制合同按一单看：范围视图里没有这两个页签，进不了一单就如实说
            if self.current_order_id() is None:
                return self._no_current(f"{_SECTION_TITLES[section]}没打开")
            opened = self.enter_folder()
            if not isinstance(self._folder_key, int):
                return opened
        if self._folder_key is None:
            if self.current_order_id() is not None:
                opened = self.enter_folder()
            if self._folder_key is None:
                opened = self.enter_scope_view()
        self._folder_tabs.setCurrentIndex(_FOLDER_TABS.index(section))
        tail = f"已切到「{_SECTION_TITLES[section]}」页签"
        return f"{opened}，{tail}" if opened else tail

    # ================================================================ 视图与排序

    def _on_view_clicked(self, mode: str, which: str = "folder") -> None:
        said = self.set_file_view(mode) if which == "file" else self.set_folder_view(mode)
        if said:
            self._hint.setText(said + "。")

    def set_folder_view(self, mode: str, *, remember: bool = True) -> str:
        """订单文件夹列表摆成大图标（卡片）还是详细信息（一行一条）；人选着的那几单跟着过去；
        记进 ui.yaml 的 `cards.folder_view`。

        2026-09-28 起**只管列表这一层**：原先一个开关同时换文件夹列表、文件夹里的文件、还发一声
        `changed` 让首页跟着换并记进共用的 `cards.view`——在文件夹里看一次「详细信息」，
        首页就成了一行一条（用户「主页的订单文件夹应该是默认以框的形式排列」）。首页有自己的一格。
        """
        mode = mode if mode in _VIEW_LABELS else "cards"
        changed = mode != self._folder_view
        if changed:
            self._carry_order_selection(to_rows=mode == "rows")
        self._folder_view = mode
        self._list_stack.setCurrentIndex(0 if mode == "cards" else 1)
        self._close_timeline()
        self._sync_project_strip()
        for m, btn in self._view_btn_pairs:
            btn.setChecked(m == mode)
        if mode == "cards":
            self._scroll_card_into_view(self.current_order_id())
        if remember:
            self._remember_cards(folder_view=mode)
        return folder_text.view_switched(mode) if changed else ""

    def set_file_view(self, mode: str, *, remember: bool = True) -> str:
        """文件夹里的文件摆成大图标还是详细信息；记进 ui.yaml 的 `cards.file_view`（2026-09-28 起
        与文件夹列表是两个开关）。两种视图的选中本来就互相跟着走（`_on_file_grid_selection`）。"""
        mode = mode if mode in _VIEW_LABELS else "cards"
        changed = mode != self._file_view
        self._file_view = mode
        self._files_stack.setCurrentIndex(0 if mode == "cards" else 1)
        for m, btn in self._file_view_btn_pairs:
            btn.setChecked(m == mode)
        if remember:
            self._remember_cards(file_view=mode)
        return folder_text.view_switched(mode) if changed else ""

    def set_view_mode(self, mode: str, *, remember: bool = True) -> str:
        """两个开关一起换（自检截图、测试与脚本用；界面上两对切换键各管各的）。"""
        said = self.set_folder_view(mode, remember=remember)
        said_files = self.set_file_view(mode, remember=remember)
        return said or said_files

    def view_mode(self) -> str:
        """订单文件夹列表现在是哪一种（`cards` / `rows`）。"""
        return self._folder_view

    def _carry_order_selection(self, *, to_rows: bool) -> None:
        """换视图时把人选着的那几单带到另一种视图上（只动样子，同资源管理器换视图选中不丢）。"""
        if to_rows:
            ids = [_as_id(it.key) for it in self._order_grid.selected_items()]
            self._orders_table.blockSignals(True)
            try:
                self._select_order_rows(ids)
            finally:
                self._orders_table.blockSignals(False)
        else:
            ids = [_as_id(self._order_rows[i.row()].get("id"))
                   for i in self._orders_table.selectionModel().selectedRows()
                   if 0 <= i.row() < len(self._order_rows)]
            if ids:
                self._select_order_cards(ids)
            else:
                self._folder_selection.clearSelection()

    def sort_choices(self) -> list:
        # 「按收件状态」跟着收件箱那把岗位钥匙：用不了收件箱的人不摆这一种排法（2026-11-02）
        return [c for c in _SORT_CHOICES if c[0] != "inbox" or self._feat.ok("orders.inbox")]

    def current_sort(self) -> str:
        return self._sort_key

    def set_sort(self, key: str, *, remember: bool = True) -> str:
        """换排序（表格与卡片、首页与资源页同一个顺序）；只重排已列出来的，不查库。"""
        labels = dict(_SORT_CHOICES)
        key = str(key or "").strip()
        key = {"contract_no": "order_no"}.get(key, key)     # 老的「按合同号」（2026-10-23 改成按订单号）
        if key not in labels:
            return f"不认识「{key}」这种排法，可选：{'、'.join(labels.values())}"
        self._sort_key = key
        if remember:
            self._remember_cards(sort=key)
        if self._orders_listed:
            self._fill_orders(self._order_rows_all, self._filters)
        else:
            # 还一回都没列出来过（连不上库）：没有可重排的，也别借重排摆出一个「0」——那是在说
            # 「没有」（P6 复核）。排法记下了，下回列出来就按它排
            self._emit_changed()
        return folder_text.sort_changed(key)

    def _remember_cards(self, **values) -> None:
        """记进 ui.yaml 的 cards 段（人点过的视图与排序，下次打开还是这样）。写不进去只记日志。

        顺手把老的 `view` 一格拿掉（2026-09-28 起没人读它，留着就是一行看着像设置、其实不起作用的
        死数据）。所以这里不走 `update_ui_config` 的浅合并（它只会往里加、删不掉），读—改—写同它一样。
        """
        try:
            from bll.config import load_ui_config, save_ui_config

            data = load_ui_config()
            data = dict(data) if isinstance(data, dict) else {}
            cards = data.get("cards")
            cards = dict(cards) if isinstance(cards, dict) else {}
            cards.pop("view", None)
            cards.update(values)
            data["cards"] = cards
            save_ui_config(data)
        except Exception:  # noqa: BLE001 - 记不住下次照缺省摆，不拦这一次
            _log.exception("资源页记不住视图 / 排序")

    def _show_sort_menu(self) -> QMenu:
        # 手工 QMenu，逐项可勾选。**不用 QActionGroup**：Win7 那套垫片的 QtGui 只转发了 QAction 与 QShortcut
        menu = QMenu(self)
        for key, label in self.sort_choices():
            act = menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(key == self._sort_key)
            act.triggered.connect(lambda _=False, k=key: self._run_menu(lambda: self.set_sort(k)))
        if self._exec_dialogs:
            try:
                menu.exec(self._sort_btn.mapToGlobal(self._sort_btn.rect().bottomLeft()))
            finally:
                menu.deleteLater()
        return menu

    # ================================================================ 「更多」

    def _more_menu_actions(self) -> list:
        """「更多」的选项（None = 分隔线）。报价与交付 2026-09-24 收进资源页，入口在这里。
        菜单项只有名字、不挂悬停说明（2026-09-28 铁律 12）。"""
        # 名字在 folder_text.MORE_MENU（网页版资源页同一份）。价目表 2026-12-04 挪回报价页「价目表」那一段
        # （原先 2026-10-22 搬进设置页）；Ctrl+K 也说 Excel 编辑「在资源里」——说在这儿就得真在这儿（措辞不同，指路必须一致）
        handlers = {
            "pricing": self.open_pricing,
            "prices": lambda: self._go_page("pricing", {"focus": "prices"}),
            "excel": lambda: self._go_page("excel"),
            "deliver": lambda: self._go_page("deliver"),
            "ledger": self.export_ledger,
            "scope": self.enter_scope_view,
            "customer_profile": self.customer_profile_dialog,
        }
        # 每一项归哪一把岗位钥匙（`bll/auth/features.py`，2026-11-02）：用不了的根本不摆；挨着的分隔线不连着出两条
        needs = {"pricing": "pricing", "prices": "pricing.prices", "excel": "orders.excel",
                 "deliver": "orders.deliver", "ledger": "orders.deliver", "customer_profile": "orders.edit"}
        out: list = []
        for e in folder_text.MORE_MENU:
            if e is None:
                if out and out[-1] is not None:
                    out.append(None)
                continue
            if self._feat.ok(needs.get(e[0], e[0])):
                out.append((e[1], handlers[e[0]]))
        while out and out[-1] is None:
            out.pop()
        return out

    def _show_more_menu(self) -> QMenu:
        # 手工 QMenu，不用 setMenu（Qt 会画三角箭头，违反铁律 5）
        menu = QMenu(self)
        for entry in self._more_menu_actions():
            if entry is None:
                menu.addSeparator()
                continue
            text, handler = entry
            act = menu.addAction(text)
            act.triggered.connect(lambda _=False, h=handler: self._run_menu(h))
        if self._exec_dialogs:
            try:
                menu.exec(self._more_btn.mapToGlobal(self._more_btn.rect().bottomLeft()))
            finally:
                menu.deleteLater()
        return menu

    def _run_menu(self, handler) -> None:
        said = handler()
        if isinstance(said, str) and said:
            self._hint.setText(said if said.endswith("。") else said + "。")

    def _go_page(self, key: str, params: dict | None = None) -> str:
        self.go(key, params)
        return ""

    def open_pricing(self) -> str:
        """「更多」里的「报价」：到报价页，有当前单就带过去。"""
        oid = self.current_order_id()
        if oid is None:
            self.go("pricing")
            return "已转到报价页（没有当前单）"
        self.go("pricing", {"order_id": oid})
        return f"已转到报价页，带着订单号「{self.current_order_no() or '未提供'}」"

    def quote_current_order(self) -> str:
        """文件夹那一行的「报价」：到报价页给这一单报价。"""
        oid = self.current_order_id()
        if oid is None:
            return self._no_current("没有转到报价页")
        self.go("pricing", {"order_id": oid, "focus": "quote"})
        return f"已转到报价页，给订单号「{self.current_order_no() or '未提供'}」报价"

    # ================================================================ 首页那一窄条（FolderFeed）

    def folder_feed(self) -> FolderFeed:
        """交给首页的那一窄条（只此一份）。"""
        return self._feed

    def feed_state(self) -> dict:
        return {
            "count": len(self._order_rows),
            "filter_note": self._orders_note.text(),
            "db_why": self._db_why,
            "current_label": self._current_label(),
            # 首页列文件夹那一趟还在后台（W13）：首页转圈、不拿 0 说「没有」
            "listing": bool(self._list_loading),
            # 订单文件夹真列出来过没有（没列过时 count 的 0 不是数过的 0）
            "listed": bool(self._orders_listed),
        }

    def _current_label(self) -> str:
        oid = self.current_order_id()
        if oid is None:
            return ""
        return self._current_name(oid)

    def _current_name(self, oid) -> str:
        """「当前单：X」那几处的 X：有号写号；没号写「客户 · 项目（订单号未提供）」——同一家客户名下几张没号的单
        原先都写「订单号未提供」，认不出是哪一张（2026-10-23 放行审）。照名册与列着的那一行说，不查库。"""
        no = self._order_no_of(oid)
        if no:
            return no
        row = dict(self._row_of(self._order_rows_all, oid) or self._row_of(self._order_rows, oid) or {})
        row["order_no"] = ""
        row["customer"] = row.get("customer") or self._order_customer.get(oid, "")
        return folder_text.current_name(row)

    def take_notice(self) -> str:
        said, self._pending_notice = self._pending_notice, ""
        return said

    def _emit_changed(self) -> None:
        feed = getattr(self, "_feed", None)
        if feed is not None:
            feed.changed.emit()

    # ================================================================ 检索栏

    def _current_filters(self) -> dict:
        """检索栏的原始文本（解析在 bll/store/order_filter.resolve_filters）。"""
        grade = self._f_grade.currentData()
        return {
            "customer": self._f_customer.text(),
            "order_no": self._f_order_no.text(),
            "project_name": self._f_project.text(),
            "salesman": str(self._f_salesman.currentData() or ""),
            "quality_grade": "" if grade in (None, "*") else str(grade),
            "date_from": self._f_date_from.text(),
            "date_to": self._f_date_to.text(),
        }

    @staticmethod
    def _grade_choices(conn) -> list:
        """等级下拉的选项（判据在 `bll/store/order_filter.grade_choices`，网页版同一份）。不碰控件。"""
        from bll.store.order_filter import grade_choices

        return grade_choices(conn)

    def _apply_grade_choices(self, grades: list) -> None:
        """等级下拉摆上。选项没变就不动下拉，避免打断用户正在看的选择。"""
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

    def _reset_combos(self) -> None:
        """等级、业务员两个下拉放回「全部」（不发信号：调用方自己决定刷不刷）。"""
        for combo in (self._f_grade, self._f_salesman, self._f_inbox):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)

    @staticmethod
    def _salesman_choices(conn) -> list:
        """业务员下拉的选项（判据在 `bll/store/order_filter.salesman_choices`，网页版同一份）。不碰控件。"""
        from bll.store.order_filter import salesman_choices

        return salesman_choices(conn)

    def _apply_salesman_choices(self, names: list) -> None:
        """业务员下拉摆上。选项没变就不动；人选着的那一个不在新名单里了也留着（不悄悄换掉人的筛选）。"""
        current = [self._f_salesman.itemData(i) for i in range(1, self._f_salesman.count())]
        keep = str(self._f_salesman.currentData() or "")
        wanted = list(names)
        if keep and keep not in wanted:
            wanted.append(keep)
        if wanted == current:
            return
        self._f_salesman.blockSignals(True)
        self._f_salesman.clear()
        self._f_salesman.addItem("全部业务员", "")
        for name in wanted:
            self._f_salesman.addItem(name, name)
        index = self._f_salesman.findData(keep)
        self._f_salesman.setCurrentIndex(index if index >= 0 else 0)
        self._f_salesman.blockSignals(False)

    def _clear_filters(self) -> None:
        for w in (self._f_customer, self._f_order_no, self._f_project,
                  self._f_date_from, self._f_date_to):
            w.clear()
        self._reset_combos()
        # 清的是筛选，不是把人从文件夹里赶出来：正开着的那个文件夹还是当前单；列表层清掉订单号框
        # 就没有当前单了（2026-09-28 起没有「点中的那一单」这第二个来源）
        self.refresh()

    def _clear_locating_filters(self, keep_customer: str = "", keep_order_no: str = "") -> None:
        """检索栏只留这一趟点名的那一格，其余的定位条件清掉（2026-09-24 对抗式复核 #21）。

        原先只写给到的那一格、别的格原样留着：先从 Ctrl+K 点了客户「米兰之窗」，再点一单的号
        「JX-B-002」（另一家的单），客户框里的米兰之窗还在，列表只剩米兰之窗那一单、
        要找的那一单被筛没了——而这边回的话是「已锁定 JX-B-002」。
        点名了订单号就不再按客户筛，点名了客户就不再按订单号筛；项目名、业务员、
        日期、等级这些是上一回留下的，一样会把要看的那一行筛掉。
        """
        self._f_customer.setText(keep_customer)
        self._f_order_no.setText(keep_order_no)
        for w in (self._f_project, self._f_date_from, self._f_date_to):
            w.clear()
        self._reset_combos()

    # ================================================================ 确认框

    def _confirm(self, title: str, text: str, ok_label: str) -> bool:
        """删除前的确认。测试把 _confirm_dialogs 置 False 直接放行。"""
        if not self._confirm_dialogs:
            return True
        # QDialog 不是 QMessageBox（2026-09-24）：后者在 PySide2 + offscreen 上必段错误，
        # 「删除订单」（原「删除合同号」）这扇确认框在 Win7 弹窗关里一直是空跑（doc 21 §4.2）
        from ui.widgets.confirm_dialog import ask

        return ask(self, title, text, confirm_text=ok_label, cancel_text="再想想", danger=True)

    # ================================================================ 导入资料

    def _import_menu_actions(self) -> list[tuple[str, object]]:
        """「导入资料」的选项（一个功能两条来路，用户 2026-09-05 第 2 条；第 4 条加客户资料表）。"""
        # 「从已链接的客户文件夹里选」2026-09-15 删（用户「所有链接本地盘的接口全都弃用」）：
        # 那是系统去翻本机 / 共享盘目录树，链条的头就是本地盘。当场选文件那条留着，尾巴一样
        # （登记 + 上云 + 归单）。
        handlers = {"disk": self._import_from_disk, "customer_list": self._import_customer_list}
        return [(label, handlers[key]) for key, label in folder_text.IMPORT_MENU]

    def _show_import_menu(self) -> QMenu:
        # 手工 QMenu，不用 setMenu（Qt 会画三角箭头，违反铁律 5）
        menu = QMenu(self)
        if self._feat.off("orders.import"):
            self._hint.setText(self._feat.said("orders.import"))    # 硬走到：空菜单不弹，只说这一句
            return menu
        for text, handler in self._import_menu_actions():
            act = menu.addAction(text)
            act.triggered.connect(lambda _=False, h=handler: h())
        if self._exec_dialogs:
            menu.exec(self._import_btn.mapToGlobal(self._import_btn.rect().bottomLeft()))
        return menu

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

        from bll.widgets import customer_profile_text as cpt

        path, _flt = QFileDialog.getOpenFileName(
            self, cpt.IMPORT_PICK_TITLE, self._last_import_dir,
            f"{cpt.IMPORT_FILTER_NAME} (*{cpt.IMPORT_SUFFIX});;所有文件 (*.*)")
        if not path:
            self._hint.setText(cpt.NO_FILE_PICKED)
            return
        self._last_import_dir = str(Path(path).parent)
        self.import_paths([path])

    # ================================================================ 客户资料（用户第 4 条）

    def customer_profile_dialog(self, name: str = "") -> str:
        """看 / 录 / 改客户的资料（`name` 不给就是当前客户）。客户框填的是库里没有的名字 → 新建档案。
        返回中文结果。"""
        from bll.store import db
        from bll.store.customers import get_customer
        from bll.widgets import customer_profile_text as cpt

        if self._feat.off("orders.edit"):
            said = self._feat.said("orders.edit")
            self._hint.setText(said)
            return said
        name = (name or "").strip() or self.current_customer() or self._f_customer.text().strip()
        if not name:
            said = cpt.NO_CURRENT
            self._hint.setText(said)
            return said
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"{cpt.DB_FAILED}{errtext.said(exc)}"
            self._hint.setText(said)
            return said
        try:
            row = get_customer(conn, name)
        finally:
            conn.close()
        if not self._exec_dialogs:
            said = cpt.opened_text(row, name)
            self._hint.setText(said)
            return said
        from ui.widgets.customer_dialog import CustomerDialog

        dlg = CustomerDialog(row, name=name, parent=self)
        if not dlg.exec():
            self._hint.setText(cpt.UNCHANGED)
            return cpt.UNCHANGED
        return self.save_customer_profile(dlg.name(), dlg.changed_values() if row else dlg.values(),
                                          customer_id=int(row["id"]) if row else None)

    def save_customer_profile(self, name: str, fields: dict, *, customer_id: int | None = None) -> str:
        """写客户资料（新建或修改）。返回中文结果（也写进底栏）。"""
        from bll.store import db
        from bll.widgets import customer_profile_text as cpt

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"{cpt.DB_FAILED}{errtext.said(exc)}"
            self._hint.setText(said)
            return said
        try:
            said = cpt.save_profile(conn, name, fields, customer_id=customer_id)
        finally:
            conn.close()
        self.refresh()
        self._hint.setText(said)
        return said

    def import_paths(self, paths: list[str]) -> str:
        """导入若干文件，归到当前客户（和当前单号）名下。返回中文汇总（也写进底栏）。

        在某一单的文件夹里，当前单就是那一单（见文件头），导进来的归它。
        真正的导入循环在 `bll.sources.importer.import_paths`——核对页「···」里的「导入文件到这一单」
        走的是同一份（2026-09-08 抽出来的公共件），别在这里再写一遍。

        2026-09-27 #13b：导入跑在 `activity/upload_tasks.UploadTask`（后台线程）上——一份 20MB 的
        图纸传上云的那几秒钟里窗口原先是「点了没反应」。字节进度交给底栏那枚环形进度（壳层注进来的
        `progress_sink`），跑完 `_after_import` 收尾（刷新 / 汇总写进提示条 / 通知阶段条）。
        真在线程上跑时这里**立刻**返回「已开始导入」并写进提示条，汇总等跑完再换上去；
        `upload_tasks.SYNC`（用例）当场跑完时返回的仍是导入那句汇总，既有的同步用例一字不改。
        """
        from activity import upload_tasks

        if self._feat.off("orders.import"):
            said = self._feat.said("orders.import")           # 硬走到（拖放、老调用）：只说这一句
            self._hint.setText(said)
            return said
        paths = [str(p) for p in (paths or [])]
        ctx = {"customer": self.current_customer(), "order_id": self.current_order_id(),
               "order_no": self.current_order_no()}
        outcome: list = []

        def on_done(results, said, parsed_any):
            outcome.append(said)
            # 刚导进去的那几单记下（2026-11-08 agent 层）：收件箱对它们核出结论时拼提议（`_on_inbox_changed`）
            landed = {int(getattr(r, "order_id", None)) for r in (results or [])
                      if getattr(r, "order_id", None) is not None}
            if ctx.get("order_id") is not None:
                landed.add(int(ctx["order_id"]))
            self._agent_watch.update(landed)
            self._after_import(said, parsed_any)

        upload_tasks.run_import(self, paths, ctx=ctx, label="正在导入", on_done=on_done)
        if outcome:                      # 当场跑完了（SYNC）：那句汇总已经在手里
            return outcome[0]
        said = f"已开始导入 {len(paths)} 份文件。"
        self._hint.setText(said)
        return said

    def _after_import(self, said: str, parsed_any: bool) -> None:  # noqa: ARG002 - 签名是 upload_tasks 的回调约定
        """导入跑完的收尾（界面线程）：刷新、汇总写进提示条、通知阶段条。
        没跑成也走这里（`said` 是中文原因）——结果从不静默丢掉。
        原先解析出东西还在提示条上劝「下一步到核对页」并摆一颗「去核对页」——2026-09-28 铁律 12 删掉
        （只为指路的跳转键、结果后面的下一步尾巴都不留）。"""
        self.refresh()
        self._hint.setText(said)
        # 入库可能改变阶段完成度（接单那步就是看有没有单据）
        self.notify_stage_changed()

    # ================================================================ 导出订单

    def export_doc_via_format(self) -> str:
        """文件夹那一行的「导出订单/合同」：跳到格式页，并把这一单名下的文件端出来挑。

        2026-09-20 用户拍板：「两个按键并成『导出订单/合同』，点击就会跳转到格式页
        并且自动打开『从这一单的文件里选』功能」。

        **和下面 `_export_doc` 那条路是两回事，别混**：
        · 这条读的是**这一单名下的某一份原件**（合同扫描件、料单、下单资料…），
          由 qwen 抄成表单再套真模板——原件上写了什么就出什么；
        · `_export_doc` 那条读的是**库里这一单的明细与报价**，零模型、确定性，
          没明细 / 没价会先转报价页。它现在挂在订单右键上（`_orders_menu_extra`）。
        两条出的都是厂里那几种版式，用的还是同一份渲染代码，差别只在数从哪儿来。

        **这里不建单**（与 `_export_doc` 不同）：这边要的是「这一单名下已经有的文件」——给一张刚建的空单列文件，
        列出来必然是空的，等于白弹一个对话框。没有当前单就只说没跳、为什么（`_no_current`），不跳页。
        """
        if self._feat.off("orders.export"):
            said = self._feat.said("orders.export")
            self._hint.setText(said)
            return said
        oid = self.current_order_id()
        if oid is None:
            return self._no_current("没有跳到整理页")
        said = f"已跳到整理页，正在列{self._order_said(oid)}名下的文件（含只在云端的）。"
        self._hint.setText(said)
        # **不带 order_id**：格式页认的是壳层 `order_context()`，而它正是照
        # `current_order_id()` 算的（点进去的文件夹，或检索栏锁着的那一单）——同一件事已经说过一遍了。
        # 多传一个没人读的参数，就是本仓记的那种「旋钮转了没反应」。
        # 到了整理页缺省就是「转 Excel · 加工承揽合同」（2026-10-07 用户：「如果直接从云文件夹里点击导出合同/订单，
        # 也是默认转加工揽承合同」）——原先落在「不指定」上，人还得自己再挑一次版式
        self.go("format", {"focus": "pick_order_file", "target": "xlsx", "option": "contract"})
        return said

    def export_contract(self) -> str:
        """「导出合同」：出加工承揽合同（Excel）与 / 或大合同（Word），在合同表单里选。

        2026-09-14 用户拍板「导出订单和导出合同是两回事，应该有两个键」——在这之前
        「导出订单」出的其实是合同，名字和产物对不上。两条路前面几步完全一样
        （有没有当前单 → 有没有明细 / 价格 → 报价页），只是最后开哪张表单不同。
        """
        return self._export_doc("contract")

    def _export_doc(self, form_key: str, oid=None) -> str:
        """「导出订单」/「导出合同」共用的前置（2026-09-05 第 2、3 条 + 2026-09-06 两条）。
        `oid` 不给 = 当前单；给了 = 那一单（订单右键「按库里这一单出…」：作用在鼠标下那一张上，
        不进文件夹、不改当前单，2026-09-28；要转报价页时带的也是它，报完价按 order_id 回来）。
        按下面的顺序自己往下走：

        1. 没有当前单 → **弹新建订单的对话框**（客户已预填，订单号可以空着），建完接着往下；取消才退出。
           订单号不是导出的前提：没有 JX 号的单照样出，单据上「合同号」那一格空着（2026-10-23 只用订单号）。
        2. 既没有料单明细、也没有合同价档 → 如实说，指去「导入资料」。
        3. 没有料单但有合同价档 → 表体取合同价档，直接开表单（明细在合同模板里本来就有）。
        4. 有明细但没有价、报价也补不上 → 带着单号转报价页，那边有「报价完成，回去出单」。
        5. 价格齐了 → 打开对应的表单（工作区）。
        返回中文结果。
        """
        what = "订单" if form_key == "order" else "合同"
        # 本机使用记录（2026-10-08，`bll/use_log.py`；后台画像读它）：只记出哪种单据
        from bll import use_log

        use_log.record("export", doc=f"按库里这一单出{what}")
        if self._feat.off("orders.export"):
            said = self._feat.said("orders.export")           # 硬走到（报价页回程、老调用）：只说这一句
            self._hint.setText(said)
            return said
        oid = self.current_order_id() if oid is None else _as_id(oid)
        if oid is None:
            # 2026-09-06 用户拍板：**号在 ERP 录入前本来就是空的**（JX 号要等客户确认、ERP 录一遍才有），
            # 拿它当导出的前提是把因果搞反了。所以没有当前单时直接把新建订单的对话框端出来，建完接着往下出单；
            # 2026-10-23 起建的时候订单号可以空着（不再预填 LS 临时号），号到了再在订单概况里填。
            # 2026-09-28 铁律 12：结果只说没导出、为什么；对话框顶上也不再写一段「为什么要建」。
            if not self._exec_dialogs:
                return self._no_current(f"{what}没有导出")
            if not self._new_order_dialog():
                said = self._hint.text() or f"没有新建订单，{what}没有导出。"
                return said
            oid = self.current_order_id()
            if oid is None:
                return self._hint.text() or f"订单没有建成，{what}没有导出。"
        from bll.exports_flow import precheck
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库：{errtext.said(exc)}"
            self._hint.setText(said)
            return said
        try:
            # 2～5 步的判据与那几句只此一处：`bll/exports_flow.precheck`（2026-10-26 网页版第 2 期挪过去，网页版同一份）。
            # 2026-09-06：有合同就能出（表体取合同价档）；有片没价转报价页（`return_to="orders_export"`，报完价回来）
            plan = precheck(conn, oid, form_key, who=self._order_said(oid))
        finally:
            conn.close()
        self._hint.setText(plan.said)
        if plan.page:
            self.go(plan.page, plan.params)
        return plan.said

    def export_ledger(self) -> str:
        """把当前台账导出为 Excel（订单头 + 筛出的任务单及明细，不含价格）。返回中文结果。

        要导哪几张任务单**按检索栏的条件当场查**（`resolve_filters` + `sheet_kwargs`，与 refresh
        同一份判据）。（2026-09-25 到 10-04 之间曾有一张建着不挂、缺省不填的任务单明细表，
        照它取就是「导出台账」静默出一份零张任务单的台账；那张表 2026-10-04 D2 删了。）

        2026-10-04 卡顿与瘦身 W05：查任务单、写文件、登记上云整趟挪进 `upload_tasks.run_task`
        （原先界面线程上 1～2.6 秒 + 上云时间）；每一句结果原样留在收尾那一步。上没上成云
        **在任务里按登记的那一行查**（`file_fetch.export_in_cloud`），不再一律说「已登记并上云」。
        跑着时再点一次不算。`upload_tasks.SYNC` 时当场跑完、返回结果那句话。
        """
        from activity import upload_tasks
        from activity.file_fetch import export_in_cloud, plain_failure, quitting
        from bll.exports_flow import ledger_db_failure, ledger_said

        if self._feat.off("orders.deliver"):
            said = self._feat.said("orders.deliver")
            self._hint.setText(said)
            return said
        if getattr(self, "_ledger_running", False):
            return ""
        customer = self.current_customer()
        filter_kwargs = dict(self._current_filters())      # 检索栏的条件在界面线程上读好
        label = "正在导出台账"

        def job(conn, _report):
            # 查任务单、导台账、没导成的那几句在 bll/exports_flow.run_ledger（网页版「导出台账」同一份，2026-10-26）
            from bll.exports_flow import run_ledger

            path, why = run_ledger(conn, filter_kwargs, customer=customer)
            if path is None:
                return None, why, False
            return (str(path), export_in_cloud(conn, path)), "", True

        outcome: list = []

        def on_done(payload, note, _ok):
            self._ledger_running = False
            if quitting():
                return                              # 程序正在退出：不再往藏起来的页上写字（2026-10-04 复核）
            if not isinstance(payload, tuple):
                if isinstance(payload, list):       # 没跑成：连不上库（DbUnavailable 的中文原因）/ 出错
                    said = plain_failure(note, label, "导出台账")
                    head = "导出台账没做成："
                    if said.startswith(head):
                        # 原因本身就是「打不开数据库」（UploadTask 连库抛了非 OSError）时不再叠一遍
                        said = ledger_db_failure(said[len(head):])
                else:
                    said = note
                said = said or "台账没有导出。"
                self._hint.setText(said)
                outcome.append(said)
                return
            path, in_cloud = payload
            self._last_export = Path(path)
            said = ledger_said(customer, path)
            self._hint.setText(said)
            # 原先这里给「打开所在文件夹」（explorer /select 定位本机导出目录）——2026-09-15 删，
            # 导出产物已登记进 files 并上云，到交付页 / 文件页签打开即可
            where = "已登记并上云" if in_cloud else "已登记，没上云"
            self._bar.show_hint(f"台账已导出为 {Path(path).name}，{where}。")
            outcome.append(said)

        self._ledger_running = True
        try:
            upload_tasks.run_task(self, job, label=label, on_done=on_done)
        except Exception:  # noqa: BLE001 - 起不了任务也不能让「导出台账」从此点不动
            _log.exception("导出台账起不了后台任务")
            on_done([], f"{label}时出错了。", False)
        if outcome:                                 # 当场跑完了（SYNC）
            return outcome[0]
        said = "正在导出台账……"
        self._hint.setText(said)
        return said

    # ================================================================ 文件

    def _file_at(self, index: int) -> dict | None:
        return self._files[index] if 0 <= index < len(self._files) else None

    # ---- 把库里的文件交给整理 / 核对（2026-10-07 用户：「资源页里面虽然有文件列表界面，但是没法把文件
    # 直接拖出到任何界面，也需要在右键的列表里有把文件放进核对/整理功能的办法」）----
    #
    # 交出去的是**库里那几行的编号 + 名字**（`ui/widgets/library_mime`），不是本机路径：真库里绝大多数文件
    # 本机没有实体，由收的那一页按编号在后台取回（`blobs.materialize`，云端为真那一条），这里一个字节都不下载。

    @staticmethod
    def _library_rows(rows) -> list[dict]:
        """文件行 → [{id, name}]。名字的取法只此一份（`bll/ai/tools.name_of`），没有编号的行不带。"""
        from bll.ai.tools import name_of
        from ui.widgets.library_mime import library_rows_of

        return library_rows_of([{"id": r.get("id"), "name": name_of(r) or str(r.get("name") or "")}
                                for r in rows or () if isinstance(r, dict)])

    def _library_mime_of(self, rows):
        from ui.widgets.library_mime import make_library_mime

        return make_library_mime(self._library_rows(rows))

    def _files_menu_extra(self, menu, rows: list[dict]) -> None:
        """文件右键（卡片与「详细信息」两种视图同一份）：改单据类型、「发送到」（整理 / 两个核对框 / 明言AI）、
        「移到」（另一个文件夹 / 已制合同）。这个岗位用不了的那几项根本不摆（2026-11-02）。
        2026-12-07 第 9 条起不摆「预览」与复制那几项（双击 / 回车照旧预览、Ctrl+C 照旧复制）。"""
        if self._feat.ok("orders.edit"):
            menu.addAction("改单据类型…", lambda: self._change_doc_kind(rows))
        if len(rows) == 1 and self._feat.ok("orders.redraw") and self._redraw.is_sketch(rows[0]):
            from bll.formats.redraw_detect import ACTION

            menu.addAction(ACTION, lambda: self.auto_draw(rows[0]))      # 同卡片右上角那颗键（2026-12-09）
        self._add_send_actions(menu, rows)
        self._add_move_actions(menu, rows, here="files")

    def send_files_to(self, page: str, rows, *, box: int | None = None) -> str:
        """把这几份文件交给整理页（`page="format"`）或核对页的第 `box` 个框（`page="check"`）。
        跳过去，由那一页按编号取回、放进框。返回中文一句话。"""
        if self._feat.off("format" if page == "format" else "check"):
            said = self._feat.said("format" if page == "format" else "check")
            self._hint.setText(said)
            return said
        picked = self._library_rows(rows)
        what = "整理" if page == "format" else f"核对框 {box or 1}"
        if not picked:
            said = f"选中的文件没有库里的编号，没有放进{what}。"
            self._hint.setText(said)
            return said
        params: dict = {"files": picked}
        if page == "check":
            params["box"] = int(box or 1)
        self.go(page, params)
        return f"已把 {len(picked)} 份文件交给{what}。"

    def _selected_file(self) -> dict | None:
        """选中的那一份（按现在摆的那种视图；卡片上认当前那张，没有就认选中的第一张）。"""
        if self._file_view == "cards":
            items = self._file_grid.selected_items()
            item = self._file_grid.current_item()
            if item is None or item not in items:
                item = items[0] if items else None
            f = item.row if item is not None and isinstance(item.row, dict) else None
        else:
            f = self._file_at(self._files_table.currentRow())
        if f is None:
            self._hint.setText("没有选中文件。")
        return f

    def _selected_files(self) -> list[dict]:
        if self._file_view == "cards":
            return [it.row for it in self._file_grid.selected_items() if isinstance(it.row, dict)]
        rows = sorted({i.row() for i in self._files_table.selectedIndexes()})
        return [f for f in (self._file_at(r) for r in rows) if f is not None]

    def _selected_file_ids(self) -> list[int]:
        return [int(f["id"]) for f in self._selected_files() if f.get("id") is not None]

    def _on_files_table_selection(self, *_args) -> None:
        if self._syncing_files:
            return
        ids = {int(self._files[i]["id"]) for i in sorted({ix.row() for ix in self._files_table.selectedIndexes()})
               if 0 <= i < len(self._files) and self._files[i].get("id") is not None}
        self._syncing_files = True
        try:
            self._select_file_cards(ids)
        finally:
            self._syncing_files = False

    def _on_file_grid_selection(self, *_args) -> None:
        if self._syncing_files:
            return
        ids = {_as_id(it.key) for it in self._file_grid.selected_items()} - {None}
        self._syncing_files = True
        try:
            self._select_file_rows(ids)
        finally:
            self._syncing_files = False

    def _select_files(self, ids) -> None:
        self._select_file_cards(ids)
        self._select_file_rows(ids)

    def _select_file_cards(self, ids) -> None:
        grid = self._file_grid
        model = grid.card_model()
        sm = grid.selectionModel()
        if model is None or sm is None:
            return
        selection = QItemSelection()
        first = None
        for fid in ids:
            row = model.row_of_key(fid)
            if row >= 0:
                index = model.index(row, 0)
                selection.select(index, index)
                if first is None or row < first.row():
                    first = index
        sm.select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        if first is not None:
            sm.setCurrentIndex(first, QItemSelectionModel.SelectionFlag.NoUpdate)

    def _select_file_rows(self, ids) -> None:
        table = self._files_table
        sm = table.selectionModel()
        model = table.model()
        selection = QItemSelection()
        first = None
        last_col = max(0, table.columnCount() - 1)
        for r, f in enumerate(self._files):
            if _as_id(f.get("id")) in ids:
                selection.select(model.index(r, 0), model.index(r, last_col))
                if first is None:
                    first = model.index(r, 0)
        sm.select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        if first is not None:
            sm.setCurrentIndex(first, QItemSelectionModel.SelectionFlag.NoUpdate)

    def _preview_target(self, target) -> str:
        """文件卡片双击 / 回车、菜单第一项「预览」：卡片交来整张卡片，表格交来那一行。"""
        row = target.row if isinstance(target, CardItem) else target
        return self._preview_file(row if isinstance(row, dict) else None)

    def _preview_file(self, row: dict | None) -> str:
        """双击 / 回车：PDF、图片、Word 进右半屏那扇预览窗（2026-12-16 用户「双击任何文件以后默认半屏预览」，
        `activity/file_preview`，再双击别的在同一扇里换着看）；Excel 照旧去编辑页（用户同日拍板：这一支不改）；
        CAD 交给 CAD 通道；按名字认不出的取回来看内容，是表格、文字、PDF、图片的照样进预览窗，别的用系统程序开。
        返回中文结果。

        取件一律交给 `best_path`（→ `blobs.materialize`），本页不再自己判「本机有没有、
        该走哪条云端」。2026-09-12 去掉的那三段分支有个一直没人发现的顺序错误：
        URL 行只要本机没实体就去若依那个公共读桶重拉一遍，**哪怕它早就补传进了
        ERPF 私有桶**（`oss_key` 那一支写在 `elif` 里，永远轮不到 URL 行）。
        """
        if row is None:
            return ""
        # 2026-10-04 卡顿与瘦身 W05：取件（连库 + 缓存核对 + 没命中时从云端下载）挪到后台线程，
        # 取回来再在界面线程上弹预览（`activity/file_fetch.fetch_then`）。Word 的文字也在后台抽好
        from activity.file_fetch import fetch_then

        row = dict(row)
        kind = str(row.get("preview_kind") or "other")
        if kind == "docx":
            prepare = _docx_text_or_empty
        elif kind == "other" or (kind == "excel" and not self._feat.ok("orders.excel")):
            # 表格 / 文字在取件那条后台线程里就读好（界面线程上不解析大文件）
            from activity.file_preview import prepare
        else:
            prepare = None
        return fetch_then(self, row, lambda path, note, extra: self._show_fetched(row, kind, path, note, extra),
                          say=self._hint.setText, prepare=prepare)

    def _show_fetched(self, row: dict, kind: str, path: str, note: str, extra=None) -> str:
        """取回来之后（界面线程）：按类型打开。返回中文结果（提示条由 `fetch_then` 写）。

        PDF / 图片 / Word / 表格进右半屏那扇预览窗（2026-12-16，`activity/file_preview`）：窗不模态、换着看，
        关窗时整扇收掉（F6-5 那条：原先每看一份 PDF 留下约 14 MB、每张手机照片约 48 MB 不还）。
        名字用库里那份文件的名字（本机缓存那份按对象键命名，看不出是哪份）。"""
        from activity import file_preview
        from bll.files_open import open_file, open_in_cad

        name = str(row.get("file_name") or "") or Path(path).name
        exec_ = bool(self._exec_dialogs)
        if kind == "pdf":
            from ui.widgets.pdf_viewer import available

            ok, why = available()
            if ok:
                _ok, said, _note = file_preview.show_pdf(self, path, name=name, exec_=exec_)
            else:
                _ok, said = open_file(path)
                said = f"{why} {said}"
        elif kind == "image":
            _ok, said = file_preview.show_image(self, path, name=name, exec_=exec_)
        elif kind == "excel" and self._feat.ok("orders.excel"):
            # 用户第 7 条：Excel 要能编辑 + AI 辅助——编辑页已有这两样；2026-12-16 用户拍板这一支照旧双击进编辑页
            # （这个岗位用不了「Excel 编辑」就不进编辑页，照下面那条只读看格子，2026-11-02 / 12-16）
            self.go("excel", {"path": path, "file_id": row.get("id")})
            said = f"已在 Excel 编辑页打开 {Path(path).name}。"
        elif kind == "docx":
            said = self._preview_docx(path, name, text=extra)
        elif kind == "cad":
            _ok, said = open_in_cad(path)
        else:
            said = file_preview.show_preview(self, path, name=name, exec_=exec_,
                                             prepared=extra if isinstance(extra, tuple) else None)
        return f"{note} {said}".strip() if note else said

    def _preview_docx(self, path: str, name: str = "", text: str | None = None) -> str:
        """Word 文字预览（进半屏预览窗）。`text` 是后台已经抽好的文字（`fetch_then` 的 prepare）；没给就当场抽。"""
        if text is None:
            text = _docx_text_or_empty(path)
        from bll.widgets.viewer_text import docx_empty, docx_previewed

        name = name or Path(path).name
        if not text.strip():
            from bll.files_open import open_file

            _ok, said = open_file(path)
            return f"{docx_empty(name)}，已改用系统程序打开。{said}"
        from activity import file_preview

        file_preview.show_text(self, name, text, path=path, exec_=bool(self._exec_dialogs))
        return docx_previewed(name)

    def _open_file_row(self, row: dict | None) -> None:
        """「用电脑程序打开」：后台取件，取回来交给系统程序（2026-10-04 W05，`fetch_then`）。

        对外行为不变（收件箱 `_inbox_open_file` 也走这里）：返回 None、结果写提示条、
        打开过的记进 `_opened_file_ids`（刷新 / 「同步到云端」时据它回传本机改动）。"""
        if row is None:
            return
        from activity.file_fetch import fetch_then

        row = dict(row)

        def ready(path: str, note: str, _extra) -> str:
            from bll.files_open import open_file

            _ok, said = open_file(path)
            # 记下来：下次刷新 / 点「同步到云端」时检查本地有没有改过，改了就回传（用户第 3 条）
            if row.get("id") is not None:
                self._opened_file_ids[int(row["id"])] = path
            return f"{note} {said}".strip() if note else said

        fetch_then(self, row, ready, say=self._hint.setText)

    def bind_selected_files_to_order(self) -> str:
        rows = self._selected_files()
        if not rows:
            said = "没有选中文件。"
            self._hint.setText(said)
            return said
        # 在文件夹 / 范围视图里总是问（2026-09-24）：归到当前单 = 归回这个文件夹自己，点了什么都没发生
        target, ok = self._pick_target_order(always_ask=self._folder_key is not None)
        if not ok:
            return ""
        return self.bind_files_to(target, [int(r["id"]) for r in rows])

    def bind_files_to(self, order_id: int | None, file_ids: list[int]) -> str:
        """把若干文件归到某单号（None = 取消归属）。返回中文结果。"""
        from bll.store import db
        from bll.store.order_ops import bind_files

        if self._feat.off("orders.edit"):
            said = self._feat.said("orders.edit")
            self._hint.setText(said)
            return said
        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，文件没归到单上：{errtext.said(exc)}"
            self._hint.setText(said)
            return said
        try:
            said = bind_files(conn, order_id, file_ids)
        except ValueError as exc:
            said = errtext.said(exc)
        finally:
            conn.close()
        self.refresh()
        self._hint.setText(said)
        return said

    def delete_selected_files(self) -> str:
        rows = self._selected_files()
        if not rows:
            said = "没有选中文件。"
            self._hint.setText(said)
            return said
        return self._delete_files([int(r["id"]) for r in rows])

    def _delete_files(self, ids: list[int]) -> str:
        if not ids:
            return folder_actions.NO_DELETE_PICKED
        if self._feat.off("orders.delete"):
            said = self._feat.said("orders.delete")
            self._hint.setText(said)
            return said
        names = [f["file_name"] for f in self._files + self._final_files if f.get("id") in ids][:5]
        # 确认框只留问题与对象名（铁律 12；那一句在 folder_actions，网页同一份）
        if not self._confirm("删除文件", folder_actions.delete_files_question(names, len(ids)), "删除"):
            return ""
        from bll.store import db
        from bll.store.deletes import delete_files

        try:
            conn = db.connect()
        except OSError as exc:
            said = f"打不开数据库，文件没删成：{errtext.said(exc)}"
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

    def _hint_later(self, said: str) -> None:
        self._hint.setText(said)

    # ================================================================ 定位（AI 跳转与首页都走这里）

    def _locate_task_sheet(self, keyword: str):
        """按关键词找任务单（叠检索栏现在的条件）：`(命中张数, 第一张)`；查不成给一句中文原因。

        2026-10-04 D2：原先把全部任务单整行取回、摆进一张建着不挂的表再在格子里找字（共库上一次连库 +
        几百行），现在一次连库两句（`order_filter.locate_task_sheet`：COUNT + LIMIT 1）。
        驱动的英文报错只进日志（铁律 6）。"""
        from bll.store import db, order_filter
        from bll.store.order_filter import LedgerFilter

        f = self._filters if self._filters is not None else LedgerFilter()
        try:
            conn = db.connect()
        except OSError as exc:
            return f"打不开数据库——{errtext.said(exc)}"
        except Exception:  # noqa: BLE001 - 开库时 SQLite 抛的不是 OSError（别的线程正建表时的「database is locked」）：
            # 原文进日志、说人话，别让它从 apply_params（槽）里冒出去（同 refresh，2026-10-04 W13 复核）
            _log.exception("资源页按关键词定位任务单时开库出错")
            return f"打不开数据库——{_OPEN_FAILED}"
        try:
            return order_filter.locate_task_sheet(conn, keyword, **f.sheet_kwargs())
        except ValueError as exc:               # 条件本身不对（日期格式……）：原话就是人话
            return errtext.said(exc)
        except Exception:  # noqa: BLE001 - 读到一半断了：原文进日志，界面说人话
            _log.exception("资源页按关键词定位任务单时读库出错")
            return _READ_FAILED
        finally:
            conn.close()

    def apply_params(self, params: dict) -> str:
        """按参数定位：进某一单的文件夹（`order_id`）、填客户 / 单号进检索栏、进文件夹 / 切页签、
        按关键词定位到某一单（命中订单就进它的文件夹）。返回中文人话（前缀「已打开资源页，」）。

        focus 认得的词（旧的一个都没丢，AI 契约）：orders / files / drawings / folder /
        overview / summary / log / changes / chat / messages / import / export / customer /
        scope / filter / new_folder（2026-10-08 首页「新建订单文件夹」：弹新建那一扇，建好进那个文件夹）。
        """
        params = params or {}
        said: list[str] = []

        # 「AI审单」页点了一组（2026-11-08）：检索栏「收件状态」那一格选好那一组（空串 = 全部收件状态）
        if "inbox" in params and getattr(self, "_f_inbox", None) is not None:
            index = self._f_inbox.findData(str(params.get("inbox") or ""))
            if index >= 0 and self._feat.ok("orders.inbox"):
                self._f_inbox.setCurrentIndex(index)
                group = str(params.get("inbox") or "")
                said.append(f"收件状态：{self._f_inbox.itemText(index)}" if group else "收件状态：全部")

        # 点名了哪个客户 / 哪个订单号 / 要找什么：先回到列表层——文件夹里一切都打在那一单上，
        # 换了单还停在原来的文件夹里就是「看着 A、改的是 B」。点名了 id 的不在这里退：
        # `enter_folder` 自己会从别的文件夹里出来（进的就是同一个文件夹时不必出来再进）
        locating = any(str(params.get(k) or "").strip() for k in ("customer", "order_no", "keyword"))
        if locating and params.get("order_id") is None and self._folder_key is not None:
            self._set_list_view()
            # 文件要按列表层重列（进文件夹时列的是那一单的）。点名了客户 / 订单号的，下面清完定位条件
            # 还要整页再列一遍，这一遍就省了（2026-10-04 卡顿与瘦身：原先连列三遍）；只按关键词的照列
            if not any(str(params.get(k) or "").strip() for k in ("customer", "order_no")):
                self.refresh()

        # ---- 按主键点名一单（首页双击 / 「导出合同」、首页卡片「打开」按 id 交接，2026-09-24 复核 #2 / #7）----
        # 号会重（老库没有唯一索引）、会带空白、会在别的机器上刚换过号，也可能压根是空的；
        # 按号反查就会认错单或查不到、当场弹建号框。id 就是这一单本身。
        # 2026-09-28 起点名 = **进那一单的文件夹**（看得见的跳转；原先是悄悄「锁定」、人留在列表里，
        # 而单击已经不再定当前单，悄悄锁定就成了一个看不见的当前单）。不往订单号框里写字；
        # 这一单被检索栏筛掉了才清掉定位条件再列一遍（`enter_folder` → `_ensure_visible`），清了要说。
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
            said.append(f"没认出要打开的是哪一单（编号「{raw_id}」不是一个订单编号）")
        elif order_id is not None:
            opened = self.enter_folder(order_id)
            if self._folder_key != order_id:
                # 没进成（库打不开、删掉了）：别让导出落到别的单上，那句原因原样说出来
                order_missing = True
            said.append(opened.rstrip("。"))

        customer = str(params.get("customer") or "").strip()
        order_no = str(params.get("order_no") or "").strip()
        if order_id is None and not order_missing and (customer or order_no):
            # 明说了哪一单就是哪一单：检索栏只留这一趟点名的那一格（`_clear_locating_filters`），
            # 订单号框里的完整订单号就是锁定（2026-10-23 起 `order_no` 参数说的是订单号——JX 号）
            self._clear_locating_filters(customer, order_no)
            self.refresh()
            if self._db_why:
                # 这句回给 AI 转述：库没打开就不能说「库里没有叫 X 的客户」（2026-09-15）
                said.append(f"没能检索：打不开数据库——{self._db_why}")
            if customer and not self._db_why:
                hit = self.current_customer()
                said.append(f"已锁定客户「{hit}」" if hit
                            else f"库里没有叫「{customer}」的客户，按包含匹配检索")
            if order_no and not self._db_why:
                if self.current_order_id() is not None:
                    self._sync_order_selection()      # 锁的是谁，那张卡片 / 那一行画成选中
                said.append(f"已锁定订单号「{self.current_order_no() or order_no}」"
                            if self.current_order_id() is not None
                            else f"库里没有订单号「{order_no}」，按包含匹配检索")

        focus = str(params.get("focus") or "").strip()
        section = _SECTION_ALIASES.get(focus)
        if section is not None:
            if order_missing and section != "orders":
                said.append("点名的那一单没打开")
            else:
                said.append(self.show_section(section))
        elif focus in ("chat", "messages"):
            # 2026-09-07 用户第 6 条：沟通记录页签已下线（数据与查询都在，只是不在资源页显示）
            said.append("沟通记录页签已下线；沟通记录仍可通过 AI 查询")
        elif focus == "import":
            if self._feat.off("orders.import"):
                said.append(self._feat.said("orders.import"))
            else:
                self._import_btn.setFocus()
                said.append("点顶栏的「导入资料」图标选择要导入的文件")
        elif focus == "export":
            # 报价页「报价完成，回去出单」跳回来：接着出**当初点的那一种**（2026-09-05 第 2 条；
            # 2026-09-14 起订单与合同是两个出口，`doc` 带着当初点的是哪一个）
            what = "合同" if str(params.get("doc") or "") == "contract" else "订单"
            if order_missing:
                # 点名的那一单没打开：此刻的「当前单」是别的（或没有），照出就出错单、或弹一个
                # 不相干的建号框（2026-09-24 对抗式复核 #2）
                said.append(f"{what}没有导出")
            else:
                said.append(self._export_doc("contract" if what == "合同" else "order"))
        elif focus == "new_folder":
            # 首页「新建订单文件夹」（2026-10-08）：排到事件循环下一轮再弹新建那一扇——apply_params 还在壳层切页
            # 那一串调用里，当场 exec 会把导航卡在半路（同整理页端出挑文件的窗那一条）
            if self._feat.off("orders.new"):
                said.append(self._feat.said("orders.new"))        # 这个岗位用不了「新建订单」：只说这一句
            elif self._exec_dialogs:
                from PySide6.QtCore import QTimer

                QTimer.singleShot(0, self.new_folder_dialog)
                said.append("正在新建订单文件夹")
            else:
                said.append("没有新建订单文件夹：离屏模式不弹对话框")
        elif focus == "erp_push":
            # 明言AI「录进 ERP」（2026-11-18）：进了那一单的文件夹才弹窗，没进成不录到别的单上
            if order_missing or order_id is None or self._folder_key != order_id:
                said.append("没有录进 ERP：点名的那一单没打开")
            else:
                said.append(self.erp_push_order(order_id, params.get("file_id"), params.get("file_ids"),
                                                params.get("merge")))
        elif focus in ("fill_preview", "finalize"):
            # 订单助手（2026-12-09）：明言AI 让整理功能填合同预览 / 把合同预览放进已制合同（后者已过确认卡，这里不再问）
            if order_missing or order_id is None or self._folder_key != order_id:
                said.append(("没有填合同：" if focus == "fill_preview" else "没有放进已制合同：") + "点名的那一单没打开")
            elif focus == "fill_preview":
                said.append(self.assist_fill_contract() or "正在填合同")
            else:
                said.append(self.assist_finalize(ask=False))
        elif focus == "customer":
            said.append(self.customer_profile_dialog())
        elif focus == "scope":
            said.append(self.enter_scope_view())
        elif focus == "filter":
            # 首页「筛选」那颗键跳过来：筛的是列表，先回列表层，再把检索栏展开、光标放进「客户」
            if self._folder_key is not None:
                self.leave_folder()
            self._filters_collapsed = False
            self._apply_filter_collapse()
            self._f_customer.setFocus()
            said.append("已展开检索栏：在「客户」里填客户名（订单号、项目、日期这些条件也在这一栏），回车检索")

        keyword = str(params.get("keyword") or "").strip()
        if keyword and self._folder_key is not None:
            self.leave_folder()
        #: 台账那句「共 N 张任务单」：按检索栏那一份条件 COUNT 出来的（见文件头）
        n = self._sheets_listed
        n_orders = self._orders_table.rowCount()
        if keyword and self._db_why:
            # 列不出来就没查过：不能说「台账里没找到」——回给 AI，模型会原样转述
            # 成「库里没有这一单」（P6 复核，同下面「列不出台账」那一句）
            said.append(f"列不出台账，没能按「{keyword}」定位：打不开数据库——{self._db_why}")
        elif keyword:
            found = self._locate_task_sheet(keyword)
            failed = found if isinstance(found, str) else ""
            hits, first_sheet = (0, None) if failed else found
            # 订单主表也找（2026-09-07 订单为主）：任务单没命中而订单命中，就定位到订单
            order_hits = []
            for r in range(n_orders if not failed else 0):
                row_text = " ".join(
                    (self._orders_table.item(r, c).text() if self._orders_table.item(r, c) else "")
                    for c in range(self._orders_table.columnCount()))
                if keyword in row_text:
                    order_hits.append(r)
            if failed:
                # 查不成：不能说「台账里没找到」（回给 AI，模型会原样转述成「库里没有这一单」），
                # 也不退去订单表里找——任务单命中优先，没查过就不知道它命中不命中
                said.append(f"没能按「{keyword}」定位：{failed}")
            elif not hits and order_hits:
                # 命中即打开那一单的文件夹（2026-09-28：看得见的跳转。原先悄悄「锁定为当前单」、人留在
                # 列表层——单击不再定当前单之后，那就是一个看不见的当前单。不往检索栏里写字）。
                # 打开的是哪一单由「已打开订单号「X」的文件夹」那一句说（没有号的单说「订单号未提供」）
                if len(order_hits) > 1:
                    said.append(f"含「{keyword}」的订单有 {len(order_hits)} 个，打开了第一个")
                said.append(self.enter_folder(self._order_rows[order_hits[0]].get("id")).rstrip("。"))
            elif not hits:
                said.append(f"订单台账里没找到含「{keyword}」的单据")
            else:
                # 任务单号不当号用（2026-10-23 只用订单号）：不再把「JX….1」当名字摆出来，
                # 说的是它落在哪一单（进那一单的文件夹，那一句点名订单号）
                if hits == 1:
                    said.append(f"含「{keyword}」的生产任务单有 1 张")
                else:
                    said.append(f"含「{keyword}」的生产任务单有 {hits} 张，按第一张定位")
                sheet_order = _as_id(first_sheet.get("order_id"))
                if sheet_order is not None:
                    # 任务单归在某一单名下：进那一单的文件夹，它的 PDF 就在那里
                    said.append(self.enter_folder(sheet_order).rstrip("。"))
                else:
                    said.append("这张任务单还没归到任何一单" if hits == 1 else "第一张还没归到任何一单")
        elif not said:
            if self._db_why:
                # 回给 AI 的话：表是空的只因为列不出来，不是「库里没有单据」（2026-09-15）
                said.append(f"列不出台账：打不开数据库——{self._db_why}")
            elif n or n_orders:
                said.append(f"订单台账共 {n} 张任务单、{n_orders} 个订单")
            else:
                said.append("订单台账还是空的，库里没有单据")

        return "已打开资源页，" + "，".join(s for s in said if s) + "。"

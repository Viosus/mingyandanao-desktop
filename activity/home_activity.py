"""首页（2026-09-24 明言大脑电脑版改版，照抄得到大脑电脑版的主页）。

得到1 的主页自上而下：一个大会话框、「你还可以」一排五张卡、「笔记列表」。用户要的是：
- 会话框问的是**「有什么可以帮到你的吗？」**（`ui/widgets/prompt_box.py`）——发出去交给明言AI，
  右半边的 AI 栏展开（得到2 那样）；带附件照样发出去，附件放进对话就读（2026-12-13 用户：同 Claude Code，
  不要人确认；原先附件卡上「让 AI 读 / 解析入库」要人自己选、这里只放不发）；
- 「你还可以」是**导出合同、图纸信息提取、添加客户信息、添加知识库**，留一个口子到五张
  （`activity/home_actions.py`）；2026-10-26 起一排放不下就用滚轮左右滑（`QuickActionRow`），摆哪几张、什么先后
  由人自己定：标题右边那颗「管理」（`ui/widgets/quick_actions_dialog.py`）与卡片右键「不显示「X」」，记进 ui.yaml；
- 下面不是笔记列表，是**原接单页的数据库**——以卡片的样子列项目文件夹（资源页那一份，
  2026-09-24 改版第六步落地，见下面「订单文件夹」那几条）。

几条口径：
- 本页**不查库**：会话框交给对话，卡片交给目标页，数据库那一块跟资源页共用同一份（当前单只有
  资源页一个主人）。所以首页建起来零副作用，自检与离屏测试随便建。
- 说话只在一处：卡片下面那一行 `_note`（结果、拒绝原因都写这儿，不弹窗）。

「订单文件夹」那一块（2026-09-24 改版第六步，照得到1 的「笔记列表 3 刷新 …… 筛选 排序」那一行）：
- **数据不是首页的**：壳层把资源页的 `FolderFeed`（`activity/orders_feed.py`）交过来
  （`bind_folder_feed`），网格直接用它的**模型**——首页与资源页列的是同一份（同一个筛选、
  同一个排序）。当前单只有资源页一个主人（资源页里点进去的那个文件夹，或检索栏里填了完整订单号
  的那一单），首页只照 `feed.state()` 把它说出来。
- **单击只改选中的样子**（2026-09-28 用户「单击一个文件夹后台不应该有任何的计算和操作……正如你
  单击 windows 资源管理器里的任意一个文件夹一样」）：原先首页单击一张卡片 / 一行要请资源页换当前单
  （连一次库、查七条，资源页开着别的文件夹时还整页重列），现在单击、Ctrl+点、方向键、「···」、
  右键都只动首页自己网格 / 表格的选中，**不连库、不写字、不起计时器**；双击 / 回车才去资源页进
  那个文件夹。选中也不再与资源页共用（各管各的，那边的高亮不会跟着首页跳）。
  `tests/test_single_click_is_inert_offscreen.py` 钉着。
- **建窗口不碰库**：绑定时只接线、不列；列是进首页那一刻（`on_enter` → `refresh` → `feed.refresh()`，
  2026-09-25 起进门那一下该重列才重列：过期 / 库里的东西变了才列，「刷新」键一定列），
  资源页 refresh 里有「补 LS 号」这条写库（`tests/test_shell_layout_offscreen.py` 钉着）。
  2026-10-04 W13 起那一遍列在后台线程上（资源页 `refresh_folders`），窗口先画出来：列着的时候表头那枚
  小圈在转（`feed.state()["listing"]`），头一回还没列回来时角标与网格正中一个字都不写（没数过的 0 不说成「没有」）；
  首页发起的那一趟列完（`changed`）再把资源页攒着的那句话取走说出来。
- **上面那截不动、只有网格滚**：得到是整页一起滚，这里不照抄——网格外面再套一层滚动区，
  网格就被撑成全部卡片那么高，「只画看得见的那几张」（上千单也不卡）整个失效。
- **列不出不等于没有**：打不开库时网格正中写「列不出订单：打不开数据库——原因」，角标不写数；
  还没列过（刚建好、没进过首页）什么都不写；真列出来一个都没有时只写事实「没有订单文件夹」
  （2026-09-28 铁律 12：空状态只说事实，不指路）。
- 拖到网格上的文件照样挂进会话框（网格自己不收拖放，交给页面）；导入去资源页。
- **「大图标 / 详细信息」是首页自己的一格**（2026-09-28 用户「主页的订单文件夹逻辑应该是默认以框的
  形式排列而非条的形式」）：记在 ui.yaml `home.folder_view`（缺省 cards，`home_actions.HOME_DEFAULT`）。
  原先两页共用 `cards.view`，在资源页的文件夹里看一次「详细信息」首页就跟着变成一行一条、还记进了
  ui.yaml。首页的「详细信息」是一张自己的表，但**内容是那份卡片模型逐行摆出来的**（每行的格子就是
  卡片复制出来的那八格，表头就是资源页那张表的表头）、右键是同一份订单菜单——判据仍只在资源页一处，
  首页不另查、不另算。

「待办事项」那一条（2026-09-27 第二轮 S5 #5，`ui/widgets/todo_bar.py`）：摆在那一行结果与「订单文件夹」
之间。**数据不是首页的**：壳层把 `activity/todo_feed.py` 的那份交过来（`bind_todo_feed`），这里只接线、
按它手里的摆、把人做的事（点一条、勾一条、记一条、删一条）交回给它。单独建时零 IO，条上只写「没有待办」。
**2026-10-12 起只摆到点了、没做完的**（`TodoFeed.home_items`；带提醒时间、还没到点的与做完的在侧栏「待办」页），
「单子卡在哪一步」那一种拿掉了（做完了还反复提醒，用户「完全没必要提醒任何功能里面的待办事项」）。
- 点一条：带 `target` 的去那一页（`navigate_handler`；壳层回的那句是目标页给 AI 的话，2026-09-28 起
  不写到首页的 `_note` 上——铁律 12）；没有去处、能改的开「改待办」小窗（`ui/widgets/todo_edit_dialog.py`，同侧栏「待办」页
  那一扇）。**2026-12-12 起点一下不再等于勾掉它**（用户第 7 条「写了新的也不能修改」：原先点手写那一条就勾掉，首页只摆
  没做完的，那一条当场不见了）；勾掉只有勾选框与空格。右键一行弹「修改… / 完成 / 清掉提醒时间 / 去会话记录 / 删除」
  （`show_todo_menu`，进了自检的菜单闸门）。改、删没成照实说（「这条待办没改成。」），不说「改好了」。
- 清单在条里面滚（一屏 ui.yaml `home.todos.visible_rows` 条那么高，最多摆 `max_rows` 条），再多那一行「还有 N 条」点了去
  侧栏「待办」页；加的那一条回来换了真键（数据那边 `key_moved`），焦点跟着过去（`TodoBar.follow_key`）。
- 勾 / 记 / 删都交给数据那边（`set_manual_done` / `set_meeting_done` / `add_manual` / `remove_manual`），
  完了照它现在手里的重摆一遍——它自己也会发 `changed`，多摆一次只是几行内存里的东西。
- 会后待办进首页那一刻拉一次（`refresh` → `feed.refresh_meetings()`，拉不拉由它按过期判，
  同订单文件夹「进门那一下该重列才重列」）；拉的时候表头转圈（`busy_changed`）。
- 收起 / 展开记在 ui.yaml `home.todos.collapsed`（`HOME_DEFAULT["todos"]`，模板同值）。

会话框「收入文件夹」（2026-11-04 用户：「在首页上在ai对话框里面多加一个按键“收入文件夹”，此选项在用户放入文件时出现，
点击后会有“追加进已有”和“新建文件夹”两个功能选项」）：
- 键在会话框附件键右边（`PromptBox`），只在框里挂着附件时露出来；这个岗位用不了「导入资料」（`orders.import`）、
  放不了文件（`chat.files`）时根本不摆。点了弹两项菜单（`build_into_folder_menu`，进了自检的菜单闸门）：
  「追加进已有」挑一单（`OrderPickerDialog`，不摆「新建」那第三颗键），「新建文件夹」填客户 / 订单号 / 项目 / 两个日期
  （`NewOrderDialog`）——用不了「新建订单」（`orders.new`）、只看标过「信息收集完全」的账号（`limits.confirmed_only`）不摆这一项。
- **判据就是整理页「放进云文件夹」那一份**（`bll/formats/to_folder.put_into_folder`，网页版整理页同一份）：本机文件走导入、
  能解析的照常解析；库里的文件（资源页复制来的）按编号归——没在任何文件夹里的归过来，本来就在的不动，在别的文件夹里的不挪、点名；
  新建建不成一份都不放。列文件夹与客户名册、放进去都在后台（`upload_tasks.run_task`），**界面线程上不连库**；
  这期间那颗键灰着，同一批不放两回。结果那一句写在 `_note` 上（只说结果）。
- **附件放进去之后照留在框里**：人可能接着要问明言AI 这几份。
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMenu,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from activity.home_actions import (
    catalog,
    home_choice,
    home_int,
    home_setting,
    home_todos_int,
    registry,
    remember_quick_actions,
)
from bll import errtext
from bll.todos.model import KIND_MEETING
from bll.widgets.theme import T
from ui.styles.loader import wire_button_cursors
from ui.widgets.busy_spinner import BusySpinner
from ui.widgets.card_grid import CardGridView
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.details_table import DetailsTable
from ui.widgets.drag_feedback import PageDragFeedback
from ui.widgets.line_icons import IconButton
from bll.widgets import format_text as _ft
from ui.widgets.prompt_box import PromptBox
from ui.widgets.quick_action_card import QuickActionCard, QuickActionRow
from ui.widgets.table_menu import install_card_menu, install_row_menu
from ui.widgets.tips import data_tip, item_data_tip
from ui.widgets.todo_bar import TodoBar
from ui.widgets.todo_edit_dialog import NOT_EDITED, NOT_TICKED, TodoEditDialog, edited_said

_log = logging.getLogger(__name__)

#: 首页单独建（壳层没交资源页那份数据过来）时网格正中那句话：只说事实（铁律 12，不指路）
UNBOUND_TEXT = "订单文件夹没有接上"
#: 真列出来一个都没有（不是列不出）时那句话：空状态只说事实（铁律 12）。
#: 名字不叫 EMPTY_*（护栏按名字认「空状态引导」）
NONE_TEXT = "没有订单文件夹"
#: 打不开库时网格正中那句话（列不出不等于没有）
GATE_TEXT = "列不出订单：打不开数据库——{why}"
#: 文件夹网格最矮多高（逻辑像素，随字号缩放；2026-11-17 从「整整一排卡片」降下来，见 `_new_grid`）。手感参数
_GRID_MIN_PX = 56


class _NoteLabel(QLabel):
    """表头上那两句（「当前单：X」「按 客户『X』筛选」）：放不下就在末尾收成省略号，全文在悬停提示里。

    为什么不用普通 QLabel（2026-09-24）：不折行的 QLabel 最小宽度 = 整句话的宽度。客户名、
    项目名一长，这一行就把首页撑得比 AI 栏半屏时的工作区（600）还宽，右边的筛选、排序被挤出屏外。
    """

    def __init__(self, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(name)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def set_full_text(self, text: str) -> None:
        self._full = str(text or "")
        data_tip(self, self._full)          # 截短那一句的全文：数据，不是说明
        self.updateGeometry()
        self._fit()

    def full_text(self) -> str:
        return self._full

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.fontMetrics().horizontalAdvance(self._full) + T.px(4),
                     super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(min(T.px(48), self.sizeHint().width()), super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight,
                                              max(1, self.width()))
        if shown != self.text():
            self.setText(shown)


class _RowsTable(DetailsTable):
    """首页「详细信息」那张表：回车 = 进那一单的文件夹（同卡片上回车、资源页那张表双击）。
    2026-10-12 起是 `DetailsTable`：原先从没量过列宽（`defaultSectionSize=100`），合同号 / 单据号 / 客户名称在 100px 处被截。"""

    open_row = Signal(int)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentRow() >= 0:
            self.open_row.emit(self.currentRow())
            event.accept()
            return
        super().keyPressEvent(event)


class HomeActivity(PageDragFeedback, PageActivity):
    page_key = "home"
    page_title = "首页"
    #: 测试时置 False：选文件、挑单的对话框只建不弹
    _exec_dialogs = True

    def _build(self) -> None:
        #: 壳层注入：把话（和附件）交给明言AI。返回空串 = 发出去了；非空 = 为什么没发
        self.ai_submitter = None
        #: 壳层注入：去明言AI 页接着写（带话与附件，不发）
        self.ai_expander = None
        #: 壳层注入：跳页并拿回一句中文结果（同对话页的 navigate_handler）
        self.navigate_handler = None
        #: 已注册的页面 key（壳层注入）；卡片按它决定显示哪几张
        self.available_pages: tuple = ()
        self._pick_note = ""
        #: 这一趟（点卡片）有没有真的跳页：跳了，回来的那一句就是目标页给 AI 的话，不写到首页上
        self._navigated = False
        #: 资源页交过来的订单文件夹（`FolderFeed`）；单独建时为 None
        self._feed = None
        #: 至少列过一次了没有（没列过就什么都不说——没查过的事不下结论）
        self._listed = False
        #: 上一次因为打不开库写在 `_note` 里的那句（库好了要收回，别的话不动）
        self._said_gate = ""
        #: 首页发起的那一趟列文件夹还在后台（W13）：列完（`changed`）再把资源页攒着的那句话取走说出来
        self._notice_pending = False

        # 上面那截不动、只有网格滚（见文件头）：不套滚动区，列内容居中、最宽 column_max_width
        outer = QHBoxLayout(self)
        outer.setContentsMargins(T.px(24), T.px(16), T.px(24), T.px(16))
        outer.setSpacing(0)
        outer.addStretch()
        column = QWidget()
        column.setObjectName("homeColumn")
        column.setMaximumWidth(T.px(home_int("column_max_width")))
        self._column = column
        col = QVBoxLayout(column)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(10))
        self._col = col
        outer.addWidget(column, stretch=1)
        outer.addStretch()

        self._prompt = PromptBox(max_lines=home_int("prompt_max_lines"))
        mark_anchor(self._prompt, "prompt")        # 新手引导的锚（config/prompt_tour.md `page:home`）
        self._prompt.submitted.connect(self._on_submitted)
        self._prompt.expand_requested.connect(self._on_expand)
        self._prompt.notice.connect(lambda said: self._say(said))     # 附件右键「另存为…」的结果（2026-10-26）
        # 「收入文件夹」（2026-11-04）：挂着附件时露出来，点了在键下面弹「追加进已有 / 新建文件夹」
        self._prompt.into_folder_requested.connect(self.show_into_folder_menu)
        #: 正在列文件夹 / 正在把附件放进去：那颗键灰着，同一批不放两回
        self._packing = False
        col.addWidget(self._prompt)

        # 「你还可以」那一行：名字 + 右边一颗「管理」（2026-10-26：摆哪几张、什么先后人自己定；全关掉了也还在，
        # 不然关完就再也找不回来）
        qa_head = QHBoxLayout()
        qa_head.setContentsMargins(0, 0, 0, 0)
        qa_head.setSpacing(T.px(6))
        more = QLabel("你还可以")
        more.setObjectName("homeSectionTitle")
        self._qa_title = more
        qa_head.addWidget(more)
        qa_head.addStretch()
        from bll.widgets.quick_actions import MANAGE

        self._qa_manage_btn = IconButton("edit", MANAGE)
        self._qa_manage_btn.clicked.connect(self.manage_quick_actions)
        qa_head.addWidget(self._qa_manage_btn)
        col.addLayout(qa_head)
        self._qa_row = QuickActionRow()
        col.addWidget(self._qa_row)
        #: 这个岗位用不用得了「你还可以」（2026-11-02，`_apply_features`；`rebuild_actions` 摆卡时也看它）
        self._quick_allowed = True
        self._note = QLabel("")
        self._note.setObjectName("homeNote")
        self._note.setWordWrap(True)
        self._note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._note.hide()
        col.addWidget(self._note)

        # 「待办事项」那一条（2026-09-27 S5 #5，见文件头）：数据是壳层交来的 `TodoFeed`（`bind_todo_feed`），
        # 单独建时零 IO、只写「没有待办」；收起 / 展开按 ui.yaml 摆，人点了才记
        self._todo_feed = None
        #: 「改待办」小窗与一行的右键菜单（测试里 `_exec_dialogs=False` 时只建不弹，留着给用例看、填）
        self._last_todo_dialog = None
        self._last_todo_menu = None
        self._todo_bar = TodoBar()
        self._todo_bar.set_limits(home_todos_int("visible_rows"), home_todos_int("max_rows"))
        self._todo_bar.set_collapsed(_todos_collapsed())
        self._todo_bar.toggled.connect(self._remember_todos_collapsed)
        self._todo_bar.activated.connect(self._on_todo_activated)
        self._todo_bar.done_changed.connect(self._on_todo_done_changed)
        self._todo_bar.added.connect(self._on_todo_added)
        self._todo_bar.removed.connect(self._on_todo_removed)
        self._todo_bar.edit_requested.connect(self.edit_todo)
        self._todo_bar.remind_cleared.connect(lambda key: self.apply_todo_edit(key, None, ""))
        self._todo_bar.menu_requested.connect(lambda item, pos: self.show_todo_menu(item, pos))
        self._todo_bar.more_requested.connect(lambda: self.go("todos"))
        col.addWidget(self._todo_bar)

        # 数据库那一块：订单文件夹（资源页那一份，见文件头）。表头照得到1「笔记列表 3 刷新 …… 筛选 排序」
        # 表头那一行与网格装在一个壳里（`_folders_box`，2026-11-02）：岗位用不了「订单文件夹」时整块不摆。壳零边距、
        # 行距同列的行距，几何与原先直接摆在列里一样
        self._folders_box = QWidget()
        self._folders_box.setObjectName("homeFoldersBox")
        fb = QVBoxLayout(self._folders_box)
        fb.setContentsMargins(0, 0, 0, 0)
        fb.setSpacing(T.px(10))
        head = QHBoxLayout()
        head.setContentsMargins(0, T.px(10), 0, 0)
        head.setSpacing(T.px(6))
        cap = QLabel("订单文件夹")
        cap.setObjectName("homeSectionTitle")
        head.addWidget(cap)
        self._count_badge = QLabel("")
        self._count_badge.setObjectName("homeCountBadge")
        self._count_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._count_badge.hide()
        head.addWidget(self._count_badge, 0, Qt.AlignmentFlag.AlignVCenter)   # 小角标，不撑满整行高
        # 订单文件夹在后台列着的时候转圈（2026-10-04 W13：开机窗口先画出来，列表随后到；不配字，铁律 12）
        self._list_spinner = BusySpinner(self, size=T.icon_px(14))
        head.addWidget(self._list_spinner, 0, Qt.AlignmentFlag.AlignVCenter)
        self._refresh_btn = IconButton("refresh", "刷新订单文件夹")
        self._refresh_btn.clicked.connect(self._on_refresh_clicked)
        head.addWidget(self._refresh_btn)
        self._current_note = _NoteLabel("homeCurrentNote")
        self._current_note.hide()
        head.addWidget(self._current_note)
        self._filter_note = _NoteLabel("homeFilterNote")
        self._filter_note.hide()
        head.addWidget(self._filter_note)
        # 「清除」2026-09-26 起是一枚叉的图标键（objectName 照旧叫 homeClearFilter）；
        # 悬停与读屏名就是「清除」（2026-09-28 铁律 12：只写名字）
        self._clear_btn = IconButton("close", "清除")
        self._clear_btn.setObjectName("homeClearFilter")
        self._clear_btn.clicked.connect(self._on_clear_filters)
        self._clear_btn.hide()
        head.addWidget(self._clear_btn)
        head.addStretch()
        self._filter_btn = IconButton("filter", "筛选")
        self._filter_btn.clicked.connect(self._on_filter_clicked)
        head.addWidget(self._filter_btn)
        self._sort_btn = IconButton("sort", "排序")
        self._sort_btn.clicked.connect(self._show_sort_menu)
        head.addWidget(self._sort_btn)
        # 「大图标 / 详细信息」：与资源页那一对同样的图标与叫法，但是首页自己的一格（见文件头）
        view = home_choice("folder_view")
        self._view_btn_pairs: list[tuple] = []
        for mode, icon, tip in (("cards", "grid", "大图标"), ("rows", "list", "详细信息")):
            btn = IconButton(icon, tip)
            btn.setCheckable(True)
            btn.setChecked(mode == view)
            btn.clicked.connect(lambda _=False, m=mode: self._on_view_clicked(m))
            self._view_btn_pairs.append((mode, btn))
            head.addWidget(btn)
        fb.addLayout(head)

        self._list_stack = QStackedWidget()
        self._grid = self._new_grid()
        self._list_stack.addWidget(self._grid)
        #: 「详细信息」那张表每一行对应的卡片（行号 → CardItem）
        self._row_items: list = []
        self._rows = self._new_rows_table()
        self._list_stack.addWidget(self._rows)
        self._list_stack.setCurrentIndex(1 if view == "rows" else 0)
        fb.addWidget(self._list_stack, stretch=1)
        col.addWidget(self._folders_box, stretch=1)
        self.setAcceptDrops(True)
        wire_button_cursors(self)
        self.rebuild_actions()
        self._apply_features()

    # ---- 按岗位开门关门（2026-11-02，`bll/auth/features`） ----

    def _apply_features(self) -> None:
        """首页上这个岗位用不了的几块根本不摆（用户「用户的界面上根本就不显示此功能相应的选项和界面」）：
        提问框跟着「明言AI」（`chat`）、附件跟着 `chat.files`，「你还可以」整排（`home.quick`）、待办栏（`home.todos`）、
        订单文件夹那一块（`home.folders`）各按自己的键。建页时跑一次、换账号（`on_identity_changed`）再跑。"""
        from bll.auth import features

        chat_ok = features.allowed("chat")
        self._prompt.setVisible(chat_ok)
        self._prompt.set_files_allowed(chat_ok and features.allowed("chat.files"))
        # 「收入文件夹」跟着资源页的「导入资料」那一把（放进云文件夹就是往那一单里导文件）
        self._prompt.set_into_folder_allowed(features.allowed("orders.import"))
        self._quick_allowed = features.allowed("home.quick")
        self._qa_title.setVisible(self._quick_allowed)
        self._qa_manage_btn.setVisible(self._quick_allowed)
        self._qa_row.setVisible(self._quick_allowed and bool(self._qa_row.cards))
        self._todo_bar.setVisible(features.allowed("home.todos"))
        self._folders_box.setVisible(features.allowed("home.folders"))

    def on_identity_changed(self) -> None:
        """换了账号 / 刷了令牌（壳层 `refresh_identity` 逐页转调）：岗位可能变了，几块重新开门关门、卡片重摆。"""
        self._apply_features()
        self.rebuild_actions()

    def _usable_pages(self) -> tuple:
        """卡片能去的页：已注册的（壳层注入）里再去掉这个岗位用不了的（2026-11-02）——同「目标页没落地的卡不显示」
        那条判据，一张点了只会说「用不了」的卡不摆。"""
        from bll.auth import features

        return tuple(k for k in self.available_pages if features.page_allowed(k))

    # ---- 「你还可以」 ----

    def rebuild_actions(self) -> None:
        """按配置与已注册的页面重摆卡片（壳层把页面都建好之后调一次）。"""
        cards = []
        self._qa_cards = {}
        for action in registry(self._usable_pages()):
            card = QuickActionCard(action.key, action.title, action.icon)
            card.clicked.connect(lambda _=False, k=action.key: self.run_quick_action(k))
            card.menu_requested.connect(self.show_quick_menu)
            cards.append(card)
            self._qa_cards[action.key] = card
        self._qa_row.set_cards(cards)
        self._qa_row.setVisible(bool(cards) and getattr(self, "_quick_allowed", True))
        self._sync_quick_limits()

    def _sync_quick_limits(self) -> None:
        """「新建订单文件夹」那张卡：只看标过「信息收集完全」的文件夹的账号灰掉（2026-10-20，`bll/auth/limits.py`）。
        登录换人之后进首页（`refresh`）再对一遍。"""
        from bll.auth import limits

        card = getattr(self, "_qa_cards", {}).get("new_order_folder")
        if card is not None:
            card.setEnabled(not limits.confirmed_only())

    def manage_quick_actions(self) -> str:
        """「管理」：弹那扇窗勾选摆哪几张、排先后；点了「确定」才写 ui.yaml、重摆卡片。返回那一句（取消回空串）。
        离屏（`_exec_dialogs=False`）只建不弹，当取消。"""
        from PySide6.QtWidgets import QDialog

        from ui.widgets.quick_actions_dialog import QuickActionsDialog

        entries = [(a.key, a.title, shown) for a, shown in catalog(self._usable_pages())]
        dlg = QuickActionsDialog(entries, self.window())
        try:
            if not self._exec_dialogs or dlg.exec() != QDialog.DialogCode.Accepted:
                return ""
            shown, hidden = dlg.choice()
        finally:
            dlg.deleteLater()
        return self._apply_quick_layout(shown, hidden)

    def build_quick_menu(self, key: str = ""):
        """卡片右键那一份菜单（不弹）：「不显示「X」」/「管理…」。没给 `key` 时是第一张卡。"""
        from PySide6.QtWidgets import QMenu

        cards = getattr(self, "_qa_cards", {})
        key = str(key or next(iter(cards), ""))
        card = cards.get(key)
        from bll.widgets import quick_actions as qa

        menu = QMenu(self)
        menu.setObjectName("quickActionMenu")
        title = card.text() if card is not None else ""
        act = menu.addAction(qa.hide_label(title), lambda: self._hide_quick_action(key))
        act.setEnabled(card is not None)
        menu.addSeparator()
        menu.addAction(qa.MANAGE_MENU, self.manage_quick_actions)
        return menu

    def show_quick_menu(self, key: str = "", pos=None) -> None:
        """卡片右键：弹 `build_quick_menu` 那一份（自检的菜单闸门从这里真 exec 一遍）。"""
        menu = self.build_quick_menu(key)
        if pos is None:
            card = getattr(self, "_qa_cards", {}).get(str(key or next(iter(getattr(self, "_qa_cards", {})), "")))
            target = card if card is not None else self._qa_manage_btn
            pos = target.mapToGlobal(target.rect().center())
        try:
            menu.exec(pos)
        finally:
            menu.deleteLater()

    def _hide_quick_action(self, key: str) -> str:
        """卡片右键「不显示」：这一张挪进关掉的那一张单子，别的照原样（`bll/widgets/quick_actions.hide_one`，网页版同一份）。"""
        from bll.widgets import quick_actions as qa

        shown, hidden = qa.hide_one(catalog(self._usable_pages()), key)
        return self._apply_quick_layout(shown, hidden)

    def _apply_quick_layout(self, shown, hidden) -> str:
        """记进 ui.yaml 并照它重摆卡片。返回那一句（写在卡片下面那一行）。
        两张单子先照 `quick_actions.tidy` 收一遍（只留名册上有的、去重、关掉的不含摆着的；网页版同一份）。"""
        from activity.home_actions import known_keys
        from bll.widgets import quick_actions as qa

        shown, hidden = qa.tidy(shown, hidden, known_keys())
        remember_quick_actions(shown, hidden)
        self.rebuild_actions()
        said = qa.shown_said(len(self._qa_row.cards))
        self._say(said)
        return said

    def run_quick_action(self, key: str) -> str:
        """点一张卡。返回那一句（给 AI 与用例）；**跳了页就不写到首页上**：那一句是目标页回给
        模型的话（`apply_params`），人已经站在那一页上了（2026-09-28 铁律 12：送给模型的字
        不许再写到页面上）。没跳成（没挑单、没选图纸……）才是首页自己的结果，写在下面。"""
        for action in registry(self._usable_pages()):
            if action.key == key:
                self._navigated = False
                said = str(action.run(self) or "")
                self._say("" if self._navigated else said)
                return said
        said = f"「你还可以」里没有这一项（{key}）。"
        self._say(said)
        return said

    def _say(self, text: str) -> str:
        self._note.setText(text)
        self._note.setVisible(bool(text))
        return text

    # ---- 订单文件夹（资源页那一份，见文件头） ----

    def _new_grid(self, *, menu: bool = True) -> CardGridView:
        """建一张文件夹网格。`menu=True`（还没接资源页的数据）时装一份空菜单：页面上**每一张**
        网格都要有右键菜单（`tests/test_table_menu.py::test_every_card_grid_has_a_row_menu`），
        接上之后换成资源页那一份（`feed.install_menu`）。"""
        grid = CardGridView(kind="folder")
        # 新手引导的锚打在网格上（不打在栈上）；接上资源页那一份时换的是新网格，所以在这儿打，两张都有
        mark_anchor(grid, "folders")
        # 首页的文件夹卡比资源页大一号：一行最多 `home.folder_max_columns`（缺省 4）张，不照
        # 两页共用的 `cards.max_columns`（6）摆。覆盖存在网格上，它重读配置时会合并进去
        grid.set_overrides(max_columns=home_int("folder_max_columns"))
        # 网格不当拖放目标：拖到它上面的文件一律由页面接（挂进会话框，首页的拖放不导入），
        # 也就不会出现资源页那种「放进这一单」的虚线框——那是在说一件首页不做的事
        grid.setAcceptDrops(False)
        grid.viewport().setAcceptDrops(False)
        # 窗口矮时挤的是网格（上面那截不动），但只保到一截卡片高（2026-11-17）：原先保到整整一排（约 170px），
        # 首页的下限因此加到 693、整个主窗口不许矮过 783——1366×768 的屏幕可用区只有 728，150% 缩放的笔记本只有 690
        # 上下，窗口底下那截（各页列表的下半截、底栏）落在屏幕外面，用户报「列表被遮挡、只露出一两行」。网格自己能滚
        grid.setMinimumHeight(T.px(_GRID_MIN_PX))
        grid.set_empty_text(UNBOUND_TEXT)
        # 单击不接（见文件头）：只有双击 / 回车有事做
        grid.open_requested.connect(self._on_card_open)
        if menu:
            self._grid_menu = install_card_menu(grid, kind="order", on_result=self._say)
            self._grid_menu.ask_ai.connect(self.ask_ai.emit)
        return grid

    def _new_rows_table(self, *, menu: bool = True) -> _RowsTable:
        """建一张「详细信息」表。同网格：还没接资源页的数据时装一份空菜单（每张表都要有右键，
        `tests/test_table_menu.py::test_every_table_has_a_row_menu`），接上之后整张换新的。"""
        table = _RowsTable(0, 0)
        table.setObjectName("homeRowsTable")
        table.verticalHeader().setVisible(False)
        table.setAlternatingRowColors(True)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.horizontalHeader().setStretchLastSection(True)
        # 关键列按表头名认（它的列来自 feed.row_columns()）：订单号 / 客户名称封 480、其余 320
        table.set_key_columns("订单号", "客户名称")
        table.setAcceptDrops(False)
        table.viewport().setAcceptDrops(False)
        table.setMinimumHeight(self._grid.minimumHeight())
        # 单击、方向键不接（见文件头）：选中只是样子；双击 / 回车才去资源页进那个文件夹
        table.cellDoubleClicked.connect(lambda r, _c: self._on_row_open(r))
        table.open_row.connect(self._on_row_open)
        if menu:
            self._rows_menu = install_row_menu(table, kind="order", row_getter=self._row_at,
                                               on_result=self._say)
            self._rows_menu.ask_ai.connect(self.ask_ai.emit)
        return table

    def _row_at(self, r: int):
        item = self._row_items[r] if 0 <= r < len(self._row_items) else None
        return getattr(item, "row", None)

    def view_mode(self) -> str:
        return "rows" if self._list_stack.currentWidget() is self._rows else "cards"

    def folder_feed(self):
        """绑上的那份 `FolderFeed`（单独建时 None）。"""
        return self._feed

    def bind_folder_feed(self, feed) -> None:
        """接上资源页的订单文件夹（壳层在页面都建好之后调一次）。**只接线、不列**：建窗口不碰库。

        换一张新网格来接，不在旧网格上改：旧网格上已经装了一份菜单（右键接着一个槽），
        在同一张网格上再装一份，右键就弹两个菜单。
        """
        if feed is None or feed is self._feed:
            return
        if self._feed is not None:
            try:
                self._feed.changed.disconnect(self._on_feed_changed)
            except (RuntimeError, TypeError):
                pass
            try:
                self._feed.model.modelReset.disconnect(self._fill_rows)
            except (RuntimeError, TypeError):
                pass
        grid = self._new_grid(menu=False)
        own_model, own_sel = grid.model(), grid.selectionModel()
        # 只用资源页那一份**模型**；选中是首页自己的（`setModel` 给网格新建的那一份，2026-09-28：
        # 选中只是样子，不再是「当前单」，两页共用一个选中只会让资源页的高亮跟着首页的单击跳）
        grid.setModel(feed.model)
        for obj in (own_sel, own_model):
            if obj is not None and obj is not feed.model and obj is not grid.selectionModel() \
                    and obj.parent() is grid:
                obj.deleteLater()
        self._grid_menu = feed.install_menu(grid, on_result=self._say)
        relay = getattr(self._grid_menu, "ask_ai", None)
        if relay is not None:
            relay.connect(self.ask_ai.emit)      # 菜单上的「问 AI」：填进对话框，不替人发
        showing_rows = self.view_mode() == "rows"
        old = self._grid
        self._list_stack.removeWidget(old)
        self._list_stack.insertWidget(0, grid)
        old.hide()
        # 先从页面上摘下来再删：删是排队的，排着的这段时间 findChildren 还找得到它，谁顺手去点它的菜单、读它的名字就撞上一个已经删掉的对象（Win7 点击关实见：P7 那次弹菜单的内层循环提前把它删了）
        old.setParent(None)
        old.deleteLater()
        self._grid = grid
        # 「详细信息」那张表也换一张新的，装资源页那份订单菜单（理由同网格：别让一张表弹两个菜单）
        table = self._new_rows_table(menu=False)
        self._rows_menu = feed.install_table_menu(table, row_getter=self._row_at,
                                                  on_result=self._say)
        relay = getattr(self._rows_menu, "ask_ai", None)
        if relay is not None:
            relay.connect(self.ask_ai.emit)
        old_rows = self._rows
        self._list_stack.removeWidget(old_rows)
        self._list_stack.insertWidget(1, table)
        old_rows.hide()
        # 先从页面上摘下来再删：删是排队的，排着的这段时间 findChildren 还找得到它，谁顺手去点它的菜单、读它的名字就撞上一个已经删掉的对象（Win7 点击关实见：P7 那次弹菜单的内层循环提前把它删了）
        old_rows.setParent(None)
        old_rows.deleteLater()
        self._rows = table
        self._list_stack.setCurrentIndex(1 if showing_rows else 0)
        self._feed = feed
        self._listed = False
        feed.changed.connect(self._on_feed_changed)
        # 卡片换了一批（资源页重列、换排序）表跟着重摆；别的变化（当前单、筛选、库）只改表头那几句
        feed.model.modelReset.connect(self._fill_rows)
        wire_button_cursors(self)
        self._fill_rows()
        self._sync_from_feed()

    def refresh(self, force: bool = False) -> None:
        """进首页（`on_enter`）与点「刷新」时列一遍：交给资源页那一份去列（查库、补号都在那边）。
        「新建订单文件夹」那张卡灰不灰也在这一下对一遍（2026-10-20，`_sync_quick_limits`）。

        进门那一下**该重列才重列**（`feed.refresh()` 缺省：从没列过、库里的东西变了、或过期了；
        2026-09-25 切页卡顿那一轮）；点「刷新」是人明说了要列，`force=True` 一定列。

        会后待办也在这一下拉（`refresh_meetings()`，拉不拉由它按过期判）；那颗「刷新」键管的是
        订单文件夹，不替它强拉。
        """
        self._sync_quick_limits()
        todos = self._todo_feed
        if todos is not None:
            try:
                todos.refresh_meetings()
            except Exception:  # noqa: BLE001 - 拉不到会后待办不该拦住订单文件夹；原因进日志
                _log.exception("首页拉会后待办失败")
        feed = self._feed
        if feed is None:
            return
        try:
            feed.refresh(force=force)
        except Exception:  # noqa: BLE001 - 槽里抛出去 = 点了没反应；原因进日志，界面说人话
            _log.exception("首页刷新订单文件夹失败")
            self._listed = True
            self._sync_from_feed()
            said = "列不出订单：刷新时出了错。"
            self._grid.set_empty_text(said)
            self._say(said)
            return
        self._listed = True
        self._sync_from_feed()
        if self._feed_state().get("listing"):
            # 列在后台（2026-10-04 W13）：那句话等列完（`changed`）再取
            self._notice_pending = True
            return
        # 这一次是首页发起的列：列的时候补了号、筛选挡住了什么，资源页攒下的那句话由首页说出来
        self._notice_pending = False
        notice = self._take_notice()
        if notice:
            self._say(notice)

    def _take_notice(self) -> str:
        try:
            return str(self._feed.take_notice() or "").strip()
        except Exception:  # noqa: BLE001
            _log.exception("首页取订单文件夹的提示失败")
            return ""

    def _feed_state(self) -> dict:
        try:
            return dict(self._feed.state() or {})
        except Exception:  # noqa: BLE001 - 取不到状态就当什么都不知道，不猜
            _log.exception("首页取订单文件夹的状态失败")
            return {}

    def _on_feed_changed(self) -> None:
        self._listed = True
        self._sync_from_feed()
        if self._notice_pending and not self._feed_state().get("listing"):
            # 首页发起的那一趟列完了（W13）：资源页攒下的那句话（检索栏写错、开着的文件夹被筛掉了）由首页说出来
            self._notice_pending = False
            notice = self._take_notice()
            if notice:
                self._say(notice)

    def _sync_from_feed(self) -> None:
        """角标、「当前单」、筛选那一句与网格正中那句话，全照 `feed.state()` 摆。"""
        if self._feed is None:
            return
        st = self._feed_state()
        why = str(st.get("db_why") or "").strip()
        count = _as_count(st.get("count"))
        # 后台还在列（W13）：转圈；从没列出来过的时候手上的 0 不是数过的 0，不下结论
        listing = bool(st.get("listing"))
        if listing:
            self._list_spinner.start()
        else:
            self._list_spinner.stop()
        known = self._listed and (bool(st.get("listed", True)) or not listing)
        # 角标只在真数过的时候写数：列不出时写个 0 就是在说「没有」
        show_count = known and not why and count is not None
        self._count_badge.setText(str(count) if show_count else "")
        self._count_badge.setVisible(show_count)
        current = str(st.get("current_label") or "").strip()
        self._current_note.set_full_text(f"当前单：{current}" if current else "")
        self._current_note.setVisible(bool(current))
        flt = str(st.get("filter_note") or "").strip()
        self._filter_note.set_full_text(flt)
        self._filter_note.setVisible(bool(flt))
        self._clear_btn.setVisible(bool(flt))
        # 排序键的悬停只写名字「排序」（铁律 12）：现在按哪种排，菜单里打着勾
        # 视图不跟 feed 走（首页自己的一格），选中也不跟当前单挪（选中只是样子，见文件头）

        if why:
            text = GATE_TEXT.format(why=why)
        elif not known:
            text = ""                      # 还没列过 / 头一回还在列：没查过的事不下结论
        elif flt:
            from bll.widgets.folder_text import filtered_none

            text = filtered_none(flt)
        else:
            text = NONE_TEXT
        self._grid.set_empty_text(text)

        # 库挡住了、网格里却还摆着上一回的卡片：说一句，别让人把旧的当成刚列出来的
        model = self._grid.card_model()
        stale = f"这一次{GATE_TEXT.format(why=why.rstrip('。'))}。下面还是上一回列出来的。" \
            if why and model is not None and model.has_cards() else ""
        # 「详细信息」那张表没有网格正中那句话可写：表是空的时候同一句话写在下面（P6 复核：
        # 没登录就开在详细信息上，眼前只有一张带表头的空表——看着就是「没有」）
        rows_empty = text if self.view_mode() == "rows" and self._rows.rowCount() == 0 else ""
        stale = stale or rows_empty
        if stale:
            if self._note.text() != stale:
                self._say(stale)
            self._said_gate = stale
        elif self._said_gate:
            if self._note.text() == self._said_gate:
                self._say("")              # 只收回自己说的那句，别的话不动
            self._said_gate = ""

    def _on_refresh_clicked(self, *_args) -> None:
        if self._feed is None:
            self._say(UNBOUND_TEXT)
            return
        self.refresh(force=True)         # 人点了「刷新」就是要列，不看过没过期

    def _on_clear_filters(self, *_args) -> None:
        feed = self._feed
        if feed is None:
            return
        try:
            feed.clear_filters()
        except Exception:  # noqa: BLE001
            _log.exception("首页清除筛选失败")
            self._say("清除筛选时出了错。")
            return
        self._sync_from_feed()
        # 清筛选会让资源页整页重列，重列时攒下的那句话（开着的文件夹被筛掉了……）由发起的这一页说出来
        # （同 refresh）——不取走的话下一次列就被冲掉了。2026-10-23 之前这里还有「自动补了临时号」那一句
        notice = self._take_notice()
        if notice:
            self._say(notice)

    def _on_filter_clicked(self, *_args) -> None:
        """筛选条件只在资源页那一处（八个格子、折叠、清除都在那边），首页不另摆一份。"""
        self.go("orders", {"focus": "filter"})

    def build_sort_menu(self) -> QMenu:
        """排序菜单：资源页那几种排法，现在用的那一种打勾。**不用 QActionGroup**（Win7 版没有）。"""
        menu = QMenu(self)
        feed = self._feed
        choices: list = []
        current = ""
        if feed is not None:
            try:
                choices = [(str(k), str(v)) for k, v in (feed.sort_choices() or ())]
                current = str(feed.current_sort() or "")
            except Exception:  # noqa: BLE001
                _log.exception("首页取排序方式失败")
                choices = []
        if not choices:
            # 没得排就灰着一项事实，不指路（铁律 12）
            menu.addAction("没有可选的排序").setEnabled(False)
            return menu
        for key, label in choices:
            act = menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(key == current)
            act.triggered.connect(lambda _=False, k=key: self._set_sort(k))
        return menu

    def _show_sort_menu(self, *_args) -> QMenu:
        # 手工 QMenu，不用 setMenu（Qt 会在按钮上画三角箭头，违反铁律 5）
        menu = self.build_sort_menu()
        if self._exec_dialogs:
            menu.exec(self._sort_btn.mapToGlobal(self._sort_btn.rect().bottomLeft()))
            menu.deleteLater()
        return menu

    def _set_sort(self, key: str) -> None:
        feed = self._feed
        if feed is None:
            return
        try:
            feed.set_sort(key)
        except Exception:  # noqa: BLE001
            _log.exception("首页换排序失败")
            self._say("换排序时出了错。")
            return
        self._sync_from_feed()

    # ---- 待办事项（数据是壳层交来的那一份，见文件头） ----

    def todo_bar(self) -> TodoBar:
        return self._todo_bar

    def todo_feed(self):
        """绑上的那份待办数据（单独建时 None）。"""
        return self._todo_feed

    def bind_todo_feed(self, feed) -> None:
        """接上待办的数据（壳层在页面都建好之后调一次）。只接线、按它现在手里的摆一遍，
        **不拉会后待办**——拉是进首页那一刻 `refresh` 里的事（同订单文件夹：建窗口不碰库、不碰网）。"""
        if feed is None or feed is self._todo_feed:
            return
        old = self._todo_feed
        if old is not None:
            pairs = [(old.changed, self._reload_todos), (old.busy_changed, self._todo_bar.set_busy)]
            if hasattr(old, "key_moved"):
                pairs.append((old.key_moved, self._todo_bar.follow_key))
            for sig, slot in pairs:
                try:
                    sig.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        self._todo_feed = feed
        feed.changed.connect(self._reload_todos)
        feed.busy_changed.connect(self._todo_bar.set_busy)
        if hasattr(feed, "key_moved"):                 # 加的那一条回来换了真键：焦点跟过去（2026-12-12）
            feed.key_moved.connect(self._todo_bar.follow_key)
        self._reload_todos()

    def _reload_todos(self) -> None:
        """照数据那边现在手里的重摆一遍。取不到就说一句、条上不写「没有待办」（取不到不等于没有）。"""
        feed = self._todo_feed
        if feed is None:
            self._todo_bar.set_items([], "")
            return
        try:
            # 首页只摆到点了、没做完的（2026-10-12：以后的、做完的在侧栏「待办」页）；没这个口子的数据源照全列
            home_items = getattr(feed, "home_items", None)
            items = list((home_items() if callable(home_items) else feed.items()) or [])
            note = str(feed.note() or "")
        except Exception:  # noqa: BLE001 - 槽里抛出去 = 点了没反应；原因进日志
            _log.exception("首页取待办失败")
            items, note = [], "待办列不出来。"
        self._todo_bar.set_items(items, note)

    def _on_todo_activated(self, item) -> None:
        """点了一条：有去处的去那一页（壳层回的那句写在下面）；没去处、能改的开「改待办」小窗（2026-12-12 起
        **点一下不再等于勾掉它**，见文件头）。"""
        target = getattr(item, "target", None)
        if target:
            try:
                page, params = target
            except (TypeError, ValueError):
                _log.warning("待办的去处认不出：%r", target)
                self._say("这条待办没有能去的页面。")
                return
            # 去那一页；壳层回的那一句是给 AI 的（目标页的 apply_params），不写到首页上（铁律 12）
            self.go(str(page), dict(params or {}))
            return
        if _todo_changeable(item):
            self.edit_todo(item)

    def edit_todo(self, item) -> str:
        """开「改待办」小窗改这一条（手写的改内容与提醒；服务器上 AI 提的只改提醒）。返回那一句结果。"""
        if item is None or not _todo_changeable(item):
            return ""
        dlg = TodoEditDialog(self.dialog_parent(), item)
        if not self._exec_dialogs:
            if self._last_todo_dialog is not None:
                self._last_todo_dialog.deleteLater()
            self._last_todo_dialog = dlg
            return ""
        try:
            if int(dlg.exec()) != 1:
                return ""
            title, remind = dlg.values()
        finally:
            dlg.deleteLater()
        return self.apply_todo_edit(item.key, title, remind)

    def apply_todo_edit(self, key: str, title, remind_at: str) -> str:
        """把改好的内容（`None` = 不改内容）与提醒时间交给数据那边。没改成照实说（不说「改好了」）。"""
        feed = self._todo_feed
        if feed is None or not key:
            return ""
        item = self._todo_bar.item_of(key)
        can_edit = getattr(item, "can_edit", None)
        if item is not None and callable(can_edit) and not can_edit():
            title = None                       # AI 提的不改内容
        try:
            ok = feed.update_manual(key, title=title, remind_at=remind_at)
        except ValueError as exc:
            return self._say(errtext.said(exc))
        except Exception:  # noqa: BLE001 - 槽里抛 = 点了没反应；原因进日志
            _log.exception("首页改待办失败")
            return self._say(NOT_EDITED)
        if ok is False:
            return self._say(NOT_EDITED)
        self._reload_todos()
        return self._say(edited_said(remind_at))

    def show_todo_menu(self, item=None, pos=None) -> None:
        """待办一行的右键（`TodoBar.build_row_menu` 那一份）；自检的菜单闸门从这里真 exec 一遍（没有条目时几项都灰着）。"""
        if isinstance(item, str):
            item = self._todo_bar.item_of(item)
        menu = self._todo_bar.build_row_menu(item)
        if not self._exec_dialogs:
            # 离屏 / 测试：只建不弹（模态菜单在离屏平台上会卡住事件循环），留着给用例看（同「待办」页 show_tree_menu）
            if self._last_todo_menu is not None:
                self._last_todo_menu.deleteLater()
            self._last_todo_menu = menu
            return
        if pos is None:
            rows = [r for r in self._todo_bar.rows() if item is not None and r.item.key == item.key]
            target = rows[0] if rows else self._todo_bar
            pos = target.mapToGlobal(target.rect().center())
        try:
            menu.exec(pos)
        finally:
            menu.deleteLater()

    def _on_todo_done_changed(self, key: str, done: bool) -> None:
        self._set_todo_done(key, done)

    def _set_todo_done(self, key: str, done: bool) -> None:
        """把勾交给数据那边。按**条目的种类**挑方法，不解析 key 的前缀（前缀是那边的约定，这边不另抄一份）。"""
        feed = self._todo_feed
        if feed is None:
            return
        # 加了还没回来的那一条：菜单开着时它换了真键，菜单里攥着的是老键——先转成眼前的键再查种类
        moved = getattr(feed, "current_key", None)
        if callable(moved):
            key = moved(key)
        kind = getattr(self._todo_bar.item_of(key), "kind", "")
        try:
            if kind == KIND_MEETING:
                ok = feed.set_meeting_done(key, bool(done))
            else:
                # 手写的、清单里一时查不到种类的：交给 set_manual_done（它自己转键，服务器上的那一条转给 set_meeting_done）
                ok = feed.set_manual_done(key, bool(done))
        except Exception:  # noqa: BLE001
            _log.exception("首页记待办的勾失败")
            ok = False
        if ok is False:
            self._say(NOT_TICKED)
            self._reload_todos()          # 勾选框放回真实状态，别让人以为记上了
            return
        self._reload_todos()

    def _on_todo_added(self, title: str) -> None:
        feed = self._todo_feed
        if feed is None:
            self._say("待办还没接上数据，这一条没记下。")
            return
        try:
            feed.add_manual(title)
        except Exception:  # noqa: BLE001
            _log.exception("首页记待办失败")
            self._say("这条待办没记下。")
            return
        self._reload_todos()

    def _on_todo_removed(self, key: str) -> None:
        feed = self._todo_feed
        if feed is None:
            return
        try:
            feed.remove_manual(key)
        except Exception:  # noqa: BLE001
            _log.exception("首页删待办失败")
            self._say("这条待办没删掉。")
            return
        self._reload_todos()

    def _remember_todos_collapsed(self, collapsed: bool) -> None:
        """记进 ui.yaml 的 home.todos 段（同资源页 `_remember_cards`）。写不进去只记日志，不拦这一次。"""
        try:
            from bll.config import update_ui_config

            current = home_setting("todos")
            todos = dict(current) if isinstance(current, dict) else {}
            todos["collapsed"] = bool(collapsed)
            update_ui_config(home={"todos": todos})
        except Exception:  # noqa: BLE001
            _log.exception("首页记不住待办收起没有")

    # ---- 「大图标 / 详细信息」（首页自己的一格，见文件头） ----

    def _apply_view(self, mode: str) -> None:
        mode = mode if mode in ("cards", "rows") else "cards"
        self._list_stack.setCurrentIndex(1 if mode == "rows" else 0)
        for m, btn in self._view_btn_pairs:
            btn.setChecked(m == mode)

    def _on_view_clicked(self, mode: str) -> None:
        """首页上切：只切首页、只记 `home.folder_view`（资源页不跟着变，2026-09-28）。
        写不进 ui.yaml 只记日志，这一次照样切。"""
        mode = mode if mode in ("cards", "rows") else "cards"
        self._apply_view(mode)
        self._remember_view(mode)
        if self._feed is not None:
            self._sync_from_feed()           # 「详细信息」空着时那句「列不出」要跟着写到下面

    @staticmethod
    def _remember_view(mode: str) -> None:
        """记进 ui.yaml 的 home 段（一层浅合并，home.todos 那些不动）。"""
        try:
            from bll.config import update_ui_config

            update_ui_config(home={"folder_view": mode})
        except Exception:  # noqa: BLE001 - 记不住下次照缺省摆（卡片），不拦这一次
            _log.exception("首页记不住视图")

    def _fill_rows(self) -> None:
        """按那份卡片模型逐行摆「详细信息」（组头跳过；格子 = 卡片复制出来的那八格）。"""
        model = self._grid.card_model()
        items = []
        if model is not None:
            for n in range(model.rowCount()):
                item = model.item(n)
                if getattr(item, "kind", "") == "folder":
                    items.append(item)
        table = self._rows
        columns: tuple = ()
        if self._feed is not None:
            try:
                columns = tuple(self._feed.row_columns())
            except Exception:  # noqa: BLE001
                _log.exception("首页取表头失败")
        # 选中按「哪几单」记、摆完按 key 找回来（同资源页 `_fill_orders`）：卡片换了一批，行挪了位，
        # 按行号留着的选中就落到人没点过的单上
        kept = {self._row_items[i.row()].key for i in table.selectionModel().selectedRows()
                if 0 <= i.row() < len(self._row_items)}
        table.blockSignals(True)
        try:
            table.clearContents()
            table.setColumnCount(len(columns))
            table.setHorizontalHeaderLabels(list(columns))
            table.setRowCount(len(items))
            for r, item in enumerate(items):
                values = tuple(getattr(item, "copy_values", ()) or ())
                for c in range(len(columns)):
                    cell = QTableWidgetItem(str(values[c]) if c < len(values) else "")
                    if getattr(item, "tooltip", ""):
                        item_data_tip(cell, item.tooltip)
                    table.setItem(r, c, cell)
            table.fit_columns()
            self._reselect_rows(table, items, kept)
        finally:
            table.blockSignals(False)
        self._row_items = items

    @staticmethod
    def _reselect_rows(table, items: list, keys) -> None:
        sm = table.selectionModel()
        sm.clearSelection()
        last_col = max(0, table.columnCount() - 1)
        selection = QItemSelection()
        found = False
        for r, item in enumerate(items):
            if item.key in keys:
                selection.select(table.model().index(r, 0), table.model().index(r, last_col))
                found = True
        if found:
            sm.select(selection, QItemSelectionModel.SelectionFlag.Select)

    def _on_row_open(self, r: int) -> None:
        item = self._row_items[r] if 0 <= r < len(self._row_items) else None
        if item is not None:
            self._on_card_open(item)

    def _on_card_open(self, item) -> None:
        """双击 / 回车：进这一单的文件夹——在资源页里进（文件夹视图只有资源页有）。"""
        if getattr(item, "kind", "") != "folder":
            return
        self.go("orders", {"order_id": item.key, "focus": "folder"})

    def _list_sentence(self) -> str:
        """回话里带一句订单文件夹的数（AI 打开首页时回灌给模型）。没列过、列不出就照实说。"""
        if self._feed is None or not self._listed:
            return ""
        st = self._feed_state()
        why = str(st.get("db_why") or "").strip()
        if why:
            return "；" + GATE_TEXT.format(why=why)
        if st.get("listing") and not st.get("listed", True):
            return ""                      # 头一回还在后台列（W13）：手上的 0 不是数过的 0
        count = _as_count(st.get("count"))
        return f"，订单文件夹 {count} 个" if count is not None else ""

    # ---- 卡片 handler 要用的几样（见 home_actions） ----

    def go(self, page_key: str, params: dict | None = None) -> str:  # type: ignore[override]
        """跳页并拿回一句中文结果（那是目标页回给 AI 的话，首页不把它写到自己的结果行上）；
        壳层没注入时退回发信号（离屏单页测试）。"""
        self._navigated = True
        handler = self.navigate_handler
        if callable(handler):
            return str(handler(page_key, params) or "")
        self.navigate.emit(page_key, params)
        return ""

    def pick_folder(self, what: str) -> tuple[str, int | None]:
        """挑云文件夹（= 一单），返回 (怎么挑的, 那一单的主键)：
        `("picked", id)` 挑了一单；`("skip", None)` 点了「不选文件夹」；`("cancel", None)` 取消或挑不了
        （原因见 `last_pick_note`）。2026-10-07 首页「导出合同」「图纸信息提取」两张卡共用。

        返回 id 不返回号（2026-09-24 对抗式复核 #2 / #7）：订单号可能是空的、可能刚换过，
        按号交接会认错单；挑中一张没有订单号的单也不许说成「没有选订单」。
        资源页里正开着的那一单（壳层给的当前单）先高亮着。离屏 / 测试不弹窗：有当前单就当挑了它，没有就当不选。
        """
        from bll.widgets import format_text as _ft

        self._pick_note = ""
        ctx = self.order_context() or {}
        try:
            current = int(ctx["order_id"]) if ctx.get("order_id") is not None else None
        except (TypeError, ValueError):
            current = None
        try:
            from bll.store import db, order_ops

            conn = db.connect()
            try:
                orders = order_ops.orders_for_selector(conn, [])
            finally:
                conn.close()
        except OSError as exc:
            # 列不出来不等于没有单（铁律）：说真原因
            self._pick_note = _ft.folder_list_failed(what, errtext.said(exc))
            return "cancel", None
        if not self._exec_dialogs:
            return ("picked", current) if current is not None else ("skip", None)
        from ui.widgets.order_picker_dialog import OrderPickerDialog

        dlg = OrderPickerDialog(orders, self, title=_ft.folder_pick_title(what), confirm_text=_ft.FOLDER_CONFIRM,
                                skip_text=_ft.FOLDER_SKIP, current_id=current)
        if not dlg.exec():
            self._pick_note = _ft.folder_cancelled(what)
            return "cancel", None
        if dlg.skipped():
            return "skip", None
        chosen = dlg.chosen() or {}
        try:
            return "picked", int(chosen["id"])
        except (KeyError, TypeError, ValueError):
            # 挑中了却没带出主键：说真原因，不说「没有选」（那是假话）
            self._pick_note = f"挑中的这一单没有带出编号，{what}没有做。"
            return "cancel", None

    def last_pick_note(self) -> str:
        return self._pick_note

    # ---- 会话框 ----

    def _on_submitted(self, text: str, paths: list) -> None:
        submit = self.ai_submitter
        if not callable(submit):
            if text:
                self.ask_ai.emit(text)           # 单页跑时退回「只填不发」
            return
        said = str(submit(text, list(paths)) or "")
        if said:
            self._say(said)                      # 没发出去：话留在框里，原因写下面
            return
        self._prompt.clear()
        self._say("")

    def _on_expand(self, text: str, paths: list) -> None:
        """「展开」：去明言AI 页接着写。**只有交接成了才清框**（2026-09-24 对抗式复核 #3 / #15）。

        原先不管壳层那边填没填进去都清：对话框里还有人没发的半句、或者明言AI 正在回答时，
        壳层那边一个字没填，这边却把话和附件全清了——话就这么没了，而且一句都没说。
        现在与 `_on_submitted` 同一个口径：交接函数返回空串（或老写法的 None）= 交出去了，
        框才清；返回一句话 = 没交出去，话和附件都留着，原因写在下面。
        """
        expand = self.ai_expander
        if callable(expand):
            said = str(expand(text, list(paths)) or "")
            if said:
                self._say(said)
                return
            self._prompt.clear()
            self._say("")
        elif text:
            self.ask_ai.emit(text)

    def _files_refused_said(self) -> str:
        """这个岗位往会话框里放不了文件（2026-11-02，`chat.files`；提问框整个不摆时跟着 `chat`）：那一句原因；能放回空串。"""
        from bll.auth import features

        if not features.allowed("chat"):
            return features.hidden_said("chat") + "。"
        if not self._prompt.files_allowed():
            return features.hidden_said("chat.files") + "。"
        return ""

    def on_files_dropped(self, paths: list[str]) -> None:
        """拖到首页上的文件：挂进会话框交给明言AI（**不导入**——导入去资源页）。"""
        why = self._files_refused_said()
        if why:
            self._say(why)
            return
        self._prompt.add_paths(paths)
        self._say(f"已附上 {len(paths)} 份文件。")

    def paste_files(self, rows: list[dict], paths: list[str]) -> str:
        """Ctrl+V 收文件（2026-10-13，口径在 `ui/widgets/paste_files`）：挂进会话框当附件。
        资源页复制的库里的文件只挂名字，发出去时按编号交给明言AI（不再登记一遍）。"""
        why = self._files_refused_said()
        if why and (rows or paths):
            self._say(why)
            return why
        added = self._prompt.add_library(rows) if rows else 0
        if paths:
            self._prompt.add_paths(paths)
            added += len(paths)
        said = f"已附上 {added} 份文件。" if added else ""
        if said:
            self._say(said)
        return said

    # ---- 收入文件夹（2026-11-04，见文件头） ----

    @staticmethod
    def _can_new_folder() -> bool:
        """「新建文件夹」那一项摆不摆：岗位用得了「新建订单」、又不是只看标过「信息收集完全」的账号
        （他建出来的单自己看不见，`order_ops.create_order` 那道闸照旧在）。判据同整理页那两颗（`to_folder.can_new_folder`）。"""
        from bll.formats.to_folder import can_new_folder

        return can_new_folder()

    def build_into_folder_menu(self) -> QMenu:
        """「收入文件夹」那两项：追加进已有 / 新建文件夹。框空着也照建（点了只说框里没有文件）。"""
        menu = QMenu(self)
        menu.addAction(_ft.INTO_EXISTING).triggered.connect(lambda _=False: self._into_folder("existing"))
        if self._can_new_folder():
            menu.addAction(_ft.TO_FOLDER_NEW).triggered.connect(lambda _=False: self._into_folder("new"))
        return menu

    def show_into_folder_menu(self, pos=None) -> QMenu:
        """在 `pos`（全局坐标；不给就在会话框左下角）弹那两项。离屏用例只建不弹。"""
        menu = self.build_into_folder_menu()
        if self._exec_dialogs:
            if pos is None:
                pos = self._prompt.mapToGlobal(self._prompt.rect().bottomLeft())
            menu.exec(pos)
            menu.deleteLater()
        return menu

    def _set_packing(self, on: bool) -> None:
        self._packing = bool(on)
        self._prompt.set_into_folder_busy(self._packing)

    def _prompt_files(self) -> list:
        """会话框此刻挂着的附件 → `to_folder.BoxFile`：本机文件给路径，库里的文件给编号（不拿路径导入）。"""
        from pathlib import Path

        from bll.formats.to_folder import BoxFile

        out = []
        for a in self._prompt.attachments():
            if isinstance(a, dict):
                try:
                    fid = int(a.get("id"))
                except (TypeError, ValueError):
                    continue
                out.append(BoxFile(path="", name=str(a.get("name") or ""), file_id=fid))
            elif a:
                out.append(BoxFile(path=str(a), name=Path(str(a)).name))
        return out

    def _into_folder(self, how: str) -> str:
        """点了菜单里那一项（`existing` 追加进已有 / `new` 新建文件夹）：先在后台列订单文件夹或客户名册，
        回来弹挑一单 / 新建那一扇，定了再在后台放。返回中文一句话（也写进 `_note`）。"""
        if self._packing:
            said = _ft.TO_FOLDER_BUSY
            self._say(said)
            return said
        if not self._prompt_files():
            said = _ft.TO_FOLDER_NOTHING
            self._say(said)
            return said
        from activity import upload_tasks

        def job(conn, _report):
            from bll.store import customer_overview, order_ops

            orders = order_ops.orders_for_selector(conn, []) if how == "existing" else []
            customers = list(customer_overview.customer_choices(conn)) if how == "new" else []
            return {"orders": orders, "customers": customers}, "", True

        outcome: list = []

        def on_done(payload, said, ok):
            try:
                self._set_packing(False)         # 列回来了：弹窗是模态的，不会再点出第二扇
            except RuntimeError:
                return                           # 页面已经没了（关主窗口时）
            if not ok or not isinstance(payload, dict):
                # 列不出来不等于没有单：说真原因（`said` 是任务交回的中文原因）
                text = _ft.to_folder_list_failed(str(said or "").strip() or _ft.TO_FOLDER_CANCELLED)
                self._say(text)
                outcome.append(text)
                return
            outcome.append(self._on_folders_listed(how, payload))

        # 从点下去到列回来这一会儿键就灰着：连点两下不会列两趟、弹两扇
        self._set_packing(True)
        upload_tasks.run_task(self, job, label="正在列订单文件夹", on_done=on_done,
                              transfer=False, ask_on_quit=False)
        if outcome:                              # 当场跑完了（SYNC）
            return outcome[0]
        return ""

    def _on_folders_listed(self, how: str, payload: dict) -> str:
        """订单文件夹（或客户名册）列回来了：挑一单 / 填新建那几格，定了放进去；取消什么都不做。"""
        if how == "existing":
            oid = self._ask_folder(list(payload.get("orders") or ()))
            if oid is not None:
                return self._pack_prompt(order_id=oid)
        elif how == "new":
            fields = self._ask_new_folder(list(payload.get("customers") or ()))
            if fields is not None:
                return self._pack_prompt(new_order=fields)
        said = _ft.TO_FOLDER_CANCELLED
        self._say(said)
        return said

    def _ask_folder(self, orders: list) -> int | None:
        """挑一单（不摆「新建」那第三颗键：新建在菜单里是另一项）。取消 / 离屏用例回 None。"""
        if not self._exec_dialogs:
            return None
        from ui.widgets.order_picker_dialog import OrderPickerDialog

        dlg = OrderPickerDialog(orders, self.dialog_parent(), title=_ft.TO_FOLDER_TITLE,
                                confirm_text=_ft.TO_FOLDER_CONFIRM)
        try:
            if not dlg.exec():
                return None
            chosen = dlg.chosen() or {}
            try:
                return int(chosen["id"])
            except (KeyError, TypeError, ValueError):
                return None
        finally:
            dlg.deleteLater()

    def _ask_new_folder(self, customers: list) -> dict | None:
        """新建一单的那几格（同资源页「新建订单」、整理页「放进云文件夹」那一扇）。取消 / 离屏用例回 None。"""
        if not self._exec_dialogs:
            return None
        from ui.widgets.new_order_dialog import NewOrderDialog

        dlg = NewOrderDialog(self.dialog_parent(), title=_ft.NEW_FOLDER_TITLE, confirm_text=_ft.NEW_FOLDER_CREATE,
                             customers=customers)
        try:
            return dlg.values() if dlg.exec() else None
        finally:
            dlg.deleteLater()

    def _pack_prompt(self, *, order_id: int | None = None, new_order: dict | None = None) -> str:
        """在后台把会话框此刻挂着的附件放进那一单（`to_folder.put_into_folder`）。附件照留在框里。"""
        files = self._prompt_files()
        if not files:                            # 挑的这一会儿附件被拿掉了
            said = _ft.TO_FOLDER_NOTHING
            self._say(said)
            return said
        from activity import upload_tasks

        def job(conn, report):
            from bll.formats import to_folder

            fn = to_folder.put_into_folder        # 调用那一刻才取，用例 monkeypatch 得进来
            got = fn(conn, files, order_id=order_id, new_order=new_order, progress=report)
            return got, got.said, bool(got.ok)

        outcome: list = []

        def on_done(_got, said, ok):
            try:
                self._set_packing(False)
                self._say(said)
            except RuntimeError:
                return                           # 页面已经没了（关主窗口时）
            outcome.append(said)
            if ok:
                self.notify_stage_changed()     # 库里多了文件（也可能多了一单）：资源页、首页、角标重算

        self._set_packing(True)
        upload_tasks.run_task(self, job, label=_ft.TO_FOLDER_VERB, on_done=on_done)
        if outcome:                              # 当场跑完了（SYNC）
            return outcome[0]
        started = _ft.to_folder_started(len(files))
        self._say(started)
        return started

    def apply_params(self, params: dict) -> str:
        opened = f"已打开首页{self._list_sentence()}。"
        text = str((params or {}).get("prefill") or "").strip()
        if text:
            from bll.auth import features

            if not features.allowed("chat"):           # 提问框根本不摆（2026-11-02）：话没处填
                return opened + features.hidden_said("chat") + "，话没有填。"
            self._prompt.set_text(text)
            self._prompt.focus_input()
            return opened + "话已经填在输入框里。"
        return opened


def _todo_changeable(item) -> bool:
    """这一条能不能开「改待办」：能改内容的、或能设提醒的（`TodoItem.can_edit` / `can_remind`）。"""
    for name in ("can_edit", "can_remind"):
        fn = getattr(item, name, None)
        if callable(fn) and fn():
            return True
    return False


def _todos_collapsed() -> bool:
    """ui.yaml `home.todos.collapsed`：只有真写着 true 才算收起（写坏了、缺了都按展开摆）。"""
    todos = home_setting("todos")
    return isinstance(todos, dict) and todos.get("collapsed") is True


def _as_count(value) -> int | None:
    """订单文件夹的个数；认不成非负整数（None、布尔、乱写的串）一律当「不知道」，不当 0。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number >= 0 else None

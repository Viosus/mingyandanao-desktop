"""首页（2026-09-24 明言大脑电脑版改版，照抄得到大脑电脑版的主页）。

得到1 的主页自上而下：一个大会话框、「你还可以」一排五张卡、「笔记列表」。用户要的是：
- 会话框问的是**「有什么可以帮到你的吗？」**（`ui/widgets/prompt_box.py`）——发出去交给明言AI，
  右半边的 AI 栏展开（得到2 那样）；带附件时只放进对话、不替人按发送（附件那张卡上有
  「让 AI 读 / 解析入库」两条路，要人自己选）；
- 「你还可以」是**导出合同、图纸信息提取、添加客户信息、添加知识库**，留一个口子到五张
  （`activity/home_actions.py`）；
- 下面不是笔记列表，是**原接单页的数据库**——以卡片的样子列项目文件夹（资源页那一份，
  2026-09-24 改版第六步落地，见下面「订单文件夹」那几条）。

几条口径：
- 本页**不查库**：会话框交给对话，卡片交给目标页，数据库那一块跟资源页共用同一份（当前单只有
  资源页一个主人）。所以首页建起来零副作用，自检与离屏测试随便建。
- 说话只在一处：卡片下面那一行 `_note`（结果、拒绝原因都写这儿，不弹窗）。

「订单文件夹」那一块（2026-09-24 改版第六步，照得到1 的「笔记列表 3 刷新 …… 筛选 排序」那一行）：
- **数据不是首页的**：壳层把资源页的 `FolderFeed`（`activity/orders_feed.py`）交过来
  （`bind_folder_feed`），网格直接用它的**模型与选中**——首页与资源页列的是同一份（同一个筛选、
  同一个排序）、点中的是同一张。当前单只有资源页一个主人：首页点一张卡片只是请它 `pick_now`。
  各拿一份的话，两页迟早一边说当前单是 A、一边说是 B。
- **建窗口不碰库**：绑定时只接线、不列；列是进首页那一刻（`on_enter` → `refresh` → `feed.refresh()`，
  2026-09-25 起进门那一下该重列才重列：过期 / 库里的东西变了才列，「刷新」键一定列），
  资源页 refresh 里有「补 LS 号」这条写库（`tests/test_shell_layout_offscreen.py` 钉着）。
- **上面那截不动、只有网格滚**：得到是整页一起滚，这里不照抄——网格外面再套一层滚动区，
  网格就被撑成全部卡片那么高，「只画看得见的那几张」（上千单也不卡）整个失效。
- **列不出不等于没有**：打不开库时网格正中写「列不出订单：打不开数据库——原因」，角标不写数；
  还没列过（刚建好、没进过首页）什么都不写；真列出来一个都没有时写一句中性的指路。
- 拖到网格上的文件照样挂进会话框（网格自己不收拖放，交给页面）；导入去资源页。
- **「大图标 / 详细信息」两页同一个切换**（计划 P6：「首页和资源页都有这个切换」）：首页上切，
  资源页跟着切，记在 ui.yaml `cards.view`（`FolderFeed.set_view`）。首页的「详细信息」是一张
  自己的表，但**内容是那份卡片模型逐行摆出来的**（每行的格子就是卡片复制出来的那八格，
  表头就是资源页那张表的表头）、右键是同一份订单菜单、点一行同样是请资源页 `pick_now`——
  判据仍只在资源页一处，首页不另查、不另算。

「待办事项」那一条（2026-09-27 第二轮 S5 #5，`ui/widgets/todo_bar.py`）：摆在那行提示与「订单文件夹」
之间。**数据不是首页的**：壳层把 `activity/todo_feed.py` 的那份交过来（`bind_todo_feed`），这里只接线、
按它手里的摆、把人做的事（点一条、勾一条、记一条、删一条）交回给它。单独建时零 IO，条上只写「没有待办」。
- 点一条：带 `target` 的去那一页（`navigate_handler`，壳层回的那句中文写在 `_note`）；没有去处、能勾的
  就当勾了一下；「卡住」那种没有「做完」一说，点了什么都不做（`TodoItem.can_toggle`）。
- 勾 / 记 / 删都交给数据那边（`set_manual_done` / `set_meeting_done` / `add_manual` / `remove_manual`），
  完了照它现在手里的重摆一遍——它自己也会发 `changed`，多摆一次只是几行内存里的东西。
- 会后待办进首页那一刻拉一次（`refresh` → `feed.refresh_meetings()`，拉不拉由它按过期判，
  同订单文件夹「进门那一下该重列才重列」）；拉的时候表头转圈（`busy_changed`）。
- 收起 / 展开记在 ui.yaml `home.todos.collapsed`（`HOME_DEFAULT["todos"]`，模板同值）。
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QModelIndex, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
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
from activity.home_actions import home_int, home_setting, registry
from bll.todos.model import KIND_MANUAL, KIND_MEETING
from bll.widgets.theme import T
from ui.styles.loader import wire_button_cursors
from ui.widgets.card_grid import CardGridView
from ui.widgets.drag_feedback import PageDragFeedback
from ui.widgets.line_icons import IconButton
from ui.widgets.prompt_box import PromptBox
from ui.widgets.quick_action_card import QuickActionCard, QuickActionRow
from ui.widgets.table_menu import install_card_menu, install_row_menu
from ui.widgets.todo_bar import TodoBar

_log = logging.getLogger(__name__)

#: 首页单独建（壳层没交资源页那份数据过来）时网格正中那句话
UNBOUND_TEXT = "订单文件夹在「资源」页里列着；首页这一块还没接上那边的数据，先去资源页看。"
#: 真列出来一个都没有（不是列不出）时那句中性的指路
EMPTY_TEXT = "订单文件夹会列在这里：到「资源」页导入资料或新建一单。"
#: 打不开库时网格正中那句话（列不出不等于没有）
GATE_TEXT = "列不出订单：打不开数据库——{why}"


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
        self.setToolTip(self._full)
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


class _RowsTable(QTableWidget):
    """首页「详细信息」那张表：回车 = 进那一单的文件夹（同卡片上回车、资源页那张表双击）。"""

    open_row = Signal(int)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentRow() >= 0:
            self.open_row.emit(self.currentRow())
            event.accept()
            return
        super().keyPressEvent(event)


class HomeActivity(PageDragFeedback, PageActivity):
    page_key = "home"
    theme_key = "order"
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
        #: 资源页交过来的订单文件夹（`FolderFeed`）；单独建时为 None
        self._feed = None
        #: 至少列过一次了没有（没列过就什么都不说——没查过的事不下结论）
        self._listed = False
        #: 上一次因为打不开库写在 `_note` 里的那句（库好了要收回，别的话不动）
        self._said_gate = ""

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
        self._prompt.submitted.connect(self._on_submitted)
        self._prompt.expand_requested.connect(self._on_expand)
        col.addWidget(self._prompt)

        more = QLabel("你还可以")
        more.setObjectName("homeSectionTitle")
        col.addWidget(more)
        self._qa_row = QuickActionRow()
        col.addWidget(self._qa_row)
        self._note = QLabel("")
        self._note.setObjectName("homeNote")
        self._note.setWordWrap(True)
        self._note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._note.hide()
        col.addWidget(self._note)

        # 「待办事项」那一条（2026-09-27 S5 #5，见文件头）：数据是壳层交来的 `TodoFeed`（`bind_todo_feed`），
        # 单独建时零 IO、只写「没有待办」；收起 / 展开按 ui.yaml 摆，人点了才记
        self._todo_feed = None
        self._todo_bar = TodoBar()
        self._todo_bar.set_collapsed(_todos_collapsed())
        self._todo_bar.toggled.connect(self._remember_todos_collapsed)
        self._todo_bar.activated.connect(self._on_todo_activated)
        self._todo_bar.done_changed.connect(self._on_todo_done_changed)
        self._todo_bar.added.connect(self._on_todo_added)
        self._todo_bar.removed.connect(self._on_todo_removed)
        col.addWidget(self._todo_bar)

        # 数据库那一块：订单文件夹（资源页那一份，见文件头）。表头照得到1「笔记列表 3 刷新 …… 筛选 排序」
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
        self._refresh_btn = IconButton("refresh", "刷新订单文件夹")
        self._refresh_btn.clicked.connect(self._on_refresh_clicked)
        head.addWidget(self._refresh_btn)
        self._current_note = _NoteLabel("homeCurrentNote")
        self._current_note.hide()
        head.addWidget(self._current_note)
        self._filter_note = _NoteLabel("homeFilterNote")
        self._filter_note.hide()
        head.addWidget(self._filter_note)
        # 「清除」2026-09-26 起是一枚叉的图标键（objectName 照旧叫 homeClearFilter），读屏名仍是「清除」
        self._clear_btn = IconButton("close", "清除：清掉资源页上的筛选条件，列出全部订单文件夹", label="清除")
        self._clear_btn.setObjectName("homeClearFilter")
        self._clear_btn.clicked.connect(self._on_clear_filters)
        self._clear_btn.hide()
        head.addWidget(self._clear_btn)
        head.addStretch()
        self._filter_btn = IconButton("filter", "筛选：去资源页设条件")
        self._filter_btn.clicked.connect(self._on_filter_clicked)
        head.addWidget(self._filter_btn)
        self._sort_btn = IconButton("sort", "排序")
        self._sort_btn.clicked.connect(self._show_sort_menu)
        head.addWidget(self._sort_btn)
        # 「大图标 / 详细信息」：与资源页那一对同样的图标与叫法，两页同一个切换（见文件头）
        self._view_btn_pairs: list[tuple] = []
        for mode, icon, tip in (("cards", "grid", "大图标"), ("rows", "list", "详细信息")):
            btn = IconButton(icon, tip)
            btn.setCheckable(True)
            btn.setChecked(mode == "cards")
            btn.clicked.connect(lambda _=False, m=mode: self._on_view_clicked(m))
            self._view_btn_pairs.append((mode, btn))
            head.addWidget(btn)
        col.addLayout(head)

        self._list_stack = QStackedWidget()
        self._grid = self._new_grid()
        self._list_stack.addWidget(self._grid)
        #: 「详细信息」那张表每一行对应的卡片（行号 → CardItem）
        self._row_items: list = []
        #: 方向键在表里停下 120ms 才换当前单（同资源页卡片网格的 `_pick_timer`）
        self._row_pick_timer = QTimer(self)
        self._row_pick_timer.setSingleShot(True)
        self._row_pick_timer.setInterval(120)
        self._row_pick_timer.timeout.connect(self._pick_current_row)
        self._rows = self._new_rows_table()
        self._list_stack.addWidget(self._rows)
        col.addWidget(self._list_stack, stretch=1)
        self.setAcceptDrops(True)
        wire_button_cursors(self)
        self.rebuild_actions()

    # ---- 「你还可以」 ----

    def rebuild_actions(self) -> None:
        """按配置与已注册的页面重摆卡片（壳层把页面都建好之后调一次）。"""
        cards = []
        for action in registry(self.available_pages):
            card = QuickActionCard(action.key, action.title, action.subtitle, action.icon,
                                   tooltip=action.tooltip)
            card.clicked.connect(lambda _=False, k=action.key: self.run_quick_action(k))
            cards.append(card)
        self._qa_row.set_cards(cards)
        self._qa_row.setVisible(bool(cards))

    def quick_action_keys(self) -> list[str]:
        return [c.key for c in self._qa_row.cards]

    def run_quick_action(self, key: str) -> str:
        for action in registry(self.available_pages):
            if action.key == key:
                said = str(action.run(self) or "")
                self._say(said)
                return said
        said = f"「你还可以」里没有这一项（{key}）。"
        self._say(said)
        return said

    def _say(self, text: str) -> None:
        self._note.setText(text)
        self._note.setVisible(bool(text))

    # ---- 订单文件夹（资源页那一份，见文件头） ----

    def _new_grid(self, *, menu: bool = True) -> CardGridView:
        """建一张文件夹网格。`menu=True`（还没接资源页的数据）时装一份空菜单：页面上**每一张**
        网格都要有右键菜单（`tests/test_table_menu.py::test_every_card_grid_has_a_row_menu`），
        接上之后换成资源页那一份（`feed.install_menu`）。"""
        grid = CardGridView(kind="folder")
        # 首页的文件夹卡比资源页大一号：一行最多 `home.folder_max_columns`（缺省 4）张，不照
        # 两页共用的 `cards.max_columns`（6）摆。覆盖存在网格上，它重读配置时会合并进去
        grid.set_overrides(max_columns=home_int("folder_max_columns"))
        # 网格不当拖放目标：拖到它上面的文件一律由页面接（挂进会话框，首页的拖放不导入），
        # 也就不会出现资源页那种「放进这一单」的虚线框——那是在说一件首页不做的事
        grid.setAcceptDrops(False)
        grid.viewport().setAcceptDrops(False)
        # 窗口再矮也留得下一排卡片（上面那截不动，挤的是网格）
        grid.setMinimumHeight(grid.card_height() + T.px(grid.config()["gap"]))
        grid.set_empty_text(UNBOUND_TEXT)
        grid.card_clicked.connect(self._on_card_clicked)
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
        table.setAcceptDrops(False)
        table.viewport().setAcceptDrops(False)
        table.setMinimumHeight(self._grid.minimumHeight())
        table.cellClicked.connect(self._on_row_clicked)
        table.currentCellChanged.connect(self._on_current_row_changed)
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

    def folder_grid(self) -> CardGridView:
        return self._grid

    def rows_table(self) -> QTableWidget:
        return self._rows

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
        grid.setModel(feed.model)
        interim = grid.selectionModel()
        # 选中也用资源页那一份：首页点中的就是资源页点中的（当前单只有一个主人）
        grid.setSelectionModel(feed.selection)
        for obj in (own_sel, interim, own_model):
            if obj is not None and obj is not feed.model and obj is not feed.selection \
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
        # 卡片换了一批（资源页重列、换排序）表跟着重摆；只是换了当前单则只挪选中（`_sync_from_feed`）
        feed.model.modelReset.connect(self._fill_rows)
        wire_button_cursors(self)
        self._fill_rows()
        self._sync_from_feed()

    def refresh(self, force: bool = False) -> None:
        """进首页（`on_enter`）与点「刷新」时列一遍：交给资源页那一份去列（查库、补号都在那边）。

        进门那一下**该重列才重列**（`feed.refresh()` 缺省：从没列过、库里的东西变了、或过期了；
        2026-09-25 切页卡顿那一轮）；点「刷新」是人明说了要列，`force=True` 一定列。

        会后待办也在这一下拉（`refresh_meetings()`，拉不拉由它按过期判）；那颗「刷新」键管的是
        订单文件夹，不替它强拉。
        """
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
            said = "列不出订单：刷新时出了错，详情记在日志里。"
            self._grid.set_empty_text(said)
            self._say(said)
            return
        self._listed = True
        self._sync_from_feed()
        # 这一次是首页发起的列：列的时候补了号、筛选挡住了什么，资源页攒下的那句话由首页说出来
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

    def _sync_from_feed(self) -> None:
        """角标、「当前单」、筛选那一句、排序的提示与网格正中那句话，全照 `feed.state()` 摆。"""
        if self._feed is None:
            return
        st = self._feed_state()
        why = str(st.get("db_why") or "").strip()
        count = _as_count(st.get("count"))
        # 角标只在真数过的时候写数：列不出时写个 0 就是在说「没有」
        show_count = self._listed and not why and count is not None
        self._count_badge.setText(str(count) if show_count else "")
        self._count_badge.setVisible(show_count)
        current = str(st.get("current_label") or "").strip()
        self._current_note.set_full_text(f"当前单：{current}" if current else "")
        self._current_note.setVisible(bool(current))
        flt = str(st.get("filter_note") or "").strip()
        self._filter_note.set_full_text(flt)
        self._filter_note.setVisible(bool(flt))
        self._clear_btn.setVisible(bool(flt))
        label = self._sort_label()
        self._sort_btn.setToolTip(f"排序：{label}" if label else "排序")
        self._apply_view(self._feed_view())
        self._sync_rows_selection()
        self._scroll_to_current()

        if why:
            text = GATE_TEXT.format(why=why)
        elif not self._listed:
            text = ""                      # 还没列过：没查过的事不下结论
        elif flt:
            text = f"按现在的筛选列出来 0 个订单文件夹（{flt}）。点上面的「清除」图标看全部。"
        else:
            text = EMPTY_TEXT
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

    def _sort_label(self) -> str:
        feed = self._feed
        if feed is None:
            return ""
        try:
            current = feed.current_sort()
            for key, label in feed.sort_choices() or ():
                if key == current:
                    return str(label)
        except Exception:  # noqa: BLE001
            _log.exception("首页取排序方式失败")
        return ""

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
            self._say("清除筛选时出了错，详情记在日志里；到资源页的筛选栏里清。")
            return
        self._sync_from_feed()
        # 清筛选会让资源页整页重列，重列时可能自动补了临时号：补号要如实报（2026-09-11），
        # 那句话由发起的这一页说出来（同 refresh）——不取走的话下一次列就被冲掉了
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
            why = "订单文件夹还没接上资源页，排不了序" if feed is None \
                else "列不出排序方式，到资源页排"
            menu.addAction(why).setEnabled(False)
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
            self._say("换排序时出了错，详情记在日志里。")
            return
        self._sync_from_feed()

    def _on_card_clicked(self, item) -> None:
        """单击一张卡片 = 选中它、并请资源页把它设成当前单（不收窄、不跳页，2026-09-11 第 5 条）。"""
        if getattr(item, "kind", "") != "folder":
            return
        self._pick(item.key)

    def _pick(self, key) -> None:
        """请资源页把这一单设成当前单。平常那句「已选中…」不必说（卡片 / 那一行已经亮了）；
        说的是别的（「这一单不在现在列出来的订单里」这类没选成的原因）就写在下面——
        原先那句只进了资源页自己的提示条，人在首页上什么都看不见（P6 复核）。"""
        feed = self._feed
        if feed is None:
            return
        try:
            said = str(feed.pick_now(key) or "").strip()
        except Exception:  # noqa: BLE001
            _log.exception("首页设当前单失败")
            self._say("没能把这一单设成当前单，详情记在日志里；到资源页点中它再试。")
            return
        if said and not said.startswith(("已选中", "已取消选中")):
            self._say(said)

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
            for sig, slot in ((old.changed, self._reload_todos),
                              (old.busy_changed, self._todo_bar.set_busy)):
                try:
                    sig.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        self._todo_feed = feed
        feed.changed.connect(self._reload_todos)
        feed.busy_changed.connect(self._todo_bar.set_busy)
        self._reload_todos()

    def _reload_todos(self) -> None:
        """照数据那边现在手里的重摆一遍。取不到就说一句、条上不写「没有待办」（取不到不等于没有）。"""
        feed = self._todo_feed
        if feed is None:
            self._todo_bar.set_items([], "")
            return
        try:
            items = list(feed.items() or [])
            note = str(feed.note() or "")
        except Exception:  # noqa: BLE001 - 槽里抛出去 = 点了没反应；原因进日志
            _log.exception("首页取待办失败")
            items, note = [], "待办列不出来，详情记在日志里。"
        self._todo_bar.set_items(items, note)

    def _on_todo_activated(self, item) -> None:
        """点了一条：有去处的去那一页（壳层回的那句写在下面）；没去处、能勾的当勾了一下；
        「卡住」那种没有「做完」一说，点了什么都不做。"""
        target = getattr(item, "target", None)
        if target:
            try:
                page, params = target
            except (TypeError, ValueError):
                _log.warning("待办的去处认不出：%r", target)
                self._say("这条待办没有能去的页面。")
                return
            said = self.go(str(page), dict(params or {}))
            if said:
                self._say(said)
            return
        can_toggle = getattr(item, "can_toggle", None)
        if callable(can_toggle) and can_toggle():
            self._set_todo_done(item.key, not bool(getattr(item, "done", False)))

    def _on_todo_done_changed(self, key: str, done: bool) -> None:
        self._set_todo_done(key, done)

    def _set_todo_done(self, key: str, done: bool) -> None:
        """把勾交给数据那边。按**条目的种类**挑方法，不解析 key 的前缀（前缀是那边的约定，这边不另抄一份）。"""
        feed = self._todo_feed
        if feed is None:
            return
        kind = getattr(self._todo_bar.item_of(key), "kind", "")
        try:
            if kind == KIND_MANUAL:
                feed.set_manual_done(key, bool(done))
            elif kind == KIND_MEETING:
                feed.set_meeting_done(key, bool(done))
            else:
                return
        except Exception:  # noqa: BLE001
            _log.exception("首页记待办的勾失败")
            self._say("这条待办的勾没记住，详情记在日志里。")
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
            self._say("这条待办没记下，详情记在日志里。")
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
            self._say("这条待办没删掉，详情记在日志里。")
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

    # ---- 「大图标 / 详细信息」（两页同一个切换，见文件头） ----

    def _feed_view(self) -> str:
        feed = self._feed
        if feed is None:
            return self.view_mode()
        try:
            mode = str(feed.current_view() or "")
        except Exception:  # noqa: BLE001
            _log.exception("首页取视图方式失败")
            return self.view_mode()
        return mode if mode in ("cards", "rows") else "cards"

    def _apply_view(self, mode: str) -> None:
        self._list_stack.setCurrentIndex(1 if mode == "rows" else 0)
        for m, btn in self._view_btn_pairs:
            btn.setChecked(m == mode)

    def _on_view_clicked(self, mode: str) -> None:
        feed = self._feed
        if feed is not None:
            try:
                feed.set_view(mode)          # 资源页跟着切、记进 ui.yaml；它发 changed，首页照着摆
            except Exception:  # noqa: BLE001
                _log.exception("首页切换视图失败")
                self._say("切换视图时出了错，详情记在日志里。")
        self._apply_view(mode)
        self._sync_rows_selection()
        self._scroll_to_current()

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
                        cell.setToolTip(item.tooltip)
                    table.setItem(r, c, cell)
        finally:
            table.blockSignals(False)
        self._row_items = items
        self._sync_rows_selection()

    def _current_key(self):
        feed = self._feed
        if feed is None:
            return None
        try:
            return feed.current_key()
        except Exception:  # noqa: BLE001
            _log.exception("首页取当前单失败")
            return None

    def _sync_rows_selection(self) -> None:
        """当前单那一行选中。**当前单已经在选中的那几行里（人按着 Ctrl / Shift 多选）就不动**——
        同资源页 `_sync_order_selection`：挑单一同步就把多选收回成一行，批量菜单就点不到了。"""
        key = self._current_key()
        r = next((i for i, it in enumerate(self._row_items) if it.key == key), -1) \
            if key is not None else -1
        table = self._rows
        table.blockSignals(True)
        try:
            if r >= 0 and table.selectionModel().isRowSelected(r, QModelIndex()):
                return
            table.clearSelection()
            if r >= 0:
                table.selectRow(r)
                cell = table.item(r, 0)
                if cell is not None:
                    table.scrollToItem(cell)
        finally:
            table.blockSignals(False)

    def _scroll_to_current(self) -> None:
        """网格滚到当前单那张卡片（只滚，不动选中——选中是资源页那一份，那边已经选好了）。"""
        key = self._current_key()
        model = self._grid.card_model()
        if key is None or model is None:
            return
        row = model.row_of_key(key)
        if row >= 0:
            self._grid.scrollTo(model.index(row, 0))

    def _on_row_clicked(self, r: int, _c: int = 0) -> None:
        # 按着 Ctrl / Shift 点是在增减多选，不是「换当前单」（同卡片网格的 card_clicked）：
        # 照常挑单的话，Ctrl+点把一行从多选里拿掉，那一行反倒成了当前单、多选被收回成它一行
        mods = QApplication.keyboardModifiers()
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            return
        item = self._row_items[r] if 0 <= r < len(self._row_items) else None
        if item is not None:
            self._pick(item.key)

    def _on_current_row_changed(self, row: int, _col: int, prev_row: int, _prev_col: int) -> None:
        """方向键在表里走：停下 120ms 才换当前单（同卡片网格；每走一格就查一次库会卡）。"""
        if row < 0 or row == prev_row:
            return
        self._row_pick_timer.start()

    def _pick_current_row(self) -> None:
        # 只挑「选中着的」那一行：Ctrl+点把一行从多选里拿掉时它也会成为当前行，那不是要换当前单
        table = self._rows
        r = table.currentRow()
        if r < 0 or not table.selectionModel().isRowSelected(r, QModelIndex()):
            return
        item = self._row_items[r] if r < len(self._row_items) else None
        if item is not None and item.key != self._current_key():
            self._pick(item.key)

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
        count = _as_count(st.get("count"))
        return f"，订单文件夹 {count} 个" if count is not None else ""

    # ---- 卡片 handler 要用的几样（见 home_actions） ----

    def go(self, page_key: str, params: dict | None = None) -> str:  # type: ignore[override]
        """跳页并拿回一句中文结果；壳层没注入时退回发信号（离屏单页测试）。"""
        handler = self.navigate_handler
        if callable(handler):
            return str(handler(page_key, params) or "")
        self.navigate.emit(page_key, params)
        return ""

    def ask_open_files(self, title: str, filters: str) -> list[str]:
        if not self._exec_dialogs:
            return []
        paths, _ = QFileDialog.getOpenFileNames(self, title, "", filters)
        return [str(p) for p in paths]

    def pick_order_id(self, what: str) -> int | None:
        """没有当前单时挑一单，返回它的**主键**；取消 / 挑不了返回 None（原因见 `last_pick_note`）。

        返回 id 不返回合同号（2026-09-24 对抗式复核 #2 / #7）：合同号可能是空的（补号失败、
        别的系统直接写库的老单），原先挑中这种单返回空串，调用方就当成「没有选订单」——
        人明明挑了一单，却被告知没挑。合同号也可能重、可能刚换过，按号交接会认错单。
        """
        self._pick_note = ""
        try:
            from bll.store import db, order_ops

            conn = db.connect()
            try:
                orders = order_ops.orders_for_selector(conn, [])
            finally:
                conn.close()
        except OSError as exc:
            # 列不出来不等于没有单（铁律）：说真原因
            self._pick_note = f"列不出订单，{what}没有做：{exc}"
            return None
        if not self._exec_dialogs:
            self._pick_note = (f"还没有当前单。先在资源页点中一单，再点「{what}」；"
                               "或者在这里挑一单。")
            return None
        from ui.widgets.order_picker_dialog import OrderPickerDialog

        dlg = OrderPickerDialog(orders, self, title=f"{what} · 挑一单",
                                confirm_text=what, why="还没有当前单，挑一单来做：")
        if not dlg.exec():
            self._pick_note = f"没有选订单，{what}没有做。"
            return None
        chosen = dlg.chosen() or {}
        try:
            return int(chosen["id"])
        except (KeyError, TypeError, ValueError):
            # 挑中了却没带出主键：说真原因，不说「没有选订单」（那是假话）
            self._pick_note = f"挑中的这一单没有带出编号，{what}没有做；到资源页点中那一单再试。"
            return None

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

    def on_files_dropped(self, paths: list[str]) -> None:
        """拖到首页上的文件：挂进会话框交给明言AI（**不导入**——导入去资源页）。"""
        self._prompt.add_paths(paths)
        self._say(f"已附上 {len(paths)} 份文件，写一句要明言AI 做什么，再点发送。")

    def apply_params(self, params: dict) -> str:
        opened = f"已打开首页{self._list_sentence()}。"
        text = str((params or {}).get("prefill") or "").strip()
        if text:
            self._prompt.set_text(text)
            self._prompt.focus_input()
            return opened + "话已经填在输入框里。"
        return opened

    def focus_prompt(self) -> None:
        self._prompt.focus_input()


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

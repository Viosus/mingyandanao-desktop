"""应用外壳：左侧边栏 + 内容列（工作区 | 右半边明言AI）+ 底部细状态条。

2026-09-24 明言大脑电脑版改版，照抄得到大脑电脑版（参考图 docs/明言大脑电脑版ui设计/）：

    ┌──────────┬───────────────────────────────┬──────────────────────┐
    │ 明言大脑  │ 返回                  开窗  明言AI │  （右半边 AI 栏，     │
    │ 搜索 Ctrl K│                               │   得到2 那样；        │
    │ 首页      │     当前页面（页面栈）            │   默认收着）          │
    │ 资源      │                               │                      │
    │ 明言AI    │                               │                      │
    │ 文件与知识 │                               │                      │
    │  整理 核对 知识库                           │                      │
    │ 客户与拜访 │    阶段底栏（卡住 / 有下一步时才出来）                      │
    │ 设置 头像  ├──────────────── 细状态条：状态 · 库统计 · 时钟 ─────────────┤
    └──────────┴──────────────────────────────────────────────────────┘

**取代了什么**（CLAUDE.md 2026-09-24 那一条留档）：
- 顶部阶段条（接单 › 格式 › 核对 › 报价 › 交付 + 返回 + 更多）→ 侧栏（阶段角标挂在导航项上）、
  内容区顶上那条细栏（返回、单独开窗、明言AI 开关）、头像菜单（关于、退出）；
- 顶栏（标题、时钟、身份、公司）→ 窗口标题、底部状态条的时钟、侧栏最下面的头像块；
- 索引栏（客户 → 合同树、常用功能）→ Ctrl+K 快速跳转；
- 启动即全屏对话（v0.4 第 3 条）→ 启动在首页，AI 栏收着（照得到1）；
- 对话常驻左栏 → 明言AI 在**右半边**（得到2），或者点侧栏「明言AI」占满工作区。

几条不能破的约定：
- **`_pages` 仍含 "chat"**，指向对话页本身。`main.py --selftest` 要遍历 `_pages` 逐页 `_go()`，
  对话不在页面栈里，`_go("chat")` 走的是「占满工作区打开明言AI」这条路，不是切栈。
- **`_chat_holder` 这个空壳不许拆**（2026-09-23 那条）：眼睛那个小浮层要把对话页整页借走，
  借的是壳里那一页，分栏结构一动不动。
- **分栏两格判「开没开」一律看 `isHidden()`**，不看宽度、更不看 `sizes()[0]`：窗口还没 show 的时候
  （自检、离屏测试）宽度全是 0，判宽度等于没判；收起 = `hide()`，不留一根孤零零的分隔条。
- **阶段状态只读**：`_refresh_stages()` 每次都重新从库里算（`bll.workflow.stages`），界面上任何
  点击都不会写它。AI 也不行。
- **建窗口不碰库**：首页、各页的 `on_enter` 由 `main.py` 在 `show()` 之后发起（资源页 refresh 里有
  「补 LS 号」这条写操作，离屏测试与自检建窗口不许触发它）。
- 工作线程收尾（AI 请求线程、补传、快速跳转）在 closeEvent 里等待完成；单独开着的页面窗口
  也在那儿一起关（它们是顶层窗，不关的话进程退不了）。
- **切栈只有 `_switch_stack` 一处**：`_go` 与 `go_back` 都走它（2026-09-24 对抗式复核 #13，
  go_back 原先自己抄了一份，漏了还浮层、降对话摆位那两步）。
"""

from __future__ import annotations

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from activity.about_activity import AboutActivity
from activity.chat_activity import ChatActivity
from activity.check_activity import CheckActivity
from activity.deliver_activity import DeliverActivity
from activity.dict_activity import DictActivity
from activity.excel_activity import ExcelActivity
from activity.form_activity import FormActivity
from activity.format_activity import FormatActivity
from activity.home_activity import HomeActivity
from activity.kb_activity import KbActivity
from activity.orders_activity import OrdersActivity
from activity.pricing_activity import PricingActivity
from activity.settings_activity import SettingsActivity
from bll.version import AI_NAME, APP_NAME, APP_TITLE
from bll.widgets.theme import T
from ui.widgets.content_header import ContentHeader
from ui.widgets.eye_assistant import EyeAssistant
from ui.widgets.footer_bar import FooterBar
from ui.widgets.sidebar import Sidebar
from ui.widgets.stage_footer import StageFooter

#: 对话（右半边 AI 栏）的最小宽度。低于它消息列没法读。
_CHAT_MIN_W = 320
#: 眼睛的默认边距。与 config/ui.example.yaml 保持一致（tests/test_eye_free_position.py 锁着）。
_EYE_DEFAULT_OFFSET = (16, 96)
#: 默认吸附角（右下）。
_EYE_DEFAULT_CORNER = "br"
# 2026-09-16 从 560 提到 600：整理页（原格式页）收窄之后最小宽度是 586，给 560 会让三栏互相压住
# （用户报「开启 ai 对话框的时候，格式界面的 ui 有重叠」）。**不要再往上提**——1440 宽、
# 侧栏展开、AI 栏半屏时工作区正好剩 600 上下（tests/test_v041_layout.py 锁五五分）。
_WORK_MIN_W = 600
#: 面板之间那条缝（得到2 里内容与 AI 栏之间那条 8px 的外壳灰）
_PANEL_GAP = 8
#: 打开 AI 栏时它占几成——**五五分**（v0.4.1 用户拍板，得到2 也是半屏）
_CHAT_PANEL_RATIO = 0.5
#: 窗口比这窄就把侧栏自动收成图标轨（ui.yaml 的 sidebar.autofold_below 可改）
SIDEBAR_DEFAULT = {"collapsed": False, "autofold_below": 1180}

#: 快速跳转里「页面」那一组：(key, 显示名, 别名, 在哪儿)。表单页不列（它要带着一单才开得起来）
_SWITCHER_PAGES = (
    ("home", "首页", ("主页",), ""),
    ("orders", "资源", ("接单", "订单", "台账", "文件"), ""),
    ("chat", AI_NAME, ("对话", "AI", "问问"), ""),
    ("format", "整理", ("格式", "转格式", "转换"), ""),
    ("check", "核对", ("信息核对",), ""),
    ("kb", "知识库", ("记录库",), ""),
    ("pricing", "报价", ("价目表", "加价", "算价"), "在「资源」里"),
    ("deliver", "交付", ("导出", "料单", "任务单"), "在「资源」里"),
    ("excel", "Excel 编辑", ("Excel", "表格"), "在「资源」里"),
    ("dict", "词典与话术库", ("话术", "词典", "归一", "AI 规矩"), "在「知识库」里"),
    ("settings", "设置", ("账号", "登录", "外观", "主题"), ""),
    ("about", "关于", ("版本", "数据口径"), "在「设置」里"),
)


class _BlobSweepWorker(QThread):
    """把没上云的文件本体补传到 OSS。本线程不碰任何 Qt 控件（公司 worker 范式）。"""

    #: (成功份数, 没传成份数, 中文人话, 没跑成的原因)。第四格 2026-09-15 加：没登录时 db.connect()
    #: 抛 DbUnavailable，原先吞成 (0, 0, "")，底栏把它当「没有失败」把红清掉——其实是这一轮根本没跑。
    #: 「没有待传」与「跑不起来」必须分得开：前者 said 有话、第四格空；后者第四格有话。
    done = Signal(int, int, str, str)

    def run(self) -> None:  # noqa: D102
        try:
            from bll.store import blobs, db

            try:
                conn = db.connect()
            except OSError as exc:
                self.done.emit(0, 0, "", f"没能补传上云：{exc}")
                return
            try:
                ok, bad, said = blobs.upload_pending(conn)
            finally:
                conn.close()
            self.done.emit(int(ok), int(bad), said, "")
        except Exception as exc:  # noqa: BLE001 - 补传失败绝不该影响用起来
            import sys

            print(f"[main] 文件补传上云出错: {exc!r}", file=sys.stderr, flush=True)
            self.done.emit(0, 0, "", "")


class MainWindow(QMainWindow):
    #: 测试时置 False：快速跳转那扇窗只建不弹（同各页的口径，模态会把离屏测试卡死）
    _exec_dialogs = True

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.resize(T.px(1440), T.px(900))
        # 窗口下限：图标轨 + 工作区 600 + AI 栏 320 + 两条缝，再窄就两边都摆不下
        self.setMinimumWidth(T.sider_width + T.px(_WORK_MIN_W + _CHAT_MIN_W + 2 * _PANEL_GAP))

        central = QWidget()
        central.setObjectName("shellRoot")
        central.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- 对话页（右半边 AI 栏 / 占满工作区的明言AI 页，同一个对象） ----
        self._chat = ChatActivity()
        self._chat.setMinimumWidth(_CHAT_MIN_W)
        # AI 发起的跳转要**同步拿回一句中文结果**回灌给模型——navigate 是无返回值的信号，
        # 所以另挂一个回调位。走 `_go_keep_chat`：AI 开某一页时对话留在右边，不跟着收掉。
        self._chat.navigate_handler = self._go_keep_chat
        self._chat.collapse_requested.connect(self._on_chat_collapse)
        self._chat.open_full_requested.connect(self._on_chat_open_full)
        # 对话页外面套一个空壳（2026-09-23）：眼睛那个小浮层要把对话页整页借走，借的是壳里那一页
        self._chat_holder = QFrame()
        self._chat_holder.setObjectName("chatCell")
        self._chat_holder.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        chat_holder_col = QVBoxLayout(self._chat_holder)
        chat_holder_col.setContentsMargins(0, 0, 0, 0)
        chat_holder_col.addWidget(self._chat)

        # ---- 页面表。"chat" 指向对话页（不在栈里），其余进栈 ----
        #: 被拎到单独窗口里的页面（2026-09-16 双开窗口）：key → PageWindow
        self._windows: dict = {}
        self._pages: dict[str, QWidget] = {
            "chat": self._chat,
            "home": HomeActivity(),
            "orders": OrdersActivity(),
            "format": FormatActivity(),
            "check": CheckActivity(),
            "pricing": PricingActivity(),
            "deliver": DeliverActivity(),
            "excel": ExcelActivity(),
            "form": FormActivity(),
            "dict": DictActivity(),
            "kb": KbActivity(),
            "settings": SettingsActivity(),
            "about": AboutActivity(),
        }
        #: 启动落在哪一页（照得到1：首页）
        self._start_page = "home" if "home" in self._pages else "orders"

        # ---- 左侧边栏 ----
        self._sidebar = Sidebar(pages=list(self._pages))
        self._sidebar.nav_requested.connect(self._on_nav)
        self._sidebar.window_requested.connect(self._on_window_requested)
        self._sidebar.search_requested.connect(self.open_switcher)
        self._sidebar.account_requested.connect(self._on_account_action)
        self._sidebar.collapse_toggled.connect(self._on_sidebar_collapsed)
        root.addWidget(self._sidebar)

        # ---- 内容列：分栏 [工作区 | AI 栏] + 底部细状态条 ----
        column = QWidget()
        column.setObjectName("contentColumn")
        col = QVBoxLayout(column)
        col.setContentsMargins(0, T.px(_PANEL_GAP), T.px(_PANEL_GAP), 0)
        col.setSpacing(0)

        self._split = QSplitter(Qt.Orientation.Horizontal)
        self._split.setChildrenCollapsible(False)
        self._split.setHandleWidth(T.px(_PANEL_GAP))

        self._work_cell = QFrame()
        self._work_cell.setObjectName("workCell")
        self._work_cell.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        work_col = QVBoxLayout(self._work_cell)
        work_col.setContentsMargins(0, 0, 0, 0)
        work_col.setSpacing(0)
        self._content_header = ContentHeader()
        self._content_header.back_requested.connect(self._on_back)
        self._content_header.window_requested.connect(self._open_current_in_window)
        self._content_header.chat_toggled.connect(self._on_chat_toggled)
        work_col.addWidget(self._content_header)
        self._stack = QStackedWidget()
        self._stack.setMinimumWidth(_WORK_MIN_W)
        work_col.addWidget(self._stack, stretch=1)
        self._stage_footer = StageFooter()
        self._stage_footer.navigate.connect(self._on_page_navigate)
        self._stage_footer.ask_ai.connect(self._ask_ai)
        work_col.addWidget(self._stage_footer)

        self._split.addWidget(self._work_cell)
        self._split.addWidget(self._chat_holder)
        self._split.setStretchFactor(0, 1)
        self._split.setStretchFactor(1, 0)
        col.addWidget(self._split, stretch=1)

        self._footer = FooterBar()
        self._footer.stats_clicked.connect(self._on_footer_stats_clicked)
        col.addWidget(self._footer)
        root.addWidget(column, stretch=1)

        for key, page in self._pages.items():
            if key != "chat":
                self._stack.addWidget(page)
            # 页面 → 壳层的反向通道（页面之间不互相持有引用）。**对话页自己发的跳转**（功能栏的链接、
            # 导入后那颗「打开合同表单」）走 `_go_keep_chat`：人正跟 AI 说着话，页面开在左边、对话
            # 留在右边——同 AI 发起的跳转（2026-09-24 对抗式复核 #14：原先走通用那条，在明言AI 页上
            # 点一下功能栏，对话整个收掉了；同一页里 apply_params 开表单却是留着的，自相矛盾）
            page.navigate.connect(self._on_chat_navigate if key == "chat"
                                  else self._on_page_navigate)
            page.stage_changed.connect(self._on_stage_changed)
            # 壳层 → 页面：「当前单」由资源页决定，其他页经壳层问它
            if hasattr(page, "context_provider"):
                page.context_provider = self.order_context
            # 表格右键的「问 AI」（用户反馈第 7 条）：填进输入框，不自动发送
            page.ask_ai.connect(self._ask_ai)

        home = self._pages.get("home")
        if home is not None:
            home.navigate_handler = self._go
            home.ai_submitter = self.submit_to_ai
            home.ai_expander = self.expand_to_ai
            home.available_pages = tuple(self._pages)
            home.rebuild_actions()
            # 首页下面那一块是资源页的订单文件夹（2026-09-24 改版第六步）：同一个模型、同一个选中，
            # 当前单只有资源页一个主人。**只接线、不列**——建窗口不碰库（资源页 refresh 会补 LS 号），
            # 列是进首页那一刻由首页的 on_enter 发起的
            feed_of = getattr(self._pages.get("orders"), "folder_feed", None)
            if callable(feed_of) and hasattr(home, "bind_folder_feed"):
                home.bind_folder_feed(feed_of())

        # 跳转历史（供「返回」用；上限防无限增长）
        self._history: list[tuple[str, dict | None]] = []
        from PySide6.QtGui import QKeySequence, QShortcut

        # 「返回」的快捷键 Alt+左（与浏览器一致；按钮在内容区顶上那条细栏上，两者都走 _on_back）
        self._back_shortcut = QShortcut(QKeySequence("Alt+Left"), self)
        self._back_shortcut.activated.connect(self._on_back)
        # 快速跳转（得到侧栏那个搜索框写着「Ctrl K」）
        self._switch_shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        self._switch_shortcut.activated.connect(self.open_switcher)
        #: 快速跳转关窗时还没回来的查询线程（收养到这里，关窗口时等它们）
        self._adopted_workers: list = []

        # 眼睛助手：**中央控件的无布局子控件**，靠 raise_() 浮在最上层（改版第七步挪到桌面上）。
        self._eye = EyeAssistant(central)
        self._eye.clicked.connect(self._on_eye_clicked)
        self._eye.bubble_action.connect(self._on_eye_action)
        self._eye.menu_action.connect(self._on_eye_menu)

        # 点眼睛冒出来的那四个泡，以及泡点开之后的小浮层（2026-09-23 用户拍板）。
        from ui.widgets.eye_bubbles import EyeBubbleMenu
        from ui.widgets.eye_dock import EyeDock

        #: 对话页被浮层整页借走之前，它摆在哪儿（closed / panel / page；还回去时照原样摆回来）
        self._chat_docked_mode: str | None = None
        self._bubbles = EyeBubbleMenu(central)
        self._bubbles.picked.connect(self._on_bubble_picked)
        self._bubbles.hide()
        self._eye.attach_popup(self._bubbles)
        self._dock = EyeDock(lambda key: self._pages.get(key), central)
        self._dock.open_page.connect(self._on_dock_open_page)
        self._dock.closed.connect(self._on_dock_closed)

        self._load_eye_position()
        self._load_sidebar_state()

        # 启动态：首页，AI 栏收着（照得到1）。**不在这里 on_enter**——建窗口不碰库，
        # 首页的数据由 main.py 在 show() 之后 `_go(_start_page)` 发起
        self._stack.setCurrentWidget(self._pages[self._start_page])
        self._apply_cells(work=self.width(), chat=None)
        self._refresh_stages()

        #: 补传上云的工作线程（由 `main.py` 在真正启动那条路上择时发起，见 start_blob_sweep）
        self._sweep_worker: _BlobSweepWorker | None = None
        #: 周期补传的计时器（第一轮扫过之后才装，见 _arm_sweep_timer）
        self._sweep_timer = None

    # ------------------------------------------------------------ 分栏（工作区 | AI 栏）

    def is_workspace_open(self) -> bool:
        return not self._work_cell.isHidden()

    def is_chat_open(self) -> bool:
        """AI 栏（或占满工作区的明言AI 页）开着没有。**判 isHidden 不判宽度**（见文件头）。"""
        return not self._chat_holder.isHidden()

    def is_chat_page(self) -> bool:
        """明言AI 占满了工作区（侧栏点「明言AI」的样子）。"""
        return self.is_chat_open() and not self.is_workspace_open()

    def chat_mode(self) -> str:
        """对话页现在在哪儿：dock（被眼睛的小浮层借走）/ page / panel / closed。"""
        dock = getattr(self, "_dock", None)
        if dock is not None and dock.current_key() == "chat":
            return "dock"
        if self.is_chat_page():
            return "page"
        return "panel" if self.is_chat_open() else "closed"

    def work_width(self) -> int:
        return 0 if self._work_cell.isHidden() else self._split.sizes()[0]

    def chat_width(self) -> int:
        return 0 if self._chat_holder.isHidden() else self._split.sizes()[1]

    def _split_total(self) -> int:
        total = sum(self._split.sizes())
        if total > 0:
            return total
        return max(self._split.width(),
                   self.width() - self._sidebar.width() - T.px(_PANEL_GAP) * 2, 1)

    def _apply_cells(self, *, work: int | None, chat: int | None) -> None:
        """摆两格：None = 藏起来。**先 show 再 setSizes**（藏着的格子 setSizes 白写）。"""
        self._work_cell.setVisible(work is not None)
        self._chat_holder.setVisible(chat is not None)
        self._split.setSizes([max(0, int(work or 0)), max(0, int(chat or 0))])
        self._sync_chrome_state()

    def open_ai_panel(self, *, focus: bool = True) -> str:
        """在右边半屏打开明言AI（得到2 那样）。已经开着就只把光标放进去。"""
        self._return_dock_for("chat")
        if not (self.is_chat_open() and self.is_workspace_open()):
            total = self._split_total()
            half = int(total * _CHAT_PANEL_RATIO)
            self._apply_cells(work=total - half, chat=half)
        if focus:
            self._focus_chat()
        return f"已在右边打开{AI_NAME}"

    def hide_ai_panel(self) -> None:
        """收起右边的 AI 栏（面板头的收起键、内容区顶上的开关都走这里）。"""
        if self.is_chat_page():
            self.show_workspace()
            return
        self._apply_cells(work=self._split_total(), chat=None)

    def show_chat_page(self, *, focus: bool = True) -> None:
        """明言AI 占满工作区（侧栏点「明言AI」）。"""
        self._return_dock_for("chat")
        self._apply_cells(work=None, chat=self._split_total())
        if focus:
            self._focus_chat()

    def show_workspace(self) -> None:
        """把工作区露出来。已经开着就不动；从明言AI 页离开时 AI 栏一并收起。"""
        if self.is_workspace_open():
            return
        self._apply_cells(work=self._split_total(), chat=None)

    def show_chat(self, *, focus: bool = False) -> None:
        """旧名字（眼睛、老调用方）：工作区开着就半屏打开，否则占满工作区。"""
        if self.is_workspace_open():
            self.open_ai_panel(focus=focus)
        else:
            self.show_chat_page(focus=focus)

    def toggle_chat(self) -> bool:
        """开 / 收 AI 栏。返回开合之后「开着没有」。"""
        if self._dock.current_key() == "chat":
            # 对话正浮在小页面里：**把它还回来就是展开**（照常往下走会立刻再收一次）
            self._return_dock_for("chat")
            self.open_ai_panel(focus=False)
            return True
        if self.is_chat_page():
            self.show_workspace()
            return False
        if self.is_chat_open():
            self.hide_ai_panel()
            return False
        self.open_ai_panel(focus=True)
        return True

    def _on_chat_toggled(self) -> None:
        self.toggle_chat()

    def _focus_chat(self) -> None:
        put = getattr(self._chat, "focus_input", None)
        if callable(put):
            put()
        else:
            self._chat.setFocus()

    def _sync_chrome_state(self) -> None:
        """分栏变了之后：对话页的面板头、内容区的开关、侧栏的高亮跟着对上。"""
        if self.chat_mode() != "dock":
            self._chat.set_host_mode("page" if self.is_chat_page() else "panel")
        self._content_header.set_chat_open(self.is_chat_open() and self.is_workspace_open())
        # 明言AI 页占满时「返回」= 把底下那一页露出来（go_back 的第一条），没有历史也回得去
        self._content_header.set_back_enabled((bool(self._history) or self.is_chat_page())
                                              if hasattr(self, "_history") else False)
        key = self.current_page_key()
        self._content_header.set_window_allowed(bool(key) and key != "chat",
                                                "明言AI 不单独开窗")
        self._sidebar.set_current("chat" if self.is_chat_page() else key)

    # ------------------------------------------------------------ 导航

    _HISTORY_MAX = 20

    def current_page_key(self) -> str:
        """工作区里现在摆着的是哪一页（明言AI 占满时也返回栈里那一页）。"""
        return self._page_key_of(self._stack.currentWidget())

    def _on_nav(self, key: str) -> None:
        """侧栏点了某一项——这是人主动切页，可以冒引导气泡。

        也接侧栏右键里「打开『关于』」这类并进别处的页面：落到它现在住的地方（`_human_target`）。
        """
        if key == "exit":
            self._confirm_exit()
            return
        target, params = self._human_target(key)
        self._go(target, params)
        self._maybe_guide(target)

    @staticmethod
    def _human_target(key: str, params: dict | None = None) -> tuple[str, dict | None]:
        """人点出来的入口（侧栏与它的右键、头像菜单、Ctrl+K）要打开 `key`：实际去哪一页、带什么参数。

        2026-09-24 并页：关于成了设置页左边的一组，人点「关于」要落到那一组，跟 AI 的 open_page
        查的是同一张表（`ui_actions.open_page_target`），判据只此一处。**`_go` 本身不改道**：
        `_go("about")` 照旧摆独立的关于页，自检遍历与旧调用靠它。已经带着参数的跳转原样走
        （参数是调用方定的，不替它换页）。
        """
        if params:
            return key, params
        from activity.ui_actions import open_page_target

        target, extra = open_page_target(key)
        return target, (extra or None)

    def _go(self, key: str, params: dict | None = None) -> str:
        """切到某页，可带参数。返回中文结果（AI 跳转时会把它回灌给模型）。"""
        page = self._pages.get(key)
        if page is None:
            return f"没有叫「{key}」的页面"

        # 这一页的控件正被眼睛那个小浮层借着：先还回去，否则切过去看到的是缺了几块的页面
        self._return_dock_for(key)
        if self.isMinimized():
            # 主窗口最小化着（人在桌面上点了眼睛的「工作台」、AI 要开某一页）：先拉回来
            self._bring_forward()

        # 这一页正被拎在单独窗口里：把那扇窗抬到前面，**别去动页面栈**
        win = self._windows.get(key)
        if win is not None:
            self._raise_window(win)
            title = getattr(page, "page_title", key) or key
            if params and hasattr(page, "on_enter"):
                said = page.on_enter(params)
                if isinstance(said, str) and said:
                    return said
            return f"「{title}」正开在单独的窗口里，已经把那扇窗提到前面"

        if key == "chat":
            self.show_chat_page(focus=True)
            if params:
                said = self._chat.on_enter(params)
                if isinstance(said, str) and said:
                    return said
            return f"已打开{AI_NAME}对话"

        # 露出工作区、压历史、切栈、on_enter——与 go_back 共用一份（复核 #13）
        said = self._switch_stack(key, params, record=True)
        fallback = f"已打开「{getattr(page, 'page_title', key) or key}」页"
        return said if isinstance(said, str) and said else fallback

    def _go_keep_chat(self, key: str, params: dict | None = None) -> str:
        """AI 发起的跳转：页面开在左边，**对话留在右边**（五五分，v0.4.1 那条的新形态）。

        人在明言AI 页上让 AI「打开核对页」：工作区露出来、对话收到右半边，不是整个收掉——
        他正跟 AI 说着话呢。
        """
        was_open = self.is_chat_open()
        said = self._go(key, params)
        if key != "chat" and was_open and not self.is_chat_open() and key not in self._windows:
            self.open_ai_panel(focus=False)
        return said

    def _on_window_requested(self, key: str) -> None:
        self._footer.set_status(self.open_in_window(key))

    # ---------------------------------------------------------------- 双开窗口
    #
    # 2026-09-16 用户：「现在没法左边开接单界面，右边开格式界面，于是没法直接拖文件进去，
    # 这个 erpf 理应支持除了 ai 会话之外的双开窗口」。2026-09-24 起入口是侧栏导航项右键与
    # 内容区顶上那颗「开窗」键（原先唯一的入口是阶段条「更多」菜单里那一条）。

    def _open_current_in_window(self) -> None:
        """内容区顶上那颗「开窗」键：把**现在这一页**开到单独的窗口。"""
        key = "chat" if self.is_chat_page() else self.current_page_key()
        said = self.open_in_window(key) if key else "现在没有可以单独开窗的页面。"
        self._footer.set_status(said)

    def open_in_window(self, key: str) -> str:
        """把某一页拎到单独的窗口里。返回一句中文结果。

        **是把同一个页面控件搬过去，不是新建一份**——新建就会有两份状态（当前单、
        左框里放着的文件、识别出来的表），对不上是迟早的事。所以从栈里摘出来换个爹，
        关窗时原样放回去。
        """
        page = self._pages.get(key)
        if page is None:
            return f"没有叫「{key}」的页面"
        if key == "chat":
            return f"{AI_NAME} 随时能在右边打开，不用另开窗口。"
        # 正被小浮层借着的那几件先还回去，否则搬到新窗口里的是一页缺了几块的东西
        self._return_dock_for(key)
        win = self._windows.get(key)
        if win is not None:
            self._raise_window(win)
            return f"「{getattr(page, 'page_title', key) or key}」已经开在单独的窗口里了。"

        from ui.widgets.page_window import PageWindow

        title = getattr(page, "page_title", key) or key
        # 主窗口这会儿正停在这一页上：摘走之后要落在一个**正经进过门**的页面上（复核 #12）。
        # 原先的判据是「摘完之后栈的当前页是 None」，而 QStackedWidget 摘掉当前页时会自己挑个
        # 邻居顶上——只要还剩别的页，那个判据永远不成立，主窗口就停在一页从没 on_enter 过的邻居上
        # （资源页那样看着像个空台账）。所以先把栈静悄悄停到落脚页上再摘，摘完走一遍 `_go`：
        # 当前页已经是它，不压历史、不调谁的 on_leave，只做 on_enter、还浮层、对侧栏这几步。
        landing = ""
        if self._stack.currentWidget() is page:
            landing = self._landing_page(key)
            if landing:
                self._stack.setCurrentWidget(self._pages[landing])
        if self._stack.indexOf(page) >= 0:
            self._stack.removeWidget(page)
        win = PageWindow(key, page, f"{APP_NAME} · {title}", self._return_page)
        self._windows[key] = win
        win.resize(max(self.width() - T.px(120), T.px(900)), max(self.height() - T.px(80), T.px(600)))
        win.show()
        win.raise_()
        if landing:
            # 明言AI 正占满工作区时（侧栏右键把底下那一页开出去）落脚页照样进门，但人看着的
            # 仍是明言AI——`_go` 会把工作区露出来，走完再摆回去，别替他换掉眼前这一页
            chat_page = self.is_chat_page()
            self._go(landing)
            if chat_page:
                self.show_chat_page(focus=False)
        self._sync_chrome_state()
        return (f"「{title}」已经开到单独的窗口里，可以和主窗口并排摆着用；"
                "关掉那扇窗它就回到主窗口。")

    def _landing_page(self, leaving: str) -> str:
        """某一页被拎进单独窗口之后，主窗口落在哪一页：首页，首页自己被拎走了就资源页，
        都不在就栈里随便哪一页（明言AI 不在栈里，不算）。"""
        for cand in (self._start_page, "orders", *self._pages):
            if cand in ("chat", leaving) or cand in self._windows:
                continue
            page = self._pages.get(cand)
            if page is not None and self._stack.indexOf(page) >= 0:
                return cand
        return ""

    @staticmethod
    def _raise_window(win) -> None:
        """把一扇窗抬到人眼前。**只在最小化着的时候才还原**（复核 #19）：原先一律 `showNormal()`，
        人自己最大化的那扇单独窗口，点一下侧栏或 Ctrl+K 去那一页就被弄回普通大小。
        最小化之前是最大化的，还原回最大化（`isMaximized()` 在最小化时仍记着这一位）。"""
        if win.isMinimized():
            win.showMaximized() if win.isMaximized() else win.showNormal()
        win.raise_()
        win.activateWindow()

    def _bring_forward(self) -> None:
        """把主窗口拉到人眼前（复核 #20）：首页开在单独窗口里时，从那儿发出去 / 展开的话落在主窗口
        右边的明言AI 上——主窗口最小化着或压在后面，人就看着自己的话从框里消失、回答在看不见的地方
        流。还没 show 过的主窗口（离屏自检、用例）不动它，别替谁把窗口弹出来。"""
        if self.isHidden():
            return
        self._raise_window(self)

    def _return_page(self, key: str) -> None:
        """单独窗口关掉：把页面放回栈里。漏了这一步，那一页在主窗口里就从此空着。"""
        win = self._windows.pop(key, None)
        page = self._pages.get(key)
        if win is None or page is None:
            return
        win.take_page()
        if self._stack.indexOf(page) < 0:
            self._stack.addWidget(page)

    def windowed_pages(self) -> list[str]:
        """现在有哪几页开在单独窗口里（自检与用例要看）。"""
        return sorted(self._windows)

    def order_context(self) -> dict:
        """资源页当前锁定的单：{order_id, order_no, doc_no, customer, project}。
        整理页「存为本单料单」、「从本单文件里选」靠它——页面之间不互相引用，经壳层转一手。"""
        orders = self._pages.get("orders")
        getter = getattr(orders, "current_order_context", None)
        return dict(getter() or {}) if callable(getter) else {}

    def _page_key_of(self, widget) -> str:
        for key, page in self._pages.items():
            if page is widget:
                return key
        return ""

    def _on_page_navigate(self, key: str, params) -> None:
        """页面请求跳转（PageActivity.navigate 的接收端）。

        页面上人点出来的跳转也过 `_human_target`：知识库里绑了「关于」的常用功能、页面上的链接
        要落到设置页那一组，跟侧栏右键与头像菜单是同一个地方（P5 复核）。
        """
        self._go(*self._human_target(key, params if isinstance(params, dict) else None))

    def _on_chat_navigate(self, key: str, params) -> None:
        """对话页自己请求跳转（功能栏、「打开合同表单」）：对话留在右边（复核 #14）。"""
        self._go_keep_chat(*self._human_target(key, params if isinstance(params, dict) else None))

    def go_back(self) -> bool:
        """回到上一页。没有历史时返回 False。

        **明言AI 页占满时，底下压着的就是人来的那一页**（2026-09-24 对抗式复核 #16）：`_go("chat")`
        不压历史、也不换栈，栈里当前那一页正是他点「明言AI」之前看着的那一页。原先照常弹历史，
        于是从「整理」去明言AI 再按 Alt+左，落在整理之前的那一页上，整理被跳过去了——而这一页上
        内容区顶上那条（含「返回」键）是藏着的，Alt+左是唯一的回路。现在只把工作区露出来，不弹历史。
        """
        if self.is_chat_page():
            # 底下那一页的控件可能正被眼睛浮层借着（明言AI 页占满时工作区是藏着的，泡可以借它）：
            # 先还回来，否则露出来的是缺了几块的一页。只还这一页的——写进 show_workspace 的话，
            # 人从这一页切去别处时也会把别的页借走的东西收掉
            self._return_dock_for(self.current_page_key())
            self.show_workspace()
            return True
        here = self.current_page_key()
        while self._history:
            key, params = self._history.pop()
            # 「回到」眼前这一页不算回去（某一页被拎进单独窗口、主窗口落回它之前那一页时，
            # 历史末尾就是眼前这一页），跳过它接着往前找
            if (key and key in self._pages and key != "chat" and key not in self._windows
                    and key != here):
                # 直接切，不再压历史（否则会在两页之间来回弹）
                self._switch_stack(key, params, record=False)
                return True
        self._sync_chrome_state()
        return False

    def _switch_stack(self, key: str, params: dict | None, *, record: bool):
        """把页面栈切到 `key` 那一页——`_go` 的第 4、6、7、8 步，**`_go` 与 `go_back` 共用这一份**。

        2026-09-24 对抗式复核 #13：`go_back` 原先自己抄了一份切栈，漏了两步——
        ① 这一页的控件正被眼睛浮层借着时先还回来（漏了就落在一页缺了几块的页面上）；
        ② 对话是从「占满工作区」借进浮层的，人这会儿切去了别的页，就等于离开了明言AI 页，
        记着的 `page` 要降成 `closed`（漏了的话浮层一收，对话又把他刚回到的那一页整个盖住）。
        两条路各写一份迟早还会走岔，所以收成一处。`record` = 要不要把离开的那一页压进历史
        （`go_back` 不压，否则会在两页之间来回弹）。返回那一页 `on_enter` 的话（没有就 None）。
        """
        page = self._pages[key]
        # 这一页的控件正被小浮层借着：先还回去（`_go` 在第 2 步已经还过，再调一次是空操作）
        self._return_dock_for(key)
        # 从明言AI 页去任何工作页：先把工作区露出来，否则页面切了人却看不见
        self.show_workspace()
        # 对话正借在眼睛浮窗里、借之前占满工作区：人这会儿切去了别的页，就等于离开了明言AI 页
        # ——浮窗收起时不许再把他刚切过去的这一页盖住（不借的时候离开明言AI 页也是收起对话）
        if self._chat_docked_mode == "page":
            self._chat_docked_mode = "closed"
        current = self._stack.currentWidget()
        if current is not None and current is not page:
            if record:
                self._history.append((self._page_key_of(current), None))
                del self._history[:-self._HISTORY_MAX]
            if hasattr(current, "on_leave"):
                current.on_leave()

        self._stack.setCurrentWidget(page)
        self._sync_chrome_state()

        if hasattr(page, "on_enter"):
            # 参数只由 on_enter 消化一次；这里绝不再调 apply_params
            # （2026-08-28：两处各调一次，有副作用的动作会执行两遍）
            return page.on_enter(params)
        return None

    def _on_back(self) -> None:
        """「返回」/ Alt+左：回上一页；没有可回的页就在底栏说一声，不静默。

        走 `notice`（几秒钟的一句话）而不是 `set_alarm(False, …)`：后者会把补传上云失败的
        报警文字整个盖掉（2026-09-15 查底栏时发现）。
        """
        if not self.go_back():
            self._footer.notice("没有可返回的上一页")

    # ------------------------------------------------------------ 交给明言AI

    def _ask_ai(self, question: str) -> None:
        """把一句话丢进对话输入框（**不自动发送**——发不发由用户决定）。"""
        # 问的那一页可能开在单独窗口里，而对话在主窗口上：先把主窗口拉到眼前（复核 #20）
        self._bring_forward()
        if getattr(self, "_dock", None) is not None and self._dock.current_key() == "chat":
            # 对话正浮在小页面里：就填在那儿，别把人正用着的浮层收掉再展开右边那一栏
            self._dock.raise_()
            prefill = getattr(self._chat, "prefill_input", None)
            if callable(prefill):
                prefill(question)
            return
        if not self.is_chat_open():
            self.open_ai_panel(focus=True)
        prefill = getattr(self._chat, "prefill_input", None)
        if callable(prefill):
            prefill(question)

    def submit_to_ai(self, text: str, paths=()) -> str:
        """首页会话框按了发送。返回空串 = 交出去了（框可以清空）；否则是为什么没发。

        **带附件时只放进对话、不替人按发送**：附件那张卡上有「让 AI 读 / 解析入库」两条路，
        选哪条是人的事（铁律 2 的人在环）。话填进输入框，等他在卡片上选好再发。

        **填之前先问对话接不接得住**（2026-09-24 对抗式复核 #3 / #15）：明言AI 正在回答、或者
        对话框里还有人没发的半句时，`prefill_input` 一个字都不填，而这里原先照样回空串，首页就把
        话和附件一起清了。现在与不带附件那条同一份判据（`ChatActivity.refusal_reason`）：接不住
        就一样都不放（附件也不放——话和附件留在首页框里，下次再发不会多出一套附件卡），回原因。
        只有附件没有话时不问：放附件卡碰不到输入框，什么都丢不了。
        """
        self._bring_forward()
        paths = [str(p) for p in (paths or []) if p]
        self.open_ai_panel(focus=False)
        if paths:
            if text and text.strip():
                why = self._chat.refusal_reason()
                if why:
                    self._footer.notice(why)
                    return why
            self._chat.offer_files(paths)
            if text:
                self._chat.prefill_input(text)
            return ""
        said = self._chat.submit(text)
        if said:
            self._footer.notice(said)
        return said

    def expand_to_ai(self, text: str, paths=()) -> str:
        """首页会话框右上角「展开」：去明言AI 页接着写（话与附件带过去，不发）。

        返回空串 = 带过去了（首页可以清框）；否则是为什么没带（复核 #3 / #15，同 `submit_to_ai`
        那条：填之前先问对话接不接得住，接不住就一样都不带、哪儿都不去，原因写进底栏；AI 栏没开
        就在右边打开，人看得见它正在回答、或者输入框里那半句，好去处理）。
        """
        self._bring_forward()
        paths = [str(p) for p in (paths or []) if p]
        if text and text.strip():
            why = self._chat.refusal_reason()
            if why:
                if self.chat_mode() == "closed":      # 借在浮窗里、已经开着的都不动它
                    self.open_ai_panel(focus=False)
                self.show_status(why)
                return why
        self._go("chat")
        if paths:
            self._chat.offer_files(paths)
        if text:
            self._chat.prefill_input(text)
        return ""

    def show_status(self, text: str) -> None:
        self._footer.set_status(text)

    # ------------------------------------------------------------ 快速跳转（Ctrl+K）

    def _switcher_pages(self) -> list:
        return [(k, t, a, w) for k, t, a, w in _SWITCHER_PAGES if k in self._pages]

    def open_switcher(self) -> str:
        """侧栏「搜索」/ Ctrl+K：弹快速跳转，选了哪条就去哪儿。返回一句中文结果。"""
        from ui.widgets.quick_switcher import QuickSwitcher

        dlg = QuickSwitcher(self, pages=self._switcher_pages(), run_search=self._exec_dialogs)
        dlg.move(self.geometry().center().x() - dlg.sizeHint().width() // 2,
                 self.geometry().top() + T.px(80))
        if not self._exec_dialogs:
            self._last_switcher = dlg          # 测试拿去看，不 exec（模态会卡死离屏）
            return ""
        dlg.exec()
        # 收养还没跑完的查询线程：Python 这边攥着引用，关窗口时等它们（复核 #29）。
        # 早先收养的、已经跑完的先放掉，免得这张单子只进不出
        self._adopted_workers = [w for w in self._adopted_workers if self._still_running(w)]
        self._adopted_workers.extend(dlg.adopt_workers(self))
        hit = dlg.choice()
        dlg.deleteLater()
        if hit is None:
            return ""
        if hit.page:
            # 「页面」那一组的条目不带参数（`bll.search.quick.match_pages`），「关于」这类并进别处的
            # 页面由 `_human_target` 改道（落到设置页的「关于」一组，同头像菜单与侧栏右键）
            said = self._go(*self._human_target(hit.page, dict(hit.params)))
            self._footer.set_status(said)
            return said
        if hit.ask:
            self._ask_ai(hit.ask)
            return f"已把「{hit.title}」填进{AI_NAME}的输入框"
        return ""

    @staticmethod
    def _still_running(worker) -> bool:
        """收养来的线程还在跑没有。已经被 Qt 释放了（跑完自己 deleteLater）当没在跑。"""
        try:
            return bool(worker.isRunning())
        except RuntimeError:
            return False

    # ------------------------------------------------------------ 侧栏与头像

    def _on_account_action(self, action: str) -> None:
        if action == "account":
            self._go("settings", {"focus": "account"})
        elif action == "about":
            # 2026-09-24 并页：关于是设置页的一组 → _go("settings", {"focus": "about"})
            self._go(*self._human_target("about"))
        elif action == "exit":
            self._confirm_exit()

    def _sidebar_setting(self, key: str):
        try:
            from bll.config import load_ui_config

            value = ((load_ui_config() or {}).get("sidebar") or {}).get(key, SIDEBAR_DEFAULT[key])
        except Exception:  # noqa: BLE001 - 配置读不出按缺省摆
            value = SIDEBAR_DEFAULT[key]
        return value if value is not None else SIDEBAR_DEFAULT[key]

    def _load_sidebar_state(self) -> None:
        self._sidebar.set_collapsed(bool(self._sidebar_setting("collapsed")))
        self._load_autofold_below()

    def _load_autofold_below(self) -> None:
        """窗口窄到多少就自动收侧栏：**读一次记在窗口上**，resizeEvent 只用记下的数
        （2026-09-24 对抗式复核 #42：原先每个 resize 事件都现读一遍 ui.yaml，拖一下窗口边就是几十次
        读盘解析——同 09-23 从 reclamp 里拿掉的那一处）。建窗口时读、界面配置重载时
        （`refresh_theme`，设置页改外观走这里）再读一次。"""
        try:
            self._autofold_below = int(self._sidebar_setting("autofold_below"))
        except (TypeError, ValueError):
            self._autofold_below = SIDEBAR_DEFAULT["autofold_below"]

    def _on_sidebar_collapsed(self, collapsed: bool) -> None:
        from bll.config import update_ui_config

        try:
            update_ui_config(sidebar={"collapsed": bool(collapsed)})
        except OSError:
            self._footer.notice("侧栏收放的设置没能存下来，重启后会恢复原样。")

    # ------------------------------------------------------------ 眼睛助手

    def _load_eye_position(self) -> None:
        """读配置摆好眼睛。**可重入**——设置页改了开关后再调一次即可生效，
        不用重启（用户反馈第 18 条：`eye.enabled` 原先只在启动时读一次，
        所以设置里怎么改都关不掉）。
        """
        from bll.config import load_ui_config

        cfg = (load_ui_config() or {}).get("eye") or {}
        if not cfg.get("enabled", True):
            self._eye.hush()
            self._eye.hide()
            # 眼睛关掉了，从它身上长出来的那两层也要收干净——尤其浮层，
            # 借着页面控件不还的话那一页就空着一块
            bubbles = getattr(self, "_bubbles", None)
            if bubbles is not None:
                bubbles.hide()
            dock = getattr(self, "_dock", None)
            if dock is not None:
                dock.close_dock()
            return
        offset = cfg.get("offset") or _EYE_DEFAULT_OFFSET
        try:
            margin = (int(offset[0]), int(offset[1]))
        except (TypeError, ValueError, IndexError):
            margin = tuple(_EYE_DEFAULT_OFFSET)
        self._eye.set_corner(str(cfg.get("corner") or _EYE_DEFAULT_CORNER), margin)
        self._eye.show()
        self._eye.raise_()

    def _on_eye_clicked(self) -> None:
        """点眼睛 = **在它头上冒四个泡**（2026-09-23 用户拍板）。再点一次收起来。"""
        if self._eye.isHidden():
            return
        # 判 isHidden 不判 isVisible：主窗口还没 show 的时候（自检、离屏用例）
        # 子控件的 isVisible 恒为假，拿它当「泡露着没有」会让这颗开关永远只会开
        if not self._bubbles.isHidden():
            self._bubbles.hide()
            return
        self._eye.hush()             # 引导气泡与四个泡不同时摆，会互相盖住
        self._bubbles.show_at(self._eye)

    def _on_bubble_picked(self, key: str) -> None:
        """点了某一个泡。前三个开小浮层，「工作台」回完整界面。"""
        if key == "workbench":
            self._footer.set_status(self.open_workbench())
            return
        # **那一页正摆在人眼前时不借**——借了他正看着的那一页当场空掉一块。
        title = getattr(self._pages.get(key), "page_title", key) or key
        if key in self._windows:
            said = (f"「{title}」正开在单独的窗口里，小页面用的是同一份东西，"
                    "两边摆不了。先关掉那扇窗再点这个泡。")
            self._bubbles.hide()
            self._footer.set_status(said)
            return
        if (key != "chat" and self.is_workspace_open()
                and self.current_page_key() == key):
            said = (f"你正开着「{title}」这一页，小页面用的就是这一页上的那几件东西。"
                    "眼前这一页更宽敞；要用小页面，先切到别的页面再点这个泡。")
            self._bubbles.hide()
            self._footer.set_status(said)
            return
        mode_before = self.chat_mode()
        said = self._dock.open_for(key, self._eye)
        # 对话页是**整页**借走的，右边那一格这会儿是个空壳：收起来、让工作区铺满
        if self._dock.current_key() == "chat":
            self._park_chat_column(mode_before)
        self._footer.set_status(said)

    def _park_chat_column(self, mode_before: str) -> None:
        """对话被浮层借走了：记下它原来摆在哪儿，右边那一格（空壳）收起来。"""
        if self._chat_docked_mode is None:
            self._chat_docked_mode = mode_before if mode_before != "dock" else "closed"
        self._work_cell.setVisible(True)
        self._chat_holder.setVisible(False)
        self._split.setSizes([self._split_total(), 0])
        self._content_header.set_chat_open(False)
        self._sidebar.set_current(self.current_page_key())
        # 面板头换成浮窗那一套：「收起」收的是浮窗、多一颗「在工作台打开」。
        # 不换的话它还是 panel 那一套，「收起」去收一个此刻本来就藏着的右栏——点了什么都不发生
        self._chat.set_host_mode("dock")

    def _unpark_chat_column(self) -> None:
        """浮层收了、对话还回来了：**只补对话那一格**，照它原来的样子摆回去。"""
        mode = self._chat_docked_mode
        self._chat_docked_mode = None
        if mode == "panel":
            self.open_ai_panel(focus=False)
        elif mode == "page":
            self.show_chat_page(focus=False)
        else:
            self._sync_chrome_state()

    def open_workbench(self) -> str:
        """收起浮层，回到完整的工作界面，停在现在这一页。**不做成开关**。"""
        self._dock.close_dock()
        self._bubbles.hide()
        key = self.current_page_key() or self._start_page
        return self._go(key)

    def _on_chat_collapse(self) -> None:
        """对话面板头的「收起」：借在浮窗里时收那扇浮窗（对话照借之前的样子还回来），否则收右栏。"""
        if self.chat_mode() == "dock":
            self._dock.close_dock()
            return
        self.hide_ai_panel()

    def _on_chat_open_full(self) -> None:
        """浮窗里对话面板头的「在工作台打开」：与浮窗标题栏那一颗走同一条路。"""
        if self.chat_mode() == "dock":
            self._dock.close_dock()
            self._on_dock_open_page("chat")

    def _on_dock_open_page(self, key: str) -> None:
        """小浮层上的「在工作台打开」。东西已经在 `close_dock` 里还回去了。"""
        self._bubbles.hide()
        if key == "chat":
            self._footer.set_status(self.open_ai_panel(focus=True))
            return
        self._footer.set_status(self._go(key))

    def _on_dock_closed(self) -> None:
        """浮层收起来了：对话页是整页借走的，把对话那一格按原样补回来。"""
        if self._chat_docked_mode is not None:
            self._unpark_chat_column()

    def _return_dock_for(self, key: str) -> None:
        """有人要去某一页：这一页的控件正被浮层借着的话，先还回去。"""
        dock = getattr(self, "_dock", None)
        if dock is not None and dock.current_key() == key:
            dock.close_dock()

    def _on_eye_menu(self, action: str) -> None:
        """眼睛右键菜单的动作。配置由壳层来存（控件不碰业务配置）。"""
        from bll.config import update_ui_config

        try:
            if action == "chat":
                # 右键里那条快捷方式：直接开小对话框。**已经开着就只把它抬到前面**
                if self._dock.current_key() == "chat":
                    self._dock.raise_()
                    self._focus_chat()
                    return
                self._on_bubble_picked("chat")
                return
            if action == "hide":
                update_ui_config(eye={"enabled": False})
                # **走 `_load_eye_position` 那一条**：它会连带把四个泡收掉、把浮层借走的控件还回去
                self._load_eye_position()
            elif action == "reset_tips":
                update_ui_config(eye={"seen": []})
                self._eye.say("好，各页的引导提示都会重新出现一次。")
        except OSError:
            # 存不下就如实说，不假装改成功（铁律 3）
            self._eye.say("这个设置没能存下来，重启后会恢复原样。")

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # 窗口窄了侧栏自动收成图标轨（得到那样）；人手收起的另记，不被这里覆盖
        sidebar = getattr(self, "_sidebar", None)
        if sidebar is not None:
            below = getattr(self, "_autofold_below", SIDEBAR_DEFAULT["autofold_below"])
            sidebar.set_auto_folded(self.width() < T.px(below))
        # 窗口缩小后眼睛不许跑到可视区外，否则再也点不着（气泡与四个泡跟着它走）
        eye = getattr(self, "_eye", None)
        if eye is not None:
            eye.reposition()
        dock = getattr(self, "_dock", None)
        if dock is not None:
            dock.reclamp()

    def _maybe_guide(self, page_key: str) -> None:
        """首次进入某页时冒个引导气泡（用户反馈第 5 条）。

        看过的页面记在 `eye.seen`，不重复啰嗦。**只在用户主动切页时冒**——AI 跳转时冒气泡会盖住它要给人
        看的东西。
        """
        eye = getattr(self, "_eye", None)
        if eye is None or eye.isHidden():
            return
        from bll.config import load_ui_config

        cfg = (load_ui_config() or {}).get("eye") or {}
        if not cfg.get("enabled", True):
            return
        if page_key in (cfg.get("seen") or []):
            return
        # 文案**从模板读**，不从用户 ui.yaml 读：用户那份是当初抄下来的旧文案，
        # 说的还是「格式页」「关于页」（2026-09-24 改版，见 bll/config.migrate_ui_config）
        from bll.config import load_ui_template

        tips = (load_ui_template().get("eye") or {}).get("tips") or {}
        tip = tips.get(page_key)
        if not tip or not str(tip).strip():
            return
        self._guiding_page = page_key
        eye.say(str(tip).strip(),
                actions=(("知道了", "ok"), ("别再提示", "never")))

    def _on_eye_action(self, action: str) -> None:
        page_key = getattr(self, "_guiding_page", "")
        if action == "never" and page_key:
            # 记下这页已看过，下次不再冒
            from bll.config import load_ui_config, update_ui_config

            cfg = (load_ui_config() or {}).get("eye") or {}
            seen = list(cfg.get("seen") or [])
            if page_key not in seen:
                seen.append(page_key)
            try:
                update_ui_config(eye={"seen": seen})
            except OSError:
                pass          # 存不下不该影响使用
        self._guiding_page = ""

    def set_eye_state(self, state: str) -> None:
        """AI 忙/闲/出错时换眼睛的状态色。对话页调它。"""
        eye = getattr(self, "_eye", None)
        if eye is not None:
            eye.set_state(state)

    # ------------------------------------------------------------ 主题

    def refresh_theme(self) -> None:
        """主题（深/浅、字号）改完之后调一次。

        QSS 与 QPalette 由 `reload_app_styles` 负责，但**画出来的东西 QSS 管不着**——侧栏的应用标、
        搜索框、头像，都要重画；单独开着的窗口一起刷。设置页改外观后走这个入口。
        """
        from ui.styles.loader import refresh_style_tree

        # 界面配置刚重载过：自动收侧栏的宽度也重读一次（resizeEvent 只用记下的数，复核 #42）
        self._load_autofold_below()
        self._sidebar.set_auto_folded(self.width() < T.px(self._autofold_below))
        self._sidebar.refresh_theme()
        refresh_style_tree(self)
        for win in self._windows.values():
            refresh_style_tree(win)

    # ------------------------------------------------------------ 阶段

    def _on_stage_changed(self) -> None:
        """某页改了会影响阶段完成度的数据 → 重算阶段并刷底栏。"""
        self._refresh_stages()
        self.refresh_footer_stats()

    def _refresh_stages(self) -> None:
        """从库里重算阶段状态。**只读**——界面永远不写阶段状态。

        读库失败时保持原样并不弹错：阶段角标是导航辅助，不该因为库暂时打不开就
        拦住整个界面（真打不开库时，页面自己会说人话）。
        """
        try:
            from bll.store import db
            from bll.workflow.stages import stage_states

            conn = db.connect()
        except OSError as exc:
            # 没登录时阶段角标会一直是空的、一个字不说（2026-09-15）。不拦主流程，
            # 但在底栏说一句（几秒后自动回到状态句），人知道角标为什么是空的
            footer = getattr(self, "_footer", None)
            if footer is not None:
                footer.notice(f"阶段状态读不出来：{exc}")
            return
        except Exception:  # noqa: BLE001 - 导航辅助失败不打断主流程
            return
        try:
            states = stage_states(conn)
        except Exception:  # noqa: BLE001
            return
        finally:
            conn.close()

        self._sidebar.set_states(states)
        self._stage_footer.set_states(states)

    # ------------------------------------------------------------ 文件补传上云

    #: 开窗之后隔多久开始补传（毫秒）。让界面先画完，别跟启动抢 IO。
    _SWEEP_DELAY_MS = 4000

    def start_blob_sweep(self) -> None:
        """把还没上云的文件本体补传到 OSS。跑在工作线程，不打扰人。

        为什么要在这儿兜一道（2026-09-12 用户「所有的文件没有都上传到 oss，导致 AI 读不了」）
        ----------------------------------------------------------------------------
        ERPF 自己导入的文件，在 `importer._upload_to_cloud` 那一步就传了——实查 85 份里
        75 份有 `oss_key`，这条路是通的。**漏的是绕过 ERPF 写库的那些**：插件
        erp-assistant 用 Node + mysql2 直连 `erpf_files`，文件放在若依那个公共读桶上，
        `src_path` 记的是一条 URL；ERPF 这边既没有本体也没有 `oss_key`，
        `blobs.ensure_local` 就只能回答「本机没有、云端也没有备份」，AI 自然读不了。
        这类行永远不会经过 ERPF 的导入口，只能定期扫一遍补上。

        三条口径：
        - **静悄悄**：没有待传的就什么都不说；传成了只记日志。**只有传不上去才在底栏报警**。
        - **不拦启动**：延后几秒、在工作线程里跑，失败只记一笔，绝不弹窗。
        - **只有真正启动那条路会调它**（`main.py` 里 `window.show()` 之后），自检、截图、
          离屏测试都碰不到。
        """
        if getattr(self, "_sweep_worker", None) is not None:
            return                      # 上一轮还在跑，这一轮跳过（别叠着传同一批）
        self._sweep_worker = _BlobSweepWorker(self)
        self._sweep_worker.done.connect(self._on_blob_sweep_done)
        self._sweep_worker.finished.connect(self._clear_sweep_worker)
        self._sweep_worker.start()
        self._arm_sweep_timer()

    #: 隔多久再扫一遍（毫秒）。开机扫一次不够：插件是随时往 `erpf_files` 里写的。
    _SWEEP_INTERVAL_MS = 30 * 60 * 1000

    def _arm_sweep_timer(self) -> None:
        """装一个只装一次的周期计时器。**发起权仍在 main.py**。"""
        if getattr(self, "_sweep_timer", None) is not None:
            return
        from PySide6.QtCore import QTimer

        timer = QTimer(self)            # 父对象是窗口：窗口一析构它跟着走，不会打在野指针上
        timer.setInterval(self._SWEEP_INTERVAL_MS)
        timer.timeout.connect(self.start_blob_sweep)
        timer.start()
        self._sweep_timer = timer

    def _clear_sweep_worker(self) -> None:
        self._sweep_worker = None

    def _on_blob_sweep_done(self, ok: int, bad: int, said: str, failed: str = "") -> None:
        if bad:
            # 传不上去要让人看见：AI 读不到文件的根因就在这儿
            self._footer.set_alarm(True, said)
        elif failed:
            # 这一轮没跑成（多半是没登录、连不上库）——同样要让人看见，别当「没有失败」清红
            self._footer.set_alarm(True, failed)
        elif ok:
            # **传成了要把红清掉**：原先只置不清，一次失败底栏红到重启（2026-09-15）
            self._footer.set_alarm(False)
            print(f"[main] {said}", file=__import__("sys").stderr, flush=True)
        else:
            self._footer.set_alarm(False)      # 没待传的也算「没有失败」

    # ------------------------------------------------------------ 身份与底栏

    def refresh_identity(self) -> None:
        """侧栏头像块刷一次。设置页登录/登出之后调它，免得人要重启才看得到变化。"""
        try:
            self._sidebar.refresh_identity()
        except Exception:  # noqa: BLE001 - 头像块刷不出来不该拦住主流程
            pass

    def refresh_footer_stats(self) -> None:
        """底栏统计。读不了库就**如实说为什么**，不弹窗、不保持原样。

        原先是 `except OSError: return`——连不上时底栏保持原样，于是开机那句写死的初始文字
        会一直挂着（2026-09-15 用户报「为什么一直显示数据库未连接」）。
        条上放 DbUnavailable 的**第一句**（句号前那截），全文进 tooltip，点一下直接去设置页；
        左边的状态句同步改成「公司数据库未连接」，不再一边写「系统运行正常」一边写连不上。
        """
        try:
            from bll.store import db, stores

            conn = db.connect()
        except OSError as exc:
            # DbUnavailable 的中文原因已经是人话（未登录 / 口令被换 / 连不上），直接摆出来
            said = str(exc).strip() or "连不上数据库"
            head = said.split("。", 1)[0].strip() or said
            self._footer.set_stats(f"公司数据库未连接：{head}（点这里去登录）",
                                   tooltip=said, problem=True)
            self._footer.set_status("公司数据库未连接")
            return
        try:
            self._footer.set_stats(stores.order_stats_text(conn))
            self._footer.set_status("系统运行正常")
        except Exception:  # noqa: BLE001 - 统计文案失败不该影响主流程
            pass
        finally:
            conn.close()

    def _on_footer_stats_clicked(self) -> None:
        """底栏那句「公司数据库未连接」被点了：直接去设置页「账号」那一组，别让人自己找。"""
        self._go("settings", {"focus": "account"})

    def set_footer_stats(self, text: str) -> None:
        self._footer.set_stats(text)

    def _confirm_exit(self) -> None:
        # QDialog 不是 QMessageBox（2026-09-24）：后者在 PySide2 + offscreen 上必段错误，
        # 退出确认从来没在 Win7 弹窗关里真 exec 过（doc 21 §4.4 第 8 处）
        from ui.widgets.confirm_dialog import ask

        if ask(self, "提示", "是否确认退出软件？", confirm_text="退出"):
            self.close()

    #: 退出时最多等 AI 请求与补传线程收尾多久（毫秒）。等不到就不再等——
    #: 线程只在分片之间检查中断标志，卡在一次 HTTP 上时拖不动它。
    #: 快速跳转收养来的查询线程**不用这个时限**，一直等到它停（见 closeEvent，复核 #29）。
    _CLOSE_WAIT_MS = 3000

    def closeEvent(self, event) -> None:  # noqa: N802
        """退出前把单独开着的窗口关掉、把在跑的工作线程收干净（快速跳转的查询、AI 请求、补传）。"""
        # 单独开着的页面窗口一起关（2026-09-24 对抗式复核 #17）：它们是 parent=None 的顶层窗，
        # 只要还有一扇开着，「最后一扇窗关了就退出」永远等不到——人点了「退出」、确认了，主窗口没了，
        # 进程却还在，那几扇窗也还在。PageWindow 关的时候会把页面还回栈里（`_return_page`）。
        for win in list(getattr(self, "_windows", {}).values()):
            try:
                win.close()
            except RuntimeError:
                pass
        # 周期补传的计时器也停掉：窗口都要没了，别再起一轮补传
        timer = getattr(self, "_sweep_timer", None)
        if timer is not None:
            timer.stop()
            self._sweep_timer = None
        # 快速跳转收养来的查询线程：**不设短时限，等到它自己停**（复核 #29）。它们卡在一次连库上时
        # 不看中断标志，3 秒等不完就丢下不管的话，进程退出时 Qt 析构一条还在跑的 QThread 直接
        # qFatal（0xC0000409）。它们已经从快速跳转那扇窗上摘下来、不挂任何 Qt 父对象，Python 这边
        # 的引用在 `_adopted_workers` 里攥着；上限由连库超时兜着（connect 8 秒、读 30 秒），不会等到天荒。
        for worker in list(getattr(self, "_adopted_workers", [])):
            try:
                if worker.isRunning():
                    worker.requestInterruption()
                    worker.wait()
            except RuntimeError:
                pass          # 已经被 Qt 释放了
        worker = getattr(self._chat, "_worker", None)
        if worker is not None and worker.isRunning():
            worker.requestInterruption()
            worker.wait(self._CLOSE_WAIT_MS)
        sweep = getattr(self, "_sweep_worker", None)
        if sweep is not None and sweep.isRunning():
            sweep.requestInterruption()
            sweep.wait(self._CLOSE_WAIT_MS)
        # 浮层借着的那几件先还回它们自己那一页去（同「关窗必须交还」那条）
        dock = getattr(self, "_dock", None)
        if dock is not None:
            dock.close_dock()
        eye = getattr(self, "_eye", None)
        if eye is not None:
            eye.hush()
        bubbles = getattr(self, "_bubbles", None)
        if bubbles is not None:
            bubbles.hide()      # 连带摘掉它装在 QApplication 上的那道事件过滤器
        super().closeEvent(event)

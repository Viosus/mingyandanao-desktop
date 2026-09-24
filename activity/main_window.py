"""应用外壳：顶部阶段条 + 常驻对话 + 阶段工作区 + 底栏。

v0.1 是「左侧栏并列八页」（改造自 D:\\GlassApp正式版）。v0.2 按用户 2026-08-28 的
第 1、9 条反馈重做——业务本身是线性的（接单→核对→图纸→报价→交付），并列的页面
让人「在板块间迷路」；对话是中枢而不是并列的一页，随时要能边看边问。

现在的结构：

    ┌──────────────────────────────────────────────┐
    │ 阶段条：接单 › 核对 › 图纸 › 报价 › 交付  更多 │
    ├───────────────┬──────────────────────────────┤
    │  对话（常驻）  │  当前阶段的工作区（页面栈）    │
    │  约 400px      │                              │
    │  可折叠        │                              │
    ├───────────────┴──────────────────────────────┤
    │ 阶段底栏：本阶段摘要 · 下一步 · 问 AI          │
    ├──────────────────────────────────────────────┤
    │ 底栏：库统计                                   │
    └──────────────────────────────────────────────┘

几条不能破的约定：
- **`_pages` 仍含 "chat"**，指向常驻对话面板本身。`main.py --selftest` 要遍历
  `_pages` 逐页 `_go()`，而对话不在页面栈里，所以 `_go("chat")` 走的是「展开并
  聚焦对话栏」这条路，不是切栈。
- **阶段状态只读**：`_refresh_stages()` 每次都重新从库里算（`bll.workflow.stages`），
  界面上任何点击都不会写它。AI 也不行。
- 工作线程收尾（AI 请求线程等）在 closeEvent 里等待完成。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QMainWindow,
    QMessageBox,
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
from activity.kb_activity import KbActivity
from activity.orders_activity import OrdersActivity
from activity.pricing_activity import PricingActivity
from activity.settings_activity import SettingsActivity
from bll.version import APP_NAME, APP_TITLE
from bll.widgets.theme import T
from ui.styles.loader import apply_message_box_style, set_theme_key
from ui.widgets.eye_assistant import EyeAssistant
from ui.widgets.footer_bar import FooterBar
from ui.widgets.header_bar import HeaderBar
from ui.widgets.stage_bar import StageBar
from ui.widgets.stage_footer import StageFooter

#: 对话栏的宽度范围。低于下限消息列会被压得没法读（实测 1280 窗口下加右栏会把
#: 消息列压到 614px），高于上限就把工作区挤没了。
_CHAT_MIN_W = 320
_CHAT_DEFAULT_W = 400
#: 眼睛的默认边距。y=96 是为了避开底部两条栏（阶段底栏 48 + 状态栏 36），
#: 否则它正好压在「系统运行正常」上。与 config/ui.example.yaml 保持一致
#: ——2026-08-29 之前代码里写的是 [16,16]，跟配置模板对不上。
_EYE_DEFAULT_OFFSET = (16, 96)
#: 默认吸附角。对话栏常驻左侧，左下角正好是输入框——眼睛压在
#: 「Enter 发送，Shift+Enter 换行」那行字上（2026-08-29 截图实见），所以默认放右下。
_EYE_DEFAULT_CORNER = "br"
# 2026-09-16 从 560 提到 600：格式页收窄之后最小宽度是 586，给 560 仍会让三栏互相压住
# （用户报「开启 ai 对话框的时候，格式界面的 ui 有重叠」）。**不要再往上提**——
# 1440 宽、索引栏开着的时候刨掉索引正好剩 1200，600/600 才守得住 v0.4 那条
# 「五五分」规则（tests/test_v041_layout.py 锁着）。空间不够时先挤对话栏（下限 320）。
_WORK_MIN_W = 600
#: 索引栏（第三栏）的宽度。**宽度真值只有这一份**——IndexPanel 自己不设宽。
_INDEX_DEFAULT_W = 240
_INDEX_MAX_W = 420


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
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        # 1280×800 放不下「对话 400 + 工作区」，v0.2 起默认放大到 1440×900
        self.resize(T.px(1440), T.px(900))
        # 窗口本身也要有下限：对话栏 320 + 工作区 640，再窄就没法两边都摆得下
        self.setMinimumWidth(T.px(_CHAT_MIN_W + _WORK_MIN_W + 24))

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._stage_bar = StageBar()
        self._stage_bar.stage_clicked.connect(self._on_stage_bar_click)
        self._stage_bar.page_requested.connect(self._on_nav)
        self._stage_bar.window_requested.connect(self._open_current_in_window)
        self._stage_bar.chat_toggled.connect(self._on_chat_toggled)
        self._stage_bar.index_toggled.connect(self._on_index_toggled)
        self._stage_bar.back_requested.connect(self._on_back)
        root.addWidget(self._stage_bar)

        self._header = HeaderBar()
        self._header.refresh_identity()
        root.addWidget(self._header)

        # ---- 主体：对话常驻在左，阶段工作区在右 ----
        self._split = QSplitter(Qt.Orientation.Horizontal)
        self._split.setChildrenCollapsible(True)      # 对话栏要能折起来
        self._split.setHandleWidth(1)

        self._chat = ChatActivity()
        self._chat.setMinimumWidth(_CHAT_MIN_W)
        # AI 发起的跳转要**同步拿回一句中文结果**回灌给模型（「已打开核对页并定位
        # 到 8 条错误」），而 navigate 是无返回值的信号——所以另挂一个回调位。
        self._chat.navigate_handler = self._go
        # 对话栏外面套一个空壳（2026-09-23）。**分栏里的三格从此一格都不许少**：
        # 眼睛那个小浮层要把对话页整页借走（`ui/widgets/eye_dock.py`），而本文件里
        # `is_chat_open()` / `show_chat()` / `toggle_chat()` / `toggle_index()` 全都
        # 按「分栏恰好三格」写着——真把对话页从分栏里摘走，`setSizes([…])` 的第一个数
        # 就落到索引栏头上，索引会被莫名唤出（v0.4 第 1 条那次事故的翻版）。
        # 套上空壳之后借走的是壳里那一页，分栏结构一动不动。
        self._chat_holder = QWidget()
        chat_holder_col = QVBoxLayout(self._chat_holder)
        chat_holder_col.setContentsMargins(0, 0, 0, 0)
        chat_holder_col.addWidget(self._chat)
        self._split.addWidget(self._chat_holder)

        # 中间栏：常用功能与索引（用户反馈第 6 条「展开的时候夹在 ai 会话界面
        # 和功能界面中间」）。默认收起，阶段条上的「索引」按钮展开。
        from ui.widgets.index_panel import IndexPanel

        self._index = IndexPanel()
        self._index.setMaximumWidth(T.px(_INDEX_MAX_W))
        self._index.navigate.connect(self._on_page_navigate)
        self._index.ask.connect(self._ask_ai)
        self._split.addWidget(self._index)
        # 收起 = hide()（2026-08-30 修，用户反馈 v0.4 第 1 条）：只留宽 0 的话，
        # 它两侧的两根 handle 会重叠在会话栏右缘（实测 398/399px），用户拖
        # 「会话栏的分隔条」实际拖的是索引——索引被莫名唤出。hide 掉，多余的
        # 那根 handle 就彻底消失。展开时**必须先 show() 再 setSizes**：
        # 隐藏的 splitter 子控件宽度恒为 0，先 setSizes 会白写。
        self._index.hide()

        self._stack = QStackedWidget()
        self._stack.setMinimumWidth(_WORK_MIN_W)
        self._split.addWidget(self._stack)
        self._split.setStretchFactor(0, 0)            # 对话栏不跟着窗口长
        self._split.setStretchFactor(1, 0)            # 索引栏也不跟着长
        self._split.setStretchFactor(2, 1)
        self._split.setSizes([T.px(_CHAT_DEFAULT_W), 0, T.px(900)])
        #: 折叠前的对话栏宽度，展开时照原样还原（P2 接设置页后存进 ui.yaml）
        self._chat_width = T.px(_CHAT_DEFAULT_W)
        #: 折叠前的索引栏宽度
        self._index_width = T.px(_INDEX_DEFAULT_W)
        root.addWidget(self._split, stretch=1)

        # 页面表。"chat" 指向常驻面板（不在栈里），其余进栈。
        #: 被拎到单独窗口里的页面（2026-09-16 双开窗口）：key → PageWindow
        self._windows: dict = {}
        self._pages: dict[str, QWidget] = {
            "chat": self._chat,
            "orders": OrdersActivity(),
            "format": FormatActivity(),
            "check": CheckActivity(),
            # 「图纸」页 2026-09-05 裁掉（用户：格式与图纸本是一个功能——把各种格式的
            # 表格和图纸转成 Excel 与 CAD，格式页已覆盖；读图/CAD 通道等底层能力保留）
            "pricing": PricingActivity(),
            "deliver": DeliverActivity(),
            "excel": ExcelActivity(),
            "form": FormActivity(),
            "dict": DictActivity(),
            "kb": KbActivity(),
            "settings": SettingsActivity(),
            "about": AboutActivity(),
        }
        for key, page in self._pages.items():
            if key != "chat":
                self._stack.addWidget(page)
            # 页面 → 壳层的反向通道（页面之间不互相持有引用）
            page.navigate.connect(self._on_page_navigate)
            page.stage_changed.connect(self._on_stage_changed)
            # 壳层 → 页面：「当前单」由接单页的检索栏决定，其他页（格式页存料单）经壳层问它
            if hasattr(page, "context_provider"):
                page.context_provider = self.order_context
            # 表格右键的「问 AI」（用户反馈第 7 条）：填进输入框，不自动发送
            page.ask_ai.connect(self._ask_ai)

        # 跳转历史（供「返回」用；上限防无限增长）
        self._history: list[tuple[str, dict | None]] = []
        # 「返回」的快捷键 Alt+左（与浏览器一致；按钮在阶段条上，两者都走 _on_back）。
        # 2026-09-07 之前 go_back() 没有任何入口——机制建了、门没开。
        from PySide6.QtGui import QKeySequence, QShortcut

        self._back_shortcut = QShortcut(QKeySequence("Alt+Left"), self)
        self._back_shortcut.activated.connect(self._on_back)

        self._stage_footer = StageFooter()
        self._stage_footer.navigate.connect(self._on_page_navigate)
        self._stage_footer.ask_ai.connect(self._ask_ai)
        root.addWidget(self._stage_footer)

        self._footer = FooterBar()
        self._footer.stats_clicked.connect(self._on_footer_stats_clicked)
        root.addWidget(self._footer)

        # 眼睛助手：**中央控件的无布局子控件**，靠 raise_() 浮在最上层。
        # 放进布局的话 move() 会被下一次布局复位（v0.1 就是这么被钉死在侧栏里的）。
        self._eye = EyeAssistant(central)
        self._eye.clicked.connect(self._on_eye_clicked)
        self._eye.bubble_action.connect(self._on_eye_action)
        self._eye.menu_action.connect(self._on_eye_menu)

        # 点眼睛冒出来的那四个泡，以及泡点开之后的小浮层（2026-09-23 用户拍板）。
        # 两个都是**中央控件的无布局子控件**，与眼睛同一个爹——挂在眼睛身上会被它那个
        # 圆形遮罩裁掉（`EyeAssistant._apply_mask`），做成顶层窗又会进任务栏、不跟着主窗口走。
        from ui.widgets.eye_bubbles import EyeBubbleMenu
        from ui.widgets.eye_dock import EyeDock

        #: 对话页被浮层整页借走之前，分栏是什么比例（还回去时照原样摆回来）
        self._chat_docked_sizes: list | None = None
        self._bubbles = EyeBubbleMenu(central)
        self._bubbles.picked.connect(self._on_bubble_picked)
        self._bubbles.hide()
        self._eye.attach_popup(self._bubbles)
        self._dock = EyeDock(lambda key: self._pages.get(key), central)
        self._dock.open_page.connect(self._on_dock_open_page)
        self._dock.closed.connect(self._on_dock_closed)

        self._load_eye_position()

        self._stage_bar.set_chat_open(True)
        self._refresh_stages()
        # 启动 = 对话独占（用户反馈 v0.4 第 3 条：「一打开就进订单界面非常杂乱，
        # 最好一进应用是全屏的会话界面」，2026-08-30 拍板：对话独占 + 阶段条保留）。
        # 工作区折到 0；点阶段条/索引/AI 跳转的瞬间由 _go() 自动展开。
        self._split.setSizes([self.width(), 0, 0])
        put = getattr(self._chat, "focus_input", None)
        if callable(put):
            put()

        #: 补传上云的工作线程（由 `main.py` 在真正启动那条路上择时发起，见 start_blob_sweep）
        self._sweep_worker: _BlobSweepWorker | None = None
        #: 周期补传的计时器（第一轮扫过之后才装，见 _arm_sweep_timer）
        self._sweep_timer = None

    # ------------------------------------------------------------ 导航

    def _on_nav(self, key: str) -> None:
        if key == "exit":
            self._confirm_exit()
            return
        self._go(key)
        self._maybe_guide(key)

    def _on_stage_bar_click(self, page_key: str) -> None:
        """用户点阶段标签——这是主动切页，可以冒引导气泡。"""
        self._go(page_key)
        self._maybe_guide(page_key)

    _HISTORY_MAX = 20

    def is_workspace_open(self) -> bool:
        sizes = self._split.sizes()
        return len(sizes) > 2 and sizes[2] > 0

    def show_workspace(self) -> None:
        """展开右侧工作区。**与会话五五分**（v0.4.1 用户拍板：
        「开启任何界面以后自动把其和会话界面五五分」）。

        对话收着时不动对话（工作区独占）；索引开着就把它的宽度先刨掉再对半分。
        """
        if self.is_workspace_open():
            return
        total = sum(self._split.sizes()) or self.width()
        mid = self._split.sizes()[1] if self.is_index_open() else 0
        if not self.is_chat_open():
            self._split.setSizes([0, mid, total - mid])
            return
        half = (total - mid) // 2
        self._split.setSizes([half, mid, total - mid - half])
        self._stage_bar.set_chat_open(True)

    def _go(self, key: str, params: dict | None = None) -> str:
        """切到某页，可带参数。返回中文结果（AI 跳转时会把它回灌给模型）。

        `params` 缺省为 None，所以 `_go(key)` 的旧调用（含 main.py 的自检循环）
        一字不用改。
        """
        page = self._pages.get(key)
        if page is None:
            return f"没有叫「{key}」的页面"

        # 这一页的控件正被眼睛那个小浮层借着：先还回去，否则切过去看到的是缺了几块的页面
        self._return_dock_for(key)

        # 这一页正被拎在单独窗口里（2026-09-16 的双开窗口）：把那扇窗抬到前面，
        # **别去动页面栈**——页面控件此刻不在栈里，setCurrentWidget 会切到一块空白
        win = self._windows.get(key)
        if win is not None:
            win.showNormal()
            win.raise_()
            win.activateWindow()
            title = getattr(page, "page_title", key) or key
            if params and hasattr(page, "on_enter"):
                said = page.on_enter(params)
                if isinstance(said, str) and said:
                    return said
            return f"「{title}」正开在单独的窗口里，已经把那扇窗提到前面"

        # 启动态是对话独占（工作区宽 0）；去任何工作页的瞬间先把工作区展开，
        # 否则页面切了用户却什么都看不见（v0.4 第 3 条）
        if key != "chat":
            self.show_workspace()

        # 对话不在页面栈里（它常驻左侧），"切到对话" = 展开并聚焦
        if key == "chat":
            self.show_chat(focus=True)
            if params:
                said = self._chat.on_enter(params)
                if isinstance(said, str) and said:
                    return said
            return "已展开对话栏"

        current = self._stack.currentWidget()
        if current is not None and current is not page:
            self._history.append((self._page_key_of(current), None))
            del self._history[:-self._HISTORY_MAX]
            if hasattr(current, "on_leave"):
                current.on_leave()

        self._stack.setCurrentWidget(page)
        self._stage_bar.set_active_page(key)
        self._stage_bar.set_back_enabled(bool(self._history))
        # 整窗 accent 跟着当前阶段走（订单绿 / 核对橙 / 图纸紫）
        set_theme_key(self, self._stage_bar.theme_for(key))

        fallback = f"已打开「{getattr(page, 'page_title', key) or key}」页"
        if hasattr(page, "on_enter"):
            # 参数只由 on_enter 消化一次；这里绝不再调 apply_params
            # （2026-08-28：两处各调一次，有副作用的动作会执行两遍）
            said = page.on_enter(params)
            return said if isinstance(said, str) and said else fallback
        return fallback

    # ---------------------------------------------------------------- 双开窗口
    #
    # 2026-09-16 用户：「现在没法左边开接单界面，右边开格式界面，于是没法直接拖文件进去，
    # 这个 erpf 理应支持除了 ai 会话之外的双开窗口」。

    def _open_current_in_window(self) -> None:
        """阶段条「更多」里那一条：把**现在这一页**开到单独的窗口。"""
        key = self._page_key_of(self._stack.currentWidget())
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
            return "对话栏本来就常驻在左边，不用另开窗口。"
        # 正被小浮层借着的那几件先还回去，否则搬到新窗口里的是一页缺了几块的东西
        self._return_dock_for(key)
        win = self._windows.get(key)
        if win is not None:
            win.showNormal()
            win.raise_()
            win.activateWindow()
            return f"「{getattr(page, 'page_title', key) or key}」已经开在单独的窗口里了。"

        from ui.widgets.page_window import PageWindow

        title = getattr(page, "page_title", key) or key
        if self._stack.indexOf(page) >= 0:
            self._stack.removeWidget(page)
        win = PageWindow(key, page, f"{APP_NAME} · {title}", self._return_page)
        self._windows[key] = win
        win.resize(max(self.width() - T.px(120), T.px(900)), max(self.height() - T.px(80), T.px(600)))
        win.show()
        win.raise_()
        # 主窗口这会儿正停在那一页上的话，栈里已经空了一格——切去别处，别让人对着空白发愣
        if self._stack.count() and self._stack.currentWidget() is None:
            self._go("orders")
        self._stage_bar.set_active_page(self._page_key_of(self._stack.currentWidget()))
        return (f"「{title}」已经开到单独的窗口里，可以和主窗口并排摆着用；"
                "关掉那扇窗它就回到主窗口。")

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
        """接单页当前锁定的单：{order_id, order_no, doc_no, customer, project}。
        格式页「存为本单料单」、「从本单文件里选」靠它——页面之间不互相引用，经壳层转一手。"""
        orders = self._pages.get("orders")
        getter = getattr(orders, "current_order_context", None)
        return dict(getter() or {}) if callable(getter) else {}

    def _page_key_of(self, widget) -> str:
        for key, page in self._pages.items():
            if page is widget:
                return key
        return ""

    def _on_page_navigate(self, key: str, params) -> None:
        """页面请求跳转（PageActivity.navigate 的接收端）。"""
        self._go(key, params if isinstance(params, dict) else None)

    def go_back(self) -> bool:
        """回到上一页。没有历史时返回 False。"""
        while self._history:
            key, params = self._history.pop()
            if key and key in self._pages and key != "chat":
                # 直接切，不再压历史（否则会在两页之间来回弹）
                page = self._pages[key]
                current = self._stack.currentWidget()
                if current is not None and hasattr(current, "on_leave"):
                    current.on_leave()
                self._stack.setCurrentWidget(page)
                self._stage_bar.set_active_page(key)
                set_theme_key(self, self._stage_bar.theme_for(key))
                if hasattr(page, "on_enter"):
                    page.on_enter(params)
                self._stage_bar.set_back_enabled(bool(self._history))
                return True
        self._stage_bar.set_back_enabled(False)
        return False

    def _on_back(self) -> None:
        """阶段条「返回」按钮 / Alt+左：回上一页；没有可回的页就在底栏说一声，不静默。

        走 `notice`（几秒钟的一句话）而不是 `set_alarm(False, …)`：后者会把补传上云失败的
        报警文字整个盖掉，人就再也看不到「哪几份没传上去」（2026-09-15 查底栏时发现）。
        """
        if not self.go_back():
            self._footer.notice("没有可返回的上一页")

    # ------------------------------------------------------------ 对话栏

    def is_chat_open(self) -> bool:
        """对话栏是否展开着。

        **判 0 而不是判「小于最小宽度」**：QSplitter 折叠时给的恰好是 0，而正常
        展开的宽度在窄窗口下会被按比例压到最小宽度以下（实测 319px），拿阈值判
        会把「正常但窄」误当成「已折叠」，于是折叠键第一下没反应（2026-08-28）。
        """
        sizes = self._split.sizes()
        return bool(sizes) and sizes[0] > 0

    def show_chat(self, *, focus: bool = False) -> None:
        """展开对话栏（已展开则只聚焦，不改宽度）。

        v0.4.1 语义：**会话展开时优先级最高**——工作区没开就让对话独占全宽；
        工作区开着就与它五五分。绝不把收起前的旧宽度（也就是「老界面」）还原
        回来，索引更不许被顺手唤出（它只听自己的按钮）。
        """
        # 对话页正被浮层借着的话，这里要展开的是个空壳——先把它还回来
        self._return_dock_for("chat")
        if not self.is_chat_open():
            sizes = self._split.sizes()
            total = sum(sizes) or self.width()
            mid = sizes[1] if self.is_index_open() else 0
            if not self.is_workspace_open():
                self._split.setSizes([total - mid, mid, 0])
            else:
                half = (total - mid) // 2
                self._split.setSizes([half, mid, total - mid - half])
            self._stage_bar.set_chat_open(True)
        if focus:
            # 焦点要落到输入框本身，不是容器（见 ChatActivity.focus_input）
            put = getattr(self._chat, "focus_input", None)
            if callable(put):
                put()
            else:
                self._chat.setFocus()

    def toggle_chat(self) -> bool:
        """折叠/展开对话栏。返回展开后的状态。

        对话独占态（工作区宽 0）下点「收起对话」：先把工作区展开再收对话，
        不然收完就是一整屏空白。展开走 show_chat 的 v0.4.1 语义
        （工作区没开→对话独占；开着→五五分），**不还原收起前的旧宽度**。
        """
        if self._dock.current_key() == "chat":
            # 对话正浮在小页面里，阶段条上那颗键此刻写的是「展开对话」——**把它还回来就是展开**。
            # 照常往下走会立刻再折一次（还回来时分栏恢复成开着的），
            # 于是人点了「展开对话」，对话反而整个不见了。
            self._return_dock_for("chat")
            if not self.is_chat_open():
                self.show_chat()
            self._stage_bar.set_chat_open(True)
            return True
        if self.is_chat_open() and not self.is_workspace_open():
            self.show_workspace()
        if self.is_chat_open():
            sizes = self._split.sizes()
            mid = sizes[1] if self.is_index_open() else 0
            rest = (sum(sizes) or self.width()) - mid
            self._split.setSizes([0, mid, rest])
            open_now = False
        else:
            self.show_chat()
            open_now = True
        self._stage_bar.set_chat_open(open_now)
        return open_now

    def _on_chat_toggled(self) -> None:
        """阶段条上那枚按钮（用户反馈第 3 条）。"""
        self.toggle_chat()

    # ------------------------------------------------------------ 索引栏（第 6 条）

    def is_index_open(self) -> bool:
        """索引栏开没开。收起态是 hide()（见构造处注释），先判可见性。"""
        sizes = self._split.sizes()
        return self._index.isVisible() and len(sizes) > 2 and sizes[1] > 0

    def toggle_index(self) -> bool:
        """折叠/展开中间的索引栏。返回展开后的状态。"""
        sizes = self._split.sizes()
        total = sum(sizes) or self.width()
        if self.is_index_open():
            self._index_width = sizes[1]
            self._index.hide()          # handle 随之消失，分隔条不再劫持拖动
            self._split.setSizes([sizes[0], 0, total - sizes[0]])
            self._stage_bar.set_index_open(False)
            return False
        w = self._index_width or T.px(_INDEX_DEFAULT_W)
        # 工作区保持现状：收着就继续收着（对话独占时开索引 = 从对话让出宽度），
        # 开着就从两边按比例让
        work = sizes[2] if sizes[2] > 0 else 0
        chat = max(0, total - w - work) if sizes[0] > 0 else 0
        if work > 0 and chat == 0 and sizes[0] == 0:
            work = total - w
        self._index.show()              # 必须先 show 再 setSizes，反了 setSizes 白写
        self._split.setSizes([chat, w, max(work, total - chat - w)])
        self._index.refresh()          # 展开那一刻刷新，不然显示的是建窗时的旧数据
        self._stage_bar.set_index_open(True)
        return True

    def _on_index_toggled(self) -> None:
        self.toggle_index()

    def _ask_ai(self, question: str) -> None:
        """把一句话丢进对话栏的输入框（不自动发送——发不发由用户决定）。"""
        if getattr(self, "_dock", None) is not None and self._dock.current_key() == "chat":
            # 对话正浮在小页面里：就填在那儿，别把人正用着的浮层收掉再展开左边那一栏
            self._dock.raise_()
            prefill = getattr(self._chat, "prefill_input", None)
            if callable(prefill):
                prefill(question)
            return
        self.show_chat(focus=True)
        prefill = getattr(self._chat, "prefill_input", None)
        if callable(prefill):
            prefill(question)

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
        """点眼睛 = **在它头上冒四个泡**（2026-09-23 用户拍板）。

        原话：「单击它的时候它头上会冒出四个泡，对话、格式、核对、工作台，点击就可以使用功能。」
        在此之前这里接的是「展开对话栏并把光标放进输入框」——而 v0.2 起对话栏常驻展开，
        那一下多半只换来一句气泡话。现在它是这四样功能的入口；再点一次收起来。
        """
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
        # 两种情形：拎在单独的窗口里，或者工作区正停在这一页上。
        # （同 `page_window` 那条「一次只能有一份，搬家不是新建」；
        #  2026-09-23 对抗式复核实跑逮到，两半都逮到了。）
        title = getattr(self._pages.get(key), "page_title", key) or key
        if key in self._windows:
            said = (f"「{title}」正开在单独的窗口里，小页面用的是同一份东西，"
                    "两边摆不了。先关掉那扇窗再点这个泡。")
            self._bubbles.hide()
            self._footer.set_status(said)
            return
        if (key != "chat" and self.is_workspace_open()
                and self._page_key_of(self._stack.currentWidget()) == key):
            said = (f"你正开着「{title}」这一页，小页面用的就是这一页上的那几件东西。"
                    "眼前这一页更宽敞；要用小页面，先切到别的页面再点这个泡。")
            self._bubbles.hide()
            self._footer.set_status(said)
            return
        said = self._dock.open_for(key, self._eye)
        # 对话页是**整页**借走的，左边那一栏这会儿是个空壳：把它折起来、让工作区铺满。
        # 不折的话人对着一整片空白，而他要的对话正浮在上面（截图上看就是「对话没了」）。
        if self._dock.current_key() == "chat":
            if self._chat_docked_sizes is None:
                self._chat_docked_sizes = list(self._split.sizes())
            sizes = self._split.sizes()
            self._split.setSizes([0, sizes[1], sum(sizes) - sizes[1]])
            self._stage_bar.set_chat_open(False)
        self._footer.set_status(said)

    def open_workbench(self) -> str:
        """收起浮层，回到完整的工作界面，停在现在这一页。

        **不做成开关**：同一颗泡有时候把工作区收掉的话，就成了「点了以后东西没了」。
        """
        self._dock.close_dock()
        self._bubbles.hide()
        key = self._page_key_of(self._stack.currentWidget()) or "orders"
        return self._go(key)

    def _on_dock_open_page(self, key: str) -> None:
        """小浮层上的「在工作台打开」。东西已经在 `close_dock` 里还回去了。"""
        self._bubbles.hide()
        self._footer.set_status(self._go(key))

    def _on_dock_closed(self) -> None:
        """浮层收起来了：对话页是整页借走的，把对话那一格补回来。

        **只补对话那一格，别把整份旧尺寸灌回去**（2026-09-23 对抗式复核实跑逮到）：
        浮着的那段时间里人可能开了索引栏、拖过分隔条，整份灌回去会把这些静默抹掉
        ——实测索引栏被收掉、而阶段条那颗键还写着「收起索引」。
        索引宽与工作区宽一律**按现在这一刻算**，同 `_Loan.give_back` 里
        「藏没藏按现在这一刻算」是一条口径。
        """
        want = self._chat_docked_sizes
        if want is None:
            return
        self._chat_docked_sizes = None
        sizes = self._split.sizes()
        total = sum(sizes) or self.width()
        mid = sizes[1]
        chat = max(0, min(int(want[0]), max(0, total - mid)))
        self._split.setSizes([chat, mid, max(0, total - mid - chat)])
        self._stage_bar.set_chat_open(chat > 0)

    def _return_dock_for(self, key: str) -> None:
        """有人要去某一页：这一页的控件正被浮层借着的话，先还回去。

        少了这一步，那一页上就会空着一块——人会以为功能没了（同 `page_window`
        那条「关窗必须把页面还回去」）。
        """
        dock = getattr(self, "_dock", None)
        if dock is not None and dock.current_key() == key:
            dock.close_dock()

    def _on_eye_menu(self, action: str) -> None:
        """眼睛右键菜单的动作。配置由壳层来存（控件不碰业务配置）。"""
        from bll.config import update_ui_config

        try:
            if action == "chat":
                # 右键里那条快捷方式：直接开小对话框（与点泡走的是同一条路）。
                # **已经开着就只把它抬到前面**——那一条写的是「打开」，
                # 顺手当成开关的话，按了「打开」反而把它关掉了。
                if self._dock.current_key() == "chat":
                    self._dock.raise_()
                    put = getattr(self._chat, "focus_input", None)
                    if callable(put):
                        put()
                    return
                self._on_bubble_picked("chat")
                return
            if action == "hide":
                update_ui_config(eye={"enabled": False})
                # **走 `_load_eye_position` 那一条，别在这儿自己藏一遍**：
                # 它会连带把四个泡收掉、把浮层借走的控件还回去。
                # 自己只写 `hide()` 的话，眼睛没了而浮层还浮着，
                # 那一页也一直缺着几块（2026-09-23 对抗式复核实跑逮到）。
                self._load_eye_position()
            elif action == "reset_tips":
                update_ui_config(eye={"seen": []})
                self._eye.say("好，各页的引导提示都会重新出现一次。")
        except OSError:
            # 存不下就如实说，不假装改成功（铁律 3）
            self._eye.say("这个设置没能存下来，重启后会恢复原样。")

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # 窗口缩小后眼睛不许跑到可视区外，否则再也点不着（气泡与四个泡跟着它走）
        eye = getattr(self, "_eye", None)
        if eye is not None:
            eye.reposition()
        # 浮层不跟着眼睛走（它是个要打字、要放文件的小页面，跟着跳会晃），
        # 但**必须跟着窗口重算大小并钳回可视区**——窗口缩到比它还小时，跑到窗外的
        # 那一半里可能正好是「确认转换」
        dock = getattr(self, "_dock", None)
        if dock is not None:
            dock.reclamp()

    def _maybe_guide(self, page_key: str) -> None:
        """首次进入某页时冒个引导气泡（用户反馈第 5 条）。

        文案在 `config/ui.yaml` 的 `eye.tips` 里，看过的页面记在 `eye.seen`，
        不重复啰嗦。**只在用户主动切页时冒**——AI 跳转时冒气泡会盖住它要给人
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
        tip = (cfg.get("tips") or {}).get(page_key)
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

        QSS 与 QPalette 由 `reload_app_styles` 负责，但**图片资产 QSS 管不着**——
        logo 有深底白字与浅底深字两个变体，不在这里换的话浅色主题下「DECISION」
        字样几乎看不见（2026-08-28 截图实见）。设置页改外观后走这个入口。
        """
        from ui.styles.loader import refresh_style_tree

        self._stage_bar.refresh_logo()
        refresh_style_tree(self)

    # ------------------------------------------------------------ 阶段

    def _on_stage_changed(self) -> None:
        """某页改了会影响阶段完成度的数据 → 重算阶段并刷底栏。"""
        self._refresh_stages()
        self.refresh_footer_stats()

    def _refresh_stages(self) -> None:
        if getattr(self, "_index", None) is not None and self.is_index_open():
            self._index.refresh()
        """从库里重算阶段状态。**只读**——界面永远不写阶段状态。

        读库失败时保持原样并不弹错：阶段条是导航辅助，不该因为库暂时打不开就
        拦住整个界面（真打不开库时，页面自己会说人话）。
        """
        try:
            from bll.store import db
            from bll.workflow.stages import stage_states

            conn = db.connect()
        except OSError as exc:
            # 没登录时阶段条会一直停在初始状态、一个字不说（2026-09-15）。不拦主流程，
            # 但在底栏说一句（几秒后自动回到状态句），人知道阶段条为什么是空的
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

        self._stage_bar.set_states(states)
        self._stage_footer.set_states(states)
        current = self._stack.currentWidget()
        if current is not None:
            self._stage_bar.set_active_page(self._page_key_of(current))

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

        `blobs.upload_pending` 这个函数早就写好了，但**全仓零调用**（同 CLAUDE.md 记的
        `run_checks` 那次：函数在、没人调、于是功能等于不存在）。这里就是它的调用点。

        三条口径：
        - **静悄悄**：没有待传的就什么都不说；传成了只记日志。**只有传不上去才在底栏报警**
          ——每次开机弹一句「已上传 0 份」是噪声。
        - **不拦启动**：延后几秒、在工作线程里跑，失败只记一笔，绝不弹窗。
        - **只有真正启动那条路会调它**（`main.py` 里 `window.show()` 之后），自检、截图、
          离屏测试都碰不到。第一版把计时器埋在 `__init__` 里，结果离屏测试建完窗口就析构、
          几秒后回调打在已经拆掉的 C++ 对象上，**整个 pytest 进程 access violation**
          （2026-09-12 当场踩到）。建窗口不该有这种副作用——发起的时机归 main。
        """
        if getattr(self, "_sweep_worker", None) is not None:
            return                      # 上一轮还在跑，这一轮跳过（别叠着传同一批）
        self._sweep_worker = _BlobSweepWorker(self)
        self._sweep_worker.done.connect(self._on_blob_sweep_done)
        self._sweep_worker.finished.connect(self._clear_sweep_worker)
        self._sweep_worker.start()
        self._arm_sweep_timer()

    #: 隔多久再扫一遍（毫秒）。开机扫一次不够：插件是随时往 `erpf_files` 里写的，
    #: 而运营的机器一开就是一整天——只在开机扫，当天回传的件要等到明天才进私有桶。
    _SWEEP_INTERVAL_MS = 30 * 60 * 1000

    def _arm_sweep_timer(self) -> None:
        """装一个只装一次的周期计时器。**发起权仍在 main.py**——这里只在真的扫过一轮之后
        才装，所以自检 / 离屏测试照旧碰不到它（那次 access violation 的教训，见上面 docstring）。
        """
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
            # **传成了要把红清掉**：原先只置不清，一次失败底栏红到重启，而计时器每半小时
            # 再跑一次、失败原因早变了它还挂着最初那句（2026-09-15 用户报「一直有红色提示」）
            self._footer.set_alarm(False)
            print(f"[main] {said}", file=__import__("sys").stderr, flush=True)
        else:
            self._footer.set_alarm(False)      # 没待传的也算「没有失败」

    # ------------------------------------------------------------ 底栏

    def refresh_identity(self) -> None:
        """顶栏身份刷一次。设置页登录/登出之后调它，免得人要重启才看得到变化。"""
        try:
            self._header.refresh_identity()
        except Exception:  # noqa: BLE001 - 顶栏刷不出来不该拦住主流程
            pass

    def refresh_footer_stats(self) -> None:
        """底栏统计。读不了库就**如实说为什么**，不弹窗、不保持原样。

        原先是 `except OSError: return`——连不上时底栏保持原样，于是开机那句写死的初始文字
        会一直挂着（2026-09-15 用户报「为什么一直显示数据库未连接」）。「保持原样」在这里
        等于「让上一句话继续代表现在的状态」，而那句话可能从来没对过。

        第二轮（同日用户报「这个提示一直没正确显示」）：原先把 DbUnavailable 那句 58 字
        截成 38 字加「…」——「…到设置页「账号与权…」，指路那半截正好被切掉，人看了只知道
        连不上、不知道该去哪。现在条上放**第一句**（句号前那截，通常十几个字），全文进
        tooltip，点一下直接去设置页；左边的状态句同步改成「公司数据库未连接」，
        不再一边写「系统运行正常」一边写连不上。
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
        box = QMessageBox(self)
        box.setWindowTitle("提示")
        box.setText("是否确认退出软件？")
        box.setStandardButtons(
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok
        )
        box.button(QMessageBox.StandardButton.Ok).setText("确认")
        box.button(QMessageBox.StandardButton.Cancel).setText("取消")
        apply_message_box_style(box)
        if box.exec() == QMessageBox.StandardButton.Ok:
            self.close()

    #: 退出时最多等工作线程收尾多久（毫秒）。等不到就不再等——
    #: 线程只在分片之间检查中断标志，卡在一次 HTTP 上时拖不动它。
    _CLOSE_WAIT_MS = 3000

    def closeEvent(self, event) -> None:  # noqa: N802
        """退出前把在跑的工作线程收干净。

        本模块的注释从 v0.2 起就写着「工作线程收尾在 closeEvent 里等待完成」，
        但**这个方法一直不存在**（2026-08-29 查出来的）。没有它，退出时 worker
        还在跑就会被析构，Qt 会打印 QThread: Destroyed while thread is still
        running，运气不好直接崩。
        """
        worker = getattr(self._chat, "_worker", None)
        if worker is not None and worker.isRunning():
            worker.requestInterruption()
            worker.wait(self._CLOSE_WAIT_MS)
        sweep = getattr(self, "_sweep_worker", None)
        if sweep is not None and sweep.isRunning():
            sweep.requestInterruption()
            sweep.wait(self._CLOSE_WAIT_MS)
        # 浮层借着的那几件先还回它们自己那一页去：拆窗口的顺序由 Qt 定，
        # 借着不还的话，析构时那几件的爹与页面对不上（同「关窗必须交还」那条）
        dock = getattr(self, "_dock", None)
        if dock is not None:
            dock.close_dock()
        eye = getattr(self, "_eye", None)
        if eye is not None:
            eye.hush()          # 气泡是 central 的子控件，别留到窗口拆完之后
        bubbles = getattr(self, "_bubbles", None)
        if bubbles is not None:
            bubbles.hide()      # 连带摘掉它装在 QApplication 上的那道事件过滤器
        super().closeEvent(event)

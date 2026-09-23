"""顶部阶段条：把线性的业务流程画出来。

定位（2026-08-28 用户反馈第 1、9 条）：v0.1 的左侧栏把八个页面并排列着，看不出
先后关系，用户「会在板块间迷路」。用户点名参考达芬奇——它把 Media→Cut→Edit→
Color→Deliver 按制作顺序横排在顶部，你永远知道自己在第几步、下一步是什么。

这里照同一个思路：**接单 → 核对 → 图纸 → 报价 → 交付** 横排在顶，每步带状态与
纯文字角标（「8 个错误」「46/48」）。辅助模块（词典、记录、设置、关于、退出）
收进右端的「更多」菜单——它们不是流程的一环，不该跟阶段抢位置。

三条口径：
- **状态只读**：阶段状态一律由 `bll.workflow.stages` 从库里算，本控件只负责画。
  点标签只是跳过去看，不代表「标记完成」——完成与否不由点击决定，更不由 AI 决定。
- **纯文字**（铁律 5）：状态靠颜色和角标文字区分，不用对钩/圆点等图形。
- **卡住的一步要显眼**：核对有错时该步标红，且后面几步一眼看得出是灰的。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from bll.workflow.stages import (
    STAGE_ORDER,
    STAGE_TITLES,
    StageState,
    current_stage,
)
from ui.styles.loader import refresh_style, set_btn_role, wire_button_cursors
from ui.widgets.brand_logo import make_brand_logo, refresh_logo

#: 「更多」菜单里的辅助模块。不是流程的一环，所以不占阶段条的位置。
#: 退出按公司惯例排在最末（原先夹在设置与关于之间，是抄过来时的排版事故）。
MORE_ITEMS = (
    ("orders", "订单台账"),
    ("pricing", "价目表与报价"),
    ("dict", "词典与话术库"),
    ("kb", "记录库"),
    ("excel", "Excel 编辑"),
    ("settings", "设置"),
    ("about", "关于"),
    ("exit", "退出"),
)

#: 阶段 → 主题维度（订单绿 / 核对橙；报价与交付跟订单绿）
_STAGE_THEME = {
    "intake": "order",
    "format": "order",
    "check": "check",
    "quote": "order",
    "deliver": "order",
}


class _StageButton(QPushButton):
    """一枚阶段标签：序号 + 名称 + 角标，三行挤在一个按钮里。"""

    def __init__(self, key: str, index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.stage_key = key
        self.setObjectName("stageButton")
        self.setCheckable(True)
        self.setFlat(True)

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(14), T.px(6), T.px(14), T.px(6))
        col.setSpacing(T.px(2))

        self._title = QLabel(f"{index}　{STAGE_TITLES.get(key, key)}")
        self._title.setObjectName("stageTitle")
        col.addWidget(self._title)

        self._badge = QLabel("")
        self._badge.setObjectName("stageBadge")
        col.addWidget(self._badge)

        self.setProperty("state", "pending")

    # QPushButton.sizeHint() 只算自己的 text/icon，**完全无视子布局**——按钮自身
    # 没文字时它给出的宽度只够画个空框，阶段名整个被裁掉（2026-08-28 截图实见：
    # 阶段条上只剩「1 › 2 › 3 › 4 › 5」）。把尺寸交还给布局。
    def sizeHint(self):  # noqa: N802
        return self.layout().sizeHint()

    def minimumSizeHint(self):  # noqa: N802
        return self.layout().minimumSize()

    def apply_state(self, st: StageState) -> None:
        self._badge.setText(st.badge or "")
        self._badge.setVisible(bool(st.badge))
        self.setToolTip(st.detail or "")
        self.setProperty("state", st.state)
        # 属性变了要重刷样式，否则 QSS 的 [state="..."] 选择器不会重新命中
        refresh_style(self)
        refresh_style(self._title)
        refresh_style(self._badge)


class StageBar(QFrame):
    """顶部阶段条。替代 v0.1 的左侧并列导航。"""

    #: 用户点了某个阶段（带出承载它的页面 key）
    stage_clicked = Signal(str)
    #: 用户从「更多」里选了某个辅助模块（含 "exit"）
    page_requested = Signal(str)

    #: 「把这一页开到单独的窗口」（2026-09-16 双开窗口）
    window_requested = Signal()
    #: 用户点了「收起对话 / 展开对话」（用户反馈第 3 条）
    chat_toggled = Signal()
    #: 用户点了「索引 / 收起索引」（用户反馈第 6 条的中间栏）
    index_toggled = Signal()
    #: 用户点了「返回」（回上一页；跳转历史由壳层 MainWindow 维护，2026-09-07）
    back_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("stageBar")
        self.setFixedHeight(T.px(64))

        row = QHBoxLayout(self)
        row.setContentsMargins(T.px(14), T.px(6), T.px(14), T.px(6))
        row.setSpacing(T.px(4))

        self._logo = make_brand_logo(max_width=T.px(40))
        row.addWidget(self._logo, alignment=Qt.AlignmentFlag.AlignVCenter)
        row.addSpacing(T.px(16))

        # 「返回」（2026-09-07 用户：「没有做任何返回键」）：壳层的 go_back() 与 20 步跳转历史
        # 早就写好，却一直没有任何调用方。放在 logo 之后、阶段之前；没有可回的页就置灰。
        # 快捷键 Alt+左 在壳层挂。
        # **2026-09-23 补上箭头**（用户：「很多界面根本没有返回上一步的箭头，只能用返回键，
        # 这样太不方便」）：原先只有「返回」两个字，混在一排同样是文字的 ghost 按钮里
        # 根本认不出是导航。箭头走 QPainter 画的图标（`ui/widgets/arrow_marks`），
        # **不是箭头字符**——铁律 5 与 `tests/test_plain_text_ui.py` 管的是控件的文字，
        # 自绘的界面元素 2026-09-15 用户拍板放行（判例是那个转圈）。
        self._back_btn = QPushButton("返回")
        set_btn_role(self._back_btn, "ghost")
        self._back_btn.setObjectName("stageBack")
        self._back_btn.setToolTip("回到上一页（快捷键 Alt+左）")
        self._back_btn.setEnabled(False)
        self._back_btn.clicked.connect(self.back_requested)
        self._sync_back_icon()
        row.addWidget(self._back_btn)
        row.addSpacing(T.px(8))

        self._buttons: dict[str, _StageButton] = {}
        for i, key in enumerate(STAGE_ORDER, start=1):
            if i > 1:
                sep = QLabel("›")
                sep.setObjectName("stageSep")
                row.addWidget(sep, alignment=Qt.AlignmentFlag.AlignVCenter)
            btn = _StageButton(key, i)
            btn.clicked.connect(lambda _=False, k=key: self._on_stage(k))
            row.addWidget(btn)
            self._buttons[key] = btn

        row.addStretch()

        # 对话栏的收起/展开（用户反馈第 3 条：每一个侧边栏都需要有收起和展开按钮，
        # 包括 ai 会话界面）。`toggle_chat()` 早就写好了，只是**一直没有任何调用方**。
        # 文案随状态切换，纯中文无图形记号（铁律 5）。
        self._chat_btn = QPushButton("收起对话")
        set_btn_role(self._chat_btn, "ghost")
        self._chat_btn.setObjectName("stageChatToggle")
        self._chat_btn.setToolTip("把左侧的对话栏收起来，工作区占满整个窗口")
        self._chat_btn.clicked.connect(self.chat_toggled)
        row.addWidget(self._chat_btn)

        # 常用功能与索引栏的开关（第 6 条）。默认收起，所以初始文案是「索引」。
        self._index_btn = QPushButton("索引")
        set_btn_role(self._index_btn, "ghost")
        self._index_btn.setObjectName("stageIndexToggle")
        self._index_btn.setToolTip("展开「常用功能与索引」栏（夹在对话和工作区中间）")
        self._index_btn.clicked.connect(self.index_toggled)
        row.addWidget(self._index_btn)

        self._more = QPushButton("更多")
        set_btn_role(self._more, "ghost")
        self._more.setObjectName("stageMore")
        self._more.clicked.connect(self._show_more)
        row.addWidget(self._more)

        self._states: dict[str, StageState] = {}
        self._active_key = ""
        wire_button_cursors(self)

    def set_index_open(self, is_open: bool) -> None:
        self._index_btn.setText("收起索引" if is_open else "索引")
        self._index_btn.setToolTip(
            "收起中间的「常用功能与索引」栏" if is_open
            else "展开「常用功能与索引」栏（夹在对话和工作区中间）")

    def set_back_enabled(self, enabled: bool) -> None:
        """有没有可回的上一页（壳层每次切页 / 返回后调一次）。"""
        self._back_btn.setEnabled(bool(enabled))
        self._sync_back_icon()

    def changeEvent(self, event) -> None:  # noqa: N802
        """换主题 / 换字号之后把箭头重画一遍。

        2026-09-23 放行前审逮到的：`arrow_marks` 那边为颜色特地写了「每次现画、不缓存」，
        **而这一处只在建按钮和 `set_back_enabled` 时调过它**——设置页换主题走的是
        `reload_app_styles`（重设 app 样式表 + `refresh_style_tree`），那两步只重抛光 QSS，
        按钮上那枚**位图**不跟着变，于是浅色主题里留着一枚深色主题的浅灰箭头，看不见。
        实测复现：换主题前后 `icon().pixmap()` 逐像素相同。

        接 `StyleChange`：`app.setStyleSheet(...)` 会把它发给每个控件，这是「样式换过了」
        唯一一个不用调用方记得来通知的信号。`FontChange` 一并接上——箭头尺寸走 `T.px`，
        字号变了它也该跟着变。`setIcon` 不会再发这两个事件，不会打转。
        """
        from PySide6.QtCore import QEvent

        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange):
            self._sync_back_icon()
        super().changeEvent(event)

    def _sync_back_icon(self) -> None:
        """重画返回键上那枚箭头。

        **每次都重画、不缓存**：颜色现取主题（置灰时用 `text.faint`，能点时用
        `text.secondary`），而设置页换主题 / 换字号只会重抛光 QSS——缓存下来的位图
        不会跟着变，浅色主题上就成了一枚看不见的箭头。
        """
        from ui.widgets.arrow_marks import arrow_icon

        token = "text.secondary" if self._back_btn.isEnabled() else "text.faint"
        self._back_btn.setIcon(arrow_icon("left", token=token))

    def set_chat_open(self, is_open: bool) -> None:
        """按对话栏当前状态更新按钮文案。"""
        self._chat_btn.setText("收起对话" if is_open else "展开对话")
        self._chat_btn.setToolTip(
            "把左侧的对话栏收起来，工作区占满整个窗口" if is_open
            else "把对话栏放回左侧，边看边问")

    # ---- 状态 ----

    def set_states(self, states: list[StageState]) -> None:
        """按算出来的阶段状态重画。调用方只从 `stage_states()` 拿数据。"""
        self._states = {st.key: st for st in states}
        for key, btn in self._buttons.items():
            st = self._states.get(key)
            if st is not None:
                btn.apply_state(st)
        self._sync_checked()

    def set_active_page(self, page_key: str) -> None:
        """当前在看哪一页 → 高亮对应的阶段（辅助页则一个都不亮）。

        接单/报价/交付三步暂时都落在订单页（各自的专属页 P2 才做），所以一页可能
        对应多步。这时**优先认当前该做的那一步**，而不是顺序上的头一个——不然站在
        订单页做交付，阶段条却一直指着接单。
        """
        matches = [key for key, st in self._states.items() if st.page == page_key]
        if not matches:
            self._active_key = ""
        elif len(matches) == 1:
            self._active_key = matches[0]
        else:
            cur = current_stage(list(self._states.values()))
            self._active_key = (
                cur.key if cur is not None and cur.key in matches else matches[0])
        self._sync_checked()

    def _sync_checked(self) -> None:
        for key, btn in self._buttons.items():
            btn.setChecked(key == self._active_key)

    def refresh_logo(self) -> None:
        """主题切换后换回正确的 logo 变体（深底白字 / 浅底深字）。"""
        refresh_logo(self._logo, max_width=T.px(40))

    def theme_for(self, page_key: str) -> str:
        """当前页对应的主题维度（壳层用它给整窗换 accent）。"""
        for key, st in self._states.items():
            if st.page == page_key:
                return _STAGE_THEME.get(key, "order")
        return "chat"

    # ---- 交互 ----

    def _on_stage(self, key: str) -> None:
        st = self._states.get(key)
        # 点标签只是「跳过去看」，不改状态——完成与否恒由库里的数据说了算
        self.stage_clicked.emit(st.page if st and st.page else key)

    def _show_more(self) -> None:
        menu = QMenu(self)
        # 2026-09-16 用户：「现在没法左边开接单界面，右边开格式界面，于是没法直接拖文件进去，
        # 这个 erpf 理应支持除了 ai 会话之外的双开窗口。」入口放在这儿——它本来就是
        # 「这一页还能干什么」的落脚点，不用再往阶段条上加一颗按钮。
        act_win = menu.addAction("把这一页开到单独的窗口")
        act_win.setToolTip("开到单独的窗口，就能和主窗口并排摆着用，文件可以从一扇窗拖到另一扇。"
                           "关掉那扇窗，这一页就回到主窗口。")
        act_win.triggered.connect(self.window_requested.emit)
        menu.addSeparator()
        for key, label in MORE_ITEMS:
            if key == "exit":
                menu.addSeparator()
            act = menu.addAction(label)
            act.triggered.connect(lambda _=False, k=key: self.page_requested.emit(k))
        menu.exec(self._more.mapToGlobal(self._more.rect().bottomLeft()))

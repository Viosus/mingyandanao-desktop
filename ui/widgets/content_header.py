"""自绘标题栏左边那一截：「返回」、页签排、「在单独窗口打开」、「明言AI」开关（2026-09-24 改版，
2026-09-28 搬进标题栏）。

得到大脑的内容区顶上什么都没有，AI 靠右边缘那只吉祥物打开。我们这边原先顶部阶段条上挂着
三样有用的东西——**返回**（与 Alt+左）、**把这一页开到单独窗口**（双开）、**收起 / 展开对话**——
阶段条退休后它们得有个去处，又不能把得到那份干净糟蹋掉，所以收成这一条与标题栏同高（`window_chrome.BAR_HEIGHT`，2026-10-12 起 40px）、
只有图标的细栏。**悬停与读屏名只是名字**（「返回」「开窗」「明言AI」），不接说明、不说快捷键，
灰着也不说为什么（2026-09-28 铁律 12，取代了原先「灰着也说为什么」那条）。

**2026-09-28 起这一条不在工作区卡片里了，在窗口最顶上的自绘标题栏里**（第三轮第 2 条「真无边框」，
`ui/widgets/window_chrome.py`，照得到1 / Chrome 把页签摆在标题栏那一行）：
`[返回][页签…][开窗][明言AI] ··拖窗的空白·· [最小化][最大化][关闭]`。卡片里原来那一行没了，页面多出标题栏那么高；
明言AI 占满工作区时这一条也照样在（原先它随工作区一起藏，Alt+左 是唯一的回路）。
- 整条打 `chromeDrag="on"`：按住它的空白处（边距、签与签之间的缝）拖得动整扇窗、双击最大化；
  上面能点的全是按钮（返回键、两颗图标键、每一签），标题栏那边自动当成客户区；
- 横向只拿自己要的那么宽（`QSizePolicy.Maximum`）：多出来的给后面那段拖窗的空白，
  窗口窄到放不下时它先缩、页签排自己滚（页签排的下限只有一签那么窄）。页签排因此只有签那么宽，
  拖页签时签后面那段空白也算落在页签条上（`SplitController._on_title_band`；这一截的三颗键不算，
  它们由 `button_widgets()` 交出去）；
- 页签排摆在外壳灰上：`set_backdrop("chrome")`（悬停与边缘指路标换成外壳灰上看得见的那一档）。

- 返回：没有可返回的上一页时置灰（不说为什么）；箭头是画的（`arrow_marks`）。键上有字，不另配悬停。
- 页签（2026-09-27，用户「现在没有浏览器式的标签页系统，加一个」）：`ui/widgets/tab_strip.TabStrip`
  ——开过的页面每页一签、点一下切过去、能关；**一页一签、页面仍是单例**（用户拍板），谁开着、
  关了落哪儿由壳层管（`MainWindow._sync_tabs` / `close_tab`），这里只把它摆出来、把信号转出去。
  明言AI 不进这排。
- 在单独窗口打开（名字「开窗」）：作用于**现在这一页**；明言AI 页不单独开窗（置灰）。
- 明言AI 开关（名字就是「明言AI」）：打开 / 收起明言AI；按下态 = 开着（右边半屏、或者占满工作区）。
  开没开由按下态说，名字不跟着换（原先「打开明言AI（在右边半屏）/ 收起明言AI」两句是说明）。

纯界面，只发信号。
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QSizePolicy, QWidget

from bll.version import AI_NAME
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role
from ui.widgets.arrow_marks import arrow_icon
from ui.widgets.line_icons import IconButton
from ui.widgets.tab_strip import TabStrip
from ui.widgets.window_chrome import BAR_HEIGHT

#: 自绘标题栏认的属性（`window_chrome.DRAG_PROP`；这里写字面量，免得纯界面的细栏去 import 窗框那一层）
_DRAG_PROP = "chromeDrag"


class ContentHeader(QFrame):
    back_requested = Signal()
    window_requested = Signal()
    chat_toggled = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("contentHeader")
        self.setFixedHeight(T.px(BAR_HEIGHT))      # 与标题栏同高（2026-10-12 第 2 条 36 改成 40，数只在 window_chrome 一处）
        # 标题栏里：空白处按住拖窗（签、按钮是按钮，窗框那边自己当客户区）
        self.setProperty(_DRAG_PROP, "on")
        # 只拿自己要的那么宽，多出来的留给后面拖窗的空白（见文件头）
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

        row = QHBoxLayout(self)
        # 上下不留边：返回键、页签、两颗图标键都落在标题栏的正中线上，与右边三颗窗口键的图形对齐
        row.setContentsMargins(T.px(8), 0, T.px(8), 0)
        row.setSpacing(T.px(4))

        self._back_btn = QPushButton("返回")
        self._back_btn.setObjectName("contentBack")
        set_btn_role(self._back_btn, "ghost")
        self._back_btn.clicked.connect(self.back_requested)
        row.addWidget(self._back_btn)
        # 中间那段是页签排（放不下自己滚，它的下限只有一签那么窄，工作区 600 的下限不受它影响）
        self._tabs = TabStrip()
        self._tabs.set_backdrop("chrome")
        row.addWidget(self._tabs, stretch=1)

        self._window_btn = IconButton("window", label="开窗")
        self._window_btn.clicked.connect(self.window_requested)
        row.addWidget(self._window_btn)

        self._chat_btn = IconButton("eye", label=AI_NAME)
        self._chat_btn.setCheckable(True)
        self._chat_btn.clicked.connect(self._on_chat_clicked)
        row.addWidget(self._chat_btn)

        self.set_back_enabled(False)
        # 按下的波纹：这一条不在任何页面的 `wire_button_cursors` 射程里（壳层直接建它），自己接。
        # 返回键按名字（contentBack）排除在外，只接右边那两颗图标键
        from ui.widgets import press_feedback

        press_feedback.attach(self)

    def _on_chat_clicked(self) -> None:
        # 勾不勾由壳层按真实状态回写（set_chat_open），这里先还原，免得开没开成都亮着
        self._chat_btn.setChecked(not self._chat_btn.isChecked())
        self.chat_toggled.emit()

    def tab_strip(self) -> TabStrip:
        """中间那排页签（壳层往里摆页签、接它的两个信号）。"""
        return self._tabs

    def button_widgets(self) -> tuple:
        """这一截上的三颗键（返回、开窗、明言AI）。拖页签时落在它们上面不算落在页签条上
        （`SplitController._on_title_band`）。"""
        return (self._back_btn, self._window_btn, self._chat_btn)

    def set_back_enabled(self, enabled: bool) -> None:
        """有没有上一页可回。灰着就是灰着，不说为什么（铁律 12）。键上有字「返回」，不配悬停。"""
        self._back_btn.setEnabled(bool(enabled))
        self._back_btn.setIcon(arrow_icon("left", token="text.secondary" if enabled
                                          else "text.faint"))

    def set_chat_open(self, open_: bool) -> None:
        """开没开由按下态说；名字（悬停与读屏名）一直是「明言AI」。"""
        self._chat_btn.setChecked(bool(open_))

    def set_window_allowed(self, allowed: bool) -> None:
        """现在这一页能不能单独开窗。不能时置灰，**不说为什么**（铁律 12：灰着就是灰着）。"""
        self._window_btn.setEnabled(bool(allowed))

    def changeEvent(self, event) -> None:  # noqa: N802
        # 换主题后返回箭头要重画（同原阶段条那条：位图不会跟着 QSS 变色）
        from PySide6.QtCore import QEvent

        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.EnabledChange):
            enabled = self._back_btn.isEnabled()
            self._back_btn.setIcon(arrow_icon("left", token="text.secondary" if enabled
                                              else "text.faint"))
        super().changeEvent(event)

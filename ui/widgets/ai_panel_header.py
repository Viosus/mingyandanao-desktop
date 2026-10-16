"""明言AI 的面板头（照抄得到2 那一条）：左边收起、中间眼睛与名字、右边新建对话与对话历史。

2026-09-24 明言大脑电脑版改版。得到2 右半屏的 AI 栏顶上一条：左上角一个「收起」图标、
正中是吉祥物加「小步AI」、右上角「新建对话」「对话历史」。我们这边吉祥物是那只小眼睛。

**只有一份**，归对话页所有（`ChatActivity` 把它摆在消息流上面）。对话页会出现在三个地方，
面板头跟着它走、按位置换一两颗键（`set_host_mode`）：
- ``page``：侧栏点「明言AI」，对话占满工作区——**不要收起键**（没处可收）；
- ``panel``：别的页面右半边的 AI 栏——收起键收的是这半边栏；
- ``dock``：桌面上小眼睛开出来的浮窗——收起键收浮窗，另多一颗「在工作台打开」。
为什么不各做一份：同一个对话页借来借去（眼睛那边的 `_Loan`），两份面板头会同时出现、
各连各的信号，谁都说不清点的是哪一份（2026-09-24 设计审查逮到的冲突）。

右边那三颗（在工作台打开 / 新建对话 / 对话历史）2026-09-26 起是纯图标键（用户「系统性的查找
可以替换成图标的按键」）：字进读屏名与悬停提示。此前是「带字、窄了只留图标」的两态键
（`_fit_labels`），眼睛小窗 400 宽时字被 Qt 从中间裁成「在工作台打」半截话——没有字就没有半截话。

纯界面：它只发信号，不碰会话、不碰壳层。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from bll.version import AI_NAME
from bll.widgets.theme import T
from ui.styles.loader import wire_button_cursors
from ui.widgets.coach_mark import mark_anchor
from ui.widgets.line_icons import IconButton, paint_icon, token_color
from ui.widgets.tips import data_tip, name_tip

HOST_MODES = ("page", "panel", "dock")


class _EyeMark(QWidget):
    """标题左边那只小眼睛（画出来的，颜色现取主题）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        side = T.px(32)                     # 2026-10-12 第 2 条：22 改成 32（栏头仍 48 高）
        self.setFixedSize(side, side)

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            paint_icon(painter, QRectF(self.rect()), "eye", token_color("accent.icon"),
                       stroke=max(1.4, self.width() * 0.09))
        finally:
            painter.end()


class _ModeName(QLabel):
    """名字右边那一小段：这个对话的工作模式（2026-10-16，`bll/ai/work_modes.py`）。普通对话时藏着。

    是数据（人建的模式名字是人起的，`aiHeadMode` 登在 DATA_LABELS）。栏窄时从后面收成「…」、悬停是全名
    ——眼睛的小窗只有 400 宽，十二个字的名字摆不下。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("aiHeadMode")
        self._full = ""
        self.hide()

    def set_name(self, name: str) -> None:
        self._full = str(name or "").strip()
        self.setVisible(bool(self._full))
        self.updateGeometry()
        self._fit()

    def sizeHint(self) -> QSize:  # noqa: N802
        hint = super().sizeHint()
        return QSize(self.fontMetrics().horizontalAdvance(self._full) + T.px(4), hint.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(0, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, max(0, self.width()))
        if shown != self.text():
            self.setText(shown)
        data_tip(self, self._full if shown != self._full else "")


class AiPanelHeader(QWidget):
    """面板头。信号全在这里，谁持有谁去接。"""

    collapse_requested = Signal()
    new_session_requested = Signal()
    history_requested = Signal()
    #: 只在 dock 模式出现：「在工作台打开」
    open_full_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("aiPanelHeader")
        self.setFixedHeight(T.px(48))
        self._mode = "page"

        row = QHBoxLayout(self)
        row.setContentsMargins(T.px(12), 0, T.px(12), 0)
        row.setSpacing(T.px(6))

        self._collapse_btn = IconButton("collapse", "收起明言AI")
        self._collapse_btn.clicked.connect(self.collapse_requested)
        row.addWidget(self._collapse_btn)
        row.addStretch(1)

        self._mark = _EyeMark()
        row.addWidget(self._mark)
        self._title = QLabel(AI_NAME)
        self._title.setObjectName("aiHeadTitle")
        row.addWidget(self._title)
        self._mode_name = _ModeName()
        row.addWidget(self._mode_name)
        row.addStretch(1)

        # 三颗图标键：objectName 仍叫 aiHeadBtn（换图标前就叫这个，找它的地方不用改）。
        # 读屏名与悬停都只是原来键上的那几个字（2026-09-28 铁律 12：不接「：一句说明」）
        self._open_full_btn = IconButton("window", label="在工作台打开")
        self._open_full_btn.setObjectName("aiHeadBtn")
        self._open_full_btn.clicked.connect(self.open_full_requested)
        row.addWidget(self._open_full_btn)

        self._new_btn = IconButton("new-chat", label="新建对话")
        self._new_btn.setObjectName("aiHeadBtn")
        self._new_btn.clicked.connect(self.new_session_requested)
        row.addWidget(self._new_btn)

        self._history_btn = IconButton("history", label="对话历史")
        self._history_btn.setObjectName("aiHeadBtn")
        mark_anchor(self._history_btn, "history")   # 新手引导的锚（config/prompt_tour.md `page:chat`）
        self._history_btn.clicked.connect(self.history_requested)
        row.addWidget(self._history_btn)
        wire_button_cursors(self)
        self.set_host_mode("page")

    def set_host_mode(self, mode: str) -> None:
        """对话页被摆到哪儿了：page / panel / dock。认不得的值当 page。"""
        mode = mode if mode in HOST_MODES else "page"
        self._mode = mode
        self._collapse_btn.setVisible(mode != "page")
        # 悬停 = 读屏名 = 名字本身（2026-09-28 铁律 12：原先 dock 那句还接「（按 Esc 也一样）」）
        name_tip(self._collapse_btn, "收起这个小窗口" if mode == "dock" else f"收起{AI_NAME}")
        self._open_full_btn.setVisible(mode == "dock")

    def host_mode(self) -> str:
        return self._mode

    def set_work_mode(self, name: str) -> None:
        """这个对话的工作模式叫什么（普通对话给空串，那一小段藏起来）。"""
        self._mode_name.set_name(name)

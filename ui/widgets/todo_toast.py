"""到点提醒的小窗（2026-10-12 用户拍板：待办可设提醒时间，到点出现在首页、侧栏挂数，并在屏幕右下角弹一个小提醒，
主窗口最小化也看得见）。

一扇无边框、置顶、不抢焦点的小窗（同眼睛那几扇：`Tool | 无边框 | 置顶` + `WA_ShowWithoutActivating`，显示走
`eye_assistant.show_quietly`），摆在主窗口所在那块屏幕可用区的右下角；和眼睛窗口压着时挪到眼睛上方。
里面：名字「待办提醒」、到点的那几条（最多 `MAX_ROWS` 条，多的写「还有 N 条」，每条是待办原文与提醒时间——数据），
三颗键「打开待办」「稍后再提醒」「知道了」。连着到点几条就并进同一扇窗，不叠一摞。

只摆、只发信号，做什么（拉回主窗口去待办页、挪提醒时间）由 `activity/todo_reminder.py` 决定。零 IO。
字只有名字、数据与结果（铁律 12）；纯文字，无 emoji 无象形字符（铁律 5）。
"""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.tips import data_tip

#: 最多列几条
MAX_ROWS = 3
#: 离屏幕可用区右边、下边多远（缩放前）
MARGIN = 16
#: 宽（缩放前）
WIDTH = 340
TITLE = "待办提醒"


class ReminderToast(QFrame):
    """到点提醒的小窗。`keys()` 是窗里摆着的那几条待办的 key。"""

    open_requested = Signal()
    snooze_requested = Signal()
    dismissed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setObjectName("todoToast")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(T.px(WIDTH))
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))
        self._title = QLabel(TITLE)
        self._title.setProperty("class", "formSectionTitle")
        col.addWidget(self._title)
        self._rows = QVBoxLayout()
        self._rows.setSpacing(T.px(4))
        col.addLayout(self._rows)
        keys = QHBoxLayout()
        keys.setSpacing(T.px(6))
        self.open_btn = QPushButton("打开待办")
        set_btn_role(self.open_btn, "primary")
        self.open_btn.clicked.connect(self.open_requested)
        self.snooze_btn = QPushButton("稍后再提醒")
        set_btn_role(self.snooze_btn, "ghost")
        self.snooze_btn.clicked.connect(self.snooze_requested)
        self.dismiss_btn = QPushButton("知道了")
        set_btn_role(self.dismiss_btn, "ghost")
        self.dismiss_btn.clicked.connect(self.dismissed)
        keys.addWidget(self.open_btn)
        keys.addStretch(1)
        keys.addWidget(self.snooze_btn)
        keys.addWidget(self.dismiss_btn)
        col.addLayout(keys)
        self._items: list = []
        wire_button_cursors(self)

    def keys(self) -> list:
        return [t.key for t in self._items]

    def add_items(self, items) -> None:
        """并进这几条（已经摆着的不重复），重摆。"""
        have = set(self.keys())
        self._items += [t for t in items if t.key not in have]
        self._render()

    def clear_items(self) -> None:
        self._items = []
        self._render()

    def _render(self) -> None:
        while self._rows.count():
            w = self._rows.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        for t in self._items[:MAX_ROWS]:
            line = QLabel(f"{t.title}　{t.remind_at}".strip())
            line.setObjectName("todoToastItem")
            line.setWordWrap(True)
            line.setTextFormat(Qt.TextFormat.PlainText)
            data_tip(line, t.title)
            self._rows.addWidget(line)
        more = len(self._items) - MAX_ROWS
        if more > 0:
            tail = QLabel(f"还有 {more} 条")
            tail.setObjectName("todoToastMore")
            self._rows.addWidget(tail)
        self.adjustSize()

    def place(self, area: QRect, avoid: QRect | None = None) -> None:
        """摆在 `area`（屏幕可用区）右下角；和 `avoid`（眼睛窗口）压着就挪到它上方。"""
        self.adjustSize()
        gap = T.px(MARGIN)
        x = area.right() + 1 - gap - self.width()
        y = area.bottom() + 1 - gap - self.height()
        rect = QRect(x, y, self.width(), self.height())
        if avoid is not None and avoid.isValid() and rect.intersects(avoid):
            y = avoid.top() - gap - self.height()
        self.move(max(area.left(), x), max(area.top(), y))

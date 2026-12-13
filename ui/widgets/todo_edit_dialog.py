"""「改待办」小窗：内容 + 提醒日期 + 提醒时刻（2026-12-12 从 `activity/todos_activity.py` 挪来，首页那一条与侧栏「待办」页共用）。

2026-12-12 用户第 7 条「写了新的也不能修改」：首页那一条原先点一下手写的待办 = 勾掉它，没有改的地方；现在点它开这一扇窗，
与「待办」页双击 / 右键「修改…」是同一扇（一份，不各抄一份）。

- 日期清掉 = 不提醒；选了日期没动时刻用 `DEFAULT_TIME`（09:00）；
- AI 提的（服务器上不让改内容，`TodoItem.can_edit()` 为假）：内容那一格只读，只改提醒时间（2026-11-05 三端互通）。
- 字只有名字（铁律 12）：窗题「改待办」、几格的名字、「保存」「取消」。
"""

from __future__ import annotations

from PySide6.QtCore import QTime
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QPushButton, QTimeEdit, QVBoxLayout

from bll.todos.model import remind_dt
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.date_field import DateField
from ui.widgets.tips import bare_placeholder

#: 提醒时刻缺省（选了日期没动时刻时用它）
DEFAULT_TIME = QTime(9, 0)
#: 改 / 删没成时那一句（数据那边回了 False：这一条清单里没有了，或不让改），不说「改好了」。两处同用
NOT_EDITED = "这条待办没改成。"
NOT_REMOVED = "这条待办没删掉。"
#: 勾 / 取消勾没成时那一句（首页那一条与「待办」页同用）
NOT_TICKED = "这条待办的勾没记住。"


def edited_said(remind: str) -> str:
    """改成了那一句（带不带提醒时间）。"""
    return f"改好了，{remind} 提醒。" if remind else "改好了，不提醒。"


def remind_from(date_text: str, time: QTime) -> str:
    """日期框与时刻框拼成提醒时间（`YYYY-MM-DD HH:MM`）；日期空着 = 不提醒（空串）。"""
    day = str(date_text or "").strip()
    if not day:
        return ""
    return f"{day} {time.toString('HH:mm')}"


class TodoEditDialog(QDialog):
    """改一条待办：内容 + 提醒日期 + 时刻。日期清掉 = 不提醒。"""

    def __init__(self, parent, item) -> None:
        super().__init__(parent)
        self.setWindowTitle("改待办")
        col = QVBoxLayout(self)
        col.setSpacing(T.px(8))
        self.title = QLineEdit(item.title)
        self.title.setAccessibleName("待办")
        bare_placeholder(self.title, "待办")
        # AI 提的（服务器上不让改内容）：只改提醒时间（2026-11-05 三端互通）
        self.title.setReadOnly(not item.can_edit())
        col.addWidget(self.title)
        row = QHBoxLayout()
        row.setSpacing(T.px(6))
        when = remind_dt(item)
        self.date = DateField("提醒日期", text=when.strftime("%Y-%m-%d") if when else "")
        self.time = QTimeEdit(QTime(when.hour, when.minute) if when else DEFAULT_TIME)
        self.time.setDisplayFormat("HH:mm")
        self.time.setAccessibleName("提醒时刻")
        row.addWidget(self.date, 1)
        row.addWidget(self.time)
        col.addLayout(row)
        keys = QHBoxLayout()
        keys.addStretch(1)
        save = QPushButton("保存")
        set_btn_role(save, "primary")
        save.clicked.connect(self.accept)
        cancel = QPushButton("取消")
        set_btn_role(cancel, "ghost")
        cancel.clicked.connect(self.reject)
        keys.addWidget(save)
        keys.addWidget(cancel)
        col.addLayout(keys)
        wire_button_cursors(self)

    def values(self) -> tuple:
        """(内容, 提醒时间)。"""
        return self.title.text().strip(), remind_from(self.date.text(), self.time.time())

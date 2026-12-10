"""页内的二级导航栏（设置页 / 定价页共用）。

定位（2026-08-29 用户反馈第 5 条「每一栏之间底色不要一样」）：这两页的左侧导航
原先是**裸的 `QVBoxLayout`**，没有背景，导航和右侧内容区糊成一片，看不出这是两栏。
包成 `QFrame` 用 `bg.rail` 打底，让它自己是一栏。

**收起 / 展开那颗键 2026-09-25 删掉了**。它是 2026-08-29 第 3 条「每一个侧边栏都需要有
收起和展开按钮」时加的；2026-09-25 用户推翻：「设置里面的收起展开功能完全没用，删掉」。
这一列本来就只有百来像素宽，收起换来的空间没人用得上，而顶上多一颗键反倒挤着分组名。
设置页与定价页共用这一个控件，所以两页一起没了那颗键。

按钮文案纯中文、无图形记号（铁律 5，有测试扫）。
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QPushButton, QVBoxLayout, QWidget

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role


class NavRail(QFrame):
    """一列二级导航按钮。`selected` 带出被点的 key。"""

    selected = Signal(str)

    def __init__(self, items: list[tuple[str, str]], *,
                 min_width: int = 120, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("navRail")
        self._items = list(items)

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(8), T.px(8), T.px(8), T.px(8))
        col.setSpacing(2)

        self.buttons: dict[str, QPushButton] = {}
        for key, label in self._items:
            btn = QPushButton(label)
            set_btn_role(btn, "settingsNav")
            btn.setCheckable(True)
            btn.setMinimumWidth(T.px(min_width))
            btn.clicked.connect(lambda _=False, k=key: self.selected.emit(k))
            col.addWidget(btn)
            self.buttons[key] = btn
        col.addStretch()

    def set_current(self, key: str) -> None:
        for k, btn in self.buttons.items():
            btn.setChecked(k == key)

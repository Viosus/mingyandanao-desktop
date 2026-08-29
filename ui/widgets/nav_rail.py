"""页内的二级导航栏（设置页 / 定价页共用）。

定位（2026-08-29 用户反馈第 3、5 条）：
- 第 3 条「每一个侧边栏都需要有收起和展开按钮」——这两页的左侧导航原先是**裸的
  `QVBoxLayout`**，没有容器也就没有收起的地方；
- 第 5 条「每一栏之间底色不要一样」——裸布局没有背景，导航和右侧内容区糊成一片，
  看不出这是两栏。包成 `QFrame` 用 `bg.rail` 打底，两个问题一起解决。

按钮文案纯中文、无图形记号（铁律 5，有测试扫）。收起后留一枚「展开」按钮，
不能收成一条谁也点不着的缝。
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QPushButton, QVBoxLayout, QWidget

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role


class NavRail(QFrame):
    """一列可收起的二级导航按钮。`selected` 带出被点的 key。"""

    selected = Signal(str)

    def __init__(self, items: list[tuple[str, str]], *, caption: str = "",
                 min_width: int = 120, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("navRail")
        self._items = list(items)

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(8), T.px(8), T.px(8), T.px(8))
        col.setSpacing(2)

        self._toggle = QPushButton("收起")
        set_btn_role(self._toggle, "ghost")
        self._toggle.setToolTip(caption or "收起这一列导航，内容区占满")
        self._toggle.clicked.connect(self.toggle)
        col.addWidget(self._toggle)

        #: 明确记着收放状态。**不用 `isVisible()` 判**——页面还在页面栈里没显示时
        #: 它恒为 False，会把「展开着的导航」误判成「收起了」。
        self._open = True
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

    # ---------------------------------------------------------------- 收放

    def is_open(self) -> bool:
        return self._open

    def toggle(self) -> bool:
        """收起/展开。返回展开后的状态。"""
        self._open = not self._open
        for btn in self.buttons.values():
            btn.setVisible(self._open)
        self._toggle.setText("收起" if self._open else "展开")
        return self._open

    def set_current(self, key: str) -> None:
        for k, btn in self.buttons.items():
            btn.setChecked(k == key)

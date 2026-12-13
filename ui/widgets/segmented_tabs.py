"""一排分段页签（2026-09-24 明言大脑电脑版改版「并页」：知识库顶上那四段）。

为什么不用 QTabBar
------------------
知识库的四段横跨**两个页面**：「记录库」是 kb 页，「话术库 / 归一词典 / AI 规矩」是 dict 页的三个
页签（`dict_activity._tabs`，AI 契约锁着页签名，不能拆）。QTabBar 长在某一个 QTabWidget 上，
没法让一排页签里有一段是「跳到别的页」——所以这里是一排自己管的按钮，两页各摆一份，
由 `activity/knowledge_header.py` 决定点了哪段做什么。（2026-10-08 起知识库只剩 dict 一页，「常用功能」那一段
随 kb 页删了；这排按钮照旧用——页签名是 AI 契约，dict 页自己的 tabBar 藏着。）

口径：
- 按钮是可勾选的 QPushButton，每颗接自己的 lambda（同 `ui/widgets/nav_rail.py`）。
  **不用 `QButtonGroup.idClicked`**：Win7 版跑的是 PySide2 / Qt5，那个信号在 Qt5 上不保险，
  逐颗接 lambda 在两个绑定上是同一个写法；
- 点一下：先把亮着的那段挪过来（再点亮着的那段不会把它点灭——可勾选按钮自己会翻转），
  再发 `picked(key)`。`set_current()` 只挪高亮、**不发信号**——页面按内容同步高亮时
  （AI 用 `focus_dict` 切页签）不许反过来又触发一次跳转；
- 样式在 `base.qss` 的 `#segmentedTabs` 那一段，只用 token；它不是五种 `btnRole` 之一；
- 文字纯中文（铁律 5），图形一个都不画。
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QWidget

from bll.widgets.theme import T


class SegmentedTabs(QFrame):
    """`SegmentedTabs([("normalize", "归一词典"), ...])`；`picked` 带出被点的那一段的 key。"""

    picked = Signal(str)

    def __init__(self, items: list[tuple[str, str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("segmentedTabs")
        self._items = list(items)
        #: 明确记着亮的是哪一段。**不从按钮的勾选状态反推**：点亮着的那段时按钮会先翻成不勾，
        #: 那一刻反推出来的是「一段都没亮」。
        self._current = ""

        row = QHBoxLayout(self)
        row.setContentsMargins(T.px(3), T.px(3), T.px(3), T.px(3))
        row.setSpacing(T.px(2))

        self.buttons: dict[str, QPushButton] = {}
        for key, label in self._items:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, k=key: self._on_click(k))
            row.addWidget(btn)
            self.buttons[key] = btn

    # ---------------------------------------------------------------- 取值 / 设值

    def keys(self) -> list[str]:
        return [k for k, _label in self._items]

    def labels(self) -> list[str]:
        return [label for _k, label in self._items]

    def current(self) -> str:
        return self._current

    def set_current(self, key: str) -> None:
        """只挪高亮，不发 `picked`。认不得的 key：一段都不亮（不猜一段来亮）。"""
        self._current = key if key in self.buttons else ""
        for k, btn in self.buttons.items():
            btn.setChecked(k == self._current)

    def set_hidden(self, keys) -> None:
        """这几段不摆（2026-11-01 权限管理：看不到公司知识库 / AI 规则的人，那几段整个不出现）。给空 = 全摆。"""
        hidden = set(keys or ())
        for k, btn in self.buttons.items():
            btn.setVisible(k not in hidden)

    def visible_keys(self) -> list[str]:
        return [k for k, _label in self._items if not self.buttons[k].isHidden()]

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt 的名字
        """最小宽按**一颗键**算，不按全部段并排算：知识库页头的这一排能折到下一行（`_TrailingRow`），
        页面的最小宽不该被段数顶着涨——六段（2026-12-11 加「原件」）就把知识库页的最小宽顶到 643，
        超过工作区下限 600（`tests/test_knowledge_section_offscreen.py` 钉着）。真摆得下几段照旧全摆。"""
        base = super().minimumSizeHint()
        if not self.buttons:
            return base
        one = min(b.minimumSizeHint().width() for b in self.buttons.values())
        return QSize(one + T.px(6), base.height())

    # ---------------------------------------------------------------- 点

    def _on_click(self, key: str) -> None:
        self.set_current(key)
        self.picked.emit(key)

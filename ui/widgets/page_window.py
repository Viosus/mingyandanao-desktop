"""把一页「拎」到单独的窗口里（2026-09-16 用户：「现在没法左边开接单界面，右边开格式界面，
于是没法直接拖文件进去，这个 erpf 理应支持除了 ai 会话之外的双开窗口」）。

在此之前整个应用只有一个窗口：QSplitter 里摆着 [对话 | 索引 | 页面栈]，同一时刻只看得见一页，
于是「左边接单、右边格式、把文件从这边拖到那边」做不到——而拖文件本来就是这一页最主要的入口。

做法是**把页面控件搬家，不是新建一份**：从 `QStackedWidget` 里 `removeWidget` 之后换个爹，
关窗时原样放回去。所以不存在「两份状态对不上」——它自始至终是同一个对象，
`context_provider` / `navigate` / `stage_changed` 那几条线一根都不用重接。

三条踩点（都在实现里，别顺手改掉）：
- **关窗必须把页面还回去**，否则那一页从此在主窗口里消失（栈里空了一格），
  用户会以为功能没了。`closeEvent` 里先交还再关。
- **别 `deleteLater`**：页面是主窗口借出去的，不是这扇窗口造的。
- 顶层窗口的样式由 `QApplication` 上那份全局 QSS 管（`ui/styles/loader.apply_app_styles`），
  所以这里**不用**自己套样式；但窗口图标与标题要自己给，不然任务栏上认不出是哪一页。

零业务逻辑，不读库、不联网。
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout, QWidget


class PageWindow(QWidget):
    """独立窗口：装着一页，关掉时把它交还给主窗口。"""

    def __init__(self, key: str, page: QWidget, title: str,
                 on_close: Callable[[str], None], parent: QWidget | None = None) -> None:
        # parent 给 None：**要的就是一扇真正的顶层窗口**（能和主窗口并排摆、各自最大化）。
        super().__init__(None)
        self._key = key
        self._page = page
        self._on_close = on_close
        self._returned = False
        self.setObjectName("pageWindow")
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(page)
        page.show()

    @property
    def key(self) -> str:
        return self._key

    @property
    def page(self) -> QWidget:
        return self._page

    def take_page(self) -> QWidget:
        """把页面摘出来（交还给主窗口时用）。摘过一次就不再摘第二次。"""
        self._returned = True
        self.layout().removeWidget(self._page)
        self._page.setParent(None)
        return self._page

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt 的名字
        # 先把页面还回主窗口再关：漏了这一步，那一页在主窗口里就从此空着
        if not self._returned:
            self._on_close(self._key)
        super().closeEvent(event)

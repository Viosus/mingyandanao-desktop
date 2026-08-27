"""页面基类：占位页（M0 骨架期），后续各里程碑逐页替换为真实实现。

每页 = pageRoot（pageKey 供页级 QSS 选择器用）+ themeKey（四维度换色）。
"""

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ui.styles.loader import mark_page_key, set_theme_key


class PageActivity(QWidget):
    """带 pageKey/themeKey 标记的页面基类。"""

    page_key: str = ""
    theme_key: str = "order"
    page_title: str = ""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        mark_page_key(self, self.page_key)
        set_theme_key(self, self.theme_key)
        self._build()

    def _build(self) -> None:
        """占位实现：页标题 + 说明。子类覆盖此方法搭真实界面。"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(8)
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        layout.addWidget(title)
        hint = QLabel("本页功能建设中。")
        hint.setProperty("class", "infoText")
        layout.addWidget(hint)
        layout.addStretch()

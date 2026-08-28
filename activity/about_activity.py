"""关于页。"""

from PySide6.QtWidgets import QLabel, QVBoxLayout

from activity._base import PageActivity
from bll.version import APP_TITLE


class AboutActivity(PageActivity):
    page_key = "about"
    theme_key = "chat"
    page_title = "关于"

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(8)
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        layout.addWidget(title)
        info = QLabel(
            "明之言ERPF系统 V0.1\n"
            "钢化玻璃厂运营部门的订单核对与 AI 交互工作台。\n"
            "明之言公司出品。"
        )
        info.setProperty("class", "infoText")
        layout.addWidget(info)
        layout.addStretch()

"""顶部栏。改造自 D:\\GlassApp正式版\\ui\\widgets\\header_bar.py（改抬头文案）。"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from bll.version import APP_TITLE
from bll.widgets.theme import T


class HeaderBar(QFrame):
    def __init__(
        self,
        company_name: str = "明之言",
        app_title: str = APP_TITLE,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("headerBar")
        self.setFixedHeight(T.header_height)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 0, 24, 0)
        layout.setSpacing(0)

        title = QLabel(app_title)
        title.setObjectName("headerTitle")
        layout.addWidget(title)
        layout.addStretch()

        self._clock = QLabel()
        self._clock.setObjectName("headerClock")
        layout.addWidget(self._clock)

        self._company = QLabel(company_name)
        self._company.setObjectName("headerCompany")
        layout.addWidget(self._company)

        timer = QTimer(self)
        timer.timeout.connect(self._tick)
        timer.start(1000)
        self._tick()

    def set_company_name(self, name: str) -> None:
        self._company.setText(name)

    def _tick(self) -> None:
        self._clock.setText(datetime.now().strftime("%Y/%m/%d %H:%M:%S"))

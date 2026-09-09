"""底部状态条：左=告警条(蓝/红)+状态文案，右=数据统计。

改造自 D:\\GlassApp正式版\\ui\\widgets\\footer_bar.py（统计文案换成订单口径）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from bll.widgets.theme import T
from ui.styles.loader import refresh_style


class FooterBar(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("footerBar")
        self.setFixedHeight(T.footer_height)
        self.setProperty("alarm", "false")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 24, 0)
        layout.setSpacing(10)

        self._alarm_strip = QFrame()
        self._alarm_strip.setObjectName("alarmStrip")
        layout.addWidget(self._alarm_strip, alignment=Qt.AlignmentFlag.AlignVCenter)

        self._alarm_text = QLabel("系统运行正常")
        self._alarm_text.setObjectName("alarmText")
        layout.addWidget(self._alarm_text)
        layout.addStretch()

        self._stats = QLabel("数据库未连接")
        self._stats.setObjectName("footerStats")
        layout.addWidget(self._stats)

    def set_stats(self, text: str) -> None:
        self._stats.setText(text)

    def set_alarm(self, active: bool, message: str = "") -> None:
        self.setProperty("alarm", "true" if active else "false")
        text = (message or "").strip()
        if not text:
            text = "系统故障" if active else "系统运行正常"
        self._alarm_text.setText(text)
        refresh_style(self)
        refresh_style(self._alarm_strip)
        refresh_style(self._alarm_text)

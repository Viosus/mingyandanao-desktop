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

        # **初始文字必须是「还不知道」，不能是一句结论**（2026-09-15 用户报「为什么一直显示
        # 数据库未连接」的根因）：原先写死「数据库未连接」，而 `refresh_footer_stats` 只在
        # 「某页改了影响阶段的数据」时才被调用——开机后没人调过它，于是库明明连得好好的，
        # 底栏一直挂着那句假话。同 CLAUDE.md 那条「全程没有一句话说过这不是云库」的反面：
        # 那次是该说没说，这次是没查就说。
        self._stats = QLabel("正在读取统计…")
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

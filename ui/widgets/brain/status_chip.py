# -*- coding: utf-8 -*-
"""状态小徽章：「录音中」「转写中」「已复盘」「只存手机，未上传」……（2026-09-25 P8a）。

两页都要摆（会话记录的卡片与详情头、客户详情里「历史记录」那几行），所以放在共用控件里，
QSS 也在共用的 `widgets/brain.qss`，两页的作者不必各写一份。

颜色**不在代码里写**：`tone` 属性（accent / warn / neutral / error / done，由
`bll.brain.present.status_tone` 给）交给 QSS 按主题 token 上色。`done` 故意不用绿——
界面上的绿 2026-09-15 起退休了，成功绿 `state.ok` 那支 token 2026-10-04 随 D15 从主题表里删了
（`tests/test_theme_tokens.py` 锁着不许再有）。
"""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget

from ui.styles.loader import refresh_style

TONES = ("accent", "warn", "neutral", "error", "done")


class StatusChip(QLabel):
    """`StatusChip.for_meeting(m)` 或 `chip.set_status(text, tone)`。"""

    def __init__(self, text: str = "", tone: str = "neutral",
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("brainStatusChip")
        self.setTextFormat(Qt.TextFormat.PlainText)       # 字一律当纯文本，不渲染富文本（R3#6）
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_status(text, tone)

    def set_status(self, text: str, tone: str = "neutral") -> None:
        self.setText(str(text or ""))
        self.setProperty("tone", tone if tone in TONES else "neutral")
        refresh_style(self)

    def tone(self) -> str:
        return str(self.property("tone") or "neutral")

    def set_meeting(self, m: Any) -> None:
        """按一场的状态、存放状态与模式（笔记另有一套说法）摆字与语气。"""
        from bll.brain.present import status_label, status_tone

        status = getattr(m, "status", None) if not isinstance(m, dict) else m.get("status")
        share = getattr(m, "share_state", None) if not isinstance(m, dict) else m.get("share_state")
        mode = getattr(m, "mode", None) if not isinstance(m, dict) else m.get("mode")
        self.set_status(status_label(status, share, mode), status_tone(status, share))

    @classmethod
    def for_meeting(cls, m: Any, parent: Optional[QWidget] = None) -> "StatusChip":
        chip = cls(parent=parent)
        chip.set_meeting(m)
        return chip

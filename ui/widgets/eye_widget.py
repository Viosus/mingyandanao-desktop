"""EyeWidget。"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from bll.widgets.theme import tokens

class EyeWidget(QWidget):
    """左下角常驻「眼睛」装饰：外圈取强调色，白虹膜与黑瞳孔同向随鼠标转动。

    外圈原先写死 ``QColor(31, 111, 235)``（老的 brand.blue），**切主题时它不跟着切**；
    2026-09-15 整体转橙时改成从 token 取（``accent.primary``）。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(40, 40)
        self._angle = 0.6
        self._offset = 0.0
        from PySide6.QtCore import QTimer

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._track_cursor)
        self._timer.start(60)

    def _track_cursor(self) -> None:
        from PySide6.QtGui import QCursor

        if not self.isVisible():
            return
        center = self.mapToGlobal(self.rect().center())
        gp = QCursor.pos()
        dx = gp.x() - center.x()
        dy = gp.y() - center.y()
        dist = math.hypot(dx, dy)
        if dist < 1.0:
            return
        self._angle = math.atan2(dy, dx)
        self._offset = min(1.0, dist / 240.0)
        self.update()

    def set_look(self, angle: float) -> None:
        self._angle = angle
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        cx, cy = rect.center().x(), rect.center().y()

        # 第 1 层：强调色外圈（随主题）
        p.setBrush(QColor(tokens()["accent.primary"]))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(rect.adjusted(1, 1, -1, -1))

        # 白虹膜、黑瞳孔同向偏移；瞳孔偏移更大，形成「整眼在看」的效果
        scale = max(0.25, self._offset)
        cos_a = math.cos(self._angle)
        sin_a = math.sin(self._angle)
        wx = cx + 3.5 * scale * cos_a
        wy = cy + 3.5 * scale * sin_a
        px = cx + 5.5 * scale * cos_a
        py = cy + 5.5 * scale * sin_a

        # 第 2 层：白色虹膜（随鼠标转动）
        p.setBrush(QColor(235, 242, 252))
        p.drawEllipse(QPointF(wx, wy), 11, 11)

        # 第 3 层：黑色瞳孔（随鼠标转动，偏移略大于白层）
        p.setBrush(QColor(10, 16, 26))
        p.drawEllipse(QPointF(px, py), 5, 5)
        p.end()

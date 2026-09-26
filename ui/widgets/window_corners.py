"""窗口圆角那几件（2026-09-25）。

现在只有 `rounded_mask(rect, radius) -> QRegion`：没开桌面合成时（Win7 经典主题 / 关了 Aero）
给四个泡切的圆角矩形遮罩——那时透明的角会变黑，只好切掉。它原先住在 `eye_assistant.py`，
说话气泡与四个泡共用；2026-09-25 用户拍板「眼睛气泡不要切到一个页面就自己开始说话，最好一句话
都不说，只当一个桌面助手的作用」，说话气泡整个删了，遮罩就从眼睛模块里搬出来单住——
它本来就不是眼睛的事，四个泡（`eye_bubbles.py`）从这里取。

`round_corners` / `square_corners`（给主窗口与小窗切圆角、还原直角）后面一步再进来。
纯几何，零业务、零配置。
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QPainterPath, QRegion


def rounded_mask(rect: QRect, radius: float) -> QRegion:
    """圆角矩形遮罩（没开桌面合成时给泡用：透明的角会变黑，只好切掉）。"""
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect), float(radius), float(radius))
    return QRegion(path.toFillPolygon().toPolygon())

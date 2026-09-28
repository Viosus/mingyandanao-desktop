# -*- coding: utf-8 -*-
"""环形进度：一枚小圆环，走到几分之几就画几分之几的弧（2026-09-27 #13b）。

用户原话：「上传的文件如果在上传中，给一个小的环形的进度条说明进度」。在此之前上传只有转圈
（`busy_spinner.BusySpinner`），转圈只回答「在跑」，回答不了「跑到哪了」。本控件与转圈同一套画法
（QPainter、`_PEN_RATIO`、`accent.primary` 每次重画现取），多一圈 `border.ctrl` 色的底轨，
前景弧从十二点钟起顺时针画 `done / total` 那么多。

**圈里不画字**：铁律 5 管的是文字，圈本身是界面元素（2026-09-15 用户拍板「禁 emoji 继续，只放行界面元素」，
判例就是自绘的转圈）；百分比与文件名写在旁边的 QLabel 与 tooltip 里，`tests/test_plain_text_ui.py`
扫得到的地方一律纯文字、无象形字符。

**定时器只在不定进度那一档才开、藏起来必须停**（同 busy_spinner 那条）：不知道总量时
（`set_indeterminate`）它像转圈一样转，33ms 一帧；`hideEvent` / `clear()` / 换回定进度都停表，
一个常驻定时器会让整个进程永远不空闲。

`set_progress(0, 0, …)`（总量是 0）按「没东西可显示」处理——藏起来，不画一个满圈冒充传完了。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from bll.widgets.theme import tokens
from ui.widgets.tips import data_tip

#: 与 busy_spinner 同值：帧间隔、每帧转多少度、画笔占直径的比例
_FRAME_MS = 33
_STEP_DEG = 12
_PEN_RATIO = 0.14
#: 不定进度那一档画多长的弧（度）
_SWEEP_DEG = 270
_MB = 1024.0 * 1024.0


def _mb(n: int) -> str:
    return f"{max(0, int(n)) / _MB:.1f}"


class RingProgress(QWidget):
    """环形进度。默认藏着，`set_progress` / `set_indeterminate` 才出现，`clear()` 藏回去。"""

    def __init__(self, parent: QWidget | None = None, *, size: int = 16) -> None:
        super().__init__(parent)
        self.setObjectName("ringProgress")
        self.setFixedSize(size, size)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._done = 0
        self._total = 0
        self._label = ""
        self._verb = "正在上传"
        self._indeterminate = False
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(_FRAME_MS)
        self._timer.timeout.connect(self._tick)
        self.hide()

    # ------------------------------------------------------------ 对外

    def set_progress(self, done: int, total: int, label: str = "", verb: str = "") -> None:
        """走到 `done / total`。`total <= 0` 时藏起来（没东西可显示）。`verb` 空 = 「正在上传」。"""
        try:
            done, total = int(done), int(total)
        except (TypeError, ValueError):
            return
        self._indeterminate = False
        self._timer.stop()
        if total <= 0:
            self.clear()
            return
        self._done = max(0, min(done, total))
        self._total = total
        self._label = str(label or "")
        self._verb = str(verb or "正在上传")
        data_tip(self, self.tooltip_text())      # 进度是数据
        self.show()
        self.update()

    def set_indeterminate(self, label: str = "") -> None:
        """不知道总量、只知道在传：像转圈一样转。"""
        self._indeterminate = True
        self._done = 0
        self._total = 0
        self._label = str(label or "")
        self._verb = "正在上传"
        data_tip(self, self.tooltip_text())
        self.show()
        if not self._timer.isActive():
            self._timer.start()

    def clear(self) -> None:
        """传完了 / 没在传：藏起来，**表一定要停**。"""
        self._indeterminate = False
        self._timer.stop()
        self._done = 0
        self._total = 0
        self._label = ""
        data_tip(self, "")
        self.hide()

    def tooltip_text(self) -> str:
        """「正在上传 料单.xls（3.0 / 8.0 MB）」；不定进度时没有括号那一段。纯文字。
        动词跟任务走（取回云端文件时是「正在取回文件」）。"""
        head = f"{getattr(self, '_verb', '') or '正在上传'} {self._label}".rstrip()
        if self._indeterminate or self._total <= 0:
            return head
        return f"{head}（{_mb(self._done)} / {_mb(self._total)} MB）"

    @property
    def fraction(self) -> float:
        return (self._done / self._total) if self._total > 0 else 0.0

    @property
    def is_indeterminate(self) -> bool:
        return self._indeterminate

    # ------------------------------------------------------------ 内部

    def _tick(self) -> None:
        self._angle = (self._angle + _STEP_DEG) % 360
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._indeterminate and not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()          # 藏起来就别再烧 CPU
        super().hideEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = max(1.5, self.width() * _PEN_RATIO)
        inset = width / 2 + 0.5
        rect = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)
        colors = tokens()
        track = QPen(QColor(colors["border.ctrl"]))
        track.setWidthF(width)
        p.setPen(track)
        p.drawEllipse(rect)
        arc = QPen(QColor(colors["accent.primary"]))
        arc.setWidthF(width)
        arc.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(arc)
        # Qt 的角度单位是 1/16 度，起点在三点钟方向、逆时针为正；取负号顺时针画
        if self._indeterminate:
            p.drawArc(rect, int(-self._angle * 16), int(-_SWEEP_DEG * 16))
        elif self._total > 0 and self._done > 0:
            p.drawArc(rect, 90 * 16, int(-(self._done / self._total) * 360 * 16))
        p.end()

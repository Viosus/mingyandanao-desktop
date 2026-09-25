"""转圈：耗时操作跑着的时候，屏幕上有个东西在动（2026-09-15 用户「加载的时候要有转圈的动画」）。

在此之前全仓**没有任何加载指示**——没有 QProgressBar、没有 QMovie、连等待光标都没有。
耗时操作（识别扫描件打视觉模型几十秒、读 20MB 图纸十几秒、跑核对）只靠改一行
QLabel 文字说「正在……」。字不会动，人分不出"在跑"和"卡死了"。

**为什么自己画而不用字符拼**：`◐◓◑` `⣾⣽` 这种转圈是象形字符，铁律 5 禁的就是它，
`tests/test_plain_text_ui.py` 也扫得到。QPainter 画的圆弧不是文字，不在那条规矩的射程里
（先例：`ui/widgets/eye_assistant.py` 那只眼睛是自绘动画，画法在 `eye_paint.py`）。
用户当天同时拍板「禁 emoji 继续，只放行界面元素」——这就是界面元素那一类。

**必须守住的一条：停下来的时候真的要把定时器停掉。**
一个常驻的 33ms 定时器会让整个进程永远不空闲（任务管理器上看得见），
而转圈这种控件天然是"绝大多数时间藏着"。所以 `stop()` 与 `hideEvent` 都停表，
`showEvent` 只在还标着忙的时候才重新开表。

颜色走 `accent.primary`（与主题同步），**每次重画现取**——设置页切深浅主题时
不必特地来通知这个控件。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from bll.widgets.theme import tokens

#: 帧间隔（毫秒）。33ms ≈ 30 帧/秒：肉眼已经很顺，又不至于让 CPU 空转得厉害。
_FRAME_MS = 33
#: 每帧转多少度。30 帧/秒 × 12° = 一圈一秒。
_STEP_DEG = 12
#: 画笔占直径的比例
_PEN_RATIO = 0.14


class BusySpinner(QWidget):
    """一段绕圈转的圆弧。默认藏着，`start()` 才出现。"""

    def __init__(self, parent: QWidget | None = None, *, size: int = 16) -> None:
        super().__init__(parent)
        self.setObjectName("busySpinner")
        self.setFixedSize(size, size)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._angle = 0
        self._active = False
        self._timer = QTimer(self)
        self._timer.setInterval(_FRAME_MS)
        self._timer.timeout.connect(self._tick)
        self.hide()

    # ------------------------------------------------------------ 开关

    def start(self) -> None:
        """开始转，并让自己显示出来。重复调无害。"""
        self._active = True
        self.show()
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        """停下并藏起来。**表一定要停**，见文件头。"""
        self._active = False
        self._timer.stop()
        self.hide()

    def is_spinning(self) -> bool:
        return self._active

    # ------------------------------------------------------------ 内部

    def _tick(self) -> None:
        self._angle = (self._angle + _STEP_DEG) % 360
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._active and not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        # 藏起来就别再烧 CPU 了（父页面切走、整窗口最小化都会走到这里）
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = max(1.5, self.width() * _PEN_RATIO)
        pen = QPen(QColor(tokens()["accent.primary"]))
        pen.setWidthF(width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        inset = width / 2 + 0.5
        rect = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)
        # Qt 的角度单位是 1/16 度，起点在三点钟方向、逆时针为正；取负号顺时针转
        p.drawArc(rect, int(-self._angle * 16), int(-270 * 16))
        p.end()


class BusyHintRow(QWidget):
    """「转圈 + 一句话」的横排：把页面上已有的那个提示 QLabel 包进来，左边多一个转圈。

    用法（页面里原先是 `v.addWidget(self._hint)`）::

        self._busy = BusyHintRow(self._hint)
        v.addWidget(self._busy)
        ...
        self._busy.set_busy(True)      # 开工作线程时
        self._busy.set_busy(False)     # done 信号里，**成功失败两条路都要调**

    标签仍然由页面自己 `setText`，本控件一个字都不改——「正在……」那句话是谁写的
    还是谁写，这里只负责让旁边那个圈转起来。
    """

    def __init__(self, label: QLabel, parent: QWidget | None = None, *,
                 size: int = 16) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.spinner = BusySpinner(self, size=size)
        row.addWidget(self.spinner, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(label, 1)
        self.label = label

    def set_busy(self, on: bool) -> None:
        self.spinner.start() if on else self.spinner.stop()

    def is_busy(self) -> bool:
        return self.spinner.is_spinning()

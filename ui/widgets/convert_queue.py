"""整理页的转换队列那一栏（2026-10-21，任务本身在 `activity/format_queue.py`）。

一条任务一行：
    第一行  名字（来源文件名 + 目标 / 版式，数据，长了从中间省略、全名在悬停里）  状态（排队中 / 在转 / 待补 N 格 /
            转好了 / 没转成 / 停下了）
    第二行  分步进度：走过的那一步前面一枚**画出来的勾**、当前那一步前面一个转圈（`BusySpinner`）、没到的一枚空圈。
            排队中的一条不摆这一行。
悬停：名字那一格是全名（数据）；状态那一格是这一条的结果那一句（没转成的是原因，数据）。
**界面上只有名字、数据、结果**（铁律 12）：没有「排队中，稍后自动开始」这类说明；勾与圈是 QPainter 画的
界面元素，文案里一个象形字符都没有（铁律 5，`tests/test_plain_text_ui.py` 那条判据）。

控件不认任务对象（ui 不 import activity）：页面把每一行要摆的几样交过来（`show_job`），点了哪一行用编号告诉页面
（`clicked` / `activated` / `menu_requested`）。点一下、双击、右键各做什么由页面定。
空着时整栏藏起来（不占地方）；最多摆 `VISIBLE_ROWS` 行高，再多在框里滚。
样式只用现成的 `infoText` / `warnText` 两个类（不另起 qss）。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QSize, Qt, Signal
from PySide6.QtGui import QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.widgets.busy_spinner import BusySpinner
from ui.widgets.line_icons import token_color
from ui.widgets.tips import data_tip

#: 框里最多摆几行高，再多就在框里滚
VISIBLE_ROWS = 4


class _StepMark(QWidget):
    """一步前面那一枚：走过了画一个勾，没到画一枚空圈（QPainter，颜色现取，换主题不用通知）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        side = T.px(14)
        self.setFixedSize(side, side)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.done = False

    def set_done(self, done: bool) -> None:
        if bool(done) != self.done:
            self.done = bool(done)
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        if self.done:
            pen = QPen(token_color("accent.primary"))
            pen.setWidthF(max(1.6, w * 0.14))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            path = QPainterPath(QPointF(w * 0.18, h * 0.52))
            path.lineTo(QPointF(w * 0.42, h * 0.76))
            path.lineTo(QPointF(w * 0.84, h * 0.26))
            p.drawPath(path)
        else:
            pen = QPen(token_color("text.faint"))
            pen.setWidthF(1.2)
            p.setPen(pen)
            r = min(w, h) * 0.28
            p.drawEllipse(QPointF(w / 2, h / 2), r, r)
        p.end()


class _Step(QWidget):
    """一步：勾 / 圈 / 转圈三选一 + 步骤名。"""

    def __init__(self, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(T.px(3))
        self.mark = _StepMark(self)
        row.addWidget(self.mark)
        self.spinner = BusySpinner(self, size=T.px(14))
        row.addWidget(self.spinner)
        self.label = QLabel(name, self)
        self.label.setObjectName("formatQueueStep")
        self.label.setProperty("class", "infoText")
        row.addWidget(self.label)
        self.name = name

    def show_as(self, how: str) -> None:
        """"done" / "now" / "todo"。"""
        if how == "now":
            self.mark.hide()
            self.spinner.start()
        else:
            self.spinner.stop()
            self.mark.set_done(how == "done")
            self.mark.show()


class _JobRow(QFrame):
    """队里的一行。点一下 / 双击 / 右键各发一个信号，带着这一行的编号。"""

    clicked = Signal(int)
    activated = Signal(int)
    menu_requested = Signal(int, QPoint)

    def __init__(self, seq: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.seq = int(seq)
        self.setObjectName("formatQueueRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(4), T.px(3), T.px(4), T.px(3))
        col.setSpacing(T.px(1))
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(T.px(6))
        self.name_label = QLabel("", self)
        self.name_label.setObjectName("formatQueueName")
        # 名字长了从中间省略（`_fit_name`），别把这一栏撑宽
        self.name_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        top.addWidget(self.name_label, 1)
        self.state_label = QLabel("", self)
        self.state_label.setObjectName("formatQueueState")
        self.state_label.setProperty("class", "infoText")
        top.addWidget(self.state_label, 0)
        col.addLayout(top)
        self.steps_box = QWidget(self)
        self._steps_row = QHBoxLayout(self.steps_box)
        self._steps_row.setContentsMargins(0, 0, 0, 0)
        self._steps_row.setSpacing(T.px(8))
        self._steps_row.addStretch(1)
        col.addWidget(self.steps_box)
        self.steps: list[_Step] = []
        self.full_name = ""
        self.tip = ""

    # ---------------------------------------------------------------- 摆

    def show_job(self, name: str, state: str, marks, tip: str = "", tone: str = "") -> None:
        self.full_name = str(name or "")
        self.tip = str(tip or "")
        self._fit_name()
        self.state_label.setText(str(state or ""))
        want = "warnText" if tone == "warn" else "infoText"
        if self.state_label.property("class") != want:
            self.state_label.setProperty("class", want)
            style = self.state_label.style()
            style.unpolish(self.state_label)
            style.polish(self.state_label)
        data_tip(self.state_label, self.tip)
        marks = list(marks or [])
        names = [m[0] for m in marks]
        if names != [s.name for s in self.steps]:
            for step in self.steps:
                step.spinner.stop()
                self._steps_row.removeWidget(step)
                step.deleteLater()
            self.steps = []
            for i, step_name in enumerate(names):
                step = _Step(step_name, self.steps_box)
                self._steps_row.insertWidget(i, step)
                self.steps.append(step)
        for step, (_name, how) in zip(self.steps, marks):
            step.show_as(how)
        self.steps_box.setVisible(bool(marks))

    def _fit_name(self) -> None:
        width = max(T.px(40), self.name_label.width())
        shown = QFontMetrics(self.name_label.font()).elidedText(
            self.full_name, Qt.TextElideMode.ElideMiddle, width)
        self.name_label.setText(shown)
        data_tip(self.name_label, self.full_name if shown != self.full_name else "")

    def stop_spinners(self) -> None:
        for step in self.steps:
            step.spinner.stop()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.full_name:
            self._fit_name()

    # ---------------------------------------------------------------- 点

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.seq)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.seq)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        self.menu_requested.emit(self.seq, event.globalPos())
        event.accept()


class ConvertQueue(QWidget):
    """队列那一栏：一个名字 + 一张清单。`show_job` 加 / 改一行，`drop_job` 拿掉一行。"""

    clicked = Signal(int)
    activated = Signal(int)
    menu_requested = Signal(int, QPoint)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("formatQueue")
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(4))
        title = QLabel("转换队列", self)
        title.setProperty("class", "infoText")
        col.addWidget(title)
        self._list = QListWidget(self)
        self._list.setObjectName("formatQueueList")
        self._list.setFrameShape(QFrame.Shape.NoFrame)
        self._list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._list.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._list.viewport().installEventFilter(self)
        col.addWidget(self._list)
        #: 编号 → (清单那一项, 那一行)
        self._rows: dict[int, tuple[QListWidgetItem, _JobRow]] = {}
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.hide()

    # ---------------------------------------------------------------- 对外

    def show_job(self, seq: int, name: str, state: str, marks, tip: str = "", tone: str = "") -> None:
        """加一行（没有这一号时，摆在最下面）或改那一行。"""
        got = self._rows.get(int(seq))
        if got is None:
            item = QListWidgetItem()
            self._list.addItem(item)
            row = _JobRow(seq)
            row.clicked.connect(self.clicked)
            row.activated.connect(self.activated)
            row.menu_requested.connect(self.menu_requested)
            self._list.setItemWidget(item, row)
            self._rows[int(seq)] = (item, row)
        else:
            item, row = got
        row.show_job(name, state, marks, tip, tone)
        self._relayout()

    def drop_job(self, seq: int) -> None:
        got = self._rows.pop(int(seq), None)
        if got is None:
            return
        item, row = got
        row.stop_spinners()
        self._list.takeItem(self._list.row(item))
        row.deleteLater()
        self._relayout()

    # ---------------------------------------------------------------- 排

    def _relayout(self) -> None:
        width = self._list.viewport().width()
        total = 0
        heights = []
        for i in range(self._list.count()):
            item = self._list.item(i)
            row = self._list.itemWidget(item)
            if row is None:
                continue
            row.ensurePolished()
            h = max(row.sizeHint().height(), row.minimumSizeHint().height())
            item.setSizeHint(QSize(max(0, width), h))
            heights.append(h)
        for h in heights[:VISIBLE_ROWS]:
            total += h
        frame = self._list.frameWidth() * 2
        self._list.setFixedHeight(total + frame + (2 if heights else 0))
        self.setVisible(bool(heights))
        self.updateGeometry()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        from PySide6.QtCore import QEvent

        if obj is self._list.viewport() and event.type() == QEvent.Type.Resize:
            self._relayout()
        return super().eventFilter(obj, event)

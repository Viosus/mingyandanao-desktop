"""一步一步走的那一排（2026-11-24 从 `ui/widgets/convert_queue.py` 抽出来，「AI审单」三步工作流程也用）。

- `StepMark`：一步前面那一枚——走过了一个勾、没到一枚空圈、有问题一枚红圈（里面一竖一点）。QPainter 画的界面元素，
  文案里一个象形字符都没有（铁律 5，`tests/test_plain_text_ui.py` 那条判据）；颜色画的时候现取，换主题不用通知。
- `Step`：勾 / 圈 / 转圈三选一 + 步骤名（整理页转换队列一行底下那一串）。
- `WorkflowSteps`：一排几张卡片（「AI审单」：核对文件 → 找缺项 → 工艺审核），每张是 状态那一枚 + 名字 + 一句结果；
  点一张发 `picked(键)`，页面据此摆那一步的内容。当前那一张描主色的边，有问题的描红边（界面元素）。

**界面上只有名字、数据、结果**（铁律 12）：名字是步骤名，那一句是这一步做出来的结果（「缺 2 项」「发现 3 处对不上」），
不写怎么用、不写 AI 在干什么（2026-10-15）。控件不认业务对象（ui 不 import activity），状态与那一句由页面交过来。
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from bll.widgets.theme import T
from ui.widgets.busy_spinner import BusySpinner
from ui.widgets.line_icons import token_color
from ui.widgets.note_line import NoteLine

#: 四种状态（页面交过来的；`bll/inbox/audit_flow` 用同样四个词）
TODO, NOW, DONE, PROBLEM = "todo", "now", "done", "problem"


class StepMark(QWidget):
    """一步前面那一枚：done 画一个勾，todo 画一枚空圈，problem 画一枚红圈（里面一竖一点）。"""

    def __init__(self, parent: QWidget | None = None, *, side: int | None = None) -> None:
        super().__init__(parent)
        side = side or T.px(14)
        self.setFixedSize(side, side)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.how = TODO

    @property
    def done(self) -> bool:
        return self.how == DONE

    def set_done(self, done: bool) -> None:
        self.set_how(DONE if done else TODO)

    def set_how(self, how: str) -> None:
        how = how if how in (TODO, DONE, PROBLEM) else TODO
        if how != self.how:
            self.how = how
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        if self.how == DONE:
            pen = QPen(token_color("accent.primary"))
            pen.setWidthF(max(1.6, w * 0.14))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            path = QPainterPath(QPointF(w * 0.18, h * 0.52))
            path.lineTo(QPointF(w * 0.42, h * 0.76))
            path.lineTo(QPointF(w * 0.84, h * 0.26))
            p.drawPath(path)
        elif self.how == PROBLEM:
            color = token_color("state.error")
            pen = QPen(color)
            pen.setWidthF(max(1.4, w * 0.11))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            r = min(w, h) * 0.42
            p.drawEllipse(QPointF(w / 2, h / 2), r, r)
            p.drawLine(QPointF(w / 2, h * 0.28), QPointF(w / 2, h * 0.56))
            p.drawPoint(QPointF(w / 2, h * 0.72))
        else:
            pen = QPen(token_color("text.faint"))
            pen.setWidthF(1.2)
            p.setPen(pen)
            r = min(w, h) * 0.28
            p.drawEllipse(QPointF(w / 2, h / 2), r, r)
        p.end()


class Step(QWidget):
    """一步：勾 / 圈 / 转圈三选一 + 步骤名（整理页转换队列）。`label_name`：名字那一格的 objectName。"""

    def __init__(self, name: str, parent: QWidget | None = None, *, label_name: str = "formatQueueStep") -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(T.px(3))
        self.mark = StepMark(self)
        row.addWidget(self.mark)
        self.spinner = BusySpinner(self, size=T.px(14))
        row.addWidget(self.spinner)
        self.label = NoteLine(name, self)
        self.label.setObjectName(label_name)
        row.addWidget(self.label)
        self.name = name

    def show_as(self, how: str) -> None:
        """"done" / "now" / "todo" / "problem"。"""
        if how == NOW:
            self.mark.hide()
            self.spinner.start()
        else:
            self.spinner.stop()
            self.mark.set_how(how)
            self.mark.show()


class _StepCard(QWidget):
    """一排里的一张：状态那一枚（或转圈）+ 名字（加粗）/ 下面一句结果（一行，放不下末尾省略、全文在悬停里）。"""

    clicked = Signal()

    def __init__(self, key: str, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        self.setObjectName("workflowStep")
        self.setAccessibleName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.how = TODO
        self.current = False
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(10), T.px(8), T.px(10), T.px(8))
        col.setSpacing(T.px(2))
        head = QHBoxLayout()
        head.setSpacing(T.px(6))
        self.step = Step(name, self, label_name="workflowStepName")
        font = QFont(self.step.label.font())
        font.setBold(True)
        self.step.label.setFont(font)
        head.addWidget(self.step)
        head.addStretch(1)
        col.addLayout(head)
        self.said = NoteLine("", self)
        self.said.setObjectName("workflowStepSaid")
        self.said.setProperty("class", "infoText")
        col.addWidget(self.said)
        self.step.show_as(TODO)

    def set_state(self, how: str, said: str = "") -> None:
        self.how = how
        self.step.show_as(how)
        self.said.setText(str(said or ""))
        self.update()

    def set_current(self, on: bool) -> None:
        if bool(on) != self.current:
            self.current = bool(on)
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = 2.0 if (self.current or self.how == PROBLEM) else 1.0
        rect = QRectF(self.rect()).adjusted(width / 2, width / 2, -width / 2, -width / 2)
        token = "state.error" if self.how == PROBLEM else ("accent.primary" if self.current else "border.card")
        pen = QPen(token_color(token))
        pen.setWidthF(width)
        p.setPen(pen)
        p.setBrush(token_color("bg.card"))
        radius = float(T.px(8))
        p.drawRoundedRect(rect, radius, radius)
        p.end()


class WorkflowSteps(QWidget):
    """一排几张步骤卡片。`steps` = [(键, 名字)…]（照先后）。"""

    picked = Signal(str)

    def __init__(self, steps, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("workflowSteps")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(T.px(8))
        self._cards: dict[str, _StepCard] = {}
        for i, (key, name) in enumerate(steps or ()):
            if i:
                gap = QLabel("")
                gap.setFixedWidth(T.px(2))
                row.addWidget(gap)
            card = _StepCard(str(key), str(name), self)
            card.clicked.connect(lambda k=str(key): self._on_pick(k))
            row.addWidget(card, 1)
            self._cards[str(key)] = card
        self._current = ""

    def keys(self) -> list[str]:
        return list(self._cards)

    def card(self, key: str) -> _StepCard | None:
        return self._cards.get(key)

    def set_state(self, key: str, how: str, said: str = "") -> None:
        card = self._cards.get(key)
        if card is not None:
            card.set_state(how, said)

    def state(self, key: str) -> str:
        card = self._cards.get(key)
        return card.how if card is not None else ""

    def said(self, key: str) -> str:
        card = self._cards.get(key)
        return card.said.text() if card is not None else ""

    def set_current(self, key: str) -> None:
        self._current = key if key in self._cards else ""
        for k, card in self._cards.items():
            card.set_current(k == self._current)

    def current(self) -> str:
        return self._current

    def _on_pick(self, key: str) -> None:
        self.set_current(key)
        self.picked.emit(key)


__all__ = ["DONE", "NOW", "PROBLEM", "TODO", "Step", "StepMark", "WorkflowSteps"]

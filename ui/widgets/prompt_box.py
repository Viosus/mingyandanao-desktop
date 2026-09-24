"""首页顶上那个大会话框：「有什么可以帮到你的吗？」（2026-09-24 明言大脑电脑版改版）。

照着得到1 顶上那个框摆，**逐个元素按意思翻**：
- 占位字：得到是「记录现在的想法…」，我们是用户定的「有什么可以帮到你的吗？」；
- 右上角「展开」：得到是把编辑框放大；我们是**去明言AI 页接着写**（话与附件都带过去，不替人发）；
- 左下角那排富文本键（图片 / 加粗 / 字色 / 斜体 / 列表）是给**笔记**用的，问 AI 用不上——
  只留意思对得上的那一个：**附件**（选文件交给明言AI 读）；
- 麦克风**不做**：本仓没有任何语音链路，摆一颗点不动的键就是骗人；
- 右下角发送：没字时灰、有字时是强调色。**Enter 发送，Shift+Enter 换行**（同对话页的手感）。

纯界面：发送 / 展开只发信号，发到哪儿由首页与壳层定。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import refresh_style
from ui.widgets.line_icons import IconButton, paint_icon, token_color

PLACEHOLDER = "有什么可以帮到你的吗？"


class SendButton(QPushButton):
    """发送键：圆角方块，没字时灰（得到那样）、有字时强调色，中间一个画出来的纸飞机。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("promptSend")
        self.setFixedSize(T.px(40), T.px(32))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("发给明言AI（Enter）")
        self.setAccessibleName("发送")

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            on = self.isEnabled()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(token_color("accent.primary" if on else "bg.disabled"))
            painter.drawRoundedRect(QRectF(self.rect()), T.px(8), T.px(8))
            s = float(T.px(16))
            box = QRectF((self.width() - s) / 2, (self.height() - s) / 2, s, s)
            paint_icon(painter, box, "send", token_color("text.inverse" if on else "text.faint"))
        finally:
            painter.end()


class AttachmentChip(QFrame):
    """框里挂着的一份附件：文件名 + 一个画出来的叉。"""

    removed = Signal(str)

    def __init__(self, path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.path = path
        self.setObjectName("attachmentChip")
        row = QHBoxLayout(self)
        row.setContentsMargins(T.px(8), T.px(2), T.px(2), T.px(2))
        row.setSpacing(T.px(2))
        label = QLabel(Path(path).name)
        label.setToolTip(path)
        row.addWidget(label)
        close = IconButton("close", f"不带「{Path(path).name}」了", size=T.px(20),
                           icon_size=T.px(10))
        close.clicked.connect(lambda: self.removed.emit(self.path))
        row.addWidget(close)


class PromptBox(QFrame):
    submitted = Signal(str, list)          # (话, 附件路径)
    expand_requested = Signal(str, list)

    def __init__(self, parent: QWidget | None = None, *, max_lines: int = 6) -> None:
        super().__init__(parent)
        self.setObjectName("promptBox")
        self.setProperty("focused", "false")
        self._paths: list[str] = []
        self._max_lines = max(2, int(max_lines))
        #: 测试时置 False：附件的文件对话框只建不弹
        self._exec_dialogs = True

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(14), T.px(10), T.px(10), T.px(10))
        col.setSpacing(T.px(6))

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self._input = QPlainTextEdit()
        self._input.setObjectName("promptInput")
        self._input.setPlaceholderText(PLACEHOLDER)
        self._input.setFrameShape(QFrame.Shape.NoFrame)
        self._input.textChanged.connect(self._sync)
        self._input.installEventFilter(self)
        top.addWidget(self._input, stretch=1)
        self._expand_btn = IconButton("expand", "去明言AI 页接着写（话与附件都带过去，不替你发）")
        self._expand_btn.clicked.connect(self._on_expand)
        top.addWidget(self._expand_btn, alignment=Qt.AlignmentFlag.AlignTop)
        col.addLayout(top)

        self._chips = QHBoxLayout()
        self._chips.setContentsMargins(0, 0, 0, 0)
        self._chips.setSpacing(T.px(6))
        self._chips.addStretch()
        col.addLayout(self._chips)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        self._attach_btn = IconButton("paperclip", "附上文件交给明言AI 读（也可以直接拖进来）")
        self._attach_btn.clicked.connect(self._pick_files)
        bottom.addWidget(self._attach_btn)
        bottom.addStretch()
        self._send_btn = SendButton()
        self._send_btn.clicked.connect(self._on_send)
        bottom.addWidget(self._send_btn)
        col.addLayout(bottom)
        self._sync()

    # ---- 文字 ----

    def text(self) -> str:
        return self._input.toPlainText()

    def set_text(self, text: str) -> None:
        self._input.setPlainText(text or "")
        cursor = self._input.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self._input.setTextCursor(cursor)

    def clear(self) -> None:
        self._input.clear()
        for path in list(self._paths):
            self.remove_path(path)

    def focus_input(self) -> None:
        self._input.setFocus()

    def _sync(self) -> None:
        self._send_btn.setEnabled(bool(self._input.toPlainText().strip() or self._paths))
        self._send_btn.update()
        lines = max(2, min(self._max_lines, int(self._input.document().blockCount())))
        line_h = self._input.fontMetrics().lineSpacing()
        self._input.setFixedHeight(int(lines * line_h + T.px(14)))

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is getattr(self, "_input", None):
            if event.type() == QEvent.Type.KeyPress and hasattr(event, "key"):
                if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                        return False                      # Shift+Enter 换行
                    self._on_send()
                    return True
            elif event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
                self.setProperty("focused", "true" if event.type() == QEvent.Type.FocusIn
                                 else "false")
                refresh_style(self)
        return super().eventFilter(obj, event)

    # ---- 附件 ----

    def paths(self) -> list[str]:
        return list(self._paths)

    def add_paths(self, paths) -> None:
        for p in paths or []:
            p = str(p)
            if p and p not in self._paths:
                self._paths.append(p)
                chip = AttachmentChip(p)
                chip.removed.connect(self.remove_path)
                self._chips.insertWidget(self._chips.count() - 1, chip)
        self._sync()

    def remove_path(self, path: str) -> None:
        if path in self._paths:
            self._paths.remove(path)
        for i in range(self._chips.count()):
            w = self._chips.itemAt(i).widget()
            if isinstance(w, AttachmentChip) and w.path == path:
                self._chips.removeWidget(w)
                w.setParent(None)
                w.deleteLater()
                break
        self._sync()

    def _pick_files(self) -> None:
        if not self._exec_dialogs:
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "选文件交给明言AI", "", "所有文件 (*.*)")
        self.add_paths(paths)

    # ---- 发出去 ----

    def _on_send(self) -> None:
        text = self._input.toPlainText().strip()
        if not text and not self._paths:
            return
        self.submitted.emit(text, list(self._paths))

    def _on_expand(self) -> None:
        self.expand_requested.emit(self._input.toPlainText().strip(), list(self._paths))

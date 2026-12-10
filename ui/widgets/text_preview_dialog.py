"""只读看一份文档的字（2026-12-07 用户第 9 条：「整理功能里面需要有文件预览」）。

Word、老版 Word、RTF、文本：字由 `bll/widgets/preview_kind.text_of` 读好交进来，这里只摆。底下「用电脑程序打开」交给电脑上的程序
看原样。正文是数据；名字只有窗题「预览：文件名」与两颗键。多行框交给 `keep_lines`（铁律 13）。
"""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QHBoxLayout, QPlainTextEdit, QPushButton, QVBoxLayout

from bll.widgets.theme import T
from bll.widgets.viewer_text import docx_title
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.min_rows import keep_lines
from ui.widgets.table_preview_dialog import CLOSE_NAME, OPEN_NAME


class TextPreviewDialog(QDialog):
    def __init__(self, name: str, text: str, *, path: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("textPreview")
        self.setWindowTitle(docx_title(name))
        self._path = str(path or "")
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(8), T.px(8), T.px(8), T.px(8))
        self.view = QPlainTextEdit()
        self.view.setObjectName("textPreviewBody")
        self.view.setReadOnly(True)
        self.view.setPlainText(str(text or ""))
        keep_lines(self.view, 12)
        col.addWidget(self.view, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        if self._path:
            external = QPushButton(OPEN_NAME)
            set_btn_role(external, "ghost")
            external.clicked.connect(self._open_outside)
            row.addWidget(external)
        close = QPushButton(CLOSE_NAME)
        set_btn_role(close, "ghost")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        col.addLayout(row)
        wire_button_cursors(self)
        self.resize(T.px(820), T.px(640))

    def _open_outside(self) -> None:
        from bll.files_open import open_file

        open_file(self._path)

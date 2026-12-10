"""「更新公告」那一扇窗（2026-12-07 用户：「每一次发版都必须在标题栏右上角发布更新公告」）。

标题栏「公告」点开、或更新之后第一次打开自动弹一次（`activity/main_window.show_release_notes`）。摆的是随包
`config/prompt_release_notes.md` 的每一节（`bll/release_notes.read`），最新的在最上面；没看过的那几节摆在前面那一段，
看过的接在后面。窗里只有正文与「知道了」，关窗就算看过（由调用方记，`bll/release_notes.mark_seen`）。

正文是数据（公告本身），登在 `tests/hint_allowlist.py` 的 `DATA_LABELS`（`releaseNotesText`）——这是铁律 12 下用户点名要回来的
一处，只在这一份文件里写用法说明以外的东西。只读的多行框按铁律 13 交给 `keep_lines`（起码看得见十几行）。
QDialog 不是 QMessageBox（PySide2 + offscreen 上后者必段错误）。纯文字（铁律 5）。
"""

from __future__ import annotations

from html import escape

from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QTextBrowser, QVBoxLayout

from bll.release_notes import CLOSE_NAME, DIALOG_TITLE, EMPTY_SAID, Section
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.min_rows import keep_lines

#: 正文框起码看得见几行
MIN_LINES = 14


def notes_html(sections: list[Section]) -> str:
    """每一节一个加粗的标题，下面每条一段；字一律转义（公告是我们写的，照样不许冒出标记）。"""
    parts = []
    for s in sections:
        parts.append(f"<p style='margin-top:10px;margin-bottom:4px'><b>{escape(s.heading)}</b></p>")
        for line in s.lines:
            parts.append(f"<p style='margin-top:2px;margin-bottom:2px'>{escape(line)}</p>")
    return "".join(parts)


class ReleaseNotesDialog(QDialog):
    """`ReleaseNotesDialog(sections)`：sections 已按「最新在前」排好（调用方把没看过的排在前面）。"""

    def __init__(self, sections: list[Section], parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("releaseNotes")
        self.setWindowTitle(DIALOG_TITLE)
        self.setModal(True)
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(10))
        self.text = QTextBrowser()
        self.text.setObjectName("releaseNotesText")
        self.text.setOpenLinks(False)
        self.text.setHtml(notes_html(sections) or f"<p>{escape(EMPTY_SAID)}</p>")
        keep_lines(self.text, MIN_LINES)
        col.addWidget(self.text, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.ok = QPushButton(CLOSE_NAME)
        set_btn_role(self.ok, "primary")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        row.addWidget(self.ok)
        col.addLayout(row)
        wire_button_cursors(self)
        self.setMinimumWidth(T.px(520))

    def plain_text(self) -> str:
        return self.text.toPlainText()

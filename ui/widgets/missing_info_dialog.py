"""转格式遇到缺漏信息时的确认窗（2026-09-20 用户：「如果 ai 转格式遇到缺漏信息，
需要弹窗向用户确认」）。

在此之前缺漏只写进提示条那一句话里——人拿到的是一份已经落好的单据，缺了哪几格要自己
从一长串「要注意的」里读出来，而那句话还可能被别的提示挤掉。现在**落文件之前**先问一次。

为什么做成可以就地填、而不是只有「知道了」一个键：铁律 2 的口径是「参数原值回显给用户，
点确认才执行」——只让人确认、不让人改，人看见「需方空着」也只能取消重来，
而他手里明明就有那个名字。**人填进去的值优先于模型**（也优先于空着）。

三条别退回去的：
1. **一个格子都不替人填**（铁律 3）：编辑框一律**空着**开，占位文字只说「表上写着什么」。
   预填一个猜出来的值，人一路回车就把猜的值印进要签章的单据里了。
2. **「取消」是真的不出文件**，不是「出一份再说」——半份单据比没有单据糟。
3. **`QDialog` 不是 `QMessageBox`**：后者在 PySide2 + offscreen 上必段错误
   （CLAUDE.md 那条），而这扇窗要进 Win7 弹窗关。

零业务逻辑：它只负责把 `asks` 摆出来、把人填的收回去。判据在 `any_export.DocPlan`。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

#: 一次最多摆多少格。再多就不是「确认缺漏」而是让人重录一遍单据了，
#: 超出的部分如实说一句，不静默截断。
MAX_ASKS = 20


class MissingInfoDialog(QDialog):
    """「这几格没读出来，要不要就这样出」。`filled()` 给人填进去的那几格。"""

    def __init__(self, title: str, asks, flags, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("有几格没读出来")
        self._asks = list(asks or [])[:MAX_ASKS]
        self._cut = max(0, len(asks or []) - MAX_ASKS)
        self._edits: dict[str, QLineEdit] = {}
        self._build(title, list(flags or []))

    def _build(self, title: str, flags: list[str]) -> None:
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)

        head = QLabel(f"要出的是《{title}》。下面这几格没能从原件里读出来——"
                      "现在填进去，或者留空就这样出（留空的格子在单据上也空着，不会编数）。")
        head.setWordWrap(True)
        v.addWidget(head)

        if self._asks:
            inner = QWidget()
            form = QFormLayout(inner)
            form.setContentsMargins(0, 0, 0, 0)
            form.setSpacing(6)
            for key, label, value in self._asks:
                edit = QLineEdit()
                # **空着开**：预填一个猜的值，人一路回车就把它印进要签章的单据（铁律 3）
                edit.setText(str(value or ""))
                edit.setPlaceholderText("没读出来，可以填；留空就空着")
                self._edits[key] = edit
                form.addRow(QLabel(str(label or key)), edit)
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setWidget(inner)
            area.setMinimumHeight(min(320, 40 + 34 * len(self._asks)))
            v.addWidget(area)
        else:
            none = QLabel("没有空着的格子。")
            none.setProperty("class", "infoText")
            v.addWidget(none)

        if self._cut:
            more = QLabel(f"另有 {self._cut} 格没列出来（一次最多列 {MAX_ASKS} 格），"
                          "它们在单据上会空着。")
            more.setWordWrap(True)
            more.setProperty("class", "infoText")
            v.addWidget(more)

        if flags:
            said = QLabel("还要注意：" + "；".join(flags))
            said.setWordWrap(True)
            said.setProperty("class", "infoText")
            said.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            v.addWidget(said)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("就这样出")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("先不出")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    def filled(self) -> dict:
        """人真填了字的那几格。**空的不返回**——空与「没填」在下游是一回事。"""
        out = {}
        for key, edit in self._edits.items():
            said = edit.text().strip()
            if said:
                out[key] = said
        return out

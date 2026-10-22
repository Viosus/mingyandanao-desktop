"""报价页的两扇小窗（2026-10-21 独立报价功能 P1）：粘贴规格建报价单、加一项整单项。

QDialog 不是 QMessageBox（后者在 PySide2 + offscreen 上必段错误），两扇都进了 Win7 弹窗关
（`tools/win7_dialog_sweep.py`）。零业务逻辑：读规格、算价都在 `bll/quote`，这里只收字。

铁律 12：窗里只有名字——标题就是要做的事，输入框的占位只写缺掉的那个字段名，没有一句说明。
缺省键是确认那一颗，「取消」不当缺省键（同 `order_picker_dialog` 2026-09-24 那条：在输入框里按回车点下去的
不能是「取消」）。粘贴框里回车是换行，不提交。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.tips import bare_placeholder, name_tip


def _buttons(dialog: QDialog, confirm_text: str) -> tuple[QHBoxLayout, QPushButton]:
    row = QHBoxLayout()
    row.addStretch()
    cancel = QPushButton("取消")
    set_btn_role(cancel, "muted")
    cancel.setAutoDefault(False)
    cancel.setDefault(False)
    cancel.clicked.connect(dialog.reject)
    row.addWidget(cancel)
    ok = QPushButton(confirm_text)
    set_btn_role(ok, "primary")
    ok.setAutoDefault(True)
    ok.setDefault(True)
    ok.clicked.connect(dialog.accept)
    row.addWidget(ok)
    return row, ok


class PasteSpecDialog(QDialog):
    """粘贴一段规格建报价单：客户、标题、规格原文。`values()` → (客户, 标题, 规格原文)。"""

    def __init__(self, parent: QWidget | None = None, *, customer: str = "") -> None:
        super().__init__(parent)
        self.setObjectName("quotePasteDialog")
        self.setWindowTitle("粘贴规格")
        self.setMinimumSize(T.px(520), T.px(420))
        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(12))
        v.setSpacing(T.px(8))
        top = QHBoxLayout()
        self._customer = QLineEdit(customer)
        bare_placeholder(self._customer, "客户")
        self._title = QLineEdit()
        bare_placeholder(self._title, "标题")
        top.addWidget(self._customer, 1)
        top.addWidget(self._title, 1)
        v.addLayout(top)
        self._text = QPlainTextEdit()
        self._text.setObjectName("quotePasteText")
        name_tip(self._text, "规格")
        v.addWidget(self._text, 1)
        row, self._ok = _buttons(self, "建报价单")
        v.addLayout(row)
        wire_button_cursors(self)
        self._text.textChanged.connect(self._sync)
        self._sync()

    def _sync(self) -> None:
        self._ok.setEnabled(bool(self._text.toPlainText().strip()))

    def values(self) -> tuple[str, str, str]:
        return self._customer.text().strip(), self._title.text().strip(), self._text.toPlainText()


class WholeItemDialog(QDialog):
    """加一项整单项（包装、运费、一次性费用）：名称、金额。`values()` → (名称, 金额原文)。"""

    def __init__(self, parent: QWidget | None = None, *, name: str = "", amount: str = "") -> None:
        super().__init__(parent)
        self.setObjectName("quoteWholeItemDialog")
        self.setWindowTitle("整单项")
        self.setMinimumWidth(T.px(360))
        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(12))
        v.setSpacing(T.px(8))
        self._name = QLineEdit(name)
        bare_placeholder(self._name, "名称")
        self._amount = QLineEdit(amount)
        bare_placeholder(self._amount, "金额")
        v.addWidget(self._name)
        v.addWidget(self._amount)
        row, self._ok = _buttons(self, "确定")
        v.addLayout(row)
        wire_button_cursors(self)
        self._name.textChanged.connect(self._sync)
        self._sync()

    def _sync(self) -> None:
        self._ok.setEnabled(bool(self._name.text().strip()))

    def values(self) -> tuple[str, str]:
        return self._name.text().strip(), self._amount.text().strip()

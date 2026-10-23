"""报价页的两扇小窗：加一项整单项（2026-10-21）、看「相关知识」（2026-10-22）。

2026-10-22 报价页收成两块：「粘贴规格」那扇窗删了——规格直接写在「要报价的文件」框底下的「规格」小框里。

QDialog 不是 QMessageBox（后者在 PySide2 + offscreen 上必段错误），两扇都进了 Win7 弹窗关
（`tools/win7_dialog_sweep.py`）。零业务逻辑：读规格、算价都在 `bll/quote`，这里只收字。

铁律 12：窗里只有名字——标题就是要做的事，输入框的占位只写缺掉的那个字段名，没有一句说明。
缺省键是确认那一颗，「取消」不当缺省键（同 `order_picker_dialog` 2026-09-24 那条：在输入框里按回车点下去的
不能是「取消」）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.tips import bare_placeholder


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


class QuoteKnowledgeDialog(QDialog):
    """「相关知识」：公司知识里标了用在报价上的页（`bll/quote/knowledge.py`），上面标题、下面正文，只读。

    `pages` 是 `(标题, 正文)`；一页都没有时摆 `why`（读不出的原因，或「没有用在报价上的公司知识。」）。
    不动任何一块钱（2026-10-22 用户只选了「报价页上摆出来」「明言AI 报价时带上」）。
    """

    def __init__(self, pages: list[tuple[str, str]], why: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("quoteKnowledgeDialog")
        self.setWindowTitle("相关知识")
        self.setMinimumSize(T.px(560), T.px(460))
        self._pages = list(pages)
        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(12))
        v.setSpacing(T.px(8))
        self._empty = QLabel(why or ("" if self._pages else "没有用在报价上的公司知识。"))
        self._empty.setObjectName("quoteKnowledgeEmpty")
        self._empty.setWordWrap(True)
        self._empty.setVisible(not self._pages)
        v.addWidget(self._empty)
        split = QSplitter(Qt.Orientation.Vertical)
        self._list = QListWidget()
        self._list.setObjectName("quoteKnowledgeList")
        self._list.addItems([t for t, _b in self._pages])
        self._body = QPlainTextEdit()
        self._body.setObjectName("quoteKnowledgeBody")
        self._body.setReadOnly(True)
        split.addWidget(self._list)
        split.addWidget(self._body)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        split.setVisible(bool(self._pages))
        v.addWidget(split, 1)
        self._list.currentRowChanged.connect(self._show)
        row = QHBoxLayout()
        row.addStretch()
        close = QPushButton("关闭")
        set_btn_role(close, "muted")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        v.addLayout(row)
        wire_button_cursors(self)
        if self._pages:
            self._list.setCurrentRow(0)

    def _show(self, row: int) -> None:
        self._body.setPlainText(self._pages[row][1] if 0 <= row < len(self._pages) else "")

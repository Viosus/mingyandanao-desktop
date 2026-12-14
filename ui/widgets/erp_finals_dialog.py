"""「录进 ERP」挑哪几份已制合同、怎么录（2026-12-14）。

由来：用户「已制合同里面只读取一份文件用于录入erp是不合理的，有时需要录入多份」；拍板「合成一张、各录一张两样都要，
挑几份时人定」。原先这一扇是单选的「录哪一份」（`ChoiceDialog`），一次只录一份。

窗上只有名字（铁律 12）：问题、一列已制合同（每一份一个勾，缺省一个都不勾——「对不上就问人」那条，不替人挑；
右键选中几份打开的那几份先勾上，那是人自己选的）、底下三颗键「取消」「各录一张」「合成一张录」。
勾不到一份两颗都灰、只勾一份「合成一张录」灰（不说为什么灰）。缺省焦点在「取消」。
零业务逻辑：交回勾了第几份与怎么录（`MERGE` / `EACH`），读文件、核能不能合都在调用方（`activity/orders_activity`）。
QDialog 不是 QMessageBox（后者在 PySide2 + offscreen 上必段错误）；Win7 弹窗关真 exec 得到（`tools/win7_dialog_sweep.py`）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.widgets import erp_text
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.brain.choice_chips import button_text
from ui.widgets.min_rows import keep_rows
from ui.widgets.tips import item_data_tip

#: 交回的「怎么录」
MERGE = "merge"
EACH = "each"


class ErpFinalsDialog(QDialog):
    """`labels`：一份一行（给人看的名字）；`checked`：先勾上第几行。`picked()` 勾了第几行，`mode()` 点了哪一颗。"""

    def __init__(self, labels, *, checked=(), parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("erpFinalsDialog")
        self.setWindowTitle(erp_text.PUSH_TITLE)
        self.setModal(True)
        self.setMinimumWidth(T.px(420))
        self._mode = ""

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(18), T.px(16), T.px(18), T.px(14))
        col.setSpacing(T.px(8))
        head = QLabel(erp_text.PICK_MANY)
        head.setObjectName("erpFinalsTitle")
        head.setTextFormat(Qt.TextFormat.PlainText)
        col.addWidget(head)

        self._list = QListWidget()
        self._list.setObjectName("erpFinalsList")
        want = {int(i) for i in checked or ()}
        for i, label in enumerate(labels or ()):
            item = QListWidgetItem(str(label))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if i in want else Qt.CheckState.Unchecked)
            item_data_tip(item, str(label))
            self._list.addItem(item)
        self._list.itemChanged.connect(lambda _i: self._sync())
        keep_rows(self._list)
        col.addWidget(self._list, 1)

        bar = QHBoxLayout()
        bar.addStretch()
        self._cancel = QPushButton(button_text(erp_text.PUSH_CANCEL))
        self._cancel.setObjectName("erpFinalsCancel")
        set_btn_role(self._cancel, "ghost")
        self._cancel.clicked.connect(self.reject)
        bar.addWidget(self._cancel)
        self._each = QPushButton(erp_text.PICK_EACH)
        self._each.setObjectName("erpFinalsEach")
        set_btn_role(self._each, "ghost")
        self._each.clicked.connect(lambda: self._done(EACH))
        bar.addWidget(self._each)
        self._merge = QPushButton(erp_text.PICK_MERGE)
        self._merge.setObjectName("erpFinalsMerge")
        set_btn_role(self._merge, "primary")
        self._merge.clicked.connect(lambda: self._done(MERGE))
        bar.addWidget(self._merge)
        for btn in (self._each, self._merge):
            btn.setAutoDefault(False)
        self._cancel.setDefault(True)          # 录进 ERP 是往外写：缺省焦点在「取消」
        self._cancel.setFocus()
        col.addLayout(bar)
        self._sync()
        wire_button_cursors(self)

    def _sync(self) -> None:
        n = len(self.picked())
        self._each.setEnabled(n >= 1)
        self._merge.setEnabled(n >= 2)

    def _done(self, mode: str) -> None:
        if not self.picked():
            return
        self._mode = mode
        self.accept()

    def picked(self) -> list[int]:
        """勾了第几行（从 0 数，照先后）。"""
        return [i for i in range(self._list.count())
                if self._list.item(i).checkState() == Qt.CheckState.Checked]

    def mode(self) -> str:
        """点了哪一颗：`MERGE` / `EACH`；取消是空串。"""
        return self._mode

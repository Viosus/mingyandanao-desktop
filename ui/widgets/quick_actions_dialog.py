"""首页「你还可以」的管理窗（2026-10-26 用户：「首页『你还可以』板块……可以自行管理板块显示的功能」）。

一张清单列名册上全部的卡（`activity/home_actions.catalog`）：勾着的摆在首页上，没勾的不摆；先后就是首页上的先后——
选中一条点「上移」「下移」，或者按住拖。底下「确定」才算数，「取消」什么都不改。窗上只有名字（铁律 12）：
没有说明、没有副标题。

纯界面：收 (key, 名字, 摆不摆) 的单子，交回 (摆的 key 按先后, 不摆的 key)。写配置、重摆卡片是首页的事
（`HomeActivity.manage_quick_actions`）。QDialog 不是 QMessageBox（后者在 PySide2 + offscreen 上必段错误，
Win7 弹窗关真 exec 得到这一扇，`tools/win7_dialog_sweep.py`）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bll.widgets import quick_actions as qa
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.line_icons import IconButton

#: 窗上的几个名字在 `bll/widgets/quick_actions.py`（网页版首页那一扇同一份）
TITLE = qa.MANAGE_TITLE

_KEY_ROLE = Qt.ItemDataRole.UserRole


class QuickActionsDialog(QDialog):
    def __init__(self, entries, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("quickActionsDialog")
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.setMinimumSize(T.px(320), T.px(360))

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(10))

        body = QHBoxLayout()
        body.setSpacing(T.px(8))
        self._list = QListWidget()
        self._list.setObjectName("quickActionsList")
        self._list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self._list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        for key, title, shown in entries:
            item = QListWidgetItem(str(title))
            item.setData(_KEY_ROLE, str(key))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsDragEnabled)
            item.setCheckState(Qt.CheckState.Checked if shown else Qt.CheckState.Unchecked)
            self._list.addItem(item)
        if self._list.count():
            self._list.setCurrentRow(0)
        body.addWidget(self._list, 1)

        side = QVBoxLayout()
        side.setSpacing(T.px(6))
        self._up = IconButton("chevron-up", label=qa.MOVE_UP)
        self._up.clicked.connect(lambda: self.move_current(-1))
        side.addWidget(self._up)
        self._down = IconButton("chevron-down", label=qa.MOVE_DOWN)
        self._down.clicked.connect(lambda: self.move_current(1))
        side.addWidget(self._down)
        side.addStretch()
        body.addLayout(side)
        col.addLayout(body, 1)

        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton(qa.CANCEL)
        set_btn_role(cancel, "muted")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        ok = QPushButton(qa.OK)
        set_btn_role(ok, "primary")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        row.addWidget(ok)
        col.addLayout(row)

        self._list.currentRowChanged.connect(lambda _r: self._sync_moves())
        self._sync_moves()
        wire_button_cursors(self)

    def move_current(self, step: int) -> None:
        """选中那一条往上（-1）/ 往下（+1）挪一格。"""
        row = self._list.currentRow()
        target = row + int(step)
        if row < 0 or not (0 <= target < self._list.count()):
            return
        item = self._list.takeItem(row)
        self._list.insertItem(target, item)
        self._list.setCurrentRow(target)
        self._sync_moves()

    def _sync_moves(self) -> None:
        row = self._list.currentRow()
        self._up.setEnabled(row > 0)
        self._down.setEnabled(0 <= row < self._list.count() - 1)

    def choice(self) -> tuple[list[str], list[str]]:
        """(摆的 key 按先后, 不摆的 key)。"""
        shown, hidden = [], []
        for i in range(self._list.count()):
            item = self._list.item(i)
            key = str(item.data(_KEY_ROLE) or "")
            (shown if item.checkState() == Qt.CheckState.Checked else hidden).append(key)
        return shown, hidden


def demo_entries() -> list:
    """Win7 弹窗关用的示例单子（不读配置）。"""
    return [("export_contract", "导出合同", True), ("drawing_extract", "图纸信息提取", True),
            ("check_files", "核对文件", False)]

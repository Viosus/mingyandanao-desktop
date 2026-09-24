"""「确认一下」小窗：一句标题、一段话、两颗键（2026-09-24 改版时收成一份）。

已换过来的：表格右键「从列表中删除」、资源页的删除类确认、退出确认。**还没换的五处**
（`chat_activity.py`、`dict_activity.py` 两处、`excel_activity.py`、`kb_activity.py`）随它们
所在的页面改版时一起换——新代码一律用这里，不许再新增 QMessageBox。

为什么不再用 QMessageBox
------------------------
`QMessageBox.exec()` 在 PySide2 + offscreen 上**必段错误**（CLAUDE.md、doc 21 §4.2 留档，
与怎么关它无关、与是不是我们的代码无关），所以 `tools/win7_dialog_sweep.py` 那一关
**一个 QMessageBox 确认框都没真正 exec 过**——真机上会不会炸没有证据。改版要把资源页的右键
「从列表中删除」挂到卡片的「···」上、把「退出」挂到头像菜单上，入口变多了，不能再让它们
走一条验不了的路。这里是 QDialog，Win7 那一关真 exec 得到。

口径：
- 危险动作（删）用 `danger=True`：确认键走 fail 红，**缺省焦点落在「取消」**——
  手滑回车不该把东西删掉。
- 文字全是纯中文（铁律 5），按钮文字由调用方给，别写「OK / Cancel」。
- 零业务逻辑：它只问、只回一个真假。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors


class ConfirmDialog(QDialog):
    """`ConfirmDialog(parent, "删除客户", "删掉后……").exec()`，或者直接用 `ask(...)`。"""

    def __init__(self, parent: QWidget | None, title: str, body: str, *,
                 confirm_text: str = "确认", cancel_text: str = "取消",
                 danger: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("confirmDialog")
        self.setWindowTitle(title or "提示")
        self.setModal(True)
        self.setMinimumWidth(T.px(360))

        v = QVBoxLayout(self)
        v.setContentsMargins(T.px(20), T.px(18), T.px(20), T.px(16))
        v.setSpacing(T.px(14))

        self._body = QLabel(body or "")
        self._body.setObjectName("confirmBody")
        self._body.setWordWrap(True)
        self._body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self._body)

        row = QHBoxLayout()
        row.addStretch()
        self._cancel = QPushButton(cancel_text or "取消")
        set_btn_role(self._cancel, "muted")
        self._cancel.clicked.connect(self.reject)
        row.addWidget(self._cancel)
        self._ok = QPushButton(confirm_text or "确认")
        set_btn_role(self._ok, "fail" if danger else "primary")
        self._ok.clicked.connect(self.accept)
        row.addWidget(self._ok)
        v.addLayout(row)

        # 危险动作缺省焦点在「取消」：手滑一下回车不该把东西删掉
        default = self._cancel if danger else self._ok
        default.setDefault(True)
        default.setAutoDefault(True)
        default.setFocus()
        wire_button_cursors(self)

    def body_text(self) -> str:
        return self._body.text()


def ask(parent: QWidget | None, title: str, body: str, *, confirm_text: str = "确认",
        cancel_text: str = "取消", danger: bool = False) -> bool:
    """弹一次、等人点。点了确认键返回 True，其余（取消 / Esc / 关窗）一律 False。"""
    dlg = ConfirmDialog(parent, title, body, confirm_text=confirm_text,
                        cancel_text=cancel_text, danger=danger)
    # 直接比 1（= Accepted）：枚举转 int 在 PySide2 / PySide6 上口径不一，数字两边都认
    return int(dlg.exec()) == 1

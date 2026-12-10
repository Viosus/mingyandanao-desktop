"""客户资料对话框：查看 / 录入 / 修改一个客户的联系人、电话、地址、税号、开户行等（2026-09-05 第 4 条）。

字段名册与校验都在 bll/store/customers.py（EDITABLE_FIELDS / validate_field）；窗上的名字、只读那几行摆什么、
「改了哪几格」「存之前查什么」在 bll/widgets/customer_profile_text.py（2026-10-26 网页版第 2 期挪过去：网页版那扇
「客户资料」窗说同一套、判同一套）。本文件只摆控件。
纯文字，无图标（铁律 5）；校验不过在对话框里用中文说，不关窗。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QWidget,
)

from bll.store.customers import EDITABLE_FIELDS
from bll.widgets import customer_profile_text as cpt
from ui.styles.loader import wire_button_cursors
from ui.widgets.tips import bare_placeholder


class CustomerDialog(QDialog):
    """`row` 为 None 表示新建（name 可编辑）；否则改已有档案（name 只读）。"""

    def __init__(self, row: dict | None, *, name: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._row = dict(row or {})
        self.setWindowTitle(cpt.TITLE_EDIT if row else cpt.TITLE_NEW)
        self.setMinimumWidth(460)
        form = QFormLayout(self)

        # 左边已经有字段名「客户名称」，输入框不另写「（与营业执照一致）」这类说明（2026-09-28 铁律 12）
        self._name = QLineEdit(str(self._row.get("name") or name or ""))
        self._name.setReadOnly(bool(row))
        form.addRow(cpt.NAME_LABEL, self._name)

        if row:
            for _key, label, value in cpt.readonly_cells(self._row):
                lab = QLabel(value)
                lab.setProperty("class", "infoText")
                form.addRow(label, lab)

        self._editors: dict[str, QWidget] = {}
        start = cpt.editor_values(self._row)
        for key, label in EDITABLE_FIELDS:
            value = start[key]
            if key == "note":
                editor = QPlainTextEdit(value)
                editor.setFixedHeight(64)
            else:
                editor = QLineEdit(value)
                bare_placeholder(editor, cpt.MISSING)     # 缺值如实说（铁律 3），不是说明
            self._editors[key] = editor
            form.addRow(label, editor)

        self._problem = QLabel("")
        self._problem.setProperty("class", "infoText")
        self._problem.setWordWrap(True)
        form.addRow(self._problem)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(cpt.SAVE_TEXT)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(cpt.CANCEL_TEXT)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        wire_button_cursors(self)

    # ------------------------------------------------------------ 取值

    def name(self) -> str:
        return cpt.dialog_name(self._name.text())

    def values(self) -> dict:
        out: dict = {}
        for key, editor in self._editors.items():
            if isinstance(editor, QPlainTextEdit):
                out[key] = editor.toPlainText().strip()
            else:
                out[key] = editor.text().strip()
        return out

    def changed_values(self) -> dict:
        """只返回与打开时不同的字段（没动的不写库，免得把别处刚同步的值覆盖掉）。"""
        return cpt.changed_values(self._row, self.values())

    def _on_accept(self) -> None:
        said = cpt.problem(self.name(), self.values())
        if said:
            self._problem.setText(said)
            return
        self.accept()

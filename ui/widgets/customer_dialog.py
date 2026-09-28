"""客户资料对话框：查看 / 录入 / 修改一个客户的联系人、电话、地址、税号、开户行等（2026-09-05 第 4 条）。

字段名册与校验都在 bll/store/customers.py（EDITABLE_FIELDS / validate_field）；本文件只摆控件。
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

from bll.store.customers import EDITABLE_FIELDS, READONLY_FIELDS, SOURCE_ZH, validate_field
from ui.styles.loader import wire_button_cursors
from ui.widgets.tips import bare_placeholder


class CustomerDialog(QDialog):
    """`row` 为 None 表示新建（name 可编辑）；否则改已有档案（name 只读）。"""

    def __init__(self, row: dict | None, *, name: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._row = dict(row or {})
        self.setWindowTitle("客户资料" if row else "新建客户")
        self.setMinimumWidth(460)
        form = QFormLayout(self)

        # 左边已经有字段名「客户名称」，输入框不另写「（与营业执照一致）」这类说明（2026-09-28 铁律 12）
        self._name = QLineEdit(str(self._row.get("name") or name or ""))
        self._name.setReadOnly(bool(row))
        form.addRow("客户名称", self._name)

        if row:
            for key, label in READONLY_FIELDS:
                value = str(self._row.get(key) or "").strip()
                if key == "source":
                    value = SOURCE_ZH.get(value, value)
                lab = QLabel(value or "未提供")
                lab.setProperty("class", "infoText")
                form.addRow(label, lab)

        self._editors: dict[str, QWidget] = {}
        for key, label in EDITABLE_FIELDS:
            value = str(self._row.get(key) or "")
            if key == "note":
                editor = QPlainTextEdit(value)
                editor.setFixedHeight(64)
            else:
                editor = QLineEdit(value)
                bare_placeholder(editor, "未提供")     # 缺值如实说（铁律 3），不是说明
            self._editors[key] = editor
            form.addRow(label, editor)

        self._problem = QLabel("")
        self._problem.setProperty("class", "infoText")
        self._problem.setWordWrap(True)
        form.addRow(self._problem)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("保存")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        wire_button_cursors(self)

    # ------------------------------------------------------------ 取值

    def name(self) -> str:
        return " ".join(self._name.text().split())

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
        out = {}
        for key, value in self.values().items():
            if value != str(self._row.get(key) or "").strip():
                out[key] = value
        return out

    def _on_accept(self) -> None:
        if not self.name():
            self._problem.setText("客户名称不能为空。")
            return
        for key, value in self.values().items():
            _text, err = validate_field(key, value)
            if err:
                self._problem.setText(err)
                return
        self.accept()

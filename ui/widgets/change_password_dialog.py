"""「修改密码」那一扇小窗（2026-11-26 设置页「账号与权限」）：本人改自己的公司账号密码。

用户原话：「管理员没法观测到用户自己改的密码，用户也需要有办法改写密码。」请求在 `bll/auth/password.change_password`
（`POST /api/auth/password`，明之言账号服务判原密码、新密码合不合要求）。

- 三格：原密码、新密码、再输一次新密码（都是密码框，字取自 `bll/auth/password.FIELDS`，网页版同一份）。
- 纯界面：点「改密码」交给调用方的 `on_submit(这扇窗)`（页面在后台发请求）；改成了由页面关窗，没成那一句写在窗底
  （`changePasswordSaid`，是结果），窗不关。哪一格不对由账号服务说了算，这里不另判。
- 字只有名字（铁律 12），占位只写字段名（`bare_placeholder`）；纯文字（铁律 5）。
  QDialog 不是 QMessageBox（PySide2 + offscreen 上后者必段错误）。
"""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from bll.auth.password import FIELDS, SUBMIT, TITLE
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.tips import bare_placeholder


class ChangePasswordDialog(QDialog):
    """`ChangePasswordDialog(on_submit=…)`；`values()` → {old, new, again}。"""

    def __init__(self, *, on_submit=None, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("changePassword")
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self._on_submit = on_submit
        self._closed = False

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))
        head = QLabel(TITLE)
        head.setProperty("class", "formSectionTitle")
        col.addWidget(head)

        grid = QGridLayout()
        grid.setHorizontalSpacing(T.px(12))
        grid.setVerticalSpacing(T.px(8))
        self._edits: dict[str, QLineEdit] = {}
        for row, (key, zh) in enumerate(FIELDS):
            box = QLineEdit()
            box.setObjectName(f"changePassword_{key}")
            box.setEchoMode(QLineEdit.EchoMode.Password)
            box.setAccessibleName(zh)
            bare_placeholder(box, zh)
            grid.addWidget(QLabel(zh), row, 0)
            grid.addWidget(box, row, 1)
            self._edits[key] = box
        grid.setColumnStretch(1, 1)
        col.addLayout(grid)

        self._said = QLabel("")
        self._said.setObjectName("changePasswordSaid")       # 没改成的原因 / 正在改（结果）
        self._said.setWordWrap(True)
        self._said.hide()
        col.addWidget(self._said)

        row = QHBoxLayout()
        row.addStretch(1)
        self._ok = QPushButton(SUBMIT)
        set_btn_role(self._ok, "primary")
        self._ok.setDefault(True)
        self._ok.clicked.connect(self._submit)
        cancel = QPushButton("取消")
        set_btn_role(cancel, "ghost")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        row.addWidget(self._ok)
        row.addWidget(cancel)
        col.addLayout(row)
        wire_button_cursors(self)
        self.setMinimumWidth(T.px(360))

    # ---------------------------------------------------------------- 取值 / 页面回话

    def values(self) -> dict:
        """窗里现在填的样子：{old, new, again}（原样，不去空格——密码里的空格也是密码）。"""
        return {key: box.text() for key, box in self._edits.items()}

    def fill(self, **values) -> None:
        """测试与 Win7 弹窗关用：照键填进去。"""
        for key, text in values.items():
            if key in self._edits:
                self._edits[key].setText(str(text))

    def set_busy(self, on: bool, said: str = "") -> None:
        """正在改：那颗键灰着、窗底写进度；没改成：键亮回来、窗底写原因。"""
        self._ok.setEnabled(not on)
        self._said.setText(said or "")
        self._said.setVisible(bool(said))

    def is_closed(self) -> bool:
        return self._closed

    def done(self, result: int) -> None:  # noqa: D401 - QDialog 关窗的唯一出口
        self._closed = True
        for box in self._edits.values():
            box.clear()                   # 关了就不在内存里留着口令
        super().done(result)

    def _submit(self) -> None:
        if self._on_submit is None:
            self.accept()
            return
        self._on_submit(self)

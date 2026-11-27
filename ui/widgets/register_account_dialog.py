"""「新建账号」那一扇小窗（2026-11-02 侧栏「权限管理」人员那一段）：本厂管理员帮新员工（或外协人员）在明之言账号服务里建账号。

用户原话：「管理员能看到的人员名单也是分公司隔离的，管理员也有权限可以帮新员工注册账号。」请求在
`bll/auth/outsource_admin.register_account`（`POST /api/auth/access/register`，只认 admin、建进这次登录连着的那家）。

- 几格：账号、姓名、等级（普通 / 高级）、岗位（第一条「没有岗位」+ 页上已读回的岗位名单）、密码（空着 = 统一的初始密码
  123456，2026-11-26 起；原先是账号服务生成的随机密码）。
  字段名、等级的两个选项、窗题、那颗键的名字都取自 `outsource_admin`（网页版同一份），这里只摆。
- 纯界面：点「建账号」交给调用方的 `on_submit(这扇窗)`（页面在后台发请求）；成了由页面关窗，没成那一句写在窗底
  （`registerAccountSaid`，是结果），窗不关、填了的一个字不丢。能不能建、哪一格不对由账号服务说了算，这里不另判。
- 字只有名字（铁律 12），占位只写字段名（`bare_placeholder`）；纯文字（铁律 5）。
  QDialog 不是 QMessageBox（PySide2 + offscreen 上后者必段错误），并进 `tools/win7_dialog_sweep.py`。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from bll.auth.outsource_admin import REGISTER_FIELDS, REGISTER_MEMBERSHIPS, REGISTER_OK, REGISTER_TITLE
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.tips import bare_placeholder


class RegisterAccountDialog(QDialog):
    """`RegisterAccountDialog(roles, on_submit=…)`：`roles` = [(岗位 id 或 None, 名字)]（`access_admin.role_choices`，
    第一条「没有岗位」）。`values()` → {username, name, membership, role_id, password}。"""

    def __init__(self, roles, *, on_submit=None, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("registerAccount")
        self.setWindowTitle(REGISTER_TITLE)
        self.setModal(True)
        self._on_submit = on_submit
        self._closed = False

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))
        head = QLabel(REGISTER_TITLE)
        head.setProperty("class", "formSectionTitle")
        col.addWidget(head)

        grid = QGridLayout()
        grid.setHorizontalSpacing(T.px(12))
        grid.setVerticalSpacing(T.px(8))
        self._username = QLineEdit()
        self._username.setObjectName("registerUsername")
        self._name = QLineEdit()
        self._name.setObjectName("registerName")
        self._membership = QComboBox()
        self._membership.setObjectName("registerMembership")
        for key, zh in REGISTER_MEMBERSHIPS:
            self._membership.addItem(zh, key)
        self._role = QComboBox()
        self._role.setObjectName("registerRole")
        for rid, name in roles or ():
            self._role.addItem(str(name), rid)
        self._password = QLineEdit()
        self._password.setObjectName("registerPassword")
        widgets = {"username": self._username, "name": self._name, "membership": self._membership,
                   "role": self._role, "password": self._password}
        for row, (key, zh) in enumerate(REGISTER_FIELDS):
            w = widgets[key]
            grid.addWidget(QLabel(zh), row, 0)
            grid.addWidget(w, row, 1)
            w.setAccessibleName(zh)
            if isinstance(w, QLineEdit):
                bare_placeholder(w, zh)
        grid.setColumnStretch(1, 1)
        col.addLayout(grid)

        self._said = QLabel("")
        self._said.setObjectName("registerAccountSaid")       # 没建成的原因 / 正在建（结果）
        self._said.setWordWrap(True)
        self._said.hide()
        col.addWidget(self._said)

        row = QHBoxLayout()
        row.addStretch(1)
        self._ok = QPushButton(REGISTER_OK)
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
        """窗里现在填的样子（交给 `register_account` 的那几格）；岗位 None = 没有岗位，密码空 = 统一的初始密码。"""
        return {"username": self._username.text().strip(), "name": self._name.text().strip(),
                "membership": str(self._membership.currentData() or "basic"),
                "role_id": self._role.currentData(), "password": self._password.text()}

    def set_busy(self, on: bool, said: str = "") -> None:
        """正在建：那颗键灰着、窗底写进度；没建成：键亮回来、窗底写原因。"""
        self._ok.setEnabled(not on)
        self.show_said(said)

    def show_said(self, text: str) -> None:
        self._said.setText(text or "")
        self._said.setVisible(bool(text))

    def is_closed(self) -> bool:
        """关过了没有（建成了关、点了取消 / Esc）：后台建完回来时页面按它决定原因写在窗底还是页上。"""
        return self._closed

    def done(self, result: int) -> None:  # noqa: D401 - QDialog 关窗的唯一出口
        self._closed = True
        super().done(result)

    def _submit(self) -> None:
        if self._on_submit is None:
            self.accept()
            return
        self._on_submit(self)

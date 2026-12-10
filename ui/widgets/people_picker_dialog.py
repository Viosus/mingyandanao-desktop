"""挑几个人的小窗（2026-11-01 权限管理）：「能看到的文件夹」与「指定相关的人」两处用同一扇。

- 「能看到的文件夹」（`scope_mode=True`）：上面两个选项「全部文件夹」/「只看和这些人相关的」，下面一张可勾的名单；
  自己那一行恒勾着、灰着（`fixed_keys`：自己相关的文件夹恒看得见，账号服务那边也恒带上自己）。选了「全部文件夹」名单灰掉。
- 「指定相关的人」（`scope_mode=False`）：只有名单。
- 名单就是 `bll/auth/access_admin.roster` 给的人（本公司的账号 + 更改记录里出现过、对不上账号的姓名），照它的先后；
  上面一个「搜索」框按名字筛（只筛摆着的，不动勾）。
- 字只有名字（铁律 12）；纯文字（铁律 5）。QDialog 不是 QMessageBox（PySide2 + offscreen 上后者必段错误，Win7 弹窗关要 exec 它）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

from bll.auth.access_admin import SCOPE_ALL_CHOICE as ALL_TEXT, SCOPE_SOME_CHOICE as SOME_TEXT
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.tips import bare_placeholder


class PeoplePickerDialog(QDialog):
    """`PeoplePickerDialog(people, picked, title=…, scope_mode=…)`；`values()` → (全部没有, [勾着的人的键])。"""

    def __init__(self, people, picked, *, title: str, scope_mode: bool = False, all_on: bool = False,
                 fixed_keys=(), parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("peoplePicker")
        self.setWindowTitle(title)
        self.setModal(True)
        self._fixed = set(fixed_keys or ())
        picked = set(picked or ()) | self._fixed
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))
        head = QLabel(title)
        head.setProperty("class", "formSectionTitle")
        col.addWidget(head)

        self._all = self._some = None
        if scope_mode:
            self._all = QRadioButton(ALL_TEXT)
            self._some = QRadioButton(SOME_TEXT)
            (self._all if all_on else self._some).setChecked(True)
            self._all.toggled.connect(self._sync_list)
            col.addWidget(self._all)
            col.addWidget(self._some)

        self._search = QLineEdit()
        self._search.setObjectName("peoplePickerSearch")
        bare_placeholder(self._search, "搜索")
        self._search.textChanged.connect(self._filter)
        col.addWidget(self._search)

        self._list = QListWidget()
        self._list.setObjectName("peoplePickerList")
        for p in people or ():
            item = QListWidgetItem(p.label)
            item.setData(Qt.ItemDataRole.UserRole, p.key)
            flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
            if p.key in self._fixed:
                flags = Qt.ItemFlag.ItemIsUserCheckable          # 自己：恒勾着、灰着
            item.setFlags(flags)
            item.setCheckState(Qt.CheckState.Checked if p.key in picked else Qt.CheckState.Unchecked)
            self._list.addItem(item)
        self._list.setMinimumHeight(T.px(240))
        col.addWidget(self._list, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        self._ok = QPushButton("确定")
        set_btn_role(self._ok, "primary")
        self._ok.clicked.connect(self.accept)
        cancel = QPushButton("取消")
        set_btn_role(cancel, "ghost")
        cancel.clicked.connect(self.reject)
        for b in (self._ok, cancel):
            b.setAutoDefault(False)
        row.addWidget(self._ok)
        row.addWidget(cancel)
        col.addLayout(row)
        wire_button_cursors(self)
        self.resize(T.px(360), T.px(480))
        self._sync_list()

    # ---------------------------------------------------------------- 内部

    def _sync_list(self, *_args) -> None:
        self._list.setEnabled(not self.all_on())

    def _filter(self, text: str) -> None:
        needle = str(text or "").strip().casefold()
        for i in range(self._list.count()):
            item = self._list.item(i)
            item.setHidden(bool(needle) and needle not in item.text().casefold())

    # ---------------------------------------------------------------- 取值 / 用例

    def all_on(self) -> bool:
        return bool(self._all is not None and self._all.isChecked())

    def keys(self) -> list[str]:
        """名单里的每一个人（照摆的先后）。"""
        return [self._list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self._list.count())]

    def values(self) -> tuple[bool, list[str]]:
        """(全部文件夹, 勾着的人)：自己不在里面（恒带上，不用存）。"""
        picked = []
        for i in range(self._list.count()):
            item = self._list.item(i)
            key = item.data(Qt.ItemDataRole.UserRole)
            if item.checkState() == Qt.CheckState.Checked and key not in self._fixed:
                picked.append(key)
        return self.all_on(), picked

"""「车间名单」窗（2026-12-02 车间草稿本）：排单的人管谁是哪几道工序、谁停用；管理员另能定谁是排单的人。

定位
----
纯视图：不碰库、不起线程。调用方（`activity/shop_activity.py`）先在后台读好 `store.crew(conn)` 与 `store.known_steps(conn)`
交进来；人点「保存」时窗发 `save_requested(改过的人)`，调用方在后台对每个人调 `access.set_member(...)`，
把 bll 交回的那一句一句摆回来（`show_results`）——窗在这期间一直开着。

摆法
----
- 左边一张表：账号 | 姓名 | 排单 | 停用。姓名能改（双击那一格）；「排单」「停用」是勾选格。**「排单」那一格只有管理员能改**
  （`access.set_member` 的闸同一条；别人看得到勾没勾，格子是灰的）。
- 右边：选中那个人的工序清单——`known_steps` 全列，他有的勾上；勾哪几道就是他那几道（工人只看得见流程里有他这几道的任务单）。
- 下面一行：账号、姓名两个框和「加一个账号」（加进表里，保存时才写库；已经有的就选中那一行）。
- 再下面一行灰字是保存的结果（一人一句，bll 交回的原话）。

交回去的每一项只带改过的那几格（没改的是 None）：非管理员没动「排单」时不带 role，`set_member` 就不会因为 role 拒他。
字只有名字、数据、结果（铁律 12）；纯文字（铁律 5）。QDialog，不是 QMessageBox（Win7 弹窗关要真 exec 它）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from bll.shop import store
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.details_table import DetailsTable
from ui.widgets.tips import bare_placeholder

TITLE = "车间名单"
COLUMNS = ("账号", "姓名", "排单", "停用")
STEPS_CAPTION = "工序"
ADD_BTN = "加一个账号"
SAVE_BTN = "保存"
CLOSE_BTN = "关闭"

_COL_USER, _COL_NAME, _COL_PLANNER, _COL_STOPPED = range(4)


def _state(on: bool):
    return Qt.CheckState.Checked if on else Qt.CheckState.Unchecked


class ShopCrewDialog(QDialog):
    """`ShopCrewDialog(members, known_steps, admin=…)`：`members` 一人一个 dict（username / name / role / steps / active）。"""

    #: 人点了「保存」：[{"username", "name", "role", "steps", "active"}]，没改的那一格是 None
    save_requested = Signal(list)

    def __init__(self, members, known_steps, *, admin: bool, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("shopCrewDialog")
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self._admin = bool(admin)
        self._steps = [str(s) for s in (known_steps or ()) if str(s)]
        self._rows: list = []            # 表上每一行此刻的样子
        self._base: dict = {}            # 账号 → 打开时（或上一次存成之后）的样子
        self._filling = False
        for m in members or ():
            row = self._norm(m)
            if row["username"]:
                self._rows.append(row)
                self._base[row["username"]] = dict(row, steps=list(row["steps"]))
        for row in self._rows:            # 名单里有人带着字典之外的工序（流程里出现过的都在 known_steps 里，这里只是兜底）
            for step in row["steps"]:
                if step not in self._steps:
                    self._steps.append(step)

        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))
        head = QLabel(TITLE)
        head.setProperty("class", "formSectionTitle")
        col.addWidget(head)

        body = QHBoxLayout()
        body.setSpacing(T.px(12))
        self._table = DetailsTable(0, len(COLUMNS))
        self._table.setObjectName("shopCrewTable")
        self._table.setHorizontalHeaderLabels(list(COLUMNS))
        self._table.set_key_columns(_COL_USER, _COL_NAME)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.DoubleClicked | QTableWidget.EditTrigger.EditKeyPressed)
        self._table.itemChanged.connect(self._on_item_changed)
        self._table.itemSelectionChanged.connect(self._fill_steps)
        body.addWidget(self._table, 3)
        right = QVBoxLayout()
        right.setSpacing(T.px(6))
        cap = QLabel(STEPS_CAPTION)
        cap.setProperty("class", "formSectionTitle")
        right.addWidget(cap)
        self._step_list = QListWidget()
        self._step_list.setObjectName("shopCrewSteps")
        self._step_list.itemChanged.connect(self._on_step_changed)
        right.addWidget(self._step_list, 1)
        body.addLayout(right, 2)
        col.addLayout(body, 1)

        add = QHBoxLayout()
        add.setSpacing(T.px(8))
        self._new_user = QLineEdit()
        self._new_user.setObjectName("shopCrewNewUser")
        bare_placeholder(self._new_user, "账号")
        add.addWidget(self._new_user, 1)
        self._new_name = QLineEdit()
        self._new_name.setObjectName("shopCrewNewName")
        bare_placeholder(self._new_name, "姓名")
        add.addWidget(self._new_name, 1)
        self._add_btn = QPushButton(ADD_BTN)
        set_btn_role(self._add_btn, "ghost")
        self._add_btn.clicked.connect(self._add_member)
        add.addWidget(self._add_btn)
        col.addLayout(add)

        self._said = QLabel("")
        self._said.setObjectName("shopCrewSaid")          # 保存之后一人一句结果（bll 的原话）
        self._said.setProperty("class", "infoText")
        self._said.setWordWrap(True)
        self._said.setTextFormat(Qt.TextFormat.PlainText)
        col.addWidget(self._said)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self._save_btn = QPushButton(SAVE_BTN)
        self._save_btn.setObjectName("shopCrewSave")
        set_btn_role(self._save_btn, "primary")
        self._save_btn.clicked.connect(self._save)
        buttons.addWidget(self._save_btn)
        close = QPushButton(CLOSE_BTN)
        set_btn_role(close, "ghost")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        col.addLayout(buttons)

        self._fill_table()
        if self._rows:
            self._table.selectRow(0)
        self.resize(T.px(720), T.px(480))
        wire_button_cursors(self)

    # ---------------------------------------------------------------- 数据

    @staticmethod
    def _norm(m) -> dict:
        get = m.get if isinstance(m, dict) else (lambda k, d=None: getattr(m, k, d))
        role = str(get("role", store.ROLE_WORKER) or store.ROLE_WORKER)
        return {"username": str(get("username", "") or "").strip(), "name": str(get("name", "") or ""),
                "role": role if role in store.ROLES else store.ROLE_WORKER,
                "steps": [str(s) for s in (get("steps", ()) or ()) if str(s)],
                "active": bool(get("active", True))}

    def _fill_table(self) -> None:
        self._filling = True
        try:
            t = self._table
            t.setRowCount(len(self._rows))
            for i, row in enumerate(self._rows):
                user = QTableWidgetItem(row["username"])
                user.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
                t.setItem(i, _COL_USER, user)
                name = QTableWidgetItem(row["name"])
                name.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsEditable)
                t.setItem(i, _COL_NAME, name)
                planner = QTableWidgetItem("")
                flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable
                planner.setFlags(flags | Qt.ItemFlag.ItemIsEnabled if self._admin else Qt.ItemFlag.ItemIsSelectable)
                planner.setCheckState(_state(row["role"] == store.ROLE_PLANNER))
                t.setItem(i, _COL_PLANNER, planner)
                stopped = QTableWidgetItem("")
                stopped.setFlags(flags | Qt.ItemFlag.ItemIsEnabled)
                stopped.setCheckState(_state(not row["active"]))
                t.setItem(i, _COL_STOPPED, stopped)
            t.fit_columns()
        finally:
            self._filling = False

    def _current(self) -> int:
        rows = sorted({ix.row() for ix in self._table.selectedIndexes()})
        return rows[0] if rows and 0 <= rows[0] < len(self._rows) else -1

    def _fill_steps(self) -> None:
        i = self._current()
        self._filling = True
        try:
            self._step_list.clear()
            if i < 0:
                return
            mine = set(self._rows[i]["steps"])
            for step in self._steps:
                item = QListWidgetItem(step)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(_state(step in mine))
                self._step_list.addItem(item)
        finally:
            self._filling = False

    def _on_item_changed(self, item) -> None:
        if self._filling or item is None:
            return
        i = item.row()
        if not 0 <= i < len(self._rows):
            return
        row = self._rows[i]
        if item.column() == _COL_NAME:
            row["name"] = item.text().strip()
        elif item.column() == _COL_PLANNER and self._admin:
            row["role"] = store.ROLE_PLANNER if item.checkState() == Qt.CheckState.Checked else store.ROLE_WORKER
        elif item.column() == _COL_STOPPED:
            row["active"] = item.checkState() != Qt.CheckState.Checked

    def _on_step_changed(self, _item) -> None:
        if self._filling:
            return
        i = self._current()
        if i < 0:
            return
        picked = []
        for k in range(self._step_list.count()):
            item = self._step_list.item(k)
            if item.checkState() == Qt.CheckState.Checked:
                picked.append(item.text())
        self._rows[i]["steps"] = picked

    def _add_member(self) -> None:
        user = self._new_user.text().strip()
        if not user:
            return
        for i, row in enumerate(self._rows):
            if row["username"] == user:
                self._table.selectRow(i)
                return
        self._rows.append({"username": user, "name": self._new_name.text().strip(), "role": store.ROLE_WORKER,
                           "steps": [], "active": True})
        self._new_user.clear()
        self._new_name.clear()
        self._fill_table()
        self._table.selectRow(len(self._rows) - 1)

    # ---------------------------------------------------------------- 保存

    def changes(self) -> list:
        """改过的人：每项只带改过的那几格（没改的是 None）；新加的人带名字、工序、停用（管理员勾了排单再带 role）。"""
        out = []
        for row in self._rows:
            base = self._base.get(row["username"])
            got = {"username": row["username"], "name": None, "role": None, "steps": None, "active": None}
            if base is None:
                got.update(name=row["name"], steps=list(row["steps"]), active=row["active"])
                if self._admin and row["role"] != store.ROLE_WORKER:
                    got["role"] = row["role"]
                out.append(got)
                continue
            if row["name"] != base["name"]:
                got["name"] = row["name"]
            if self._admin and row["role"] != base["role"]:
                got["role"] = row["role"]
            if list(row["steps"]) != list(base["steps"]):
                got["steps"] = list(row["steps"])
            if row["active"] != base["active"]:
                got["active"] = row["active"]
            if any(got[k] is not None for k in ("name", "role", "steps", "active")):
                out.append(got)
        return out

    def _save(self) -> None:
        self.save_requested.emit(self.changes())

    def show_results(self, lines, saved=()) -> None:
        """保存的结果：一人一句（bll 的原话）。`saved` 是存成了的账号——它们的样子记成新的底，再点保存不重写。"""
        self._said.setText("\n".join(str(x) for x in (lines or ()) if str(x)))
        for user in saved or ():
            for row in self._rows:
                if row["username"] == user:
                    self._base[user] = dict(row, steps=list(row["steps"]))

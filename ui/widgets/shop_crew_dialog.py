"""车间名单的编辑区与「车间名单」窗（2026-12-02 车间草稿本；2026-12-09 编辑区拆出来，权限管理「车间」那一段也摆它）。

定位
----
纯视图：不碰库、不起线程。调用方先在后台读好 `bll/shop/service.crew_board(conn, people)`（名单 + 能挑的工序）交进来；
人点「保存」时发 `save_requested(改过的人)`，调用方在后台调 `service.save_crew(conn, changes)`，把交回的那一句一句摆回来
（`show_results`）——这期间编辑区一直开着。两处用它：
- 车间页「车间名单」窗（`ShopCrewDialog`，排单的人开；`activity/shop_activity.py`）；
- 侧栏「权限管理」的「车间」那一段（`ShopCrewEditor` 直接嵌在页上，只有管理员进得来；`activity/access_activity.py`）——
  2026-12-09 用户：「现在的车间功能没有进入到权限管理系统里供管理员发放」。那边多交 `people`（本公司账号，外协不摆），
  名单里还没有的人也摆出来（`listed=False`：没改不存，改了才连名字一起登记进名单）；多一列「岗位」（数据）。

摆法
----
- 左边一张表：账号 | 姓名 | （岗位）| 排单 | 停用。姓名能改（双击那一格）；「排单」「停用」是勾选格。**「排单」那一格只有管理员能改**
  （`access.set_member` 的闸同一条；别人看得到勾没勾，格子是灰的）；管理员那几行恒是排单的人，勾着、改不了。
- 右边：当前那一行的工序清单——能挑的工序全列，他有的勾上；勾哪几道就是他那几道（工人只看得见流程里有他这几道的任务单）。
- 下面一行：账号、姓名两个框和「加一个账号」（加进表里，保存时才写库；已经有的就选中那一行）。
- 再下面一行灰字是保存的结果（一人一句，bll 交回的原话），最后一排「保存」（窗里那一排右边多一颗「关闭」）。
- 表有右键菜单（复制、全选、问 AI；`tests/test_table_menu.py` 要每一张表都有），可以多选，右边的工序跟着当前那一行走。

交回去的每一项只带改过的那几格（没改的是 None）：非管理员没动「排单」时不带 role，`set_member` 就不会因为 role 拒他。
字只有名字、数据、结果（铁律 12；列名在 `bll/shop/text.py`，网页版同一份）；纯文字（铁律 5）。
窗是 QDialog，不是 QMessageBox（Win7 弹窗关要真 exec 它）。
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
    QWidget,
)

from bll.shop import store, text
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.details_table import DetailsTable
from ui.widgets.min_rows import keep_rows
from ui.widgets.tips import bare_placeholder

TITLE = "车间名单"
STEPS_CAPTION = text.CREW_STEPS_CAPTION
ADD_BTN = text.CREW_ADD
SAVE_BTN = text.CREW_SAVE
CLOSE_BTN = "关闭"

_USER, _NAME, _POST, _PLANNER, _STOPPED = "user", "name", "post", "planner", "stopped"


def columns(show_post: bool = False) -> tuple:
    """表头（`bll/shop/text` 的那几个名字）：账号、姓名、（岗位）、排单、停用。"""
    cols = [(_USER, text.CREW_COL_USER), (_NAME, text.CREW_COL_NAME)]
    if show_post:
        cols.append((_POST, text.CREW_COL_POST))
    cols += [(_PLANNER, text.CREW_COL_PLANNER), (_STOPPED, text.CREW_COL_STOPPED)]
    return tuple(cols)



def _state(on: bool):
    return Qt.CheckState.Checked if on else Qt.CheckState.Unchecked


class ShopCrewEditor(QWidget):
    """`ShopCrewEditor(rows, known_steps, admin=…, show_post=…)`：`rows` 一人一个 dict（`service.crew_rows` 那几格）。"""

    #: 人点了「保存」：[{"username", "name", "role", "steps", "active"}]，没改的那一格是 None
    save_requested = Signal(list)
    #: 表的右键「问 AI」（权限管理那一页接到壳层）
    ask_ai = Signal(str)

    def __init__(self, rows=(), known_steps=(), *, admin: bool, show_post: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("shopCrewEditor")
        self._admin = bool(admin)
        self._cols = columns(show_post)
        self._col = {key: i for i, (key, _zh) in enumerate(self._cols)}
        self._steps: list = []
        self._rows: list = []            # 表上每一行此刻的样子
        self._base: dict = {}            # 账号 → 打开时（或上一次存成之后）的样子；「加一个账号」加的没有底
        self._filling = False

        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(T.px(8))

        body = QHBoxLayout()
        body.setSpacing(T.px(12))
        self._table = DetailsTable(0, len(self._cols))
        self._table.setObjectName("shopCrewTable")
        self._table.setHorizontalHeaderLabels([zh for _k, zh in self._cols])
        self._table.set_key_columns(self._col[_USER], self._col[_NAME])
        self._table.setEditTriggers(QTableWidget.EditTrigger.DoubleClicked | QTableWidget.EditTrigger.EditKeyPressed)
        self._table.itemChanged.connect(self._on_item_changed)
        self._table.currentCellChanged.connect(lambda *_a: self._fill_steps())
        from ui.widgets.table_menu import install_row_menu

        self._menu = install_row_menu(
            self._table, kind="account", label=text.CREW_COL_USER,
            row_getter=lambda i: ({"username": self._rows[i]["username"], "name": self._rows[i]["name"]}
                                  if 0 <= i < len(self._rows) else None),
            on_result=lambda t: self._said.setText(t))
        self._menu.ask_ai.connect(self.ask_ai)
        keep_rows(self._table)
        body.addWidget(self._table, 3)
        right = QVBoxLayout()
        right.setSpacing(T.px(6))
        cap = QLabel(STEPS_CAPTION)
        cap.setProperty("class", "formSectionTitle")
        right.addWidget(cap)
        self._step_list = QListWidget()
        self._step_list.setObjectName("shopCrewSteps")
        self._step_list.itemChanged.connect(self._on_step_changed)
        keep_rows(self._step_list)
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

        #: 最后一排：右边「保存」（窗把「关闭」接在它后面）
        self.button_row = QHBoxLayout()
        self.button_row.addStretch(1)
        self._save_btn = QPushButton(SAVE_BTN)
        self._save_btn.setObjectName("shopCrewSave")
        set_btn_role(self._save_btn, "primary")
        self._save_btn.clicked.connect(self._save)
        self.button_row.addWidget(self._save_btn)
        col.addLayout(self.button_row)

        self.set_rows(rows, known_steps)
        wire_button_cursors(self)

    # ---------------------------------------------------------------- 数据

    @staticmethod
    def _norm(m) -> dict:
        get = m.get if isinstance(m, dict) else (lambda k, d=None: getattr(m, k, d))
        role = str(get("role", store.ROLE_WORKER) or store.ROLE_WORKER)
        return {"username": str(get("username", "") or "").strip(), "name": str(get("name", "") or ""),
                "role": role if role in store.ROLES else store.ROLE_WORKER,
                "steps": [str(s) for s in (get("steps", ()) or ()) if str(s)],
                "active": bool(get("active", True)), "listed": bool(get("listed", True)),
                "admin": bool(get("admin", False)), "post": str(get("post", "") or "")}

    def set_rows(self, rows, known_steps) -> None:
        """换一份名单（读回来、存完重读时）：手上没存的改动跟着扔掉——调用方先问 `dirty()`。"""
        self._steps = [str(s) for s in (known_steps or ()) if str(s)]
        self._rows, self._base = [], {}
        for m in rows or ():
            row = self._norm(m)
            if row["username"] and all(r["username"] != row["username"] for r in self._rows):
                self._rows.append(row)
                self._base[row["username"]] = dict(row, steps=list(row["steps"]))
        for row in self._rows:            # 名单里有人带着字典之外的工序（流程里出现过的都在 known_steps 里，这里只是兜底）
            for step in row["steps"]:
                if step not in self._steps:
                    self._steps.append(step)
        self._fill_table()
        if self._rows:
            self._table.setCurrentCell(0, 0)
            self._table.selectRow(0)
        self._fill_steps()

    def rows(self) -> list:
        """表上此刻的样子（测试与调用方看）。"""
        return [dict(r, steps=list(r["steps"])) for r in self._rows]

    def _fill_table(self) -> None:
        self._filling = True
        try:
            t = self._table
            t.setRowCount(len(self._rows))
            fixed = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
            check = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable
            for i, row in enumerate(self._rows):
                user = QTableWidgetItem(row["username"])
                user.setFlags(fixed)
                t.setItem(i, self._col[_USER], user)
                name = QTableWidgetItem(row["name"])
                name.setFlags(fixed | Qt.ItemFlag.ItemIsEditable)
                t.setItem(i, self._col[_NAME], name)
                if _POST in self._col:
                    post = QTableWidgetItem(row["post"])
                    post.setFlags(fixed)
                    t.setItem(i, self._col[_POST], post)
                planner = QTableWidgetItem("")
                can = self._admin and not row["admin"]
                planner.setFlags(check | Qt.ItemFlag.ItemIsEnabled if can else Qt.ItemFlag.ItemIsSelectable)
                planner.setCheckState(_state(row["admin"] or row["role"] == store.ROLE_PLANNER))
                t.setItem(i, self._col[_PLANNER], planner)
                stopped = QTableWidgetItem("")
                stopped.setFlags(check | Qt.ItemFlag.ItemIsEnabled)
                stopped.setCheckState(_state(not row["active"]))
                t.setItem(i, self._col[_STOPPED], stopped)
            t.fit_columns()
        finally:
            self._filling = False

    def _current(self) -> int:
        i = self._table.currentRow()
        if 0 <= i < len(self._rows):
            return i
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
        if item.column() == self._col[_NAME]:
            row["name"] = item.text().strip()
        elif item.column() == self._col[_PLANNER] and self._admin and not row["admin"]:
            row["role"] = store.ROLE_PLANNER if item.checkState() == Qt.CheckState.Checked else store.ROLE_WORKER
        elif item.column() == self._col[_STOPPED]:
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
                self._table.setCurrentCell(i, 0)
                self._table.selectRow(i)
                return
        self._rows.append({"username": user, "name": self._new_name.text().strip(), "role": store.ROLE_WORKER,
                           "steps": [], "active": True, "listed": False, "admin": False, "post": ""})
        self._new_user.clear()
        self._new_name.clear()
        self._fill_table()
        self._table.setCurrentCell(len(self._rows) - 1, 0)
        self._table.selectRow(len(self._rows) - 1)
        self._fill_steps()

    # ---------------------------------------------------------------- 保存

    def changes(self) -> list:
        """改过的人：每项只带改过的那几格（没改的是 None）。「加一个账号」加的人照样交（带名字、工序、停用，管理员勾了排单再带
        role）；名单里还没有的本公司账号（权限管理那边摆的）改了才交，交的时候带上名字（登记进名单）。"""
        out = []
        for row in self._rows:
            base = self._base.get(row["username"])
            got = {"username": row["username"], "name": None, "role": None, "steps": None, "active": None}
            can_role = self._admin and not row["admin"]
            if base is None:
                got.update(name=row["name"], steps=list(row["steps"]), active=row["active"])
                if can_role and row["role"] != store.ROLE_WORKER:
                    got["role"] = row["role"]
                out.append(got)
                continue
            if row["name"] != base["name"]:
                got["name"] = row["name"]
            if can_role and row["role"] != base["role"]:
                got["role"] = row["role"]
            if list(row["steps"]) != list(base["steps"]):
                got["steps"] = list(row["steps"])
            if row["active"] != base["active"]:
                got["active"] = row["active"]
            if any(got[k] is not None for k in ("name", "role", "steps", "active")):
                if not base["listed"] and got["name"] is None:
                    got["name"] = row["name"]
                out.append(got)
        return out

    def dirty(self) -> bool:
        return bool(self.changes())

    def _save(self) -> None:
        self.save_requested.emit(self.changes())

    def show_results(self, lines, saved=()) -> None:
        """保存的结果：一人一句（bll 的原话）。`saved` 是存成了的账号——它们的样子记成新的底，再点保存不重写。"""
        self._said.setText("\n".join(str(x) for x in (lines or ()) if str(x)))
        for user in saved or ():
            for row in self._rows:
                if row["username"] == user:
                    row["listed"] = True
                    self._base[user] = dict(row, steps=list(row["steps"]))

    def say(self, line: str) -> None:
        """在结果行写一句（读名单没成的原因）。"""
        self._said.setText(str(line or ""))

    def set_busy(self, on: bool) -> None:
        """后台正在读 / 存名单时「保存」灰着（再点一次就是同一批又存一遍）。"""
        self._save_btn.setEnabled(not on)


class ShopCrewDialog(QDialog):
    """`ShopCrewDialog(members, known_steps, admin=…)`：`members` 一人一个 dict（username / name / role / steps / active）。"""

    #: 人点了「保存」：[{"username", "name", "role", "steps", "active"}]，没改的那一格是 None
    save_requested = Signal(list)

    def __init__(self, members, known_steps, *, admin: bool, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("shopCrewDialog")
        self.setWindowTitle(TITLE)
        self.setModal(True)
        col = QVBoxLayout(self)
        col.setContentsMargins(T.px(16), T.px(14), T.px(16), T.px(14))
        col.setSpacing(T.px(8))
        head = QLabel(TITLE)
        head.setProperty("class", "formSectionTitle")
        col.addWidget(head)
        self.editor = ShopCrewEditor(members, known_steps, admin=admin, parent=self)
        self.editor.save_requested.connect(self.save_requested)
        col.addWidget(self.editor, 1)
        close = QPushButton(CLOSE_BTN)
        set_btn_role(close, "ghost")
        close.clicked.connect(self.reject)
        self.editor.button_row.addWidget(close)
        # 测试与老调用方按这几个名字取（`tests/probes_shop.py`）
        self._table = self.editor._table                     # noqa: SLF001
        self._step_list = self.editor._step_list             # noqa: SLF001
        self._said = self.editor._said                       # noqa: SLF001
        self._save_btn = self.editor._save_btn               # noqa: SLF001
        self.resize(T.px(720), T.px(480))
        wire_button_cursors(self)

    def changes(self) -> list:
        return self.editor.changes()

    def show_results(self, lines, saved=()) -> None:
        self.editor.show_results(lines, saved)

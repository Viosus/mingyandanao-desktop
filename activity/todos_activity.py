"""侧栏「待办」页（2026-10-12 用户：「待办事项里会对各个功能里面已经完成过的项目进行重复提醒，其实完全没必要，
甚至完全没必要提醒任何功能里面的待办事项。而是在侧边栏里面专门有一个地方可以管理待办事项，让应用可以在不同的时间
显示这些事项」；拍板：可设提醒时间、到点出现在首页 + 侧栏角标 + 弹小提醒；会后待办留着）。

一页管全部待办：
- 上面一行记一条：「待办」+ 提醒日期（点选月历，`DateField`）+ 提醒时刻 +「记下」。日期空着 = 不提醒、一直显示。
- 下面一棵树四组：**到点了**（没带提醒时间的、提醒时间已过的）/ **以后**（按提醒时间排）/ **会后**（明言大脑复盘里
  AI 提的，没做完的）/ **做完的**。勾选框勾掉；手写的双击或右键「修改…」开小窗改内容与提醒时间，右键「清掉提醒时间」
  「删除」；会后的双击去会话记录那一场（同首页点它）。底下「修改」「删除」「清掉做完的」三颗。
- 首页那一条只摆「到点了」与没做完的会后待办（`TodoFeed.home_items`）；到点提醒在 `activity/todo_reminder.py`。

数据只认壳层交来的那份 `TodoFeed`（`bind_todo_feed`，首页、本页、到点提醒共用），这一页零业务逻辑、零 IO
（单独建时什么都不读）。字只有名字、数据与结果（铁律 12）；纯文字，无 emoji 无象形字符（铁律 5）。
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QPoint, Qt, QTime
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QTimeEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from bll import errtext
from bll.todos.model import GROUPS, KIND_MANUAL, KIND_MEETING, group_of, remind_dt, tag_of  # noqa: F401 - GROUPS / group_of 别处照旧从本页引用
from bll.widgets.theme import T
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.date_field import DateField
from ui.widgets.line_icons import IconButton
from ui.widgets.tips import bare_placeholder, item_data_tip

_log = logging.getLogger(__name__)

#: 四组的名字与分组判据（GROUPS / group_of）2026-10-26 挪进 `bll/todos/model.py`（网页版同一份），上面照旧 import 进来
#: 列名
COLUMNS = ("待办", "提醒时间", "来源")
#: 提醒时刻缺省（选了日期没动时刻时用它）
DEFAULT_TIME = QTime(9, 0)
_KEY_ROLE = Qt.ItemDataRole.UserRole


def remind_from(date_text: str, time: QTime) -> str:
    """日期框 + 时刻框 → 提醒时间（`YYYY-MM-DD HH:MM`）；日期空着 = 不提醒（空串）。"""
    day = str(date_text or "").strip()
    if not day:
        return ""
    return f"{day} {time.toString('HH:mm')}"


class TodoEditDialog(QDialog):
    """改一条手写待办：内容 + 提醒日期 + 时刻。日期清掉 = 不提醒。"""

    def __init__(self, parent, item) -> None:
        super().__init__(parent)
        self.setWindowTitle("改待办")
        col = QVBoxLayout(self)
        col.setSpacing(T.px(8))
        self.title = QLineEdit(item.title)
        self.title.setAccessibleName("待办")
        bare_placeholder(self.title, "待办")
        # AI 提的（服务器上不让改内容）：只改提醒时间（2026-11-05 三端互通）
        self.title.setReadOnly(not item.can_edit())
        col.addWidget(self.title)
        row = QHBoxLayout()
        row.setSpacing(T.px(6))
        when = remind_dt(item)
        self.date = DateField("提醒日期", text=when.strftime("%Y-%m-%d") if when else "")
        self.time = QTimeEdit(QTime(when.hour, when.minute) if when else DEFAULT_TIME)
        self.time.setDisplayFormat("HH:mm")
        self.time.setAccessibleName("提醒时刻")
        row.addWidget(self.date, 1)
        row.addWidget(self.time)
        col.addLayout(row)
        keys = QHBoxLayout()
        keys.addStretch(1)
        save = QPushButton("保存")
        set_btn_role(save, "primary")
        save.clicked.connect(self.accept)
        cancel = QPushButton("取消")
        set_btn_role(cancel, "ghost")
        cancel.clicked.connect(self.reject)
        keys.addWidget(save)
        keys.addWidget(cancel)
        col.addLayout(keys)
        wire_button_cursors(self)

    def values(self) -> tuple[str, str]:
        """(内容, 提醒时间)。"""
        return self.title.text().strip(), remind_from(self.date.text(), self.time.time())


class TodosActivity(PageActivity):
    page_key = "todos"
    page_title = "待办"

    #: 测试里置 False：「修改」小窗、右键菜单只建不 exec（`_last_dialog` / `_last_menu` 留着给用例看、填）
    _exec_dialogs = True

    def _build(self) -> None:
        self._feed = None
        self._last_dialog = None
        self._last_menu = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(T.px(24), T.px(20), T.px(24), T.px(20))
        layout.setSpacing(T.px(10))

        head = QHBoxLayout()
        head.setSpacing(T.px(8))
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch(1)
        self._refresh_btn = IconButton("refresh", label="刷新")
        self._refresh_btn.clicked.connect(self._fetch_meetings)
        head.addWidget(self._refresh_btn)
        layout.addLayout(head)

        add = QHBoxLayout()
        add.setSpacing(T.px(6))
        self._title_edit = QLineEdit()
        self._title_edit.setObjectName("todosNewTitle")
        self._title_edit.setAccessibleName("待办")
        bare_placeholder(self._title_edit, "待办")
        self._title_edit.returnPressed.connect(self.add_from_inputs)
        self._date = DateField("提醒日期")
        self._date.setObjectName("todosNewDate")
        self._time = QTimeEdit(DEFAULT_TIME)
        self._time.setObjectName("todosNewTime")
        self._time.setDisplayFormat("HH:mm")
        self._time.setAccessibleName("提醒时刻")
        self._add_btn = QPushButton("记下")
        set_btn_role(self._add_btn, "primary")
        self._add_btn.clicked.connect(self.add_from_inputs)
        add.addWidget(self._title_edit, 3)
        add.addWidget(self._date, 1)
        add.addWidget(self._time)
        add.addWidget(self._add_btn)
        layout.addLayout(add)

        self._tree = QTreeWidget()
        self._tree.setObjectName("todosTree")
        self._tree.setColumnCount(len(COLUMNS))
        self._tree.setHeaderLabels(list(COLUMNS))
        self._tree.setRootIsDecorated(False)
        self._tree.setUniformRowHeights(True)
        self._tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self.show_tree_menu)
        self._tree.itemChanged.connect(self._on_item_changed)
        self._tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self._tree.itemSelectionChanged.connect(self._sync_buttons)
        mark_table(self._tree)
        layout.addWidget(self._tree, 1)

        keys = QHBoxLayout()
        keys.setSpacing(T.px(6))
        self._edit_btn = QPushButton("修改")
        set_btn_role(self._edit_btn, "ghost")
        self._edit_btn.clicked.connect(self.edit_selected)
        self._delete_btn = QPushButton("删除")
        set_btn_role(self._delete_btn, "fail")
        self._delete_btn.clicked.connect(self.delete_selected)
        self._clear_btn = QPushButton("清掉做完的")
        set_btn_role(self._clear_btn, "ghost")
        self._clear_btn.clicked.connect(self.clear_done)
        for b in (self._edit_btn, self._delete_btn, self._clear_btn):
            keys.addWidget(b)
        keys.addStretch(1)
        layout.addLayout(keys)

        # 两行字：`_note` 是数据那边的一句（会后待办取的结果 / 没取的原因、一条都没有时那句事实），
        # `_hint` 只写人刚做的那一下的结果（铁律 12：一进页状态行是空的）
        self._note = QLabel("")
        self._note.setObjectName("todosNote")
        self._note.setProperty("class", "infoText")
        self._note.setWordWrap(True)
        layout.addWidget(self._note)
        self._hint = QLabel("")
        self._hint.setObjectName("todosHint")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)
        self._items_by_key: dict = {}
        self._filling = False
        #: 正在树自己的 itemChanged 里（勾了一下）：这时数据那边一变就重摆会把发信号的那一格当场删掉，挪到下一拍
        self._in_item_signal = False
        self._reload_pending = False
        self._sync_buttons()
        wire_button_cursors(self)

    # ---- 数据 ----

    def bind_todo_feed(self, feed) -> None:
        """接上壳层那份待办数据（同首页 `bind_todo_feed`：只接线、按它手里的摆一遍，不拉会后待办）。"""
        if feed is None or feed is self._feed:
            return
        old = self._feed
        if old is not None:
            try:
                old.changed.disconnect(self.reload)
            except (RuntimeError, TypeError):
                pass
        self._feed = feed
        feed.changed.connect(self.reload)
        self.reload()

    def refresh(self) -> None:
        """进页：照数据那边手里的摆一遍，会后待办按它自己的节流去取（没登录 / 断网时它只记一句）。"""
        self.reload()
        feed = self._feed
        if feed is not None:
            try:
                feed.refresh_meetings()
            except Exception:  # noqa: BLE001
                _log.exception("待办页取会后待办出错")

    def _fetch_meetings(self) -> None:
        if self._feed is not None:
            self._feed.refresh_meetings(force=True)

    def _now(self):
        from bll.clock import now

        return now()

    def reload(self) -> None:
        """照数据那边现在手里的重摆一遍：四组，人选中的那一条摆完还选着。"""
        if self._in_item_signal:
            if not self._reload_pending:
                from PySide6.QtCore import QTimer

                self._reload_pending = True
                QTimer.singleShot(0, self._deferred_reload)
            return
        feed = self._feed
        items: list = []
        note = ""
        if feed is not None:
            try:
                items = list(feed.items() or [])
                note = str(feed.note() or "")
            except Exception:  # noqa: BLE001 - 槽里抛 = 点了没反应；原因进日志
                _log.exception("待办页取待办失败")
                note = "待办列不出来。"
        keep = self.selected_key()
        now = self._now()
        buckets: dict = {key: [] for key, _name in GROUPS}
        for item in items:
            buckets[group_of(item, now)].append(item)
        buckets["later"].sort(key=lambda t: remind_dt(t) or now)
        self._items_by_key = {t.key: t for t in items}
        self._filling = True
        try:
            self._tree.clear()
            for key, name in GROUPS:
                rows = buckets[key]
                if not rows:
                    continue
                top = QTreeWidgetItem([f"{name}（{len(rows)}）", "", ""])
                top.setFlags(Qt.ItemFlag.ItemIsEnabled)
                font = top.font(0)
                font.setBold(True)
                top.setFont(0, font)
                self._tree.addTopLevelItem(top)
                for t in rows:
                    child = QTreeWidgetItem([t.title, t.remind_at, tag_of(t)])
                    child.setData(0, _KEY_ROLE, t.key)
                    flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                    if t.can_toggle():
                        flags |= Qt.ItemFlag.ItemIsUserCheckable
                        child.setCheckState(0, Qt.CheckState.Checked if t.done else Qt.CheckState.Unchecked)
                    child.setFlags(flags)
                    item_data_tip(child, t.detail or t.title, 0)      # 这一条的全文：数据
                    top.addChild(child)
                top.setExpanded(True)
        finally:
            self._filling = False
        for i in range(len(COLUMNS)):
            self._tree.resizeColumnToContents(i)
        if keep:
            self.select_key(keep)
        # 列不出（note 里说了为什么）不等于没有：有 note 时不写「没有待办」
        self._note.setText(note or ("" if items else "没有待办"))
        self._sync_buttons()

    # ---- 选中 ----

    def selected_key(self) -> str:
        sel = self._tree.selectedItems()
        return str(sel[0].data(0, _KEY_ROLE) or "") if sel else ""

    def selected_item(self):
        return self._items_by_key.get(self.selected_key())

    def select_key(self, key: str) -> bool:
        for i in range(self._tree.topLevelItemCount()):
            top = self._tree.topLevelItem(i)
            for j in range(top.childCount()):
                child = top.child(j)
                if child.data(0, _KEY_ROLE) == key:
                    self._tree.setCurrentItem(child)
                    return True
        return False

    def _sync_buttons(self) -> None:
        item = self.selected_item()
        self._edit_btn.setEnabled(item is not None and (item.can_edit() or item.can_remind()))
        self._delete_btn.setEnabled(item is not None and item.can_edit())
        self._clear_btn.setEnabled(any(t.done and t.can_edit() for t in self._items_by_key.values()))

    # ---- 动作 ----

    def add_from_inputs(self) -> str:
        """「记下」：上面那一行记成一条（日期空着 = 不提醒）。返回那一句结果。"""
        feed = self._feed
        if feed is None:
            return self._say("待办还没接上数据，这一条没记下。")
        title = self._title_edit.text().strip()
        remind = remind_from(self._date.text(), self._time.time())
        try:
            item = feed.add_manual(title, remind)
        except ValueError as exc:
            return self._say(errtext.said(exc))
        self._title_edit.clear()
        self._date.clear()
        self._time.setTime(DEFAULT_TIME)
        self.select_key(item.key)
        return self._say(f"记下了，{remind} 提醒。" if remind else "记下了。")

    def edit_selected(self) -> str:
        """「修改」：开小窗改选中那一条（手写的改内容与提醒；服务器上 AI 提的只改提醒）。"""
        item = self.selected_item()
        if item is None or not (item.can_edit() or item.can_remind()):
            return ""
        dlg = TodoEditDialog(self.dialog_parent(), item)
        if not self._exec_dialogs:
            if self._last_dialog is not None:
                self._last_dialog.deleteLater()
            self._last_dialog = dlg
            return ""
        try:
            if int(dlg.exec()) != 1:
                return ""
            title, remind = dlg.values()
        finally:
            dlg.deleteLater()
        return self.apply_edit(item.key, title, remind)

    def apply_edit(self, key: str, title: str, remind_at: str) -> str:
        """把改好的内容与提醒时间交给数据那边。"""
        feed = self._feed
        if feed is None:
            return ""
        item = self._items_by_key.get(key)
        if item is not None and not item.can_edit():
            title = None                       # AI 提的不改内容
        try:
            feed.update_manual(key, title=title, remind_at=remind_at)
        except ValueError as exc:
            return self._say(errtext.said(exc))
        return self._say(f"改好了，{remind_at} 提醒。" if remind_at else "改好了，不提醒。")

    def clear_remind(self, key: str) -> str:
        return self.apply_edit(key, self._items_by_key[key].title, "") if key in self._items_by_key else ""

    def delete_selected(self) -> str:
        item = self.selected_item()
        if item is None or not item.can_edit() or self._feed is None:
            return ""
        self._feed.remove_manual(item.key)
        return self._say(f"删掉了「{item.title}」。")

    def clear_done(self) -> str:
        if self._feed is None:
            return ""
        n = self._feed.clear_done()
        return self._say(f"清掉了 {n} 条做完的。" if n else "没有能清掉的做完的待办。")

    def _deferred_reload(self) -> None:
        self._reload_pending = False
        self.reload()

    def _on_item_changed(self, child, column: int) -> None:
        if self._filling or column != 0:
            return
        self._in_item_signal = True
        try:
            self._apply_check(child)
        finally:
            self._in_item_signal = False

    def _apply_check(self, child) -> None:
        key = str(child.data(0, _KEY_ROLE) or "")
        item = self._items_by_key.get(key)
        if item is None or self._feed is None:
            return
        done = child.checkState(0) == Qt.CheckState.Checked
        if done == bool(item.done):
            return
        try:
            if item.kind == KIND_MANUAL:
                self._feed.set_manual_done(key, done)
            elif item.kind == KIND_MEETING:
                self._feed.set_meeting_done(key, done)
        except Exception:  # noqa: BLE001
            _log.exception("待办页记勾失败")
            self._say("这条待办的勾没记住。")
            self.reload()

    def _on_item_double_clicked(self, child, _column: int) -> None:
        item = self._items_by_key.get(str(child.data(0, _KEY_ROLE) or ""))
        if item is None:
            return
        if item.can_edit():
            self.select_key(item.key)
            self.edit_selected()
        elif item.target:
            self._open_target(item)

    def _open_target(self, item) -> None:
        try:
            page, params = item.target
        except (TypeError, ValueError):
            self._say("这条待办没有能去的页面。")
            return
        self.go(str(page), dict(params or {}))

    def show_tree_menu(self, pos: QPoint | None = None) -> QMenu:
        """树上的右键菜单（自检也从这里弹一次，`main.selftest_menu_targets`）。没选中时几项都灰着。"""
        if isinstance(pos, QPoint):
            hit = self._tree.itemAt(pos)
            if hit is not None and hit.data(0, _KEY_ROLE):
                self._tree.setCurrentItem(hit)
        else:
            pos = QPoint(T.px(20), T.px(20))
        item = self.selected_item()
        editable = item is not None and item.can_edit()
        remindable = item is not None and item.can_remind()
        menu = QMenu(self._tree)
        act = menu.addAction("修改…", self.edit_selected)
        act.setEnabled(editable or remindable)
        act = menu.addAction("清掉提醒时间", lambda k=(item.key if item else ""): self.clear_remind(k))
        act.setEnabled(remindable and bool(item.remind_at))
        act = menu.addAction("去会话记录", lambda i=item: self._open_target(i))
        act.setEnabled(item is not None and item.kind == KIND_MEETING and bool(item.target))
        menu.addSeparator()
        act = menu.addAction("删除", self.delete_selected)
        act.setEnabled(editable)
        if not self._exec_dialogs:
            # 离屏 / 测试：只建不弹（模态菜单在离屏平台上会卡住事件循环），留着给用例看
            if self._last_menu is not None:
                self._last_menu.deleteLater()
            self._last_menu = menu
            return menu
        try:
            menu.exec(self._tree.viewport().mapToGlobal(pos))
        finally:
            menu.deleteLater()
        return menu

    def _say(self, text: str) -> str:
        self._hint.setText(text)
        return text

    def apply_params(self, params: dict) -> str:
        return f"已打开「{self.page_title}」页"

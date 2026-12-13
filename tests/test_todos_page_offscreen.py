# -*- coding: utf-8 -*-
"""侧栏「待办」页（2026-10-12 用户：「在侧边栏里面专门有一个地方可以管理待办事项，让应用可以在不同的时间显示这些事项」）。

锁：侧栏第一组里有「待办」、点进去落这一页；上面一行记一条（日期空着 = 不提醒，选了日期就是那天那个时刻提醒）；
树分四组（到点了 / 以后 / 会后 / 做完的），勾掉进「做完的」；「修改」小窗改内容与提醒时间、「清掉提醒时间」、删除、
清掉做完的；首页那一条只摆到点了、没做完的；手写待办文件（todos.json）老的 version 1 照读、提醒时间往返不丢。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QDate, Qt, QTime  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.todos import local_store  # noqa: E402
from tests import probes_brain as pb  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def page():
    from activity.todo_feed import TodoFeed
    from activity.todos_activity import TodosActivity

    p = TodosActivity()
    p._exec_dialogs = False                                         # noqa: SLF001
    p.bind_todo_feed(TodoFeed())
    yield p
    p.deleteLater()


def _groups(page) -> dict:
    tree = page._tree                                               # noqa: SLF001
    out = {}
    for i in range(tree.topLevelItemCount()):
        top = tree.topLevelItem(i)
        name = top.text(0).split("（", 1)[0]
        out[name] = [top.child(j).text(0) for j in range(top.childCount())]
    return out


def _child(page, title):
    tree = page._tree                                               # noqa: SLF001
    for i in range(tree.topLevelItemCount()):
        top = tree.topLevelItem(i)
        for j in range(top.childCount()):
            if top.child(j).text(0) == title:
                return top.child(j)
    raise AssertionError(title)


def test_the_sidebar_has_todos_right_under_home_and_it_opens_this_page() -> None:
    from activity.main_window import MainWindow
    from activity.nav_map import NAV_SECTIONS

    first = [k for k, _l, _i in NAV_SECTIONS[0][1]]
    assert first[:2] == ["home", "todos"]
    win = MainWindow()
    try:
        win._sidebar.buttons["todos"].click()                       # noqa: SLF001
        _app.processEvents()
        assert win.current_page_key() == "todos"
        assert "已打开「待办」" in win._go("todos")                   # noqa: SLF001
    finally:
        win.close()


def test_adding_with_and_without_a_reminder_and_the_four_groups(page) -> None:
    page._title_edit.setText("给冠鲁回电话")                        # noqa: SLF001
    assert page.add_from_inputs() == "记下了。"
    page._title_edit.setText("对账")                                # noqa: SLF001
    page._date.pick(QDate(2099, 1, 2))                              # noqa: SLF001
    page._time.setTime(QTime(14, 30))                               # noqa: SLF001
    assert page.add_from_inputs() == "记下了，2099-01-02 14:30 提醒。"
    assert page._date.text() == "" and page._title_edit.text() == ""  # noqa: SLF001 - 记完清空
    groups = _groups(page)
    assert groups == {"到点了": ["给冠鲁回电话"], "以后": ["对账"]}
    assert _child(page, "对账").text(1) == "2099-01-02 14:30"
    # 勾掉进「做完的」
    _child(page, "给冠鲁回电话").setCheckState(0, Qt.CheckState.Checked)
    assert "给冠鲁回电话" in _groups(page)["到点了"], "在树自己的信号里不重摆（发信号的那一格不能当场删）"
    _app.processEvents()
    assert _groups(page) == {"以后": ["对账"], "做完的": ["给冠鲁回电话"]}
    assert page.clear_done() == "清掉了 1 条做完的。"
    assert _groups(page) == {"以后": ["对账"]}
    page._title_edit.setText("   ")                                 # noqa: SLF001
    assert page.add_from_inputs() == local_store.EMPTY_TITLE_MSG


def test_edit_dialog_changes_title_and_time_and_clear_remind(page) -> None:
    page._title_edit.setText("对账")                                # noqa: SLF001
    page._date.pick(QDate(2099, 1, 2))                              # noqa: SLF001
    page.add_from_inputs()
    page._tree.setCurrentItem(_child(page, "对账"))                 # noqa: SLF001
    assert page._edit_btn.isEnabled() and page._delete_btn.isEnabled()  # noqa: SLF001
    page.edit_selected()
    dlg = page._last_dialog                                         # noqa: SLF001
    assert dlg.date.text() == "2099-01-02" and dlg.time.time() == QTime(9, 0)
    dlg.title.setText("跟冠鲁对账")
    dlg.date.pick(QDate(2099, 3, 4))
    dlg.time.setTime(QTime(8, 15))
    title, remind = dlg.values()
    key = page.selected_key()
    assert page.apply_edit(key, title, remind) == "改好了，2099-03-04 08:15 提醒。"
    assert _child(page, "跟冠鲁对账").text(1) == "2099-03-04 08:15"
    assert page.clear_remind(key) == "改好了，不提醒。"
    assert _groups(page) == {"到点了": ["跟冠鲁对账"]}, "清掉提醒时间就一直显示"
    page._tree.setCurrentItem(_child(page, "跟冠鲁对账"))           # noqa: SLF001
    assert page.delete_selected() == "删掉了「跟冠鲁对账」。"
    assert _groups(page) == {}


def test_the_right_click_menu_lists_its_four_names(page) -> None:
    page._title_edit.setText("对账")                                # noqa: SLF001
    page.add_from_inputs()
    page._tree.setCurrentItem(_child(page, "对账"))                 # noqa: SLF001
    menu = page.show_tree_menu()
    seen = [(a.text(), a.isEnabled()) for a in menu.actions() if a.text()]
    assert seen == [("修改…", True), ("清掉提醒时间", False), ("去会话记录", False), ("删除", True)]


def test_meeting_todos_show_in_their_own_group_and_double_click_goes_there(page) -> None:
    from bll.todos.model import TodoItem

    feed = page._feed                                               # noqa: SLF001
    feed._remote = [TodoItem("meeting", "meeting:5:1", "发报价单", target=("meetings", {"meeting_id": 5}),  # noqa: SLF001
                             remote=True, editable=False)]
    feed.changed.emit()
    assert _groups(page) == {"会后": ["发报价单"]}
    went = []
    page.navigate.connect(lambda key, params: went.append((key, params)))
    page._on_item_double_clicked(_child(page, "发报价单"), 0)       # noqa: SLF001
    assert went == [("meetings", {"meeting_id": 5})]


def test_ai_todos_from_the_server_only_take_a_reminder(page) -> None:
    """2026-11-05 三端互通：服务器上 AI 提的会后待办能勾、能改提醒时间，不能改内容、不能删；手加的个人待办全能。"""
    from bll.todos.model import TodoItem

    feed = page._feed                                               # noqa: SLF001
    feed._remote = [                                                # noqa: SLF001
        TodoItem("meeting", "meeting:5:1", "寄样品", target=("meetings", {"meeting_id": 5}), remote=True, editable=False),
        TodoItem("manual", "meeting:900:2", "手机上记的", remote=True, editable=True),
    ]
    feed.changed.emit()
    page._tree.setCurrentItem(_child(page, "寄样品"))               # noqa: SLF001
    assert page._edit_btn.isEnabled() and not page._delete_btn.isEnabled()  # noqa: SLF001
    menu = page.show_tree_menu()
    seen = [(a.text(), a.isEnabled()) for a in menu.actions() if a.text()]
    assert seen == [("修改…", True), ("清掉提醒时间", False), ("去会话记录", True), ("删除", False)]
    page.edit_selected()
    assert page._last_dialog.title.isReadOnly(), "AI 提的不改内容"          # noqa: SLF001
    page._tree.setCurrentItem(_child(page, "手机上记的"))           # noqa: SLF001
    assert page._edit_btn.isEnabled() and page._delete_btn.isEnabled()  # noqa: SLF001
    page.edit_selected()
    assert not page._last_dialog.title.isReadOnly()                 # noqa: SLF001
    assert _groups(page) == {"到点了": ["手机上记的"], "会后": ["寄样品"]}


def test_a_failed_edit_or_delete_is_said_honestly(page, monkeypatch) -> None:
    """2026-12-12 用户第 7 条：数据那边回 False（清单里没有了、不让改）时照实说，不说「改好了」「删掉了」。"""
    feed = page._feed                                               # noqa: SLF001
    page._title_edit.setText("给冠鲁回电话")                        # noqa: SLF001
    page.add_from_inputs()
    key = page.selected_key()
    monkeypatch.setattr(feed, "update_manual", lambda *a, **k: False)
    assert page.apply_edit(key, "给冠鲁回电话（改）", "") == "这条待办没改成。"
    assert page._hint.text() == "这条待办没改成。"                   # noqa: SLF001
    monkeypatch.setattr(feed, "remove_manual", lambda key: False)
    assert page.delete_selected() == "这条待办没删掉。"


def test_the_selection_follows_a_moved_key_and_a_pending_todo_is_editable(page) -> None:
    """加了还没回来的那一条（键 `pending:`）：修改小窗里内容能改；回来换了真键，选中跟着过去。"""
    from bll.todos.model import TodoItem

    feed = page._feed                                               # noqa: SLF001
    ph = TodoItem("manual", "pending:abc", "刚记的", remote=True, editable=True)
    feed._pending = {ph.key: ph}                                     # noqa: SLF001
    feed.changed.emit()
    page.select_key(ph.key)
    page.edit_selected()
    assert not page._last_dialog.title.isReadOnly(), "还没回来的那一条也能改内容"   # noqa: SLF001
    real = TodoItem("manual", "meeting:900:7", "刚记的", remote=True, editable=True)
    feed._pending = {}                                               # noqa: SLF001
    feed._remote = [real]                                            # noqa: SLF001
    feed._moved[ph.key] = real.key                                   # noqa: SLF001
    feed.changed.emit()
    assert page.selected_key() == real.key, "选中跟着换成了真键"


def test_clear_remind_with_a_key_that_moved_while_the_menu_was_open(page, monkeypatch) -> None:
    """复核（2026-12-12）：右键一条刚记下的（键 `pending:`），菜单开着时加的那一下回来换了真键；
    再点「清掉提醒时间」，菜单里攥着的是老键——原先查不到条目就一声不响什么都不做。现在先转成真键再交出去。"""
    from bll.todos.model import TodoItem

    feed = page._feed                                               # noqa: SLF001
    real = TodoItem("manual", "meeting:900:8", "刚记的", remind_at="2099-01-02 09:00", remote=True, editable=True)
    feed._remote = [real]                                            # noqa: SLF001
    feed._moved["pending:xyz"] = real.key                            # noqa: SLF001
    feed.changed.emit()
    calls = []
    monkeypatch.setattr(feed, "update_manual",
                        lambda key, **kw: calls.append((key, kw)) or True)
    assert page.clear_remind("pending:xyz") == "改好了，不提醒。"
    assert calls == [("meeting:900:8", {"title": None, "remind_at": ""})], "转成真键、内容不动"
    monkeypatch.setattr(feed, "update_manual", lambda key, **kw: False)
    assert page.clear_remind("pending:gone") == "这条待办没改成。", "没成照实说，不再一声不响"


def test_home_shows_only_the_due_open_ones(page) -> None:
    from activity.home_activity import HomeActivity

    home = HomeActivity()
    try:
        home.bind_todo_feed(page._feed)                             # noqa: SLF001
        page._title_edit.setText("现在就做")                        # noqa: SLF001
        page.add_from_inputs()
        page._title_edit.setText("以后再做")                        # noqa: SLF001
        page._date.pick(QDate(2099, 1, 1))                          # noqa: SLF001
        page.add_from_inputs()
        assert [pb.title_text(r) for r in home.todo_bar().rows()] == ["现在就做"]
    finally:
        home.deleteLater()


def test_the_store_reads_version_one_files_and_round_trips_reminders() -> None:
    path = local_store.path()
    path.write_text(json.dumps({"version": 1, "items": [
        {"key": "manual:a", "title": "老的", "done": False, "created_at": "2026-09-27 10:00:00"},
        {"key": "manual:b", "title": "写坏的时间", "remind_at": "明天", "notified": True},
    ]}, ensure_ascii=False), encoding="utf-8")
    items = local_store.load()
    assert [(t.title, t.remind_at, t.notified) for t in items] == [("老的", "", False), ("写坏的时间", "", False)]
    item = local_store.add("新的", "2099-01-01 09:00:30")
    assert item.remind_at == "2099-01-01 09:00", "秒那一截去掉"
    assert local_store.mark_notified([item.key]) == 1
    got = {t.key: t for t in local_store.load()}
    assert got[item.key].notified and got[item.key].remind_at == "2099-01-01 09:00"
    assert local_store.update(item.key, remind_at="2099-02-01 10:00")
    got = {t.key: t for t in local_store.load()}
    assert got[item.key].remind_at == "2099-02-01 10:00" and not got[item.key].notified
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == 2

# -*- coding: utf-8 -*-
"""待办到点提醒（2026-10-12 用户拍板：到点出现在首页 + 侧栏挂数 + 屏幕右下角弹小提醒，主窗口最小化也看得见）。

锁：`AUTO` 关着时 `start` 什么都不做（测试与自检就是这样）；打开之后关机期间过了点的一启动就弹、弹过记下不再弹；
计时器对准下一个提醒时间（最长 10 分钟）；提醒小窗不抢焦点、置顶、无边框、摆在屏幕可用区右下角、和眼睛压着就挪到上面；
「稍后再提醒」按 ui.yaml `todos.snooze_minutes` 挪时间，「打开待办」去待办页，「知道了」收起；连着到点的并进同一扇窗。
时钟换成假的（`bll.clock.now`），不等真时间。
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

_app = QApplication.instance() or QApplication([])


class _FakeWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.opened: list = []

    def show_todos(self, select: str = "") -> str:
        self.opened.append(select)
        return ""


@pytest.fixture
def clock(monkeypatch):
    state = {"now": datetime(2026, 10, 12, 10, 0)}
    monkeypatch.setattr("bll.clock.now", lambda: state["now"])
    return state


@pytest.fixture
def setup(monkeypatch, clock):
    from activity import todo_reminder
    from activity.todo_feed import TodoFeed

    monkeypatch.setattr(todo_reminder, "AUTO", True)
    win = _FakeWindow()
    feed = TodoFeed()
    sched = todo_reminder.ReminderScheduler(win, feed)
    yield win, feed, sched
    sched.stop()
    if sched._toast is not None:                                    # noqa: SLF001
        sched._toast.deleteLater()                                  # noqa: SLF001
    win.deleteLater()


def test_auto_off_means_nothing_starts(monkeypatch) -> None:
    from activity import todo_reminder
    from activity.todo_feed import TodoFeed

    monkeypatch.setattr(todo_reminder, "AUTO", False)
    win = _FakeWindow()
    sched = todo_reminder.ReminderScheduler(win, TodoFeed())
    assert sched.start() is False and not sched._timer.isActive()   # noqa: SLF001
    win.deleteLater()


def test_overdue_while_closed_pops_at_start_once(setup, clock) -> None:
    win, feed, sched = setup
    past = feed.add_manual("昨天该打的电话", "2026-10-11 16:00")
    feed.add_manual("没定时间的")
    later = feed.add_manual("下午对账", "2026-10-12 15:00")
    assert sched.start() is True
    toast = sched._toast                                            # noqa: SLF001
    assert toast is not None and toast.isVisible() and toast.keys() == [past.key]
    assert toast.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    flags = toast.windowFlags()
    assert flags & Qt.WindowType.WindowStaysOnTopHint and flags & Qt.WindowType.FramelessWindowHint
    # 弹过记下：再核一遍不再弹
    assert sched.check_now() == []
    # 计时器对准下午那一条（5 小时以后，但最长隔 `todos.sync_minutes` 醒一次：顺手跟服务器对一次待办，2026-11-05）
    from activity.todo_reminder import sync_ms

    assert sched._timer.isActive() and sched._timer.interval() == sync_ms()  # noqa: SLF001
    clock["now"] = datetime(2026, 10, 12, 14, 59, 30)
    sched._rearm()                                                  # noqa: SLF001
    assert 1000 <= sched._timer.interval() <= 31000                 # noqa: SLF001
    clock["now"] = datetime(2026, 10, 12, 15, 0)
    assert [t.key for t in sched.check_now()] == [later.key]
    assert later.key in sched._toast.keys(), "还开着的那扇窗并进去，不另弹一扇"  # noqa: SLF001


def test_snooze_uses_the_configured_minutes_and_dismiss_hides(setup, clock, monkeypatch) -> None:
    from activity import todo_reminder

    win, feed, sched = setup
    item = feed.add_manual("回电话", "2026-10-12 09:59")
    monkeypatch.setattr(todo_reminder, "snooze_minutes", lambda: 15)
    sched.start()
    sched._toast.snooze_btn.click()                                 # noqa: SLF001
    assert sched._toast.isHidden()                                  # noqa: SLF001
    got = next(t for t in feed.items() if t.key == item.key)
    assert got.remind_at == "2026-10-12 10:15" and not got.notified
    clock["now"] = datetime(2026, 10, 12, 10, 15)
    assert [t.key for t in sched.check_now()] == [item.key]
    sched._toast.dismiss_btn.click()                                # noqa: SLF001
    assert sched._toast.isHidden() and sched._toast.keys() == []    # noqa: SLF001


def test_open_goes_to_the_todos_page_with_that_item(setup) -> None:
    win, feed, sched = setup
    item = feed.add_manual("回电话", "2026-10-12 09:00")
    sched.start()
    sched._toast.open_btn.click()                                   # noqa: SLF001
    assert win.opened == [item.key]
    assert sched._toast.isHidden()                                  # noqa: SLF001


def test_the_toast_sits_bottom_right_and_moves_above_the_eye() -> None:
    from ui.widgets.todo_toast import ReminderToast
    from bll.todos.model import TodoItem

    toast = ReminderToast()
    try:
        toast.add_items([TodoItem("manual", f"manual:{i}", f"第 {i} 条") for i in range(5)])
        assert toast.keys() == [f"manual:{i}" for i in range(5)]
        area = QRect(0, 0, 1920, 1040)
        toast.place(area)
        g = toast.frameGeometry()
        assert area.right() - g.right() < 40 and area.bottom() - g.bottom() < 40
        eye = QRect(g.left() + 10, g.top() + 10, 60, 60)
        toast.place(area, eye)
        assert toast.frameGeometry().bottom() < eye.top(), "和眼睛压着就挪到眼睛上方"
        more = toast.findChild(QWidget, "todoToastMore")
        assert more is not None and more.text() == "还有 2 条"
    finally:
        toast.deleteLater()


def test_snooze_minutes_reads_ui_yaml_and_clamps(monkeypatch) -> None:
    from activity import todo_reminder

    monkeypatch.setattr("bll.config.load_ui_config", lambda: {"todos": {"snooze_minutes": 30}})
    assert todo_reminder.snooze_minutes() == 30
    monkeypatch.setattr("bll.config.load_ui_config", lambda: {"todos": {"snooze_minutes": "坏"}})
    assert todo_reminder.snooze_minutes() == todo_reminder.SNOOZE_DEFAULT
    monkeypatch.setattr("bll.config.load_ui_config", lambda: {"todos": {"snooze_minutes": 99999}})
    assert todo_reminder.snooze_minutes() == 1440
    monkeypatch.setattr("bll.config.load_ui_config", lambda: {})
    assert todo_reminder.snooze_minutes() == todo_reminder.SNOOZE_DEFAULT


def test_the_template_and_the_code_agree_on_the_snooze_default() -> None:
    from activity import todo_reminder
    from tests.probes_shell import load_ui_template

    assert load_ui_template()["todos"]["snooze_minutes"] == todo_reminder.SNOOZE_DEFAULT

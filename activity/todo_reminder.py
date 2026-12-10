"""待办到点提醒（2026-10-12 用户：「让应用可以在不同的时间显示这些事项」；拍板：到点出现在首页 + 侧栏挂数 +
屏幕右下角弹小提醒，主窗口最小化也看得见）。

壳层养一个 `ReminderScheduler`，**只在 `main.py` 真正启动那条路上起**（`MainWindow.start_todo_reminders`），关窗时停；
测试与自检 `AUTO = False`（conftest 会话级、`main._isolate_db_for_selftest`），起都不起——同 `profile_task` 那条口径。

照 `activity/profile_task.ProfileScheduler` 写：一个单发 `QTimer` 对准下一个提醒时间（`TodoFeed.next_remind`），
最长 `CHECK_MAX_MS`（10 分钟）醒一次核一遍（机器睡眠、改了系统时间都兜得住）；数据一变（记了一条、改了提醒时间）
就重新对准。到点 → 把那几条记成「弹过」（`TodoFeed.mark_notified`，下次启动不再弹）→ 首页、待办页、侧栏角标跟着
`changed` 变 → 弹 `ui/widgets/todo_toast.ReminderToast`。程序关着时过了点的，下次启动 `start` 那一下就弹。

**2026-11-05 三端互通**：待办存在明言大脑服务器上，手机上记的、改的提醒时间要几分钟内过来——每次醒来顺手叫
`TodoFeed.refresh_meetings()`（由它按 `brain.yaml todos.sync_minutes` 节流，缺省 2 分钟），计时器最长也只睡这么久；
取回来的清单里有已经到点的，`changed` → `_rearm` 半秒后就核。

三颗键：「打开待办」拉回主窗口去待办页（`MainWindow.show_todos`）；「稍后再提醒」把这几条挪到
`ui.yaml todos.snooze_minutes`（缺省 10 分钟，代码同缺省）以后再提醒；「知道了」收起。零 IO（数据都走 `TodoFeed`）。
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QTimer

_log = logging.getLogger(__name__)

#: 测试与自检置 False：`start` 什么都不做
AUTO = True
#: 最长隔多久醒一次核一遍（毫秒）
CHECK_MAX_MS = 10 * 60 * 1000


def sync_ms() -> int:
    """隔多久跟服务器对一次待办（毫秒）：`brain.yaml todos.sync_minutes`，读不出按缺省 2 分钟；不超过 `CHECK_MAX_MS`。"""
    try:
        from bll.brain import settings as brain_settings

        minutes = float(brain_settings.load_settings().todo_sync_minutes)
    except Exception:  # noqa: BLE001 - 读不出按缺省
        minutes = 2.0
    return int(max(30_000, min(CHECK_MAX_MS, minutes * 60_000)))
#: 「稍后再提醒」挪多少分钟（ui.yaml `todos.snooze_minutes` 没配时）
SNOOZE_DEFAULT = 10


def snooze_minutes() -> int:
    """ui.yaml `todos.snooze_minutes`（1～1440，写坏了退回缺省）。每次用现读（铁律 4）。"""
    try:
        from bll.config import load_ui_config

        raw = (load_ui_config().get("todos") or {}).get("snooze_minutes", SNOOZE_DEFAULT)
        value = int(raw)
    except (TypeError, ValueError, OverflowError, AttributeError):
        return SNOOZE_DEFAULT
    return min(1440, max(1, value))


class ReminderScheduler(QObject):
    """见文件头。`window` 是主窗口（要 `show_todos()`，眼睛在不在用 `_eye`）。"""

    def __init__(self, window, feed) -> None:
        super().__init__(window)
        self._win = window
        self._feed = feed
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.check_now)
        self._toast = None
        self._started = False
        feed.changed.connect(self._rearm)

    def start(self) -> bool:
        """真正启动那条路上调一次：先把关机期间过了点的弹出来，再对准下一个。`AUTO` 关着就什么都不做。"""
        if not AUTO:
            return False
        self._started = True
        self.check_now()
        return True

    def stop(self) -> None:
        self._started = False
        self._timer.stop()
        if self._toast is not None:
            self._toast.close()

    def check_now(self) -> list:
        """核一遍：到点、没弹过的弹出来。返回这一次弹的那几条。"""
        if not self._started:
            return []
        try:
            self._feed.refresh_meetings()        # 由它节流；手机上记的过来（2026-11-05 三端互通）
        except Exception:  # noqa: BLE001 - 取不了就等下一轮
            _log.exception("到点提醒顺手对待办出错")
        try:
            due = list(self._feed.due_unnotified())
        except Exception:  # noqa: BLE001 - 读不出就等下一轮，别让计时器的槽抛出去
            _log.exception("到点提醒核待办出错")
            due = []
        if due:
            self._feed.mark_notified([t.key for t in due])
            self._show(due)
        self._rearm()
        return due

    def _rearm(self) -> None:
        if not self._started:
            return
        from bll.clock import now

        current = now()
        try:
            if self._feed.due_unnotified(current):
                self._timer.start(500)           # 刚取回来的清单里有已经到点的：马上核
                return
            nxt = self._feed.next_remind(current)
        except Exception:  # noqa: BLE001
            nxt = None
        cap = sync_ms()
        if nxt is None:
            ms = cap
        else:
            ms = int((nxt - current).total_seconds() * 1000) + 500
            ms = max(1000, min(cap, ms))
        self._timer.start(ms)

    def _show(self, items) -> None:
        from ui.widgets.eye_assistant import show_quietly
        from ui.widgets.todo_toast import ReminderToast

        if self._toast is None:
            self._toast = ReminderToast()
            self._toast.open_requested.connect(self._open)
            self._toast.snooze_requested.connect(self._snooze)
            self._toast.dismissed.connect(self._dismiss)
        elif self._toast.isHidden():
            self._toast.clear_items()
        self._toast.add_items(items)
        self._toast.place(self._screen_area(), self._eye_rect())
        show_quietly(self._toast)
        try:
            from ui.widgets.window_corners import round_corners

            round_corners(self._toast, 8)
        except Exception:  # noqa: BLE001 - 切不了圆角就直角，不拦提醒
            pass

    def _screen_area(self):
        from PySide6.QtWidgets import QApplication

        screen = None
        try:
            screen = self._win.screen()
        except (AttributeError, RuntimeError):
            screen = None
        screen = screen or QApplication.primaryScreen()
        return screen.availableGeometry()

    def _eye_rect(self):
        eye = getattr(self._win, "_eye", None)
        try:
            if eye is not None and eye.isVisible():
                return eye.frameGeometry()
        except RuntimeError:
            pass
        return None

    def _open(self) -> None:
        keys = self._toast.keys() if self._toast is not None else []
        self._dismiss()
        try:
            self._win.show_todos(select=keys[0] if keys else "")
        except Exception:  # noqa: BLE001
            _log.exception("提醒小窗打开待办页出错")

    def _snooze(self) -> None:
        keys = self._toast.keys() if self._toast is not None else []
        self._dismiss()
        if keys:
            self._feed.snooze(keys, snooze_minutes())

    def _dismiss(self) -> None:
        if self._toast is not None:
            self._toast.hide()
            self._toast.clear_items()

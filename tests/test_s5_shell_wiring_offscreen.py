"""第二轮 S5（2026-09-27）：壳层把首页「待办事项」栏的 `TodoFeed` 接上——建窗口零 IO、阶段状态由
`_refresh_stages` 喂（同一次算出来的，不另连库）、会后待办随阶段刷新按节流取、换账号强制重取。

三条判据都在壳层（`activity/main_window.py`），首页与 feed 各自的用例在 `test_todo_bar_offscreen` / `test_todo_feed`。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])
_OPEN: list = []


@pytest.fixture(autouse=True)
def _close_windows():
    yield
    while _OPEN:
        win = _OPEN.pop()
        try:
            win.close()
        except RuntimeError:
            pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _window():
    from activity.main_window import MainWindow

    win = MainWindow()
    _OPEN.append(win)
    return win


def test_the_shell_owns_one_feed_and_hands_it_to_the_home_page() -> None:
    from activity.todo_feed import TodoFeed

    win = _window()
    feed = getattr(win, "_todo_feed", None)
    assert isinstance(feed, TodoFeed), "壳层没建 TodoFeed"
    home = win._pages["home"]                                      # noqa: SLF001
    assert getattr(home, "_todo_feed", None) is feed or getattr(home, "todo_feed", None) is feed, \
        "首页拿到的不是壳层那一份 feed"


def test_refresh_stages_feeds_the_todo_bar_and_refreshes_meetings_throttled(monkeypatch, tmp_path) -> None:
    from bll.store import db as db_mod

    db_path = str(tmp_path / "s5.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))

    win = _window()
    feed = win._todo_feed                                          # noqa: SLF001
    got: dict = {}
    monkeypatch.setattr(feed, "set_stage_states", lambda states: got.setdefault("states", states))
    monkeypatch.setattr(feed, "refresh_meetings", lambda force=False: got.setdefault("force", force) or True)
    win._refresh_stages()                                          # noqa: SLF001
    assert "states" in got, "阶段状态没喂给待办栏"
    assert got.get("force") is False, "随阶段刷新只按节流取，不强制"


def test_identity_change_asks_the_feed_to_rejudge_the_account(monkeypatch) -> None:
    """换账号走 `on_identity_changed()`（账号真换了才重取），不是 `refresh_meetings(force=True)`
    ——这条每次进设置页都会走，一律强制就是进一次设置页打一轮 1 + 30 次请求。"""
    win = _window()
    feed = win._todo_feed                                          # noqa: SLF001
    seen: list = []
    monkeypatch.setattr(feed, "on_identity_changed", lambda: seen.append("rejudge") or True)
    monkeypatch.setattr(feed, "refresh_meetings", lambda force=False: seen.append(("refresh", force)) or True)
    win.refresh_identity()
    assert seen == ["rejudge"]


def test_a_feed_failure_does_not_break_stage_badges(monkeypatch, tmp_path) -> None:
    """待办栏是导航辅助：它刷不出来不许拦住阶段角标。"""
    from bll.store import db as db_mod

    db_path = str(tmp_path / "s5b.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))

    win = _window()
    feed = win._todo_feed                                          # noqa: SLF001

    def boom(*a, **k):
        raise RuntimeError("feed 坏了")

    monkeypatch.setattr(feed, "set_stage_states", boom)
    seen: list = []
    monkeypatch.setattr(win._sidebar, "set_states", lambda states: seen.append("sidebar"))   # noqa: SLF001
    win._refresh_stages()                                          # noqa: SLF001
    assert seen == ["sidebar"]

"""标题栏「公告」（2026-12-07，`ui/widgets/notice_button.py`、`ui/widgets/release_notes_dialog.py`、`MainWindow.show_release_notes`）。

- 键在更新键左边、一直摆着，名字就是「公告」；
- 这一版的公告没看过挂红点；点开公告窗、关窗记看过，红点没了；
- 启动时那一下（`show_release_notes_if_new`）：没看过才弹，新手引导正冒着时不弹；
- 公告窗只读、正文框起码看得见十几行（铁律 13），一节都没有时写「没有公告。」。
真弹窗不 exec（`_exec_dialogs = False`）；`AUTO` 按用例打开、ui.yaml 落在 conftest 的临时配置目录。
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll import release_notes as rn  # noqa: E402

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")

ONE = [rn.Section("99.0.0", "2099-01-01", ("新的一条", "第二条"))]


@pytest.fixture
def win(monkeypatch):
    from activity.main_window import MainWindow

    monkeypatch.setattr(rn, "read", lambda path=None: list(ONE))
    monkeypatch.setattr(rn, "current_version", lambda: "99.0.0")
    w = MainWindow()
    w._exec_dialogs = False                                   # noqa: SLF001
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    yield w
    try:
        w._update_ctl.stop()                                   # noqa: SLF001
        w.close()
    except RuntimeError:
        pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_the_button_sits_left_of_the_update_button_and_is_named(win) -> None:
    bar = win.title_bar()
    btn = win._notice_btn                                      # noqa: SLF001
    row = bar.layout()
    assert btn.parent() is bar and not btn.isHidden(), "一直摆着"
    assert row.indexOf(btn) < row.indexOf(win._update_ctl.button) < row.indexOf(bar.caption)  # noqa: SLF001
    assert btn.text() == rn.BUTTON_NAME == btn.accessibleName() == "公告"
    assert not btn.unread(), "AUTO 关着不挂红点"


def test_unseen_notes_get_a_dot_and_opening_them_clears_it(win, monkeypatch) -> None:
    monkeypatch.setattr(rn, "AUTO", True)
    win._sync_notice()                                         # noqa: SLF001
    assert win._notice_btn.unread(), "这一版的公告没看过"     # noqa: SLF001
    assert win.show_release_notes() is True
    assert not win._notice_btn.unread(), "看过红点就没了"      # noqa: SLF001
    from bll.onboarding.seen import current_user

    assert rn.unseen(current_user()) == []


def test_the_startup_pop_only_happens_when_something_is_unseen(win, monkeypatch) -> None:
    opened = []
    monkeypatch.setattr("ui.widgets.release_notes_dialog.ReleaseNotesDialog.exec",
                        lambda self: opened.append(self.plain_text()) or 0)
    win._exec_dialogs = True                                   # noqa: SLF001 - 真走 exec 那条路（打桩成记录）
    assert win.show_release_notes(auto=True) is False, "AUTO 关着：什么都没有没看过的"
    monkeypatch.setattr(rn, "AUTO", True)
    monkeypatch.setattr(win._tour_ctl, "busy", lambda: True)   # noqa: SLF001
    assert win.show_release_notes(auto=True) is False, "新手引导正冒着时不弹"
    monkeypatch.setattr(win._tour_ctl, "busy", lambda: False)  # noqa: SLF001
    assert win.show_release_notes(auto=True) is True
    assert opened and "99.0.0（2099-01-01）" in opened[0] and "新的一条" in opened[0]
    assert win.show_release_notes(auto=True) is False, "看过了不再弹"


def test_the_dialog_is_read_only_and_tall_enough() -> None:
    from ui.widgets.min_rows import lines_height
    from ui.widgets.release_notes_dialog import MIN_LINES, ReleaseNotesDialog

    dlg = ReleaseNotesDialog(list(ONE))
    dlg.show()
    _app.processEvents()
    assert dlg.text.isReadOnly() and dlg.windowTitle() == rn.DIALOG_TITLE
    assert dlg.ok.text() == rn.CLOSE_NAME
    assert dlg.text.minimumHeight() >= lines_height(dlg.text, MIN_LINES) - 2
    assert "新的一条" in dlg.plain_text()
    dlg.close()
    empty = ReleaseNotesDialog([])
    assert empty.plain_text().strip() == rn.EMPTY_SAID
    empty.deleteLater()
    dlg.deleteLater()
